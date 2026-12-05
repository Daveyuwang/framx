"""The edit a render follows: one timeline, written by the agent or the user. framx makes no editorial
choice here. It checks the timeline, works every time out to the frame, and says exactly what will play.

    {"size": "1080x1920", "fps": 30, "purpose": "...",
     "video": [clips, played in order],
     "overlays": [pictures, videos, text and waveforms of the sound drawn over the video],
     "audio": [music, voice-over and effects],
     "captions": true, "loudness": -14, "fade_in": 0, "fade_out": 0, "filters": "ffmpeg video filters",
     "caption_file": "the agent's own .ass script, burned in over the picture"}

A video clip is one of
    {"source": video, "in": s, "out": s}        part of a video; also speed, reverse, gain, mute
    {"source": video, "at": s, "duration": s}   one frame of it, held
    {"image": file, "duration": s}              a still
    {"color": "#101014", "duration": s}         a plain colour
    {"title": [lines], "duration": s}           a title card; background "blur" (the frame before it) or a colour
and may carry fit ("crop", "pad", "blur"), focus [x, y] (or two points [[x, y], [x, y]]: two crops of the
picture, stacked in a tall or square frame and side by side in a wide one), background ("#RRGGBB", "blur" or
a picture file: what fills the frame around a picture that does not fill it), zoom [from, to], look
{brightness, contrast, saturation, gamma}, filters (ffmpeg video filters for this clip) and transition
{"type", "duration"} from the clip before it. fit, focus and background also take a timeline-level default.
Times in clips are seconds of the source; overlays and audio use seconds of the output.
"""
import math
import re
import shlex
from fractions import Fraction
from pathlib import Path

from . import sequence
from .media import filtered_size, font as measured_font, probe

TRANSITIONS = ("fade", "fadeblack", "fadewhite", "dissolve", "wipeleft", "wiperight", "wipeup", "wipedown",
               "slideleft", "slideright", "slideup", "slidedown", "smoothleft", "smoothright", "circleopen",
               "circleclose", "radial", "zoomin", "pixelize", "grain")
FITS = ("crop", "pad", "blur")
IMAGES = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff", ".gif")
DUCK = {"by": 12.0, "attack": 0.15, "release": 0.6}
LOUDNESS = -14.0  # LUFS, what YouTube, TikTok and Spotify play back at
UNDER = 18.0      # dB a music track sits under the voices when the timeline does not say
EASES = ("linear", "ease_out", "ease_in_out")  # how a moving overlay box gets from one place to the other (cubic)


def keeps_audio_timing(filters: str | None) -> bool:
    """Whether source word and beat times can be reused after this simple FFmpeg filter chain."""
    if filters is None or filters == "":
        return True
    if not isinstance(filters, str) or any(c in filters for c in ";[]"):
        return False
    # FFmpeg separates filters on commas outside single quotes (volume expressions often contain commas).
    chain = shlex.shlex(filters, posix=True)
    chain.whitespace, chain.whitespace_split, chain.quotes, chain.commenters = ",", True, "'", ""
    try:
        parts = list(chain)
    except ValueError:
        return False
    for part in parts:
        name, _, args = part.strip().partition("=")
        if name in ("acompressor", "afade", "anull", "pan", "volume"):
            continue
        if name not in ("bass", "equalizer", "highpass", "lowpass", "treble"):
            return False
        # Biquads can introduce a block delay. Accept a positional frequency or named tone controls.
        for i, opt in enumerate(args.split(":") if args else []):
            key, _, value = opt.strip().partition("=")
            if key in ("b", "blocksize") and value == "0":
                continue
            if i == 0 and re.fullmatch(r"[0-9.]+[kK]?", key):
                continue
            if key not in ("f", "frequency", "t", "width_type", "w", "width", "p", "poles", "g", "gain",
                           "m", "mix", "c", "channels", "n", "normalize", "a", "transform", "r", "precision", "enable"):
                return False
    return True


def num(v, what: str, lo: float | None = None, hi: float | None = None) -> float:
    if isinstance(v, bool):
        raise ValueError(f"{what}: give a number, not {v!r}")
    try:
        v = float(v)
    except (TypeError, ValueError):
        raise ValueError(f"{what}: give a number, not {v!r}") from None
    if not math.isfinite(v):
        raise ValueError(f"{what}: give a finite number, not {v!r}")
    if (lo is not None and v < lo) or (hi is not None and v > hi):
        raise ValueError(f"{what}: {v:g} is outside {lo:g} to {hi:g}" if lo is not None and hi is not None
                         else f"{what}: {v:g} must be at least {lo:g}")
    return v


def colour(v, what: str) -> str:
    v = str(v or "").strip()
    if not re.fullmatch(r"#[0-9a-fA-F]{6}([0-9a-fA-F]{2})?", v):
        raise ValueError(f'{what}: give a colour as "#RRGGBB", not {v!r}')
    return v


# Caption fonts checked on framx's ffmpeg (libass through CoreText): the name libass asks for, and how wide a Latin
# character and a Chinese one draw, as shares of the font size. Another font is measured on this Mac (media.font).
CAPTION_FONTS = {"Arial Black": ("Arial Black", 0.43, 0.71), "Arial": ("Arial", 0.475, 0.71),
                 "Helvetica Neue": ("Helvetica Neue", 0.445, 0.71), "Avenir Next": ("Avenir Next Bold", 0.39, 0.71),
                 "Futura": ("Futura", 0.46, 0.71), "Georgia": ("Georgia", 0.5, 1.0),
                 "PingFang SC": ("PingFang SC", 0.38, 0.71), "Hiragino Sans GB": ("Hiragino Sans GB", 0.49, 0.8)}
CAPTION_KEYS = ("size", "position", "background", "color", "highlight", "keywords", "font", "area")
PER_VIDEO = ("keywords", "area")  # chosen for one video's words and picture: never kept as the user's default look
HIGHLIGHT = "#FFD60A"  # the colour that marks the spoken word or a key word unless caption_style gives another


