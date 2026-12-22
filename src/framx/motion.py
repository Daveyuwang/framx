"""Measurements of a video's shots from one decode of its picture: where motion peaks, how the camera moves, and how
sharp and how exposed each shot is, as numbers an agent cannot read off contact sheets. They are kept in motion.json
in the video's index folder, made by index_video (in the background once it has returned) or on first use. They
change nothing check_video decides.

Motion is dense optical flow (OpenCV's DIS, ultrafast preset) between successive frames about 320 pixels wide, at the
source's frame rate up to 30 fps. A frame pair's global motion is its median flow vector. Its action energy is the
90th percentile of the flow's magnitude once the global vector is taken away, in frame widths per second. Action
peaks are the local maxima of that curve that stand out from it. The global vectors, added up, are the camera's path:
its part slower than 2 Hz is the pan, the rest is shake. Sharpness is the variance of the Laplacian of frames 640
pixels wide, twice a second. It depends on what the picture shows, so each shot is ranked among the video's shots.
Exposure is the mean luma, the shares of pixels at black and at white, and the mean colour offset (tint).
"""
import json
import math
import os
import subprocess
import tempfile
import threading
import time
from bisect import bisect_right
from fractions import Fraction
from pathlib import Path

import cv2
import numpy as np

from .media import check_cancel, ffmpeg, rate as exact_rate, sampled_pictures, sdr
from .storage import write_json

VERSION = 1
WIDTH = 320        # analysis frames, pixels wide
MAX_RATE = 30      # analysis frames per second at most: a faster source is thinned by a whole factor, so frames stay evenly spaced
SHARP_WIDTH = 640  # sharpness frames, pixels wide
SHARP_RATE = 2     # sharpness frames per second
HOP = 0.1          # step of the action curve kept in motion.json, seconds
# A frame whose mean grey difference (0 to 255) from the last distinct frame is under this repeats it, as in animation
# on twos or a variable-rate phone video decoded at a constant rate: motion is measured over the time between distinct
# frames, so repeats neither split one movement into many peaks nor show as shake. Real footage differs by more.
REPEAT = 0.25
SLOW = 2.0         # Hz: the camera path's part slower than this is the pan, the rest is shake
SIGMA = math.sqrt(math.log(2) / 2) / (math.pi * SLOW)  # seconds: a Gaussian that halves a SLOW wave
# An action peak rises above the lowest point on each side, before the curve climbs higher, by at least this share of
# its height and by FLOOR frame widths per second: flow noise on a still, panning or shaking picture stays under it.
PROMINENCE = 0.4
FLOOR = 0.05
STEADY = 0.5       # seconds: a shot shorter than this is too short to tell its pan from its shake
# Words for the shots listing (the numbers are in motion.json):
SHAKY = 0.002      # frame widths of shake (RMS) from which a shot is shaky: 2 pixels of a 1080p frame's width ...
PAN = 0.05         # frame widths per second from which the camera pans: across the frame in 20 s or less
DARK, BRIGHT = 0.2, 0.8  # mean luma, video black 0 to white 1
BLACK, WHITE = 18, 233   # 8-bit luma at or beyond which a pixel is black or white: video levels 16 and 235, within coding noise
CLIPPED = 0.05     # share of the picture at black or at white worth a word
TINT = 0.03        # mean colour offset worth a word, as a share of the colour range
# AV1 of an even width and height is decoded by the Mac's media engine: a 20-minute 720p AV1 talk measured in 29 s
# instead of 128 s, to the same values. Its 8-bit and 10-bit frames, made planar, match framx's ffmpeg decoding them in
# software pixel for pixel. At an odd size the media engine's last column or row differs, so such files stay in
# software, as do other codecs: hardware was slower for H.264 (18 s against 14 s on 11 minutes of 720p). A hardware run
# that logs a decoding error, as at a sequence header that changes partway, is measured again in software from the
# start.
HARDWARE = ["-hwaccel", "videotoolbox", "-xerror"]


