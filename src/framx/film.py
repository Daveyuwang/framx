"""A finished film in one file: its shots and how they follow the music, and for another shape the black bars around them and the
text that stands in them."""
import hashlib
import math
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from . import auto_frame, follow, screen_text, shot_changes, sound, stabilize, timeline
from .media import opening, probe
from .shot_changes import DARK
from .storage import cache_dir, read_json, write_json

NEAR = .07  # s between a cut and a beat it is made for: two frames
BESIDE = .3  # s between a cut in the footage and where an agent divides it there
NOTES = {"auto": "Each shot is framed on its own, and text in the picture stays whole. A logo without words can be cut off.",
         "crop": 'Each shot is framed on its own, and a crop can cut text in the picture. fit="auto" keeps it whole.'}
PLAIN = {"source", "in", "out", "speed", "reverse", "smooth", "mute", "mute_at", "gain", "look", "stabilize", "background", "region",
         "hide"}  # of a clip, as true of its parts
OVER = {"transition", "j_cut", "l_cut"}  # belong to a cut
_searched = {}  # of a file as it was at a time: the spans that this process searched, with their shots


def shots(path, start, end, cancel=None) -> list[tuple[float, list | None]]:
    """The shots between two moments of a film: when the first picture of each is due, in seconds of the file, and its region inside
    the film's black bars, if it has them. A shot that fades in over another begins in the middle, and one that follows a plain
    picture, such as black, with the first that is not. A part of what was searched before needs no other look."""
    spans = _searched.setdefault((str(path), Path(path).stat().st_mtime_ns), [])
    rows = next((rows for a, b, rows in spans if a <= start and end <= b), None)
    if rows is None:
        spans.append((start, end, rows := _shots(str(path), start, end, cancel)))
    return [(start, [region for t, region in rows if t <= start][-1]), *(row for row in rows if start < row[0] < end)]


def cuts(path, start, end, cancel=None) -> list[float]:
    """When a new shot begins between two moments of a video. A part of what was searched before needs no other look."""
    kept = next((times for a, b, times in read_json(_store(path), []) if a <= start + .01 and end <= b + .01), None)
    return [t for t in kept or [t for t, _ in shots(path, start, end, cancel)] if start < t < end]


def scenes(parts) -> list[list[dict]]:
    """Clips that play on from one another, apart where the footage itself cuts to another shot."""
    when = cuts(parts[0]["source"], min(c["in"] for c in parts), max(c["out"] for c in parts))
    out = [parts[:1]]
    for before, c in zip(parts, parts[1:]):
        at = before["in"] if before["reverse"] else before["out"]
        if any(abs(t - at) < BESIDE for t in when):
            out.append([])
        out[-1].append(c)
    return out


def rhythm(path, cuts, duration, cancel=None) -> dict | None:
    """How a film is cut to its music: the length of each shot in beats, and how many cuts are on a beat and at the start of a bar.
    None without music, with less than a cut every 12 seconds, and where so many cuts could be on a beat by chance."""
    music = sound.music(path, cancel=cancel) if len(cuts) >= max(4, duration / 12) else {"tempo": None}
    if not music["tempo"]:
        return None
    beats, gap = np.array(music["beats"]), 60 / music["tempo"]
    beats = np.r_[beats[0] - gap * np.arange(math.ceil(beats[0] / gap), 0, -1), beats,
                  beats[-1] + gap * np.arange(1, 1 + max(0, math.ceil((duration - beats[-1]) / gap)))]
    on_beat, on_bar = (sum(abs(marks - t).min(initial=1) <= NEAR for t in cuts) for marks in (beats, np.array(music["bars"])))
    n, chance = len(cuts), min(1, 2 * NEAR / gap)
    if on_beat < .7 * n or sum(math.comb(n, k) * chance ** k * (1 - chance) ** (n - k) for k in range(on_beat, n + 1)) > .01:
        return None
    nearest = [int(abs(beats - t).argmin()) for t in (0, *cuts, duration)]
    return {"tempo": music["tempo"], "bar": music["meter"], "cuts": n, "on_beat": int(on_beat), "on_bar": int(on_bar),
            "shot_beats": [b - a for a, b in zip(nearest, nearest[1:])]}


def rhythm_text(r: dict) -> str:
    """What an agent needs to cut other footage to other music in the same way."""
    share = "All" if r["on_beat"] == r["cuts"] else f"{r['on_beat']} of the"
    # which beat starts a bar is an estimate, and one that puts few cuts there is probably wrong
    bars = f", {r['on_bar']} at the start of a bar of {r['bar']}" if 2 * r["on_bar"] >= r["cuts"] else ""
    return (f"Cut to music at {r['tempo']:g} BPM. {share} {r['cuts']} cuts fall on a beat{bars}. "
            f"Shots last {' '.join(map(str, r['shot_beats'][:60]))}{' …' if len(r['shot_beats']) > 60 else ''} beats.")


def _store(path):
    path = Path(path).resolve()
    stat = path.stat()
    return cache_dir() / "cuts" / (hashlib.sha1(f"2|{path}|{stat.st_size}|{stat.st_mtime_ns}".encode()).hexdigest()[:16] + ".json")


