"""Keeping the subject in frame when a wide picture is cropped to a tall one.

Apple Vision finds people, faces and what draws the eye in a few frames a second of the clip, on this Mac.
The crop window then follows like a camera operator would: it holds still while the subject stays inside
its middle, moves at a limited speed when the subject leaves it, and never jumps inside a shot."""
from bisect import bisect_left, bisect_right
import hashlib
import json
import tempfile
from pathlib import Path

import numpy as np

from .edit import cache_dir
from .media import added, capture, compile_swift, ffmpeg, probe, sampled_pictures, sdr
from .storage import write_json

FPS = 4          # frames looked at per second
HOLD = 0.2       # the subject may drift this share of the window's width from its centre before the window moves
SPEED = 1.5      # the window moves at most this many of its own widths per second: fast enough for sport
SLACK = 0.05     # s. A clip may run past its saved path by this much, where the window holds still


def tool(cancel=None) -> str:
    """The Apple Vision helper, compiled from look.swift on first use."""
    return compile_swift("look.swift", "look", 'focus "follow"', cancel=cancel)


def own(c: dict) -> tuple | None:
    """A timeline clip's own filters with the speed and direction they run at, as subjects takes them; None without."""
    return (c["filters"], c["speed"], c["reverse"]) if c.get("filters") else None


def moves(c: dict) -> bool:
    """Whether a timeline clip is drawn through a crop that follows its subject."""
    return c["kind"] == "clip" and c["fit"] == "crop" and c["focus"] == "follow"


def seen_in(c: dict, size) -> dict:
    """What a path was found in: the footage, the filters that change its picture, and the frame it was found for."""
    st = Path(c["source"]).stat()
    return {"footage": [st.st_size, st.st_mtime_ns], "own": json.loads(json.dumps(own(c))), "size": list(size)}


def known(paths: list, c: dict, size) -> dict | None:
    """The path that an edit keeps for a clip, so a new title or a trim leaves its framing alone. It holds for the stretch
    it was found in and any part of it, in a frame of the same shape."""
    mine, shape = seen_in(c, size), size[0] / size[1]

    def holds(path):
        early, late = c["in"] - path["in"], path["out"] - c["out"]
        return (path["footage"] == mine["footage"] and path["own"] == mine["own"]
                and abs(path["size"][0] / path["size"][1] - shape) < .005 * shape
                and min(early, late) >= -SLACK and (not mine["own"] or max(early, late) <= SLACK))  # filters can count time
    return min(filter(holds, paths), key=lambda path: path["out"] - path["in"], default=None)


def subjects(video, start: float, end: float, every: float | None = None, region: tuple | None = None,
             own: tuple | None = None, cancel=None) -> list[dict]:
    """What Vision sees in video[start:end], FPS frames a second (or one every `every` seconds), cached per
    file and span. With `region` (x, y, width, height as shares of the picture), only that part is looked at, and
    the boxes are shares of it. With `own`, a clip's (filters, speed, reverse), its filters run on each frame first, as
    render runs them, with t the clip's own time: Vision sees the picture they make, and a crop in them is its edges."""
    rate = 1 / every if every else FPS
    p = Path(video).expanduser().resolve()
    st = p.stat()
    part = ("|" + ",".join(f"{v:.4f}" for v in region) if region else "") \
        + (f"|{json.dumps(own)}" if own else "")  # the whole picture keeps its earlier key
    key = hashlib.sha1(f"{p}|{st.st_size}|{st.st_mtime_ns}|{start:.3f}|{end:.3f}|{rate:g}|3{part}".encode()).hexdigest()[:16]
    mine = ""
    if own:  # the clip's time at each frame for its filters, then frame numbers again, in order, for what follows
        filters, speed, reverse = own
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
        args, sample = sampled_pictures(p, start, max(0.3, end - start), f"{rate:g}", info)
        r = capture([ffmpeg(), "-v", "error", *args, "-vf", sample + "," + mine
                            + ("crop=iw*{2}:ih*{3}:iw*{0}:ih*{1},".format(*region) if region else "")
                            + f"scale=480:-2{sdr(info['hdr'])}", "-q:v", "4", f"{tmp}/f%05d.jpg"],
                           cancel=cancel, text=True)
        if r.returncode:
            raise RuntimeError(f"ffmpeg could not read frames for subject tracking: {r.stderr[-300:]}")
        paths = sorted(str(f) for f in Path(tmp).glob("f*.jpg"))
        r2 = capture([tool(cancel)], input="\n".join(paths), cancel=cancel, text=True)
        if r2.returncode:
            detail = (r2.stderr or r2.stdout or "").strip()[-300:] or f"exit {r2.returncode}"
            raise RuntimeError(f"Apple Vision subject helper failed (exit {r2.returncode}): {detail}")
        out = r2.stdout.splitlines()
    rows = [json.loads(line) for line in out]
    write_json(cache, rows, compact=True)
    return rows


