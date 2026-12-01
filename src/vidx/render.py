"""Render a timeline into a video file: every clip a whole number of frames, the sound mixed to the sample,
text drawn from one subtitle script. The simple case, parts of one video with captions, goes through the
same path."""
import functools
import hashlib
import json
import math
import os
import re
import subprocess
import tempfile
import threading
import time
import unicodedata
from fractions import Fraction
from pathlib import Path

import numpy as np

from . import edit, feedback, sound, timeline
from .checks import finding
from .edit import cache_dir
from .media import ffmpeg, probe, sdr

FONTS = "/System/Library/Fonts/Supplemental"  # Arial is here on every macOS install


def record_path(output) -> Path:
    """Where render notes what it made, so the app and check_video know the timeline behind a file."""
    return cache_dir() / "renders" / (hashlib.sha1(str(Path(output).expanduser().resolve()).encode()).hexdigest()[:12] + ".json")


def rendered_here(out: Path) -> bool:
    """Whether vidx made this file and nothing changed it since, so a new render may replace it."""
    rec = record_path(out)
    if not rec.exists():
        return False
    try:
        return json.loads(rec.read_text()).get("mtime") == out.stat().st_mtime_ns
    except (OSError, ValueError):
        return False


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


def ass_colour(hex_: str) -> str:
    """#RRGGBB or #RRGGBBAA as ASS writes it: &HAABBGGRR, where AA 00 is opaque."""
    h = hex_.lstrip("#")
    alpha = 255 - int(h[6:8], 16) if len(h) == 8 else 0
    return f"&H{alpha:02X}{h[4:6]}{h[2:4]}{h[0:2]}".upper()


def ass_text(s: str) -> str:
    return "\\N".join(" ".join(line.replace("\\", "/").replace("{", "(").replace("}", ")").split()) for line in str(s).splitlines())