class HardwareFailed(Exception):
    """The hardware decode stopped or logged a decoding error, so none of its frames are used."""


def analysis_rate(fps: float | None, top: int = MAX_RATE) -> Fraction:
    """The rate frames are analysed at: the source's own, divided by the smallest whole number that brings it to
    top (MAX_RATE) or under."""
    full = Fraction(exact_rate(fps or top))
    return full / max(1, math.ceil(full / top - Fraction(1, 100)))


def _size(info: dict, width: int) -> tuple[int, int]:
    w = max(2, min(width, info["width"]) // 2 * 2)
    return w, max(2, round(w * info["height"] / info["width"] / 2) * 2)


def exposure(y: np.ndarray, u: np.ndarray, v: np.ndarray) -> tuple[float, float, float, float, float]:
    """Exposure of a frame's 8-bit video-level planes: mean luma from black (0) to white (1), the shares of pixels at
    black and at white, and the mean colour offset as (Cb, Cr) shares of the colour range: positive Cb is bluer,
    positive Cr redder."""
    n = y.size
    return ((float(y.mean()) - 16) / 219, np.count_nonzero(y <= BLACK) / n, np.count_nonzero(y >= WHITE) / n,
            (float(u.mean()) - 128) / 224, (float(v.mean()) - 128) / 224)


def sharpness(grey: np.ndarray) -> float:
    """Variance of the Laplacian: higher for a picture with more fine detail in focus."""
    return float(cv2.Laplacian(grey, cv2.CV_64F).var())


def _flow(f: np.ndarray) -> tuple[float, float, float]:
    """A flow field's global motion (its median vector, pixels) and its action (the 90th percentile of the flow's
    magnitude once the global motion is taken away, pixels)."""
    fx, fy = f[..., 0].ravel(), f[..., 1].ravel()
    mid = fx.size // 2
    gx, gy = float(np.partition(fx, mid)[mid]), float(np.partition(fy, mid)[mid])
    m = cv2.magnitude(fx - gx, fy - gy).ravel()
    top = int(0.9 * (m.size - 1))
    return gx, gy, float(np.partition(m, top)[top])


def _step(dis, ref: np.ndarray, y: np.ndarray, span: int, r: float, w: int):
    """The motion from the last distinct frame ref to frame y, span frames later, spread evenly over the frame
    intervals between them: (action in frame widths per second, vx and vy in frame widths per frame, the flow field),
    or None when y repeats ref."""
    if cv2.norm(y, ref, cv2.NORM_L1) / y.size < REPEAT:
        return None
    f = dis.calc(ref, y, None)
    gx, gy, a = _flow(f)
    return a / span * r / w, gx / span / w, gy / span / w, f


def peaks(values) -> list[tuple[float, float]]:
    """The local maxima of a curve that stand out: (position, height). A run of equal values peaks at its middle. Its
    prominence is how far it rises above the higher of the lowest points on each side before the curve climbs above
    it (or ends); it must be PROMINENCE of the height and FLOOR at least."""
    a, n, out = list(values), len(values), []
    i = 1
    while i < n - 1:
        j = i
        while j + 1 < n and a[j + 1] == a[i]:
            j += 1
        if a[i] > a[i - 1] and j + 1 < n and a[j + 1] < a[i]:
            top, left, right = a[i], a[i - 1], a[j + 1]
            x = i - 1
            while x >= 0 and a[x] <= top:
                left, x = min(left, a[x]), x - 1
            x = j + 1
            while x < n and a[x] <= top:
                right, x = min(right, a[x]), x + 1
            if top - max(left, right) >= max(FLOOR, PROMINENCE * top):
                out.append(((i + j) / 2, top))
        i = j + 1
    return out


def _lowpass(x: np.ndarray, sigma: float) -> np.ndarray:
    """Gaussian smoothing of each row, its ends extended by point reflection so that a steady pan stays straight."""
    radius = max(1, math.ceil(3 * sigma))
    kernel = np.exp(-0.5 * (np.arange(-radius, radius + 1) / sigma) ** 2)
    kernel /= kernel.sum()
    padded = np.pad(x, ((0, 0), (radius, radius)), mode="reflect", reflect_type="odd")
    return np.stack([np.convolve(row, kernel, mode="valid") for row in padded])


def camera(vx, vy, rate: float) -> tuple[float, float]:
    """A shot's pan speed (frame widths per second) and shake (frame widths, RMS) from its frame-to-frame global
    motion in frame widths: the path they add up to, split at SLOW."""
    return _camera(vx, vy, rate)[:2]


def _camera(vx, vy, rate: float) -> tuple[float, float, np.ndarray]:
    """camera's pan speed and shake, and the smoothed path they come from."""
    path = np.cumsum(np.array([[0.0, *vx], [0.0, *vy]]), axis=1)
    smooth = _lowpass(path, SIGMA * rate)
    shake = float(np.sqrt(np.mean(np.sum((path - smooth) ** 2, axis=0))))
    return float(np.median(np.hypot(*np.diff(smooth, axis=1)))) * rate, shake, smooth


def _decode(src, info: dict, rate: Fraction, size, sharp_size, accel: list[str], cancel):
    """Yield the analysis frames (yuv420p bytes at video levels) of one ffmpeg decode with these decoder options,
    which also writes the sharpness frames (grey) to a second pipe; returns the sharpness values. Raises
    HardwareFailed when a decode with options fails, after any frames it gave."""
    (w, h), (sw, sh) = size, sharp_size
    tone = sdr(info.get("hdr"))
    # The media engine gives semi-planar frames (nv12, p010); as planar ones they are the software decoder's own.
    planar = "format=yuv420p|yuv420p10le," if accel else ""
    graph = (f"[0:v:0]{planar}split=2[a][b];[a]fps={rate},scale={w}:{h}:flags=area:out_range=tv{tone},format=yuv420p[m];"
             f"[b]fps={SHARP_RATE},scale={sw}:{sh}:flags=area:out_range=tv{tone},format=gray[s]")
    out, into = os.pipe()
    with tempfile.TemporaryFile() as errors:
        try:
            proc = subprocess.Popen([ffmpeg(), "-v", "error", "-nostdin", *accel, "-i", str(src), "-filter_complex",
                                     graph, "-map", "[m]", "-f", "rawvideo", "pipe:1", "-map", "[s]", "-f", "rawvideo",
                                     f"pipe:{into}"],
                                    stdout=subprocess.PIPE, stderr=errors, pass_fds=(into,), start_new_session=True)
        finally:
            os.close(into)
        sharp = []

        def drain():
            with os.fdopen(out, "rb") as f:
                while len(b := f.read(sw * sh)) == sw * sh:
                    sharp.append(sharpness(np.frombuffer(b, np.uint8).reshape(sh, sw)))
        reader = threading.Thread(target=drain, daemon=True)
        reader.start()
        frame, count = w * h * 3 // 2, 0
        try:
            while len(b := proc.stdout.read(frame)) == frame:
                check_cancel(cancel)
                count += 1
                yield b
        except BaseException:
            proc.kill()
            raise
        finally:
            proc.stdout.close()
            proc.wait()
            reader.join()
        errors.seek(0)
        log = errors.read().decode("utf-8", errors="replace").strip()
        # The input's own errors, such as a file that ends early, come in software too and leave the frames as they are.
        if accel and (proc.returncode or not count or any(not line.startswith("[in#") for line in log.splitlines())):
            raise HardwareFailed
        if proc.returncode or not count:
            raise RuntimeError(f"ffmpeg could not decode the picture of {Path(src).name} to measure it: " + log[-300:])
    return sharp


def measure(src, info: dict, shots: list[dict], cancel=None, report=None) -> dict:
    """Measure a video whose shots are known (shots.json): the action curve and its peaks, and for each shot its
    strongest peak, camera, sharpness, and exposure. report(fraction, message) receives progress. AV1 of an even size
    is decoded with HARDWARE, and again in software when that fails, as on a Mac without an AV1 decoder (M1 and M2)."""
    started = time.time()
    av1 = (info.get("format") or "").startswith("av1") and info["width"] % 2 == 0 and info["height"] % 2 == 0
    for accel in ([HARDWARE] if av1 else []) + [[]]:
        try:
            m = _measure(src, info, shots, accel, cancel, report)
        except HardwareFailed:
            continue
        return {**m, "seconds": round(time.time() - started, 1)}


def _measure(src, info: dict, shots: list[dict], accel: list[str], cancel, report) -> dict:
    rate = analysis_rate(info.get("fps"))
    r, (w, h) = float(rate), _size(info, WIDTH)
    every = max(1, round(r * (info.get("duration") or 0) / 50))  # frames between progress reports
    # A cut lies between a shot's first frame and the frame before it; no motion is measured across it.
    firsts = [max(1, math.ceil(s["s"] * r - 0.05)) for s in shots[1:]]
    cuts = set(firsts)
    dis = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_ULTRAFAST)
    act, vx, vy, expo = [], [], [], []  # act, vx, vy: per frame interval (k-1, k), from k = 1
    plane = (w // 2) * (h // 2)
    frames = _decode(src, info, rate, (w, h), _size(info, SHARP_WIDTH), accel, cancel)
    ref, at, k = None, 0, 0
    try:
        while True:
            try:
                buf = next(frames)
            except StopIteration as done:
                sharp = done.value
                break
            y = np.frombuffer(buf, np.uint8, w * h).reshape(h, w)
            expo.append(exposure(y, np.frombuffer(buf, np.uint8, plane, w * h),
                                 np.frombuffer(buf, np.uint8, plane, w * h + plane)))
            if k:
                act.append(0.0), vx.append(0.0), vy.append(0.0)  # until a distinct frame shows how far things moved
            if not k or k in cuts:
                if k:
                    act[-1] = vx[-1] = vy[-1] = math.nan
                ref, at = y, k
            elif (got := _step(dis, ref, y, k - at, r, w)) is not None:
                span = k - at
                act[at:k] = [got[0]] * span  # frame widths per second
                vx[at:k], vy[at:k] = [got[1]] * span, [got[2]] * span  # frame widths per frame
                ref, at = y, k
            k += 1
            if report and k % every == 0:
                report(min(1.0, k / every / 50), "measuring motion, sharpness and exposure")
    finally:
        frames.close()
    n = k
    bounds = [0, *(min(f, n) for f in firsts), n]
    starts = [s["s"] for s in shots]
    near = 1 / (info.get("fps") or r)  # sharpness frames this close to a cut may show the other shot
    sharp_by = [[] for _ in shots]
    for j, value in enumerate(sharp):
        t = j / SHARP_RATE
        i = bisect_right(starts, t) - 1
        if i >= 0 and (i == 0 or t - starts[i] >= near) and (i + 1 == len(starts) or starts[i + 1] - t >= near):
            sharp_by[i].append(value)
    found, summaries = [], []
    for i, shot in enumerate(shots):
        a, b = bounds[i], bounds[i + 1]
        energy = act[a:b - 1]  # the intervals between this shot's frames
        tops = [((a + p + 0.5) / r, height) for p, height in peaks(energy)]
        found += [{"t": round(t, 3), "a": round(height, 4), "shot": shot["i"]} for t, height in tops]
        pan = shake = None
        if b - a >= max(3, STEADY * r):
            pan, shake = camera(vx[a:b - 1], vy[a:b - 1], r)
        e = np.mean(expo[a:b], axis=0) if b > a else None
        summaries.append({
            "i": shot["i"], "peak": round(max(tops, key=lambda p: p[1])[0], 3) if tops else None,
            "action": round(float(np.median(energy)), 4) if energy else None,
            "pan": None if pan is None else round(pan, 4), "shake": None if shake is None else round(shake, 5),
            "sharpness": round(float(np.median(sharp_by[i])), 1) if sharp_by[i] else None,
            **({"luma": round(e[0], 3), "black": round(e[1], 4), "white": round(e[2], 4),
                "tint": [round(e[3], 4), round(e[4], 4)]} if e is not None else {})})
    ranked = sorted((s for s in summaries if s["sharpness"] is not None), key=lambda s: -s["sharpness"])
    for place, s in enumerate(ranked, 1):
        s["rank"] = place
    energy = np.array(act, dtype=float)
    bins = int(math.ceil(n / r / HOP))
    where = np.isfinite(energy)
    slot = np.minimum((np.arange(len(act))[where] + 0.5) / r / HOP, bins - 1).astype(int)
    sums, counts = np.bincount(slot, energy[where], bins), np.bincount(slot, minlength=bins)
    return {"version": VERSION, "rate": str(rate), "size": [w, h], "frames": n, "hop": HOP,
            "action": [round(float(s / c), 4) if c else None for s, c in zip(sums, counts)],
            "peaks": found, "shots": summaries, "ranked": len(ranked)}


def _load(path: Path) -> dict | None:
    try:
        m = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    return m if isinstance(m, dict) and m.get("version") == VERSION else None


def ensure(src, info: dict, folder: Path, shots: list[dict], cancel=None, report=None) -> dict | None:
    """The measurements kept in the index folder, made now if they are missing or from another version. None for a
    file without a picture, or one too small for optical flow (under 16 pixels). A measurement under way, such as
    the one index_video leaves running, holds motion.lock: this waits for it and reads its result."""
    path = folder / "motion.json"
    if (m := _load(path)) is not None:
        return m
    if not shots or not info.get("width") or min(_size(info, WIDTH)) < 16:
        return None
    from .index import lock
    waiting = "waiting for the measurement of the shots' motion, sharpness and exposure"
    with lock(folder / "motion.lock", lambda: report and report(0.0, waiting), cancel):
        if (m := _load(path)) is None:
            m = measure(src, info, shots, cancel, report)
            write_json(path, m, compact=True)
    return m


def of(idx, cancel=None, report=None) -> dict | None:
    """The measurements of an indexed video (an edit.Index)."""
    return ensure(idx.source, idx.meta, idx.dir, idx.shots, cancel, report)


RANGE_RATE = 15  # analysis frames per second at most for a range measured when search asks for one
DIRECTED = 0.7   # share of a range the camera must move one way along an axis, or zoom one way, for that to be its move
ZOOM = 0.03      # how much the picture must grow or shrink over a range for the camera to zoom
# A hard cut between two frames of a range, which the index can miss: their thumbnails, THUMB pixels wide so that the
# motion inside a shot evens out, differ by CUT grey levels (0 to 255) on average or more, CUT_RATIO times the median
# difference of the frame pairs within a second around them, and ALONE times the pairs just before and after; and the
# picture does not come back within three frames, as after a flash.
THUMB, CUT, CUT_RATIO, ALONE = 32, 10.0, 5.0, 3.0


def range_motion(src, info: dict, a: float, b: float, cancel=None) -> dict | None:
    """Motion inside [a, b] of a video, from a decode of that range alone, at the source's rate divided by a whole
    number to reach RANGE_RATE or less (motion.json stays as it is): for each frame interval its action (frame widths
    per second) and global motion vx, vy (frame widths per frame) as measure finds them, and its zoom (the log of how
    much the picture grows, from the similarity most of the flow follows); and the hard cuts in the range, each as the
    time of the first frame after it. An interval across a cut has no motion. Frame k shows start + k / rate; interval
    k runs from frame k to k + 1. None for a file without a picture, or one too small for optical flow."""
    if not info.get("width") or b <= a:
        return None
    w, h = _size(info, WIDTH)
    if min(w, h) < 16:
        return None
    rate = analysis_rate(info.get("fps"), RANGE_RATE)
    r, frame = float(rate), w * h * 3 // 2
    args, sample = sampled_pictures(src, a, b - a, rate, info)
    graph = f"{sample},scale={w}:{h}:flags=area:out_range=tv{sdr(info.get('hdr'))},format=yuv420p"
    dis = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_ULTRAFAST)
    grid = np.stack(np.meshgrid(np.arange(4, w, 8), np.arange(4, h, 8)), axis=-1).reshape(-1, 2)
    small = (THUMB, max(2, round(THUMB * h / w)))
    act, vx, vy, zoom, thumbs, steps = [], [], [], [], [], []
    ref, at, k = None, 0, 0
    with tempfile.TemporaryFile() as errors:
        proc = subprocess.Popen([ffmpeg(), "-v", "error", "-nostdin", *args,
                                 "-map", "0:v:0", "-vf", graph, "-f", "rawvideo", "pipe:1"],
                                stdout=subprocess.PIPE, stderr=errors, start_new_session=True)
        try:
            while len(buf := proc.stdout.read(frame)) == frame:
                check_cancel(cancel)
                y = np.frombuffer(buf, np.uint8, w * h).reshape(h, w)
                thumbs.append(cv2.resize(y, small, interpolation=cv2.INTER_AREA).astype(np.float32))
                if k:  # until a distinct frame shows how far things moved
                    act.append(0.0), vx.append(0.0), vy.append(0.0), zoom.append(0.0)
                if not k:
                    ref, at = y, k
                elif (got := _step(dis, ref, y, k - at, r, w)) is not None:
                    span = k - at
                    act[at:k], vx[at:k], vy[at:k] = [got[0]] * span, [got[1]] * span, [got[2]] * span
                    zoom[at:k] = [_zoom(got[3], grid) / span] * span
                    steps.append((at, k))
                    ref, at = y, k
                k += 1
        except BaseException:
            proc.kill()
            raise
        finally:
            proc.stdout.close()
            proc.wait()
        if not k:
            errors.seek(0)
            log = errors.read().decode("utf-8", errors="replace").strip()
            raise RuntimeError(f"ffmpeg could not decode the picture of {Path(src).name} from {a:.2f} to {b:.2f} s"
                               + (f": {log[-300:]}" if log else ""))
    cuts = _cuts(thumbs, r)
    for s, e in steps:  # the motion measured across a cut is the cut's
        if any(s <= j < e for j in cuts):
            act[s:e] = vx[s:e] = vy[s:e] = zoom[s:e] = [0.0] * (e - s)
    return {"start": a, "rate": r, "frames": k, "size": [w, h], "action": act, "vx": vx, "vy": vy, "zoom": zoom,
            "cuts": [round(a + (j + 1) / r, 3) for j in cuts]}