def caption_style(v, frame: tuple[int, int] | None = None) -> dict | None:
    """How captions look, where the timeline says: their size against framx's default for the frame, where their
    bottom edge sits, a box behind, the text colour, the colour that marks the spoken word or the key words (false
    for none), the key words, the font, and the span of the width they are centred in. Keys left out keep framx's
    default and do not appear in the result. A size of 0.15 or less is the earlier fraction of the frame's height:
    with the frame's size known it becomes the same size against the earlier default."""
    if not v:
        return None
    if not isinstance(v, dict):
        raise ValueError(f"caption_style: give an object with {', '.join(CAPTION_KEYS)}")
    bad = set(v) - set(CAPTION_KEYS)
    if bad:
        raise ValueError(f"caption_style takes {', '.join(CAPTION_KEYS)}, not {', '.join(sorted(bad))}")
    out = {}
    if v.get("size") is not None:
        size = num(v["size"], "caption_style size")
        if not 0.02 <= size <= 2:
            raise ValueError(f"caption_style size: {size:g} is outside 0.5 to 2 (1 is framx's default size)")
        if size <= 0.15 and frame:
            w, h = frame
            size = size / (12 / 288 if h > w else 16 / 288)
        elif 0.15 < size < 0.5:
            raise ValueError(f"caption_style size: {size:g} is outside 0.5 to 2 (1 is framx's default size)")
        out["size"] = round(min(2.0, max(0.5, size)), 3) if size > 0.15 or frame else size
    if v.get("position") is not None:
        out["position"] = num(v["position"], "caption_style position", 0.1, 0.98)
    for key in ("background", "color"):
        if v.get(key):
            out[key] = colour(v[key], f"caption_style {key}")
    if v.get("highlight") is False:
        out["highlight"] = False
    elif v.get("highlight") is not None:
        out["highlight"] = colour(v["highlight"], "caption_style highlight")
    if v.get("keywords") is not None:
        words = [v["keywords"]] if isinstance(v["keywords"], str) else v["keywords"]
        if not isinstance(words, list) or not all(isinstance(x, str) for x in words):
            raise ValueError('caption_style keywords: give a list of words or short phrases, such as ["mass extinction"]')
        words = list(dict.fromkeys(" ".join(x.split()) for x in words if x.strip()))
        if not 1 <= len(words) <= 30 or any(len(x) > 60 for x in words):
            raise ValueError("caption_style keywords: give 1 to 30 words or phrases of at most 60 characters")
        out["keywords"] = words
    if v.get("font") is not None:
        name = " ".join(str(v["font"]).split())
        if not 0 < len(name) <= 60 or re.search(r"[,{}\\]", name):
            raise ValueError(f"caption_style font: give the family name of a font installed on this Mac, such as \"Impact\", "
                             f"not {v['font']!r}")
        out["font"] = next((f for f in CAPTION_FONTS if f.lower() == name.lower()), name)
    if v.get("area") is not None:
        a = v["area"]
        if not isinstance(a, (list, tuple)) or len(a) != 2:
            raise ValueError("caption_style area: give [left, right] as fractions of the width, such as [0.35, 0.85]")
        left, right = num(a[0], "caption_style area left", 0, 1), num(a[1], "caption_style area right", 0, 1)
        if right - left < 0.3 - 1e-9:
            raise ValueError(f"caption_style area: [{left:g}, {right:g}] is narrower than 0.3 of the width")
        out["area"] = [left, right]
    return out or None


def subtitles(v, duration: float) -> list:
    """Subtitle lines the timeline writes itself, for speech framx does not transcribe (another language, a song)."""
    out = []
    for k, x in enumerate(v or [], 1):
        what = f"subtitle {k}"
        if not isinstance(x, dict) or not str(x.get("text", "")).strip():
            raise ValueError(f'{what}: give {{"start": s, "end": s, "text": "..."}}')
        a, b = num(x.get("start"), f"{what} start", 0), num(x.get("end"), f"{what} end", 0)
        if not a < b:
            raise ValueError(f"{what}: end {b:g} must come after start {a:g}")
        if a < duration:
            out.append([round(a, 3), round(min(b, duration), 3), " ".join(str(x["text"]).split())])
    return sorted(out)


STYLE_FIELDS = ["name", "fontname", "fontsize", "primarycolour", "secondarycolour", "outlinecolour", "backcolour", "bold",
                "italic", "underline", "strikeout", "scalex", "scaley", "spacing", "angle", "borderstyle", "outline", "shadow",
                "alignment", "marginl", "marginr", "marginv", "encoding"]
EVENT_FIELDS = ["layer", "start", "end", "style", "name", "marginl", "marginr", "marginv", "effect", "text"]


def read_ass(path: str) -> tuple[dict, dict, list]:
    """An .ass script's [Script Info] keys (lower case), the font of each style, and its Dialogue lines as (line
    number, start, end, style, text with its override blocks), read by the Format lines. Comment lines are left out."""
    try:
        text = Path(path).read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        raise ValueError(f"caption_file: {path}: save it as UTF-8 text") from None
    info, fonts, lines, section, formats = {}, {}, [], "", {}
    for k, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if line.startswith("[") and line.endswith("]"):
            section = line.lower()
            continue
        key, sep, value = line.partition(":")
        key = key.strip().lower()
        if not sep:
            continue
        if section == "[script info]":
            info[key] = value.strip()
        elif key == "format":
            formats[section] = [x.strip().lower() for x in value.split(",")]
        elif key == "style" and section in ("[v4+ styles]", "[v4 styles]"):
            style = dict(zip(formats.get(section, STYLE_FIELDS), (x.strip() for x in value.split(","))))
            fonts[style.get("name", "")] = style.get("fontname", "")
        elif key == "dialogue" and section == "[events]":
            fields = formats.get(section, EVENT_FIELDS)
            event = dict(zip(fields, value.split(",", len(fields) - 1)))
            s, e = ass_seconds(event.get("start")), ass_seconds(event.get("end"))
            if fields[-1] != "text" or s is None or e is None or "style" not in event:
                raise ValueError(f"caption_file line {k}: give Dialogue: Layer, Start, End, Style, Name, MarginL, MarginR, "
                                 "MarginV, Effect, Text, with times as H:MM:SS.cc")
            lines.append((k, s, e, event["style"].strip(), event.get("text", "")))
    return info, fonts, lines


def ass_seconds(v) -> float | None:
    m = re.fullmatch(r"\s*(\d+):(\d{1,2}):(\d{1,2}(?:\.\d+)?)\s*", v or "")
    return round(int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3]), 3) if m else None


def ass_shown(text: str) -> tuple[str, list[str], list[str]]:
    """A Dialogue line's text as it reads on screen, without override blocks and drawings, its rows on lines of their
    own; with the fonts its \\fn tags ask for and the styles its \\r tags switch to."""
    out, fonts, styles, drawing = "", [], [], False
    for part in re.split(r"(\{[^}]*\})", text):
        if part.startswith("{") and part.endswith("}"):
            for tag, value in re.findall(r"\\(fn|r|p)([^\\}]*)", part):
                value = value.strip()
                if tag == "fn" and value:
                    fonts.append(value)
                elif tag == "r" and value:
                    styles.append(value)
                elif tag == "p" and value.isdigit():
                    drawing = int(value) > 0
        elif not drawing:
            out += part
    rows = out.replace("\\N", "\n").replace("\\n", "\n").replace("\\h", " ").split("\n")
    return "\n".join(" ".join(r.split()) for r in rows if r.strip()), fonts, styles


