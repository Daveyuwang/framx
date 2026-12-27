"""How a timeline’s captions, subtitles and titles are drawn: their look, their place, and the script libass reads."""
import math
import re
import unicodedata
from bisect import bisect_right
from fractions import Fraction
from pathlib import Path

import numpy as np

from . import caption_presets, edit, sound, spoken_words, subtitle_tracks, timeline
from .media import fitted_size, font as font_widths, opening, probe

FONTS = "/System/Library/Fonts/Supplemental"  # Arial is here on every macOS install
RGB = "YCbCr Matrix: None"  # the .ass header that keeps colours as written, not shifted as for old SD video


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


def escaped(text: str) -> str:
    """Text for a script, where braces and backslashes are its own, without the emoji that would be drawn as empty boxes."""
    return edit.EMOJI.sub("", text).replace("\\", "\\\u2060").replace("{", "\\{").replace("}", "\\}")


def emoji_note(n: dict, cues: list) -> list[str]:
    """What to tell of a timeline whose texts have emoji."""
    texts = [o["text"] for o in n["overlays"] if o["kind"] == "text"] + [t for c in n["video"] if c["kind"] == "title" for t in c["title"]] \
        + [t for _, _, t in n["subtitles"]] + [t for _, _, t in cues]
    found = dict.fromkeys(x.strip() for t in texts for x in edit.EMOJI.findall(t))
    return [f"Emoji cannot be drawn as text and are left out of the picture: {' '.join([*found][:8])}. An image layer can show one."] if found else []


def ass_text(s: str) -> str:
    return "\\N".join(" ".join(escaped(line).split()) for line in str(s).splitlines())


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
    if (band := n.get("caption_band")) and not look.get("position"):
        # Centre the lines inside the actual gap, including in a wide view where the gap is below both panels.
        # Long written cues can wrap onto extra lines. Preserve the text and any explicit type size.
        available = band[1] - band[0] - .03
        if block > available and "size" not in look:
            size *= available / block
            outline = size * .09
            max_chars = max(4, int((w - left - right) / (size * per)))
            block = available
        look["position"] = round((sum(band) + block) / 2, 3)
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
            "left": left, "right": right, "per": per, "letters": (latin + SPACING, han + SPACING), "max_chars": max_chars,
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
            half = 0.6 * text_pixels(o, n) * len(title_rows(o, n)) / h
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
    return not spoken_cjk(spoken_words.speech_of(n))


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
                core = f"{{{tags}}}{escaped(core)}{{\\1c{base}}}"
            else:
                core = escaped(core)
            text += sep + escaped(lead) + core + escaped(tail)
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
    out, at = "", 0
    for m in re.finditer(pattern, text, re.I):
        out += f"{escaped(text[at:m.start()])}{{\\1c{ass_bgr(look['highlight'])}}}{escaped(m[0])}{{\\1c{ass_bgr(look['colour'])}}}"
        at = m.end()
    return out + escaped(text[at:])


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


def fitted(text: str, size: float, room: float, latin: float = .475, han: float = .71, *, whole=False) -> float:
    """The size at which the longest word (or the whole line) fits in `room` pixels, up to `size` pixels.
    `latin` and `han` are how wide a letter and a Chinese character are, as in timeline.CAPTION_FONTS. Those of bold Arial by default."""
    wide = {**dict.fromkeys("ijltfrI.,:;'|!/()[]-", .3), **dict.fromkeys("mwMW@%", .78)}  # in bold Arial, as shares of its size
    each = lambda c: han if edit.width(c) > 1 else (unicodedata.category(c) != "Mn") * wide.get(c, .62 if c.isupper() else .5) * latin / .475
    longest = sum(map(each, text)) if whole else max((sum(map(each, word.rstrip("，。、；：！？"))) for word in text.split()), default=0)
    return min(size, room / longest) if longest else size


ROLE_SCALE = .64


