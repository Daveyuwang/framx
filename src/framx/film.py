"""A finished film in one file, laid out in another shape: its shots, the black bars around them and the text that stands in them."""
import tempfile
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
from functools import lru_cache
from pathlib import Path

import numpy as np

from . import auto_frame, follow, screen_text, timeline
from .media import capture, ffmpeg, probe, sampled_pictures, sdr

DARK = 21  # of 255. Black is 16 in video
NOTE = "Each shot is framed on its own, and text in the picture stays whole. A logo without words can be cut off."
PLAIN = {"source", "in", "out", "speed", "mute", "mute_at", "gain", "look", "background", "region", "hide"}  # of a clip, as true of its parts


def shots(path, start, end, rate, cancel=None) -> list[tuple[int, list | None]]:
    """The shots between two moments of a film: the picture each begins with, counted from the first at `rate` a second as a render
    counts them, and its region inside the film's black bars, if it has them. On 32 x 18 grey values, a cut gives a picture that is
    unlike the last one. It also changes more than the pictures around it did or, in the dark, is far less like the last one than
    those are on the calmer side of the cut. A flash or a light keeps the likeness, and a fast move goes on."""
    return _shots(str(path), start, end, rate, Path(path).stat().st_mtime_ns, cancel)


@lru_cache(maxsize=16)
def _shots(path, start, end, rate, stamp, cancel):
    info = probe(path, cancel=cancel)
    args, clock = sampled_pictures(path, start, end - start, rate, info)
    looks = {"small": "32:18", "rows": "32:240:flags=area,scale=1:240", "columns": "320:18:flags=area,scale=320:1"}
    with tempfile.TemporaryDirectory() as folder:
        r = capture([ffmpeg(), "-v", "error", "-nostdin", *args, "-filter_complex",
                     f"[0:v:0]{clock}{sdr(info['hdr'])},format=gray,split=3[a][b][c];"
                     + ";".join(f"[{pad}]scale={size}:flags=area[{name}]" for pad, (name, size) in zip("abc", looks.items())),
                     *(part for name in looks for part in ("-map", f"[{name}]", "-f", "rawvideo", f"{folder}/{name}"))], cancel=cancel)
        if r.returncode:
            raise RuntimeError(f"framx could not look for shots in {Path(path).name}: {r.stderr.decode(errors='replace')[-300:]}")
        small, rows, columns = (np.fromfile(f"{folder}/{name}", np.uint8).reshape(-1, n) for name, n in zip(looks, (32 * 18, 240, 320)))
    unlike, change = np.zeros((2, len(small)))
    for k in range(1, len(small), 4096):
        part = small[k-1:k+4096].astype(np.float32)
        change[k:k+4096] = np.abs(np.diff(part, axis=0)).mean(axis=1) / 255
        part -= part.mean(axis=1, keepdims=True)
        part /= np.linalg.norm(part, axis=1, keepdims=True) + 1e-6
        unlike[k:k+4096] = 1 - (part[1:] * part[:-1]).sum(axis=1)

    def beside(values):  # the most in the two pictures before and in the two after
        wide = np.pad(values, 2)
        return np.maximum(wide[:-4], wide[1:-3]), np.maximum(wide[3:-1], wide[4:])
    sudden, apart = change - np.maximum(*beside(change)), unlike - np.minimum(*beside(unlike))
    starts, black = [0], small.max(axis=1, initial=0) <= DARK
    for k in np.flatnonzero((unlike > .1) & ((sudden > .04) | (apart > .4) & (change > .02))).tolist():
        if k - starts[-1] >= .13 * rate:
            starts.append(k)
        elif starts[-1]:  # a blended or doubled picture beside the cut
            starts[-1] = max(starts[-1], k, key=lambda j: change[j])
    edges = [*starts, len(small)]  # black goes with the picture before it, or with the first one
    starts = [0] + [k for k, end in zip(edges[1:], edges[2:]) if len(small) - k >= .1 * rate and not black[:k].all() and not black[k:end].all()]
    parts = list(zip(starts, [*starts[1:], len(small)]))
    (high, free), (wide, clear) = _bars(rows, columns, parts), _bars(columns, rows, parts)
    regions = {(True, False): [0, high, 1, round(1 - 2 * high, 6)], (False, True): [wide, 0, round(1 - 2 * wide, 6), 1]}
    return [(k, regions.get(empty)) for k, empty in zip(starts, zip(free, clear))]