def caption_file(v, frame: tuple[int, int], duration: float) -> dict | None:
    """The agent's own subtitle script, burned in over the picture, as {"path", "captions", "other"}: its lines as
    [start, end, text] in output seconds, ends clipped to the video. Lines in the style Caption caption the speech:
    they are checked against it, and lines of the same text that touch or overlap are one caption (a karaoke line
    drawn word by word). Lines in other styles are drawn and not checked; one that repeats a Caption line shown
    with it (a glow or shadow layer) is left out of them."""
    if v in (None, ""):
        return None
    raw = Path(v).expanduser() if isinstance(v, str) else None
    if not raw or not raw.is_absolute():
        raise ValueError(f"caption_file: give an absolute path to an .ass subtitle script, not {v!r}")
    p = str(raw.resolve())
    if raw.suffix.lower() != ".ass":
        raise ValueError(f'caption_file: {p}: give an .ass script (Advanced SubStation Alpha); for plain lines in output '
                         'seconds use "subtitles"')
    if not Path(p).is_file():
        raise ValueError(f"caption_file: {p}: no such file")
    info, _, lines = read_ass(p)
    w, h = frame
    x, y = info.get("playresx") or "(not set)", info.get("playresy") or "(not set)"
    if (x, y) != (str(w), str(h)):
        raise ValueError(f"caption_file: PlayResX x PlayResY is {x}x{y}, the output is {w}x{h}: set [Script Info] "
                         f"PlayResX: {w} and PlayResY: {h}, so positions and sizes are in the frame's pixels")
    if not lines:
        raise ValueError("caption_file: no Dialogue lines in [Events]")
    captions, other = [], []
    for _, s, e, style, text in sorted(lines, key=lambda x: (x[1], x[2])):
        text = ass_shown(text)[0]
        if text and s < duration and e > s:
            (captions if style == "Caption" else other).append([s, round(min(e, duration), 3), text])
    merged = []
    for s, e, text in captions:
        prev = next((m for m in reversed(merged) if m[2] == text and s <= m[1] + 0.01), None)
        if prev:
            prev[1] = max(prev[1], e)
        else:
            merged.append([s, e, text])
    flat = lambda t: " ".join(t.split())
    other = [o for o in other if not any(c[0] < o[1] and c[1] > o[0] and flat(o[2]) in flat(c[2]) for c in merged)]
    return {"path": p, "captions": merged, "other": other}


def caption_file_fonts(path: str) -> list[tuple[str, str]]:
    """The fonts an .ass script asks for, each with where it does: the styles its lines use and its \\fn tags."""
    _, fonts, lines = read_ass(path)
    used, out = {}, []
    for k, _, _, style, text in lines:
        _, asked, styles = ass_shown(text)
        used.update(dict.fromkeys([style, *styles]))
        out += [(f"line {k} (\\fn)", f) for f in asked]
    return [(f'style "{s}"', fonts[s]) for s in used if fonts.get(s)] + out


def check_fonts(n: dict):
    """Refuse fonts libass would replace with Helvetica on this Mac (media.font): caption_style's, unless it is one
    framx has checked (CAPTION_FONTS), and every font the caption_file asks for."""
    font = (n.get("caption_style") or {}).get("font")
    if font and font not in CAPTION_FONTS and not measured_font(font):
        raise ValueError(f"caption_style font {font!r} is not a font libass finds on this Mac, so it would draw another "
                         f"face (such as Helvetica or Monaco) in its place: give a font installed here (framx has checked {', '.join(CAPTION_FONTS)}; others such as "
                         "Impact, DIN Condensed or Menlo work too), install the font file first (copy it into "
                         "~/Library/Fonts), or give \"font\": null for framx's default")
    for where, name in caption_file_fonts(n["caption_file"]["path"]) if n.get("caption_file") else []:
        if not measured_font(name):
            raise ValueError(f'caption_file: {where} asks for the font "{name}", which libass does not find on this Mac, so '
                             "it would draw another face (such as Helvetica or Monaco) in its place: use a font installed here, or install the font "
                             "file first (copy it into ~/Library/Fonts)")


def card_room(cuts: list, fps: float, length: float, card: bool) -> float:
    """What a total `length` leaves for the end card after these cuts, or ValueError when it does not fit."""
    content = sum(e - s for s, e in cuts)
    content = max(len(cuts), round(content * fps)) / fps  # clips end on the frame nearest their exact running time
    left = length - content
    if card and not 1.0 <= left <= 3.0:
        raise ValueError(f"the cuts run {content:.2f} s, which leaves {left:.2f} s of the {length:g} s for the end card, "
                         f"and a card needs 1 to 3 s: {'drop' if left < 1 else 'add'} about {abs(left - 2):.1f} s of "
                         f"speech (plan_cuts with target {length - 2:g}), or leave out length")
    if not card and abs(left) > 0.1:
        raise ValueError(f"the cuts run {content:.2f} s, not {length:g} s: fit them with plan_cuts (target {length:g}), "
                         "or add an end card to take up 1 to 3 s")
    return left


def from_cuts(source: str, cuts: list, fps: float, captions=None, size=None, fit=None, focus=None, end_card=None,
              card_seconds=2.0, length=None, purpose=None) -> dict:
    """The timeline of the simple case: parts of one video back to back, with an optional closing title card.
    With `length`, the card lasts whatever the cuts leave of that total."""
    video = [{"source": source, "in": s, "out": e} for s, e in cuts]
    card = [line.strip() for line in end_card or [] if line.strip()]
    if length is not None:
        card_seconds = card_room(cuts, fps, length, bool(card))
    if card:
        video.append({"title": card, "duration": card_seconds, "background": "blur"})
    tl = {"video": video, "captions": captions, "size": size, "purpose": purpose}
    if fit:
        tl["fit"] = fit
    if focus:
        tl["focus"] = focus
    return tl