def text_pixels(o, n):
    w, h = n["size"]
    size = min(w, h) * o["size"]
    if "panel_box" in o:
        w *= o["panel_box"][2]
        h *= o["panel_box"][3]
    if o.get("style") == "lower-third":
        # A line break separates the name from the role. Fit both at the same
        # scale, without turning the last word of a name into the role.
        lines = o["text"].splitlines()
        size = min(size, .18 * h / (1 + ROLE_SCALE * (len(lines) - 1)))
        if o["background"] and text_anchor(o)[1] != 5:
            # The text starts 6% in. Leave 2% beyond the box even at the largest requested size.
            size = min(size, .04 * w / .35)
        for i, line in enumerate(lines):
            scale = ROLE_SCALE if i else 1
            size = fitted(line, size * scale, .81 * w, latin=.52, han=.82, whole=True) / scale
        return size
    if "panel_box" not in o and text_anchor(o)[1] == 5:
        return fitted("\n".join(wrapped(o["text"], size, .84 * w)), size, .92 * w)
    # Reserve both margins even on a phone. Allow for capitals, CJK and a backing box.
    lines = o["text"].splitlines() or [""]
    widest = max(edit.width(t) + .4 * sum(c in "MW@" for c in t) for t in lines)
    return min(size, .84 * w / (1 + .67 * widest), .18 * h / len(lines))


def wrapped(text: str, size: float, room: float) -> list[str]:
    """The rows of a text drawn at `size` pixels in `room` pixels. libass breaks a long line at its spaces. One in Chinese or Japanese
    has none and would leave the frame, so its breaks are chosen here."""
    rows = []
    for line in text.splitlines() or [""]:
        long = size * sum(.72 if edit.width(c) > 1 else .5 for c in line)
        rows += edit.written_lines(line, max(4, int(edit.width(line) * room / long))) if long > room else [line]
    return rows


def title_rows(o: dict, n: dict) -> list[str]:
    if o.get("style") == "lower-third":
        return o["text"].splitlines() or [""]
    return wrapped(o["text"], text_pixels(o, n), .84 * n["size"][0])


def text_half_height(o: dict, n: dict) -> float:
    """Vertical clearance on either side of a text's anchor, including its box."""
    rows = len(title_rows(o, n))
    half = .6 * rows
    if o.get("style") == "lower-third":
        half = .5 * (1 + ROLE_SCALE * (rows - 1)) + (.35 if o["background"] else .05)
    return text_pixels(o, n) * half / n["size"][1]


