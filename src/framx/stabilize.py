"""Steadying handheld footage, in two passes over a clip's source frames. The first follows corners of the picture from
frame to frame, which gives the path the camera took, and keeps it in the cache. The second draws every frame moved
from that path onto a smoother one, enlarged just enough that no edge shows.

Both passes work on the source's own frames, ahead of the clip's speed, direction and frame rate, so each frame gets
the correction measured on it however often the output repeats or skips it. A picture that smooth slow motion draws
between two frames gets as much of the correction of each as it shows of them."""
import hashlib
import math
import os
import subprocess
import tempfile
import threading
from fractions import Fraction
from itertools import pairwise
from pathlib import Path
from typing import NamedTuple

import cv2
import numpy as np

from . import sequence
from .storage import cache_dir
from .media import check_cancel, ffmpeg, picture_input, probe, sdr

VERSION = 1
SIDE = 640         # pixels along the longer side of the frames that corners are followed in
CORNERS = 200      # followed from each frame to the next
SMOOTH = 0.5       # seconds of output: sigma of the Gaussian that smooths the path. Shake goes, a pan stays
STILL = 0.25 / 960  # share of the longer side: a clip that never needs to move farther than this is left alone
END = 0.3          # share of that sigma over which a line is fitted to the path to place its two ends
# Share of a frame's corners that follow one move. Under NEW the frame starts another shot. Under SURE its move is read
# from the frames around it.
NEW, SURE = 0.1, 0.2
TURN = math.radians(4)  # the most a frame is turned
ZOOMS = (.02, .03, .04, .05, .06, .08, .1, .12, .15, .2)  # shares of the picture that may be lost to steady it ...
PRICE = 15.0       # ... each percent has to take 0.15 px (on a picture 960 wide) off the shake that is left


