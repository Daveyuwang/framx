"""What a movie shows of its footage: at which moments, and which part of the picture lies in an area of the frame. What someone
points at on the screen can so be kept with the recording, where later cuts, crops and moves do not lose it."""
import math
import re
from fractions import Fraction

import numpy as np

from . import sequence
from .media import probe

LOOKS = 240  # frames of a shot looked at, and a few more
WIDER = 2    # times its size an area can grow to hold every place that a moving crop gives it
# ffmpeg filters that leave everything in a picture where it is
IN_PLACE = set("""boxblur cas colorbalance colorchannelmixer colorcontrast colorcorrect colorkey colorlevels colortemperature curves deband
    drawbox drawtext eq exposure fade format gblur hqdn3d hue lut lut3d lutrgb lutyuv monochrome negate nlmeans noise normalize
    selectivecolor setsar smartblur unsharp vibrance vignette""".split())


def length(c, info) -> float:
    """How many seconds the file of a shot or an overlay runs, or its frame sequence."""
    return float(c["sequence"]["count"] / Fraction(c["sequence"]["fps"])) if "sequence" in c else info["duration"]


def moments(c, path, info, fps, count) -> np.ndarray:
    """The seconds of its file that a shot or an overlay shows on its first frames in a render. A still picture has one."""
    if "at" in c:  # a held frame
        return np.array([c["at"]])
    if path.lower().endswith(".gif"):
        return np.arange(count) / fps % info["duration"]
    if c["kind"] == "image" or c.get("still"):
        return np.zeros(1)
    played = np.arange(count) + c.get("skip_frames", 0)
    if c.get("reverse"):
        played = c["frames"] - 1 - played
    played = played / fps * c.get("speed", 1)
    if c.get("loop"):
        played = played % (length(c, info) - c["in"])
    return c["in"] + played


def file_of(c) -> str:
    """The file of a shot or an overlay, or the first picture of its sequence."""
    return str(sequence.frame_path(c["sequence"], 0)) if "sequence" in c else c.get("image") or c.get("source") or c["path"]


def kept(c) -> tuple | None:
    """The part of its file's picture that a shot or an overlay keeps, as (x, y, width, height) in shares. None when its filters could
    move things in another way."""
    info, (x, y, w, h) = probe(file_of(c)), (0, 0, 1, 1)
    for name, options in re.findall(r"(?:^|[,;\]])\s*(\w+)(?:=([^,;]*))?", c.get("filters") or ""):
        if name in IN_PLACE:
            continue
        sizes = re.fullmatch(r"((?:iw\*)?[\d.]+):((?:ih\*)?[\d.]+):((?:iw\*)?[\d.]+):((?:ih\*)?[\d.]+)", options)
        if name != "crop" or not sizes:
            return None
        across, down, left, top = (float(size.split("*")[-1]) / (1 if "*" in size else whole) for size, whole in
                                   zip(sizes.groups(), 2 * (w * info["width"], h * info["height"])))
        x, y, w, h = x + left * w, y + top * h, w * across, h * down
    return x, y, w, h


def cut(c) -> tuple | None:
    """The part of its file's picture that a shot or an overlay keeps, when cutting is all that its filters do and nothing steadies it."""
    names = re.findall(r"(?:^|[,;\]])\s*(\w+)", c.get("filters") or "")
    return kept(c) if set(names) <= {"crop"} and not c.get("stabilize") else None


def placement(c, n, k, first=0, block=None, cancel=None):
    """Where the whole picture of its file lies in the frame at the k-th frame of a shot, or of an overlay that starts at frame
    `first`, and the part of the frame that shows it, both in pixels as (left, top, right, bottom)."""
    from . import auto_frame, layers, media, render, timeline
    (w, h), shot, window = n["size"], {**c, "source": file_of(c), "zoom": None}, kept(c) or (0, 0, 1, 1)
    if c["kind"] != "media":
        part, shown = layers.showing(shot, n, block, cancel, k)
        if c.get("auto_window"):  # a part of the file already
            window = 0, 0, 1, 1
    else:
        part, size = (0, 0, 1, 1), auto_frame.picture_size(shot, cancel)
        x, y, across, down = render.placed_region(size, (w, h), block) if c.get("fit") in ("pad", "blur") else \
            timeline.box_at(c, first + k, timeline.rate(n))
        x, y, across, down = x * w, y * h, across * w, down * h
        if c.get("fit") == "cover":
            part = render.crop_window({"focus": c.get("focus") or (.5, .5), "zoom": None}, (across, down), size, 0, 1)
        elif c.get("fit") not in ("pad", "blur"):
            wide, high = media.fitted_size(size, (across, down))
            x, y, across, down = x + (across - wide) / 2, y + (down - high) / 2, wide, high
        shown = x, y, x + across, y + down
    ends = []
    for i in (0, 1):  # across, then down
        size = (shown[i + 2] - shown[i]) / (part[i + 2] - part[i]) / window[i + 2]
        start = shown[i] - (window[i] + part[i] * window[i + 2]) * size
        ends.append((start, start + size))
    whole = [end for side in zip(*ends) for end in side]
    if c.get("zoom"):  # it enlarges the whole frame around its focus
        z0, z1 = c["zoom"]
        z = z0 + (z1 - z0) * min(k, c["frames"] - 1) / max(1, c["frames"] - 1)
        fx, fy = (.5, .5) if c["focus"] == "follow" else c["focus"]
        whole, shown = ([v * z - (z - 1) * point for v, point in zip(box, (fx * w, fy * h) * 2)] for box in (whole, shown))
        shown = *(max(0, v) for v in shown[:2]), *map(min, shown[2:], (w, h))
    return tuple(whole), tuple(shown)