def _bars(sides, across, parts) -> tuple[float, list[bool]]:
    """How much of the picture each of two black bars takes, from the mean of every row or of every column, and the shots with
    nothing in them. A third of the shots have bars of this size, or three shots and a tenth of a long film. Between its bars a
    picture reaches both edges `across`, which a logo on black does not."""
    n = sides.shape[1]
    (first, last), reach = _dark(sides), np.maximum(*_dark(across)) < .015 * across.shape[1]
    least = np.minimum(first, last)
    even = reach & (abs(first - last) <= 2) & (least >= .015 * n) & (least <= .4 * n)
    size = int(np.convolve(np.bincount(least[even], minlength=n), [1, 1, 1], "same").argmax())
    free = [bool(least[a:b].min() >= size - 1) for a, b in parts]
    have = sum(empty and (even[a:b] & (abs(least[a:b] - size) <= 1)).mean() > .2 for empty, (a, b) in zip(free, parts))
    return (round((size + 1) / n, 6), free) if have >= min(len(parts) / 3, max(3, len(parts) / 10)) else (0, [False] * len(parts))


def _dark(sides):
    """How many rows or columns are dark in each picture before the first one that is lit, and after the last."""
    lit = sides > DARK
    return [np.where(lit.any(axis=1), side.argmax(axis=1), sides.shape[1]) for side in (lit, lit[:, ::-1])]


def split(tl, size, cancel=None) -> list[int]:
    """Give each shot of a film a clip of its own, without black bars, in a timeline that plays the film. In one clip a single title
    or wide view keeps all of the film small, and a crop slides on after each cut. Returns for each clip the number of shots that its
    film has, and 0 where the text in the picture does not count: a clip that stays as it is, or a short piece of a longer take."""
    now, video, counts = timeline.normalize({**tl, "fit": "crop"}), [], []

    def look(pair):
        clip, c = pair
        width, height = auto_frame.picture_size(c, cancel) if c["kind"] == "clip" else (0, 0)
        if set(clip) - PLAIN or size[0] * height > .98 * size[1] * width:
            return [clip], 0
        step = Fraction(str(c["speed"])) / timeline.rate(now)
        found = shots(c["source"], c["in"], c["out"], 1 / step, cancel)
        edges = [c["in"], *(round(c["in"] + float(k * step), 6) for k, _ in found[1:]), c["out"]]
        parts = [{**({"region": region} if region else {}), **clip, "in": a, "out": b} for (_, region), a, b in zip(found, edges, edges[1:])]
        return parts, len(parts) if parts[1:] or 2 * (c["out"] - c["in"]) > probe(c["source"], cancel=cancel)["duration"] else 0
    with ThreadPoolExecutor(3) as pool:
        for parts, count in pool.map(look, zip(tl["video"], now["video"])):
            video += parts
            counts += [count] * len(parts)
    tl["video"] = video
    return counts


def texts(rows, cancel=None) -> list[dict]:
    """The text in the shots of a film, for a crop to leave whole in every size (follow.text_in). `rows` are clips with the number of
    shots that their film has. In a single shot, text that is there all the time counts only in a corner, where a logo stands.
    Elsewhere it belongs to the place."""
    found = screen_text.seen([(c["source"], c["in"], c["out"], screen_text.WHOLE) for c, _ in rows], cancel)
    return [{"footage": follow.seen_in(c, ())["footage"], "in": c["in"], "out": c["out"], "text": [
        [round(max(start, c["in"]), 3), round(min(end, c["out"]), 3), round(x0, 4), round(x1, 4)]
        for start, end, (x0, y0, x1, y1), first, last in lines
        if first < c["out"] - .01 and last > c["in"] - .01  # and not just in the shot before or after
        and (count > 1 or start > c["in"] + .6 or end < c["out"] - .6 or (x0 < .15 or x1 > .85) and (y1 < .2 or y0 > .8))]}
        for (c, count), (lines, _) in zip(rows, found)]
