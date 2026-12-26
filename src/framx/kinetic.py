"""Local motion titles. Title, type, geometry and clock stay with the timeline."""
from functools import lru_cache
from math import cos, pi, sin
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryFile

from . import media

STYLES = ("orbit", "wave", "stack", "marquee", "ripple", "bars")
BACKGROUND = "#111214"
ACCENT = "#FF602D"
# Visual revisions affect cached frames and exported assets, never the soundtrack.
ART_VERSION = {"marquee": 4, "ripple": 4, "wave": 3, "stack": 3, "orbit": 3, "bars": 1}


def art_version(clip):
    return ART_VERSION.get((clip.get("motion") or {}).get("style"))


def design(spec, background, what):
    """Strict options. A misspelled art direction should fail a plan."""
    if not isinstance(spec, dict) or spec.get("style") not in STYLES:
        raise ValueError(f'{what}: motion needs a style of orbit, wave, stack, marquee, ripple or bars, e.g. {{"style":"orbit"}}')
    if "sync" in spec and (spec["style"] not in ("wave", "bars") or spec["sync"] != "mix"):
        raise ValueError(f'{what}: use "sync":"mix" on a wave or bars motion title with audio.')
    if extra := set(spec) - {"style", "accent", "label", "sync"}:
        raise ValueError(f"{what}: unknown motion fields {', '.join(sorted(extra))}")
    accent = spec.get("accent", ACCENT)
    for name, value in (("background", background), ("accent", accent)):
        if not isinstance(value, str) or not re.fullmatch("#[0-9a-fA-F]{6}", value):
            raise ValueError(f"{what}: motion titles use a solid {name} in #RRGGBB format.")
    label = spec.get("label", "")
    if not isinstance(label, str) or len(label) > 64:
        raise ValueError(f"{what}: use a short motion label of at most 64 characters.")
    result = {"style": spec["style"], "accent": accent, "label": " ".join(label.split())}
    if "sync" in spec:
        result["sync"] = "mix"
    return result


def _rgb(hex_color):
    return tuple(bytes.fromhex(hex_color[1:]))


def _mix(a, b, p):
    p = max(0., min(1., p))
    return tuple(round(x + p * (y-x)) for x, y in zip(a, b))


def _ink(bg):
    linear = [((n/255 + .055)/1.055)**2.4 if n > 10 else n/3294.6 for n in bg]
    return (12, 13, 15) if sum(n*k for n, k in zip(linear, (.2126, .7152, .0722))) > .18 else (250, 249, 246)


def _ease(p):
    return 1 - (1 - max(0, min(1, p)))**4


@lru_cache
def _face(script, weight):
    root = Path("/System/Library/Fonts")
    heavy = weight in ("headline", "display")
    if weight in ("serif", "book"):
        # Optional macOS fonts. Keep script-aware system fallbacks offline.
        if script == "han" and (root / "Supplemental/Songti.ttc").exists():
            return root / "Supplemental/Songti.ttc", 6 if weight == "serif" else 1
        if script == "latin" and (root / "Supplemental/Baskerville.ttc").exists():
            return root / "Supplemental/Baskerville.ttc", 0 if weight == "serif" else 4
    if script == "han":
        return root / "Hiragino Sans GB.ttc", 2 if heavy else 0
    if script == "kana":
        face = next(root.glob("*角*ック W6.ttc" if heavy else "*角*ック W3.ttc"), None)
        return (face, 0) if face else _face("han", weight)
    if script == "hangul":
        return root / "AppleSDGothicNeo.ttc", 6 if heavy else 2
    if weight == "display":
        condensed = root / "Supplemental/Impact.ttf"
        if condensed.exists():
            return condensed, 0
    if weight == "label":
        return root / "Menlo.ttc", 0
    return root / "HelveticaNeue.ttc", 1 if heavy else 0


def _script(text):
    if re.search(r"[\u3040-\u30ff]", text):
        return "kana"
    if re.search(r"[\uac00-\ud7af]", text):
        return "hangul"
    if re.search(r"[\u3400-\u9fff\u3000-\u303f\uff00-\uffef]", text):
        return "han"
    return "latin"


@lru_cache(maxsize=128)
def _word_edges(text):
    # Use the same local tokenization as captions. Avoid invoking it at all
    # when the title fits on one line or already has explicit breaks.
    from . import edit
    return edit.word_bounds([text])[0]


