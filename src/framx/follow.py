"""Filling a narrower frame with a wide picture: where the crop window's centre sits over time, and how wide it is.

Apple Vision finds people, faces and what draws the eye in a few frames a second of the clip, on this Mac.
The window fills the frame around the one or two people a shot is about, or around what draws the eye in a crowd or a
view. It widens only when it would cut those people, a title or a caption. A slide or a screen recording stays whole.
So does the name on a product, when a window that holds still can stand to the side for it and show as much of the product.
It moves like a camera operator would: it holds still while the subject stays inside its middle, moves at a limited
speed when the subject leaves it, and never jumps inside a shot."""
from bisect import bisect_left, bisect_right
import hashlib
import json
import tempfile
from itertools import zip_longest
from pathlib import Path

import numpy as np

from . import recut, stabilize
from .edit import cache_dir
from .media import added, ask, capture, compile_swift, ffmpeg, probe, sampled_pictures, sdr
from .storage import write_json

FPS = 4          # frames looked at per second
HOLD = 0.2       # people may drift this share of the window's width from its centre before the window moves
LOOSE = 0.5      # and what draws the eye in a crowd or a view this much
WHOLE = 0.9      # of the picture's width: something wider that draws the eye says nothing about where to look
AIR = 0.015      # of the picture's width, on both sides of a name that a crop makes room for
KEPT = 0.9       # the share of what it showed of the product that it still shows then
MISS = 0.15      # the window widens when it cuts what has to stay whole in more of the looked-at frames than this,
TITLE = 2        # or a title or a caption for this many seconds in a row
WIDER = 1.18     # a window that widens does so by this much at least: thin bars look like a mistake
SPEED = 1.5      # the window moves at most this many of its own widths per second: fast enough for sport
SLACK = 0.05     # s. A clip may run past its saved path by this much, where the window holds still
JUMP = 0.001     # s. How long before the next shot a path holds the place it has in this one


def tool(cancel=None) -> str:
    """The Apple Vision helper, compiled from look.swift on first use."""
    return compile_swift("look.swift", "look", 'focus "follow"', cancel=cancel)


def own(c: dict) -> tuple | None:
    """A timeline clip's own filters with the speed and direction they run at, and the stretch it is steadied over if it
    is, as subjects takes them; None without either."""
    steady = (tuple(c["stabilize"]),) if c.get("stabilize") else ()
    return (c["filters"], c.get("speed", 1), c.get("reverse", False), *steady) if c.get("filters") or steady else None


def moves(c: dict) -> bool:
    """Whether a timeline clip is drawn through a crop that follows its subject, or a held frame through that of its shot."""
    return c["kind"] in ("clip", "freeze") and c["fit"] == "crop" and c["focus"] == "follow"


def stretch(c: dict) -> tuple[float, float]:
    """The part of its file that a clip or a held frame shows, in seconds."""
    return (c["at"], c["at"]) if c["kind"] == "freeze" else (c["in"], c["out"])


def seen_in(c: dict, size) -> dict:
    """What a path was found in: the footage, the filters that change its picture, and the frame it was found for."""
    st = Path(c["source"]).stat()
    return {"footage": [st.st_size, st.st_mtime_ns], "own": json.loads(json.dumps(own(c))), "size": list(size)}


def known(paths: list, c: dict, size, what="keys") -> dict | None:
    """The path that an edit keeps for a clip, so a new title or a trim leaves its framing alone. It holds for the stretch
    it was found in and any part of it, in a frame of the same shape, and for a frame held there. Of a shot that stays "whole",
    an edit keeps how it stands in the frame."""
    mine, shape, still, (first, last) = seen_in(c, size), size[0] / size[1], c["kind"] == "freeze", stretch(c)
    timed = not still and not recut.steady(c["filters"])  # filters can count time

    def seen(own):  # its filters, with the stretch that a clip is steadied over
        return own if timed else [(own or [None])[0], *(() if still else (own or ())[3:])]

    def holds(path):
        early, late = first - path["in"], path["out"] - last
        return (what in path and path["footage"] == mine["footage"] and seen(path["own"]) == seen(mine["own"])
                and abs(path["size"][0] / path["size"][1] - shape) < .005 * shape
                and min(early, late) >= -SLACK and not (timed and max(early, late) > SLACK))
    return min(filter(holds, paths), key=lambda path: path["out"] - path["in"], default=None)