def subject(row: dict) -> tuple[float, float] | None:
    """The span (left, right) the eye needs in one frame: the two largest people (two fighters, two
    speakers), else the faces, else what draws attention. Small figures at the edges (a crowd) are left out."""
    boxes = sorted((b for b in row.get("people", []) if b[4] >= 0.5), key=lambda b: -b[2] * b[3])
    boxes = [b for b in boxes[:2] if b[2] * b[3] >= 0.25 * boxes[0][2] * boxes[0][3]] if boxes else []
    boxes = boxes or [b + [0.6] for b in row.get("faces", [])]
    if not boxes:
        sal = [b for b in row.get("salient", []) if b[2] < 0.9]  # a box over the whole picture says nothing
        boxes = [max(sal, key=lambda b: b[2] * b[3])] if sal else []
    if not boxes:
        return None
    return min(b[0] for b in boxes), max(b[0] + b[2] for b in boxes)


def target(row: dict, last: float | None) -> tuple[float, float] | None:
    """Where the eye should be in one frame, as (x, weight): the middle of the subject's span."""
    span = subject(row)
    if span:
        return (span[0] + span[1]) / 2, 1.0
    return None


def width(video, start: float, end: float, window: float, most: float, own: tuple | None = None) -> float:
    """How wide the crop window should be over video[start:end], as a share of the picture's width: the
    native window, widened (up to `most`) when the subject's span, with a margin, is wider most of the time,
    so two fighters or a skater with his board stay whole. A wider window shows the picture smaller. `own`: the
    clip's filters, speed and direction (subjects)."""
    spans = [sp[1] - sp[0] for sp in (subject(r) for r in subjects(video, start, end, own=own)) if sp]
    if not spans:
        return window
    need = float(np.percentile(spans, 80)) * 1.15 + 0.04
    return round(min(most, max(window, need)), 3)


def path(video, start: float, end: float, cuts: list[float] = (), window: float = 0.5,
         own: tuple | None = None) -> list[tuple[float, float]]:
    """(seconds from `start`, x from 0 to 1) keyframes for the centre of the crop window over video[start:end].
    `cuts` are shot changes inside the span (seconds of the video): the window may jump there. `window` is the
    crop window's width as a share of the picture's: how near the edge the subject may drift and how fast the
    window may move both scale with it. `own`: the clip's filters, speed and direction (subjects)."""
    hold, speed = HOLD * window, SPEED * window
    rows = subjects(video, start, end, own=own)
    n = len(rows)
    if not n:
        return [(0.0, 0.5)]
    edges = sorted({0, n} | {min(n, max(0, round((c - start) * FPS))) for c in cuts if start < c < end})
    keys = []
    for a, b in zip(edges[:-1], edges[1:]):  # one shot at a time
        if b <= a:
            continue
        seen, last = [], None
        for row in rows[a:b]:
            t = target(row, last)
            last = t[0] if t else last
            seen.append(t[0] if t else np.nan)
        xs = np.array(seen)
        if np.isnan(xs).all():
            xs[:] = 0.5
        idx = np.arange(len(xs))
        xs = np.interp(idx, idx[~np.isnan(xs)], xs[~np.isnan(xs)])
        if len(xs) >= 5:  # a median over 1.25 s drops single wrong detections
            pad = np.pad(xs, 2, mode="edge")
            xs = np.median(np.lib.stride_tricks.sliding_window_view(pad, 5), axis=1)
        cam, out = float(np.median(xs[:max(1, FPS)])), []  # start on the subject, not on the first frame's guess
        for x in xs:
            if abs(x - cam) > hold:
                goal = x - np.sign(x - cam) * hold * 0.5
                cam += float(np.clip(goal - cam, -speed / FPS, speed / FPS))
            out.append(cam)
        out = np.convolve(np.pad(out, 2, mode="edge"), np.ones(5) / 5, "valid") if len(out) >= 5 else np.array(out)
        keys += [((a + k) / FPS, float(v)) for k, v in enumerate(out)]
        keys.append(((b - 0.001 * FPS) / FPS, float(out[-1])))  # hold to the shot's last frame, then jump
    return simplify(keys)


def misses(video, start: float, end: float, keys: list[tuple[float, float]], window: float,
           own: tuple | None = None) -> float:
    """The share of the looked-at frames of video[start:end] where the crop window, moving along `keys`, leaves
    part of the subject outside it by more than a twentieth of its width: action faster or wider than a
    tall frame can follow. `own`: the clip's filters, speed and direction (subjects)."""
    rows = subjects(video, start, end, own=own)
    if not rows or not keys:
        return 0.0
    ts, xs = np.array([k[0] for k in keys]), np.array([k[1] for k in keys])
    out = seen = 0
    for k, row in enumerate(rows):
        span = subject(row)
        if not span:
            continue
        seen += 1
        cam = float(np.clip(np.interp(k / FPS, ts, xs), window / 2, 1 - window / 2))
        slack = window * 0.05
        out += span[0] < cam - window / 2 - slack or span[1] > cam + window / 2 + slack
    return out / seen if seen else 0.0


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