def caption_look(n: dict, cjk: bool = False) -> dict:
    """How a timeline's captions are drawn, in pixels: vidx's default for the frame's shape with caption_style on
    top. Heavy white type with an outline and a soft shadow, at most two rows, the word being spoken in yellow (key
    words instead, when the style names them; neither for Chinese or Japanese unless asked). In a 9:16 phone frame
    the block sits above the bottom quarter and in from the right, where TikTok, Reels and Shorts draw their own
    text and buttons; elsewhere it sits a little above the bottom, clear of a player's controls. `cjk` says the
    speech is Chinese or Japanese, which picks the font and how wide a character draws."""
    w, h = n["size"]
    look = timeline.caption_style(n.get("caption_style"), (w, h)) or {}  # also reads a record made before scales
    phone = feed(w, h)
    font = look.get("font") or ("PingFang SC" if cjk else "Arial Black")
    face, latin, han = timeline.CAPTION_FONTS[font]
    size = min(w, h) * (0.088 if phone else 0.08) * look.get("size", 1)
    side = w * (0.12 if phone else 0.1)
    edge = w * 0.03  # an area reaching the frame's edge keeps this much, for the outline and wide letters such as "m"
    left, right = (max(edge, w * look["area"][0]), max(edge, w * (1 - look["area"][1]))) if look.get("area") else (side, side)
    per = (han / 2 if cjk else latin) + SPACING  # edit.width counts a Chinese or Japanese character as two
    highlight = look.get("highlight")
    if highlight is None:
        highlight = timeline.HIGHLIGHT if look.get("keywords") or not cjk else False
    outline = size * 0.09
    # captions take two rows at most; the agent's own subtitles, which libass wraps, as many as their width needs
    rows = max([2] + [math.ceil(edit.width(t) * size * per / (w - left - right)) for _, _, t in n.get("subtitles") or []])
    lowest = (1.1 * size * rows + 2 * outline) / h + 0.02  # placed higher, the first row would leave the frame
    return {"face": face, "size": size, "colour": look.get("color") or "#FFFFFF", "highlight": highlight,
            "keywords": look.get("keywords") or [], "box": look.get("background"), "rows": rows,
            "bottom": max(lowest, look.get("position") or (0.73 if phone else 0.85 if h > w else 0.88)),
            "left": left, "right": right, "per": per, "max_chars": max(4, int((w - left - right) / (size * per))),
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
    and when `spoken`, from the moment it is spoken until the next word starts. Punctuation keeps the text colour."""
    base, mark = ass_bgr(look["colour"]), look["highlight"] and ass_bgr(look["highlight"])
    words = [w for row in rows for w in row]
    out, k = [], 0
    for row in rows:
        text, prev = "", ""
        for w in row:
            sep = "" if not prev or edit.TIGHT.match(w[2][:1]) or edit.TIGHT.match(prev[-1:]) else " "
            lead, core, tail = edit.outer(w[2])
            if mark and core and (w[3] if look["keywords"] else spoken):
                if look["keywords"]:
                    tags = f"\\1c{mark}"
                else:
                    a = max(0, round((w[0] - start) * 1000))
                    b = max(a + 1, round(((words[k + 1][0] if k + 1 < len(words) else w[1]) - start) * 1000))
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


def text_y(o: dict, n: dict, box: list | None) -> float:
    """Where a text overlay's centre sits, as a share of the frame's height. "bottom" (0.8) moves up above the
    captions when they would cover it, as they do in square and wide frames."""
    pos = o["position"]
    if not isinstance(pos, str):
        return pos[1]
    y = {"top": 0.12, "center": 0.5, "bottom": 0.8}[pos]
    half = min(n["size"]) * o["size"] * 0.6 * len(o["text"].splitlines() or [""]) / n["size"][1]
    if pos == "bottom" and box and y - half < box[1] and y + half > box[0]:
        y = box[0] - half - 0.02
    return y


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
    caption = style("Caption", look["size"], ass_colour(look["colour"]), True, look["outline"] * (0.5 if boxed else 1),
                    ass_colour(boxed) if boxed else "&H90000000", 4 if boxed else 1, 2, h * (1 - look["bottom"]),
                    look["left"], look["right"], look["face"], look["size"] * 0.3 if boxed else look["shadow"], "&H00000000")
    caption = caption.replace(",100,100,0,0,", f",100,100,{look['size'] * SPACING:.1f},0,", 1)
    styles = [caption, style("Title", unit * 0.09, "&H00FFFFFF", True, 0, "&H00000000", 1, 5, 0),
              style("Line", unit * 0.055, "&H00E6E6E6", False, 0, "&H00000000", 1, 5, 0)]
    events = []
    room = w - look["left"] - look["right"]
    for s, e, rows in cues:
        if isinstance(rows, str):
            rows = [[(s, e, x, False) for x in line.split()] for line in rows.splitlines()]
        wide = max(edit.width(edit.join(x[2] for x in row)) for row in rows) * look["size"] * look["per"]
        fit = f"\\fscx{int(100 * room / wide)}\\fscy{int(100 * room / wide)}" if wide > room else ""  # one long word
        flat = "\\fsp0" if shaped("".join(x[2] for row in rows for x in row)) else ""
        events.append(f"Dialogue: 0,{ass_time(s)},{ass_time(e)},Caption,,0,0,0,,{{\\q2{fit}{flat}}}{marked(rows, s, look)}")
    for s, e, t in n["subtitles"]:  # the agent's own lines, as written: libass wraps them, and key words are coloured
        flat = "{\\fsp0}" if shaped(t) else ""
        events.append(f"Dialogue: 0,{ass_time(s)},{ass_time(e)},Caption,,0,0,0,,{flat}{keyed_text(t, look)}")
    for c, (s, e) in zip(n["video"], timeline.times(n)):
        if c["kind"] == "title":
            text = "{\\fad(250,0)}" + ass_text(c["title"][0]) + ("\\N{\\rLine}" + "\\N".join(map(ass_text, c["title"][1:])) if c["title"][1:] else "")
            events.append(f"Dialogue: 1,{ass_time(s)},{ass_time(e)},Title,,0,0,0,,{text}")
    box = caption_box(n, look, look["rows"]) if cues or n["subtitles"] else None
    for k, o in enumerate(n["overlays"]):
        if o["kind"] != "text":
            continue
        size, boxed = unit * o["size"], bool(o["background"])
        styles.append(style(f"T{k}", size, ass_colour(o["color"]), o["bold"], size * 0.35 if boxed else size * 0.06,
                            ass_colour(o["background"]) if boxed else "&H00000000", 3 if boxed else 1, 5, 0))
        x, y = (0.5 if isinstance(o["position"], str) else o["position"][0]), text_y(o, n, box)
        fade = round(o["fade"] * 1000)
        tags = f"\\an5\\pos({round(x * w)},{round(y * h)})" + (f"\\fad({fade},{fade})" if fade else "") \
            + (f"\\alpha&H{round(255 * (1 - o['opacity'])):02X}&" if o["opacity"] < 1 else "")
        events.append(f"Dialogue: 2,{ass_time(o['start'])},{ass_time(o['end'])},T{k},,0,0,0,,{{{tags}}}{ass_text(o['text'])}")
    if not events:
        return None
    return "\n".join(["[Script Info]", "ScriptType: v4.00+", f"PlayResX: {w}", f"PlayResY: {h}", "WrapStyle: 0",
                      "ScaledBorderAndShadow: yes", "", "[V4+ Styles]",
                      ("Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, "
                       "Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, "
                       "MarginL, MarginR, MarginV, Encoding"), *styles, "",
                      "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text", *events, ""])


# --- the picture ---

def last_frame(c: dict, fps: Fraction) -> dict:
    """A clip that holds the last frame another clip shows: what a blurred title background starts from."""
    if c["kind"] == "clip":
        return {**c, "kind": "freeze", "at": c["in"] if c["reverse"] else max(c["in"], c["out"] - float(1 / fps)), "zoom": None}
    return {**c, "zoom": None}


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


BARS = 0.22  # at most this share of a tall frame's height goes to the blurred fill when following needs a wider view


MISS = 0.15  # a view that loses the subject in more of a clip's looked-at frames than this is widened further
WIDER = (0.35, 0.5)  # shares of a tall frame's height the blurred fill may take, tried in turn, before the whole picture


@functools.lru_cache(maxsize=64)
def _plan(source: str, a: float, b: float, size: tuple[int, int], mtime: int) -> tuple[tuple, float, float, float]:
    from . import follow
    idx = index_of(source)
    cuts = [s["s"] for s in idx.shots] if idx else []
    src = probe(source)
    native = min(1.0, (size[0] / size[1]) / (src["width"] / src["height"])) if src["width"] else 0.5
    first = follow.width(source, a, b, native, min(1.0, native / (1 - BARS)))
    tries = [first] + [x for x in [min(1.0, native / (1 - f)) for f in WIDER] + [1.0] if x > first + 0.01]
    for window in tries:
        keys = follow.path(source, a, b, cuts, window)
        share = follow.misses(source, a, b, keys, window)
        if share <= MISS:
            break
    return tuple(keys), native, window, share


def follow_plan(c: dict, size: tuple[int, int]) -> tuple[list[tuple[float, float]], float, float]:
    """The crop window's path over a clip that follows its subject (seconds from the clip's in point, x), with
    the window's width as a share of the picture: the native one, and the one used. The window widens, the
    picture showing smaller over a blurred fill, until the subject stays in it in all but MISS of the frames
    Vision looked at: first as far as the subject's own span needs (BARS), then further for action too wide
    or fast to follow, up to the whole picture."""
    keys, native, window, _ = _plan(c["source"], c["in"], c["out"], tuple(size), Path(c["source"]).stat().st_mtime_ns)
    return list(keys), native, window


def widened(n: dict) -> list[str]:
    """Notes on follow clips whose view had to widen past BARS for their action."""
    notes = []
    w, h = n["size"]
    for k, c in enumerate(n["video"], 1):
        if c["focus"] == "follow" and c["kind"] == "clip" and c["fit"] == "crop":
            _, native, window, share = _plan(c["source"], c["in"], c["out"], tuple(n["size"]), Path(c["source"]).stat().st_mtime_ns)
            if window > min(1.0, native / (1 - BARS)) + 0.01:
                tall = min(1.0, native / window)
                notes.append(f"video clip {k}: the action is too wide or fast for a {w}x{h} crop, so the view widens to "
                             + ("the whole picture" if window >= 0.999 else f"{window:.0%} of the picture's width")
                             + f", which fills {tall:.0%} of the frame's height over a blurred fill"
                             + (f"; even so the subject leaves it in {share:.0%} of the clip" if share > MISS else "")
                             + "; to keep a tight crop, split the clip where the subject moves and give each part its "
                               "own fixed focus, and check_video then looks at whether each part cuts the subject")
    return notes


def follow_expr(c: dict, fps: float, size: tuple[int, int]) -> tuple[str, float, float]:
    """Where the crop window's centre is over a clip that follows its subject, as an expression of the clip's
    own time (the path found in the source, at the clip's speed and direction), with the window's width as a
    share of the picture: the native one, and the one the subject needs (wider shows the picture smaller)."""
    from . import follow
    keys, native, window = follow_plan(c, size)
    span = (c["out"] - c["in"]) / c["speed"]
    keys = [(t / c["speed"], x) for t, x in keys]
    if c["reverse"]:
        keys = [(max(0.0, span - t), x) for t, x in reversed(keys)]
    return follow.expr(keys), native, window


def crop_rows(c: dict, size, src_size, k: int) -> tuple[float, float]:
    """The rows of the source picture (top, bottom, as shares of its height) that a cropped clip shows at its
    k-th frame: what graph's crop window, centred on the focus, and its zoom keep."""
    (w, h), (sw, sh) = size, src_size
    tall = sh * max(w / sw, h / sh)  # the source's height once scaled to cover the frame
    fy = 0.5 if c["focus"] == "follow" else c["focus"][1]
    top, span = max(0.0, min(tall - h, fy * tall - h / 2)) / tall, h / tall
    if c["zoom"]:
        z0, z1 = c["zoom"]
        z = z0 + (z1 - z0) * min(k, c["frames"] - 1) / max(1, c["frames"] - 1)
        top, span = top + span * (1 - 1 / z) * fy, span / z
    return top, top + span


def graph(n: dict) -> tuple[list[str], str]:
    """ffmpeg inputs and the filter graph that draws the timeline's picture into [vout], before text."""
    w, h = n["size"]
    fps = timeline.rate(n)
    rate, sec = n["fps"], lambda f: f"{float(f / fps):.6f}"
    ins, parts, count = [], [], [0]

    def source(c: dict) -> str:
        k = count[0]
        count[0] += 1
        if c["kind"] == "clip":
            ins.extend(["-ss", f"{c['in']:.3f}", "-t", f"{c['out'] - c['in'] + 0.5:.3f}", "-i", c["source"]])
        elif c["kind"] == "freeze":  # the half second up to the frame, whose last frame is the one on screen then
            lead = min(c["at"], 0.5)
            ins.extend(["-ss", f"{c['at'] - lead:.6f}", "-t", f"{lead + 0.001:.6f}", "-i", c["source"]])
        elif c["kind"] == "image":
            if c["image"].lower().endswith(".gif"):
                ins.extend(["-stream_loop", "-1", "-t", sec(c["frames"] + 2), "-i", c["image"]])
            else:
                ins.extend(["-loop", "1", "-framerate", rate, "-t", sec(c["frames"] + 2), "-i", c["image"]])
        else:
            ins.extend(["-f", "lavfi", "-t", sec(c["frames"] + 2), "-i", f"color=c=0x{c['color'].lstrip('#')[:6]}:s={w}x{h}:r={rate}"])
        return f"[{k}:v:0]"

    def fitted(label: str, c: dict, tag: str) -> str:
        """Filters that bring a picture to the output size the way the clip asks, from `label` to a new label."""
        fx, fy = (0.5, 0.5) if c["focus"] == "follow" else c["focus"]
        if c["focus"] == "follow" and c["kind"] == "clip" and c["fit"] == "crop":
            path, native, window = follow_expr(c, float(fps), (w, h))
            fx = "(" + path + ")"
            if window > native + 0.01:  # the subject needs more than the frame holds: show the picture a little
                fw = round(w * 1 / window / 2) * 2  # smaller, over a blurred fill, and follow inside it
                parts.append(f"{label}split[{tag}a][{tag}b];[{tag}a]scale={w}:{h}:force_original_aspect_ratio=increase,"
                             f"crop={w}:{h},boxblur=lr={max(2, min(w, h) // 30)}:lp=2,eq=brightness=-0.12[{tag}bg];"
                             f"[{tag}b]scale={fw}:-2,crop={w}:ih:'max(0,min(iw-ow,{fx}*iw-ow/2))':0[{tag}fg];"
                             f"[{tag}bg][{tag}fg]overlay=0:(H-h)/2[{tag}f]")
                return f"[{tag}f]"
        if c["fit"] == "blur":
            parts.append(f"{label}split[{tag}a][{tag}b];[{tag}a]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},"
                         f"boxblur=lr={max(2, min(w, h) // 30)}:lp=2,eq=brightness=-0.12[{tag}bg];"
                         f"[{tag}b]scale={w}:{h}:force_original_aspect_ratio=decrease[{tag}fg];"
                         f"[{tag}bg][{tag}fg]overlay=(W-w)/2:(H-h)/2[{tag}f]")
            return f"[{tag}f]"
        if c["fit"] == "pad":
            f = f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2"
        else:  # the crop window centred on the focus point, kept inside the picture
            f = (f"scale={w}:{h}:force_original_aspect_ratio=increase,"
                 f"crop={w}:{h}:'max(0,min(iw-ow,{fx}*iw-ow/2))':'max(0,min(ih-oh,{fy}*ih-oh/2))'")
        parts.append(f"{label}{f}[{tag}f]")
        return f"[{tag}f]"

    labels = []
    for k, c in enumerate(n["video"]):
        tag, frames = f"c{k}", c["frames"]
        base = {**_title_base(n["video"], k, fps), "frames": frames} if c["kind"] == "title" and c["background"] == "blur" \
            else {**c, "kind": "color", "color": c["background"]} if c["kind"] == "title" else c
        label = source(base)
        if base["kind"] == "clip":
            head = f"setpts=(PTS-STARTPTS)/{base['speed']:g},fps={rate},tpad=stop_mode=clone:stop={frames},trim=end_frame={frames}" \
                + (",reverse" if base["reverse"] else "")
        elif base["kind"] == "freeze":  # even at the very end of the file, where a seek to the time finds nothing
            head = f"reverse,trim=end_frame=1,setpts=PTS-STARTPTS,fps={rate},trim=end_frame=1,tpad=stop_mode=clone:stop={frames - 1}"
        elif base["kind"] == "image":
            head = f"fps={rate},tpad=stop_mode=clone:stop={frames},trim=end_frame={frames}"
        else:
            head = f"fps={rate},trim=end_frame={frames}"
        own = f",{c['filters']}" if c["filters"] and base["kind"] != "color" else ""  # on the clip's own picture, before it is fitted
        to_sdr = sdr(base.get("hdr"))  # at the output size: a fraction of the cost at 4K,
        early = to_sdr if own else ""  # unless the clip's own filters need the SDR picture
        parts.append(f"{label}{head}{early},setpts=PTS-STARTPTS{own}[{tag}h]")
        label = fitted(f"[{tag}h]", base, tag) if base["kind"] != "color" else f"[{tag}h]"
        tail = [to_sdr[1:]] if to_sdr and not early else []
        if c["kind"] == "title" and c["background"] == "blur":  # blurred and darkened under the card's text
            tail += [f"boxblur=lr={max(2, min(w, h) // 40)}:lp=2", "drawbox=x=0:y=0:w=iw:h=ih:color=black@0.55:t=fill"]
        if c["zoom"]:
            z0, z1 = c["zoom"]
            fx, fy = (0.5, 0.5) if c["focus"] == "follow" else c["focus"]
            tail += [f"scale={2 * w}:{2 * h}", f"zoompan=z='{z0}+({z1}-{z0})*on/{max(1, frames - 1)}':x='(iw-iw/zoom)*{fx}'"
                                                f":y='(ih-ih/zoom)*{fy}':d=1:s={w}x{h}:fps={rate}"]
        if c["look"]:
            tail.append("eq=" + ":".join(f"{key}={float(v):g}" for key, v in c["look"].items()))
        parts.append(f"{label}{','.join(tail + ['setsar=1', 'format=yuv420p', 'settb=AVTB'])}[{tag}]")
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
            parts.append("".join(f"[{labels[k]}]" for k in g) + f"concat=n={len(g)}:v=1:a=0,settb=AVTB[g{j}]")
            names.append(f"g{j}")
    cur, have = names[0], sum(n["video"][k]["frames"] for k in groups[0])
    for j, g in enumerate(groups[1:], 1):
        t = n["video"][g[0]]["transition"]
        parts.append(f"[{cur}][{names[j]}]xfade=transition={XFADE.get(t['type'], t['type'])}:duration={sec(t['frames'])}:offset={sec(have - t['frames'])},"
                     f"settb=AVTB[x{j}]")
        cur, have = f"x{j}", have - t["frames"] + sum(n["video"][k]["frames"] for k in g)
    parts.append(f"[{cur}]fps={rate},trim=end_frame={n['frames']},setpts=PTS-STARTPTS[base]")
    cur = "base"
    for k, o in enumerate(n["overlays"]):
        if o["kind"] != "media":
            continue
        i, dur = count[0], o["end"] - o["start"]
        count[0] += 1
        if o["still"] and o["path"].lower().endswith(".gif"):
            ins.extend(["-stream_loop", "-1", "-t", f"{dur + 0.5:.3f}", "-i", o["path"]])
        elif o["still"]:
            ins.extend(["-loop", "1", "-framerate", rate, "-t", f"{dur + 0.5:.3f}", "-i", o["path"]])
        else:
            ins.extend(["-ss", f"{o['in']:.3f}", "-t", f"{dur + 0.5:.3f}", "-i", o["path"]])
        bx, by, bw, bh = (round(o["box"][0] * w), round(o["box"][1] * h), round(o["box"][2] * w), round(o["box"][3] * h))
        f = [f"fps={rate}"]
        if o["still"] and o["path"].lower().endswith(".gif"):
            f += [f"tpad=stop_mode=clone:stop_duration={dur + 0.5:.3f}", f"trim=duration={dur + 0.5:.3f}"]
        f += [f"scale={bw}:{bh}:force_original_aspect_ratio=decrease{sdr(o.get('hdr'))}", "format=rgba"]
        if o["opacity"] < 1:
            f.append(f"colorchannelmixer=aa={o['opacity']:g}")
        if o["fade"]:
            f += [f"fade=t=in:st=0:d={o['fade']:g}:alpha=1", f"fade=t=out:st={max(0.0, dur - o['fade']):.3f}:d={o['fade']:g}:alpha=1"]
        parts.append(f"[{i}:v:0]{','.join(f)},setpts=PTS-STARTPTS+{o['start']:.3f}/TB[o{k}]")
        parts.append(f"[{cur}][o{k}]overlay=x='{bx}+({bw}-w)/2':y='{by}+({bh}-h)/2':enable='between(t,{o['start']:.3f},{o['end']:.3f})'"
                     f":eof_action=pass[b{k}]")
        cur = f"b{k}"
    parts.append(f"[{cur}]null[vout]")
    return ins, ";".join(parts)


# --- rendering ---

def speech_of(n: dict) -> list:
    """The speech a timeline plays, in output order: clips with their sound on and voice tracks, each as
    (name, index, in, out, output start, speed). Both are captioned and checked."""
    spans, indexes = timeline.times(n), {}

    def index(src):
        if src not in indexes:
            indexes[src] = index_of(src)
        return indexes[src]
    speech = [(f"video clip {k}", index(c["source"]), c["in"], c["out"], s, c["speed"])
              for k, (c, (s, _)) in enumerate(zip(n["video"], spans), 1)
              if c["kind"] == "clip" and not c["mute"] and not c["reverse"] and index(c["source"])]
    speech += [(f"audio {k}", index(a["source"]), a["in"], round(a["in"] + (a["end"] - a["start"]) * a["speed"], 3), a["start"], a["speed"])
               for k, a in enumerate(n["audio"], 1) if a["role"] == "voice" and not a["loop"] and index(a["source"])]
    return sorted(speech, key=lambda x: x[4])


def timeline_findings(n: dict, speech: list | None = None, captioned: tuple | None = None, placed: bool = True) -> list[dict]:
    """What a timeline gets wrong that can be told without watching it: cut edges that clip a word, lines in
    another language without subtitles, music joined between bar lines or inside a sung line, and, unless `placed`
    is False (a file rendered before vidx placed captions this way), captions placed where a phone app draws its
    own text and buttons and text that covers the captions."""
    speech = speech_of(n) if speech is None else speech
    edges = [finding(f'Cut interrupts “{word}”', detail, at + (t - a) / speed, track=first if t == a else last)
             for first, last, idx, a, b, at, speed in played_through(speech, n)
             for t, word, detail in edit.clipped_edges(idx, a, b)]
    found = edges + unsubtitled(speech, n["subtitles"]) + off_the_bar(n)
    if placed:
        found += caption_place(n, *(captioned or _caption_cues(n, speech)))
    return found


def caption_place(n: dict, cues: list, look: dict) -> list[dict]:
    """Captions that caption_style placed under a phone app's own text and buttons (the bottom quarter and right
    edge of a 9:16 frame), and text overlays that cover the captions while they are up."""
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
                           + ('"position": null for vidx\'s placement (null also clears one the user\'s profile keeps), '
                              "or 0.73 or less" if low else '"area": null, or keep its right edge at 0.88 or less'),
                           spans[0][0], spans[-1][1], track="captions"))
    rows = max([len(r) for *_, r in cues if not isinstance(r, str)] + [look["rows"] if n["subtitles"] else 1])
    top, bottom = caption_box(n, look, rows)
    box = caption_box(n, look, look["rows"])
    unit = min(w, h)
    for k, o in enumerate(n["overlays"], 1):
        if o["kind"] != "text":
            continue
        y = text_y(o, n, box)
        half = unit * o["size"] * 0.6 * len(o["text"].splitlines() or [""]) / h
        hit = [(max(s, o["start"]), min(e, o["end"])) for s, e in spans if s < o["end"] and e > o["start"]]
        if y - half < bottom and y + half > top and hit:
            out.append(finding("Text covers the captions",
                               f"text overlay {k} (“{o['text'][:40]}”) sits across the captions, which span {top:.2f} to "
                               f"{bottom:.2f} of the frame's height, at {hit[0][0]:.1f}-{hit[-1][1]:.1f} s: move it with "
                               '"position": "top", "bottom" or [x, y] clear of them, or move the captions with caption_style '
                               "position", hit[0][0], hit[-1][1]))
    return out