def text_in(paths: list, c: dict) -> list | None:
    """The text in a film that a crop of this clip leaves whole, as its edit keeps it: (from, to, left, right) in seconds of the
    file and shares of its picture (film.texts). None where nobody has looked for it."""
    footage = seen_in(c, ())["footage"]
    found = [path["text"] for path in paths if path.get("text") is not None and path["footage"] == footage
             and min(path["out"], c["out"]) - max(path["in"], c["in"]) > SLACK]
    return list({tuple(line): line for text in found for line in text}.values()) if found else None  # two passages can share a line


def hold(rows: list[dict], text, native: float) -> list[dict]:
    """The looks at a clip with lines of text that have to stay whole, each (from, to, left, right) in seconds from the first look
    and shares of the picture. What draws the eye stays in view beside them."""
    out = []
    for k, row in enumerate(rows):
        spans = [(left - .01, right + .01) for start, end, left, right in text if start <= k / FPS <= end]
        if spans and (seen := subject({**row, "text": []})) and not seen[1]:
            spans.append((seen[0] - native / 4, seen[0] + native / 4))
        if spans and row.get("text"):
            spans.append(row["text"])
        out.append({**row, "text": [max(0, min(a for a, _ in spans)), min(1, max(b for _, b in spans))]} if spans else row)
    return out


def halved(line, keys, window: float) -> bool:
    """Whether a crop cuts a line of text in two for half a second: (from, to, left, right), as hold takes them."""
    start, end, left, right = line
    cams = np.clip(np.interp(np.arange(start, end, .25), *zip(*keys)), window / 2, 1 - window / 2)
    lost = (np.maximum(0, cams - window / 2 - left) + np.maximum(0, right - cams - window / 2)) / (right - left)
    return np.count_nonzero((lost > .02) & (lost < .98)) >= 2


def subjects(video, start: float, end: float, every: float | None = None, region: tuple | None = None,
             own: tuple | None = None, cancel=None) -> list[dict]:
    """What Vision sees in video[start:end], cached per file and span: FPS frames a second, with what a crop has to leave
    whole, or people, faces and what draws the eye in one frame every `every` seconds. With `region` (x, y, width,
    height as shares of the picture), only that part is looked at, and the boxes are shares of it. With `own` (from the
    function of that name), the clip is steadied and its filters run on each frame first, as render runs them, with t the
    clip's own time: Vision sees the picture they make, and a crop in them is its edges."""
    rate = 1 / every if every else FPS
    p = Path(video).expanduser().resolve()
    st = p.stat()
    filters, speed, reverse, *stretch = own or (None, 1, False)
    part = ("|" + ",".join(f"{v:.4f}" for v in region) if region else "") \
        + (f"|{json.dumps(own)}" if own else "") \
        + (f"|{stabilize.VERSION}" if stretch else "")  # the whole picture keeps its earlier key
    key = hashlib.sha1(f"{p}|{st.st_size}|{st.st_mtime_ns}|{start:.3f}|{end:.3f}|{rate:g}|{3 if every else 6}{part}".encode()).hexdigest()[:16]
    mine = ""
    if filters:  # the clip's time at each frame for its filters, then frame numbers again, in order, for what follows
        clock = f"({end - start:.3f}-(PTS-STARTPTS)*TB)/{speed:g}/TB" if reverse else f"(PTS-STARTPTS)/{speed:g}"
        mine = f"setpts={clock},{filters},setpts=N/{rate:g}/TB,"
    cache = cache_dir() / "follow" / f"{key}.json"
    if cache.exists():
        try:
            return json.loads(cache.read_text())
        except (OSError, ValueError):
            pass
    with tempfile.TemporaryDirectory() as tmp:
        info = probe(p, cancel=cancel)
        steady = "", ""
        if stretch:
            clip = {**info, "kind": "clip", "source": str(p), "in": start, "stabilize": stretch[0]}
            if course := stabilize.course(clip, cancel):
                steady = stabilize.filters(clip, course, tmp)
        args, sample = sampled_pictures(p, start, max(0.3, end - start), f"{rate:g}", info, steady)
        r = capture([ffmpeg(), "-v", "error", *args, "-vf", sample + "," + mine
                            + ("crop=iw*{2}:ih*{3}:iw*{0}:ih*{1},".format(*region) if region else "")
                            + f"scale=480:-2{'' if steady[1] else sdr(info['hdr'])}", "-q:v", "4", f"{tmp}/f%05d.jpg"],
                           cancel=cancel, text=True, cwd=tmp)
        if r.returncode:
            raise RuntimeError(f"ffmpeg could not read frames for subject tracking: {r.stderr[-300:]}")
        paths = sorted(str(f) for f in Path(tmp).glob("f*.jpg"))
        out = ask([tool(cancel), *([] if every else ["--whole"])], paths, cancel)
    rows = [json.loads(line) for line in out]
    write_json(cache, rows, compact=True)
    return rows