def normalize(tl: dict) -> dict:
    """The timeline with every default filled in and every time on a frame: each video clip gets its length
    in frames and the frame it starts at. Raises ValueError naming what is wrong and where."""
    if not isinstance(tl, dict) or not tl.get("video"):
        raise ValueError('the timeline needs "video": a list with at least one clip')
    seen = {}

    def info(path, what) -> dict:
        raw = Path(str(path)).expanduser()
        if not raw.is_absolute():
            raise ValueError(f"{what}: give an absolute path, not {path!r}")
        p = str(raw.resolve())
        if p not in seen:
            if not Path(p).is_file():
                raise ValueError(f"{what}: {p}: no such file")
            seen[p] = {**probe(p), "path": p, "still": p.lower().endswith(IMAGES)}
        return seen[p]

    sequences = {}

    def picture(c, what):
        if "sequence" not in c:
            return info(c.get("source") or c.get("image"), what)
        if any(key in c for key in ("source", "image", "title", "color", "text", "waveform", "at")):
            raise ValueError(f"{what}: give one picture source for a sequence")
        spec = c["sequence"]
        key = tuple(repr(spec.get(k)) for k in ("pattern", "start_number", "count", "fps")) if isinstance(spec, dict) else ()
        if key not in sequences:
            seq = sequence.inspect(spec)
            sequences[key] = {**seq, "sequence": seq, "path": seq["pattern"], "hdr": None, "still": False, "audio": False,
                              "duration": float(seq["count"] / Fraction(seq["fps"]))}
        return sequences[key]

    first = next((picture(c, "video clip") for c in tl["video"] if isinstance(c, dict) and ("sequence" in c or c.get("source"))), None)
    size = tl.get("size")
    if size in (None, "", "source"):
        if not first or not first["width"]:
            raise ValueError('size: give the output size, such as "1080x1920"; there is no video clip to take it from')
        w, h = first["width"], first["height"]
    else:
        m = re.fullmatch(r"\s*(\d{2,5})\s*[xX]\s*(\d{2,5})\s*", str(size))
        if not m:
            raise ValueError(f'size {size!r}: give width x height, such as "1080x1920"')
        w, h = int(m[1]), int(m[2])
    w, h = w // 2 * 2, h // 2 * 2  # the encoder needs even sizes
    if w < 16 or h < 16:
        raise ValueError(f"size {w}x{h}: width and height must be at least 16")
    def _fps(v) -> Fraction:
        if isinstance(v, str) and "/" in v:
            try:
                f = Fraction(v)
            except (ValueError, ZeroDivisionError):
                raise ValueError(f"fps {v!r}: give a number from 1 to 120") from None
            if not 1 <= f <= 120:
                raise ValueError(f"fps {float(f):g}: give 1 to 120")
            return f.limit_denominator(1001)
        val = num(v, "fps", 1, 120)
        for base in (24, 30, 60, 120):
            if abs(val - base * 1000 / 1001) < 0.01:
                return Fraction(base * 1000, 1001)
        return Fraction(val).limit_denominator(1001)

    fps = _fps(tl["fps"]) if tl.get("fps") is not None else \
        _fps(first["fps"]) if first and first.get("fps") else Fraction(30)
    frames = lambda seconds: max(1, round(Fraction(str(seconds)) * fps))
    exact = lambda seconds: Fraction(str(seconds))

    if split(tl):
        raise ValueError("focus: two points split one clip into two crops; give them on that clip")
    video = []
    for n, c in enumerate(tl["video"], 1):
        what = f"video clip {n}"
        if not isinstance(c, dict):
            raise ValueError(f"{what}: give an object, such as {{\"source\": ..., \"in\": 3, \"out\": 8}}")
        out = {"fit": c.get("fit") or tl.get("fit") or "crop", "focus": c.get("focus") or tl.get("focus") or "auto",
               "zoom": c.get("zoom"), "look": c.get("look"), "filters": c.get("filters"), "gain": 0.0, "mute": True}
        if out["fit"] not in FITS:
            raise ValueError(f"{what}: fit {out['fit']!r}: give one of {', '.join(FITS)}")
        if out["focus"] not in ("follow", "auto"):
            def point(p) -> bool:
                try:
                    return isinstance(p, (list, tuple)) and len(p) == 2 and all(0 <= num(f, f"{what} focus") <= 1 for f in p)
                except ValueError:
                    return False
            two = split(out)
            if not (all(point(p) for p in out["focus"]) if two else point(out["focus"])):
                raise ValueError(f"{what}: focus: give [x, y], each from 0 to 1, where [0, 0] is the top left of the picture; "
                                 'two points [[x, y], [x, y]] to show two crops of the picture; or "follow" to keep the '
                                 "subject in the crop")
            out["focus"] = [[num(x, what), num(y, what)] for x, y in out["focus"]] if two else [num(f, what) for f in out["focus"]]
        if out["zoom"] is not None:
            if not isinstance(out["zoom"], (list, tuple)) or len(out["zoom"]) != 2 \
                    or not all(1 <= num(z, f"{what} zoom") <= 4 for z in out["zoom"]):
                raise ValueError(f"{what}: zoom: give [from, to], each from 1 to 4, such as [1, 1.15] for a slow push in")
            out["zoom"] = [float(out["zoom"][0]), float(out["zoom"][1])]
        if out["look"] is not None:
            if not isinstance(out["look"], dict):
                raise ValueError(f"{what}: look: give an object with brightness, contrast, saturation or gamma")
            bad = set(out["look"]) - {"brightness", "contrast", "saturation", "gamma"}
            if bad:
                raise ValueError(f"{what}: look takes brightness, contrast, saturation and gamma, not {', '.join(sorted(bad))}")
            out["look"] = {k: num(v, f"{what} look {k}") for k, v in out["look"].items()}
        if c.get("source") or "sequence" in c:
            src = picture(c, what)
            if not src["width"]:
                raise ValueError(f"{what}: {src['path']} has no picture; put sound under \"audio\"")
            out["source"], out["hdr"] = src["path"], src["hdr"]
            if "alpha_decoder" in src:
                out["alpha_decoder"] = src["alpha_decoder"]
            if "at" in c:
                out.update(kind="freeze", at=num(c["at"], f"{what} at", 0, src["duration"]),
                           exact=exact(num(c.get("duration", 2), f"{what} duration", 0.04, 600)))
            else:
                a, b = num(c.get("in", 0), f"{what} in", 0), num(c.get("out", src["duration"]), f"{what} out", 0)
                if b > src["duration"] + (1e-9 if "sequence" in src else 0.25):
                    raise ValueError(f"{what}: out {b:g} is past the end of {Path(src['path']).name}, which runs {src['duration']:g} s")
                if b <= a or ("sequence" not in src and b - a < 0.02):
                    raise ValueError(f"{what}: out {b:g} must come after in {a:g}")
                speed = num(c.get("speed", 1), f"{what} speed", 0.1, 10)
                out.update(kind="clip", speed=speed, reverse=bool(c.get("reverse")), exact=exact((b - a) / speed),
                           gain=num(c.get("gain", 0), f"{what} gain", -60, 24), mute=bool(c.get("mute")) or not src["audio"],
                           have=src["duration"])
                out["in"], out["out"] = round(a, 3), round(b, 3)
                if "sequence" in src:
                    if c.get("focus") == "follow":
                        raise ValueError(f"{what}: use a focus point for a frame sequence")
                    if out["focus"] == "follow":
                        out["focus"] = [0.5, 0.5]
                    native = Fraction(src["fps"])
                    begin = sequence.boundary(src["sequence"], a)
                    stop = sequence.boundary(src["sequence"], b)
                    if begin >= stop:
                        raise ValueError(f"{what}: no sequence frames between in and out")
                    out.update(kind="sequence", sequence=src["sequence"], exact=(stop - begin) / native / exact(speed))
                    out["in"], out["out"] = float(begin / native), float(stop / native)
        elif c.get("image"):
            src = info(c["image"], what)
            if not src["width"]:
                raise ValueError(f"{what}: {src['path']} has no picture")
            out.update(kind="image", image=src["path"], hdr=src["hdr"], exact=exact(num(c.get("duration", 3), f"{what} duration", 0.04, 600)))
        elif c.get("title"):
            lines = [" ".join(str(x).split()) for x in ([c["title"]] if isinstance(c["title"], str) else c["title"])]
            lines = [x for x in lines if x]
            if not 1 <= len(lines) <= 4:
                raise ValueError(f"{what}: title: give 1 to 4 lines")
            bg = c.get("background") or ("blur" if video else "#101014")
            if bg == "blur" and not video:
                raise ValueError(f"{what}: background \"blur\" holds the frame before the card, and this is the first clip")
            out.update(kind="title", title=lines, background=bg if bg == "blur" else colour(bg, f"{what} background"),
                       exact=exact(num(c.get("duration", 2.5), f"{what} duration", 0.5, 60)))
        elif "color" in c or "colour" in c:
            out.update(kind="color", color=colour(c.get("color") or c.get("colour"), f"{what} color"),
                       exact=exact(num(c.get("duration", 1), f"{what} duration", 0.04, 600)))
        else:
            raise ValueError(f"{what}: give \"source\" with \"in\" and \"out\", or \"image\", \"title\" or \"color\" with \"duration\"")
        if out["kind"] != "title":  # a title card has its own background
            bg = c.get("background") or tl.get("background") or "#000000"
            if isinstance(bg, str) and bg.startswith("#"):
                bg = colour(bg, f"{what} background")
            elif bg != "blur":
                pic = info(bg, f"{what} background") if isinstance(bg, str) and Path(bg).expanduser().is_absolute() else None
                if not pic or not pic["still"]:
                    raise ValueError(f'{what} background: give a colour as "#RRGGBB", "blur", or the absolute path of a '
                                     f"picture, not {bg!r}")
                bg = pic["path"]
            out["background"] = bg
        tr = c.get("transition")
        out["transition"] = None
        if tr:
            if n == 1:
                raise ValueError(f"{what}: a transition comes from the clip before, and this is the first; use fade_in")
            if not isinstance(tr, (str, dict)):
                raise ValueError(f"{what}: transition: give a transition name or {{\"type\": ..., \"duration\": ...}}")
            tr = {"type": tr} if isinstance(tr, str) else dict(tr)
            if tr.get("type", "fade") not in TRANSITIONS:
                raise ValueError(f"{what}: transition {tr.get('type')!r}: give one of {', '.join(TRANSITIONS)}")
            out["transition"] = {"type": tr.get("type", "fade"),
                                 "frames": frames(num(tr.get("duration", 0.5), f"{what} transition duration", 0.04, 5))}
        video.append(out)
    def beat_marks() -> tuple[list[Fraction], Fraction]:
        """With "snap", where the music track's beats or bars fall in the output, and half a beat: the most a
        cut moves, so snapping fixes where a cut lands without re-cutting the edit."""
        to = tl.get("snap")
        if not to:
            return [], Fraction(0)
        if to not in ("beats", "bars"):
            raise ValueError(f'snap {to!r}: give "beats" or "bars"')
        a = next((a for a in tl.get("audio") or [] if isinstance(a, dict) and a.get("source") and a.get("role", "music") == "music"), None)
        if not a:
            raise ValueError('snap: it moves the cuts onto the beats of a music track, and "audio" has none')
        if not keeps_audio_timing(a.get("filters")):
            raise ValueError("snap: the first music track's filters cannot reuse the source beat times. "
                             "Use start, in or speed to place beats, or apply the filters to a new audio file first.")
        from .sound import music
        f = lambda v: Fraction(str(v))
        start = f(num(a.get("start", 0), "the music start", 0))
        cut = f(num(a.get("in", 0), "the music in", 0))
        speed = f(num(a.get("speed", 1), "the music speed", 0.25, 4))
        src_info = info(a["source"], "the music")
        if not src_info["audio"]:
            raise ValueError(f"snap: {Path(src_info['path']).name} has no sound")
        m = music(src_info["path"])
        if not m.get("tempo"):
            raise ValueError(f"snap: could not find a beat tempo in {Path(a['source']).name}")
        got = [start + (f(b) - cut) / speed for b in m[to] if f(b) >= cut]
        if len(got) < 2:
            raise ValueError(f"snap: the music has no {to} to snap to after its {float(cut):g} s")
        return got, f(round(60 / m["tempo"], 4)) / speed / 2

    def roll(c, d, end) -> bool:
        """Move the end (or the start) of a clip d seconds later in the output, if its source has the frames."""
        if c["kind"] in ("clip", "sequence"):
            key, sign = {(True, False): ("out", 1), (False, False): ("in", 1),
                         (True, True): ("in", -1), (False, True): ("out", -1)}[(end, c["reverse"])]
            v = c[key] + sign * float(d * Fraction(str(c["speed"])))
            a, b = (v, c["out"]) if key == "in" else (c["in"], v)
            if not (0 <= v <= c["have"] + 0.02 and b - a >= 0.02):
                return False
            v = round(v, 3)
            if c["kind"] == "sequence":
                first, stop = sequence.source_range({**c, key: v})
                if first >= stop:
                    return False
            c[key] = v
        c["exact"] += d if end else -d
        return True

    for k, c in enumerate(video, 1):  # with no focus given, a video cropped to a much narrower frame follows its subject
        if c["focus"] == "auto":
            src = seen.get(c.get("source")) if c.get("source") else None
            pic = (src["width"], src["height"]) if src and src["width"] else None
            if pic and c["kind"] == "clip" and c["fit"] == "crop" and c["filters"]:  # the picture the clip's own filters
                try:  # make: after a crop of the agent's to the frame's shape, there is nothing left to follow
                    pic = filtered_size(c["source"], c["filters"], c["in"])
                except ValueError as e:
                    raise ValueError(f"video clip {k}: {e}") from None
            narrow = bool(pic) and (w / h) < 0.8 * (pic[0] / pic[1])
            c["focus"] = "follow" if narrow and c["kind"] == "clip" and c["fit"] == "crop" else [0.5, 0.5]
    (marks, reach), moved, far = beat_marks(), [], 0
    at = Fraction(0)  # where the clip before ends, exactly: each clip ends on the frame nearest its running time, so
    for n, c in enumerate(video):  # cuts placed on a beat grid stay on it however many clips there are
        t = c["transition"]["frames"] if c["transition"] else 0
        s = at - Fraction(t) / fps
        start = round(at * fps) - t  # a transition takes exactly its t frames from the frame the clip before ends on,
        # as the picture's crossfade does, also when `at` falls on a half frame and rounding would give one more or less
        if marks and n + 1 < len(video):  # a roll edit: the cut moves to the nearest mark, the total stays
            nxt = video[n + 1]
            t_next = nxt["transition"]["frames"] if nxt["transition"] else 0
            t_next2 = video[n + 2]["transition"]["frames"] if n + 2 < len(video) and video[n + 2]["transition"] else 0
            half = Fraction(t_next, 2) / fps
            cut = s + c["exact"] - half  # a transition's middle is where the cut is seen
            m = min(marks, key=lambda x: abs(x - cut))
            d = m - cut
            c_frames_after = max(1, round((s + c["exact"] + d) * fps) - start)
            nxt_start_after = round((s + c["exact"] + d) * fps) - t_next
            nxt_frames_after = max(1, round((s + c["exact"] + nxt["exact"] - Fraction(t_next) / fps) * fps) - nxt_start_after)
            ok = (abs(d) <= reach
                  and c["exact"] + d >= Fraction(t + t_next + 1) / fps
                  and nxt["exact"] - d >= Fraction(t_next + t_next2 + 1) / fps
                  and c_frames_after >= t + t_next + 1
                  and nxt_frames_after >= t_next + t_next2 + 1)
            if ok:
                snap_c = {k: c[k] for k in ("in", "out", "exact") if k in c}
                if roll(c, d, True):
                    if roll(nxt, d, False):
                        moved.append(d)
                    else:
                        c.update(snap_c)
                        far += 1
                else:
                    far += 1
            else:
                far += 1
        c.pop("have", None)
        c["start"] = start
        raw_frames = round((s + c["exact"]) * fps) - start
        c["frames"] = max(1, raw_frames)
        end_exact = s + c.pop("exact")
        at = Fraction(c["start"] + 1, 1) / fps if raw_frames < 1 else end_exact
        room = min(video[n - 1]["frames"] - (video[n - 1]["transition"]["frames"] if video[n - 1]["transition"] else 0), c["frames"]) if n else 0
        if t and t >= room:
            raise ValueError(f"video clip {n + 1}: its {t / fps:.2f} s transition needs both clips to be longer than that")
    total, secs = video[-1]["start"] + video[-1]["frames"], lambda f: float(f / fps)
    duration = secs(total)

    def span(o, what) -> tuple[float, float]:
        s = num(o.get("start", 0), f"{what} start", 0)
        e = num(o["end"], f"{what} end", 0) if o.get("end") is not None else duration
        if s >= duration:
            raise ValueError(f"{what}: starts at {s:g} s, after the video ends at {duration:.2f} s")
        if e <= s:
            raise ValueError(f"{what}: end {e:g} must come after start {s:g}")
        return s, min(e, duration)

    def box_of(o, what, default) -> list[float]:
        raw = o.get("box", default)
        units = f"{what}: give box [x, y, width, height] as fractions of output width (x, width) and height (y, height)"
        if not isinstance(raw, (list, tuple)) or len(raw) != 4:
            raise ValueError(units)
        box = [num(v, f"{what} box") for v in raw]
        x, y, bw, bh = box
        if not (0 <= x <= 1 and 0 <= y <= 1 and 0 < bw <= 1 and 0 < bh <= 1):
            if 0 <= x < w and 0 <= y < h and 2 <= bw <= w and 2 <= bh <= h:
                converted = [round(value / axis, 6) for value, axis in zip(box, (w, h, w, h))]
                raise ValueError(f'{units}. For pixels on {w}x{h}, use "box": {converted}')
            raise ValueError(units)
        if round(bw * w) < 2 or round(bh * h) < 2:
            raise ValueError(f"{what}: box is too small to draw at {w}x{h}")
        return box

    overlays = []
    for n, o in enumerate(tl.get("overlays") or [], 1):
        what = f"overlay {n}"
        if not isinstance(o, dict):
            raise ValueError(f'{what}: give an object with "text", "waveform", or "source" or "image" with a "box"')
        s, e = span(o, what)
        out = {"start": s, "end": e, "fade": num(o.get("fade", 0), f"{what} fade", 0, 5),
               "opacity": num(o.get("opacity", 1), f"{what} opacity", 0, 1)}
        if "blend" in o and (o.get("text") or o.get("waveform")):
            raise ValueError(f"{what}: blend applies to image, video and sequence overlays")
        if (o.get("text") or o.get("waveform")) and any(key in o for key in ("above_captions", "loop", "speed")):
            raise ValueError(f"{what}: above_captions, loop and speed apply to image, video and sequence overlays")
        if o.get("text"):
            pos = o.get("position", "center")
            if pos not in ("top", "center", "bottom"):
                if not isinstance(pos, (list, tuple)) or len(pos) != 2 \
                        or not all(0 <= num(p, f"{what} position") <= 1 for p in pos):
                    raise ValueError(f"{what}: position: give \"top\", \"center\", \"bottom\" or [x, y] from 0 to 1")
                pos = [float(pos[0]), float(pos[1])]
            out.update(kind="text", text=str(o["text"]).strip(), position=pos, size=num(o.get("size", 0.06), f"{what} size", 0.01, 0.4),
                       color=colour(o.get("color", "#FFFFFF"), f"{what} color"), bold=bool(o.get("bold", True)),
                       background=colour(o["background"], f"{what} background") if o.get("background") else None)
        elif o.get("waveform"):
            which = "voices" if o["waveform"] is True else o["waveform"]
            if which not in ("voices", "mix"):
                raise ValueError(f'{what}: waveform: give "voices" (the speech alone) or "mix" (all the sound)')
            if which == "voices" and not (any(c["kind"] == "clip" and not c["mute"] for c in video)
                                          or any(isinstance(a, dict) and a.get("role") == "voice" for a in tl.get("audio") or [])):
                raise ValueError(f'{what}: waveform "voices": no clip plays its own sound and no audio track has the role '
                                 'voice, so there is no voice to draw; give "mix" to draw all the sound')
            out.update(kind="waveform", waveform=which, box=box_of(o, what, [0.1, 0.4, 0.8, 0.2]),
                       color=colour(o.get("color", "#FFFFFF"), f"{what} color"))
        elif o.get("source") or o.get("image") or "sequence" in o:
            src = picture(o, what)
            if not src["width"]:
                raise ValueError(f"{what}: {src['path']} has no picture")
            fit = o.get("fit", "contain")
            if fit not in ("contain", "cover"):
                raise ValueError(f'{what}: fit: give "contain" or "cover"')
            blend = o.get("blend", "normal")
            if blend not in ("normal", "multiply", "screen", "add"):
                raise ValueError(f'{what}: blend: give "normal", "multiply", "screen" or "add"')
            filters = o.get("filters")
            if filters is not None and not isinstance(filters, str):
                raise ValueError(f"{what}: filters must be an ffmpeg video filter string")
            path = o["box"] if isinstance(o.get("box"), dict) else None
            if path is not None and (set(path) - {"from", "to", "ease", "during"} or "from" not in path or "to" not in path):
                raise ValueError(f'{what}: a moving box is {{"from": [x, y, width, height], "to": [x, y, width, height]}}, '
                                 'with "ease" and "during" if you want them')
            out.update(kind="media", path=src["path"], hdr=src["hdr"], still=src["still"],
                       box=box_of({"box": path["from"]} if path else o, what, [0.6, 0.6, 0.35, 0.35]),
                       fit=fit, filters=filters, blend=blend, alpha=src["alpha"],
                       gain=num(o.get("gain", 0), f"{what} gain", -60, 24), mute=o.get("mute", True) or not src["audio"])
            if "alpha_decoder" in src:
                out["alpha_decoder"] = src["alpha_decoder"]
            speed, loop = num(o.get("speed", 1), f"{what} speed", 0.25, 4), bool(o.get("loop"))
            if (loop or speed != 1) and src["still"]:
                raise ValueError(f"{what}: loop and speed apply to video and sequence overlays")
            if (loop or speed != 1) and not out["mute"]:
                raise ValueError(f'{what}: an overlay that loops or changes speed shows its picture only: set "mute": true '
                                 "and put its sound on an audio track, which takes speed and loop too")
            out["in"] = num(o.get("in", 0), f"{what} in", 0, None if src["still"] else src["duration"])
            have = (src["duration"] - out["in"]) / speed  # output seconds the source lasts from its in point
            if "sequence" in src:
                out["sequence"] = src["sequence"]
                begin = sequence.boundary(src["sequence"], out["in"])
                if begin >= src["count"]:
                    raise ValueError(f"{what}: in is past the last sequence frame")
                native = Fraction(src["fps"])
                out["in"] = float(begin / native)
                have = float((src["count"] - begin) / sequence.playback_rate(src["sequence"], speed))
                if not loop:
                    out["end"] = min(out["end"], out["start"] + have)
            if speed != 1:
                out["speed"] = speed
            if loop and have < 1 / fps:
                raise ValueError(f"{what}: in leaves less than a frame of the source to loop")
            if loop and out["end"] - out["start"] > have:
                out["loop"] = True
                if out["in"] and "sequence" not in src:  # ffmpeg's loop filter holds one pass of decoded frames in memory
                    held = (src["duration"] - out["in"]) * (src["fps"] or 30) * src["width"] * src["height"] \
                        * (2 if src["hdr"] else 1) * (4 if src["alpha"] else 1.5)
                    if held > 2**31:
                        raise ValueError(f"{what}: a loop from in {out['in']:g} s keeps one pass of the video in memory, about "
                                         f"{held / 2**30:.1f} GB here. Cut the part to loop into its own file and loop that "
                                         "from its start")
            if o.get("above_captions"):
                out["above_captions"] = True
            if path:
                to = box_of({"box": path["to"]}, f"{what} box to", None)
                ease = path.get("ease", "linear")
                if ease not in EASES:
                    raise ValueError(f'{what}: box ease: give "linear", "ease_out" or "ease_in_out"')
                during = path.get("during", [out["start"], out["end"]])
                if not isinstance(during, (list, tuple)) or len(during) != 2:
                    raise ValueError(f"{what}: box during: give [start, end] in seconds of the output")
                t0, t1 = (num(t, f"{what} box during", 0) for t in during)
                a, b = overlay_frames({"start": t0, "end": t1}, fps)
                if b - a < 2:
                    raise ValueError(f"{what}: box during [{t0:g}, {t1:g}] must last at least two frames")
                if fit == "cover" and to[2:] != out["box"][2:]:
                    raise ValueError(f"{what}: fit cover keeps one box size: give from and to the same width and height, "
                                     "or use fit contain")
                if to != out["box"]:
                    out["move"] = {"to": to, "ease": ease, "during": [t0, t1]}
        else:
            raise ValueError(f"{what}: give \"text\", \"waveform\", or \"source\" or \"image\" with a \"box\"")
        overlays.append(out)

    audio = []
    voices = any(c["kind"] == "clip" and not c["mute"] for c in video) or \
        any(isinstance(a, dict) and a.get("role") == "voice" for a in tl.get("audio") or [])
    for n, a in enumerate(tl.get("audio") or [], 1):
        what = f"audio {n}"
        if not isinstance(a, dict) or not a.get("source"):
            raise ValueError(f"{what}: give \"source\", a sound or video file")
        src = info(a["source"], what)
        if not src["audio"]:
            raise ValueError(f"{what}: {src['path']} has no sound")
        s = num(a.get("start", 0), f"{what} start", 0)
        if s >= duration:
            raise ValueError(f"{what}: starts at {s:g} s, after the video ends at {duration:.2f} s")
        cut = num(a.get("in", 0), f"{what} in", 0, src["duration"])
        speed = num(a.get("speed", 1), f"{what} speed", 0.25, 4)
        filters = a.get("filters")
        if filters is not None and not isinstance(filters, str):
            raise ValueError(f"{what}: filters must be an ffmpeg audio filter string")
        have = (src["duration"] - cut) / speed
        loop = bool(a.get("loop"))
        e = num(a["end"], f"{what} end", 0) if a.get("end") is not None else (duration if loop else min(duration, s + have))
        if e <= s:
            raise ValueError(f"{what}: end {e:g} must come after start {s:g}")
        e = min(e, duration)
        if not loop and e - s > have + 0.05:
            raise ValueError(f"{what}: {Path(src['path']).name} has {have:.2f} s from its {cut:g} s on, not the {e - s:.2f} s "
                             "asked for: shorten it, start earlier in the file, or set loop")
        duck = a.get("duck")
        if duck:
            duck = {**DUCK, **(duck if isinstance(duck, dict) else {})}
            duck = {k: num(duck[k], f"{what} duck {k}", 0, 40 if k == "by" else 5) for k in DUCK}
        role = a.get("role", "music")
        if role not in ("music", "voice", "effect"):
            raise ValueError(f"{what}: role {role!r}: give music, voice or effect")
        under = num(a["under"], f"{what} under", 0, 60) if a.get("under") is not None else \
            UNDER if role == "music" and "gain" not in a and voices else None  # with no voices it keeps its own level
        audio.append({"source": src["path"], "start": round(s, 3), "end": round(e, 3), "in": round(cut, 3), "speed": speed,
                      "gain": num(a.get("gain", 0), f"{what} gain", -60, 24), "under": under, "loop": loop, "role": role,
                      "duck": duck or None, "filters": filters,
                      "fade_in": num(a.get("fade_in", 0), f"{what} fade_in", 0, 30),
                      "fade_out": num(a.get("fade_out", 0), f"{what} fade_out", 0, 30)})
    loud = tl.get("loudness", LOUDNESS)
    return {"size": [w, h], "fps": f"{fps.numerator}/{fps.denominator}" if fps.denominator != 1 else str(fps.numerator),
            "frames": total, "duration": round(duration, 4), "video": video, "overlays": overlays, "audio": audio,
            "captions": tl.get("captions"), "caption_style": caption_style(tl.get("caption_style"), (w, h)),
            "subtitles": subtitles(tl.get("subtitles"), duration),
            "caption_file": caption_file(tl.get("caption_file"), (w, h), duration), "purpose": tl.get("purpose"),
            "loudness": None if loud in (None, False) else num(loud, "loudness", -40, -5),
            "fade_in": num(tl.get("fade_in", 0), "fade_in", 0, 10), "fade_out": num(tl.get("fade_out", 0), "fade_out", 0, 10),
            "filters": tl.get("filters"), "snap": {"to": tl["snap"], "moved": [round(float(d), 3) for d in moved], "far": far} if marks else None}