def played_through(speech: list, n: dict) -> list:
    """Speech spans joined where clips play their sound straight on (timeline.sound_runs), as when a passage is
    split to frame each part: the mix plays them as one stretch, so the seam is no cut and no caption break. Each
    span as (first clip, last clip, index, in, out, output start, speed); voice tracks stay as they are."""
    run_of = {k: r[0] for r in timeline.sound_runs(n) for k in r}
    out, open_run = [], {}
    for what, idx, a, b, at, speed in speech:
        k = int(what.rsplit(" ", 1)[1]) - 1 if what.startswith("video clip ") else None
        r = run_of.get(k)
        if r is not None and r in open_run:
            j = open_run[r]
            first, _, pidx, pa, _, pat, psp = out[j]
            out[j] = (first, what, pidx, pa, b, pat, psp)
            continue
        if r is not None:
            open_run[r] = len(out)
        out.append((what, what, idx, a, b, at, speed))
    return out


def problems(n: dict, speech: list | None = None, captioned: tuple | None = None) -> list[str]:
    return [issue["detail"] for issue in timeline_findings(n, speech, captioned)]


def taste(n: dict) -> dict:
    """The choices of a timeline that carry over to the next video: how captions look, whether crops follow
    their subject, how the music sits (comes up between the voices, fades out), and beat snapping."""
    crops = [c for c in n["video"] if c["kind"] == "clip" and c["fit"] == "crop"]
    music = [a for a in n["audio"] if a["role"] == "music"]
    return {"caption_style": n.get("caption_style"),
            "reframe": ("follow" if any(c["focus"] == "follow" for c in crops) else "still") if crops else None,
            "duck": bool(music[0]["duck"]) if music else None,
            "music_fade": music[0]["fade_out"] if music else None,
            "snap": n["snap"]["to"] if n.get("snap") else None}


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
                                       f"(\"{s['text'][:60]}\"): add one to the timeline's subtitles, in English", t0, t1, track=what))
    return out