def people(row: dict) -> list[tuple[float, float]]:
    """The part of each person a frame is about that has to stay in view, from left to right: most of the face where it
    shows, else the middle of the body. Small figures without a face and people less than half as wide as the largest
    are left out. A body is about three faces wide."""
    faces, found = list(row.get("faces", [])), []
    inside = lambda x, w, spare: (x + spare * w, x + w - spare * w)
    for x, y, w, h, sure in row.get("people", []):
        mine = [f for f in faces if x <= f[0] + f[2] / 2 <= x + w and y <= f[1] + f[3] / 2 <= y + h]
        if sure >= 0.5 and mine:
            face = max(mine, key=lambda f: f[2])
            faces.remove(face)
            found.append((w, inside(face[0], face[2], 0.1)))
        elif sure >= 0.5 and h >= 0.45:
            found.append((w, inside(x, w, 0.2)))
    found += [(3 * f[2], inside(f[0], f[2], 0.1)) for f in faces]
    most = max((size for size, _ in found), default=0)
    return [span for size, span in found if size >= most / 2]


def subject(row: dict) -> tuple[float, tuple[float, float] | None] | None:
    """Where the eye goes in one frame, and the span that has to stay in view: a title or a caption, and one person or
    two. In a crowd or a view nothing has to."""
    if row.get("screen"):
        return 0.5, (0.0, 1.0)
    who = people(row)
    spans = ([row["text"]] if row.get("text") else []) + (who if len(who) <= 2 else [])
    if spans:
        left, right = min(a for a, _ in spans), max(b for _, b in spans)
        return (left + right) / 2, (left, right)
    if who:
        return float(np.median([(left + right) / 2 for left, right in who])), None
    boxes = [b for b in row.get("salient", []) if b[2] < WHOLE]
    if not boxes:
        return None
    x, _, w, _ = max(boxes, key=lambda b: b[2] * b[3])
    return x + w / 2, None