def _move(last: np.ndarray, new: np.ndarray, before: tuple | None) -> tuple[tuple, tuple | None]:
    """How the picture moved between two grey frames: right and down at its centre as shares of its longer side, its
    turn in radians, and the share of the corners that agree on it (nan without enough of them to tell). Then where the
    corners went and which agreed, which the next call takes as `before`."""
    side = max(new.shape)
    a = cv2.goodFeaturesToTrack(last, CORNERS, 0.01, max(2, side // 60))
    if a is None or len(a) < 8:
        return (0.0, 0.0, 0.0, math.nan), None
    look = {"winSize": (15, 15), "maxLevel": 4}
    b, there, _ = cv2.calcOpticalFlowPyrLK(last, new, a, None, **look)
    back, again, _ = cv2.calcOpticalFlowPyrLK(new, last, b, None, **look)
    kept = (there & again).ravel().astype(bool) & (np.abs(back - a).max(axis=(1, 2)) < 0.7)
    corners, near = len(a), side / 960
    a, b = a[kept, 0], b[kept, 0]

    def follow(some):
        """The shift and turn most of these corners follow, and which of all corners do."""
        m = cv2.estimateAffinePartial2D(a[some], b[some], method=cv2.RANSAC, ransacReprojThreshold=near,
                                        maxIters=2000, confidence=0.99)[0] if some.sum() >= 8 else None
        return m, np.zeros(len(a), bool) if m is None else np.linalg.norm(a @ m[:, :2].T + m[:, 2] - b, axis=1) < near

    m, agree = follow(np.ones(len(a), bool))
    if before is not None and len(a):
        # What is near and what is far move apart as the camera travels. Stay with the part of the picture followed so
        # far while it has half as many corners as the largest, or the path would jump from one to the other.
        away = np.linalg.norm(a[:, None] - before[0][None], axis=2)
        same, still = follow(before[1][away.argmin(axis=1)] & (away.min(axis=1) < side / 20))
        if same is not None and still.sum() >= agree.sum() / 2:
            m, agree = same, still
    if m is None:
        return (0.0, 0.0, 0.0, 0.0), None
    centre = np.array(new.shape[::-1]) / 2
    right, down = (m[:, :2] @ centre + m[:, 2] - centre) / side
    return (right, down, math.atan2(m[1, 0], m[0, 0]), agree.sum() / corners), (b, agree)


def _seek(args: list[str]) -> float:
    return float(args[1]) if args[0] == "-ss" else 0.0


def motion(c: dict, cancel=None) -> np.ndarray:
    """A row for each source frame in the stretch a clip is steadied over (timeline.steadied): the seconds of the
    source from which a time means this frame rather than the one before, how the picture moved into it (_move), and
    when it is due. Cached per file and stretch."""
    lo, hi, _ = c["stabilize"]
    if c["kind"] == "sequence":
        seq = c["sequence"]
        first, stop = sequence.boundary(seq, lo), sequence.boundary(seq, hi)
        info, what, zero = seq, f"{seq['identity']}|{first}|{stop}", float(first / Fraction(seq["fps"]))
        args, keep = sequence.inputs(seq, first, stop - first), ""
    else:
        st = Path(c["source"]).stat()
        info, what = probe(c["source"], cancel=cancel), f"{c['source']}|{st.st_size}|{st.st_mtime_ns}|{lo:.6f}|{hi:.6f}"
        args, _ = picture_input(c["source"], lo, info)
        zero = _seek(args)
        keep = f"trim=end={hi - zero:.6f},"
    cache = cache_dir() / "motion" / f"{hashlib.sha1(f'{what}|{VERSION}'.encode()).hexdigest()[:16]}.npy"
    try:
        return np.load(cache)
    except (OSError, ValueError, EOFError):
        pass
    w, h = (max(2, round(v * min(1, SIDE / max(info["width"], info["height"])))) for v in (info["width"], info["height"]))
    moves, last, before = [], None, None
    with tempfile.TemporaryDirectory() as tmp:
        stamps, errors = Path(tmp) / "stamps.txt", Path(tmp) / "errors.txt"
        with errors.open("wb") as log, subprocess.Popen(
                [ffmpeg(), "-v", "error", "-nostdin", *args, "-map", "0:v:0",
                 "-vf", f"{keep}scale={w}:{h}:flags=area,format=gray", "-fps_mode", "passthrough",
                 "-stats_enc_pre:v:0", str(stamps), "-stats_enc_pre_fmt:v:0", "{pts} {tb}", "-f", "rawvideo", "pipe:1"],
                stdout=subprocess.PIPE, stderr=log, start_new_session=True) as proc:
            try:
                while len(buf := proc.stdout.read(w * h)) == w * h:
                    check_cancel(cancel)
                    new = np.frombuffer(buf, np.uint8).reshape(h, w)
                    move, before = _move(last, new, before) if moves else ((0.0, 0.0, 0.0, 1.0), None)
                    moves.append(move)
                    last = new
            except BaseException:
                proc.kill()
                raise
        times = [zero + float(int(pts) * Fraction(tb)) for pts, tb in map(str.split, stamps.read_text().splitlines())] \
            if stamps.exists() else []
        if proc.returncode or not moves or len(times) != len(moves):
            raise RuntimeError(f"ffmpeg could not read the camera's motion in {Path(c['source']).name}: "
                               + errors.read_text(errors="replace").strip()[-300:])
    since = [times[0] - 1, *((a + b) / 2 for a, b in pairwise(times))]
    begin = 0 if c["kind"] == "sequence" else max(0, sum(t <= lo for t in times) - 1)  # the frame on screen at lo
    rows = np.column_stack([since, moves, times])[begin:]
    cache.parent.mkdir(parents=True, exist_ok=True)
    fresh = cache.with_name(f".{cache.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        with fresh.open("wb") as f:
            np.save(f, rows)
        fresh.replace(cache)
    finally:
        fresh.unlink(missing_ok=True)
    return rows


def _blur(path: np.ndarray, sigma: float) -> np.ndarray:
    """Gaussian smoothing of a path's columns, its ends extended by point reflection: a pan keeps its speed to the last
    frame, and the path's two ends stay where they are."""
    n, r = len(path), max(1, math.ceil(3 * sigma))
    kernel = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2)
    kernel /= kernel.sum()
    long = path
    while len(long) < n + 2 * r:  # a reflection adds at most the path's own length to each end
        room = min(math.ceil((n + 2 * r - len(long)) / 2), len(long) - 1)
        long = np.pad(long, ((room, room), (0, 0)), mode="reflect", reflect_type="odd")
    skip = (len(long) - n) // 2
    return np.column_stack([np.convolve(x, kernel, "same")[skip:skip + n] for x in long.T])


def _steady(path: np.ndarray, sigma: float, room) -> np.ndarray:
    """The path smoothed in small steps, never farther than `room` from where the camera was. Clipping after each step
    lets the path bend early on its way to a limit instead of stopping at it."""
    if len(path) < 3:
        return path
    turns, out = 30, path.copy()
    reach = np.arange(min(len(path), max(2, math.ceil(3 * END * sigma))))
    for end, x in ((0, path), (-1, path[::-1])):  # start and stop on the camera's course, not on one frame's shake
        out[end] = np.polyfit(reach, x[:len(reach)], 1, w=np.exp(-0.25 * (reach / (END * sigma)) ** 2))[1]
    for _ in range(turns):
        out = np.clip(_blur(out, sigma / math.sqrt(turns)), path - room, path + room)
    return out


def _turned(moves: np.ndarray, by: np.ndarray) -> np.ndarray:
    """Moves (rows of right, down), each turned by its own radians."""
    return moves * np.cos(by) + moves[:, ::-1] * np.sin(by) * (-1, 1)


def plan(moves: np.ndarray, sigma: float, w: int, h: int) -> tuple[np.ndarray, float]:
    """For the rows of `motion` in a picture w x h: how far to move each frame (pixels right and down) and then to turn it
    about the centre (radians), and the share of the picture lost to one zoom that hides every edge this brings into
    view. `sigma` is in frames. The path is planned in each of ZOOMS, and the steadiest one worth its zoom is kept."""
    side, half = max(w, h), np.array([w, h]) / 2
    step, share = moves[:, 1:4] * (side, side, 1), moves[:, 4]
    known, rows = share >= SURE, np.arange(len(moves))
    if not known[1:].any():
        return np.zeros_like(step), 0.0
    step = np.column_stack([np.interp(rows, rows[known], x[known]) for x in step.T])
    starts = [0, *(np.flatnonzero(share[1:] < NEW) + 1)]
    step[starts] = 0
    shots = np.split(step, starts[1:])
    turns = [_steady(p, sigma, TURN) - p for p in (np.cumsum(s[:, 2:], axis=0) for s in shots)]
    paths = [np.cumsum(_turned(s[:, :2], t), axis=0) for s, t in zip(shots, turns)]  # as the turned frames show it

    def reach(turn):
        """Half the width and height that a turned picture needs to cover the frame, as (columns, rows)."""
        c, s = np.cos(np.abs(turn)), np.sin(np.abs(turn))
        return np.hstack([half[0] * c + half[1] * s, half[0] * s + half[1] * c])

    best = None
    for zoom in ZOOMS:
        smooth = [_steady(p, sigma, np.maximum(0, half - 1 - (1 - zoom) * reach(t))) for p, t in zip(paths, turns)]
        jerk = np.concatenate([np.hypot(*np.diff(p, 2, axis=0).T) for p in smooth])
        left = float(np.percentile(jerk, 95)) * 960 / side if len(jerk) else 0.0
        if best is None or left + PRICE * zoom < best[0]:
            best = left + PRICE * zoom, smooth
        if left < 0.05:
            break
    turn = np.vstack(turns)
    shift = _turned(np.vstack(best[1]) - np.vstack(paths), -turn)
    return np.hstack([shift, turn]), max(0.0, 1 - float(((half - 1 - np.abs(shift)) / reach(turn)).min()))


class Course(NamedTuple):
    """How a clip is steadied, by source frame."""
    since: np.ndarray  # the seconds of the source from which a time means this frame rather than the one before
    due: np.ndarray    # and when it is due
    fix: np.ndarray    # how far to move and to turn it (plan)
    zoom: float        # the share of the picture lost to the zoom
    size: tuple[int, int]
    matrix: str        # how the steadied picture codes its colours


def course(c: dict, cancel=None) -> Course | None:
    """How to steady a clip. None when the camera stood on a tripod: the picture then stays as sharp as it is."""
    rows, speed = motion(c, cancel), c["stabilize"][2]
    info = c["sequence"] if c["kind"] == "sequence" else probe(c["source"], cancel=cancel)
    w, h = size = info["width"], info["height"]
    rate = (len(rows) - 2) / (rows[-1, 0] - rows[1, 0]) if len(rows) > 2 else 1.0  # the first row has no frame before it
    fix, zoom = plan(rows, SMOOTH * speed * rate, w, h)
    if np.abs(fix * (1, 1, max(size) / 2)).max() < STILL * max(size):
        return None
    matrix = "bt709" if c.get("hdr") or c["kind"] == "sequence" else info.get("matrix") or "bt709"
    return Course(rows[:, 0], rows[:, 5], fix, zoom, size, matrix)


def filters(c: dict, steady: Course, tmp, drawn=None) -> tuple[str, str]:
    """The filters that steady a clip on its source frames. The first go ahead of the clip's clock (media.picture_input),
    each before a comma. The others follow it, each after a comma, once the colours are named and the pixels square. They
    bring the picture to SDR, as vidstabtransform takes 8 bits. `drawn` are the seconds of the source that the pictures of
    smooth slow motion stand for. The moves are staged in `tmp`, where ffmpeg runs."""
    ahead, fix = "", steady.fix
    if drawn is not None:
        fix = np.column_stack([np.interp(drawn, steady.due, x) for x in fix.T])
    elif c["kind"] == "sequence":
        fix = fix[sequence.source_range(c)[0] - sequence.boundary(c["sequence"], c["stabilize"][0]):]
    else:  # from the frame on screen where the picture starts, or the one before it. Drop what comes earlier
        first = max(0, int(np.searchsorted(steady.since, c.get("seek", c["in"]), "right")) - 2)
        args, _ = picture_input(c["source"], c["in"], c, near=c.get("seek"))
        ahead, fix = f"select='gte(t,{steady.since[first] - _seek(args):.6f})',", fix[first:]
    # A line per frame: number, right, down, turn (which the filter counts the other way), percent of zoom, flag
    lines = "".join(f"{i} {x:.4f} {y:.4f} {-turn:.7f} {steady.zoom * 100:.4f} 0\n" for i, (x, y, turn) in enumerate(fix))
    name = f"steady-{hashlib.sha1(lines.encode()).hexdigest()[:12]}.trf"
    (Path(tmp) / name).write_text(lines)
    # vidstabtransform hands RGB on unmoved, so the format is fixed here. Bilinear drawing takes a fifth of bicubic's
    # time. A light sharpening gives back the detail it softens, except on a picture with transparency, which unsharp
    # cannot take.
    form, draw = ("yuva420p", "bicubic") if c.get("alpha") else \
        ("yuv420p|yuv422p|yuv444p", "bilinear,unsharp=3:3:0.35:3:3:0")
    return ahead, (f"{sdr(c.get('hdr'), alpha=bool(c.get('alpha_decoder')))},format={form}:color_spaces={steady.matrix},"
                   f"vidstabtransform=input={name}:relative=0:smoothing=0:optzoom=0:interpol={draw}")


def carried(steady: Course, box, start: float, end: float) -> list[float]:
    """Where a part of the source's picture, as (left, top, right, bottom) in shares, lies in the steadied one: wide
    enough for every source frame that may show from `start` to `end` seconds."""
    half = np.array(steady.size) / 2
    first, last = (max(0, int(np.searchsorted(steady.due, t, "right")) - 1) for t in (start, end))
    corners = np.array([[x, y] for x in box[::2] for y in box[1::2]]) * 2 * half - half
    spots = np.vstack([_turned(corners + fix[:2], fix[2]) for fix in steady.fix[first:last + 1]])
    return ((np.concatenate([spots.min(0), spots.max(0)]) / (1 - steady.zoom) / np.tile(half, 2) + 1) / 2).tolist()