def off_the_bar(n: dict) -> list[dict]:
    """Music that starts or stops between bar lines without a fade: a join in the middle of a bar is heard."""
    from . import sound
    out = []
    for k, a in enumerate(n["audio"], 1):
        if a["role"] != "music":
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
                               "start on a bar, or fade in", a["start"], track=f"audio {k}"))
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
                                       track=f"audio {k}"))
        if not natural and a["fade_out"] < 0.3 and off(stop) > max(0.06, 0.15 * gap):
            near = float(bars[np.argmin(np.abs(bars - stop))])
            out.append(finding("Music ends between bars",
                               f"leaves the song at {stop:.2f} s, between bar lines (nearest bar {near:.2f} s): "
                               "end on a bar, or fade out", a["end"], track=f"audio {k}"))
    return out


HISTORY_LIMIT = 20  # previous timeline snapshots kept per rendered output for Revert


def _snapshot(rec: dict, seq: int) -> dict:
    tl = rec["timeline"]
    st = rec.get("settings") or {}
    return {"id": f"v{seq}", "time": rec.get("rendered_at") or time.time(), "by": rec.get("by") or "agent",
            "duration": round(float(tl["duration"]), 2),
            "size": st.get("size") or f"{tl['size'][0]}x{tl['size'][1]}",
            "clips": len(tl.get("video") or []), "request": rec["request"]}