def name(rows: list[dict]) -> tuple[float, ...] | None:
    """How far left and right the name on the thing that a shot is about, such as a product, gets while the shot lasts, then the sides
    of that thing. The name is the line of text there that is large the longest. None in a shot with people or a title, in a view that
    draws the eye everywhere, as its text is a sign or a score, and without such a line that stays and that the picture shows whole."""
    if any(look and look[1] for look in map(subject, rows)):
        return None
    drawn = [row["salient"] for row in rows if row.get("salient")]
    things = [max(boxes, key=lambda b: b[2] * b[3]) for looked in drawn if (boxes := [b for b in looked if b[2] < WHOLE])]
    if 3 * len(things) < len(drawn):
        return None
    left, top, right, bottom = np.median([(x, y, x + w, y + h) for x, y, w, h, *_ in things or [(0, 0, 1, 1)]], 0)
    lines = []
    for k, row in enumerate(rows):
        for x, y, w, h in row.get("names", ()):
            far = lambda line: max(abs(x + w / 2 - line[-1][1]), abs(y + h / 2 - line[-1][2])) / (k - line[-1][0])
            near = [line for line in lines if 0 < k - line[-1][0] <= FPS and far(line) <= 0.06 and 0.5 <= h / line[-1][4] <= 2]
            line = min(near, key=far) if near else []
            line.append((k, x + w / 2, y + h / 2, w, h))
            lines += [] if near else [line]
    for line in sorted(lines, key=lambda line: -sum(h for *_, h in line)):
        _, x, y, w, h = np.transpose(line)
        a, b, on = float(min(x - w / 2)), float(max(x + w / 2)), (left <= x) & (x <= right) & (top <= y) & (y <= bottom)
        if len(line) >= max(2, len(rows) / 4) and on.mean() >= 0.5 and 0.01 < a and b < 0.99:
            return a, b, float(left), float(right)


def beside(cam: float, found: tuple[float, ...], window: float) -> float:
    """Where a window that holds still at `cam` and cuts a name in two (`found` as name gives it) stands to leave it whole, with a little
    air beside it. It stays where that would cost part of the thing that has the name."""
    a, b, left, right = found
    cut = lambda x: max(0, x - window / 2 - a) + max(0, b - x - window / 2)
    shown = lambda x: min(x + window / 2, right) - max(x - window / 2, left)
    low, high = b + AIR - window / 2, a - AIR + window / 2
    there = min(max(cam, low), high) if low <= high else (a + b) / 2
    return there if 0 < cut(cam) < b - a and cut(there) <= AIR and shown(there) >= KEPT * shown(cam) else cam


def plan(rows: list[dict], native: float, cuts: list[float] = ()) -> tuple[list[tuple[float, float]], float, float]:
    """The crop window for a clip Vision looked at FPS times a second: (seconds, x from 0 to 1) keyframes of its centre,
    its width as a share of the picture's, and the share of the looks where it cuts what has to stay whole. `native` is
    the width that fills the frame. A wider window shows the picture smaller. The window jumps at `cuts`, in seconds."""
    if not rows:
        return [(0.0, 0.5)], native, 0.0
    n = len(rows)
    starts = {0: 0.0, **{k: t for t in sorted(cuts) if (k := int(t * FPS + .5)) < n}}  # of each shot, by the first look at it
    edges, seen = [*starts.items(), (n, n / FPS)], [subject(row) for row in rows]
    shots = list(zip(edges, edges[1:]))
    times = np.concatenate([np.maximum(np.arange(a, b) / FPS, start) for (a, start), (b, _) in shots])
    spans = [look[1][1] - look[1][0] for look in seen if look and look[1]]
    room = float(np.percentile(spans, 85)) + 0.04 if spans else 0.0
    titled, text = np.array([bool(row.get("text")) for row in rows]), [name(rows[a:b]) for (a, _), (b, _) in shots]
    window = native
    while True:
        keys = path(seen, shots, window, text=text)
        lost = misses(seen, times, keys, window)
        run = np.convolve(lost & titled, np.ones(TITLE * FPS), "same").max() >= TITLE * FPS
        if window == 1 or lost.mean() <= MISS and not run:
            return simplify(keys), window, float(lost.mean())
        window = min(1.0, max(room, window * WIDER))