def text_y(o: dict, n: dict, box: list | None) -> float:
    """Where a text overlay's centre sits, as a share of the frame's height. "bottom" (0.8) moves up above the
    captions when they would cover it, as they do in square and wide frames."""
    pos = o["position"]
    _, top, _, height = o.get("panel_box", (0, 0, 1, 1))
    if not isinstance(pos, str):
        return top + height * pos[1]
    side = "-" in pos
    pos = pos.split("-")[0]
    half = text_half_height(o, n)
    y = top + height * {"top": 0.12, "center": 0.5, "bottom": 0.8}[pos]
    # A corner credit on a wide frame sits near the edge, with clearance
    # for descenders and a backing. Keep the safe area for mobile and panels.
    if (side and pos == "bottom" and not box and "panel_box" not in o and n["size"][0] >= n["size"][1]):
        y = min(.94, .96 - half)
    if o.get("style") == "lower-third":
        if pos == "top":
            y = max(y, top + .04 * height + half)
        elif pos == "bottom" and feed(*n["size"]):
            if top and y + half > .74:
                # A speaker below the slide has little room above the feed controls.
                # Use the top edge of that view, clear of the middle of the face.
                y = top + .03 * height + half
            y = min(y, max(top + half, .74 - half))
    if pos == "bottom" and box and y - half < box[1] and y + half > box[0]:
        if o.get("style") == "lower-third" and top and box[0] - 2*half - .02 < top:
            y = min(top + height - half, box[1] + half + .02)
        else:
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
        f"{border},{outline:.1f},{shadow:.1f},{align},{round(left)},{round(right)},{round(mv)},-1")  # -1: each text reads its own way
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
                rows = edit.written_lines(text, look["max_chars"], look["keywords"])
                # Stacked captions disable libass wrapping. Fit each full row, including the spaces between words.
                size = min(fitted(row, look["size"] * scale, room, *look["letters"], whole=True) for row in rows)
                tags = rf"\fs{max(1, round(size))}{face}"
                lines.append(f"{{{tags}}}" + keyed_text("\n".join(rows), look))
            body = r"\N".join(lines)
            events.append(rf"Dialogue: 0,{stamp(s)},{stamp(e)},Caption,,0,0,0,,{{\pos({x},{low(s, e)})\q2}}{body}")
            continue
        t = "\n".join(edit.written_lines(t, look["max_chars"], look["keywords"]))
        fits = fitted(t, look["size"], room, *look["letters"])
        tags = (r"\fsp0" if shaped(t) else "") + (rf"\fs{math.floor(fits)}" if fits < look["size"] else "")
        events.append(f"Dialogue: 0,{stamp(s)},{stamp(e)},Caption,,0,0,{raised(s, e)},,{f'{{{tags}}}' if tags else ''}{keyed_text(t, look)}")
    for c, (s, e) in zip(n["video"], timeline.times(n)):
        if c["kind"] == "title" and not c.get("motion"):
            rows = []
            for k, t in enumerate(c["title"]):
                size = unit * (.055 if k else .09)
                t = "\n".join(wrapped(t, size, w - 2 * margin))
                fits = fitted(t, size, .92 * w)
                rows.append((r"{\rLine}" if k else r"{\fad(250,0)}") + (rf"{{\fs{math.floor(fits)}}}" if fits < size else "") + ass_text(t))
            text = r"\N".join(rows)
            events.append(f"Dialogue: 1,{stamp(s)},{stamp(e)},Title,,0,0,0,,{text}")
    box = caption_box(n, look, look["rows"]) if cues or n["subtitles"] else None
    for k, o in enumerate(n["overlays"]):
        if o["kind"] != "text":
            continue
        size, boxed = text_pixels(o, n), bool(o["background"])
        # Keep small counters open on a phone. A soft offset shadow carries the
        # contrast beyond the thin, opaque edge without swallowing the strokes.
        back = ass_colour(o["background"]) if boxed else "&H75000000"
        rows = title_rows(o, n)
        block = boxed and len(rows) > 1  # one box behind all rows. Style 3 draws one for each, as wide as that row
        styles.append(style(f"T{k}", size, ass_colour(o["color"]), o["bold"], 0 if block else size * .35 if boxed else max(1, size * .029),
                            back, 4 if block else 3 if boxed else 1, 5, 0, shadow=size * .35 if block else 0 if boxed else size * .038,
                            line=back if boxed else "&H00000000"))
        x, align = text_anchor(o)
        y = text_y(o, n, box)
        intro, outro = (round(sec * 1000) for sec in timeline.overlay_fades(o))
        tags = f"\\an{align}\\pos({round(x * w)},{round(y * h)})" + (f"\\fad({intro},{outro})" if intro or outro else "") \
            + (f"\\alpha&H{round(255 * (1 - o['opacity'])):02X}&" if o["opacity"] < 1 else "")
        if block and (intro or outro):  # libass leaves this box out of \fad
            clear, long = f"{round(255 * (1 - o['opacity'])):02X}" if o["opacity"] < 1 else back[2:4], round(1000 * (o["end"] - o["start"]))
            tags += (rf"\4a&HFF&\t(0,{intro},\4a&H{clear}&)" if intro else "") + (rf"\t({long - outro},{long},\4a&HFF&)" if outro else "")
        words = ass_text("\n".join(rows))
        if o.get("style") == "lower-third":
            tags += r"\q2"
            if len(rows) > 1:
                words = ass_text(rows[0]) + rf"\N{{\fs{size * ROLE_SCALE:.2f}\b0}}" + ass_text("\n".join(rows[1:]))
        events.append(f"Dialogue: 2,{stamp(o['start'])},{stamp(o['end'])},T{k},,0,0,0,,{{{tags}}}" + words)
    if not events:
        return None
    return "\n".join(["[Script Info]", "ScriptType: v4.00+", RGB, f"PlayResX: {w}", f"PlayResY: {h}", "WrapStyle: 0",
                      "ScaledBorderAndShadow: yes", "", "[V4+ Styles]",
                      ("Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, "
                       "Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, "
                       "MarginL, MarginR, MarginV, Encoding"), *styles, "",
                      "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text", *events, ""])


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


