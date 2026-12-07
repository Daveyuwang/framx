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

from .media import check_cancel, ffmpeg, rate as exact_rate, sdr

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


def analysis_rate(fps: float | None) -> Fraction:
    """The rate frames are analysed at: the source's own, divided by the smallest whole number that brings it to
    MAX_RATE or under."""
    full = Fraction(exact_rate(fps or MAX_RATE))
    return full / math.ceil(full / MAX_RATE - Fraction(1, 100))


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
    path = np.cumsum(np.array([[0.0, *vx], [0.0, *vy]]), axis=1)
    smooth = _lowpass(path, SIGMA * rate)
    shake = float(np.sqrt(np.mean(np.sum((path - smooth) ** 2, axis=0))))
    return float(np.median(np.hypot(*np.diff(smooth, axis=1)))) * rate, shake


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
            elif cv2.norm(y, ref, cv2.NORM_L1) / y.size >= REPEAT:
                gx, gy, a = _flow(dis.calc(ref, y, None))
                span = k - at
                act[at:k] = [a / span * r / w] * span  # frame widths per second
                vx[at:k], vy[at:k] = [gx / span / w] * span, [gy / span / w] * span  # frame widths per frame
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
    from .index import _write, lock
    waiting = "waiting for the measurement of the shots' motion, sharpness and exposure"
    with lock(folder / "motion.lock", lambda: report and report(0.0, waiting), cancel):
        if (m := _load(path)) is None:
            m = measure(src, info, shots, cancel, report)
            _write(path, m)
    return m


def of(idx, cancel=None, report=None) -> dict | None:
    """The measurements of an indexed video (an edit.Index)."""
    return ensure(idx.source, idx.meta, idx.dir, idx.shots, cancel, report)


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
