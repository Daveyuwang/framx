"""A finished film in one file, laid out in another shape: its shots, the black bars around them and the text that stands in them."""
import hashlib
import math
import tempfile
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
from functools import lru_cache
from pathlib import Path

import numpy as np

from . import auto_frame, follow, screen_text, timeline
from .media import capture, ffmpeg, opening, probe, sampled_pictures, sdr
from .storage import cache_dir, read_json, write_json

DARK = 21  # of 255. Black is 16 in video
NOTES = {"auto": "Each shot is framed on its own, and text in the picture stays whole. A logo without words can be cut off.",
         "crop": 'Each shot is framed on its own, and a crop can cut text in the picture. fit="auto" keeps it whole.'}
PLAIN = {"source", "in", "out", "speed", "mute", "mute_at", "gain", "look", "background", "region", "hide"}  # of a clip, as true of its parts


def shots(path, start, end, cancel=None) -> list[tuple[float, list | None]]:
    """The shots between two moments of a film: when the first picture of each is due, in seconds of the file, and its region inside
    the film's black bars, if it has them. A shot that fades in over another begins in the middle, and one that follows a plain
    picture, such as black, with the first that is not."""
    return _shots(str(path), start, end, Path(path).stat().st_mtime_ns, cancel)


def cuts(path, start, end, cancel=None) -> list[float]:
    """When a new shot begins between two moments of a video. A part of what was searched before needs no other look."""
    kept = next((times for a, b, times in read_json(_store(path), []) if a <= start + .01 and end <= b + .01), None)
    return [t for t in kept or [t for t, _ in shots(path, start, end, cancel)] if start < t < end]


def _store(path):
    path = Path(path).resolve()
    stat = path.stat()
    return cache_dir() / "cuts" / (hashlib.sha1(f"1|{path}|{stat.st_size}|{stat.st_mtime_ns}".encode()).hexdigest()[:16] + ".json")


@lru_cache(maxsize=16)
def _shots(path, start, end, stamp, cancel):
    info = probe(path, cancel=cancel)
    rate = Fraction(info["fps"] or 30).limit_denominator(1001)
    args, clock = sampled_pictures(path, start, end - start, rate, info)
    looks = {"small": "32:18", "rows": "32:240:flags=area,scale=1:240", "columns": "320:18:flags=area,scale=320:1"}
    with tempfile.TemporaryDirectory() as folder:
        r = capture([ffmpeg(), "-v", "error", "-nostdin", "-y", *args, "-filter_complex",
                     f"[0:v:0]{clock}{sdr(info['hdr'])},format=gray,split=3[a][b][c];"
                     + ";".join(f"[{pad}]scale={size}:flags=area[{name}]" for pad, (name, size) in zip("abc", looks.items())),
                     *(part for name in looks for part in ("-map", f"[{name}]", "-f", "rawvideo", f"{folder}/{name}"))], cancel=cancel)
        if r.returncode:
            raise RuntimeError(f"framx could not look for shots in {Path(path).name}: {r.stderr.decode(errors='replace')[-300:]}")
        small, rows, columns = (np.fromfile(f"{folder}/{name}", np.uint8).reshape(-1, n) for name, n in zip(looks, (32 * 18, 240, 320)))
    starts, black = [0, *_cuts(small, rate)], small.max(axis=1, initial=0) <= DARK
    for k in (*_ends(small, rate, starts), *_mixes(small, rate)):
        if all(abs(k - other) > .5 * rate for other in starts):
            starts.append(k)
    edges = [*sorted(starts), len(small)]  # black goes with the picture before it, or with the first one
    starts = [0] + [k for k, end in zip(edges[1:], edges[2:]) if len(small) - k >= .1 * rate and not black[:k].all() and not black[k:end].all()]
    parts = list(zip(starts, [*starts[1:], len(small)]))
    (high, free), (wide, clear) = _bars(rows, columns, parts), _bars(columns, rows, parts)
    regions = {(True, False): [0, high, 1, round(1 - 2 * high, 6)], (False, True): [wide, 0, round(1 - 2 * wide, 6), 1]}
    times = [start] + [opening(path, at := start + float(k / rate), rate) or at for k in starts[1:]]
    kept = read_json(_store(path), [])
    if not any([start, end] == span for *span, _ in kept):
        write_json(_store(path), [*kept, [start, end, times]], compact=True)
    return [(t, regions.get(empty)) for t, empty in zip(times, zip(free, clear))]


def _unlike(some, others):
    """How little pictures, as rows of grey values, look like others: 0 for the same one, brighter or darker, and 1 for any other."""
    some, others = (rows - rows.mean(axis=1, keepdims=True) for rows in (some.astype(np.float32), others.astype(np.float32)))
    return 1 - _dot(some, others) / (np.sqrt(_dot(some, some) * _dot(others, others)) + 1e-3)