def caption_cues(n, speech, grouped=False, cancel=None) -> tuple[list, dict]:
    """The captions a timeline burns in, each as (start, end, rows) with its words timed, and how they look: the
    speech, or the written lines when a word effect plays on them. With `grouped`, how framx groups the spoken words
    into captions also when the timeline's captions are off."""
    look = caption_look(n, spoken_cjk(speech))
    if n["captions"] is False and not grouped:
        if not timeline.by_word(n):
            return [], look
        segments = [(words, words[0]["s"], words[-1]["e"], words[0]["s"], 1) for words in spoken_words.written_words(n, n["subtitles"])]
        return edit.caption_rows(segments, look["max_chars"], rows=2, keywords=look["keywords"], written=True,
                                 phrased=n.get("phrased", False)), look
    if n.get("caption_words"):
        segments = [(n["caption_words"], 0, n["duration"], 0, 1)]
    else:
        segments = [(_caption_words(idx, a, b, speed, cancel), a, b, at, speed)
                    for _, _, idx, a, b, at, speed in spoken_words.played_through(speech, n)]
    cues = edit.caption_rows(segments, look["max_chars"], rows=2, keywords=look["keywords"], phrased=n.get("phrased", False))
    # The last requested out-point can round down to a whole video frame. A sidecar must
    # finish inside the delivered movie, including at fractional frame rates.
    end = _last_ms(n)
    return [(s, min(e, end), rows) for s, e, rows in cues if s < end], look


def _tracks_speech(n) -> bool:
    return any(track.get("source") == subtitle_tracks.SPEECH for track in n.get("subtitle_tracks") or [])


def by_phrase(n, before) -> bool:
    """Whether English captions break between phrases (phrases.py). An edit that framx saved before it knew how keeps the lines its
    user has seen, until the size or the look of its captions changes."""
    was = before and before["timeline"]
    return not (was and (before.get("cues") or _tracks_speech(was)) and not was.get("phrased")
                and all(was.get(key) == n[key] for key in ("size", "caption_style")))


def placed_captions(n, speech, before=None, report=None, cancel=None) -> tuple[list, dict]:
    """_caption_cues, and where the lines go that would cover text in the picture (n["caption_places"]). A movie saved before framx
    looked for such text keeps its captions in their place."""
    from . import screen_text
    phrased = by_phrase(n, before)
    cues, look = caption_cues({**n, "phrased": phrased}, speech, cancel=cancel)
    if phrased and (cues or _tracks_speech(n)):
        n["phrased"] = True  # kept with the edit, for by_phrase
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


def feed(w: int, h: int) -> bool:
    """A full-screen phone frame (9:16 and near it), where TikTok, Reels and Shorts draw their own text and buttons."""
    return h >= 1.6 * w


def shown_frames(s: str, e: str, fps: Fraction) -> tuple[int, int]:
    """The output frames [a, b) on which libass draws a line of the script that runs from s to e (ASS times). FFmpeg's
    subtitles filter times each frame as pts * time base * 1000 in doubles, cut to whole milliseconds, which puts some
    frames a millisecond early."""
    ms = lambda f: int(f * (fps.denominator / fps.numerator) * 1000)
    start, end = (round(timeline.ass_seconds(t) * 1000) for t in (s, e))
    a, b = (math.ceil(Fraction(t, 1000) * fps) for t in (start, end))
    return a + (ms(a) < start), b + (ms(b) < end)


def text_frames(start: float, end: float, fps: Fraction) -> tuple[int, int]:
    """Frame interval of a line written to framx's subtitle script, including titles and labels."""
    return shown_frames(_event_time(start, fps), _event_time(end, fps), fps)


def subtitle_frames(start: float, end: float, fps: Fraction) -> tuple[int, int]:
    """Written subtitles are normalized to milliseconds before the script is built."""
    return text_frames(round(start, 3), round(end, 3), fps)