def rate(n: dict) -> Fraction:
    return Fraction(n["fps"])


def overlay_frames(o: dict, fps: Fraction) -> tuple[int, int]:
    """The output frames whose timestamps fall in the overlay's half-open interval."""
    def boundary(seconds):
        ticks = Fraction(str(seconds)) * fps
        nearest = round(ticks)
        # Frame times and computed sequence ends can round-trip through float seconds.
        return nearest if abs(ticks - nearest) <= 2 * math.ulp(ticks) else math.ceil(ticks)
    return boundary(o["start"]), boundary(o["end"])


def box_at(o: dict, frame: int, fps: Fraction) -> list[float]:
    """An overlay's box at an output frame. A moving box is its box up to the move's first frame and its `to` from
    the move's last frame on, eased in between."""
    move = o.get("move")
    if not move:
        return o["box"]
    a, b = overlay_frames({"start": move["during"][0], "end": move["during"][1]}, fps)
    p = min(1.0, max(0.0, (frame - a) / (b - 1 - a)))
    e = 1 - (1 - p) ** 3 if move["ease"] == "ease_out" else p if move["ease"] == "linear" \
        else 4 * p ** 3 if p < 0.5 else 1 - (2 - 2 * p) ** 3 / 2
    return [(1 - e) * f + e * t for f, t in zip(o["box"], move["to"])]


