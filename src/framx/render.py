"""Render a timeline into a video file: every clip a whole number of frames, the sound mixed to the sample,
text drawn from one subtitle script. The simple case, parts of one video with captions, goes through the
same path."""
import filecmp
import functools
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import unicodedata
from bisect import bisect_right
from collections import Counter
from fractions import Fraction
from pathlib import Path

import numpy as np

from . import __version__, caption_presets, edit, feedback, file_size, grade as colour_grade, kinetic, records, sequence, sound, timeline, usage
from .checks import finding
from .storage import cache_dir, locked, write_json
from .media import bt709, ffmpeg, filtered_size, font as font_widths, held_frame, named, opening, picture_input, probe, sdr, video_input
from . import follow, hide, smooth

FONTS = "/System/Library/Fonts/Supplemental"  # Arial is here on every macOS install
RGB = "YCbCr Matrix: None"  # the .ass header that keeps colours as written, not shifted as for old SD video


def record_path(output) -> Path:
    """Where render notes what it made, so the app and check_video know the timeline behind a file."""
    return cache_dir() / "renders" / (hashlib.sha1(str(Path(output).expanduser().resolve()).encode()).hexdigest()[:12] + ".json")


def rendered_here(out: Path) -> bool:
    """Whether framx made this file and nothing changed it since, so a new render may replace it."""
    rec = record_path(out)
    if not rec.exists():
        return False
    try:
        return json.loads(rec.read_text()).get("mtime") == out.stat().st_mtime_ns
    except (OSError, ValueError):
        return False


# s a file's length may differ from its timeline's and still be that edit: a render re-encoded in place (a grade, a
# denoise) keeps its length to the centisecond, and ffmpeg's loudnorm rounds the sound up to the next 0.1 s
SLACK = 0.15


def unlike(info: dict, n: dict, name: str) -> str | None:
    """Why a file, probed as `info`, is no longer the edit timeline `n` makes: another size, or a length more than
    SLACK off. None when it is that edit, its picture or sound perhaps changed (a grade, an effect, new sound)."""
    w, h = n["size"]
    if (info["width"], info["height"]) != (w, h):
        shown = f"{info['width']}x{info['height']}" if info["width"] else "without a picture"
        return (f"{name} is {shown} and the render made {w}x{h}: write a copy at another size to another file, and keep "
                "this one at the size its timeline makes")
    if abs(info["duration"] - n["duration"]) > SLACK:
        return (f"{name} runs {info['duration']:.2f} s and its timeline {n['duration']:.2f} s: your change moved the "
                "timing, so the timeline no longer describes the file. Make that change in the timeline and render "
                "again, or write your version to another file")
    return None


def changed_after(out: Path) -> dict | None:
    """framx's record of a video it rendered that was then changed in place outside framx, keeping the size and length
    its timeline makes: a change adopt can keep. None when framx did not render the file, when nothing changed it
    since, and when it is no longer that edit (unlike), which is then treated as a file framx did not render."""
    try:
        rec = json.loads(record_path(out).read_text())
        if rec.get("mtime") == out.stat().st_mtime_ns or "timeline" not in rec:
            return None
        return None if unlike(probe(out), rec["timeline"], out.name) else rec
    except (OSError, ValueError):
        return None


def index_of(path: str):
    """The index of a source, or None when it has none: captions and word checks then skip it."""
    try:
        return edit.Index(path)
    except (OSError, LookupError):
        return None


# An editor's dissolve is a cross-fade; ffmpeg's "dissolve" swaps random pixels, which reads as noise.
XFADE = {"dissolve": "fade", "grain": "dissolve"}

# --- text: captions, title cards and text overlays, as one ASS script ---