def _balance(rows, face, script, max_width):
    """Move words down to the next line without stranding punctuation or splitting compounds."""
    edges = _word_edges("".join(rows)) if script in ("han", "kana") else None
    for i in reversed(range(1, len(rows))):
        left, right = rows[i-1].rstrip(), rows[i].rstrip()
        offset = sum(map(len, rows[:i-1]))
        gap = " " if rows[i-1].endswith(" ") else ""

        def score(pair):
            a, b = pair
            width = max(face.getlength(a), face.getlength(b))
            if not a or not b or width > max_width or b[0] in "，、。？！：,.!?…〉」】）" or a[-1] in "《「【（":
                return (2, width)
            split_word = bool(edges and offset+len(a) not in edges)
            return (int(split_word), width)

        options = [(left, right)]
        options.extend((left[:j].rstrip(), left[j:] + gap + right) for j in range(1, len(left))
                       if left[j-1] == " " or (script != "latin" and not left[j-1:j+1].isascii()))
        pair = min(options, key=score)
        if score(pair)[0] < 2:
            rows[i-1], rows[i] = pair


def _lacking(font, index, text) -> bool:
    """Whether a typeface does not have every character of a text. It draws an empty box for the others."""
    from PIL import ImageFont
    face = ImageFont.truetype(str(font), 40, index=index)
    box = bytes(face.getmask("\U000fffff"))
    return any(bytes(face.getmask(c)) == box for c in set("".join(text.split())))


def _set(text, weight, max_width, size, lines):
    from PIL import ImageFont

    from .edit import EMOJI
    if not (text := EMOJI.sub("", text)).strip():
        raise ValueError(f"Give the motion {weight} words. Emoji cannot be drawn.")
    script = _script(text)
    font, index = _face(script, weight)
    other = _face("latin", "headline" if weight == "display" else "detail")
    if _lacking(font, index, text) and not _lacking(*other, text):  # Vietnamese or Georgian, which Impact, Menlo and Baskerville have in part
        font, index = other
    # Wrap at word boundaries, or between ideographs. Keep a short closing phrase together.
    parts = re.findall(r"[a-zA-Z0-9.,'’%/+:-]+ *|. *", text) if script != "latin" else re.findall(r"\S+ *", text)
    if len(text) > 240:
        raise ValueError("Use at most 240 characters per title line.")
    manual = [line for line in text.splitlines() if line.strip()] if "\n" in text else []
    if len(manual) > lines:
        raise ValueError(f"Use at most {lines} lines for the {weight}.")
    best = None
    for scale in range(100, 34, -4):
        face = ImageFont.truetype(str(font), max(1, round(size * scale / 100)), index=index)
        if manual:
            if all(face.getlength(row) <= max_width for row in manual):
                return [(row, face) for row in manual]
            continue
        rows = []
        for part in parts:
            if rows and face.getlength((rows[-1] + part).rstrip()) <= max_width:
                rows[-1] += part
            else:
                rows.append(part)
                if len(rows) > lines:
                    break
        if len(rows) <= lines and all(face.getlength(line.rstrip()) <= max_width for line in rows):
            if len(rows) == 1:
                return [(rows[0].rstrip(), face)]
            _balance(rows, face, script, max_width)
            if best is None or len(rows) < len(best):
                best = [(line.rstrip(), face) for line in rows]
            if scale <= 84:
                return best
    if best:
        return best
    raise ValueError(f"Shorten this motion {weight} to fit the frame: {text[:60]}")


def _layout(size, title, label):
    w, h = size
    u = min(w, h)
    wide = w >= h * 1.26
    left = round(w * (.068 if wide else .08))
    width = w * (.42 if wide else .84)
    for factor in (1, .88, .75, .62):
        items = []
        y = 0
        for weight, text, em, lines in [
            *([("label", label, .03, 1)] if label else []),
            ("headline", title[0], .152 if wide else .144, 3),
            *(("detail", line, .046, 2) for line in title[1:]),
        ]:
            for line, font in _set(text, weight, width, u*em*factor, lines):
                x0, y0, x1, y1 = font.getbbox(line)
                items.append((weight, line, font, (x0, y0, x1, y1), left, round(y)))
                y += max(y1-y0 + font.size*.1, font.size*(.98 if weight == "headline" else 1.27))
            y += u * ({"label": .037, "headline": .015, "detail": .002}[weight]) * factor
        height = items[-1][-1] + items[-1][3][3] - items[-1][3][1]
        if height <= h * (.83 if wide else .355):
            top = round((h if wide else 1.48*h) / 2 - height/2)
            return [(role, text, font, bounds, x, top+y) for role, text, font, bounds, x, y in items]
    raise ValueError("Too many lines for this motion title. Shorten the copy or make a second card.")