def times(n: dict) -> list[tuple[float, float]]:
    """Where each video clip plays in the output, in seconds."""
    f = rate(n)
    return [(float(c["start"] / f), float((c["start"] + c["frames"]) / f)) for c in n["video"]]


def sound_runs(n: dict) -> list[list[int]]:
    """The video clips as runs whose sound plays straight on: a clip joins the run before it when it picks up the
    same file where that one stopped, at the same speed and gain, with its sound on, not reversed and with no
    transition, as when one passage is split to frame each part. A run's sound is mixed as one stretch, so the
    seams inside it are no cuts, whatever the picture does. Each run is a list of clip indexes, in order."""
    runs: list[list[int]] = []
    for k, c in enumerate(n["video"]):
        p = n["video"][k - 1] if k else None
        if p is not None and p["kind"] == c["kind"] == "clip" and not c["transition"] and c["source"] == p["source"] \
                and c["speed"] == p["speed"] and c["gain"] == p["gain"] and not (c["mute"] or p["mute"]) \
                and not (c["reverse"] or p["reverse"]) and abs(c["in"] - p["out"]) < 0.002:
            runs[-1].append(k)
        else:
            runs.append([k])
    return runs


def split(c: dict) -> bool:
    """Whether a clip gives two focus points, [[x, y], [x, y]]: two crops of its picture."""
    f = c.get("focus")
    return isinstance(f, (list, tuple)) and len(f) == 2 and all(isinstance(p, (list, tuple)) for p in f)