def _dot(some, others):
    return np.einsum("ij,ij->i", some, others)


def _cuts(small, rate) -> list[int]:
    """The first picture after each cut. It is unlike the last one. It also changes more than the pictures around it did or, in the
    dark, is far less like the last one than those are on the calmer side of the cut. A flash or a light keeps the likeness, and a
    fast move goes on."""
    unlike, change = np.zeros((2, len(small)))
    for k in range(1, len(small), 4096):
        some = small[k-1:k+4096]
        change[k:k+4096] = np.abs(np.diff(some.astype(np.float32), axis=0)).mean(axis=1) / 255
        unlike[k:k+4096] = _unlike(some[1:], some[:-1])

    def beside(values):  # the most in the two pictures before and in the two after
        wide = np.pad(values, 2)
        return np.maximum(wide[:-4], wide[1:-3]), np.maximum(wide[3:-1], wide[4:])
    sudden, apart = change - np.maximum(*beside(change)), unlike - np.minimum(*beside(unlike))
    found = []
    for k in np.flatnonzero((unlike > .1) & ((sudden > .04) | (apart > .4) & (change > .02))).tolist():
        if k - (found or [0])[-1] >= .13 * rate:
            found.append(k)
        elif found:  # a blended or doubled picture beside the cut
            found[-1] = max(found[-1], k, key=lambda j: change[j])
    return found


def _ends(small, rate, cuts) -> list[int]:
    """The first picture after each fade to a plain one, such as black, that another shot follows."""
    detail, found = small.std(axis=1), []
    for a, b in np.flatnonzero(np.diff(np.r_[False, detail < 3, False].astype(int))).reshape(-1, 2).tolist():
        if 0 < a and b < len(small) and not any(a - 2 <= k <= b + 2 for k in cuts):
            before, after = (k + int(detail[k:k+round(rate)].argmax()) for k in (max(0, a - round(rate)), b))
            if min(detail[before], detail[after]) > 8 and _unlike(small[before][None], small[after][None])[0] > .3:
                found.append(b)
    return found


def _mixes(small, rate) -> list[int]:
    """The middle of each dissolve: a picture that two unlike ones, some time before and after it, mix to. A camera that moves makes
    no such picture, and a title that fades in leaves most of the picture as it was."""
    far, least = np.zeros(len(small)), 9 * small.shape[1]
    for half in (.25, .5, .8):  # s
        d = max(2, round(half * rate))
        for k in range(d, len(small) - d, 4096):
            some = small[k-d:k+d+4096].astype(np.float32)
            most = (np.abs(some[2*d:] - some[:-2*d]) > 8).mean(axis=1) > .45
            some -= some.mean(axis=1, keepdims=True)
            a, m, b = some[:-2*d], some[d:-d], some[2*d:]
            aa, bb, ab, am, bm, mm = _dot(a, a), _dot(b, b), _dot(a, b), _dot(a, m), _dot(b, m), _dot(m, m)
            p, q = (np.clip(side / (aa * bb - ab * ab + 1), 0, 1) for side in (am * bb - bm * ab, bm * aa - am * ab))
            rest, moved = m - p[:, None] * a - q[:, None] * b, np.minimum(aa - 2 * am, bb - 2 * bm) + mm
            apart = 1 - ab / (np.sqrt(aa * bb) + 1)
            alike = _dot(rest, rest) < np.minimum(.2, apart / 2) * moved
            mixed = most & (np.minimum(aa, bb) > least) & (moved > 4 * least) & (apart > .3) & alike & (np.minimum(p, q) > .25)
            far[k:k+len(p)] = np.maximum(far[k:k+len(p)], mixed * moved)
    found = []
    for k in np.argsort(-far)[:np.count_nonzero(far)].tolist():  # the middle is the furthest from both
        if all(abs(k - other) > rate for other in found):
            found.append(k)
    return found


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


def split(tl, cancel=None) -> list[int]:
    """Give each shot of a film a clip of its own, without black bars, in a timeline that plays the film. In one clip a single title
    or wide view keeps all of the film small, and a crop slides on after each cut. Returns for each clip the number of shots that its
    film has, and 0 where the text in the picture does not count: a clip that stays as it is, or a short piece of a longer take."""
    now, video, counts = timeline.normalize({**tl, "fit": "crop"}), [], []
    (w, h), rate = now["size"], float(timeline.rate(now))

    def look(pair):
        clip, c = pair
        width, height = auto_frame.picture_size(c, cancel) if c["kind"] == "clip" else (0, 0)
        if set(clip) - PLAIN or w * height > .98 * h * width:
            return [clip], 0
        found, step = shots(c["source"], c["in"], c["out"], cancel), c["speed"] / rate
        starts = (math.floor((t - c["in"]) / step + .5) for t, _ in found[1:])  # the frame that first shows it
        edges = [c["in"], *(round(c["in"] + k * step, 6) for k in starts), c["out"]]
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