def check_layout(size, title, motion):
    if max(size) > 8192 or size[0] * size[1] > 4096 * 2160:
        raise ValueError("Motion titles support up to 4096 × 2160 pixels per frame.")
    return [{"text": "".join(line), "role": role, "font_px": font.size} for role, line, font, *_ in _rows(size, title, motion)]


def _rows(size, title, motion):
    if motion["style"] == "bars":
        from . import bars
        return bars.layout(size, title, motion["label"])
    if motion["style"] == "marquee":
        from . import marquee
        return marquee.layout(size, title, motion["label"])
    if motion["style"] == "ripple":
        from . import ripple
        return ripple.layout(size, title, motion["label"])[0]
    return _layout(size, title, motion["label"])


def letters_note(n) -> list[str]:
    """What to tell of motion titles in a script that their typefaces do not have, such as Arabic, Hindi or Thai."""
    rows = [(font, "".join(line)) for c in n["video"] if c.get("motion") for _, line, font, *_ in _rows(n["size"], c["title"], c["motion"])]
    words = [*dict.fromkeys(word for font, line in rows for word in line.split() if _lacking(font.path, font.index, word))]
    return [f"Motion titles cannot draw {', '.join(words[:4])} and show empty boxes instead. A title card without motion can draw them."] if words else []


def _orbit(img, cx, cy, r, tick, reveal, accent, bg):
    import cv2
    import numpy as np
    # Cross sections of a tilted torus, with the near edge drawn last.
    a = np.linspace(0, 2*pi, 80)
    tilt = .84 + .26*sin(.86*tick) + (1-reveal)*.5
    roll = -.61 + .21*sin(.82*tick)
    for i in sorted(range(72), key=lambda n: sin(n*pi/36 + tick*.3)):
        phase = i*pi/36 + tick*.3
        tube = .315 + .058*sin(phase*3 - 2.9*tick)
        d = .63 + tube * np.cos(a)
        x = d * cos(phase)
        y = d * sin(phase)*cos(tilt) + tube*np.sin(a)*sin(tilt)
        z = sin(phase)*sin(tilt)
        k = r * (.94 + .06*z)
        points = np.column_stack((cx+k*(x*cos(roll)-y*sin(roll)), cy+k*(x*sin(roll)+y*cos(roll))))
        color = _mix(bg, accent, .67+.38*z)
        color = _mix(color, (255, 244, 205), max(0, cos(phase-1.7*tick))**5 * .52)
        cv2.polylines(img, [np.rint(points*16).astype("int32")], True, color, max(1, round(r*.009)), cv2.LINE_AA, 4)


def reactive(clip):
    return isinstance(clip.get("motion"), dict) and clip["motion"].get("sync") == "mix"