def _defaults(tl: dict, use_defaults: bool) -> tuple[dict, dict]:
    tl = dict(tl)
    applied = {}
    kept = feedback.defaults(tl.get("purpose")) if use_defaults else {}
    for field in feedback.DEFAULTABLE:
        if field in kept and tl.get(field) is None:
            tl[field] = applied[field] = kept[field]
    own, style = tl.get("caption_style"), kept.get("caption_style")
    if isinstance(own, dict) and isinstance(style, dict) and own is not style:  # the agent's keys over the user's look
        extra = {k: v for k, v in style.items() if k not in own and k not in timeline.PER_VIDEO and v is not None}
        if extra:
            tl["caption_style"], applied["caption_style"] = {**extra, **own}, extra
    if kept.get("reframe") and tl.get("focus") is None and not any(isinstance(c, dict) and c.get("focus") for c in tl.get("video") or []):
        tl["focus"] = "follow" if kept["reframe"] == "follow" else [0.5, 0.5]
        applied["reframe"] = kept["reframe"]
    for field, key in (("duck", "duck"), ("music_fade", "fade_out")):
        if field in kept and any(isinstance(a, dict) and a.get("role", "music") == "music" and key not in a for a in tl.get("audio") or []):
            tl["audio"] = [{**a, key: kept[field]} if isinstance(a, dict) and a.get("role", "music") == "music" and key not in a else a
                           for a in tl["audio"]]
            applied[field] = kept[field]
    if "music" in kept and any(a.get("role", "music") == "music" and "gain" not in a and a.get("under") is None
                               for a in tl.get("audio") or [] if isinstance(a, dict)):
        tl["audio"] = [{**a, "under": kept["music"]} if a.get("role", "music") == "music" and "gain" not in a
                       and a.get("under") is None else a for a in tl["audio"]]
        applied["music"] = kept["music"]
    return tl, applied