def _zoom(f: np.ndarray, grid: np.ndarray) -> float:
    """How much the picture grows between the two frames of a flow field, as a log: the scale of the similarity (a
    shift, turn and scale) that most of the field follows, fitted by RANSAC to one point every 8 pixels; 0 when under
    half of the field follows one, as on water or in a crowd."""
    moved = grid + f[grid[:, 1], grid[:, 0]]
    m, inliers = cv2.estimateAffinePartial2D(grid.astype(np.float32), moved.astype(np.float32), method=cv2.RANSAC,
                                             ransacReprojThreshold=1.0, maxIters=100, confidence=0.95)
    if m is None or inliers.mean() < 0.5:
        return 0.0
    return math.log(math.hypot(m[0, 0], m[1, 0]))


def _cuts(thumbs: list[np.ndarray], r: float) -> list[int]:
    """The frame intervals of a range that are hard cuts (k for the one from frame k to k + 1), from its thumbnails."""
    if len(thumbs) < 2:
        return []
    t = np.stack(thumbs)
    d = np.abs(np.diff(t, axis=0)).mean(axis=(1, 2))
    around, found = max(1, round(r)), []
    for k, x in enumerate(d):
        near = np.concatenate([d[max(0, k - around):k], d[k + 1:k + 1 + around]])
        side = max((d[j] for j in (k - 1, k + 1) if 0 <= j < len(d)), default=0.0)
        if x < CUT or x < CUT_RATIO * max(float(np.median(near)) if len(near) else 0.0, 0.5) or x < ALONE * side:
            continue
        back = [np.abs(t[k] - t[j]).mean() for j in (k + 2, k + 3) if j < len(t)]
        back += [np.abs(t[k + 1] - t[j]).mean() for j in (k - 1, k - 2) if j >= 0]
        if min(back, default=x) >= x / 2:
            found.append(k)
    return found