def halves(size) -> tuple[str, str]:
    """Where a split's two crops go, the first point's first: stacked in a tall or square frame, side by side in a
    wide one."""
    return ("top", "bottom") if size[1] >= size[0] else ("left", "right")


def layout(c: dict, size) -> str:
    """How a picture clip fills the frame when it is not one crop that fills it: two crops, or the whole picture on
    its background."""
    if c["kind"] not in ("clip", "freeze", "image", "sequence"):
        return ""
    if split(c):
        return ", split: " + ", ".join(f"{part} around [{x:.2f}, {y:.2f}]" for part, (x, y) in zip(halves(size), c["focus"]))
    bg = c.get("background") or "#000000"
    on = "a blurred copy of itself" if c["fit"] == "blur" or bg == "blur" else bg if bg.startswith("#") else Path(bg).name
    return f", the whole picture on {on}" if c["fit"] in ("pad", "blur") else ""


def seamless(n: dict) -> set[int]:
    """The clips that play on from the clip before without a visible change: the same file, picked up where
    it stopped, at the same speed and framing, with no transition. The cut before such a clip is not seen."""
    f, out = float(rate(n)), set()
    same = ("source", "speed", "reverse", "fit", "focus", "background", "zoom", "look", "filters")
    for k in range(1, len(n["video"])):
        a, b = n["video"][k - 1], n["video"][k]
        if a["kind"] == b["kind"] == "clip" and not b["transition"] and all(a.get(x) == b.get(x) for x in same) \
                and abs((a["in"] - b["out"]) if a["reverse"] else (b["in"] - a["out"])) <= 1.5 * a["speed"] / f:
            out.add(k)
    return out