def _caption_cues(n, speech) -> tuple[list, dict]:
    """The captions a timeline burns in, each as (start, end, rows) with its words timed, and how they look."""
    look = caption_look(n, spoken_cjk(speech))
    if n["captions"] is False:
        return [], look
    return edit.caption_rows([(i.words, a, b, at, speed) for _, _, i, a, b, at, speed in played_through(speech, n)],
                             look["max_chars"], rows=2, keywords=look["keywords"]), look


def plain(cues: list) -> list:
    """Timed caption rows as (start, end, text), a cue's rows on lines of their own: what the record and .srt keep."""
    return [(s, e, "\n".join(edit.join(w[2] for w in row) for row in rows)) for s, e, rows in cues]


def feed(w: int, h: int) -> bool:
    """A full-screen phone frame (9:16 and near it), where TikTok, Reels and Shorts draw their own text and buttons."""
    return h >= 1.6 * w


def _encode(n: dict, out: Path, captioned: tuple[list, dict], draft: bool) -> dict:
    out = Path(out).expanduser().resolve()
    ins, filters = graph(n)
    text = script(n, *captioned)
    with tempfile.TemporaryDirectory() as tmp:
        post = []
        if text:
            (Path(tmp) / "text.ass").write_text(text)
            post.append(f"subtitles=filename=text.ass:fontsdir={FONTS}")
        if n["fade_in"]:
            post.append(f"fade=t=in:st=0:d={n['fade_in']:g}")
        if n["fade_out"]:
            post.append(f"fade=t=out:st={max(0.0, n['duration'] - n['fade_out']):.3f}:d={n['fade_out']:g}")
        if n["filters"]:
            post.append(str(n["filters"]))
        filters += f";[vout]{','.join(post + ['format=yuv420p'])}[outv]"
        mixed, stats = sound.mix(n)
        (Path(tmp) / "mix.f32").write_bytes(mixed.tobytes())
        k = sum(1 for a in ins if a == "-i")
        out.parent.mkdir(parents=True, exist_ok=True)
        part = out.with_name(f".{out.stem}.{os.getpid()}.{threading.get_ident()}.tmp{out.suffix}")
        try:
            args = [ffmpeg(), "-v", "error", "-y", *ins, "-f", "f32le", "-ar", str(sound.RATE), "-ac", "2", "-i", "mix.f32",
                    "-filter_complex", filters, "-map", "[outv]", "-map", f"{k}:a:0",
                    "-c:v", "libx264", "-preset", "ultrafast" if draft else "fast", "-crf", "28" if draft else "20",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-movflags", "+faststart",
                    "-frames:v", str(n["frames"]), str(part)]
            r = subprocess.run(args, capture_output=True, text=True, cwd=tmp)
            if r.returncode:
                raise RuntimeError(f"ffmpeg failed: {r.stderr[-800:]}")
            part.replace(out)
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