def range_camera(m: dict, a: float, b: float) -> dict:
    """The camera over [a, b] of a range_motion: pan speed (frame widths per second) and shake (frame widths, RMS) as
    camera finds them; its moves: for each axis it moves along at PAN or faster, one way for DIRECTED of the time or
    more, (direction, speed), the direction "left", "right", "up" or "down" and the speed in frame widths (left and
    right) or heights (up and down) per second; [] for a camera that does not pan or tilt, and None where it moves
    without a steady direction or [a, b] is too short to tell (under STEADY); and its zoom: how many times larger the
    picture ends than it starts (0.83 when it shrinks), when that is ZOOM or more and DIRECTED of the change goes that
    way, else None."""
    r, t0 = m["rate"], m["start"]
    lo, hi = max(0, math.ceil((a - t0) * r - 1e-6)), min(m["frames"] - 1, math.floor((b - t0) * r + 1e-6))
    vx, vy = m["vx"][lo:hi], m["vy"][lo:hi]  # the intervals between the frames inside [a, b]
    if len(vx) < max(3, STEADY * r):
        return {"pan": None, "shake": None, "moves": None, "zoom": None}
    pan, shake, smooth = _camera(vx, vy, r)
    w, h = m["size"]
    step = -np.diff(smooth, axis=1) * r  # the camera moves against the picture: frame widths per second
    step[1] *= w / h  # up and down in frame heights per second
    moves, moving = [], False
    for along, words in zip(step, (("left", "right"), ("up", "down"))):
        moving |= float(np.median(np.abs(along))) >= PAN
        net = float(np.mean(along))
        if abs(net) >= PAN and np.mean(np.sign(along) == np.sign(net)) >= DIRECTED:
            moves.append((words[net > 0], round(abs(net), 4)))
    z = m["zoom"][lo:hi]
    grows = float(np.sum(z))
    way = np.diff(_lowpass(np.cumsum([[0.0, *z]], axis=1), SIGMA * r)[0]) * math.copysign(1.0, grows)  # > 0: the net way
    zooms = abs(grows) >= math.log(1 + ZOOM) and float(way[way > 0].sum()) >= DIRECTED * float(np.abs(way).sum())
    return {"pan": round(pan, 4), "shake": round(shake, 5), "moves": moves if moves or not moving else None,
            "zoom": round(math.exp(grows), 3) if zooms else None}