def _part(c, n, box, k, first, block, cancel):
    """The part of its file's picture that a shot or an overlay shows in a box of the frame at its k-th frame, as (left, top, right,
    bottom), and whether it fills the box. None when its picture lies beside the box."""
    (w, h), (x, y, across, down) = n["size"], box
    whole, shown = placement(c, n, k, first, block, cancel)
    asked = x * w, y * h, (x + across) * w, (y + down) * h
    seen = *map(max, asked[:2], shown[:2]), *map(min, asked[2:], shown[2:])
    if seen[2] - seen[0] < 1 or seen[3] - seen[1] < 1:
        return None
    fills = c.get("fit") in ("pad", "blur") or all(abs(a - b) < 1 for a, b in zip(asked, seen))
    return [(v - whole[i % 2]) / (whole[i % 2 + 2] - whole[i % 2]) for i, v in enumerate(seen)], fills


def _unclear(c, n) -> str | None:
    """Why a place in the frame does not tell where it is in the file of a shot or an overlay."""
    from . import timeline
    if timeline.split(c):
        return "shows two crops of its picture"
    if c.get("slide_panels"):
        return "is a slide that framx laid out anew"
    if c.get("stabilize"):
        return "is stabilized"
    if not kept(c) or kept({**c, "filters": n.get("filters")}) != (0, 0, 1, 1):
        return "goes through ffmpeg filters that can move its picture"


def under(n, box, start, end, block=None, cancel=None) -> list[tuple]:
    """The pictures that show in a `box` of the frame from `start` to `end`, the upper ones first, as (track, index, area, moves).
    `area` is [x, y, width, height, first, last] in shares of the file's own picture and its seconds, where None goes on to the end
    of the shot. A crop that moves gets an area for all the places it gives the box. When that is much larger than the box, the
    area is where the box is at first, and `moves` is True."""
    from . import timeline
    fps, end = timeline.rate(n), min(end, n["duration"])
    first, last = math.floor(start * fps + .01), min(n["frames"], math.ceil(end * fps - .01))
    over = sorted(enumerate(n["overlays"]), key=lambda row: bool(row[1].get("above_captions")))
    rows = [("overlays", i, o, *timeline.overlay_frames(o, fps)) for i, o in reversed(over)]
    rows += [("video", i, c, c["start"], c["start"] + c["frames"]) for i, c in enumerate(n["video"])]
    open_, out = np.arange(first, max(first, last)), []  # the frames in which no picture above fills the box
    for track, i, c, a, b in rows:
        on = open_[(open_ >= a) & (open_ < b)]
        if not len(on) or c["kind"] in ("text", "waveform", "title", "color"):
            continue
        why = _unclear(c, n)
        if not timeline.split(c):
            looks = sorted({*on[::max(1, len(on) // LOOKS)].tolist(), int(on[-1])})
            seen = [_part(c, n, box, f - a, a, block, cancel) for f in looks]
            if not (parts := [part for part, _ in filter(None, seen)]):
                continue
            if track == "overlays" and all(x and x[1] for x in seen) and _opaque(c):
                open_ = np.setdiff1d(open_, on)
        if why:
            name = f"{'Video clip' if track == 'video' else 'Overlay'} {i + 1}"
            raise ValueError(f"{name} {why}, so framx cannot tell which part of its file that is. Put the area on it, in fractions of the "
                             f'file\'s own picture and its seconds, e.g. replace={{"/{track}/{i}/hide":[{{"box":[0.6,0.05,0.35,0.06],'
                             '"in":3,"out":8}]}.')
        around = [side(part[k] for part in parts) for k, side in enumerate((min, min, max, max))]
        size = lambda part: (part[2] - part[0]) * (part[3] - part[1])
        moves = size(around) > WIDER * size(parts[0])
        out.append((track, i, [*_rounded(parts[0] if moves else around), *_seconds(c, on - a, b - a, float(fps))], moves))
    if not out:
        raise ValueError(f"No video or picture shows in {list(box)} from {start:g} to {end:g} s. Check the box and the seconds "
                         "against the video you gave.")
    return out


def _opaque(o) -> bool:
    """Whether nothing shows through an overlay."""
    from . import timeline
    return not (o.get("alpha", True) or o.get("filters") or any(timeline.overlay_fades(o))) \
        and o.get("opacity", 1) == 1 and o.get("blend", "normal") == "normal"


def _rounded(part) -> list[float]:
    """A part of a picture as [x, y, width, height], no smaller than it was and with at least a hundredth on each side."""
    out = []
    for low, high in zip(part[:2], part[2:]):
        low, high = max(0, math.floor(low * 1000 + 1e-4)) / 1000, min(1000, math.ceil(high * 1000 - 1e-4)) / 1000
        low = min(low, .99)
        out.append((low, round(max(high, low + .01) - low, 3)))
    (x, w), (y, h) = out
    return [x, y, w, h]


def _seconds(c, on, count, fps) -> list[float | None]:
    """From when to when a shot or an overlay shows its frames `on`, in seconds of its file. None at an end that is its own."""
    path = file_of(c)
    seconds = moments(c, path, probe(path), fps, count)
    if len(seconds) == 1 or c.get("loop") or path.lower().endswith(".gif"):
        return [None, None]
    ends = [(float(seconds[on[0]]), on[0] == 0), (float(seconds[on[-1]]), on[-1] == count - 1)]
    (low, whole), (high, all_) = ends[::-1] if c.get("reverse") else ends
    return [None if whole else round(low, 3), None if all_ else round(high + c.get("speed", 1) / fps, 3)]