def cuts_of(n: dict) -> tuple[str, list] | None:
    """The source and cut list when the timeline is parts of one video at normal speed, else None."""
    clips = [c for c in n["video"] if c["kind"] != "title"]
    if not clips or any(c["kind"] != "clip" or c["speed"] != 1 or c["reverse"] for c in clips) \
            or len({c["source"] for c in clips}) != 1:
        return None
    return clips[0]["source"], [[c["in"], c["out"]] for c in clips]


def name_of(c: dict) -> str:
    """A video clip in a few words."""
    name = lambda p: Path(p).name
    if c["kind"] in ("clip", "sequence"):
        return f"{name(c['source'])} [{c['in']:g}-{c['out']:g}]" + (f" at {c['speed']:g}x" if c["speed"] != 1 else "") \
            + (" reversed" if c["reverse"] else "")
    if c["kind"] == "freeze":
        return f"{name(c['source'])} held at {c['at']:g}"
    if c["kind"] == "image":
        return name(c["image"])
    if c["kind"] == "title":
        return "title: " + " / ".join(c["title"])
    return f"colour {c['color']}"


def describe(n: dict) -> str:
    """What the timeline plays, clip by clip, with output times."""
    name = lambda p: Path(p).name
    lines = [f"{n['duration']:.2f} s, {n['size'][0]}x{n['size'][1]} at {float(rate(n)):g} fps: {len(n['video'])} video clips, "
             f"{len(n['overlays'])} overlays, {len(n['audio'])} audio tracks"]
    for k, (c, (s, e)) in enumerate(zip(n["video"], times(n)), 1):
        what = name_of(c) + ((", muted" if c["mute"] else f", {c['gain']:+g} dB" if c["gain"] else "") if c["kind"] == "clip" else "") \
            + layout(c, n["size"])
        tr = f", {c['transition']['type']} {c['transition']['frames'] / float(rate(n)):.2f} s from clip {k - 1}" if c["transition"] else ""
        lines.append(f"  {k}. {s:.2f}-{e:.2f} {what}{tr}")
    for k, o in enumerate(n["overlays"], 1):
        what = f'text "{o["text"]}"' if o["kind"] == "text" else f"waveform of the {o['waveform']} in box {o['box']}" \
            if o["kind"] == "waveform" else f"{name(o['path'])} in box {o['box']}"
        if o.get("move"):
            m = o["move"]
            what += f", moving to box {m['to']} {m['during'][0]:.2f}-{m['during'][1]:.2f} ({m['ease'].replace('_', ' ')})"
        if o.get("blend", "normal") != "normal":
            what += f", {o['blend']} blend"
        what += "".join(x for x in (f", {o['speed']:g}x speed" if o.get("speed") else "", ", looped" if o.get("loop") else "",
                                    ", above the captions" if o.get("above_captions") else ""))
        lines.append(f"  overlay {k}. {o['start']:.2f}-{o['end']:.2f} {what}")
    own = n.get("caption_file")
    if own:
        lines.append(f"  {name(own['path'])}: Caption lines {len(own['captions'])}, compared with the speech; lines in "
                     f"other styles {len(own['other'])}, drawn only")
    for k, a in enumerate(n["audio"], 1):
        extra = ([f"{a['under']:g} dB under the voices"] if a["under"] is not None else []) \
            + ([f"{a['gain']:+g} dB"] if a["gain"] or a["under"] is None else []) + ([f"fade in {a['fade_in']:g} s"] if a["fade_in"] else []) \
            + ([f"fade out {a['fade_out']:g} s"] if a["fade_out"] else []) + (["looped"] if a["loop"] else []) \
            + ([f"{a['duck']['by']:g} dB louder between them" if a["under"] is not None else f"ducks {a['duck']['by']:g} dB under voices"]
               if a["duck"] else [])
        lines.append(f"  audio {k}. {a['start']:.2f}-{a['end']:.2f} {name(a['source'])} from its {a['in']:g} s ({a['role']}), "
                     + ", ".join(extra))
    runs, k = [], 1
    hidden = seamless(n)
    while k < len(n["video"]):
        if k in hidden:
            j = k
            while j + 1 in hidden:
                j += 1
            runs.append((k, j))
            k = j + 1
        else:
            k += 1
    for a, b in runs:
        lines.append(f"  clips {a}-{b + 1} play on in {name(n['video'][a]['source'])} without a break, so the "
                     f"{'cut' if a == b else f'{b - a + 1} cuts'} between them {'is' if a == b else 'are'} not seen")
    if n.get("snap"):
        moved = n["snap"]["moved"]
        lines.append(f"  {len(moved)} cuts snapped to the {n['snap']['to']} of the music"
                     + (f", moved {min(moved):+.3f} to {max(moved):+.3f} s" if moved else "")
                     + (f"; {n['snap']['far']} stayed where they were (more than half a beat from one, or no frames to spare)"
                        if n["snap"]["far"] else ""))
    return "\n".join(lines)