def first_plan(rows: list[dict], native: float, cuts: list[float] = ()) -> tuple[list[tuple[float, float]], float, float]:
    """`plan` as framx had it up to 0.9.2. An edit saved then keeps no path, so this finds the one that it was drawn with."""
    n, seen, spans = len(rows), [], []
    for row in rows:  # the two largest people, else the faces, else what draws attention
        boxes = sorted((b for b in row.get("people", []) if b[4] >= .5), key=lambda b: -b[2] * b[3])[:2]
        boxes = [b for b in boxes if b[2] * b[3] >= .25 * boxes[0][2] * boxes[0][3]] or row.get("faces") \
            or sorted((b for b in row.get("salient", []) if b[2] < .9), key=lambda b: b[2] * b[3])[-1:]
        span = boxes and (min(b[0] for b in boxes), max(b[0] + b[2] for b in boxes))
        spans += [span] if span else []
        seen.append(((span[0] + span[1]) / 2, span) if span else None)
    if not spans:
        return [(0.0, .5)], native, 0.0
    edges = sorted({0, n} | {min(n, round(t * FPS)) for t in cuts})
    shots = [((a, a / FPS), (b, b / FPS)) for a, b in zip(edges, edges[1:])]
    first = round(min(1, native / .78, max(native, np.percentile([b - a for a, b in spans], 80) * 1.15 + .04)), 3)
    for window in [first, *(w for share in (.65, .5, native) if (w := min(1.0, native / share)) > first + .01)]:
        keys = simplify(path(seen, shots, window, early=True))
        cams = np.clip(np.interp(np.arange(n) / FPS, *zip(*keys)), window / 2, 1 - window / 2)
        lost = np.mean([look[1][0] < x - window * .55 or look[1][1] > x + window * .55 for look, x in zip(seen, cams) if look])
        if lost <= .15:
            break
    return keys, window, float(lost)


def path(seen: list, shots: list[tuple], window: float, early=False, text=()) -> list[tuple[float, float]]:
    """Keyframes for the centre of a crop window of this width, from what subject saw in each look of each shot. A shot is
    the number and the time of its first look and of the next one's. How far the subject may drift and how fast the window
    may move both scale with its width. With `early` it always starts where the subject is in the first second."""
    keys, step = [], SPEED * window / FPS
    for ((a, start), (b, end)), found in zip_longest(shots, text):
        xs = np.array([look[0] if look else np.nan for look in seen[a:b]])
        hold = window * np.array([HOLD if look and look[1] else LOOSE for look in seen[a:b]])
        if np.isnan(xs).all():
            xs[:] = 0.5
        idx = np.arange(len(xs))
        xs = np.interp(idx, idx[~np.isnan(xs)], xs[~np.isnan(xs)])
        if len(xs) >= 5:  # a median over 1.25 s drops single wrong detections
            xs = np.median(np.lib.stride_tricks.sliding_window_view(np.pad(xs, 2, mode="edge"), 5), axis=1)
        cam, out = float(np.median(xs)), []
        if early or (abs(xs - cam) > hold).any():  # it has to move: start on the subject, not on the first frame's guess
            cam = float(np.median(xs[:FPS]))
        for x, free in zip(xs, hold):
            if abs(x - cam) > free:
                cam += float(np.clip(x - np.sign(x - cam) * free * 0.5 - cam, -step, step))
            out.append(cam)
        if found and len(set(out)) == 1:
            out = [beside(cam, found, window)] * len(out)
        out = np.convolve(np.pad(out, 2, mode="edge"), np.ones(5) / 5, "valid") if len(out) >= 5 else np.array(out)
        keys.append((start, float(out[0])))
        keys += [((a + k) / FPS, float(v)) for k, v in enumerate(out) if (a + k) / FPS > start]
        keys.append((end - JUMP, float(out[-1])))  # hold to the shot's last frame, then jump
    return keys