def ass_time(t: float) -> str:
    cs = max(0, round(t * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def _event_time(t: float, fps: Fraction) -> str:
    """Represent a half-open boundary in the ASS clock without shifting the visible frame.

    Libass accepts only centiseconds. Clamp the nearest one between the previous
    frame and this frame, using the same millisecond truncation as the renderer.
    The timeline and SRT may have rounded an exact frame boundary to milliseconds.
    """
    tick = float(t * fps)
    k = round(tick)
    if abs(tick - k) > .0005 * float(fps) + 1e-9:
        # Preserve the centisecond convention for freehand cue times between frames.
        return ass_time(t)
    if k <= 0:
        return ass_time(0.)
    unit = fps.denominator / fps.numerator
    first = int((k - 1) * unit * 1000) // 10 + 1
    last = int(k * unit * 1000) // 10
    if first > last:  # frame intervals shorter than the ASS clock
        return ass_time(t)
    return ass_time(max(first, min(last, round(t * 100))) / 100)


def ass_colour(hex_: str) -> str:
    """#RRGGBB or #RRGGBBAA as ASS writes it: &HAABBGGRR, where AA 00 is opaque."""
    h = hex_.lstrip("#")
    alpha = 255 - int(h[6:8], 16) if len(h) == 8 else 0
    return f"&H{alpha:02X}{h[4:6]}{h[2:4]}{h[0:2]}".upper()


def ass_text(s: str) -> str:
    return "\\N".join(" ".join(line.replace("\\", "/").replace("{", "(").replace("}", ")").split()) for line in str(s).splitlines())


def caption_look(n: dict, cjk: bool = False) -> dict:
    """How a timeline's captions are drawn, in pixels: framx's default for the frame's shape with caption_style on
    top. Heavy white type with an outline and a soft shadow, at most two rows, the word being spoken in yellow (key
    words instead, when the style names them; neither for Chinese or Japanese unless asked). In a 9:16 phone frame
    the block sits above the bottom quarter and in from the right, where TikTok, Reels and Shorts draw their own
    text and buttons; elsewhere it sits a little above the bottom, clear of a player's controls. When every picture
    clip of a tall or square frame is a split, it sits on the seam between the two crops ("seam" is where its bottom
    goes then), and between the pictures of a split screen (between_views). `cjk` says the speech is Chinese or
    Japanese, which picks the font and how wide a character draws."""
    w, h = n["size"]
    look = timeline.caption_style(n.get("caption_style"), (w, h)) or {}  # also reads a record made before scales
    preset = look.get("preset")
    look = {**caption_presets.PRESETS.get(preset, {}), **look}
    if n.get("caption_words"):
        sample = "".join(w["w"] for w in n["caption_words"][:80])
        cjk = len(edit.TIGHT.findall(sample)) > len(sample) / 3
    phone = feed(w, h)
    if any(c.get("caption_safe") for c in n["video"]):
        # Keep the presenter and the diagram legible when a long line reflows in a narrower frame.
        look = {"position": .73 if phone else .943, "size": .84 if w > h else .72, **look}
    subtitles = n.get("subtitles") or []
    if subtitles and n.get("captions") is False:
        sample = "".join(t for _, _, t in subtitles[:8])[:200]
        cjk = len(edit.TIGHT.findall(sample)) > len(sample) / 3
    if timeline.by_word(n):
        subtitles = []  # laid out as timed captions
    font = look.get("font") or ("PingFang SC" if cjk else "Arial Black")
    # another font is measured on this Mac; one no longer installed draws as wide as Arial Black would
    face, latin, han = timeline.CAPTION_FONTS.get(font) or (font, *(font_widths(font) or timeline.CAPTION_FONTS["Arial Black"][1:]))
    size = min(w, h) * (0.088 if phone else 0.08) * look.get("size", 1)
    side = w * (0.12 if phone else 0.1)
    edge = w * 0.03  # an area reaching the frame's edge keeps this much, for the outline and wide letters such as "m"
    left, right = (max(edge, w * look["area"][0]), max(edge, w * (1 - look["area"][1]))) if look.get("area") else (side, side)
    per = (han / 2 if cjk else latin) + SPACING  # edit.width counts a Chinese or Japanese character as two
    highlight = look.get("highlight")
    if highlight is None:
        highlight = timeline.HIGHLIGHT if look.get("keywords") or not cjk else False
    # A written cue can reserve its own lines. Adapt long, unbroken cues on a narrow
    # canvas without changing the sidecar, authored breaks or an explicit type size.
    if w <= h and subtitles and "size" not in look:
        widest = max((edit.width(t) for _, _, t in subtitles if "\n" not in t), default=0)
        line_width = w - left - right
        # A deliberate break in a wide subtitle can otherwise create a third
        # line across the subject. Keep its two rows if they still read well.
        authored = max((edit.width(line) for _, _, t in subtitles if "\n" in t for line in t.splitlines()), default=0)
        lower = .74 * size
        if widest * per * size > 3 * line_width:
            size = max(lower, 2.75 * line_width / (widest * per))
        if authored * per * size > line_width:
            size = max(lower, .95 * line_width / (authored * per))
    outline = size * 0.09
    rows = 1 if subtitles and (n.get("captions") is False or preset == "bilingual-stack") else 2
    max_chars = max(4, int((w - left - right) / (size * per)))
    for _, _, text in subtitles:
        lines = edit.written_lines(text, max_chars, look.get("keywords") or [])
        rows = max(rows, sum(math.ceil(edit.width(line) * size * per / (w - left - right)) for line in lines))
    stacked = preset == "bilingual-stack" and subtitles and n.get("captions") is not False
    if stacked:
        # Keep both baselines fixed even while the translation crosses speech boundaries.
        rows += 2
    block = (1.1 * size * rows + 2 * outline) / h
    if (n["video"] and all(c.get("caption_safe") == "lower_third" for c in n["video"])
            and not (n.get("caption_style") or {}).get("position") and block <= .24):
        look["position"] = .70
    seam = round(0.5 + block / 2, 3)
    pictures = [c for c in n["video"] if c["kind"] in ("clip", "sequence", "freeze", "image")]
    on_seam = h >= w and pictures and all(timeline.split(c) for c in pictures)
    framed = w == h and subtitles and pictures and all(c.get("fit") in ("blur", "pad") for c in pictures)
    usual = seam if on_seam else 0.73 if phone else 0.85 if h > w else 0.935 if framed else 0.88
    return {**({"preset": preset} if preset else {}), "face": face, "size": size, "colour": look.get("color") or "#FFFFFF", "highlight": highlight,
            "keywords": look.get("keywords") or [], "box": look.get("background"), "rows": rows, "seam": seam,
            # placed higher than `block + 0.02`, the first row would leave the frame
            "bottom": max(block + 0.02, look.get("position") or between_views(n, block, usual) or usual),
            "left": left, "right": right, "per": per, "max_chars": max_chars,
            "outline": outline, "shadow": size * 0.04}


def shaped(text: str) -> bool:
    """Whether text needs its letters shaped together (Arabic, Hebrew, Hindi, Thai and other scripts with joined
    letters or marks over them), which libass does only without letter spacing."""
    return any(unicodedata.category(c).startswith("M") or unicodedata.bidirectional(c) in ("R", "AL") for c in text)


SPACING = 0.02  # letter spacing in caption rows, as a share of the font size: heavy type with an outline runs together
# (left out, with \fsp0, for text that shaped() says needs it)


def caption_box(n: dict, look: dict, rows: int) -> list[float]:
    """Where captions of `rows` rows are drawn, as [top, bottom] fractions of the frame's height."""
    h = n["size"][1]
    return [round(max(0.0, look["bottom"] - (1.1 * look["size"] * rows + 2 * look["outline"]) / h), 3), look["bottom"]]


def caption_bottom(n: dict, usual: float, start: float, end: float) -> float:
    """Where a line of captions ends, as a share of the frame's height: in the usual place, or clear of text that is already in the
    picture (screen_text.places)."""
    return next((bottom for a, b, bottom in n.get("caption_places") or [] if bottom and a <= (start + end) / 2 < b), usual)


def between_views(n: dict, block: float, usual: float) -> float | None:
    """Where captions `block` high end when they would cover the lower picture of a tall split screen: midway between
    two pictures stacked on a plain background, inside the strip they leave empty. None when the usual place is clear
    or a title is in the way."""
    w, h = n["size"]
    overlays = n.get("overlays") or []
    if h < w or not n["video"] or any(c["kind"] != "color" for c in n["video"]) or any(o.get("move") for o in overlays):
        return None
    rows, others = [], []
    for o in overlays:
        if o["kind"] == "text":
            half = 0.6 * _text_pixels(o, n) * len(o["text"].splitlines() or [""]) / h
            others.append((text_y(o, n, None) - half, text_y(o, n, None) + half))
            continue
        left, top, width, height = o["box"]
        if o["kind"] == "media" and o["fit"] == "contain" and not o["filters"]:
            try:
                src = o.get("sequence") or probe(o["path"])
                drawn = fitted_size((src["width"], src["height"]), (round(width * w), round(height * h)))[1] / h
                top, height = top + (height - drawn) / 2, drawn
            except (OSError, RuntimeError, ValueError):
                pass  # the file moved since: its whole box counts
        rows.append([top, top + height, left, left + width])
    views = []
    for top, end, left, right in sorted(rows):  # pictures side by side make one row
        if views and top < views[-1][1] - 0.01:
            views[-1] = [views[-1][0], max(views[-1][1], end), min(views[-1][2], left), max(views[-1][3], right)]
        else:
            views.append([top, end, left, right])
    others += [v[:2] for v in views if v[3] - v[2] < 0.8]  # a logo is no view
    views = [v for v in views if v[3] - v[2] >= 0.8]
    if not any(top < usual and end > usual - block for top, end, *_ in views):
        return None
    for (_, upper, *_), (lower, *_) in reversed(list(zip(views, views[1:]))):
        middle = (upper + lower) / 2
        upper = max([upper, *(end for _, end in others if end <= middle)])
        lower = min([lower, *(top for top, _ in others if top >= middle)])
        bottom = (upper + lower + block) / 2
        if bottom <= usual and not any(top < bottom and end > bottom - block for top, end in others):
            return round(bottom, 3)
    return None


def rows_high(n: dict, look: dict, cues: list) -> int:
    """The most rows the captions take. Written lines, and a word on its own, can take all the room there is."""
    whole = n["subtitles"] or look.get("preset") == "word-pop"
    return max([look["rows"] if whole else 1, *(len(rows) for *_, rows in cues if not isinstance(rows, str))])


def caption_highlight_default(n: dict) -> bool:
    """Whether a timeline's captions mark the word being spoken when caption_style says nothing about it: yes,
    except for Chinese or Japanese speech, where a word is one character at a time."""
    return not spoken_cjk(speech_of(n))


def spoken_cjk(speech: list) -> bool:
    """Whether the speech a timeline captions is mostly Chinese or Japanese, judged by its first words."""
    text = "".join(w["w"] for _, idx, a, b, *_ in speech for w in idx.words if a <= w["s"] < b)[:200]
    return len(edit.TIGHT.findall(text)) > len(text) / 3 if text else False


def ass_bgr(hex_: str) -> str:
    """#RRGGBB as an override tag colour: &HBBGGRR&."""
    h = hex_.lstrip("#")
    return f"&H{h[4:6]}{h[2:4]}{h[0:2]}&".upper()


def marked(rows: list, start: float, look: dict, spoken: bool = True) -> str:
    """A caption's rows as ASS text, each word escaped and coloured where it is a key word, or, without key words
    and when `spoken`, from the frame it is spoken on until the next word starts. Punctuation keeps the text colour."""
    base, mark = ass_bgr(look["colour"]), look["highlight"] and ass_bgr(look["highlight"])
    words = [w for row in rows for w in row]
    since = lambda t: max(0, math.floor((t - start) * 1000 + 1e-6) - 1)  # a colour takes a millisecond to change
    out, k = [], 0
    for row in rows:
        text, prev = "", ""
        for w in row:
            sep = "" if not prev or edit.TIGHT.match(w[2][:1]) or edit.TIGHT.match(prev[-1:]) else " "
            if prev and " " in (w[2][:1], prev[-1:]):  # a space the user wrote beside a Chinese or Japanese character
                sep = " "
            lead, core, tail = edit.outer(w[2])
            if mark and core and (w[3] if look["keywords"] else spoken):
                if look["keywords"]:
                    tags = f"\\1c{mark}"
                else:
                    a = since(w[0])
                    b = max(a + 1, since(words[k + 1][0] if k + 1 < len(words) else w[1]))
                    tags = (f"\\1c{mark}" if a == 0 else f"\\t({a},{a + 1},\\1c{mark})") + f"\\t({b},{b + 1},\\1c{base})"
                core = f"{{{tags}}}{ass_text(core)}{{\\1c{base}}}"
            else:
                core = ass_text(core)
            text += sep + ass_text(lead) + core + ass_text(tail)
            prev, k = w[2], k + 1
        out.append(text)
    return "\\N".join(out)


def keyed_text(text: str, look: dict) -> str:
    """A line the agent wrote, as ASS text with its key words coloured: whole words in spaced writing, anywhere in
    Chinese or Japanese."""
    if "\n" in text:
        return "\\N".join(keyed_text(line, look) for line in text.split("\n"))
    keys = [k for k in look["keywords"] if k.strip()] if look["highlight"] else []
    if not keys:
        return ass_text(text)
    pattern = "|".join(re.escape(k) if edit.TIGHT.search(k) else rf"(?<![\w'’]){re.escape(k)}(?![\w'’])"
                       for k in sorted(keys, key=len, reverse=True))
    esc = lambda x: x.replace("\\", "/").replace("{", "(").replace("}", ")")  # as ass_text, keeping the spaces
    out, at = "", 0
    for m in re.finditer(pattern, text, re.I):
        out += f"{esc(text[at:m.start()])}{{\\1c{ass_bgr(look['highlight'])}}}{esc(m[0])}{{\\1c{ass_bgr(look['colour'])}}}"
        at = m.end()
    return out + esc(text[at:])


def text_anchor(o):
    """Horizontal anchor as a share of width, and the matching ASS alignment."""
    pos = o["position"]
    left, _, width, _ = o.get("panel_box", (0, 0, 1, 1))
    if not isinstance(pos, str):
        return left + width * pos[0], 5
    if pos.endswith("-left"):
        return left + .06 * width, 4
    if pos.endswith("-right"):
        return left + .94 * width, 6
    return left + .5 * width, 5


def _text_pixels(o, n):
    w, h = n["size"]
    size = min(w, h) * o["size"]
    if "panel_box" in o:
        w *= o["panel_box"][2]
        h *= o["panel_box"][3]
    elif text_anchor(o)[1] == 5:
        return size
    # Reserve both margins even on a phone. Allow for capitals, CJK and a backing box.
    lines = o["text"].splitlines() or [""]
    widest = max(edit.width(t) + .4 * sum(c in "MW@" for c in t) for t in lines)
    return min(size, .84 * w / (1 + .67 * widest), .18 * h / len(lines))


def text_y(o: dict, n: dict, box: list | None) -> float:
    """Where a text overlay's centre sits, as a share of the frame's height. "bottom" (0.8) moves up above the
    captions when they would cover it, as they do in square and wide frames."""
    pos = o["position"]
    _, top, _, height = o.get("panel_box", (0, 0, 1, 1))
    if not isinstance(pos, str):
        return top + height * pos[1]
    side = "-" in pos
    pos = pos.split("-")[0]
    half = _text_pixels(o, n) * 0.6 * len(o["text"].splitlines() or [""]) / n["size"][1]
    y = top + height * {"top": 0.12, "center": 0.5, "bottom": 0.8}[pos]
    # A corner credit on a wide frame sits near the edge, with clearance
    # for descenders and a backing. Keep the safe area for mobile and panels.
    if (side and pos == "bottom" and not box and "panel_box" not in o and n["size"][0] >= n["size"][1]):
        y = min(.94, .96 - half)
    if pos == "bottom" and box and y - half < box[1] and y + half > box[0]:
        y = box[0] - half - 0.02
    return y


def on_frames(n: dict, cues: list) -> list:
    """Captions as they are drawn, with every time on the first output frame at or after it. Speech is counted in the pictures
    of its shot, which show up to half a frame early or late, so a line keeps its pictures when a cut moves the shot."""
    fps, spans = timeline.rate(n), timeline.times(n)
    starts, drawn = [a for a, _ in spans], []
    for i, (s, e, rows) in enumerate(cues):
        k = bisect_right(starts, s + .001) - 1
        c, late = n["video"][k], 0
        if n["captions"] is not False and not n.get("caption_words") and c["kind"] == "clip" and c["speed"] == 1 and not (
                c["mute"] or c["reverse"]) and (first := opening(c["source"], c["in"], fps)) is not None:
            late = c["in"] - first
        on = lambda t: float(math.ceil((t + late - .0005) * fps) / fps)  # it can be a frame's time rounded to milliseconds
        begin, end = on(s), on(e)
        if 0 < end - spans[k][1] < 1.5 / fps:
            end = spans[k][1]  # the shot ends between two frames, and its last line would flash on the next one
        if i:  # two lines that meet still do, also where a cut lies between them
            a, b, text = drawn[-1]
            drawn[-1] = (a, begin if s - cues[i-1][1] < .001 else min(b, begin), text)
        drawn.append((begin, end, rows if isinstance(rows, str) else [[(on(w[0]), on(w[1]), *w[2:]) for w in row] for row in rows]))
    return drawn


def script(n: dict, cues: list, look: dict | None = None) -> str | None:
    """The subtitle script of a timeline, or None when it draws no text. Each cue is (start, end, rows) with its
    words timed (edit.caption_rows), or (start, end, text) with its rows on lines of their own."""
    w, h = n["size"]
    unit, margin = min(w, h), round(w * 0.08)
    look = look or caption_look(n)
    style = lambda name, size, colour, bold, outline, back, border, align, mv, left=margin, right=margin, face="Arial", \
        shadow=0, line=None: (
        f"Style: {name},{face},{round(size)},{colour},&H00FFFFFF,{line or back},{back},{-1 if bold else 0},0,0,0,100,100,0,0,"
        f"{border},{outline:.1f},{shadow:.1f},{align},{round(left)},{round(right)},{round(mv)},1")
    boxed = look["box"]
    preset = look.get("preset")

    def caption(name, by=1):
        size = look["size"] * by
        return style(name, size, ass_colour(look["colour"]), True, look["outline"] * by * (0.5 if boxed else 1),
                     ass_colour(boxed) if boxed else "&H90000000", 4 if boxed else 1, 2, h * (1 - look["bottom"]),
                     look["left"], look["right"], look["face"], size * 0.3 if boxed else look["shadow"] * by,
                     "&H00000000").replace(",100,100,0,0,", f",100,100,{size * SPACING:.1f},0,", 1)
    styles = [caption("Caption"), *([caption("Word", caption_presets.ALONE)] if preset == "word-pop" else []),
              style("Title", unit * 0.09, "&H00FFFFFF", True, 0, "&H00000000", 1, 5, 0),
              style("Line", unit * 0.055, "&H00E6E6E6", False, 0, "&H00000000", 1, 5, 0)]
    fps = timeline.rate(n)
    stamp = lambda t: _event_time(t, fps)
    events = []
    room = w - look["left"] - look["right"]
    stack = preset == "bilingual-stack"
    x, lift = round(look["left"] + room / 2), ((look["rows"] - 2) * .93 + .2) * look["size"]
    low = lambda s, e: round(h * caption_bottom(n, look["bottom"], s, e))
    raised = lambda s, e: (h - low(s, e)) * (low(s, e) != round(h * look["bottom"]))  # 0: as its style says
    for s, e, rows in on_frames(n, cues):
        if isinstance(rows, str):
            rows = [[(s, e, x, False) for x in line.split()] for line in rows.splitlines()]
        if preset == "word-pop":
            for begin, end, words in caption_presets.pop_events(rows, e, fps):
                literal = edit.join(word[2] for word in words)
                wide = max(1, edit.width(literal) * look["size"] * caption_presets.ALONE * look["per"])
                scale = caption_presets.pop_scale(end - begin, room / wide)
                flat = r"\fsp0" if shaped(literal) else ""
                accent = rf"\1c{ass_bgr(look['highlight'])}" if look["highlight"] and not look["keywords"] else ""
                tags = rf"\q2\pos({x},{low(s, e)}){flat}{scale}{accent}"
                events.append(f"Dialogue: 0,{stamp(begin)},{stamp(end)},Word,,0,0,0,,{{{tags}}}{keyed_text(literal, look)}")
            continue
        wide = max(edit.width(edit.join(x[2] for x in row)) for row in rows) * look["size"] * look["per"]
        fit = f"\\fscx{int(100 * room / wide)}\\fscy{int(100 * room / wide)}" if wide > room else ""  # one long word
        flat = "\\fsp0" if shaped("".join(x[2] for row in rows for x in row)) else ""
        lifted = rf"\pos({x},{round(low(s, e) - lift)})" if stack and n["subtitles"] else ""
        tags = rf"\q2{lifted}{fit}{flat}"
        events.append(f"Dialogue: 0,{stamp(s)},{stamp(e)},Caption,,0,0,{raised(s, e)},,{{{tags}}}{marked(rows, s, look)}")
    for s, e, t in [] if timeline.by_word(n) else n["subtitles"]:
        if stack:
            first, _, second = t.partition("\n")
            if cues:
                first, second = "", t
            lines = []
            for text, scale in ((first, 1.), (second, .78)):
                if not text:
                    continue
                face = r"\fnPingFang SC" if edit.TIGHT.search(text) else ""
                text = "\n".join(edit.written_lines(text, look["max_chars"], look["keywords"]))
                tags = rf"\fs{max(1, round(look['size'] * scale))}{face}"
                lines.append(f"{{{tags}}}{keyed_text(text, look)}")
            body = r"\N".join(lines)
            events.append(rf"Dialogue: 0,{stamp(s)},{stamp(e)},Caption,,0,0,0,,{{\pos({x},{low(s, e)})\q2}}{body}")
            continue
        t = "\n".join(edit.written_lines(t, look["max_chars"], look["keywords"]))
        flat = "{\\fsp0}" if shaped(t) else ""
        events.append(f"Dialogue: 0,{stamp(s)},{stamp(e)},Caption,,0,0,{raised(s, e)},,{flat}{keyed_text(t, look)}")
    for c, (s, e) in zip(n["video"], timeline.times(n)):
        if c["kind"] == "title" and not c.get("motion"):
            text = "{\\fad(250,0)}" + ass_text(c["title"][0]) + ("\\N{\\rLine}" + "\\N".join(map(ass_text, c["title"][1:])) if c["title"][1:] else "")
            events.append(f"Dialogue: 1,{stamp(s)},{stamp(e)},Title,,0,0,0,,{text}")
    box = caption_box(n, look, look["rows"]) if cues or n["subtitles"] else None
    for k, o in enumerate(n["overlays"]):
        if o["kind"] != "text":
            continue
        size, boxed = _text_pixels(o, n), bool(o["background"])
        # Keep small counters open on a phone. A soft offset shadow carries the
        # contrast beyond the thin, opaque edge without swallowing the strokes.
        back = ass_colour(o["background"]) if boxed else "&H75000000"
        styles.append(style(f"T{k}", size, ass_colour(o["color"]), o["bold"], size * .35 if boxed else max(1, size * .029),
                            back, 3 if boxed else 1, 5, 0, shadow=0 if boxed else size * .038,
                            line=back if boxed else "&H00000000"))
        x, align = text_anchor(o)
        y = text_y(o, n, box)
        intro, outro = (round(sec * 1000) for sec in timeline.overlay_fades(o))
        tags = f"\\an{align}\\pos({round(x * w)},{round(y * h)})" + (f"\\fad({intro},{outro})" if intro or outro else "") \
            + (f"\\alpha&H{round(255 * (1 - o['opacity'])):02X}&" if o["opacity"] < 1 else "")
        events.append(f"Dialogue: 2,{stamp(o['start'])},{stamp(o['end'])},T{k},,0,0,0,,{{{tags}}}{ass_text(o['text'])}")
    if not events:
        return None
    return "\n".join(["[Script Info]", "ScriptType: v4.00+", RGB, f"PlayResX: {w}", f"PlayResY: {h}", "WrapStyle: 0",
                      "ScaledBorderAndShadow: yes", "", "[V4+ Styles]",
                      ("Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, "
                       "Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, "
                       "MarginL, MarginR, MarginV, Encoding"), *styles, "",
                      "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text", *events, ""])


# --- the picture ---

def last_frame(c: dict, fps: Fraction) -> dict:
    """A clip that holds the last frame another clip shows: what a blurred title background starts from. A clip
    with a camera holds the window it ends on."""
    held = {"camera": {**c["camera"], "windows": [list(timeline.camera_at(c, c["frames"] - 1))] * 2}} if c.get("camera") else {}
    if c["kind"] == "sequence":
        seq = c["sequence"]
        first, stop = sequence.source_range(c)
        output = 0 if c["reverse"] else c["frames"] - 1
        # fps keeps the last input whose timestamp rounds to this output tick or earlier.
        boundary = (output + Fraction(1, 2)) * sequence.playback_rate(seq, c["speed"]) / fps
        frame = min(stop - 1, first + math.ceil(boundary) - 1)
        return {**c, "kind": "image", "image": str(sequence.frame_path(seq, frame)), "zoom": None, **held}
    if c["kind"] == "clip":
        return {**c, "kind": "freeze", "at": c["in"] if c["reverse"] else max(c["in"], c["out"] - float(1 / fps)), "zoom": None,
                **held}
    return {**c, "zoom": None, **held}


def _title_base(video: list[dict], k: int, fps: Fraction) -> dict:
    """Resolve a blurred title card's background frame, walking past earlier title cards."""
    j = k - 1
    while j >= 0 and video[j]["kind"] == "title":
        if video[j]["background"] != "blur":
            return {**video[j], "kind": "color", "color": video[j]["background"], "zoom": None}
        j -= 1
    if j < 0:
        return {**video[k], "kind": "color", "color": "#101014", "zoom": None}
    return last_frame(video[j], fps)


@functools.lru_cache(maxsize=64)
def _plan(source: str, a: float, b: float, size: tuple[int, int], mtime: int,
          own: tuple | None = None) -> tuple[tuple, float, float, float]:
    idx = index_of(source)
    cuts = [s["s"] for s in idx.shots] if idx else []
    if own:  # the picture the clip's own filters make: what graph fits to the frame and follows in
        pw, ph = filtered_size(source, own[0], a)
    else:
        src = probe(source)
        pw, ph = src["width"], src["height"]
    native = min(1.0, (size[0] / size[1]) / (pw / ph)) if pw else 0.5
    keys, window, lost = follow.plan(follow.subjects(source, a, b, own=own), native, [t - a for t in cuts if a < t < b])
    return tuple(keys), native, window, lost


def planned(c: dict, size) -> tuple[tuple, float, float, float]:
    """The path of a clip's crop: the one its edit keeps, or _plan on the picture its own filters make, run at its speed
    and direction."""
    if path := c.get("crop_path"):
        start = c["in"] - path["in"]
        return tuple(follow.part(path["keys"], start, start + c["out"] - c["in"])), path["native"], path["window"], path["lost"]
    return _plan(c["source"], c["in"], c["out"], tuple(size), Path(c["source"]).stat().st_mtime_ns, follow.own(c))


def keep_paths(tl: dict, n: dict) -> dict:
    """The request of an edit with the path of every crop that follows its subject. Later versions, previews and checks draw
    these shots along it instead of looking for the subject again."""
    paths = []
    for c in filter(follow.moves, n["video"]):
        if "crop_path" not in c:
            keys, native, window, lost = planned(c, n["size"])
            c["crop_path"] = {**follow.seen_in(c, n["size"]), "in": c["in"], "out": c["out"], "keys": [list(key) for key in keys],
                              "native": native, "window": window, "lost": lost}
        if c["crop_path"] not in paths:
            paths.append(c["crop_path"])
    return {**{k: v for k, v in tl.items() if k != "crop_paths"}, **({"crop_paths": paths} if paths else {})}


def follow_plan(c: dict, size: tuple[int, int]) -> tuple[list[tuple[float, float]], float, float]:
    """The crop window's path over a clip that follows its subject (seconds from the clip's in point, x), with
    the window's width as a share of the picture: the one that fills the frame, and the one used (follow.plan). A wider
    one shows the picture smaller, on the clip's background."""
    keys, native, window, _ = planned(c, size)
    return list(keys), native, window


def widened(n: dict) -> list[str]:
    """Notes on clips that a crop does not simply fill the frame with."""
    notes = []
    w, h = n["size"]
    for k, c in enumerate(n["video"], 1):
        if c.get("slide_panels"):
            notes.append(f"Shot {k} can put notes below the plot on a phone. Use fit=pad to keep the columns side by side.")
        if slide := c.get("slide_window"):
            notes.append(f"Shot {k} trims dark slide margins to {slide[2]}x{slide[3]}. Check labels on both sides.")
        if window := c.get("auto_window"):
            notes.append(f"Shot {k} uses a fixed {window[2]}x{window[3]} window at {window[0]}, {window[1]} "
                         "with extended edges. Check the subject at both ends.")
        if follow.moves(c):
            _, native, window, _ = planned(c, n["size"])
            if window > native + 0.01:
                bg = c.get("background") or "#000000"
                on = "black" if bg == "#000000" else "a blurred copy of itself" if bg == "blur" else \
                    bg if bg.startswith("#") else Path(bg).name
                notes.append(f"Shot {k} shows " + ("the whole picture" if window >= 0.999 else f"{window:.0%} of the picture's width")
                             + f" at {native / window:.0%} of the frame's height, on {on} (its \"background\"). A {w}x{h} crop would "
                               'cut its people, a title or caption in it, or a slide or screen. To fill the frame, give it a fixed '
                               '"focus", or split it and give each part its own.')
    return notes


def follow_expr(c: dict, fps: float, size: tuple[int, int]) -> tuple[str, float, float]:
    """Where the crop window's centre is over a clip that follows its subject, as an expression of the clip's
    own time (the path found in the source, at the clip's speed and direction), with the window's width as a
    share of the picture: the native one, and the one the subject needs (wider shows the picture smaller)."""
    keys, native, window = follow_plan(c, size)
    span = (c["out"] - c["in"]) / c["speed"]
    keys = [(t / c["speed"], x) for t, x in keys]
    if c["reverse"]:
        keys = [(span - t, x) for t, x in reversed(keys)]
    return follow.expr([(t - c.get("skip_frames", 0) / fps, x) for t, x in keys]), native, window


def crop_window(c: dict, size, src_size, k: int, fps: float) -> tuple[float, float, float, float]:
    """The part of the source picture (left, top, right, bottom, as shares) that a cropped clip shows at its k-th
    frame, as graph draws it: the picture scaled to cover the frame, a window the frame's size centred on the focus
    (on the subject's path, in a clip that follows it) and kept inside the picture, then the zoom toward the focus.
    A follow crop that widened shows every row, smaller on its background, and its zoom over the whole frame is left
    out. A clip with a camera shows its camera's window (timeline.camera_at)."""
    if c.get("camera"):
        return timeline.camera_at(c, k)
    (w, h), (sw, sh) = size, src_size
    s = max(w / sw, h / sh)
    wide, tall = sw * s, sh * s
    fx, fy = (0.5, 0.5) if c["focus"] == "follow" else c["focus"]
    x = fx
    if c["focus"] == "follow" and wide > w + 1:  # the window moves along the subject's path, at the clip's speed
        keys, native, window = follow_plan(c, tuple(size))
        at = k / fps * c["speed"]
        x = float(np.interp(c["out"] - c["in"] - at if c["reverse"] else at, *zip(*keys))) if keys else 0.5
        if window > native + 0.01:
            left = max(0.0, min(1 - window, x - window / 2))
            return left, 0.0, left + window, 1.0
    left, top = max(0.0, min(wide - w, x * wide - w / 2)) / wide, max(0.0, min(tall - h, fy * tall - h / 2)) / tall
    cw, ch = w / wide, h / tall
    if c["zoom"]:
        z0, z1 = c["zoom"]
        z = z0 + (z1 - z0) * min(k, c["frames"] - 1) / max(1, c["frames"] - 1)
        left, top, cw, ch = left + cw * (1 - 1 / z) * fx, top + ch * (1 - 1 / z) * fy, cw / z, ch / z
    return left, top, left + cw, top + ch


EASED = {"linear": "{p}", "ease_in": "pow({p},3)", "ease_out": "1-pow(1-{p},3)",
         "ease_in_out": "if(lt({p},0.5),4*pow({p},3),1-pow(2-2*{p},3)/2)"}  # timeline.eased, as ffmpeg expressions


def camera_filter(c: dict, size, associated: bool = False) -> str:
    """Filters that bring a camera clip's picture (after its own filters) to the frame: at each of the clip's frames
    the window timeline.camera_at gives, resampled from the picture's own pixels at sub-pixel precision. perspective
    stretches the window over the whole picture (it keeps its input's size) and a scale brings that to the frame. The
    picture is first made smaller when the tightest window needs fewer of its pixels than it has."""
    (w, h), cam = size, c["camera"]
    (pw, ph), (first, last), (a, b) = cam["picture"], cam["windows"], cam["frames"]
    share = w / (min(first[2] - first[0], last[2] - last[0]) * pw)  # of the picture's pixels the frame needs
    smaller = f"scale={max(2, round(pw * share))}:{max(2, round(ph * share))}," if share < 0.8 else ""
    moving = first != last
    p = "1" if b - 1 <= a else f"clip((in-1-{a})/{b - 1 - a},0,1)"  # perspective counts the frames it reads from 1
    e = f"st(0,{p});st(0,{EASED[cam['ease']].format(p='ld(0)')});" if moving else ""
    edge = lambda i: f"({first[i]!r}*(1-ld(0))+{last[i]!r}*ld(0))" if moving else repr(first[i])
    # perspective reads output pixel x of a window [left, right) at left + x * (right - left) / W (in pixels of its
    # input W wide); moved by half a pixel of each, pixel centres line up: left + (x + 1/2) * (right - left) / W - 1/2
    corner = lambda i, lo, hi, side: f"'{e}{edge(i)}*{side}+0.5*({edge(hi)}-{edge(lo)})-0.5'"
    x0, x1, y0, y2 = corner(0, 0, 2, "W"), corner(2, 0, 2, "W"), corner(1, 1, 3, "H"), corner(3, 1, 3, "H")
    return (f"{smaller}format={'gbrap' if associated else 'yuv444p'},perspective=x0={x0}:y0={y0}:x1={x1}:y1={y0}:x2={x0}"
            f":y2={y2}:x3={x1}:y3={y2}:interpolation=cubic:sense=source:eval={'frame' if moving else 'init'},"
            f"scale={w}:{h}" + ("" if associated else ":flags=lanczos"))


SOFT = 1.5   # frame pixels per pixel of a clip's picture above which a camera window may look soft
FAST = 0.12  # frame widths a second the picture crosses, on average over a camera move, from which the move reads as
# fast: three times the 2 to 4% a second that read as calm in the camera review pilot (eval/results/0.9.3/camera)


def camera_speed(c: dict, size, fps: Fraction) -> tuple[float, float]:
    """How fast a camera clip's picture crosses the frame during its move, on average and at its fastest, in frame
    widths a second, as motion measures a pan: at the corner of the frame that moves most, frame by frame."""
    (w, h), (a, b) = size, c["camera"]["frames"]
    steps, prev = [], timeline.camera_at(c, a)
    for k in range(a + 1, b):
        win = timeline.camera_at(c, k)
        xs = [(win[i] - prev[i]) / (win[2] - win[0]) for i in (0, 2)]
        ys = [(win[i] - prev[i]) / (win[3] - win[1]) * h / w for i in (1, 3)]
        steps.append(max(math.hypot(x, y) for x in xs for y in ys) * float(fps))
        prev = win
    return (sum(steps) / len(steps), max(steps)) if steps else (0.0, 0.0)


def camera_notes(n: dict, cancel=None) -> list[str]:
    """What a dry run and a render say about each clip with a camera: its two windows in the units frames takes for a
    region, when it moves in the output and how, and how far it enlarges the picture's pixels; then notes on a window
    moved inside the picture, a person the start or landing window cuts (capcheck.camera_cuts), a fast move, and where
    the landing falls against the beats and bars of the music playing there."""
    from . import capcheck  # capcheck imports this module
    fps, (w, h), lines = timeline.rate(n), n["size"], []
    box = lambda win: "[" + ", ".join(f"{round(v, 3):g}" for v in (win[0], win[1], win[2] - win[0], win[3] - win[1])) + "]"
    for k, c in enumerate(n["video"], 1):
        cam = c.get("camera")
        if not cam:
            continue
        what = f"video clip {k}: camera"
        (a, b), (pw, _), (first, last) = cam["frames"], cam["picture"], cam["windows"]
        held = first == last
        mags = [w / ((win[2] - win[0]) * pw) for win in ((first,) if held else (first, last))]
        landing = float((c["start"] + b) / fps)  # the window holds "to" from here on, as "land" asks
        lines.append(f"{what} holds region {box(first)}, source pixels {mags[0]:.1f}x" if held else
                     f"{what} region {box(first)} to {box(last)}, {float((c['start'] + a) / fps):.2f}-{landing:.2f} s, "
                     f"{cam['ease']}, source pixels {mags[0]:.1f}x to {mags[1]:.1f}x")
        soft = [m for m in mags if m > SOFT]
        if soft:
            which = "its window enlarges" if held else "both windows enlarge" if len(soft) == 2 else \
                "its start window enlarges" if mags[0] > SOFT else "its landing window enlarges"
            lines.append(f"{what}: {which} the source {' and '.join(f'{m:.1f}x' for m in soft)} and may look soft "
                         f"(above {SOFT:g}x): zoom out or use a larger source")
        for key, win in (("from", first),) if held else (("from", first), ("to", last)):
            centre = ((win[0] + win[2]) / 2, (win[1] + win[3]) / 2)
            if max(abs(p - q) for p, q in zip(cam[key], centre)) > 5e-4:
                lines.append(f'{what}: "{key}" [{cam[key][0]:g}, {cam[key][1]:g}] would leave the picture, so its window '
                             f"is centred at [{centre[0]:.3f}, {centre[1]:.3f}]")
        try:
            cuts = capcheck.camera_cuts(c, capcheck.camera_looks(c, fps, cancel), fps)
        except (OSError, RuntimeError, ValueError):
            cuts = []  # Apple Vision could not look: check_video looks again
        for cut in cuts:
            when, which = ", ".join(f"{t:.2f}" for _, t in cut["moments"]), cut["window"]
            window = {"from": "the window it starts on", "to": "the window it lands on", "both": "its window"}[which]
            point = '"from" and "to"' if which == "both" else f'"{which}"'
            lines.append(f"{what}: {window} cuts a person at the {cut['side']} edge ({when} s): move {point} toward the "
                         f"{cut['side']} or zoom out")
        if held:
            continue
        mean, peak = camera_speed(c, (w, h), fps)
        if mean >= FAST:
            lines.append(f"{what}: a fast move, the picture moves {mean:.0%} of the frame's width a second ({peak:.0%} at "
                         "its peak); 2-4% reads as calm: give it more time or less distance")
        music = next((t for t in n["audio"] if t["role"] == "music" and t["start"] <= landing <= t["end"]
                      and timeline.keeps_audio_timing(t.get("filters"))), None)
        try:
            m = sound.music(music["source"], cancel=cancel) if music else None
        except (OSError, RuntimeError, ValueError):
            m = None
        if m and m.get("beats"):
            near = lambda marks: min(marks, key=lambda t: abs(t - landing), default=None)
            say = lambda t: "on" if abs(landing - t) < 0.5 / fps else f"{abs(landing - t):.2f} s {'after' if landing > t else 'before'}"
            beat = near(capcheck._track_beats(music, m))
            bar = near(capcheck._track_beats(music, {**m, "beats": m["bars"]}) if m.get("bars") else [])
            if beat is not None:
                lines.append(f"{what} lands at {landing:.2f} s: {say(beat)} a beat of {Path(music['source']).name} "
                             f"({beat:.2f} s)" + (f", {say(bar)} a bar ({bar:.2f} s)" if bar is not None else ""))
    return lines


def lifted(block: list | None, H: str, h: str) -> str:
    """Where the top of a picture h high goes in a frame H high, as an ffmpeg expression of those two names: centred,
    unless its bottom edge would fall in the caption block (`block`, [top, bottom] as shares of the frame's height,
    with 0.02 around it). It then moves up to end 0.02 above the captions when that leaves 0.06 of the frame or more
    above it, and otherwise down so the captions sit on it."""
    centred = f"({H}-{h})/2"
    if not block:
        return centred
    lo, hi = block[0] - 0.02, block[1] + 0.02
    up, down = f"{lo:.4f}*{H}-{h}", f"min({hi:.4f}*{H},{H})-{h}"
    return f"if(between(({H}+{h})/2,{lo:.4f}*{H},{hi:.4f}*{H}),if(gte({up},0.06*{H}),{up},{down}),{centred})"


def placed_region(src: tuple, size: tuple, block: list | None) -> tuple:
    """The foreground rectangle of a pad or blur fit, as frame fractions for subject detection.
    Match placed's aspect-preserving scale, lifted caption clearance and even overlay coordinates."""
    w, h = size
    pw, ph = fitted_size(src, size)
    y = (h - ph) / 2
    if block:
        lo, hi = round(block[0] - 0.02, 4) * h, round(block[1] + 0.02, 4) * h
        if lo <= y + ph <= hi:
            y = lo - ph if lo - ph >= 0.06 * h else min(hi, h) - ph
    return ((w - pw) // 4 * 2 / w, int(y) // 2 * 2 / h, pw / w, ph / h)


def picture_window(n, first, end):
    """Drop clips outside the window, retaining local filter/transition history and the global output clock."""
    if n["filters"]:  # an arbitrary final filter can inspect past or future frames
        return n, 0
    fps = timeline.rate(n)
    video = []
    for k, c in enumerate(n["video"]):
        if c["start"] >= end or c["start"] + c["frames"] <= first:
            continue
        c = dict(c)
        if c["kind"] == "title" and c["background"] == "blur" and "title_base" not in c:
            c["title_base"] = _title_base(n["video"], k, fps)
        video.append(c)
    head = video[0]
    origin = head["start"]
    skip = min(first, video[1]["start"] if len(video) > 1 else first) - origin
    base = head.get("title_base", head)
    animated = any(str(base.get(key, "")).lower().endswith(".gif") for key in ("image", "background"))
    still = head["kind"] in ("color", "title", "image")
    numbered = head["kind"] == "sequence" and head["speed"] == 1 and not head["reverse"] and Fraction(head["sequence"]["fps"]) == fps
    placed = head["focus"] != "follow" or "crop_path" in head
    plain = not animated and not head["filters"] and not head["zoom"] and placed and not head.get("camera")
    seekable = plain and skip > 2 * fps and head["kind"] == "clip" and not head["reverse"] and head["speed"] == 1 and not head.get("smooth")
    if seekable:
        head.update(seek=head["in"] + float(skip / fps) - 1, skip_frames=skip)
    if skip and (still or numbered or seekable) and plain:
        if numbered:
            start, stop = sequence.source_range(head)
            # Cumulative timeline rounding can leave one more output frame holding the last source frame.
            head["in"] = float(min(start + skip, stop - 1) / fps)
        if head.get("motion"):
            head["motion_offset"] = skip
        origin += skip
        head["frames"] -= skip
    head["transition"] = None
    overlays = []
    for o in n["overlays"]:
        a, b = timeline.overlay_frames(o, fps)
        if b > first and a < end:
            overlays.append(o)
    return {**n, "video": video, "overlays": overlays, "frames": end - origin,
            "has_transition": any(c["transition"] for c in n["video"])}, origin


# Spatial filters must carry associated RGB and coverage together until the source is fitted.
PREMULTIPLY = "format=gbrap16le,premultiply=inplace=1:planes=7"
UNPREMULTIPLY = "format=gbrap16le,unpremultiply=inplace=1:planes=7,format=rgba"


def _surround(c) -> list[str]:
    """How this version draws the blurred surround of a picture. The surround used to keep sharper shapes, and to be brighter around
    a full-range picture. Frames from then are not used again beside new ones."""
    return ["defocus-v3"] if c.get("fit") == "blur" or c.get("background") == "blur" else []


def _defocus(tag, w, h, edges):
    """Blend a soft edge field into the cover blur without repeating a second sharp subject. The dimming counts in video levels,
    also for a photo or a recording that keeps full range."""
    bw, bh = fitted_size((w, h), (30, 30), cover=True, div=2)
    cover = (f"scale={bw}:{bh}:force_original_aspect_ratio=increase:flags=area:out_range=tv,"
             f"crop={bw}:{bh},boxblur=lr=5:lp=2:cr=2:cp=2")
    if edges:
        # Average the outer strips, soften across the centre behind the
        # subject, and work at thumbnail size until the last scale.
        if edges == "vertical":
            small, first, last, stack = f"{bw}:72", "iw:2:0:0", "iw:2:0:ih-2", "vstack"
        else:
            small, first, last, stack = f"72:{bh}", "2:ih:0:0", "2:ih:iw-2:0", "hstack"
        cover = (f"split[{tag}all][{tag}edge];[{tag}all]{cover}[{tag}soft];"
                 f"[{tag}edge]scale={small}:flags=area:out_range=tv,split[{tag}l][{tag}r];"
                 f"[{tag}l]crop={first}[{tag}lo];[{tag}r]crop={last}[{tag}hi];"
                 f"[{tag}lo][{tag}hi]{stack},scale={bw}:{bh}:flags=neighbor,"
                 f"boxblur=lr=4:lp=2:cr=2:cp=2[{tag}colors];"
                 f"[{tag}soft][{tag}colors]blend=all_opacity=.35")
    # Dim bright regions while retaining colour in dark canvases.
    return (cover + ",lutyuv=y='val-clip((val-44)*.5,0,29)',eq=saturation=.92,"
            f"scale={w}:{h}:flags=bilinear,setsar=1")


def panel_layout(clip, size, top):
    """Stack a chart above its notes only when both can grow on a phone."""
    chart, *notes = clip["slide_panels"]
    w, h = size
    width = clip["slide_window"][2]
    base = w / width
    # Reserve the minimum legible sizes before allocating whitespace. Space
    # for the captions counts twice, with single gaps above and between tiles.
    minimum = 2 * math.ceil(chart[3]*1.1*base/2)
    note_height = max(p[3] for p in notes)
    required = minimum + 2 * math.ceil(note_height*base/2)
    gap = int(min(.013*h, (top*h-required)/4))//2*2
    if gap < .006*h:
        return None
    room = int(top*h)//2*2 - 2*gap
    available = room-2*gap
    shared = available/(chart[3]+note_height)
    ratio = min((.98*w-gap*(len(notes)-1)) / sum(p[2] for p in notes),
                1.32*base, shared, (available-minimum)/note_height)
    def dims(box, scale):
        return tuple(int(side * scale) // 2 * 2 for side in box[2:])
    sizes = [dims(item, ratio) for item in notes]
    foot = max(sh for sw, sh in sizes)
    large = min(.96*w/chart[2], (available-foot)/chart[3])
    if (large < 1.1*base or any(min(sw, sh) < 8 or sw < box[2]*base or sh < box[3]*base
                               for (sw, sh), box in zip(sizes, notes))):
        return None
    return [dims(chart, large), *sizes], foot, gap, (room+gap)//2


def fitted_size(src: tuple, box: tuple, cover: bool = False, div: int = 1) -> tuple[int, int]:
    """The size ffmpeg's scale gives a picture of size `src` brought to `box` with its aspect kept: inside it
    (force_original_aspect_ratio=decrease), or covering it (increase), a multiple of `div` (force_divisible_by)."""
    (iw, ih), (bw, bh) = src, box
    near = lambda a, b, c: (a * b + c // 2) // c  # av_rescale: a * b / c rounded to the nearest
    tw, th = near(bh, iw, ih * div) * div, near(bw, ih, iw * div) * div
    if cover:
        return -(-max(tw, bw) // div) * div, -(-max(th, bh) // div) * div
    return min(tw, bw) // div * div, min(th, bh) // div * div


def blend_patch(parts: list, cur: str, k: int, mode: str, box: tuple, size: tuple, moving: tuple | None = None) -> str:
    """Blend the fitted foreground into the intersecting region of the active backdrop frames. A moving foreground
    has a patch `box` that holds every place it goes, and `moving`, the x and y expressions that put the top left
    of the foreground there each frame."""
    bx, by, bw, bh = box
    w, h = size
    # Match the 4:2:0 overlay's placement on even coordinates, including a centred contain fit.
    left, top = bx // 2 * 2, by // 2 * 2
    pw, ph = (bw + 1) // 2 * 2, (bh + 1) // 2 * 2
    cw, ch = min(pw, w - left), min(ph, h - top)
    px = f"trunc(({bx % 2}+({bw}-iw)/2)/2)*2"
    py = f"trunc(({by % 2}+({bh}-ih)/2)/2)*2"
    # Blend unassociated SDR RGB. Composite the result with the effective matte at full
    # chroma resolution, then average back to the delivery grid. This keeps hidden RGB
    # from bleeding into neighbouring opaque pixels at a transparent edge.
    parts.append(f"[{cur}]split[under{k}][region{k}]")
    bg = f"[region{k}]crop={cw}:{ch}:{left}:{top},scale=flags=neighbor,format=yuv444p"
    fg = f"[o{k}]pad={pw}:{ph}:'{px}':'{py}':color=black@0,crop={cw}:{ch}:0:0:exact=1"
    if moving:  # drawn on a clear patch, which copies its straight colour and coverage exactly
        fg = (f"[o{k}]split[o{k}a][o{k}b];[o{k}a]lutrgb=r=0:g=0:b=0:a=0,scale={cw}:{ch}:flags=neighbor[canvas{k}];"
              f"[canvas{k}][o{k}b]overlay=x='{moving[0]}':y='{moving[1]}':format=rgb")
    if mode == "normal":
        parts += [f"{bg}[patch{k}]", f"{fg}[covered{k}]"]
    else:
        ffmpeg_mode = "addition" if mode == "add" else mode
        # Match the foreground's preroll at PTS -1, even for a preview starting after its EOF.
        parts += [f"{bg},split[patch{k}][rgb{k}]", f"[rgb{k}]format=gbrp,tpad=start=1,setpts='if(N,PTS-1,-1)'[back{k}]",
                  f"{fg},split[col{k}][matte{k}]", f"[col{k}]format=gbrp[front{k}]", f"[matte{k}]alphaextract[alpha{k}]",
                  f"[back{k}][front{k}]blend=all_mode={ffmpeg_mode}:shortest=1,format=rgba[mixed{k}]",
                  f"[mixed{k}][alpha{k}]alphamerge=shortest=1[covered{k}]"]
    # End the converted patch with its foreground. The outer overlay passes through the remaining backdrop.
    parts.append(f"[patch{k}][covered{k}]overlay=format=yuv444:alpha=straight:shortest=1,"
                 f"scale=flags=area,format=yuv420p[layer{k}]")
    parts.append(f"[under{k}][layer{k}]overlay=x={left}:y={top}:eof_action=pass[b{k}]")
    return f"b{k}"


def _alpha_fades(layer, duration):
    intro, outro = timeline.overlay_fades(layer)
    if intro:
        yield f"fade=t=in:st=0:d={intro:g}:alpha=1"
    if outro:
        yield f"fade=t=out:st={max(0.0, duration - outro):.3f}:d={outro:g}:alpha=1"


def graph(n: dict, block: list | None = None, *, origin=0, text=(), tmp=None, cancel=None, pcm=None) -> tuple[list[str], str]:
    """ffmpeg inputs and the filter graph that draws the timeline's picture into [vout], before text. A picture that
    leaves part of the frame is placed clear of the caption block `block` (lifted). The `text` filters draw the
    words between the overlays below them and those above_captions. A looped sequence links its frames in `tmp`."""
    w, h = n["size"]
    fps = timeline.rate(n)
    rate, sec = n["fps"], lambda f: f"{float(f / fps):.6f}"
    clock = f"settb={fps.denominator}/{fps.numerator}"
    ins, parts, count = [], [], [0]

    def source(c: dict) -> str:
        k = count[0]
        count[0] += 1
        if c["kind"] == "title" and c.get("motion"):
            target = Path(tmp) / f"motion{k}.mp4"
            # Stop at the last requested frame unless a filter needs later input.
            visible = n["frames"] + origin - c["start"] - c.get("motion_offset", 0)
            length = c["frames"] if c["filters"] or c["zoom"] else min(c["frames"], visible)
            levels = kinetic.spectrum(pcm, c, fps, length, cancel) if kinetic.reactive(c) else None
            kinetic.draw_clip(c, (w, h), fps, target, length, cancel, levels=levels)
            ins.extend(["-i", str(target)])
        elif c["kind"] == "sequence":
            first, stop = sequence.source_range(c)
            ins.extend(sequence.inputs(c["sequence"], first, stop - first, c["speed"]))
        elif c["kind"] == "clip":
            args, clock_filter = smooth.reading(c, fps, cancel) if c.get("smooth") else \
                picture_input(c["source"], c["in"], c, near=c.get("seek"), speed=c["speed"])
            ins.extend(args)
            return f"[{k}:v:0]{clock_filter},"
        elif c["kind"] == "freeze":
            args, hold = held_frame(c["source"], c["at"], c)
            ins.extend(args)
            return f"[{k}:v:0]{hold},"
        elif c["kind"] == "image":
            if c["image"].lower().endswith(".gif"):
                ins.extend(["-stream_loop", "-1", "-t", sec(c["frames"] + 2), "-i", c["image"]])
            else:
                ins.extend(["-loop", "1", "-framerate", rate, "-t", sec(c["frames"] + 2), "-i", c["image"]])
        else:
            # one frame, converted from RGB for its exact colour, then repeated
            ins.extend(["-f", "lavfi", "-t", sec(c["frames"] + 2), "-i",
                        f"color=c=0x{c['color'].lstrip('#')[:6]}:s={w}x{h}:r={rate},trim=end_frame=1,format=gbrp,{bt709()},loop=-1:1"])
        return f"[{k}:v:0]"

    def cropped(fx, fy, cw: int, ch: int, k: float = 1.0) -> str:
        """The picture filling cw x ch: scaled up (k times more for a steady zoom), then a window that size centred on
        the focus point, kept inside it."""
        return (f"scale={round(cw * k / 2) * 2}:{round(ch * k / 2) * 2}:force_original_aspect_ratio=increase,"
                f"crop={cw}:{ch}:'max(0,min(iw-ow,{fx}*iw-ow/2))':'max(0,min(ih-oh,{fy}*ih-oh/2))'")

    def zoomed(z: list, fx, fy, zw: int, zh: int, frames: int, associated=False) -> str:
        """A push in or out over the clip, from z[0] to z[1], toward the focus point."""
        # Keep coverage and colour at full resolution and avoid ringing on sharp alpha edges.
        scale = f"scale={2 * zw}:{2 * zh}" + (":flags=bilinear,format=yuva444p" if associated else "")
        return (f"{scale},zoompan=z='{z[0]}+({z[1]}-{z[0]})*on/{max(1, frames - 1)}':x='(iw-iw/zoom)*{fx}'"
                f":y='(ih-ih/zoom)*{fy}':d=1:s={zw}x{zh}:fps={rate}")

    def placed(label: str, f: str, c: dict, tag: str, associated=False) -> str:
        """The picture brought by `f` to a size that leaves part of the frame, lifted clear of the captions, over the
        clip's background: a colour, a blurred copy of the picture, or a picture file."""
        bg = "blur" if c["fit"] == "blur" else c.get("background") or "#000000"
        x, y = "(W-w)/2", lifted(block, "H", "h")
        options = ""
        if associated:
            f += "," + UNPREMULTIPLY
            # Keep placement on the delivery grid, but composite coverage before subsampling colour.
            x, y = f"2*trunc(({x})/2)", f"2*trunc(({y})/2)"
            options = ":format=yuv444:alpha=straight,scale=flags=area,format=yuv420p"
        if bg.startswith("#"):  # a colour source rather than pad, so the colour shows through a transparent picture too
            pic = source({"kind": "color", "color": bg, "frames": c["frames"]})
            parts.append(f"{pic}fps={rate},trim=end_frame={c['frames']},setsar=1[{tag}bg];{label}{f}[{tag}fg]")
        elif bg == "blur" and c.get("auto_surround"):
            # A soft field of colours from the whole shot, without duplicating
            # faces or titles. Downsample before blurring even on a 4K canvas.
            parts.append(f"{label}split[{tag}a][{tag}b];[{tag}a]scale=12:12:flags=area:out_range=tv,"
                         f"boxblur=lr=2:lp=2:cr=1:cp=2,eq=brightness=-0.16:saturation=0.76,"
                         f"scale={w}:{h}:flags=bilinear,setsar=1[{tag}bg];[{tag}b]{f}[{tag}fg]")
        elif bg == "blur":
            field = _defocus(tag, w, h, c.get("blur_edges"))
            parts.append(f"{label}split[{tag}a][{tag}b];[{tag}a]{field}[{tag}bg];[{tag}b]{f}[{tag}fg]")
        else:
            pic = source({"kind": "image", "image": bg, "frames": c["frames"]})
            parts.append(f"{pic}fps={rate},trim=end_frame={c['frames']},scale={w}:{h}:force_original_aspect_ratio=increase,"
                         f"crop={w}:{h},setsar=1[{tag}bg];{label}{f}[{tag}fg]")
        parts.append(f"[{tag}bg][{tag}fg]overlay=x='{x}':y='{y}'{options}[{tag}f]")
        return f"[{tag}f]"

    def fitted(label: str, c: dict, tag: str, associated: bool) -> str:
        """Filters that bring a picture to the output size the way the clip asks, from `label` to a new label."""
        if associated:
            parts.append(f"{label}{PREMULTIPLY}[{tag}associated]")
            label = f"[{tag}associated]"
        if c.get("camera"):  # the window moving in the picture's own pixels; a sequence over its background
            if "sequence" in c:
                return placed(label, camera_filter(c, (w, h), associated), c, tag, associated)
            parts.append(f"{label}{camera_filter(c, (w, h))}[{tag}f]")
            return f"[{tag}f]"
        if timeline.split(c):  # two crops, each around its point and zoomed on its own, stacked or side by side
            stacked = timeline.halves((w, h))[0] == "top"
            a = (h if stacked else w) // 4 * 2  # even sizes, as the encoder needs
            sizes = [(w, a), (w, h - a)] if stacked else [(a, h), (w - a, h)]
            z = c.get("zoom")
            steady = z and z[0] == z[1]  # a tighter crop centred on the point; a push in or out goes toward it
            each = [cropped(x, y, pw, ph, z[0] if steady else 1.0) + (f",{zoomed(z, x, y, pw, ph, c['frames'], associated)}" if z and not steady else "")
                    for (x, y), (pw, ph) in zip(c["focus"], sizes)]
            parts.append(f"{label}split[{tag}a][{tag}b];[{tag}a]{each[0]}[{tag}p];[{tag}b]{each[1]}[{tag}q];"
                         f"[{tag}p][{tag}q]{'vstack' if stacked else 'hstack'}[{tag}split]")
            return placed(f"[{tag}split]", "null", c, tag, associated) if "sequence" in c else f"[{tag}split]"
        fx, fy = (0.5, 0.5) if c["focus"] == "follow" else c["focus"]
        if follow.moves(c):
            path, native, window = follow_expr(c, float(fps), (w, h))
            fx = "(" + path + ")"
            if window > native + 0.01:  # the subject needs more than the frame holds: show the picture a little
                fw = round(w * 1 / window / 2) * 2  # smaller, on the background, and follow inside it
                return placed(label, f"scale={fw}:-2,crop={w}:'min(ih,{h})':'max(0,min(iw-ow,{fx}*iw-ow/2))':'(ih-oh)/2'", c, tag)
        if c.get("slide_panels") and block and (plan := panel_layout(c, (w, h), block[0])):
            sizes, foot, gap, center = plan
            count = len(sizes)
            inputs = [f"[{tag}panel{i}]" for i in range(count)]
            parts.append(f"{label}split={count}" + "".join(inputs))
            rows = []
            for i, (tile, crop, size) in enumerate(zip(inputs, c["slide_panels"], sizes)):
                x, y, cw, ch = crop
                tw, th = size
                name = f"[{tag}piece{i}]"
                if i:
                    align = "oh-ih" if th < foot*.45 else "0"
                    extra = f"pad={tw+(gap if i>1 else 0)}:{foot}:ow-iw:{align}"
                else:
                    extra = f"pad={w}:{th+gap}:(ow-iw)/2:0"
                parts.append(f"{tile}crop={cw}:{ch}:{x}:{y},scale={tw}:{th},setsar=1,{extra}{name}")
                rows.append(name)
            stack = f"hstack=inputs={count-1}," if count > 2 else ""
            parts.append("".join(rows[1:])+f"{stack}pad={w}:{foot}:(ow-iw)/2:0[{tag}notes]")
            parts.append(f"{rows[0]}[{tag}notes]vstack,pad={w}:{h}:0:{center}-ih/2[{tag}f]")
            return f"[{tag}f]"
        if c.get("caption_safe") == "lower_third" and block and .45 <= block[0] < block[1] <= .70:
            parts.append(f"{label}scale={w}:{h},setsar=1[{tag}f]")
            return f"[{tag}f]"
        if c.get("caption_safe") and block and block[0] > .32:
            # Fit above the first line. Keep the surround quiet on data-heavy shots.
            room = int((block[0] - .025) * h) // 2 * 2
            y = f"'min({room}-ih,(oh-ih)/2)'" if h >= w else f"({room}-ih)/2"
            parts.append(f"{label}scale={w}:{room}:force_original_aspect_ratio=decrease:force_divisible_by=2,"
                         f"pad={w}:{h}:(ow-iw)/2:{y}:color=black,setsar=1[{tag}f]")
            return f"[{tag}f]"
        if window := c.get("auto_window"):
            fw, fh = fitted_size(window[2:], (w, h), div=2)
            _, y, _, _ = placed_region(window[2:], (w, h), block)
            x = (w - fw) // 4 * 2
            top = min(h - fh, max(0, round(y * h)))
            fill = f"fillborders=left={x}:right={w-fw-x}:top={top}:bottom={h-fh-top}:mode=smear"
            parts.append(f"{label}scale={fw}:{fh},pad={w}:{h}:{x}:{top},{fill},setsar=1[{tag}f]")
            return f"[{tag}f]"
        if c["fit"] in ("pad", "blur"):
            return placed(label, f"scale={w}:{h}:force_original_aspect_ratio=decrease", c, tag, associated)
        if "sequence" in c:
            return placed(label, cropped(fx, fy, w, h), c, tag, associated)
        parts.append(f"{label}{cropped(fx, fy, w, h)}[{tag}f]")
        return f"[{tag}f]"

    def blend_window(cur, k, mode, box, first, end, moving=None):
        # segment routes frames in order. Trimming a second copy of the backdrop would queue
        # its whole lead-in while the final overlay waits for the first blended frame.
        start, stop = max(0, first - origin), min(n["frames"], end - origin)
        if start >= stop or box[0] >= w or box[1] >= h:
            parts.append(f"[o{k}]nullsink")
            return cur
        cuts = [frame for frame in (start, stop) if 0 < frame < n["frames"]]
        if not cuts:
            return blend_patch(parts, cur, k, mode, box, (w, h), moving)
        segments = [f"s{k}_{j}" for j in range(len(cuts) + 1)]
        parts.append(f"[{cur}]segment=frames={'|'.join(map(str, cuts))}" + "".join(f"[{s}]" for s in segments))
        active = 1 if start else 0
        segments[active] = blend_patch(parts, segments[active], k, mode, box, (w, h), moving)
        for j, segment in enumerate(segments):
            parts.append(f"[{segment}]setpts=PTS-STARTPTS[part{k}_{j}]")
        joined = "".join(f"[part{k}_{j}]" for j in range(len(segments)))
        parts.append(f"{joined}concat=n={len(segments)}:v=1:a=0,{clock},setpts=N+{origin}[joined{k}]")
        return f"joined{k}"

    labels = []
    for k, c in enumerate(n["video"]):
        tag, frames = f"c{k}", c["frames"]
        base = {**(c.get("title_base") or _title_base(n["video"], k, fps)), "frames": frames} if c["kind"] == "title" and c["background"] == "blur" \
            else {**c, "kind": "color", "color": c["background"]} if c["kind"] == "title" else c
        label = source(c if c.get("motion") else base)
        if base["kind"] == "sequence":
            # The selected source frames already have their playback rate. Extend the last one before fps
            # so even a selection shorter than half an output frame has a picture to show.
            head = f"tpad=stop_mode=clone:stop=-1,fps={rate},trim=end_frame={frames}" + (",reverse" if base["reverse"] else "")
        elif base["kind"] == "clip":
            # One extra source frame lets fps emit a picture even for a cut in the held tail.
            timing = f"tpad=stop_mode=clone:stop=1,fps={rate}"
            if "seek" in base:
                timing += f",tpad=stop_mode=clone:stop=-1,trim=start_pts={base['skip_frames']},setpts=PTS-STARTPTS"
            else:
                timing += ":start_time=0,tpad=stop_mode=clone:stop=-1"
            head = f"{timing},trim=end_frame={frames}" + (",reverse" if base["reverse"] else "")
        elif base["kind"] == "freeze":
            head = f"tpad=stop_mode=clone:stop=-1,fps={rate},trim=end_frame={frames}"
        elif base["kind"] == "image":
            head = f"fps={rate},tpad=stop_mode=clone:stop={frames},trim=end_frame={frames}"
        else:
            head = f"fps={rate},trim=end_frame={frames}"
        grade = colour_grade.filters(c, tmp)
        pic = base["kind"] != "color"
        # a picture placed over a colour or card of the agent's (fit pad, or a follow crop that widened) is graded and
        # brought to SDR on its own, so the background keeps its colours; a blurred copy of itself is graded with it
        shows = base.get("fit") == "pad" or ("sequence" in base and base.get("fit") == "crop") or (base.get("focus") == "follow" and base["kind"] == "clip" and base.get("fit") == "crop"
                                             and (lambda _, native, window: window > native + 0.01)(*follow_expr(base, float(fps), (w, h))))
        over = pic and shows and base.get("background") != "blur"
        own = "".join(f",{x}" for x in (c["filters"] if pic else "", grade if over else "") if x)  # before it is fitted
        to_sdr = sdr(base.get("hdr"), alpha=bool(base.get("alpha_decoder")))  # at the output size, unless the clip's own filters
        # need the SDR picture, or a background would be read as HDR with it, or a camera reads 8-bit pictures
        early = to_sdr if own or over or base.get("camera") else ""
        # a camera counts the clip's frames as they reach it: after filters of the clip's own, one picture per frame
        steady = f",fps={rate},tpad=stop_mode=clone:stop=-1,tpad=stop={frames},trim=end_frame={frames},setpts=N" \
            if base.get("camera") and pic and c["filters"] else ""
        if base.get("hide"):  # before anything else changes the picture
            count_shown = frames if c["filters"] else min(frames, n["frames"] + origin - max(origin, c["start"]))
            label, head = hide.cover(parts, f"{label}{head},", base, fps, count_shown, Path(tmp), tag, cancel), "null"
        parts.append(f"{label}{head}{early},setpts=PTS-STARTPTS{own}{steady}[{tag}h]")
        associated = "sequence" in base and (bool(c["filters"]) or base["sequence"].get("alpha", True))
        label = fitted(f"[{tag}h]", base, tag, associated) if pic else f"[{tag}h]"
        tail = [to_sdr[1:]] if to_sdr and not early else []
        if c["kind"] == "title" and c["background"] == "blur":  # blurred and darkened under the card's text
            tail += [f"boxblur=lr={max(2, min(w, h) // 40)}:lp=2", "drawbox=x=0:y=0:w=iw:h=ih:color=black@0.55:t=fill"]
        if c["zoom"] and not timeline.split(c):  # a split zooms each crop
            fx, fy = (0.5, 0.5) if c["focus"] == "follow" else c["focus"]
            tail.append(zoomed(c["zoom"], fx, fy, w, h, frames))
        if grade and not over:
            tail.append(grade)
        if c["filters"]:
            # Keep the cut on its frame. Hold the last filtered picture, or show black if the filter emitted none.
            tail += [f"fps={rate}", "tpad=stop_mode=clone:stop=-1", f"tpad=stop={frames}", f"trim=end_frame={frames}", "setpts=N"]
        parts.append(f"{label}{','.join(tail + ['setsar=1', bt709(), clock])}[{tag}]")
        labels.append(tag)

    groups = []  # runs of clips joined by straight cuts; a transition starts a new run
    for k, c in enumerate(n["video"]):
        if c["transition"] or not groups:
            groups.append([k])
        else:
            groups[-1].append(k)
    names = []
    for j, g in enumerate(groups):
        if len(g) == 1:
            names.append(labels[g[0]])
        else:
            # concat estimates a one-frame segment as zero duration. Number the joined CFR frames
            # directly so hard cuts and subsequent transitions keep their timeline frame numbers.
            parts.append("".join(f"[{labels[k]}]" for k in g) + f"concat=n={len(g)}:v=1:a=0,{clock},setpts=N[g{j}]")
            names.append(f"g{j}")
    cur, have = names[0], sum(n["video"][k]["frames"] for k in groups[0])
    for j, g in enumerate(groups[1:], 1):
        t = n["video"][g[0]]["transition"]
        parts.append(f"[{cur}][{names[j]}]xfade=transition={XFADE.get(t['type'], t['type'])}:duration={sec(t['frames'])}:offset={sec(have - t['frames'])}[x{j}]")
        cur, have = f"x{j}", have - t["frames"] + sum(n["video"][k]["frames"] for k in g)
    # xfade works in 4:4:4. Keep its chroma conversion even if this window falls between transitions.
    working = "format=yuv444p," if n.get("has_transition") or any(c["transition"] for c in n["video"]) else ""
    parts.append(f"[{cur}]{working}format=yuv420p,fps={rate},trim=end_frame={n['frames']},setpts=PTS-STARTPTS+{origin}[base]")
    cur = "base"
    # A media overlay reads its file and, on a plain colour of its own, that colour. _encode adds the mix, then the voices.
    sound_at = count[0] + sum(1 + bool(o.get("background")) for o in n["overlays"] if o["kind"] == "media")

    def pixels(box) -> tuple[int, int, int, int]:
        return round(box[0] * w), round(box[1] * h), round(box[2] * w), round(box[3] * h)

    def track(o, lo, hi) -> list:
        """A moving overlay's box in pixels at frame lo, then at each later frame before hi where it changes."""
        a, b = timeline.overlay_frames({"start": o["move"]["during"][0], "end": o["move"]["during"][1]}, fps)
        out = [(lo, pixels(timeline.box_at(o, lo, fps)))]
        for f in range(max(lo + 1, a), min(hi, b)):
            box = pixels(timeline.box_at(o, f, fps))
            if box != out[-1][1]:
                out.append((f, box))
        return out

    def stepped(steps, pick, zero: int) -> str:
        """An expression of t, on a clock that reads 0 at timeline frame `zero`, holding pick(value) from the frame of
        each (frame, value) step on. It searches the steps by halves: ffmpeg refuses an expression 99 terms deep."""
        held = [(f, pick(value)) for f, value in steps]
        held = held[:1] + [step for step, before in zip(held[1:], held) if step[1] != before[1]]

        def search(lo: int, hi: int) -> str:
            if hi - lo == 1:
                return str(held[lo][1])
            mid = (lo + hi) // 2
            return (f"if(lt(t,{float((held[mid][0] - zero - Fraction(1, 2)) / fps):.6f}),"
                    f"{search(lo, mid)},{search(mid, hi)})")
        return search(0, len(held))

    texted = not text
    for k in sorted(range(len(n["overlays"])), key=lambda k: bool(n["overlays"][k].get("above_captions"))):
        o = n["overlays"][k]
        if not texted and o.get("above_captions"):  # the words go over the overlays listed below them
            parts.append(f"[{cur}]{','.join(text)}[texted]")
            cur, texted = "texted", True
        first, end = timeline.overlay_frames(o, fps)
        enable = f"gte(n,{first - origin})*lt(n,{end - origin})"
        if o["kind"] == "waveform":
            bx, by, bw, bh = (round(o["box"][0] * w), round(o["box"][1] * h), round(o["box"][2] * w), round(o["box"][3] * h))
            dur = o["end"] - o["start"]
            # showwaves draws at the timeline's rate itself; an fps filter after it made ffmpeg 9 repeat the last
            # picture for over half an hour of frames, which used up the Mac's memory on a 1080x1920 render
            f = [f"atrim=start={o['start']:.3f}:end={o['end']:.3f}", "asetpts=PTS-STARTPTS", "aformat=channel_layouts=mono",
                 f"showwaves=s={bw}x{bh}:mode=cline:rate={rate}:scale=sqrt:draw=full:colors=0x{o['color'].lstrip('#')}",
                 "format=rgba"]
            if o["opacity"] < 1:
                f.append(f"colorchannelmixer=aa={o['opacity']:g}")
            f.extend(_alpha_fades(o, dur))
            parts.append(f"[{sound_at + (o['waveform'] == 'voices')}:a:0]{','.join(f)},{clock},setpts=PTS-STARTPTS+{first}[o{k}]")
            parts.append(f"[{cur}][o{k}]overlay=x={bx}:y={by}:enable='{enable}'"
                         f":eof_action=pass[b{k}]")
            cur = f"b{k}"
            continue
        if o["kind"] != "media":
            continue
        i, dur = count[0], o["end"] - o["start"]
        count[0] += 1
        skip, speed, loop = 0, o.get("speed", 1), o.get("loop", False)
        played = dur * speed  # seconds of the source on screen
        if seq := o.get("sequence"):
            offset = sequence.boundary(seq, o["in"])
            if loop:  # one pass of its frames from the in point, which image2 reads again from the first
                folder = Path(tmp) / f"loop{k}"
                folder.mkdir()
                ext = Path(seq["pattern"]).suffix
                for j in range(seq["count"] - offset):
                    (folder / f"{j:08d}{ext}").symlink_to(sequence.frame_path(seq, offset + j))
                pace = sequence.playback_rate(seq, speed)
                ins.extend(["-f", "image2", "-pattern_type", "sequence", "-framerate", str(pace), "-loop", "1",
                            "-start_number", "0", "-start_number_range", "1",
                            "-t", f"{float((math.ceil(Fraction(str(dur)) * pace) + 1) / pace):.9f}", "-i", str(folder / f"%08d{ext}")])
            else:
                stop = max(offset + 1, sequence.boundary(seq, o["in"] + played))
                if origin and speed == 1 and not o["filters"] and not o["fade"] and Fraction(seq["fps"]) == fps:
                    skip = min(stop - offset - 1, max(0, origin - first - 1))
                ins.extend(sequence.inputs(seq, offset + skip, stop - offset - skip, speed))
        elif o["still"] and o["path"].lower().endswith(".gif"):
            ins.extend(["-stream_loop", "-1", "-t", f"{dur + 0.5:.3f}", "-i", o["path"]])
        elif o["still"]:
            ins.extend(["-loop", "1", "-framerate", rate, "-t", f"{dur + 0.5:.3f}", "-i", o["path"]])
        elif loop and not o["in"]:  # ffmpeg reads the file again from its start each time it ends
            ins.extend(["-stream_loop", "-1", "-t", f"{played + 0.5:.3f}", *video_input(o["path"], o)])
            relative = "null" + named(probe(o["path"], cancel=cancel))
        else:
            args, relative = smooth.reading(o, fps, cancel) if o.get("smooth") else picture_input(o["path"], o["in"], o, speed=1 if loop else speed)
            ins.extend(args)
        bx, by, bw, bh = pixels(o["box"])
        f = [f"fps={rate}"]
        if seq:
            f = ["tpad=stop_mode=clone:stop=-1", *f, f"trim=end_frame={max(1, math.ceil(dur * fps) - skip)}"]
        elif loop:
            # Buffer only the visible pass. Repeating preroll would bring pictures before the in point back
            # into later passes. Fit whole frames to the pass duration before applying playback speed.
            one_pass = [relative]
            if o["in"]:
                length, pace = timeline.loop_pass(probe(o["path"], cancel=cancel), o["in"])
                one_pass += [f"fps={pace}:start_time=0", "tpad=stop_mode=clone:stop=-1",
                            f"trim=end_frame={length}", f"loop=loop=-1:size={length}", "settb=AVTB"]
            f = [*one_pass, *([f"setpts=(PTS-STARTPTS)/{speed:g}"] if speed != 1 else []),
                 *f, f"trim=end_frame={math.ceil(dur * fps)}"]
        elif not o["still"]:
            f = [relative, f"fps={rate}:start_time=0", f"trim=duration={dur + 0.5:.6f}"]
        if o["still"] and o["path"].lower().endswith(".gif"):
            f += [f"tpad=stop_mode=clone:stop_duration={dur + 0.5:.3f}", f"trim=duration={dur + 0.5:.3f}"]
        input_label = f"[{i}:v:0]"
        if o.get("hide"):
            count_shown = (end if o["filters"] else min(end, n["frames"] + origin)) - first - skip
            input_label, f = hide.cover(parts, f"{input_label}{','.join(f)},", {**o, "skip_frames": skip}, fps, count_shown, Path(tmp),
                                        f"o{k}", cancel), ["null"]
        if o.get("filters"):
            # select can forward the input EOF long after its last picture. Interleave each
            # picture with its end timestamp, then discard the markers. The last marker sets EOF.
            parts.append(f"{input_label}{','.join(f)},{o['filters']},split[pic{k}][clock{k}]")
            parts.append(f"[pic{k}]metadata=mode=add:key=framx.picture:value=1[real{k}]")
            # settb rounds the start to the nearest microsecond. Round the end down before
            # fps rounds it up to the first timeline frame outside the half-open interval.
            duration = f"1/(TB*if(gt(FRAME_RATE,0),FRAME_RATE,{rate}))"
            parts.append(f"[clock{k}]settb=AVTB,setpts='PTS+{duration}-0.5'[ends{k}]")
            parts.append(f"[real{k}][ends{k}]interleave,metadata=mode=select:key=framx.picture,"
                         f"fps={rate}:eof_action=pass[timed{k}]")
            input_label, f = f"[timed{k}]", []
        cover, whole = o.get("fit") == "cover", o.get("fit") in ("pad", "blur")
        if whole:  # over the entire frame, on a background of its own like a shot
            parts.append(f"{input_label}{','.join(f) or 'null'}{sdr(o.get('hdr'))}[whole{k}]")
            input_label, f = fitted(f"[whole{k}]", {**o, "focus": [.5, .5], "frames": end - first}, f"o{k}", False), []
        aspect = "increase" if cover else "decrease"
        even = ":force_divisible_by=2" if o.get("hdr") else ""  # zscale needs even dimensions for 4:2:0
        moves = track(o, first, end) if o.get("move") else None  # over all its frames: a preview cuts the same patch
        sizes = {box[2:] for _, box in moves} if moves else {(bw, bh)}
        resized = len(sizes) > 1
        sw, sh = (bw, bh) if resized else next(iter(sizes))
        if resized:  # each picture resized for its own frame, on a clock that starts at frame first + skip
            scale = (f"scale=w='{stepped(moves, lambda b: b[2], first + skip)}':h='{stepped(moves, lambda b: b[3], first + skip)}'"
                     f":force_original_aspect_ratio={aspect}{even}:eval=frame")
        else:
            scale = f"scale={sw}:{sh}:force_original_aspect_ratio={aspect}{even}"
        local = ["setpts=PTS-STARTPTS"] if resized else []
        mode = o.get("blend", "normal")
        opaque_normal = whole or mode == "normal" and not (o.get("alpha", True) or o["filters"])
        if whole:
            f.append("format=rgba")
        elif opaque_normal:
            if resized and o.get("hdr"):  # zscale keeps the size it starts with: bring the picture to SDR, then resize it
                f += [sdr(o["hdr"], alpha=True).lstrip(","), *local, scale, "format=rgba"]
            else:
                f += [*local, scale + sdr(o.get("hdr"), alpha=True), "format=rgba"]
        else:
            # Resize associated colour and coverage together so invisible source RGB cannot tint a visible edge.
            if o.get("hdr"):
                f.append(sdr(o["hdr"], alpha=True, rgb=True).lstrip(","))
            # A resized picture fills a fixed frame from its top left, so the filters after it see one size.
            fixed = [f"pad={max(x for x, _ in sizes)}:{max(y for _, y in sizes)}:0:0:eval=frame:color=black@0"] if resized else []
            f += [*local, PREMULTIPLY, scale, *fixed, UNPREMULTIPLY]
        if cover:
            fx, fy = o.get("focus") or (.5, .5)
            f.append(f"crop={sw}:{sh}:'max(0,min(iw-ow,{fx}*iw-ow/2))':'max(0,min(ih-oh,{fy}*ih-oh/2))'")
        if o["opacity"] < 1:
            f.append(f"colorchannelmixer=aa={o['opacity']:g}")
        f.extend(_alpha_fades(o, dur))
        if opaque_normal and resized:  # the converter ffmpeg would add for overlay keeps the first size
            f += ["scale=w=iw:h=ih:eval=frame", "format=yuva420p"]
        foreground = f"{input_label}{','.join(f)},{clock}"
        if opaque_normal:
            parts.append(f"{foreground},setpts=PTS-STARTPTS+{first + skip}[o{k}]")
            if moves:  # the backdrop's clock reads timeline frames
                bx, by, bw, bh = (f"({stepped(moves, lambda b, c=c: b[c], 0)})" for c in range(4))
            parts.append(f"[{cur}][o{k}]overlay=x='{bx}+({bw}-w)/2':y='{by}+({bh}-h)/2':enable='{enable}'"
                         f":eof_action=pass[b{k}]")
            cur = f"b{k}"
        else:
            # Framesync needs a first sample to recognize an empty secondary stream's EOF.
            # Put a transparent frame before the timeline, then retain the filtered frame spacing.
            parts.append(f"{foreground},tpad=start=1:color=black@0,"
                         f"setpts='if(eq(N,0),-1,if(eq(N,1),{first + skip},PREV_OUTPTS+(PTS-PREV_INPTS)))'[o{k}]")
            if not moves:
                cur = blend_window(cur, k, mode, (bx, by, bw, bh), first, end)
                continue
            # One patch holds every place the picture goes. Each frame puts the picture where the static
            # path would centre it in that frame's box, with ffmpeg's own fitted size.
            if o["filters"]:
                src = filtered_size(str(sequence.frame_path(seq, offset)) if seq else o["path"], o["filters"], 0 if seq else o["in"])
            else:
                src = (seq["width"], seq["height"]) if seq else (lambda info: (info["width"], info["height"]))(probe(o["path"]))
            div = 2 if o.get("hdr") else 1

            def spot(b):
                iw, ih = (sw, sh) if cover else fitted_size(src, b[2:], div=div)
                return (b[0] // 2 * 2 + math.trunc((b[0] % 2 + (b[2] - iw) / 2) / 2) * 2,
                        b[1] // 2 * 2 + math.trunc((b[1] % 2 + (b[3] - ih) / 2) / 2) * 2)
            left, top = min(b[0] // 2 * 2 for _, b in moves), min(b[1] // 2 * 2 for _, b in moves)
            right = max(b[0] // 2 * 2 + (b[2] + 1) // 2 * 2 for _, b in moves)
            bottom = max(b[1] // 2 * 2 + (b[3] + 1) // 2 * 2 for _, b in moves)
            spots = [(f, spot(b)) for f, b in moves]
            cur = blend_window(cur, k, mode, (left, top, right - left, bottom - top), first, end,
                               (stepped(spots, lambda p: p[0] - left, 0), stepped(spots, lambda p: p[1] - top, 0)))
    if not texted:
        parts.append(f"[{cur}]{','.join(text)}[texted]")
        cur = "texted"
    parts.append(f"[{cur}]null[vout]")
    return ins, ";".join(parts)


def card_still(n: dict, index: int, dest: Path):
    """Draw a project card before transitions, connected layers, captions and output effects."""
    clip = {**n["video"][index], "start": 0, "transition": None}
    if clip["kind"] == "title" and clip["background"] == "blur":
        clip["title_base"] = _title_base(n["video"], index, timeline.rate(n))
    card = {**n, "video": [clip], "frames": clip["frames"], "overlays": [], "subtitles": [], "filters": None}
    middle = clip["frames"] // 2
    pic, origin = picture_window(card, middle, middle + 1)
    with tempfile.TemporaryDirectory() as tmp:
        pcm = None
        if kinetic.reactive(clip):
            first = round(n["video"][index]["start"] / timeline.rate(n) * sound.RATE)
            pcm = sound.mix(n)[0][first:]
        inputs, filters = graph(pic, origin=origin, tmp=tmp, pcm=pcm)
        text = script(card, []) if clip["kind"] == "title" else None
        draw = ""
        if text:
            (Path(tmp) / "card.ass").write_text(text)
            draw = f"subtitles=filename=card.ass:fontsdir={FONTS},"
        filters += f";[vout]{draw}trim=start_frame={middle - origin}[card]"
        subprocess.run([ffmpeg(), "-v", "error", "-y", *inputs, "-filter_complex", filters, "-map", "[card]",
                        "-frames:v", "1", str(dest)], cwd=tmp, check=True)
    if not dest.is_file():
        raise ValueError(f"could not draw project card for clip {index + 1}")


# --- rendering ---

def speech_of(n: dict, *, require_word_times: bool = False, any_track: bool = False) -> list:
    """The speech a timeline plays, in output order: clips with their sound on and voice tracks, each as
    (name, index, in, out, output start, speed). Both are captioned and checked. When neither says a word, it is the
    talk of a picture on screen, as in a split screen. With `any_track`, all of these count, and songs too."""
    spans, indexes = timeline.times(n), {}
    video = n["video"]

    def index(src):
        if src not in indexes:
            indexes[src] = index_of(src)
        return indexes[src]
    speech = []
    for i, (c, (s, _)) in enumerate(zip(video, spans)):
        if c["kind"] != "clip" or c["mute"] or c["reverse"] or not (idx := index(c["source"])):
            continue
        prev = video[i - 1] if i > 0 else None
        nxt = video[i + 1] if i + 1 < len(video) else None
        a, b, at = c["in"], c["out"], s
        if j := c.get("j_cut"):
            a, at = round(max(0.0, a - j), 6), s - j
        elif prev and (lp := prev.get("l_cut")):
            a, at = round(a + lp, 6), s + lp
        if l := c.get("l_cut"):
            b = round(b + l, 6)
        elif nxt and (jn := nxt.get("j_cut")):
            b = round(b - jn, 6)
        speech.append((f"video clip {i + 1}", idx, a, b, at, c["speed"]))
    shown = []
    for k, a in enumerate(n["audio"], 1):
        voice = any_track or a["role"] == "voice"
        if a.get("lost") or a["loop"] or not (voice or a["role"] == "effect" and timeline.on_screen(n["overlays"], a)) \
                or not (idx := index(a["source"])):
            continue
        if idx.words and not timeline.keeps_audio_timing(a.get("filters")):
            if require_word_times and voice:
                raise ValueError(f"audio {k}: the voice filters cannot reuse indexed word times. Use start, in or speed "
                                 "to place speech, or apply the filters to a new audio file and index it.")
            continue  # inspecting an earlier render, possibly indexed only after encoding
        end = a["in"] + (a["end"] - a["start"]) * a["speed"]
        (speech if voice else shown).append(
            (f"audio {k}", idx, a["in"], round(end, 6) if a.get("anchor") else round(end, 3), a["start"], a["speed"]))
    for k, o in enumerate(n["overlays"], 1):
        if o["kind"] == "media" and not o["still"] and not o["mute"] and (idx := index(o["path"])):
            shown.append((f"overlay {k}", idx, o["in"], round(o["in"] + o["end"] - o["start"], 3), o["start"], 1))
    if any_track or not any(a <= w["s"] < b for _, idx, a, b, *_ in speech for w in idx.words):
        speech += shown
    return sorted(speech, key=lambda x: x[4])


def lost_cues(n: dict) -> list[dict]:
    """Pinned audio cues whose source moment is no longer in the cut or could not be placed."""
    out = []
    for k, a in enumerate(n["audio"], 1):
        if not a.get("lost"):
            continue
        anchor = a.get("anchor") or {}
        src = Path(anchor.get("source") or a["source"]).name
        at_src = anchor.get("at")
        why = anchor.get("reason") or f"{src} at {at_src:g} s does not play in any clip"
        detail = (f"{Path(a['source']).name} is muted because {why}: re-pin it to a moment that stays in the cut, "
                  'remove the track, or replace "pin" with "start"')
        out.append(finding("Sound cue lost its moment", detail, kind="cue_lost", track=f"audio {k}"))
    return out


def timeline_findings(n: dict, speech: list | None = None, captioned: tuple | None = None, placed: bool = True) -> list[dict]:
    """What a timeline gets wrong that can be told without watching it: cut edges that clip a word, a few frames of
    another shot at a clip's edge, lines in another language without subtitles, music joined between bar lines or
    inside a sung line, lost pinned cues, and, unless `placed` is False (a file rendered before framx placed captions
    this way), captions placed where a phone app draws its own text and buttons and text that covers the captions."""
    speech = speech_of(n) if speech is None else speech

    def silent(name, t):
        kind, i = played_by(name)
        return any(x <= t <= y for x, y in n[kind][i].get("mute_at", ()))
    edges = [finding(f'Cut interrupts “{word}”', detail, at + (t - a) / speed, kind="clipped_word", track=name, word=word)
             for first, last, idx, a, b, at, speed in played_through(speech, n)
             for t, word, detail in edit.clipped_edges(idx, a, b) if not silent(name := first if t == a else last, t)]
    own = n.get("caption_file") or {}
    found = edges + flashes(n) + unsubtitled(speech, n["subtitles"] + (own.get("captions") or []) + (own.get("other") or [])) \
        + unspoken(n, speech) + off_the_bar(n) + lost_cues(n)
    if placed:
        found += caption_place(n, *(captioned or _caption_cues(n, speech)))
    return found


FLASH = 0.2  # seconds: a piece of another shot shorter than this flashes by; a longer one reads as a quick cut
CUT = 0.1  # ffmpeg's scene score from which a shot change is a cut (hard_cut)


def hard_cut(path: str, t: float) -> bool:
    """Whether a file's picture changes at once at t, as at a cut: ffmpeg's scene score on the frame nearest t is CUT
    or more. At the cuts that flashed in real clips it was 0.23 to 1; where an index found a shot change in fast
    movement within one shot (arms swept across a crowd), about 0.05."""
    start = max(0.0, t - 0.1)
    log = subprocess.run([ffmpeg(), "-v", "error", "-ss", f"{start:.3f}", "-t", "0.2", "-i", path, "-vf",
                          "select='gte(scene,0)',metadata=print:file=-", "-an", "-f", "null", "-"],
                         capture_output=True, text=True).stdout
    scores = [(abs(start + float(p) - t), float(s)) for p, s in re.findall(r"pts_time:([0-9.]+)\s+lavfi\.scene_score=([0-9.]+)", log)]
    return bool(scores) and min(scores)[1] >= CUT


def flashes(n: dict) -> list[dict]:
    """Clips whose in or out point sits a few frames from a cut in their file, so those frames of the shot before (or
    after) flash by between the clip before and the clip's own shot: in the agent benchmark, a clip that started 0.1 s
    before a talk cut from a wide shot to a close-up flashed three frames of the wide shot. The shot changes come from
    the file's index, each confirmed as a cut in the picture. An edge the picture plays straight through
    (timeline.seamless) or a transition blends is left alone."""
    fps, through, indexes, out = float(timeline.rate(n)), timeline.seamless(n), {}, []
    for j, (c, (a, b)) in enumerate(zip(n["video"], timeline.times(n))):
        if c["kind"] != "clip":
            continue
        if c["source"] not in indexes:
            indexes[c["source"]] = index_of(c["source"])
        idx = indexes[c["source"]]
        changes = [sh["s"] for sh in idx.shots if c["in"] < sh["s"] < c["out"]] if idx else []
        if not changes:
            continue
        f = idx.meta.get("fps") or fps
        nxt = n["video"][j + 1] if j + 1 < len(n["video"]) else None
        hidden = (j in through or bool(c["transition"]), j + 1 in through or bool(nxt and nxt["transition"]))
        for key, change, kept in (("in", changes[0], changes[0] - c["in"]), ("out", changes[-1], c["out"] - changes[-1])):
            head = (key == "in") != c["reverse"]  # where it plays: at the clip's start or at its end
            # the render drops the file's frames before "in", so the piece plays from the first frame after it (the
            # index gives times to the millisecond)
            first = kept - math.floor((kept + 0.001) * f) / f if key == "in" else 0.0
            frames = round(kept / c["speed"] * fps) - round(first / c["speed"] * fps)
            if hidden[0 if head else 1] or frames < 1 or kept / c["speed"] >= FLASH or not hard_cut(c["source"], change):
                continue
            at = a if head else b - kept / c["speed"]
            where, way = ("before", "earlier") if key == "in" else ("after", "later")
            out.append(finding("A few frames of another shot flash by",
                               f'"{key}" {c[key]:.2f} s is {kept:.2f} s {where} {Path(c["source"]).name} cuts to another shot '
                               f"at {change:.2f} s, so {frames} frame{'' if frames == 1 else 's'} of the shot {where} "
                               f"{'flashes' if frames == 1 else 'flash'} by: "
                               f'set "{key}" to {change:.2f}, on the shot change, or {way}, so that shot plays long enough '
                               "to be seen", at, at + kept / c["speed"], kind="flash", track=f"video clip {j + 1}"))
    return out


def played_words(n: dict, speech: list) -> list[tuple]:
    """Every word that plays, in output order, as (start, end, word, index of its file) in output seconds: placed as
    the captions place them (edit.placed)."""
    runs = played_through(speech, n)
    return sorted(((ws, we, w, runs[k][2]) for k, ws, we, w in edit.placed([(i.words, a, b, at, sp) for _, _, i, a, b, at, sp in runs])),
                  key=lambda x: x[0])


def played_by(name: str) -> tuple[str, int]:
    """The track and index of what plays a row of speech_of."""
    kind, k = name.rsplit(" ", 1)
    return {"video clip": "video", "overlay": "overlays"}.get(kind, kind), int(k) - 1


def track_speech(n: dict) -> list[dict]:
    """The words of narration and of pictures that talk on screen, in output seconds, each with the item it moves with."""
    rows = []
    for run in speech_of(n):
        kind, i = played_by(run[0])
        if kind != "video" and (words := played_words(n, [run])):
            rows.append({"kind": kind, "i": i,
                         "words": [{"w": w["w"], "s": round(s, 3), "e": round(e, 3)} for s, e, w, _ in words]})
    return rows


def silenced_words(n: dict) -> list[dict]:
    """The words mute_at silences, in output seconds. Captions still show them."""
    rows, plays = [], {(h.track, h.i): h for h in timeline.heard(n)}
    for name, idx, a, b, *_ in speech_of(n):
        h = plays[played_by(name)]
        for x, y in n[h.track][h.i].get("mute_at", ()):
            rows += [{"w": w["w"], "s": round(h.output(w["on"]), 3), "e": round(h.output(w["off"]), 3), "p": 1.0}
                     for w in idx.words if a <= w["s"] < b and x <= (w["on"] + w["off"]) / 2 <= y]
    return sorted(rows, key=lambda w: w["s"])


def silences(tl: dict) -> list[dict]:
    """When the movie of a timeline is silent on purpose, with the words said there."""
    n = timeline.normalize(tl)
    words = silenced_words(n)
    return [{"start": round(a, 2), "end": round(b, 2), "text": _said(words, a, b)} for a, b in timeline.silenced(n)]


def _said(words, a, b):
    return edit.join(w["w"] for w in words if a <= (w["s"] + w["e"]) / 2 <= b).strip(" ,.;:!?，。；：！？、")


def _muted(n):
    """What the user muted, by its words or else by its place in the file, so that a later cut leaves the names as they are."""
    words, names = silenced_words(n), []
    for h in timeline.heard(n):
        item = n[h.track][h.i]
        for a, b in item.get("mute_at", ()):
            start, end = sorted((h.output(a), h.output(b)))
            if start < end:
                names.append(_said(words, start, end) or f"{Path(item.get('source') or item['path']).name} [{a:g}-{b:g}]")
    return names


def written_words(n: dict, lines: list) -> list[list[dict]]:
    """The words of lines the user wrote, timed by what plays under them (caption_presets.time_lines)."""
    return caption_presets.time_lines(lines, played_words(n, speech_of(n, any_track=True)) if lines else [])


def unspoken(n: dict, speech: list) -> list[dict]:
    """The caption_file's Caption lines whose words are mostly not spoken within 0.6 s of them: a line written from
    other words or times, or left where it was after the edit around it changed. Only lines over speech with a
    transcript are judged; check_video compares the others with what it hears."""
    own = n.get("caption_file") or {}
    played = played_words(n, speech) if own.get("captions") else []
    if not played:
        return []
    from .capcheck import tokens  # capcheck imports this module
    said = [(s, e, set(tokens(w["w"]))) for s, e, w, _ in played]
    known = [(at, at + (b - a) / sp) for _, _, i, a, b, at, sp in played_through(speech, n)  # spans whose transcript has
             if any(w["s"] < b and w["e"] > a for w in i.words)]  # words there (not b-roll indexed without speech)
    out = []
    for s, e, text in own["captions"]:
        if not any(ks < e and ke > s for ks, ke in known):
            continue
        words = tokens(text)
        near = {t for ws, we, got in said if ws < e + 0.6 and we > s - 0.6 for t in got}
        missing = [t for t in words if t not in near]
        if 2 * len(missing) > len(words):
            line = " / ".join(text.splitlines())
            out.append(finding(f"Caption “{line[:40]}” is not what is said",
                               f'wrong caption words: {Path(own["path"]).name} has the Caption line "{line}" at {s:.2f}-{e:.2f} '
                               f"s, but {len(missing)} of its {len(words)} words are not spoken within 0.6 s of it: write it "
                               "again from the word times in the .words.json that render and dry_run write next to the video",
                               s, e, kind="caption_words", line=line))
    return out


def caption_place(n: dict, cues: list, look: dict) -> list[dict]:
    """Captions that caption_style placed under a phone app's own text and buttons (the bottom quarter and right
    edge of a 9:16 frame), captions over text that is already in the picture, and text overlays and waveforms that cover
    the captions while they are up."""
    w, h = n["size"]
    spans = sorted([(s, e) for s, e, _ in cues] + [(s, e) for s, e, _ in n["subtitles"]])
    if not spans:
        return []
    out = []
    if feed(w, h) and (look["bottom"] > 0.74 or look["right"] < 0.12 * w - 1):
        low = look["bottom"] > 0.74
        out.append(finding("Captions sit under the app's buttons",
                           f"caption_style {'position' if low else 'area'} puts the captions "
                           f"{'in the bottom quarter' if low else 'at the right edge'} of the 9:16 frame, where TikTok, "
                           "Reels and Shorts draw the account, description and buttons: give "
                           + ('"position": null for framx\'s placement (null also clears one the user\'s profile keeps), '
                              "or 0.73 or less" if low else '"area": null, or keep its right edge at 0.88 or less'),
                           spans[0][0], spans[-1][1], kind="caption_under_buttons", track="captions"))
    if over := [(s, e) for s, e, bottom in n.get("caption_places") or [] if bottom is None]:
        out.append(finding("Captions cover text in the picture",
                           "they lie over text that is already in the picture at "
                           + ", ".join(f"{s:.1f}-{e:.1f} s" for s, e in over[:4]) + ", …" * (len(over) > 4) + ": "
                           + ('leave out caption_style position, or give null, and framx puts them clear of it'
                              if (n["caption_style"] or {}).get("position") else
                              'framx found no clear place. "caption_safe": true on the shot makes room'),
                           over[0][0], over[-1][1], kind="covers_captions", track="captions", by="picture"))
    top, usual = caption_box(n, look, rows_high(n, look, cues))
    box, high = caption_box(n, look, look["rows"]), usual - top
    unit = min(w, h)
    for k, o in enumerate(n["overlays"], 1):
        if o["kind"] == "waveform":
            top, bottom = o["box"][1], o["box"][1] + o["box"][3]
        elif o["kind"] == "text":
            half = unit * o["size"] * 0.6 * len(o["text"].splitlines() or [""]) / h
            top, bottom = text_y(o, n, box) - half, text_y(o, n, box) + half
        else:
            continue
        hit = [(max(s, o["start"]), min(e, o["end"]), low) for s, e in spans if s < o["end"] and e > o["start"]
               and top < (low := caption_bottom(n, usual, s, e)) and bottom > low - high]
        if not hit:
            continue
        where = (f"sits across the captions, which span {hit[0][2] - high:.2f} to {hit[0][2]:.2f} of the frame's height, at "
                 f"{hit[0][0]:.1f}-{hit[-1][1]:.1f} s: move ")
        if o["kind"] == "waveform":
            out.append(finding("Waveform covers the captions", f"the waveform, overlay {k}, {where}its box clear of them",
                               hit[0][0], hit[-1][1], kind="covers_captions", by="waveform"))
        else:
            out.append(finding("Text covers the captions",
                               f"text overlay {k} (“{o['text'][:40]}”) {where}it with "
                               '"position": "top", "bottom" or [x, y] clear of them, or move the captions with caption_style '
                               "position", hit[0][0], hit[-1][1], kind="covers_captions", by="text"))
    return out


def played_through(speech: list, n: dict) -> list:
    """Speech spans joined where clips play their sound straight on (timeline.sound_runs), or where a voice track
    carries a clip's speech across a cutaway: the mix plays them as one stretch, so the seam is no cut and no caption
    break. Each span as (first clip, last clip, index, in, out, output start, speed)."""
    run_of = {k: r[0] for r in timeline.sound_runs(n) for k in r}
    tol = 1 / float(timeline.rate(n)) + 0.001
    out, open_run = [], {}
    for what, idx, a, b, at, speed in speech:
        k = int(what.rsplit(" ", 1)[1]) - 1 if what.startswith("video clip ") else None
        r = run_of.get(k)
        if r is not None and r in open_run:
            j = open_run[r]
            first, _, pidx, pa, _, pat, psp = out[j]
            out[j] = (first, what, pidx, pa, b, pat, psp)
            continue
        if k is None:  # an L-cut continuation voice track joins the clip span it picks up from
            match = next((j for j in range(len(out) - 1, -1, -1)
                          if out[j][1].startswith("video clip ") and out[j][2].source == idx.source
                          and abs(out[j][6] - speed) < 1e-6 and abs(a - out[j][4]) <= 0.002 + 1e-9
                          and abs(at - (out[j][5] + (out[j][4] - out[j][3]) / out[j][6])) <= tol), None)
            if match is not None:
                first, _, pidx, pa, _, pat, psp = out[match]
                out[match] = (first, what, pidx, pa, b, pat, psp)
                continue
        if r is not None:
            open_run[r] = len(out)
        out.append((what, what, idx, a, b, at, speed))
    return out


def problems(n: dict, speech: list | None = None, captioned: tuple | None = None) -> list[str]:
    return [issue["detail"] for issue in timeline_findings(n, speech, captioned)]


def taste(n: dict) -> dict:
    """The choices of a timeline that carry over to the next video: how captions look, whether crops follow
    their subject, how the music sits (comes up between the voices, fades out), beat snapping, and how the whole
    sounds, opens and closes."""
    crops = [c for c in n["video"] if c["kind"] == "clip" and c["fit"] == "crop" and not c.get("camera")]
    music = [a for a in n["audio"] if a["role"] == "music"]
    return {"caption_style": n.get("caption_style"),
            "reframe": ("follow" if any(c["focus"] == "follow" for c in crops) else "still") if crops else None,
            "duck": bool(music[0]["duck"]) if music else None,
            "music_fade": music[0]["fade_out"] if music else None,
            "snap": n["snap"]["to"] if n.get("snap") else None,
            "loudness": n["loudness"] or False, "voice_clean": bool(n.get("voice_clean")),
            "fade_in": n["fade_in"], "fade_out": n["fade_out"]}


def unsubtitled(speech: list, subtitles: list) -> list[dict]:
    """Lines in another language that play with no subtitle over them: captions leave them out."""
    out = []
    for what, i, a, b, at, speed in speech:
        for s in i.sentences:
            if s.get("lang") and s["s"] < b and s["e"] > a:
                t0, t1 = at + (max(s["s"], a) - a) / speed, at + (min(s["e"], b) - a) / speed
                if t1 - t0 >= 0.5 and not any(x[0] < t1 and x[1] > t0 for x in subtitles):
                    lang = edit.language(s["lang"])
                    out.append(finding(f"{lang} speech needs a subtitle",
                                       f"{lang} speech at {t0:.2f}-{t1:.2f} s has no subtitle "
                                       f"(\"{s['text'][:60]}\"): add one to the timeline's subtitles, in English", t0, t1,
                                       kind="missing_subtitle", track=what, language=s["lang"]))
    return out


def off_the_bar(n: dict) -> list[dict]:
    """Music that starts or stops between bar lines without a fade: a join in the middle of a bar is heard."""
    from . import sound
    out = []
    for k, a in enumerate(n["audio"], 1):
        if a["role"] != "music" or not timeline.keeps_audio_timing(a.get("filters")):
            continue
        try:
            m = sound.music(a["source"])
        except (OSError, RuntimeError, ValueError):
            continue
        bars = np.array(m["bars"])
        if len(bars) < 2:
            continue
        gap = float(np.median(np.diff(bars))) / (m["meter"] or 4)
        off = lambda t: float(np.min(np.abs(bars - t)))
        span = (a["end"] - a["start"]) * a["speed"]
        cycle = m["duration"] - a["in"]
        if a["loop"] and cycle > 0 and span > cycle:
            rem = span % cycle
            stop = m["duration"] if rem < 1e-6 else a["in"] + rem
        else:
            stop = a["in"] + span
        if a["in"] > 0.5 and a["fade_in"] < 0.3 and off(a["in"]) > max(0.06, 0.15 * gap):
            near = float(bars[np.argmin(np.abs(bars - a["in"]))])
            out.append(finding("Music starts between bars",
                               f"enters the song at {a['in']:.2f} s, between bar lines (nearest bar {near:.2f} s): "
                               "start on a bar, or fade in", a["start"], kind="music_off_bar", track=f"audio {k}", edge="start"))
        natural = (m["last_sound"] or m["duration"]) - stop < 0.5
        sung = index_of(a["source"])  # a song with words: a join inside a sung phrase is heard however it sits on the bar
        if sung and sung.words:
            ws = sung.words
            def breath(t):  # between two sung words with a pause of a quarter second or more
                k = next((k for k, x in enumerate(ws) if x["s"] > t), len(ws))
                prev, nxt = (ws[k - 1] if k else None), (ws[k] if k < len(ws) else None)
                return not (prev and prev["e"] > t) and (not prev or not nxt or nxt["s"] - prev["e"] >= 0.25)
            for t, which in ((a["in"], "enters"), (stop, "leaves")):
                if (t > 0.5 if which == "enters" else not natural) and not breath(t):
                    good = [float(b) for b in bars if abs(b - t) <= 4 and breath(b)]
                    near = min(good, key=lambda b: abs(b - t)) if good else None
                    said = " ".join(x["w"] for x in ws if t - 2 < x["s"] < t + 2)[:60]
                    detail = (f"{which} the song at {t:.2f} s in the middle of a sung phrase (\"{said}\")"
                              + (f": the nearest bar line in a breath is {near:.2f} s" if near is not None else
                                 ": join in a breath between phrases"))
                    out.append(finding("Music cuts into a sung phrase", detail, a["start"] if which == "enters" else a["end"],
                                       kind="music_mid_phrase", track=f"audio {k}"))
        if not natural and a["fade_out"] < 0.3 and off(stop) > max(0.06, 0.15 * gap):
            near = float(bars[np.argmin(np.abs(bars - stop))])
            out.append(finding("Music ends between bars",
                               f"leaves the song at {stop:.2f} s, between bar lines (nearest bar {near:.2f} s): "
                               "end on a bar, or fade out", a["end"], kind="music_off_bar", track=f"audio {k}", edge="end"))
    return out


HISTORY_LIMIT = 20  # previous timeline snapshots kept per rendered output for Revert


def _snapshot(rec: dict, seq: int) -> dict:
    tl = rec["timeline"]
    st = rec.get("settings") or {}
    snap = {"id": f"v{seq}", "time": rec.get("rendered_at") or time.time(), "by": rec.get("by") or "agent",
            "duration": round(float(tl["duration"]), 2),
            "size": st.get("size") or f"{tl['size'][0]}x{tl['size'][1]}",
            "clips": len(tl.get("video") or []), "request": rec["request"], "outside": rec.get("outside")}
    sequences = []
    for track, layer, item in (
        *((f"video clip {i + 1}", "video", c) for i, c in enumerate(tl.get("video") or ())),
        *((f"overlay {i + 1}", "overlay", o) for i, o in enumerate(tl.get("overlays") or ())),
    ):
        if s := item.get("sequence"):
            entry = {
                "track": track, "layer": layer,
                "pattern": s["pattern"], "start_number": s["start_number"],
                "count": s["count"], "fps": s["fps"], "identity": s["identity"],
            }
            if lk := item.get("link"):
                entry.update(id=lk["id"], take=lk["take"], stage=lk["stage"])
            sequences.append(entry)
    if sequences:
        snap["sequences"] = sequences
    if shots := records.snapshot_shots(tl):
        snap["shots"] = shots
    return snap


def _speaks(tl: dict) -> bool:
    """Whether a timeline has narration, or footage with its sound on whose words are known."""
    rows = lambda track: [x for x in tl.get(track) or [] if isinstance(x, dict)]
    heard = [c for c in rows("video") if not (c.get("mute") or c.get("reverse"))] + [o for o in rows("overlays") if o.get("mute") is False]
    return any(a.get("role") == "voice" for a in rows("audio")) or any(
        (idx := index_of(str(Path(x["source"]).expanduser().resolve()))) and idx.words
        for x in heard if x.get("source") and "at" not in x)


def with_defaults(tl: dict, kept: dict) -> tuple[dict, dict]:
    """The timeline with the settings the user keeps (feedback.defaults) wherever it says nothing, and those it took."""
    tl, applied, kept = dict(tl), {}, {} if tl.get("codec") == "copy" else dict(kept)  # copied streams stay as they are
    if tl.get("caption_file") and tl.get("captions") is not True:  # the agent's own script captions the video
        tl["captions"] = False
        kept.pop("caption_style", None)
    if (kept.get("captions") or kept.get("voice_clean")) and not _speaks(tl):  # nothing to caption or to clean
        kept = {k: v for k, v in kept.items() if k not in ("captions", "voice_clean")}
    for field in feedback.DEFAULTABLE:
        if field in kept and tl.get(field) is None:
            tl[field] = applied[field] = kept[field]
    own, style = tl.get("caption_style"), kept.get("caption_style")
    if isinstance(own, dict) and isinstance(style, dict) and own is not style:  # the agent's keys over the user's look
        extra = {k: v for k, v in style.items() if k not in own and k not in timeline.PER_VIDEO and v is not None}
        if extra:
            tl["caption_style"], applied["caption_style"] = {**extra, **own}, extra
    if look := kept.get("title_style"):
        titles = [timeline.styled(o, look) if isinstance(o, dict) and o.get("text") else o for o in tl.get("overlays") or []]
        if titles != (tl.get("overlays") or []):
            tl["overlays"], applied["title_style"] = titles, look
    clips = [c for c in tl.get("video") or [] if isinstance(c, dict)]
    if kept.get("reframe") and tl.get("focus") is None and not any(c.get("focus") for c in clips) \
            and not (clips and all(c.get("camera") for c in clips)):  # a camera clip frames itself
        tl["focus"] = "follow" if kept["reframe"] == "follow" else [0.5, 0.5]
        applied["reframe"] = kept["reframe"]
    is_music = lambda a: isinstance(a, dict) and a.get("pin") is None and a.get("role", "music") == "music"
    for field, key in (("duck", "duck"), ("music_fade", "fade_out")):
        if field in kept and any(is_music(a) and key not in a for a in tl.get("audio") or []):
            tl["audio"] = [{**a, key: kept[field]} if is_music(a) and key not in a else a
                           for a in tl["audio"]]
            applied[field] = kept[field]
    if "music" in kept and any(is_music(a) and "gain" not in a and a.get("under") is None
                               for a in tl.get("audio") or []):
        tl["audio"] = [{**a, "under": kept["music"]} if is_music(a) and "gain" not in a
                       and a.get("under") is None else a for a in tl["audio"]]
        applied["music"] = kept["music"]
    return tl, applied


def _caption_words(idx, start, end, speed, cancel):
    """Find Chinese and Japanese phrase pauses that Whisper included in adjacent word timestamps."""
    if idx.meta.get("language") not in ("zh", "yue", "ja"):
        return idx.words
    from .index import HOP, energy_db
    from .media import SR

    words = [w for w in idx.words if w.get("on", w["s"]) >= start - 0.05 and w.get("off", w["e"]) <= end + 0.05]
    # A quiet interval must last 300 ms in playback. Search near a boundary, allowing
    # 120 ms of alignment error before it and 160 ms into the following token.
    required = math.ceil(0.30 * speed / HOP)
    levels = None
    for i in range(1, len(words)):
        prev, word = words[i - 1], words[i]
        if word["s"] - prev["e"] > 0.6 * speed:
            continue  # caption_rows already starts a new phrase here
        first = max(0, round((prev["e"] - 0.12 - start) / HOP))
        at = max(0, round((word["s"] - start) / HOP))
        last = min(at + 16, round((word["e"] - 0.08 - start) / HOP) - required)
        if first > last:
            continue
        if levels is None:
            audio = sound.decode(idx.source, start, end - start, rate=SR, channels=1, cancel=cancel)
            levels = energy_db(audio[:, 0])
        window = levels[first:last + required]
        if len(window) < required:
            continue
        # Compare with the local speaking level so a quiet recording or a sustained
        # vowel alone does not introduce a break.
        nearby = levels[max(0, at - 100):at + 100]
        if len(nearby):
            quiet = window < np.percentile(nearby, 80) - 15
            if np.lib.stride_tricks.sliding_window_view(quiet, required).all(axis=1).any():
                words[i] = {**word, "caption_pause": True}
    return words


def _caption_cues(n, speech, grouped=False, cancel=None) -> tuple[list, dict]:
    """The captions a timeline burns in, each as (start, end, rows) with its words timed, and how they look: the
    speech, or the written lines when a word effect plays on them. With `grouped`, how framx groups the spoken words
    into captions also when the timeline's captions are off."""
    look = caption_look(n, spoken_cjk(speech))
    if n["captions"] is False and not grouped:
        if not timeline.by_word(n):
            return [], look
        segments = [(words, words[0]["s"], words[-1]["e"], words[0]["s"], 1) for words in written_words(n, n["subtitles"])]
        return edit.caption_rows(segments, look["max_chars"], rows=2, keywords=look["keywords"], written=True), look
    if n.get("caption_words"):
        segments = [(n["caption_words"], 0, n["duration"], 0, 1)]
    else:
        segments = [(_caption_words(idx, a, b, speed, cancel), a, b, at, speed)
                    for _, _, idx, a, b, at, speed in played_through(speech, n)]
    cues = edit.caption_rows(segments, look["max_chars"], rows=2, keywords=look["keywords"])
    # The last requested out-point can round down to a whole video frame. A sidecar must
    # finish inside the delivered movie, including at fractional frame rates.
    end = _last_ms(n)
    return [(s, min(e, end), rows) for s, e, rows in cues if s < end], look


def _placed_captions(n, speech, before=None, report=None, cancel=None) -> tuple[list, dict]:
    """_caption_cues, and where the lines go that would cover text in the picture (n["caption_places"]). A movie saved before framx
    looked for such text keeps its captions in their place."""
    from . import screen_text
    cues, look = _caption_cues(n, speech, cancel=cancel)
    was = before and before["timeline"]
    if (cues or n["subtitles"]) and not (was and "caption_places" not in was and (before.get("cues") or was.get("subtitles"))
                                         and all(was.get(key) == n[key] for key in ("size", "caption_style"))):
        try:
            n["caption_places"] = screen_text.places(n, cues, look, cancel, report or (lambda share: None))
        except (OSError, RuntimeError):  # without Apple's compiler, for example
            pass
    return cues, look


def _last_ms(n):
    return math.floor(n["frames"] * 1000 / timeline.rate(n)) / 1000


def words_of(out: Path, n: dict, played: list, grouped: list) -> dict:
    """What <output stem>.words.json holds: every word that plays (played_words), at its time in the output, with its
    file (an index into sources) and its start there ("at", what fix_words takes), "lang" on a word in another
    language; and how framx groups the words into captions at the timeline's caption_style, each row's words timed
    as in "words". Times in seconds, to the millisecond."""
    sources = list(dict.fromkeys(idx.source for *_, idx in played))
    end = _last_ms(n)
    r = lambda t: min(end, round(t, 3))
    return {"output": str(out), "size": n["size"], "duration": n["duration"], "sources": [] if n.get("caption_words") else sources,
            "words": n.get("caption_words") or [{"w": w["w"], "s": r(s), "e": r(e), "src": sources.index(idx.source), "at": round(w["s"], 3),
                       **({"lang": w["lang"]} if w.get("lang") else {})} for s, e, w, idx in played],
            "cues": [{"s": s, "e": e, "rows": [[{"w": x[2], "s": r(x[0]), "e": r(x[1])} for x in row] for row in rows]}
                     for s, e, rows in grouped]}


def plain(cues: list) -> list:
    """Timed caption rows as (start, end, text), a cue's rows on lines of their own: what the record and .srt keep."""
    return [(s, e, "\n".join(edit.join(w[2] for w in row).strip() for row in rows)) for s, e, rows in cues]


def subtitle_lines(n, spoken):
    """The same SRT for the movie and project. Only spoken cues belong in the speech check."""
    end = _last_ms(n)
    lines = [(s, min(e, end), text) for s, e, text in [*spoken, *n["subtitles"]] if s < min(e, end)]
    if spoken and n["subtitles"] and (n.get("caption_style") or {}).get("preset") == "bilingual-stack":
        return caption_presets.stacked_lines(lines[:len(spoken)], lines[len(spoken):])
    return sorted(lines)


def previous_srt(movie, record, writing):
    """Only replace or remove an SRT that still matches what framx wrote."""
    path = movie.with_suffix(".srt")
    if not os.path.lexists(path):
        return False
    expected = (record or {}).get("srt_hash")
    if not expected and record and record.get("cues"):  # older renders wrote only recorded speech
        expected = _digest(edit.srt(record["cues"]))
    if not expected and not writing:
        return False
    if expected and not path.is_symlink() and path.is_file():
        try:
            if expected == _digest(path.read_text()):
                return True
        except (OSError, UnicodeError):
            pass
    raise ValueError(f"{path.name} was edited elsewhere or belongs to another file. "
                     "Choose a new movie name or move the subtitle file before saving.")


def feed(w: int, h: int) -> bool:
    """A full-screen phone frame (9:16 and near it), where TikTok, Reels and Shorts draw their own text and buttons."""
    return h >= 1.6 * w


def picture_graph(n, pic, origin, captioned, preview_frames, tmp, cancel=None, pcm=None):
    """Shared output clock, compositing and lettering for exports and sampled previews."""
    first, end = preview_frames or (0, n["frames"])
    cues, look = captioned
    text = script(n, *captioned)
    words = ([f"subtitles=filename=text.ass:fontsdir={FONTS}"] if text else []) \
        + (["subtitles=filename=own.ass"] if n.get("caption_file") else [])  # the agent's own script, over framx's text
    above = any(o.get("above_captions") for o in pic["overlays"])  # then graph draws the words under those overlays
    ins, filters = graph(pic, caption_box(n, look, look["rows"]) if cues or n["subtitles"] else None, origin=origin,
                         text=words if above else (), tmp=tmp, cancel=cancel, pcm=pcm)
    if text:
        (Path(tmp) / "text.ass").write_text(text)
    if n.get("caption_file"):
        own = Path(n["caption_file"]["path"]).read_text(encoding="utf-8-sig")
        (Path(tmp) / "own.ass").write_text(own if "ycbcr matrix:" in own.lower() else f"{own}\n[Script Info]\n{RGB}\n")
    post = [] if above else words
    if n["fade_in"]:
        post.append(f"fade=t=in:st=0:d={n['fade_in']:g}")
    if n["fade_out"]:
        post.append(f"fade=t=out:st={max(0.0, n['duration'] - n['fade_out']):.3f}:d={n['fade_out']:g}")
    if n["filters"]:
        # Restore the timeline clock before counting frames. A low-rate filter can round
        # away part of the last frame interval, so hold its last picture to the edit's end.
        post += [str(n["filters"]), f"fps={n['fps']}:start_time=0", "tpad=stop_mode=clone:stop=-1",
                 f"tpad=stop={end}"]
    if preview_frames:
        post += [f"trim=start_frame={first - origin}:end_frame={end - origin}", "setpts=PTS-STARTPTS"]
    else:
        post.append(f"trim=end_frame={end}")
    filters += f";[vout]{','.join(post + [bt709()])}[outv]"
    return ins, filters


def _patch_titles(filters, source, n, regions, colours):
    """Restore old text and draw new text from the clean graph over the verified first cut."""
    w, h = n["size"]
    fps = float(timeline.rate(n))
    # Decode the old movie once. Each patch comes from the same, fully composited new picture.
    graph = [filters, "[outv]split=2[oldbox][newbox]", f"[{source}:V:0]setpts=PTS-STARTPTS{colours},{bt709()}[base0]"]
    for i, (label, region) in enumerate(zip(("oldbox", "newbox"), regions, strict=True)):
        x, y, width, height, start, end = region
        # Expand the measured region by two pixels, rounding out to 4:2:0 chroma boundaries.
        right, bottom = min(w, (x + width + 3) // 2 * 2), min(h, (y + height + 3) // 2 * 2)
        x, y = max(0, (x - 2) // 2 * 2), max(0, (y - 2) // 2 * 2)
        graph.append(f"[{label}]crop={right-x}:{bottom-y}:{x}:{y}[patch{i}]")
        graph.append(f"[base{i}][patch{i}]overlay={x}:{y}:eof_action=endall:format=yuv420:"
                     f"enable='between(t,{(start-.5)/fps:.9f},{(end-.5)/fps:.9f})'[base{i+1}]")
    return ";".join(graph)


def _no_soundtrack(n):
    """Don't synthesize an AAC stream when no source contributes sound."""
    return not (n["audio"]
                or any(c["kind"] == "clip" and not c["mute"] for c in n["video"])
                or any(o["kind"] == "media" and not o["still"] and not o["mute"] for o in n["overlays"]))


def _encode_default(args, tmp, err_path, dur_us, report, cancel, file_limit):
    report(0.2, "encoding video")
    delivered = 0
    last_report = time.monotonic()
    with err_path.open("w") as err_file, subprocess.Popen(
        args, stdout=subprocess.PIPE, stderr=err_file, text=True, cwd=tmp
    ) as proc:
        try:
            assert proc.stdout is not None
            for line in proc.stdout:
                if cancel and cancel.is_set():
                    proc.terminate()
                    try:
                        proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=2)
                    raise RuntimeError("render cancelled")
                if line.startswith("frame="):
                    delivered = int(line.split("=", 1)[1])
                if line.startswith("out_time_us="):
                    raw_us = line.split("=", 1)[1].strip()
                    if raw_us.lstrip("-").isdigit():
                        now = time.monotonic()
                        if now - last_report >= 1.0:
                            span = .55 if file_limit else .75
                            frac = min(.2 + span, .2 + span * max(0, int(raw_us)) / dur_us)
                            report(frac, "encoding video")
                            last_report = now
            code = proc.wait()
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=2)
    if code:
        err_txt = err_path.read_text(errors="replace") if err_path.exists() else ""
        raise RuntimeError(f"ffmpeg failed: {err_txt[-800:]}")
    return delivered


def _encode(n: dict, out: Path, captioned: tuple[list, dict], draft: bool, report=lambda frac, msg: None,
            cancel: threading.Event | None = None, preview_frames=None, *,
            copy_picture=None, copy_mix=None, copy_from=None, title_regions=(), file_limit=None, edit_points=False,
            size_reference=None, silent=False) -> dict:
    out = Path(out).expanduser().resolve()
    report(0.05, "building timeline graph")
    if cancel and cancel.is_set():
        raise RuntimeError("render cancelled")
    first, end = preview_frames or (0, n["frames"])
    pic, origin = picture_window(n, first, end) if preview_frames else (n, 0)
    with tempfile.TemporaryDirectory() as tmp:
        # Reactive art needs the same full-clock PCM that goes to the encoder.
        # A text-only revision may still copy the known-good encoded sound.
        waves = [o["waveform"] for o in pic["overlays"] if o["kind"] == "waveform"]
        pcm, tracks, preview = None, None, None
        if not copy_picture and any(kinetic.reactive(c) for c in pic["video"]):
            if preview_frames or copy_mix:
                preview = sound.preview_pcm(n, Path(tmp), "voices" in waves, cancel=cancel)
                pcm = np.memmap(preview[0], dtype="<f4", mode="r").reshape(-1, 2)
            else:
                tracks = sound.mix(n, voices="voices" in waves, cancel=cancel)
                pcm = tracks[0]
        skip = []
        if copy_from is not None:  # the copied streams are one range of a longer movie
            from . import smart_copy
            skip = smart_copy.seek(copy_from, timeline.rate(n))
        if copy_picture:
            ins = copy_picture if isinstance(copy_picture, list) else [*skip, "-i", str(copy_picture)]
        else:
            ins, filters = picture_graph(n, pic, origin, captioned, preview_frames, tmp, cancel=cancel, pcm=pcm)
        report(0.12, "mixing sound")
        if cancel and cancel.is_set():
            raise RuntimeError("render cancelled")
        raw = ["-f", "f32le", "-ar", str(sound.RATE), "-ac", "2"]
        k = sum(1 for a in ins if a == "-i")
        audio_filters = []
        if copy_mix:
            prior, stats = copy_mix
            sounds = [*skip, "-i", str(prior)]
            if title_regions:
                filters = _patch_titles(filters, k, n, title_regions, named(probe(prior)))
        elif silent:
            sounds, stats = [], {}
        elif preview_frames:
            mixfile, voicefile, method = preview or sound.preview_pcm(n, Path(tmp), "voices" in waves, cancel=cancel)
            stats = {"mix": method}
            sounds = raw + ["-i", str(mixfile)] if waves else []
            if "voices" in waves:
                sounds += raw + ["-i", str(voicefile)]
            k += sounds.count("-i")
            fps = timeline.rate(n)
            a, b = (round(t / fps * sound.RATE) for t in (first, end))
            sounds += raw + ["-skip_initial_bytes", str(a * 8), "-i", str(mixfile)]
            audio_filters = ["-af", f"atrim=end_sample={b - a}"]
        else:
            mixed, stats, *voices = tracks or sound.mix(n, voices="voices" in waves, cancel=cancel)
            mixed.tofile(Path(tmp) / "mix.f32")
            sounds = raw + ["-i", "mix.f32"]
            if voices:
                voices[0].tofile(Path(tmp) / "voices.f32")
                sounds += raw + ["-i", "voices.f32"]
        out.parent.mkdir(parents=True, exist_ok=True)
        part = out.with_name(f".{out.stem}.{os.getpid()}.{threading.get_ident()}.tmp{out.suffix}")
        err_path = Path(tmp) / "ffmpeg.err"
        try:
            sequences = [item["sequence"] for item in (*n["video"], *n["overlays"]) if "sequence" in item]
            lossless = preview_frames and out.suffix.lower() == ".mov"
            # Keep fine texture in a master that may be resized or edited again.
            # An explicit byte limit still takes precedence in file_size.fit.
            hevc = n.get("codec") == "hevc" and not draft and not preview_frames
            crf = "28" if draft else "21" if hevc else "17"
            if title_regions:
                # High-detail first cuts need more bits to preserve their texture across a second encode.
                pixels = n["frames"] * math.prod(n["size"])
                density = Path(prior).stat().st_size * 8 / pixels
                crf = "12" if density >= .25 else "13" if density >= .16 else "14"
            video_quality = ["-qp", "0"] if lossless else ["-crf", crf]
            if edit_points and not (lossless or copy_picture or draft):
                from . import smart_copy
                video_quality += smart_copy.encoder_options(n, first)
            audio_codec = ["-c:a", "pcm_f32le"] if lossless else ["-c:a", "aac", "-b:a", "160k"]
            # Trellis and a longer look ahead make veryfast at CRF 17 look like fast at CRF 18, in about half the time.
            codec = (["libx265", "-tag:v", "hvc1", "-x265-params", "log-level=error:pools=4", "-preset", "fast"] if hevc else
                     ["libx264", "-preset", "ultrafast"] if draft else
                     ["libx264", "-preset", "veryfast", "-trellis", "1", "-rc-lookahead", "20"])
            picture = ["-map", "0:v:0", "-c:v", "copy"] if copy_picture else [
                "-filter_complex", filters, "-map", "[base2]" if title_regions else "[outv]", "-c:v", *codec,
                "-pix_fmt", "yuv420p"]
            audio = ["-c:a", "copy"] if copy_mix else [*audio_codec, "-ar", "48000"]
            graph_args = [ffmpeg(), "-nostdin", "-v", "error", *(["-xerror"] if sequences else []),
                          "-y", *ins, *sounds, *picture]
            if silent or not preview_frames and _no_soundtrack(n):
                mux = ["-an", "-movflags", "+faststart"]
                stats = {**stats, "omitted": True}
            else:
                mux = ["-map", f"{k}:a:0", *audio, "-movflags", "+faststart", *audio_filters]
            if copy_from is not None:
                # Drop later pictures by display time. A -frames limit also takes the last partial sound packet.
                last = float((n["frames"] - Fraction(1, 2)) / timeline.rate(n))
                mux += ["-bsf:v", f"noise=drop=gte(pts*tb\\,{last:.6f})", "-t", f"{float(n['frames'] / timeline.rate(n)):.6f}"]
            args = [*graph_args, *([] if copy_picture else video_quality), *mux, "-progress", "pipe:1", "-nostats", str(part)]
            dur_us = max(1.0, float((end - first) / timeline.rate(n)) * 1_000_000.0)
            if size_reference is None:
                delivered = _encode_default(args, tmp, err_path, dur_us, report, cancel, file_limit)
                if delivered != end - first and (preview_frames or sequences):
                    raise RuntimeError(f"ffmpeg delivered {delivered} of {end - first} requested frames")
            if file_limit:
                file_size.fit(part, file_limit, graph_args, mux, dur_us / 1_000_000, tmp, report, cancel,
                              reference=size_reference)
            for seq in sequences:
                sequence.check_current(seq)
            if preview_frames and not silent:
                try:
                    os.link(part, out)
                except FileExistsError:
                    raise ValueError("a range preview needs a new output file") from None
            else:
                part.replace(out)
            report(0.98, "finalising output")
        finally:
            part.unlink(missing_ok=True)
    return stats


def _preview_spellings(speech, fixes):
    indexes = {idx.source: idx for _, idx, *_ in speech}
    for fix in fixes:
        idx = indexes.get(str(Path(fix["source"]).expanduser().resolve()))
        k, text = int(fix["k"]), " ".join(str(fix["text"]).split())
        if idx and text and 0 <= k < len(idx.words):
            idx.words[k] = {**idx.words[k], "w": text, "src": "user"}


def frame_range(n, bounds):
    if not isinstance(bounds, (tuple, list)) or len(bounds) != 2 or any(type(i) is not int for i in bounds) \
            or not 0 <= bounds[0] < bounds[1] <= n["frames"]:
        raise ValueError(f"preview_frames needs [start, end) in output frames between 0 and {n['frames']}")
    return tuple(bounds)


def render_preview(tl: dict, out: Path, fixes: list, preview_frames=None, *, prev=None, cancel=None) -> dict:
    """Encode the draft and map its playback times to the edited source recordings."""
    tl, _ = with_defaults(tl, {})
    n = timeline.normalize(tl)
    bounds = frame_range(n, preview_frames) if preview_frames is not None else None
    speech = speech_of(n, require_word_times=n["captions"] is not False)
    _preview_spellings(speech, fixes)
    _encode(n, out, _placed_captions(n, speech, prev, cancel=cancel), draft=True, preview_frames=bounds, cancel=cancel)
    res = {"spans": timeline.times(n), **({"preview_frames": list(bounds), "fps": n["fps"]} if bounds else {}),
           "sourceStarts": [c["in"] if c["kind"] == "clip" and not c["mute"] and not c["reverse"] else None
                            for c in n["video"]]}
    if shots := records.status(n, prev=prev, check_prev_identity=False):
        res["shots"] = shots
    return res


def draft_sheet(n, captioned, indices, report, cancel):
    """Use the exact normalized plan, including profile defaults and computed caption breaks."""
    from . import media

    n = smooth.sketch(n)
    with tempfile.TemporaryDirectory(prefix="framx-samples-") as folder:
        cells = []
        fps = timeline.rate(n)
        for i, k in enumerate(indices):
            media.check_cancel(cancel)
            report(.1 + .8 * i / len(indices), f"Previewing frame {k}")
            path = Path(folder) / f"{i}.mp4"
            _encode(n, path, captioned, True, preview_frames=(k, k + 1), cancel=cancel)
            cells.append((str(path), 0, f"{float(k/fps):.3f} s"))
        return media.grid(cells, cols=min(3, len(indices)), row_height=320, cancel=cancel)


def review_settings(tl, n, captions, music):
    simple = timeline.cuts_of(n)
    card = n["video"][-1] if n["video"][-1]["kind"] == "title" else None  # an end card is a title that closes the video
    w, h = n["size"]
    own = n.get("caption_file")
    return {"cuts": simple[1] if simple else None, "captions": captions, "caption_file": own and Path(own["path"]).name,
            "size": f"{w}x{h}",
            "fit": "auto" if tl.get("fit") == "auto" else n["video"][0]["fit"], "focus": tl.get("focus"), "end_card": card["title"] if card else [],
            "length": tl.get("length"), "purpose": n["purpose"], "music": music,
            "clips": [timeline.name_of(c) for c in n["video"]],
            "transitions": [f"{c['transition']['type']} {c['transition']['frames'] / float(timeline.rate(n)):.2f} s into "
                            f"{timeline.name_of(c).split(' [')[0]}" for c in n["video"] if c["transition"]],  # by file: trims and moves leave it
            "sound": [Path(a["source"]).name for a in n["audio"]],
            "text": [o["text"] for o in n["overlays"] if o["kind"] == "text"],  # what review compares against
            "text_looks": [{**{k: o[k] for k in timeline.TITLE_KEYS}, "background": o["background"] or "none",
                            **({"size": None} if timeline.is_label(o) or "panel" in o else {})}
                           for o in n["overlays"] if o["kind"] == "text"],
            **({"muted": muted} if (muted := _muted(n)) else {}), **taste(n)}


def _movies() -> Path:
    """The record of every movie framx published, filed by the movie's length in bytes."""
    folder = cache_dir() / "movies"
    if not folder.exists():  # the first look after an update files the movies rendered before it
        folder.mkdir(parents=True, exist_ok=True)
        for rec in (cache_dir() / "renders").glob("*.json"):
            try:
                remember_movie(rec, json.loads(rec.read_text()))
            except (OSError, ValueError):
                continue
    return folder


def remember_movie(rec, data):
    """File a published movie's record under its length, so a renamed, moved or copied file can find its edit."""
    if not data.get("movie_hash") or not data.get("output") or rec != record_path(data["output"]):
        return
    try:
        stat = Path(data["output"]).stat()
        if stat.st_mtime_ns == data.get("mtime"):
            write_json(_movies() / f"{stat.st_size}-{data['movie_hash'][:16]}.json",
                            {k: v for k, v in data.items() if k != "history"})
    except OSError:
        pass  # Auxiliary cache failure must not roll back the movie or its history.


def moved_record(path):
    """The edit behind a renamed, moved or copied movie, found by its exact bytes. A copy of an earlier version finds
    that version. The original's record stays as it is, and this gives no right to render over the file."""
    path = Path(path)
    try:
        stat = path.stat()
        if rendered_here(path):
            return None
        filed = list(_movies().glob(f"{stat.st_size}-*.json"))
        digest = _movie_hash(path) if filed else ""
        data = next((json.loads(f.read_text()) for f in filed if f.stem.endswith(digest[:16])), None)
        if not data or data["movie_hash"] != digest:
            return None
        original = record_path(data["output"])
        try:  # its own record also has the versions, unless a newer movie took its place
            now = json.loads(original.read_text())
            data = now if now.get("movie_hash") == digest and not now.get("outside") else data
        except (OSError, ValueError):
            pass
        return {**data, "output": str(path), "mtime": stat.st_mtime_ns,
                **({"renamed": data["output"]} if original != record_path(path) else {})}
    except (OSError, ValueError, KeyError):
        return None


def has_edit(path):
    return record_path(path).is_file() or moved_record(path) is not None


def saved_movies(likely):
    """The records of movies that are still as framx wrote them. `likely` reads each record's text first, since parsing
    them all takes longer."""
    for path in (cache_dir() / "renders").glob("*.json"):
        try:
            text = path.read_bytes()
            if not likely(text):
                continue
            rec = json.loads(text)
            if all(rec[k] for k in ("request", "timeline", "rendered_at")) and rec["mtime"] == Path(rec["output"]).stat().st_mtime_ns:
                yield rec
        except (OSError, ValueError, KeyError):
            continue  # the movie moved, or a much older framx made it


def save_record(rec: Path, data: dict) -> list | None:
    """Write a render's record, keeping the one it replaces in its history. Returns the changes made outside framx
    that the replaced version had (adopt), read under the same lock as the write, so an adopt that landed while
    this render was encoding is reported too."""
    prev = None
    with locked():  # before or after an adopt of the record it replaces, never in the middle of one
        history, next_ver = list(data.get("history") or []), int(data.get("next_version") or 1)
        if rec.exists():
            try:
                prev = json.loads(rec.read_text())
                history = list(prev.get("history") or [])
                next_ver = int(prev.get("next_version") or (len(history) + 1))
                if prev.get("request") and prev.get("timeline"):
                    history = (history + [_snapshot(prev, next_ver)])[-HISTORY_LIMIT:]
                    next_ver += 1
            except (OSError, ValueError, KeyError):
                history, next_ver = [], 1
        write_json(rec, {**data, "next_version": next_ver, "history": history})
        remember_movie(rec, data)
    return prev.get("outside") if isinstance(prev, dict) else None


def _blocks_captions(o: dict) -> bool:
    """Whether a text overlay sits in the lower part of the frame (from 0.40 of its height down), where captions are."""
    if o["kind"] != "text":
        return False
    pos = o["position"]
    return not pos.startswith("top") if isinstance(pos, str) else pos[1] >= 0.40


SLOW = 20.0  # s: after a full render this long, a render that changes a fifth of the frames or less suggests a preview
LONG = 60.0  # s: a dry run of an edit this long to a file framx has not rendered says how to preview a part first
PICTURE_ONLY = ("fit", "slide_window", "slide_panels", "auto_window", "auto_surround", "blur_edges", "caption_safe", "focus", "zoom", "camera", "look", "lut", "filters", "background", "hdr", "alpha_decoder", "link", "hide", "smooth")  # clip fields no sound uses


def _stamp(path) -> list | None:
    """A file's identity on disk, which changes when the file is rewritten or replaced; None for anything else."""
    try:
        st = Path(path).stat() if isinstance(path, str) and path.startswith("/") else None
    except OSError:
        return None
    return st and [st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns]


def _digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()[:16]


def _shown(s: str, e: str, fps: Fraction) -> tuple[int, int]:
    """The output frames [a, b) on which libass draws a line of the script that runs from s to e (ASS times). FFmpeg's
    subtitles filter times each frame as pts * time base * 1000 in doubles, cut to whole milliseconds, which puts some
    frames a millisecond early."""
    ms = lambda f: int(f * (fps.denominator / fps.numerator) * 1000)
    start, end = (round(timeline.ass_seconds(t) * 1000) for t in (s, e))
    a, b = (math.ceil(Fraction(t, 1000) * fps) for t in (start, end))
    return a + (ms(a) < start), b + (ms(b) < end)


def text_frames(start: float, end: float, fps: Fraction) -> tuple[int, int]:
    """Frame interval of a line written to framx's subtitle script, including titles and labels."""
    return _shown(_event_time(start, fps), _event_time(end, fps), fps)


def subtitle_frames(start: float, end: float, fps: Fraction) -> tuple[int, int]:
    """Written subtitles are normalized to milliseconds before the script is built."""
    return text_frames(round(start, 3), round(end, 3), fps)


def _subtitle_range(lines, n, required):
    """Validate a new script against the frames libass can actually display.

    A longer timeline may intentionally contain unused lines for a later edit.
    Keep those lines in the record, and disclose how many are outside the cut.
    """
    if not lines:
        return None
    rate = timeline.rate(n)
    hidden = len(lines) - len(n["subtitles"])
    for start, end, _ in n["subtitles"]:
        a, b = subtitle_frames(start, end, rate)
        if a >= min(b, n["frames"]):
            hidden += 1
    duration = n["duration"]
    if hidden:
        note = f"{hidden} of {len(lines)} subtitles have no visible frame in the {duration:.3f} s edit."
        if required:
            raise ValueError(note + " Use output seconds for subtitles. Use cuts to keep ranges and remove "
                             "to drop them. No movie was written.")
        return note
    if any(float(c["end"]) > duration + 1/float(rate) + 1e-6 for c in lines):
        return f"Subtitle timing extends past the {duration:.3f} s edit. The exported track stops at the last frame."
    return None


def _heard(n) -> tuple:
    """What a timeline mixes: the clips and the overlays that have sound, and what holds for all of the mix."""
    clips = [{**({k: v for k, v in c.items() if k not in PICTURE_ONLY} if c["kind"] == "clip" and not c["mute"] else {}),
              "transition": c["transition"] and c["transition"]["frames"]} for c in n["video"]]  # the mix ramps over its frames
    return (clips, [o for o in n["overlays"] if o["kind"] == "media" and not o["mute"] and not o["still"]],
            [n[k] for k in ("frames", "audio", "fade_in", "fade_out", "loudness")])


def frame_layout(n: dict, captioned: tuple[list, dict]) -> dict:
    """What decides a render's frames, kept in its record so the next render to that output can say which frames
    differ: a digest of what reaches every frame ("whole"), and each clip, overlay, fade and line of text as the output
    frames [a, b) it covers with a digest of what it draws there ("parts"). Sound counts as reaching every frame, since
    loudness, ducking and fades work across the whole mix. A part that overlaps an earlier one carries it, since the
    order decides which shows on top, and lines of text drawn without a position on one layer that overlap in time are
    one part, since libass moves them apart."""
    fps, total = timeline.rate(n), n["frames"]
    cues, look = captioned
    clips, voiced, _ = in_mix = _heard(n)
    heard = sorted({c["source"] for c in clips if "source" in c} | {a["source"] for a in n["audio"]} | {o["path"] for o in voiced})
    mixed = heard and [*in_mix, [_stamp(p) for p in heard], sound.plays(n)]  # plays() reads the sources' indexes
    if mixed and n.get("voice_clean"):
        mixed.append("voice_clean")
    head, _, events = (script(n, cues, look) or "").partition("[Events]")
    styles = dict(line[7:].split(",", 1) for line in head.splitlines() if line.startswith("Style: "))
    own = n["caption_file"]
    box = caption_box(n, look, look["rows"]) if cues or n["subtitles"] else None
    # An overlay-only script adds a header but draws nothing beyond the
    # timed events. Their individual digests already include their styles.
    shared_styles = bool(cues or n["subtitles"] or any(c["kind"] == "title" and not c.get("motion") for c in n["video"]))
    every = [__version__, "held-pictures", "bt709", n["size"], n["fps"], n["filters"], n["caption_style"],
             any(c["transition"] for c in n["video"]),  # any transition sends every frame through 4:4:4
             box,  # pictures are placed clear of it
             [line for line in head.splitlines() if not line.startswith("Style: T")] if shared_styles else [], own and [own, _stamp(own["path"])]]
    parts, shots = [], []
    for k, c in enumerate(n["video"]):
        base = _title_base(n["video"], k, fps) if c["kind"] == "title" and c["background"] == "blur" else {}
        files = [_stamp(p) for p in (c.get("source"), c.get("image"), c.get("background"), base.get("source"), base.get("image"))]
        picture = [c, base, files]
        if c.get("slide_panels"):
            picture.append("stack-v2")
        if version := kinetic.art_version(c):
            picture.append(version)
        picture += _surround(c)
        parts.append([c["start"], c["start"] + c["frames"], _digest(picture)])
        shots.append([c["start"], c["start"] + c["frames"], picture])
    drawn = []
    for o in n["overlays"]:
        if o["kind"] != "text":  # text overlays are lines of the script
            a, b = timeline.overlay_frames(o, fps)
            drawn.append([a, b, _digest([o, _stamp(o.get("path")), *_surround(o), [d for x, y, d in drawn if x < b and a < y]])])
    parts += drawn
    if n["fade_in"]:
        parts.append([0, math.ceil(n["fade_in"] * fps) + 1, _digest(["fade_in", n["fade_in"]])])
    if n["fade_out"]:
        parts.append([math.floor((n["duration"] - n["fade_out"]) * fps) - 1, total, _digest(["fade_out", n["fade_out"], total])])
    lines = []
    for line in events.splitlines():
        if line.startswith("Dialogue: "):  # Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
            layer, s, e, style, *rest = line[10:].split(",", 9)
            lines.append([layer, *_shown(s, e, fps), "\\pos(" in rest[-1],
                          [layer, s, e, styles[style] if style.startswith("T") else style, rest]])
    placed = []
    for k, line in enumerate(lines):  # a line at a position: over the earlier ones it overlaps
        layer, a, b, fixed, key = line
        if fixed:
            placed.append((line, [x for x in lines[:k] if x[0] == layer and x[1] < b and a < x[2]]))
            parts.append([a, b, _digest([key, [x[4] for x in placed[-1][1]]])])
    runs = []  # lines without a position, by layer and start (ties in script order), grouped while they overlap
    for line in sorted((x for x in lines if not x[3]), key=lambda x: (x[0], x[1])):
        layer, a, b, *_ = line
        if runs and runs[-1][0] == layer and a < runs[-1][2]:
            runs[-1][2] = max(runs[-1][2], b)
            runs[-1][3].append(line)
        else:
            runs.append([layer, a, b, [line]])
    parts += [[a, b, _digest([line[4] for line in together])] for _, a, b, together in runs]
    # Reusing encoded streams needs stronger evidence than the changed-frame estimate.
    common = [__version__, n["fps"], n["frames"], _stamp(ffmpeg())]
    streams = {}
    # A waveform reads the raw mix or the isolated voice stem while drawing the picture.
    waves = any(o["kind"] == "waveform" for o in n["overlays"])
    if not waves and not any(a.get("filters") for a in n["audio"]):
        streams["mix"] = _digest([common, mixed])
    visual = n["video"] + n["overlays"]
    if not (waves or own or n["filters"] or any(kinetic.reactive(c) for c in n["video"]) or
            any(c.get("filters") or c.get("sequence") or c.get("focus") == "follow" for c in visual)):
        files = [_stamp(c.get(key)) for c in visual for key in ("source", "image", "path", "background")]
        picture = [{k: v for k, v in c.items() if k not in timeline.SOUND} for c in visual]
        if revisions := [v for c in n["video"] if (v := kinetic.art_version(c))]:
            picture.append(revisions)
        picture += {mark for c in visual for mark in _surround(c)}
        if n.get("codec"):
            picture.append(n["codec"])
        streams["picture"] = _digest([common, files, picture, n["size"], n["fade_in"], n["fade_out"],
                                      head, events, box])
    reuse = None
    if not (waves or own or n["filters"] or any(kinetic.reactive(c) for c in n["video"])):
        from . import partial
        reuse = partial.pieces(n, [every, _stamp(ffmpeg()), n.get("codec")], shots, placed, runs)
    return {"whole": _digest([every, mixed]), "parts": parts, "streams": streams, "reuse": reuse}


def _movie_hash(path):
    with Path(path).open("rb") as movie:
        return hashlib.file_digest(movie, "sha256").hexdigest()


def reusable_stream(previous, path, layout, *, whole=False):
    """Only copy from a verified, full-quality delivery. Never chain from adopted or legacy renders."""
    if not previous or previous.get("outside") or not previous.get("movie_hash"):
        return None
    keys = previous.get("layout", {}).get("streams", {})
    same = [k for k, v in layout["streams"].items() if keys.get(k) == v]
    if whole and set(same) == {"picture", "mix"} and previous.get("sound"):
        same = ["movie"]
    if len(same) != 1 or (same[0] == "mix" and not previous.get("sound")):
        return None
    try:
        return same[0] if previous["movie_hash"] == _movie_hash(path) else None
    except OSError:
        # The record can outlive a deleted delivery. The source timeline can still render.
        return None


def unedited(rec: dict, n: dict, cues: list, events: list) -> list[str]:
    """The streams of a movie that an edit leaves alone: "picture", "mix". Its record says the same about them as the new timeline,
    and no file in them was touched since. An update of framx draws and mixes in its own way, but a change to the music leaves
    the picture as the user approved it, and a new title leaves the sound."""
    def brief(value):
        """Without empty fields, and with times to the millisecond: another framx may write these in another way."""
        if isinstance(value, dict):
            return {k: v for k in value if (v := brief(value[k]))}
        if isinstance(value, (list, tuple)):
            return [brief(v) for v in value]
        return round(value, 3) if isinstance(value, float) else value

    def touched(value):
        if isinstance(value, (dict, list)):
            return any(map(touched, value.values() if isinstance(value, dict) else value))
        return bool(stamp := _stamp(value)) and stamp[-1] / 1e9 > rec["rendered_at"] - rec["took"]

    def picture(tl):
        return ([{k: v for k, v in c.items() if k not in timeline.SOUND} for c in tl["video"] + tl["overlays"]],
                {k: v for k, v in tl.items() if k not in ("video", "overlays", "audio", "loudness", "voice_clean")})

    def captions():
        """An update can also time the same words anew. That is no reason to touch the picture either."""
        words = lambda lines: "".join("".join(text.split()) for *_, text in lines)
        return brief(rec["cues"]) == brief(cues) or \
            words(rec["cues"]) == words(cues) and plain(_caption_cues(then, speech_of(then))[0]) == cues
    try:
        then, same = rec["timeline"], []
        if (now := brief(picture(n))) == brief(picture(then)) and not touched(now) \
                and brief(rec.get("word_events") or rec.get("written") or []) == brief(events) and captions():
            same.append("picture")
        if (now := brief([*_heard(n), n.get("voice_clean")])) == brief([*_heard(then), then.get("voice_clean")]) and not touched(now):
            same.append("mix")
        return same
    except LookupError:  # a record from before these fields
        return []


def _same_frame_file(a: Path, b: Path) -> bool:
    try:
        sa, sb = a.stat(), b.stat()
    except OSError:
        return False
    if sa.st_dev == sb.st_dev and sa.st_ino == sb.st_ino:
        return True
    if sa.st_size != sb.st_size:
        return False
    try:
        return filecmp.cmp(a, b, shallow=False)
    except OSError:
        return False


def _narrow_linked_clip(old_c: dict, new_c: dict, fps: Fraction) -> list[list[int]] | None:
    """When `new_c` is a partial re-render take based on `old_c`, verify every played frame outside
    `base.rendered` matches the base take on disk (with unchanged identity) and return exact changed
    output intervals, or None when narrowing cannot be proven exact."""
    if old_c.get("kind") != "sequence" or new_c.get("kind") != "sequence":
        return None
    old_seq, new_seq = old_c.get("sequence"), new_c.get("sequence")
    old_link, new_link = old_c.get("link"), new_c.get("link")
    if not (old_seq and new_seq and old_link and new_link):
        return None
    base = new_link.get("base")
    if not isinstance(base, dict) or base.get("rendered") is None or not base.get("pattern"):
        return None
    if new_link["id"] != old_link["id"] or base.get("take") != old_link["take"]:
        return None
    if str(Path(base["pattern"]).resolve()) != str(Path(old_seq["pattern"]).resolve()):
        return None
    if new_c.get("reverse") or new_c.get("filters"):
        return None
    skip = ("sequence", "link", "source")
    if {k: v for k, v in old_c.items() if k not in skip} != {k: v for k, v in new_c.items() if k not in skip}:
        return None
    if any(old_seq[k] != new_seq[k] for k in ("start_number", "count", "fps", "width", "height", "alpha")):
        return None
    if sequence.playback_rate(new_seq, new_c.get("speed", 1)) != fps:
        return None
    try:
        if sequence.inspect(old_seq, headers=False)["identity"] != old_seq["identity"]:
            return None
    except ValueError:
        return None
    first_idx, stop_idx = sequence.source_range(new_c)
    start_num = new_seq["start_number"]
    out_start = new_c["start"]
    out_frames = new_c["frames"]
    rendered = base["rendered"]
    for o in range(out_frames):
        idx = min(stop_idx - 1, first_idx + o)
        proj_f = start_num + idx
        if any(a <= proj_f < b for a, b in rendered):
            continue
        if not _same_frame_file(sequence.frame_path(new_seq, idx), sequence.frame_path(old_seq, idx)):
            return None
    narrowed: list[list[int]] = []
    for o in range(out_frames):
        idx = min(stop_idx - 1, first_idx + o)
        proj_f = start_num + idx
        if any(a <= proj_f < b for a, b in rendered):
            f_out = out_start + o
            if narrowed and narrowed[-1][1] == f_out:
                narrowed[-1][1] = f_out + 1
            else:
                narrowed.append([f_out, f_out + 1])
    return narrowed


def changed_ranges(rec: dict, layout: dict, total: int, *, timeline_now: dict | None = None) -> list[list[int]]:
    """Disjoint half-open intervals where the new layout can affect the output."""
    if rec["layout"]["whole"] != layout["whole"] or rec.get("outside"):
        return [[0, total]]
    old_parts = [tuple(p) for p in rec["layout"]["parts"]]
    new_parts = [tuple(p) for p in layout["parts"]]
    old, new = Counter(old_parts), Counter(new_parts)
    old_only, new_only = old - new, new - old
    extra: list[list[int]] = []
    prev_n = rec.get("timeline")
    if (timeline_now is not None and isinstance(prev_n, dict)
            and prev_n.get("fps") == timeline_now.get("fps")
            and prev_n.get("size") == timeline_now.get("size")
            and len(old_parts) >= len(prev_n.get("video") or ())
            and len(new_parts) >= len(timeline_now.get("video") or ())):
        fps = timeline.rate(timeline_now)
        old_by_span: dict[tuple[int, int], list[tuple[int, dict]]] = {}
        for ko, oc in enumerate(prev_n["video"]):
            old_by_span.setdefault((oc["start"], oc["start"] + oc["frames"]), []).append((ko, oc))
        for kn, nc in enumerate(timeline_now["video"]):
            new_p = new_parts[kn]
            if new_only[new_p] <= 0:
                continue
            for ko, oc in old_by_span.get((nc["start"], nc["start"] + nc["frames"]), ()):
                old_p = old_parts[ko]
                if old_only[old_p] <= 0:
                    continue
                narrowed = _narrow_linked_clip(oc, nc, fps)
                if narrowed is not None:
                    old_only[old_p] -= 1
                    new_only[new_p] -= 1
                    extra.extend(narrowed)
                    break
    spans = [(s, e) for s, e, _ in (old_only + new_only)] + [(s, e) for s, e in extra]
    ranges = []
    for start, end in sorted(spans):
        a = min(max(0, start), total - 1)
        b = max(a + 1, min(total, end))
        if ranges and a <= ranges[-1][1]:
            ranges[-1][1] = max(ranges[-1][1], b)
        else:
            ranges.append([a, b])
    return ranges


def _bounds(ranges: list[list[int]]) -> list[int] | None:
    return [ranges[0][0], ranges[-1][1]] if ranges else None


def changed_frames(rec: dict, layout: dict, total: int) -> list[int] | None:
    """Conservative preview bounds for clients that accept one interval."""
    return _bounds(changed_ranges(rec, layout, total))


def _audition_speech_warning(before: dict, k: int) -> str | None:
    """Warn when auditioning an unmuted clip that plays indexed speech, since the alternative's sound replaces it."""
    c = before["video"][k]
    if c["kind"] != "clip" or c["mute"] or c["reverse"]:
        return None
    idx = index_of(c["source"])
    if not idx or not idx.words:
        return None
    s, e = timeline.times(before)[k]
    a, b = c["in"], c["out"]
    prev = before["video"][k - 1] if k > 0 else None
    nxt = before["video"][k + 1] if k + 1 < len(before["video"]) else None
    if j := c.get("j_cut"):
        a, s = round(max(0.0, a - j), 6), s - j
    elif prev and (lp := prev.get("l_cut")):
        a, s = round(a + lp, 6), s + lp
    if l := c.get("l_cut"):
        b, e = round(b + l, 6), e + l
    elif nxt and (jn := nxt.get("j_cut")):
        b, e = round(b - jn, 6), e - jn
    words = [w for w in idx.words if w["s"] < b and w["e"] > a]
    if not words:
        return None
    spoken = edit.join(w["w"] for w in words)
    snippet = spoken[:60] + ("..." if len(spoken) > 60 else "")
    speed_part = f', "speed": {c["speed"]:g}' if c["speed"] != 1 else ""
    return (
        f'video clip {k + 1} plays speech ("{snippet}") and is not muted, so the alternative\'s sound replaces the '
        f"spoken line in this audition. To keep the spoken line under the alternative picture, add an audio track with "
        f'"source": {json.dumps(c["source"])}, "start": {round(s, 3):g}, "in": {round(a, 3):g}, '
        f'"end": {round(e, 3):g}{speed_part}, "role": "voice" and set "mute": true on video clip {k + 1}.'
    )


def _audition_lines(aud: dict) -> list[str]:
    k1 = aud["clip"]
    nw = aud["neighbour_window"]
    fps = Fraction(aud["fps"])
    pinned_top = aud.get("pinned_top") or {}
    pin_note = ""
    if pinned_top:
        kv = ", ".join(f'{json.dumps(k)}: {json.dumps(v, ensure_ascii=False)}' for k, v in pinned_top.items())
        pin_note = f" and set {kv} on the timeline"
    lines = [
        f"Auditioning video clip {k1}: playing its alternative ({aud['alternative']}) in place of {aud['original']}. "
        f"Neighbour preview window: preview_frames [{nw[0]}, {nw[1]}] ({float(nw[0] / fps):.2f}-{float(nw[1] / fps):.2f} s).",
        f'To keep this take, replace video clip {k1} (and remove "audition"{pin_note}) with: '
        f"{json.dumps(aud['keep_clip'], ensure_ascii=False)}",
    ]
    if aud.get("speech_warning"):
        lines.append(aud["speech_warning"])
    for note in aud.get("dropped_splits") or []:
        lines.append(note)
    if aud.get("moved_cuts"):
        lines.append(
            f"snap moved {len(aud['moved_cuts'])} cut{'s' if len(aud['moved_cuts']) != 1 else ''} "
            f"for this audition: {'; '.join(aud['moved_cuts'])}"
        )
    if aud.get("audio_changes"):
        lines.append(f"audio placement changed with snap: {'; '.join(aud['audio_changes'])}")
    return lines


# Conservative SigLIP2 cosine threshold for flagging repeated timeline footage from cached keyframes:
# moments.SAME_PICTURE is 0.92 for grouping similar search candidates; 0.94 avoids false flags across
# distinct angles of the same scene while catching near-duplicate takes and repeated framing.
REPEAT_VISUAL_COSINE = 0.94


def _shots_in_range(idx, start: float, end: float) -> list[dict]:
    if not idx or not idx.shots:
        return []
    return [sh for sh in idx.shots if sh["s"] < end - 1e-3 and sh["e"] > start + 1e-3]


def story_notes(req: dict | None, n: dict, *, audition_clip: int | None = None) -> list[str]:
    """Story outline coverage, advancing beat cuts, repeated footage and alternative summaries.
    Returns nothing unless the timeline uses story, alternative or audition (strictly additive)."""
    if not timeline.uses_story(req):
        return []
    raw_video = req.get("video") or []
    video = n["video"]
    if len(raw_video) != len(video):
        return []

    fps = timeline.rate(n)
    lines: list[str] = []
    indexes: dict[str, edit.Index | None] = {}
    motions: dict[str, dict | None] = {}
    visuals: dict[str, tuple[np.ndarray, dict] | None] = {}

    def get_index(src: str):
        if src not in indexes:
            indexes[src] = index_of(src)
        return indexes[src]

    def get_motion(src: str):
        if src not in motions:
            idx = get_index(src)
            if idx is None:
                motions[src] = None
            else:
                from . import motion
                motions[src] = motion._load(idx.dir / "motion.json")
        return motions[src]

    def get_visual(src: str):
        if src not in visuals:
            idx = get_index(src)
            if idx is None:
                visuals[src] = None
            else:
                from . import visual
                visuals[src] = visual._load(idx.dir)
        return visuals[src]

    # 1. Story outline, beat coverage, outside-outline labels and advancing beat cuts.
    raw_outline = [b.strip() for b in req["story"] if isinstance(b, str) and b.strip()] if isinstance(req.get("story"), list) else []
    clip_stories = [
        c["story"].strip() if isinstance(c, dict) and isinstance(c.get("story"), str) and c["story"].strip() else None
        for c in raw_video
    ]
    if raw_outline:
        positions: dict[str, list[int]] = {}
        for idx_b, beat in enumerate(raw_outline):
            positions.setdefault(beat.casefold(), []).append(idx_b)
        beat_parts = []
        missing_beats = []
        for beat in raw_outline:
            key = beat.casefold()
            covered = [k + 1 for k, s in enumerate(clip_stories) if s and s.casefold() == key]
            if not covered:
                beat_parts.append(f'"{beat}" (no clip)')
                missing_beats.append(beat)
            elif len(covered) == 1:
                beat_parts.append(f'"{beat}" (clip {covered[0]})')
            else:
                beat_parts.append(f'"{beat}" (clips {", ".join(map(str, covered))})')
        lines.append("story outline: " + "; ".join(beat_parts))
        if missing_beats:
            shown = ", ".join(f'"{b}"' for b in missing_beats)
            verb = "no clip covers this beat" if len(missing_beats) == 1 else "no clips cover these beats"
            lines.append(f"story missing beats: {shown} ({verb})")
        outside = [(k + 1, s) for k, s in enumerate(clip_stories) if s and s.casefold() not in positions]
        if outside:
            lines.append("story labels outside outline: " + "; ".join(f'clip {k} ("{s}")' for k, s in outside))

        def motion_clue(clip_idx: int, cut_t: float) -> str | None:
            c = video[clip_idx]
            if c["kind"] != "clip":
                return None
            m = get_motion(c["source"])
            if not m or not m.get("peaks"):
                return None
            c_start = float(c["start"] / fps)
            hits = []
            for p in m["peaks"]:
                pt = p.get("t")
                if pt is not None and c["in"] - 1e-6 <= pt <= c["out"] + 1e-6:
                    out_t = c_start + ((c["out"] - pt) if c["reverse"] else (pt - c["in"])) / c["speed"]
                    delta = out_t - cut_t
                    hits.append((abs(delta), float(p.get("a", 0.0)), out_t, delta))
            if not hits:
                return None
            near = [h for h in hits if h[0] <= 2.0]
            _, _, out_t, delta = max(near or hits, key=lambda h: h[1])
            if delta < -0.005:
                when = f"{abs(delta):.2f} s before cut"
            elif delta > 0.005:
                when = f"{abs(delta):.2f} s after cut"
            else:
                when = "at cut"
            return f"clip {clip_idx + 1} action peak at {out_t:.2f} s, {when}"

        for k in range(len(video) - 1):
            sa, sb = clip_stories[k], clip_stories[k + 1]
            if not (sa and sb) or sa.casefold() == sb.casefold():
                continue
            pa_list, pb_list = positions.get(sa.casefold()), positions.get(sb.casefold())
            if not (pa_list and pb_list) or not any(pb > pa for pa in pa_list for pb in pb_list):
                continue
            nxt = video[k + 1]
            cut_f = nxt["start"] + (nxt["transition"]["frames"] / 2 if nxt["transition"] else 0)
            cut_t = float(cut_f / fps)
            clues = [c for c in (motion_clue(k, cut_t), motion_clue(k + 1, cut_t)) if c]
            clue_part = f" ({'; '.join(clues)})" if clues else ""
            lines.append(
                f'story beat cut: clips {k + 1}->{k + 2} ("{sa}" -> "{sb}") at {cut_t:.2f} s{clue_part}; '
                "check action and consequence with frames"
            )
    elif any(clip_stories):
        labelled = [f'clip {k + 1} ("{s}")' for k, s in enumerate(clip_stories) if s]
        lines.append("story labels: " + "; ".join(labelled))

    # 2. Repeated footage: (a) overlapping source ranges, (b) same index shot (non-adjacent), (c) cached SigLIP keyframes.
    clip_shots: list[list[dict]] = []
    clip_vis: list[tuple[np.ndarray, list[float]] | None] = []
    for c in video:
        if c["kind"] != "clip":
            clip_shots.append([])
            clip_vis.append(None)
            continue
        idx = get_index(c["source"])
        clip_shots.append(_shots_in_range(idx, c["in"], c["out"]))
        vis = get_visual(c["source"])
        if vis is not None:
            vecs, rec = vis
            rows, times = [], []
            for row_i, (_, t) in enumerate(rec.get("keyframes") or ()):
                if c["in"] - 1e-6 <= t <= c["out"] + 1e-6:
                    rows.append(row_i)
                    times.append(float(t))
            if rows:
                sub = vecs[rows].astype(np.float32)
                norms = np.linalg.norm(sub, axis=1, keepdims=True)
                ok = (norms[:, 0] > 1e-6)
                if np.any(ok):
                    sub = sub[ok] / norms[ok]
                    times = [t for t, keep in zip(times, ok) if keep]
                    clip_vis.append((sub, times))
                else:
                    clip_vis.append(None)
            else:
                clip_vis.append(None)
        else:
            clip_vis.append(None)

    seamless_set = timeline.seamless(n)
    for i in range(len(video)):
        ci = video[i]
        for j in range(i + 1, len(video)):
            cj = video[j]
            if ci["kind"] == cj["kind"] and ci["kind"] in ("clip", "sequence") and ci["source"] == cj["source"]:
                ov_a, ov_b = max(ci["in"], cj["in"]), min(ci["out"], cj["out"])
                if ov_b - ov_a > 1e-3:
                    lines.append(
                        f"repeated footage: clips {i + 1} and {j + 1} overlap in {Path(ci['source']).name} "
                        f"({ov_a:.2f}-{ov_b:.2f} s)"
                    )
                    continue
            if j > i + 1 and ci["kind"] == cj["kind"] == "clip" and ci["source"] == cj["source"]:
                j_ids = {sh["i"] for sh in clip_shots[j]}
                shared = next((sh for sh in clip_shots[i] if sh["i"] in j_ids), None)
                if shared is not None:
                    lines.append(
                        f"repeated footage: clips {i + 1} and {j + 1} both come from shot {shared['i']} of "
                        f"{Path(ci['source']).name} ({shared['s']:.2f}-{shared['e']:.2f} s)"
                    )
                    continue
            if ci["kind"] == cj["kind"] == "clip" and clip_vis[i] is not None and clip_vis[j] is not None:
                j_ids = {sh["i"] for sh in clip_shots[j]}
                same_adj_shot = (
                    j == i + 1 and ci["source"] == cj["source"]
                    and (j in seamless_set or any(sh["i"] in j_ids for sh in clip_shots[i]))
                )
                if not same_adj_shot:
                    vi, ti = clip_vis[i]
                    vj, tj = clip_vis[j]
                    sims = vi @ vj.T
                    best = int(np.argmax(sims))
                    bi, bj = divmod(best, sims.shape[1])
                    score = float(sims[bi, bj])
                    if score >= REPEAT_VISUAL_COSINE:
                        lines.append(
                            f"repeated footage: clips {i + 1} and {j + 1} have very similar keyframes "
                            f"(SigLIP cosine {score:.2f}, {Path(ci['source']).name} at {ti[bi]:.2f} s and "
                            f"{Path(cj['source']).name} at {tj[bj]:.2f} s)"
                        )

    # 3. Alternatives: fit/shortfall/handles and neighbour preview window.
    probed: dict = {}
    for k, raw_c in enumerate(raw_video):
        if k == audition_clip or not isinstance(raw_c, dict) or raw_c.get("alternative") is None:
            continue
        info = timeline.alternative_info(raw_c, n, k, probed=probed)
        nw, ns = info["neighbour_frames"], info["neighbour_s"]
        blur_note = ", includes following blurred title" if info["blur_after"] else ""
        preview_part = f"neighbour preview preview_frames: [{nw[0]}, {nw[1]}] ({ns[0]:.2f}-{ns[1]:.2f} s{blur_note})"
        if info["missing"]:
            status = "source file missing"
        elif info["fits"]:
            status = f"fits {info['slot_duration']:.2f} s slot"
        elif info.get("reason"):
            status = info["reason"]
        elif info["shortfall"] and info["shortfall"] > 0:
            h = info["handles"]
            speed = info.get("speed") or 1.0
            need_part = f"; needs {info['shortfall'] * speed:.2f} s more source at {speed:g}x" if speed != 1.0 else ""
            handle_part = f"; source handles: {h[0]:.2f} s before in, {h[1]:.2f} s after out" if h is not None else ""
            dur_part = f"{info['duration']:.2f} s" if info["duration"] is not None else "unknown length"
            status = f"short by {info['shortfall']:.2f} s for {info['slot_duration']:.2f} s slot ({dur_part}{need_part}{handle_part})"
        else:
            status = f"out of range for {info['slot_duration']:.2f} s slot"
        lines.append(f"video clip {k + 1} alternative ({info['label']}): {status}; {preview_part}")
    return lines


def render_timeline(tl: dict, output, draft=False, dry_run=False, by: str = "agent", use_defaults: bool = True,
                    private_record: Path | None = None, fixes=(), report=lambda frac, msg: None,
                    cancel: threading.Event | None = None, preview_frames=None, *, reuse_from=None, title_regions=(), source_mix=None,
                    max_duration=None, file_limit=None, require_subtitles=False, on_plan=None, excerpt=None) -> dict:
    """Render a timeline. Settings it leaves out (size, fit, captions) come from the user's profile for its
    purpose (unless use_defaults is False, such as when reverting to an earlier snapshot). With dry_run,
    nothing is rendered: the result says what would play. A full render or dry run to a file framx rendered before
    also says which of its frames this timeline changes ("changed"); a dry run of a long edit to a file framx has not
    rendered says how to look at part of it first."""
    from . import subtitle_tracks
    began = time.monotonic()
    tl = subtitle_tracks.imported(caption_presets.import_words(tl, output))
    tl, applied = with_defaults(tl, feedback.defaults(tl.get("purpose")) if use_defaults else {})
    out, prev = Path(output).expanduser().resolve(), None
    if not private_record and out.is_file():
        try:
            prev = json.loads(record_path(out).read_text())
        except (OSError, ValueError):
            pass
    before = reuse_from[1] if reuse_from else prev
    if before and "crop_paths" not in tl:  # the agent wrote the timeline out anew
        tl = {**tl, "crop_paths": (before.get("request") or {}).get("crop_paths")}
    require_copy = isinstance(tl, dict) and tl.get("codec") == "copy"
    if require_copy:
        # The guarantee is for this operation. Keep the encoding choice on later revisions.
        if file_limit or draft or preview_frames or not private_record:
            raise ValueError("Use codec copy with edit_video, without a byte limit or a partial preview.")
        tl = {k: v for k, v in tl.items() if k != "codec"}
        if reuse_from and reuse_from[1]["timeline"].get("codec") == "hevc":
            tl["codec"] = "hevc"
    audition_info = None
    if isinstance(tl, dict) and tl.get("audition") is not None:
        if not isinstance(tl.get("video"), list) or not tl.get("video"):
            raise ValueError('the timeline needs "video": a list with at least one clip')
        clip_num = timeline._validate_audition(tl["audition"], tl["video"])
        plan = timeline.audition_plan(tl, clip_num - 1, strict_snap=False, allow_slot_sound_change=True)
        tl = plan["request"]
        n = plan["after"]
        audition_info = {
            "clip": clip_num,
            "fps": n["fps"],
            "original": timeline.name_of(plan["before"]["video"][clip_num - 1]),
            "alternative": timeline.name_of(n["video"][clip_num - 1]),
            "keep_clip": tl["video"][clip_num - 1],
            "pinned_top": plan["pinned_top"],
            "neighbour_window": plan["neighbour_window"],
            "change_window": plan["change_window"],
            "moved_cuts": plan["moved_cuts"],
            "audio_changes": plan["audio_changes"],
            "dropped_splits": plan["dropped_splits"],
            "speech_warning": _audition_speech_warning(plan["before"], clip_num - 1),
        }
    else:
        n = timeline.normalize(tl)
    caption_note = _subtitle_range(tl.get("subtitles"), n, require_subtitles)
    tl = subtitle_tracks.anchored(timeline.saved_text(tl, n), n)
    if "caption_words" in n:
        tl = {**tl, "caption_words": n["caption_words"]}
    if max_duration is not None:
        planned = float(n["frames"] / timeline.rate(n))
        if planned > max_duration + 1e-9:
            raise ValueError(f"The cut runs {planned:.3f} s, over the {max_duration:g} s limit. "
                             "Shorten a range or choose fewer passages. No movie was written.")
    timeline.check_fonts(n)
    if out.suffix.lower() not in (".mp4", ".mov", ".m4v"):
        raise ValueError(f"{output}: the output must be an .mp4, .mov or .m4v file")
    raw_sources = {c.get("source") or c.get("image") for c in n["video"]} | {a["source"] for a in n["audio"]} \
        | {o.get("path") for o in n["overlays"]}
    sources = {str(Path(p).expanduser().resolve()) for p in raw_sources if p}
    if str(out) in sources:
        raise ValueError("the output would overwrite one of the timeline's own files")
    if preview_frames is not None:
        first, end = frame_range(n, preview_frames)
        if out.exists() and not dry_run:
            raise ValueError("a range preview needs a new output file")
        result = {"output": str(out), "preview_frames": [first, end], "fps": n["fps"], "dry_run": dry_run,
                  "duration": float((end - first) / timeline.rate(n))}
        if audition_info is not None:
            result["audition"] = audition_info
        if shots := records.status(n):
            result["shots"] = shots
        if not dry_run:
            speech = speech_of(n, require_word_times=n["captions"] is not False)
            _preview_spellings(speech, fixes)
            result.update(_encode(n, out, _placed_captions(n, speech, before, cancel=cancel), draft=True, report=report, cancel=cancel,
                                  preview_frames=(first, end)))
        usage.note("render", mode="preview", frames=end - first, seconds=round(time.monotonic() - began, 2))
        return result
    if out.exists() and not rendered_here(out):
        if changed_after(out):
            raise ValueError(f"{out} changed after framx rendered it, and a render would replace that change: call adopt "
                             "with what you changed to keep it as this render, or remove the file first to render it "
                             "again, or give another output path")
        raise ValueError(f"{out} already exists and framx did not render it: give another output path, or remove the file first")
    w, h = n["size"]
    fps = timeline.rate(n)
    speech, spans = speech_of(n, require_word_times=True), timeline.times(n)
    _preview_spellings(speech, fixes)
    captioned = _placed_captions(n, speech, before, lambda share: report(.04 * share, "looking for text in the picture"), cancel)
    cues, look = plain(captioned[0]), captioned[1]
    pops = [[round(a, 6), round(b, 6), edit.join(w[2] for w in words).strip()] for _, e, rows in on_frames(n, captioned[0])
            for a, b, words in caption_presets.pop_events(rows, e, fps)] if look.get("preset") == "word-pop" else []
    written = []
    if timeline.by_word(n):  # the user's lines, not captions of the speech
        written, cues = pops or cues, []
    own = n["caption_file"] or {}
    both = next(([s, e] for s, e, _ in own.get("captions") or [] if any(a < e and b > s for a, b, _ in cues)), None)
    if both:
        raise ValueError(f"captions is true and caption_file has Caption lines at {both[0]:.2f}-{both[1]:.2f} s: two captions "
                         "of the speech would be drawn at once; set captions to false, or give the file's other lines "
                         "another style than Caption")
    drawn = sorted(cues + [tuple(x) for x in own.get("captions") or []])  # framx's captions and the agent's
    lines = subtitle_lines(n, drawn)
    issues = timeline_findings(n, speech, captioned)
    clipped = [issue["detail"] for issue in issues]
    played = played_words(n, speech)
    notes = ["caption_file: none of its lines use the style Caption, so check_video compares none of them with the "
             "speech; give the lines that caption the speech the style Caption"] if own and not drawn and played else []
    if caption_note:
        notes.append(caption_note)
    stacked = [k for k, c in enumerate(n["video"], 1) if timeline.split(c)] if h >= w else []
    if stacked and (cues or n["subtitles"]) and look["bottom"] != look["seam"] and not (n["caption_style"] or {}).get("position"):
        notes.append(f"video clip {stacked[0]} stacks two crops and other clips show one picture, so the captions keep their "
                     f"usual place, over the lower crop: give caption_style \"position\": {look['seam']:g} to put them on "
                     "the seam between the crops, for the whole video")
    if moved := [f"{s:.1f}-{e:.1f} s" for s, e, bottom in n.get("caption_places") or [] if bottom]:
        notes.append(f"Captions at {', '.join(moved[:4])}{', …' * (len(moved) > 4)} keep clear of text that is already in the picture. "
                     "caption_style position would keep every line in one place.")
    from .capcheck import flat_grounds  # capcheck imports this module
    if ground := flat_grounds(n, cancel):  # an opaque overlay on a flat ground may have lost its transparency
        notes.append(ground)
    notes += smooth.advice(tl, n, before)
    if before and any(follow.moves(c) and "crop_path" not in c for c in (before.get("timeline") or {}).get("video", [])):
        notes.append("An older framx saved this edit. Its shots that follow a subject are framed again, so look at them.")
    tl = keep_paths(tl, n)
    result = {"output": str(out), "duration": n["duration"], "width": w, "height": h, "timeline": n, "captions": len(lines),
              "speech_captions": len(drawn), "timeline_findings": issues,
              "clipped": clipped, "widened": widened(n), "camera": camera_notes(n, cancel), "notes": notes, "applied": applied,
              "described": timeline.describe(n),
              "srt": None, "sound": None, "draft": draft, "dry_run": dry_run, "words": None, "changed": None}
    if on_plan is not None:
        on_plan(n, captioned)
    if dry_run and (cues or n["subtitles"]):
        # Report the computed geometry, including changes made by a resize.
        top, bottom = caption_box(n, look, look["rows"])
        large = caption_presets.ALONE if look.get("preset") == "word-pop" else 1
        result["caption_layout"] = {"top": top, "bottom": bottom, "font_px": round(look["size"] * large),
                                    "rows": look["rows"] // large, "phone": feed(w, h)}
    if story := story_notes(tl, n, audition_clip=(audition_info["clip"] - 1 if audition_info else None)):
        result["story"] = story
    if audition_info is not None:
        result["audition"] = audition_info
    had_srt = not private_record and previous_srt(out, prev, bool(lines))
    # every word as it plays, for captions the agent writes itself (caption_file); a proposal's is published with it
    grouped = captioned[0] if n["captions"] is not False else _caption_cues(n, speech, grouped=True, cancel=cancel)[0]
    for track in n.get("subtitle_tracks") or []:
        if track.get("source") == subtitle_tracks.SPEECH:
            track["lines"] = [list(line) for line in plain(grouped)]
    words, path = words_of(out, n, played, grouped), out.with_name(out.stem + ".words.json")
    write_json(path, words)
    result["words"] = {"path": str(path), "words": len(words["words"]), "captions": len(words["cues"])}
    layout = frame_layout(n, captioned)
    if file_limit:
        layout["reuse"] = None  # an export squeezed into a size is no source of frames for one that is not
    made = (before or {}).get("layout") or {}
    keys = made.get("streams") or {}
    other = [name for name, key in layout["streams"].items() if keys.get(name) != key]
    if kept := [name for name in (unedited(before, n, drawn, pops or written) if keys and other else []) if name in other]:  # another framx made it
        before = {**before, "layout": {**made, "streams": {**keys, **{name: layout["streams"][name] for name in kept}}}}
    if shots := records.status(n, prev=prev, check_prev_identity=dry_run):
        result["shots"] = shots
    if prev and prev.get("layout"):  # the last render to this file, by a framx that keeps its layout
        ranges = changed_ranges(prev, layout, n["frames"], timeline_now=n)
        result["changed"] = {"frames": _bounds(ranges), "ranges": ranges, "of": n["frames"], "fps": n["fps"],
                             "took": prev["took"]}
    elif dry_run and not prev and n["duration"] >= LONG:  # its first full render is still to come
        notes.append(f"a full render encodes all {n['frames']} frames: to look at a part you changed before rendering them "
                     f"all, render preview_frames: [start, end] in output frames ({n['fps']} per second) to a new output path")
    packet_source = None
    tracks = [track for track in n.get("subtitle_tracks") or [] if track["lines"]]
    # For an ordinary mute, retain title edit points. Explicit copy, audio mixing and subtitle tracks favour original packets.
    if (private_record and not (reuse_from or preview_frames or draft or file_limit or cues or n.get("codec"))
            and out.suffix.lower() == ".mp4" and
            (require_copy or not dry_run and (tracks or not _no_soundtrack(n) and (
                n["audio"] or n.get("voice_clean") or n["loudness"] is not None or any(c.get("mute_at") for c in n["video"]))))):
        from . import smart_copy
        packet_source = smart_copy.original_picture(n, cancel, part=require_copy)
    if require_copy:
        if reuse_from:
            source = reuse_from[0]
            mp4 = out.suffix.lower() == ".mp4"
            if not mp4 or reusable_stream(before, source, layout, whole=True) not in ("picture", "movie"):
                if mp4 and excerpt:
                    from . import smart_copy
                    packet_source = smart_copy.excerpt(source, excerpt["first"], n, cancel)
                if not packet_source:
                    raise ValueError("codec copy needs an unchanged picture, whole or one range of it. "
                                     "Omit codec to re-encode the edit.")
        elif not packet_source:
            raise ValueError("codec copy needs one range of a constant-rate H.264 MP4 at its original size, saved as MP4. "
                             "Omit codec to re-encode with these changes.")
    if dry_run:
        usage.note("render", mode="dry_run", frames=n["frames"], changed=(result["changed"] or {}).get("frames"), seconds=round(time.monotonic() - began, 2))
        return result
    rec = private_record or record_path(out)
    source, baseline = reuse_from[0] if reuse_from else out, before
    # Save As keeps unchanged, independently verified streams in a new file.
    whole = bool(reuse_from and private_record and not preview_frames and not out.exists())
    reused = None if draft or out.suffix.lower() != ".mp4" else reusable_stream(baseline, source, layout, whole=whole)
    # A legacy silent edit may have a dummy AAC track. Preserve the requested
    # stream layout even when a previous timeline has the same mix signature.
    if reused in ("mix", "movie") and bool(baseline["sound"].get("omitted")) != _no_soundtrack(n):
        reused = None
    # Never patch an earlier patch. Re-render from clean sources and run the same delivery checks.
    if title_regions and (not private_record or not reuse_from or reused != "mix" or kept or baseline.get("patched_title")
                          or _digest({**baseline["timeline"], "overlays": []}) != _digest({**n, "overlays": []})):
        title_regions = ()
    size_reference = None
    if file_limit:
        if tracks:
            file_limit["subtitle_bytes"] = subtitle_tracks.room(tracks)  # they go in after the picture is encoded
        if reused == "movie" and Path(source).stat().st_size > file_limit["max_bytes"] - file_limit.get("subtitle_bytes", 0):
            # Both streams match. Size the container and audio directly from
            # the verified previous export, then run two passes on the sources.
            size_reference = Path(source)
            reused = "mix"
        title_regions = ()
        if reused == "picture":
            reused = None
    # The prior file also supplies verified picture regions. Silent versions
    # can use those pixels without claiming to have copied an audio stream.
    same_mix = reused == "mix"
    if same_mix and _no_soundtrack(n):
        reused = None
    result["reused"] = reused
    if reused:
        report(0.03, f"Reusing the unchanged {reused}")
    edit_points = bool(private_record and by == "agent" and not file_limit and not draft
                       and out.suffix.lower() == ".mp4" and n["duration"] <= 90
                       and not title_regions and not preview_frames and not n.get("codec"))
    if require_copy and reused not in ("picture", "movie") and not packet_source:
        raise ValueError("The source changed before copying. Check the latest edit.")
    if reused == "movie":
        shutil.copyfile(source, out)
        if _movie_hash(out) != baseline["movie_hash"]:
            raise ValueError("The earlier export changed during copying. Reopen it before editing.")
        if file_limit:
            file_limit["original_bytes"] = out.stat().st_size
        stats = baseline["sound"]
    else:
        copy_from = packet_source[2] if packet_source else None
        if copy_from is not None:
            # A trim keeps the original sound packets as well, unless the edit asks for another mix.
            span = float(copy_from / fps), float(n["frames"] / fps)
            if not reuse_from:
                source_mix = sound.original_aac(n, cancel=cancel, part=True)
            elif excerpt["sound"] and probe(source)["audio"]:
                source_mix = sound.copied(source, *span, cancel=cancel)
            result["copied_span"] = span
        copy_picture = source if reused == "picture" else packet_source[0] if packet_source else None

        def ahead(work, says) -> bool:
            """Do what the picture needs before it is encoded, and leave the encode the rest of the progress."""
            nonlocal report
            rest = report
            if copy_picture or not work(n, lambda share: rest(.04 + .36 * share, says), cancel):
                return False
            report = lambda frac, msg: rest(.4 + .6 * frac, msg)
            return True
        ahead(smooth.prepare, "drawing slow motion")
        if ahead(hide.find, "looking for faces"):
            notes += hide.told(n, before and before.get("timeline"), cancel)
        copy_mix = (source, baseline["sound"]) if same_mix else source_mix
        some = None
        if (not (copy_picture or draft or file_limit or title_regions or n.get("codec")) and out.suffix.lower() == ".mp4"
                and baseline and not (baseline.get("outside") or baseline.get("patched_title"))
                and Path(source).is_file() and baseline.get("movie_hash") == _movie_hash(source)):
            from . import partial
            write = functools.partial(_encode, n, captioned=captioned, draft=False, cancel=cancel, edit_points=edit_points)
            some = partial.encode(n, layout, baseline, source, out, write, sound=copy_mix, report=report, cancel=cancel)
        if some:
            stats, copied, result["encoded"] = some
            if copied:
                result.update(copied_ranges=copied, copied_frames=max(copied, key=lambda span: span[1] - span[0]))
        else:
            stats = _encode(n, out, captioned, draft, report=report, cancel=cancel, copy_picture=copy_picture,
                            copy_mix=copy_mix, copy_from=copy_from, title_regions=title_regions, file_limit=file_limit,
                            edit_points=edit_points, size_reference=size_reference)
    held = [track for track in baseline["timeline"].get("subtitle_tracks") or [] if track["lines"]] if reused == "movie" else []
    if tracks != held and not draft:
        report(0.98, "Adding the subtitle tracks")
        subtitle_tracks.write(out, tracks, cancel)
        if reused == "movie":
            result["reused"] = "streams"
    if packet_source or (require_copy and reused == "picture"):
        from . import smart_copy
        expected = packet_source[1] if packet_source else smart_copy.packets(source, n, cancel)
        if not expected or smart_copy.packets(out, n, cancel) != expected:
            raise ValueError("The output picture packets or their timing changed during copy. No movie was published.")
        result["same_video_packets"] = True
    if reused in ("picture", "movie"):
        # The record says how this picture was drawn, and when its captions show.
        layout = {**layout, "reuse": made.get("reuse"), "streams": {**layout["streams"], "picture": keys.get("picture")}}
        drawn = [tuple(line) for line in baseline["cues"]]
        lines = subtitle_lines(n, drawn)
        result.update(captions=len(lines), speech_captions=len(drawn), title_edit_points=baseline.get("title_edit_points", []))
        if require_copy:
            result["same_video_packets"] = True
    elif edit_points and not packet_source:
        from . import smart_copy
        result["title_edit_points"] = smart_copy.boundaries(n)
    srt = edit.srt(lines)
    if lines:
        result["srt"] = str(out.with_suffix(".srt"))
        out.with_suffix(".srt").write_text(srt)
    elif had_srt:
        out.with_suffix(".srt").unlink(missing_ok=True)
    info = probe(out)
    cards = [[round(s, 3), round(e, 3)] for c, (s, e) in zip(n["video"], spans) if c["kind"] == "title"]
    first = next((c["source"] for c in n["video"] if c["kind"] == "clip"), None)
    music = next((t["under"] for a, t in zip(n["audio"], stats["tracks"]) if a["role"] == "music" and t["under"] is not None), None)
    settings = review_settings(tl, n, bool(cues) or n["captions"] is True, music)
    rec.parent.mkdir(parents=True, exist_ok=True)
    replaced = save_record(rec, {
        "output": str(out), "mtime": out.stat().st_mtime_ns, "rendered_at": time.time(), "by": by,
        "source": first, "timeline": n, "request": tl, "cues": drawn,
        **({"word_events": pops} if pops and cues else {}),
        **({"written": written} if written else {}),  # what shows at a time of the written lines
        **({"srt_hash": _digest(srt)} if lines else {}),
        **({"title_edit_points": result["title_edit_points"]} if result.get("title_edit_points") else {}),
        **({"dialogue": plain(grouped)} if grouped and not cues else {}),
        "cuts": [[c["in"], c["out"]] for c in n["video"] if c["kind"] == "clip"],
        "joins": [round(s + (c["transition"]["frames"] / fps / 2 if c["transition"] else 0), 3)  # a transition's middle
                  for k, (c, (s, _)) in enumerate(zip(n["video"], spans)) if k and k not in timeline.seamless(n)],
        "findings": issues, "card": cards[-1] if n["video"][-1]["kind"] == "title" else None,
        "text_spans": cards + [[o["start"], o["end"]] for o in n["overlays"] if _blocks_captions(o)] + [x[:2] for x in n["subtitles"]],
        "caption_box": baseline.get("caption_box") if reused in ("picture", "movie") else
        [0.0, 1.0] if own.get("captions") else  # the agent's captions may sit anywhere: read the whole frame
        caption_box(n, look, rows_high(n, look, captioned[0]))
        if cues or n["subtitles"] else None,
        **({"patched_title": True} if title_regions or (reused in ("picture", "movie") and baseline.get("patched_title")) else {}),
        "movie_hash": _movie_hash(out) if not draft and out.suffix.lower() == ".mp4" else None, "reused": result["reused"],
        "sound": stats, "settings": settings, "layout": layout, "took": round(time.monotonic() - began, 2)})
    result.update(duration=info["duration"], sound=stats, replaced=None if private_record else replaced)
    report(1.0, "done")
    usage.note("render", mode="draft" if draft else "full", frames=n["frames"], changed=(result["changed"] or {}).get("frames"), seconds=round(time.monotonic() - began, 2))
    return result


def render(idx: edit.Index, cuts: list, output, captions: bool | None = None, size: str | None = None,
           fit: str | None = None, focus: list[float] | None = None, end_card: list[str] | None = None,
           card_seconds=2.0, length: float | None = None, purpose: str | None = None, limit: bool = True,
           audio: list | None = None, draft: bool = False, dry_run: bool = False, caption_style: dict | None = None,
           caption_file: str | None = None, report=lambda frac, msg: None,
           cancel: threading.Event | None = None, preview_frames=None) -> dict:
    """The simple case: parts of one video back to back. With `length`, the video comes out that long: the end
    card lasts whatever the cuts leave, 1 to 3 s, and without a card the cuts must already add up to it.
    Unless limit is False (the user's own edit), cuts over twice the length the user keeps for this purpose
    are refused when length is not given. `audio` adds music or other sound, and `caption_style` and
    `caption_file` set how the captions look and the agent's own script, as in a timeline."""
    if not cuts:
        raise ValueError("the cut list is empty")
    fps = idx.meta.get("fps") or 30.0
    cuts = [[round(edit.secs(s), 3), round(edit.secs(e), 3)] for s, e in cuts]
    content = sum(max(1, round((e - s) * fps)) for s, e in cuts) / fps
    if limit and length is None and (why := feedback.too_long(purpose, content)):
        raise ValueError(why)
    tl = timeline.from_cuts(idx.source, cuts, fps, captions, size, fit, focus, end_card, card_seconds, length, purpose)
    tl.update(length=length, audio=audio or [], caption_style=caption_style, caption_file=caption_file)
    return render_timeline(tl, output, draft=draft, dry_run=dry_run, report=report, cancel=cancel, preview_frames=preview_frames)


def changed_line(ch: dict) -> str:
    """What a render's "changed" says, with the call that previews the change when a full render is slow."""
    if not ch["frames"]:
        return "no frame changed since the last render to this path"
    (a, b), total, fps = ch["frames"], ch["of"], Fraction(ch["fps"])
    ranges = ch.get("ranges") or []
    if len(ranges) > 1:
        spans = ", ".join(f"[{s}, {e})" for s, e in ranges[:8])
        if len(ranges) > 8:
            spans += f" and {len(ranges) - 8} more ranges"
        return f"frames {spans} of {total} may differ since the last render to this path. Preview each range separately."
    line = f"frames [{a}, {b}) of {total} ({float(a / fps):.2f}-{float(b / fps):.2f} s) changed since the last render to this path"
    if ch["took"] >= SLOW and 5 * (b - a) < total:
        line += (f", which took {ch['took']:.0f} s: to look at them before rendering the whole edit, render "
                 f"preview_frames: [{a}, {b}] to a new output path")
    return line


def report(r: dict) -> str:
    if "preview_frames" in r:
        first, end = r["preview_frames"]
        where = "dry run" if r["dry_run"] else f"{r['output']} ({r['mix']})"
        lines = [f"Range preview [{first}, {end}) at {r['fps']} fps, {r['duration']:.3f} s: {where}"]
        if r.get("audition"):
            lines += _audition_lines(r["audition"])
        lines += records.shot_lines(r.get("shots"))
        return "\n".join(lines)
    n = r["timeline"]
    if r["dry_run"]:
        lines = ["not rendered (dry run). It would play:", r["described"]]
    else:
        caps = f"{r['captions']} caption lines burned in (also in {r['srt']})" if r["captions"] else "no captions"
        lines = [f"wrote {r['output']}: {r['duration']:.2f} s, {r['width']}x{r['height']}, {len(n['video'])} clips, {caps}"
                 + (" (draft quality)" if r["draft"] else ""), r["described"]]
        if r.get("reused"):
            lines.append(f"Copied the unchanged {r['reused']} stream without re-encoding.")
        if r.get("encoded"):
            lines.append(f"Encoded {r['encoded']} of {n['frames']} frames. The others are copied from the earlier version.")
        simple = timeline.cuts_of(n)
        if simple:
            f = timeline.rate(n)
            exact = [[c["in"], round(c["in"] + float(c["frames"] / f), 3)] for c in n["video"] if c["kind"] == "clip"]
            lines.append(f"cuts as rendered (whole frames): {json.dumps(exact)}")
        s = r["sound"]
        if s and s["loudness"] is not None:
            lines.append(f"sound: {s['loudness']:.1f} LUFS, peak {s['peak']:.1f} dBFS"
                         + (f", moved {s['change']:+.1f} dB toward {s['target']:g} LUFS" if s["target"] is not None and s["change"] else "")
                         + (f", the loudest peaks limited by up to {s['limited']:g} dB" if s.get("limited") else "")
                         + (f", {s['held_back']:.1f} dB short of the target so the peaks do not distort" if s["held_back"] > 0.5 else "")
                         + (f", music ducked for {s['ducked']:.1f} s" if s["ducked"] else ""))
            for a, t in zip(n["audio"], s["tracks"]):
                if a["under"] is not None and t["under"] is None and a["role"] != "voice" and not a.get("lost"):
                    lines.append(f"{Path(a['source']).name}: the clips are silent, so there are no voices to sit under "
                                 "and it keeps its own level")
    if r.get("changed"):
        lines.insert(2, changed_line(r["changed"]))
    lines += ((r.get("widened") or []) + (r.get("camera") or []) + (r.get("story") or [])
              + records.shot_lines(r.get("shots")) + (r.get("notes") or []))
    if r.get("audition"):
        lines += _audition_lines(r["audition"])
    if r.get("replaced"):
        lines.append(f"this replaced a version with changes made outside framx ({'; '.join(r['replaced'])}), which are not "
                     "in this render: make them again and adopt it, or put them in the timeline")
    if r.get("words"):
        lines.append(f"words as they play, in output seconds: {r['words']['path']} ({r['words']['words']} words, "
                     f"{r['words']['captions']} captions as framx groups them)")
    if r["applied"]:
        lines.append("from the user's profile: " + feedback.in_words(r["applied"]))
    if r["clipped"]:  # first, after the file line, so they are read
        lines[1:1] = [f"problems to fix before you hand it over ({len(r['clipped'])}):"] + [f"{k}. {m}" for k, m in enumerate(r["clipped"], 1)]
    return "\n".join(lines)