def spectrum(pcm, clip, fps, count, cancel=None):
    """Wave's 24 frequency bands or Bars' amplitude envelope on the absolute output clock.

    Average channel power, not samples, so out-of-phase stereo stays visible.
    A short finite release gives any independent window the same history.
    """
    import numpy as np
    from .sound import RATE
    if (clip.get("motion") or {}).get("style") == "bars":
        from .bars import envelope
        return envelope(pcm, clip, fps, count, cancel)
    start = clip["start"] + clip.get("motion_offset", 0)
    width = 4096
    weights = np.hanning(width).astype(np.float32)[:, None]
    edges = np.round(np.geomspace(58, 12000, 25) * width / RATE).astype(int)
    gain = 2 / weights.sum()
    levels = np.empty((count, len(edges)-1), np.float32)
    window = np.zeros((width, 2), np.float32)

    def bands(center):
        first = center - width // 2
        a, b = max(0, first), min(len(pcm), first + width)
        window.fill(0)
        if b > a:
            window[a-first:b-first] = pcm[a:b]
        bins = np.abs(np.fft.rfft(window * weights, axis=0)) ** 2
        energy = bins[edges[0]:edges[-1]].mean(axis=1)
        power = np.add.reduceat(energy, edges[:-1] - edges[0])
        return np.sqrt(power) * gain

    for i in range(count):
        media.check_cancel(cancel)
        center = round((start + i + .5) * RATE / float(fps))
        peaks = np.maximum(bands(center), .46 * bands(center - RATE // 23))
        # Compress peaks while allowing the trace to rest on true silence.
        levels[i] = np.log1p(65 * peaks) / 3.65
    return np.clip(levels, 0, 1)


def _signal(img, cx, cy, r, seconds, levels, accent, bg):
    """Project a ribbon of rotating strands with a radius set by the spectrum."""
    import cv2
    import numpy as np
    x = np.linspace(-1, 1, 241)
    energy = float(np.max(levels))
    bands = np.convolve(levels, [.19, .55, 1, .55, .19], "same")
    envelope = np.interp(x, np.linspace(-1, 1, len(levels)), bands)
    taper = np.maximum(0, 1 - x * x) ** .83
    radius = r * taper * (.012 + .46 * energy + .28 * np.minimum(1, envelope))
    center = cy + r * .16 * taper * energy * np.sin(4.1 * x - 2.2 * seconds)
    twist = 4.7 * x + 1.7 * seconds + .65 * envelope
    # Subpixel vertices keep fine strokes steady on small screens.
    stroke = max(1, round(r * .006))
    for phase in np.linspace(0, 2 * pi, 34, endpoint=False):
        depth = radius * np.sin(twist + phase)
        path = np.column_stack((cx + r * x + .21 * depth, center + radius * np.cos(twist + phase)))
        ink = _mix(accent, bg, .16 * (1 + cos(phase)))
        cv2.polylines(img, [np.rint(path * 16).astype(np.int32)], False, ink, stroke, cv2.LINE_AA, 4)


def _wave(img, cx, cy, r, tick, reveal, accent, bg):
    import cv2
    # Two moving harmonics modulate each rib independently.
    for i in range(43):
        p = i/42
        x = cx + r*(2*p-1)*.96
        phase = p*2*pi
        y = cy + r*.255*sin(phase - 2.3*tick)
        height = r*(.05 + sin(p*pi)**.68 * (.355 + .21*sin(phase*1.8 + 3*tick)))
        height *= .2+.8*_ease(reveal*1.5-p*.5)
        dx = height*.21
        color = _mix(accent, (255, 250, 221), .55*max(0, sin(phase + 2*tick))**3)
        cv2.line(img, (round(x+dx), round(y-height)), (round(x-dx), round(y+height)), color,
                 max(1, round(.025*r)), cv2.LINE_AA)


def _stack(img, cx, cy, r, tick, reveal, accent, bg):
    import cv2
    import numpy as np
    # Parallel rounded sheets seen in orthographic projection.
    a = np.linspace(0, 2*pi, 96)
    square = lambda x: np.sign(x) * np.abs(x)**.29
    x, y = square(np.cos(a))*.66, square(np.sin(a))*.66
    for i in range(11):
        p = i/10
        angle = -.52 + tick*.35 + p*(.42 + .52*sin(1.5*tick))
        rise = (.5-p) * (1.13 + .17*cos(1.96*tick)) - .13*(1-reveal)
        coords = np.column_stack((cx+r*(x*cos(angle)-y*sin(angle)), cy+r*(rise+.36*(x*sin(angle)+y*cos(angle)))))
        pts = np.rint(coords*16).astype("int32")
        tint = _mix(bg, accent, .18 + .8*p)
        cv2.fillConvexPoly(img, pts, _mix(tint, (255, 246, 210), .23*p**4), cv2.LINE_AA, 4)
        cv2.polylines(img, [pts], True, _mix(tint, (255, 246, 210), .46), max(1, round(r*.005)), cv2.LINE_AA, 4)


class Card:
    """Rasterize the type once and draw the moving geometry on the output frame clock."""
    def __init__(self, size, title, motion, background):
        from PIL import Image, ImageDraw
        self.size = size
        w, h = size
        self.bg, self.accent = _rgb(background), _rgb(motion["accent"])
        self.ink = _ink(self.bg)
        self.draw = {"orbit": _orbit, "stack": _stack, "wave": _wave}[motion["style"]]
        self.centre = (w*.735, h*.5, min(w*.215, h*.433)) if w >= h*1.26 else (w*.5, h*.286, min(h*.257, w*.409))
        sync = motion.get("sync") == "mix"
        if sync and w < h*1.26:
            self.centre = (w*.5, h*.314, min(h*.264, w*.408))
        self.lines = []
        for role, line, font, (l, t, r, b), x, y in _layout(size, title, motion.get("label", "")):
            if sync and w < h*1.26:
                x = (w - (r-l)) // 2
            mask = Image.new("L", (max(1, r-l), max(1, b-t)))
            ImageDraw.Draw(mask).text((-l, -t), line, font=font, fill=255)
            ink = self.ink if role != "detail" else _mix(self.bg, self.ink, .82)
            self.lines.append((mask, ink, x, y, role))

    def frame(self, seconds, duration, levels=None):
        from PIL import Image
        import numpy as np
        w, h = self.size
        unit = min(w, h)
        u = min(1., seconds/min(.88, duration*.52))
        reveal = _ease(u)
        cx, cy, r = self.centre
        canvas = np.zeros((h, w, 3), dtype=np.uint8)
        import cv2
        cv2.rectangle(canvas, (0, 0), (w-1, h-1), self.bg, -1)
        if levels is not None:
            _signal(canvas, cx, cy, r, seconds, levels, self.accent, self.bg)
        else:
            self.draw(canvas, cx, cy, r*(.66+.34*reveal), seconds, reveal, self.accent, self.bg)
        im = Image.fromarray(canvas)
        for i, (mask, ink, x, y, role) in enumerate(self.lines):
            t = _ease(u*1.6 - .55*i/max(1, len(self.lines)-1))
            # The first frame doubles as the cover. Keep the headline in place while the detail lands.
            if role == "headline" or levels is not None:
                t = 1
            offset = round((1-t)*unit*(.032 if role == "label" else .06))
            im.paste(ink, (x, y+offset, x+mask.width, y+offset+mask.height),
                     mask if t == 1 else mask.point(lambda p: round(p*t)))
        return im


def draw_clip(clip, size, fps, target, count, cancel=None, *, output="compositor", levels=None):
    """Draw a title on the frame grid. A preview can start mid-animation."""
    from .bars import Bars
    from .marquee import Marquee
    from .ripple import Ripple
    if reactive(clip) and (levels is None or len(levels) != count):
        raise ValueError("A motion title synchronized with the mix requires audio on the full edit clock.")
    kind = {"marquee": Marquee, "ripple": Ripple, "bars": Bars}.get(clip["motion"]["style"], Card)
    card = kind(size, clip["title"], clip["motion"], clip["background"])
    offset = clip.get("motion_offset", 0)
    duration = float((clip["frames"]+offset)/fps)
    codec = {
        "compositor": ["-c:v", "libx264rgb", "-preset", "ultrafast", "-crf", "0"],
        "preview": ["-vf", media.bt709(), "-c:v", "libx264", "-preset", "ultrafast", "-crf", "17"],
        "project": ["-vf", media.bt709("yuv422p10le"), "-c:v", "prores_ks", "-profile:v", "3"],
    }[output]
    cmd = [media.ffmpeg(), "-v", "error", "-nostdin", "-f", "rawvideo", "-pix_fmt", "rgb24",
           "-s", f"{size[0]}x{size[1]}", "-framerate", str(fps), "-i", "pipe:0", "-an",
           *codec, "-threads", "3", str(target)]
    with TemporaryFile() as log, subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=log) as process:
        try:
            for n in range(count):
                media.check_cancel(cancel)
                seconds = float((n+offset)/fps)
                frame = card.frame(seconds, duration, levels[n]) if levels is not None else card.frame(seconds, duration)
                process.stdin.write(frame.tobytes())
            process.stdin.close()
            if process.wait():
                raise BrokenPipeError
        except BrokenPipeError as err:
            process.wait()
            log.seek(0)
            raise RuntimeError("Motion title rendering failed. " + log.read().decode(errors="replace")[-300:]) from err
        finally:
            if process.poll() is None:
                process.kill()