def _shots(path, start, end, cancel):
    rate, (small, rows, columns) = shot_changes.read(path, start, end, [
        shot_changes.SMALL, ("scale=32:240:flags=area,scale=1:240:flags=area", 240), ("scale=320:18:flags=area,scale=320:1:flags=area", 320)], cancel)
    firsts, _ = shot_changes.starts(small, rate)
    edges, black = [*firsts, len(small)], small.max(axis=1, initial=0) <= DARK  # black goes with the picture before it, or with the first one
    starts = [0] + [k for k, end in zip(edges[1:], edges[2:]) if not black[:k].all() and not black[k:end].all()]
    parts = list(zip(starts, [*starts[1:], len(small)]))
    (high, free), (wide, clear) = _bars(rows, columns, parts), _bars(columns, rows, parts)
    regions = {(True, False): [0, high, 1, round(1 - 2 * high, 6)], (False, True): [wide, 0, round(1 - 2 * wide, 6), 1]}
    times = [start] + [opening(path, at := start + float(k / rate), rate) or at for k in starts[1:]]
    kept = read_json(_store(path), [])
    if not any([start, end] == span for *span, _ in kept):
        write_json(_store(path), [*kept, [start, end, times]], compact=True)
    return [(t, regions.get(empty)) for t, empty in zip(times, zip(free, clear))]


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
    or wide view keeps all of the film small, and a crop slides on after each cut. A recorded screen stays one clip, so that its
    slides keep one place and size. Returns for each clip the number of shots that its film has, and 0 where the text in the picture
    does not count: a clip that stays as it is, a short piece of a longer take, a single take among others, or one held by hand."""
    now, video, counts = timeline.normalize({**tl, "fit": "crop"}), [], []
    (w, h), rate, clips = now["size"], float(timeline.rate(now)), now["video"]
    alone = len({c["source"] for c in clips if c["kind"] == "clip"}) == 1
    # a transition and sound that goes on over a cut need longer clips on both sides, in frames
    over = [max((c["transition"] or {}).get("frames", 0), rate * max(c.get("j_cut") or 0, before.get("l_cut") or 0))
            for before, c in zip([{}, *clips], clips)]

    def look(row):
        clip, c, lead, tail = row
        width, height = auto_frame.picture_size(c, cancel) if c["kind"] == "clip" else (0, 0)
        if tl.get("snap") or set(clip) - PLAIN - OVER or w * height > .98 * h * width:  # a new cut would move to the beat
            return [clip], 0
        step = c["speed"] / rate
        found = [(math.floor((t - c["in"]) / step + .5), region) for t, region in shots(c["source"], c["in"], c["out"], cancel)]
        if c["reverse"]:  # its parts then play in the other order
            lead, tail = tail, lead
        found[1:] = [(k, region) for k, region in found[1:] if lead < k < c["frames"] - tail]  # k is the frame that first shows it
        edges = [c["in"], *(round(c["in"] + k * step, 6) for k, _ in found[1:]), c["out"]]
        spans = list(zip(edges, edges[1:]))
        if spans[1:] and _screen(c["source"], spans[::1 + len(spans) // 12], cancel):
            return [clip], 0
        parts = [{**({"region": region} if region else {}), **clip, "in": a, "out": b} for (_, region), (a, b) in zip(found, spans)]
        parts = parts[::-1] if c["reverse"] else parts
        for part in parts[1:]:
            part.pop("transition", None)
            part.pop("j_cut", None)
        for part in parts[:-1]:
            part.pop("l_cut", None)
        most = alone and not c.get("stabilize") and 2 * (c["out"] - c["in"]) > probe(c["source"], cancel=cancel)["duration"]
        return parts, len(parts) if parts[1:] or most else 0
    with ThreadPoolExecutor(3) as pool:
        for parts, count in pool.map(look, zip(tl["video"], clips, over, [*over[1:], 0])):
            video += parts
            counts += [count] * len(parts)
    tl["video"] = video
    return counts


def _screen(path, spans, cancel) -> bool:
    """Whether most of what these parts of a video show is a screen."""
    try:
        looks = [bool(look.get("screen")) for start, end in spans for look in follow.subjects(path, start, end, cancel=cancel)]
    except (OSError, RuntimeError):
        return False  # without Apple's compiler every shot stays whole
    return 2 * sum(looks) > len(looks)


def texts(rows, cancel=None) -> list[dict]:
    """The text in the shots of a film, for a crop to leave whole in every size (follow.text_in). `rows` are clips with the number of
    shots that their film has. In a single shot, text that is there all the time counts only in a corner, where a logo stands.
    Elsewhere it belongs to the place. A steadied shot has it where its picture was moved to."""
    found = screen_text.seen([(c["source"], c["in"], c["out"], screen_text.WHOLE) for c, _ in rows], cancel)
    courses = [stabilize.course(c, cancel) if c.get("stabilize") else None for c, _ in rows]

    def sides(course, box, start, end):
        left, _, right, _ = stabilize.carried(course, box, start, end) if course else box
        return round(max(0, left), 4), round(min(1, right), 4)
    return [{"footage": follow.seen_in(c, ())["footage"], "in": c["in"], "out": c["out"], "text": [
        [round(max(start, c["in"]), 3), round(min(end, c["out"]), 3), *sides(course, (x0, y0, x1, y1), start, end)]
        for start, end, (x0, y0, x1, y1), first, last, _ in lines
        if first < c["out"] - .01 and last > c["in"] - .01  # and not just in the shot before or after
        and (count > 1 or start > c["in"] + .6 or end < c["out"] - .6 or (x0 < .15 or x1 > .85) and (y1 < .2 or y0 > .8))]}
        for (c, count), (lines, _), course in zip(rows, found, courses)]