def render_preview(tl: dict, out: Path, fixes: list) -> dict:
    """Encode the draft and map its playback times to the edited source recordings."""
    tl, _ = _defaults(tl, False)
    n = timeline.normalize(tl)
    speech = speech_of(n) if n["captions"] is not False else []
    _preview_spellings(speech, fixes)
    _encode(n, out, _caption_cues(n, speech), draft=True)
    return {"spans": timeline.times(n),
            "sourceStarts": [c["in"] if c["kind"] == "clip" and not c["mute"] and not c["reverse"] else None
                             for c in n["video"]]}


def review_settings(tl, n, captions, music):
    simple = timeline.cuts_of(n)
    card = n["video"][-1] if n["video"][-1]["kind"] == "title" else None  # an end card is a title that closes the video
    w, h = n["size"]
    return {"cuts": simple[1] if simple else None, "captions": captions, "size": f"{w}x{h}",
            "fit": n["video"][0]["fit"], "focus": tl.get("focus"), "end_card": card["title"] if card else [],
            "length": tl.get("length"), "purpose": n["purpose"], "music": music,
            "clips": [timeline.name_of(c) for c in n["video"]],
            "transitions": [f"{c['transition']['type']} {c['transition']['frames'] / float(timeline.rate(n)):.2f} s into "
                            f"{timeline.name_of(c).split(' [')[0]}" for c in n["video"] if c["transition"]],  # by file: trims and moves leave it
            "sound": [Path(a["source"]).name for a in n["audio"]],
            "text": [o["text"] for o in n["overlays"] if o["kind"] == "text"],  # what review compares against
            **taste(n)}


def save_record(rec: Path, data: dict):
    history, next_ver = [], 1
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
    feedback._write(rec, {**data, "next_version": next_ver, "history": history})


def _blocks_captions(o: dict) -> bool:
    """Whether a text overlay sits in the lower part of the frame (from 0.40 of its height down), where captions are."""
    if o["kind"] != "text":
        return False
    pos = o["position"]
    return pos != "top" if isinstance(pos, str) else pos[1] >= 0.40