def phrase(shot: dict, ranked: int) -> str:
    """A shot's measurements in a few words: the camera, sharpness among the video's shots (1 is the sharpest),
    and exposure."""
    bits = []
    if shot.get("shake") is not None:
        bits.append(("shaky" if shot["shake"] >= SHAKY else "steady")
                    + (f", pans {shot['pan']:.2f} frame widths/s" if shot["pan"] >= PAN else ""))
    if shot.get("rank") and ranked >= 4:
        if shot["rank"] <= ranked / 4:
            bits.append(f"sharp ({shot['rank']} of {ranked})")
        elif shot["rank"] > ranked * 3 / 4:
            bits.append(f"soft ({shot['rank']} of {ranked})")
    if "luma" in shot:
        if shot["luma"] < DARK or shot["luma"] > BRIGHT:
            bits.append("dark" if shot["luma"] < DARK else "bright")
        for key in ("black", "white"):
            if shot[key] >= CLIPPED:
                bits.append(f"{shot[key]:.0%} at {key}")
        cb, cr = shot["tint"]
        if math.hypot(cb, cr) >= TINT:
            hue = ("magenta" if cb > 0 else "warm") if cr > 0 else ("cool" if cb > 0 else "green")
            bits.append(f"{hue} tint")
    return ", ".join(bits)