def on_frames(keys: list[tuple[float, float]], c: dict, fps: float) -> list[tuple[float, float]]:
    """A path in the seconds of its clip, at the clip's speed and direction. A jump falls between two frames of the movie: the
    first one of a shot is the nearest to the shot's first picture. A held frame has one place, that of its shot there."""
    if c["kind"] == "freeze":
        at, shot = 0, c.get("crop_shot")
        if shot:
            into = (shot["out"] - c["at"] if shot["reverse"] else c["at"] - shot["in"]) / shot["speed"]
            at, keys = max(0, int(into * fps + .05)) / fps, on_frames(keys, shot, fps)
        return [(0.0, float(np.interp(at, *zip(*keys))))]
    times = [t / c["speed"] for t, _ in keys]
    for k in range(1, len(keys)):
        if keys[k][0] - keys[k-1][0] <= 1.5 * JUMP:
            edge = (int(times[k] * fps + .5) - .5) / fps
            while k >= 0 and times[k] > edge:
                times[k] = edge
                k -= 1
    path = [(t, x) for t, (_, x) in zip(times, keys)]
    return [((c["frames"] - 1) / fps - t, x) for t, x in reversed(path)] if c["reverse"] else path


def cut(look, left: float, right: float) -> str | None:
    """The side where a window from `left` to `right` cuts what has to stay in view. `look` is what subject saw."""
    if not look or not look[1]:
        return None
    return "left" if look[1][0] < left - 0.002 else "right" if look[1][1] > right + 0.002 else None


def misses(seen: list, times, keys: list[tuple[float, float]], window: float) -> np.ndarray:
    """The looks, taken at `times`, where the window, moving along `keys`, cuts what has to stay in view."""
    cams = np.clip(np.interp(times, *zip(*keys)), window / 2, 1 - window / 2)
    return np.array([cut(look, cam - window / 2, cam + window / 2) is not None for look, cam in zip(seen, cams)])


def part(keys, start: float, end: float) -> list[tuple[float, float]]:
    """The keyframes that decide a path from `start` to `end`, counted from `start`. The nearest one on each side stays, so
    the lines between them do too."""
    times = [t for t, _ in keys]
    return [(t - start, x) for t, x in keys[max(0, bisect_right(times, start) - 1):bisect_left(times, end) + 1]]


def simplify(keys: list[tuple[float, float]], tol=0.004) -> list[tuple[float, float]]:
    """Fewer keyframes that draw the same line, so the crop's expression stays short."""
    out = [keys[0]]
    for k in range(1, len(keys) - 1):
        (t0, x0), (t1, x1), (t2, x2) = out[-1], keys[k], keys[k + 1]
        on_line = x0 + (x2 - x0) * (t1 - t0) / (t2 - t0) if t2 > t0 else x0
        if abs(x1 - on_line) > tol or t1 - t0 > 4:
            out.append(keys[k])
    out.append(keys[-1])
    return out


def expr(keys: list[tuple[float, float]]) -> str:
    """The keyframes as an ffmpeg expression of t: straight lines between them."""
    if not keys:
        return "0.5000"
    clean = [keys[0]]
    for t, x in keys[1:]:
        if t < clean[-1][0]:
            continue
        if t == clean[-1][0]:
            # Keep the incoming value and final outgoing value for a step cut at t; collapse duplicates at t0 or 3+ repeats.
            if len(clean) == 1 or clean[-2][0] == t:
                clean[-1] = (t, x)
            else:
                clean.append((t, x))
        else:
            clean.append((t, x))
    terms = [f"{clean[0][1]:.4f}"]
    for (t0, x0), (t1, x1) in zip(clean[:-1], clean[1:]):
        if abs(x1 - x0) <= 1e-5:
            continue
        dt = t1 - t0
        if dt <= 0.0015:
            terms.append(f"{(x1 - x0):.4f}*gte(t,{t1:.3f})")
        else:
            terms.append(f"{(x1 - x0):.4f}*clip((t-{t0:.3f})/{dt:.3f},0,1)")
    return added(terms).replace("+-", "-")