def render_timeline(tl: dict, output, draft=False, dry_run=False, by: str = "agent", use_defaults: bool = True,
                    private_record: Path | None = None, fixes=()) -> dict:
    """Render a timeline. Settings it leaves out (size, fit, captions) come from the user's profile for its
    purpose (unless use_defaults is False, such as when reverting to an earlier snapshot). With dry_run,
    nothing is rendered: the result says what would play."""
    tl, applied = _defaults(tl, use_defaults)
    n = timeline.normalize(tl)
    out = Path(output).expanduser().resolve()
    if out.suffix.lower() not in (".mp4", ".mov", ".m4v"):
        raise ValueError(f"{output}: the output must be an .mp4, .mov or .m4v file")
    raw_sources = {c.get("source") or c.get("image") for c in n["video"]} | {a["source"] for a in n["audio"]} \
        | {o.get("path") for o in n["overlays"]}
    sources = {str(Path(p).expanduser().resolve()) for p in raw_sources if p}
    if str(out) in sources:
        raise ValueError("the output would overwrite one of the timeline's own files")
    if out.exists() and not rendered_here(out):
        raise ValueError(f"{out} already exists and vidx did not render it: give another output path, or remove the file first")
    w, h = n["size"]
    fps = timeline.rate(n)
    speech, spans = speech_of(n), timeline.times(n)
    _preview_spellings(speech, fixes)
    captioned = _caption_cues(n, speech)
    cues, look = plain(captioned[0]), captioned[1]
    clipped = problems(n, speech, captioned)
    wide = widened(n)
    result = {"output": str(out), "duration": n["duration"], "width": w, "height": h, "timeline": n, "captions": len(cues),
              "clipped": clipped, "widened": wide, "applied": applied, "described": timeline.describe(n), "srt": None,
              "sound": None, "draft": draft, "dry_run": dry_run}
    if dry_run:
        return result
    rec = private_record or record_path(out)
    had_srt = False
    if not private_record and rec.exists():
        try:
            had_srt = bool(json.loads(rec.read_text()).get("cues"))
        except (OSError, ValueError):
            had_srt = False
    stats = _encode(n, out, captioned, draft)
    if cues:
        result["srt"] = str(out.with_suffix(".srt"))
        out.with_suffix(".srt").write_text(edit.srt(cues))
    elif had_srt and not private_record:
        out.with_suffix(".srt").unlink(missing_ok=True)
    info = probe(out)
    cards = [[round(s, 3), round(e, 3)] for c, (s, e) in zip(n["video"], spans) if c["kind"] == "title"]
    first = next((c["source"] for c in n["video"] if c["kind"] == "clip"), None)
    music = next((t["under"] for a, t in zip(n["audio"], stats["tracks"]) if a["role"] == "music" and t["under"] is not None), None)
    settings = review_settings(tl, n, bool(cues) or n["captions"] is True, music)
    rec.parent.mkdir(parents=True, exist_ok=True)
    save_record(rec, {
        "output": str(out), "mtime": out.stat().st_mtime_ns, "rendered_at": time.time(), "by": by,
        "source": first, "timeline": n, "request": tl, "cues": cues,
        "cuts": [[c["in"], c["out"]] for c in n["video"] if c["kind"] == "clip"],
        "joins": [round(s + (c["transition"]["frames"] / fps / 2 if c["transition"] else 0), 3)  # a transition's middle
                  for k, (c, (s, _)) in enumerate(zip(n["video"], spans)) if k and k not in timeline.seamless(n)],
        "clipped": clipped, "card": cards[-1] if n["video"][-1]["kind"] == "title" else None,
        "text_spans": cards + [[o["start"], o["end"]] for o in n["overlays"] if _blocks_captions(o)] + [x[:2] for x in n["subtitles"]],
        "caption_box": caption_box(n, look, max([len(rows) for _, _, rows in captioned[0]] + [look["rows"] if n["subtitles"] else 1]))
        if cues or n["subtitles"] else None,
        "sound": stats, "settings": settings})
    result.update(duration=info["duration"], sound=stats)
    return result


def render(idx: edit.Index, cuts: list, output, captions: bool | None = None, size: str | None = None,
           fit: str | None = None, focus: list[float] | None = None, end_card: list[str] | None = None,
           card_seconds=2.0, length: float | None = None, purpose: str | None = None, limit: bool = True,
           audio: list | None = None, draft: bool = False, dry_run: bool = False, caption_style: dict | None = None) -> dict:
    """The simple case: parts of one video back to back. With `length`, the video comes out that long: the end
    card lasts whatever the cuts leave, 1 to 3 s, and without a card the cuts must already add up to it.
    Unless limit is False (the user's own edit), cuts over twice the length the user keeps for this purpose
    are refused when length is not given. `audio` adds music or other sound, and `caption_style` sets how the
    captions look, as in a timeline."""
    if not cuts:
        raise ValueError("the cut list is empty")
    fps = idx.meta.get("fps") or 30.0
    cuts = [[round(edit.secs(s), 3), round(edit.secs(e), 3)] for s, e in cuts]
    content = sum(max(1, round((e - s) * fps)) for s, e in cuts) / fps
    if limit and length is None and (why := feedback.too_long(purpose, content)):
        raise ValueError(why)
    tl = timeline.from_cuts(idx.source, cuts, fps, captions, size, fit, focus, end_card, card_seconds, length, purpose)
    tl.update(length=length, audio=audio or [], caption_style=caption_style)
    return render_timeline(tl, output, draft=draft, dry_run=dry_run)


def report(r: dict) -> str:
    n = r["timeline"]
    if r["dry_run"]:
        lines = ["not rendered (dry run). It would play:", r["described"]]
    else:
        caps = f"{r['captions']} caption lines burned in (also in {r['srt']})" if r["captions"] else "no captions"
        lines = [f"wrote {r['output']}: {r['duration']:.2f} s, {r['width']}x{r['height']}, {len(n['video'])} clips, {caps}"
                 + (" (draft quality)" if r["draft"] else ""), r["described"]]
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
                if a["under"] is not None and t["under"] is None and a["role"] != "voice":
                    lines.append(f"{Path(a['source']).name}: the clips are silent, so there are no voices to sit under "
                                 "and it keeps its own level")
    lines += r.get("widened") or []
    if r["applied"]:
        lines.append("from the user's profile: " + ", ".join(f"{feedback.LABEL[f]} {feedback.show(f, v)}" for f, v in r["applied"].items()))
    if r["clipped"]:  # first, after the file line, so they are read
        lines[1:1] = [f"problems to fix before you hand it over ({len(r['clipped'])}):"] + [f"{k}. {m}" for k, m in enumerate(r["clipped"], 1)]
    return "\n".join(lines)
