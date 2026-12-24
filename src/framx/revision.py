"""Local comparison of two deliveries. All time ranges are half-open.

Decode every frame, except those an edit copied from the movie before it. Use exact decoded
checksums to recognise identical pictures, and RGB tiles to localise visible edits without
treating every H.264 prediction error as a new edit.
"""
import json
import re
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from fractions import Fraction
from itertools import pairwise
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import NamedTuple

import numpy as np

from . import captioning, media, partial, render, storage

RATE = 48_000
BLOCK = 960  # 20 ms
JOIN = 3  # blocks beside a cut and before the end that are not compared, since each part is rounded to a frame and faded
WIDTH, HEIGHT = 96, 54
TOLERANCES = {"rgb_grid": [WIDTH, HEIGHT], "mean_rgb": 3, "peak_rgb": 32,
              "detail_ratio": 0.6, "detail_patch": 256,
              "detail_min_s": 0.25, "mix_rate": RATE, "mix_block": BLOCK,
              "mix_residual": 0.4, "mix_level_db": 1.0, "aac_trim_window_ms": 200, "mix_floor": 0.001,
              "aac_strong_db": 3.0, "aac_strong_residual": 0.8, "aac_gain_correlation": 0.99}


class Decoded(NamedTuple):
    times: np.ndarray
    picture: np.ndarray
    checksums: list[str]
    audio: np.ndarray | None
    detail: np.ndarray
    seen: np.ndarray  # False for a frame that both movies hold as the same encoded picture. It was not decoded


def inspect(path, cancel=None):
    path = Path(path).expanduser().resolve(strict=True)
    info = media.probe(path, cancel=cancel)
    if not info["width"] or not info["duration"]:
        raise ValueError(f"{path.name} needs a video stream with a duration")
    status = "absent"
    record = render.record_path(path)
    if record.is_file():
        status = "stale"
        try:
            saved = json.loads(record.read_text())
            if (isinstance(saved, dict) and saved.get("output") == str(path)
                    and saved.get("mtime") == path.stat().st_mtime_ns and not saved.get("outside")):
                status = "matching metadata"
        except (OSError, ValueError):
            pass
    return {"path": str(path), "duration_s": info.pop("duration"), "record": status,
            **info, "fps": media.rate(info["fps"]) if info["fps"] else None, "scope": "decoded picture and stereo mix"}


def _decode(info, folder, cancel, seen=None):
    """Use the same FFmpeg presentation clock for video and sound, including stream start offsets. `seen` marks the
    frames to decode when the others are the same in both movies (partial.unchanged)."""
    rgb, sums, sound = folder / "picture", folder / "checksums", folder / "mix"
    folder.mkdir()
    filters = f"scale={WIDTH}:{HEIGHT}:flags=area,format=rgb24"
    # The standard deviation of a native-scale Laplacian catches lost texture even
    # when a low-resolution export was scaled back to its original dimensions.
    patch = TOLERANCES["detail_patch"]
    detail = (f"crop=w='min(iw,{patch})':h='min(ih,{patch})',format=gray,"
              "convolution=0m='0 1 0 1 -4 1 0 1 0':0rdiv=1:0bias=128,showinfo@detail")
    graph = (f"[0:V:0]null{media.named(info)}{media.sdr(info['hdr'])},split[grid][native];"
             f"[native]{detail},nullsink;[grid]{filters}[picture]")
    args = [media.ffmpeg(), "-hide_banner", "-nostats", "-nostdin", "-xerror", "-copyts", "-start_at_zero",
            *(partial.leave_out(seen, info["fps"]) if seen is not None else []),
            *media.video_input(info["path"], info), "-filter_complex_threads", "1", "-filter_complex", graph,
            "-map", "[picture]", "-fps_mode", "passthrough", "-f", "rawvideo", str(rgb),
            # showinfo has checksums too, but measures more on every whole picture than it takes to decode it.
            "-map", "0:V:0", "-c:v", "rawvideo", "-fps_mode", "passthrough", "-enc_time_base", "demux", "-f", "framecrc", str(sums)]
    picture_args = args.copy()
    if info["audio"]:
        args += ["-map", "0:a:0", "-af", f"aresample={RATE}:async=1:first_pts=0", "-ac", "2", "-f", "f32le", str(sound)]
    # FFmpeg can write a stream's header from another thread in the middle of these lines. A line that starts then has no
    # name in front. A row that breaks is lost, so when the decode succeeded and its metadata is incomplete, read the
    # picture once more by itself. Never infer missing times or discard a frame to make the counts agree.
    stride = WIDTH * HEIGHT * 3
    count, complete = None, False
    for command in (args, [*picture_args, "-y"]):
        r = media.capture(command, cancel=cancel)
        log = r.stderr.decode(errors="replace")
        clocks = re.findall(r"config in time_base: (\d+/\d+), frame_rate: (\d+/\d+)", log)
        rows = re.findall(r"n:\s*(\d+) pts:\s*(-?\d+) pts_time:\S+\s+duration:\s*(\d+) .*? stdev:\[([\d.]+)\]", log)
        checksums = re.findall(r"^0,(?:\s*-?\d+,){4} (0x[0-9a-f]+)", sums.read_text() if sums.exists() else "", re.M)
        size = rgb.stat().st_size if rgb.exists() else 0
        if r.returncode or not size or size % stride or count is not None and size != count * stride:
            break
        count = size // stride
        complete = len(clocks) == 1 and len(rows) == len(checksums) == count and all(int(row[0]) == i for i, row in enumerate(rows))
        if complete:
            break
    if not complete:
        raise ValueError(f"Could not decode a complete picture timeline for {info['path']}. {log[-300:]}")
    unit, rate = clocks[0]
    pts = [int(row[1]) for row in rows]
    pts.append(pts[-1] + int(rows[-1][2]))
    if any(b <= a for a, b in zip(pts, pts[1:])):
        raise ValueError("Missing or non-increasing presentation times")
    picture = np.memmap(rgb, mode="r", dtype=np.uint8, shape=(len(rows), stride))
    detail = np.array([row[3] for row in rows], float)
    if seen is None:
        seen = np.ones(len(rows), dtype=bool)
    else:  # put them at their places. The others look alike in both movies
        tick, some = 1 / (Fraction(info["fps"]) * Fraction(unit)), (picture, checksums, detail)
        if pts[:-1] != [k * tick for k in np.flatnonzero(seen).tolist()]:
            raise ValueError(f"Could not decode the changed frames of {info['path']}.")
        pts = [int(k * tick) for k in range(len(seen) + 1)]
        picture = np.memmap(folder / "pictures", mode="w+", dtype=np.uint8, shape=(len(seen), stride))
        checksums, detail = np.full(len(seen), "", dtype="U10"), np.full(len(seen), 100.)
        for whole, part in zip((picture, checksums, detail), some):
            whole[seen] = part
        checksums = checksums.tolist()
    info.update(time_base=unit, frames=len(seen), fps=rate if not rate.endswith("/0") else info["fps"],
                duration_s=float(pts[-1] * Fraction(unit)))
    audio = None
    if info["audio"]:
        if not sound.stat().st_size or sound.stat().st_size % 8:
            raise ValueError("Incomplete audio decode")
        audio = np.memmap(sound, mode="r", dtype="<f4").reshape(-1, 2)
        info["samples"] = len(audio)
        info["duration_s"] = max(info["duration_s"], len(audio) / RATE)
    return Decoded(np.array(pts) * float(Fraction(unit)), picture, checksums, audio, detail, seen)


def _beside(movie, at, k):
    """The frames k later, or these themselves where that one is outside the movie or was not decoded."""
    near = np.clip(at + k, 0, len(movie.seen) - 1)
    return np.where(movie.seen[near], near, at)


def _follow(a, b, spans, cancel):
    """The parts both movies hold, by their timelines: (old frame, new frame, frames, how much later the old sound plays,
    whether the shot ends where it did). A shot can start between two frames of its recording. Of the three nearest, take
    the one it looks like."""
    x, y, parts = a.picture, b.picture, []
    for first, end, shift, lag, ends in spans:
        media.check_cancel(cancel)
        idx = np.linspace(first, end - 1, min(end - first, 48), dtype=int)
        if first < 0 or end > len(y) or first + shift < 0 or end + shift > len(x):
            return None

        def error(k):
            return np.abs(x[_beside(a, idx + shift, k)].astype(np.int16) - y[idx]).mean()

        near = min((0, -1, 1), key=error)
        shift += near if error(near) < .7 * error(0) else 0
        first, end = max(first, -shift), min(end, len(x) - shift)
        old, new = a.times[first+shift:end+shift+1], b.times[first:end+1]
        if not np.allclose(old - old[0], new - new[0], rtol=0, atol=1e-5):
            return None
        parts.append((first + shift, first, end - first, lag, ends))
    return parts


def _align(a, b, cancel):
    """Only accept a common clock or a distinctive head/tail cut. Repeated pictures can be ambiguous."""
    x, y = a.picture, b.picture
    n = min(len(x), len(y))
    left, right = len(x) - n, len(y) - n
    if left or right:
        if n < 3:
            return None
        idx = np.linspace(0, n - 1, min(n, 96), dtype=int)
        media.check_cancel(cancel)

        def errors(i, j):
            return np.abs(x[idx + i].astype(np.int16) - y[idx + j]).mean(axis=1)

        head, tail = errors(left, right), errors(0, 0)
        best, other = (head, tail) if head.mean() < tail.mean() else (tail, head)
        if (np.median(best) > 3 or np.mean(best + 2 < other) < 0.6 or best.mean() >= other.mean() * 0.5):
            return None
        if best is tail:
            left = right = 0
    ta, tb = a.times[left:left+n+1], b.times[right:right+n+1]
    if abs(a.times[0]) > 1e-5 or abs(b.times[0]) > 1e-5 or not np.allclose(ta - ta[0], tb - tb[0], rtol=0, atol=1e-5):
        return None
    return left, right, n


def _joined(parts):
    """The parts whose pictures run on in both movies, as one."""
    runs = []
    for left, right, n, _, ends in parts:
        if runs and runs[-1][0] + runs[-1][2] == left and runs[-1][1] + runs[-1][2] == right:
            runs[-1][2:] = runs[-1][2] + n, ends
        else:
            runs.append([left, right, n, ends])
    return runs


def _apart(a, b, runs, changes):
    """What only one of the movies has, before, between and after the parts they share."""
    was = now = 0
    same_end = False
    for left, right, n, ends in [*runs, (len(a.picture), len(b.picture), 0, False)]:
        gone, new = left > was, right > now
        # A shot that ends where it did can still round to a frame more or less at its new place.
        if (gone or new) and not (same_end and left - was + right - now == 1):
            changes.append(dict(
                track="timeline", kind="replace" if gone and new else "delete" if gone else "insert",
                before_s=_seconds(a.times, was, left) if gone else None, after_s=_seconds(b.times, now, right) if new else None,
                **({} if gone and new else {"anchor_s": float(b.times[now] if gone else a.times[was])}),
                **({"before_frames": [was, left]} if gone else {}), **({"after_frames": [now, right]} if new else {})))
        was, now, same_end = left + n, right + n, ends


def _ranges(mask):
    edges = np.flatnonzero(np.diff(mask, prepend=False, append=False))
    return edges.reshape(-1, 2).tolist()


def _seconds(times, start, end):
    return [float(times[start]), float(times[end])]


def _picture_shift(a, b, cancel):
    """Estimate a global delay on constant-rate pictures. Never retime the sound to hide it."""
    n = min(len(a.picture), len(b.picture))
    step = a.times[1] - a.times[0]
    radius = min(n // 4, round(1 / step), 120)
    if not radius or not all(np.allclose(np.diff(d.times), step, atol=1e-6) for d in (a, b)):
        return None
    idx = np.linspace(radius, n - radius - 1, min(96, n - radius * 2), dtype=int)
    ref = a.picture[idx, ::13].astype(np.int16)

    def error(k):
        media.check_cancel(cancel)
        return float(np.abs(ref - b.picture[idx+k, ::13]).mean())

    baseline = error(0)
    if baseline < 1:
        return None
    errors = {k: error(k) for k in range(-radius, radius+1)}
    best = min(errors, key=errors.get)
    if errors[best] >= min(3, baseline * 0.4):
        return None
    if any(abs(k-best) > 1 and v < errors[best] + 0.25 for k, v in errors.items()):
        return None
    return float(best * step)


def _differs(delta):
    return (delta.mean(axis=1) >= TOLERANCES["mean_rgb"]) | (delta.max(axis=1) >= TOLERANCES["peak_rgb"])


def _beyond(near, new):
    """How far pictures go beyond the old ones from a frame before to a frame after, and beyond what moves beside each spot."""
    low, high = near.min(axis=0), near.max(axis=0)
    moves = np.pad((high - low).reshape(-1, HEIGHT, WIDTH, 3), ((0, 0), (1, 1), (1, 1), (0, 0)))
    moves = np.lib.stride_tricks.sliding_window_view(moves, (3, 3), axis=(1, 2)).max(axis=(-2, -1)).reshape(low.shape)
    return (np.maximum(low - new, new - high) - moves).clip(0)


def _pictures(a, b, left, right, n, changes, cancel, between=None):
    """`between` marks the frames of recordings that were cut between two frames. They show moments up to a frame earlier
    or later than before."""
    changed = np.zeros(n, dtype=bool)
    black = np.zeros(n, dtype=bool)
    for i in range(0, n, 128):
        media.check_cancel(cancel)
        k = min(n - i, 128)
        if not b.seen[right+i:right+i+k].any():
            continue
        old, new = a.picture[left+i:left+i+k], b.picture[right+i:right+i+k]
        black[i:i+k] = (new.max(axis=1) < 10) & (old.max(axis=1) > 25)
        changed[i:i+k] = _differs(np.abs(old.astype(np.int16) - new))
        if between is not None and between[right+i:right+i+k].any():
            at = i + np.flatnonzero(changed[i:i+k] & between[right+i:right+i+k])
            near = np.stack([a.picture[_beside(a, left+at, d)] for d in (-1, 0, 1)]).astype(np.int16)
            changed[at] = _differs(_beyond(near, b.picture[right+at]))
    for kind, mask in (("black", black), ("replace", changed & ~black)):
        for s, e in _ranges(mask):
            changes.append(dict(track="picture", kind=kind, before_frames=[left+s, left+e], after_frames=[right+s, right+e],
                                before_s=_seconds(a.times, left+s, left+e), after_s=_seconds(b.times, right+s, right+e)))
    old, new = a.detail[left:left+n], b.detail[right:right+n]
    exact = a.checksums[left:left+n] == b.checksums[right:right+n]
    if exact or any(c["kind"] == "shift" for c in changes):
        # A detail ratio between pictures of different moments is meaningless.
        return exact
    # A clip can be mostly smooth, with detail only where a graphic appears.
    for s, e in _ranges((old > 3) & ~black):
        if e-s < 3 or a.times[left+e] - a.times[left+s] < TOLERANCES["detail_min_s"]:
            continue
        ratio = float(np.median(new[s:e] / old[s:e]))
        if ratio < TOLERANCES["detail_ratio"]:
            changes.append(dict(track="picture", kind="detail_loss", detail_ratio=round(ratio, 3),
                                before_s=_seconds(a.times, left+s, left+e), after_s=_seconds(b.times, right+s, right+e)))
    return exact


def _audio_offset(x, y, cancel):
    """Label a global shift only when separated waveform windows agree on a unique lag."""
    size = min(len(x), len(y))
    if size < 4 * RATE:
        return None
    radius = RATE // 2
    lags = []
    for center in (size // 4, 3 * size // 4):
        media.check_cancel(cancel)
        start = center - radius
        ref = x[start:center+radius]
        channel = np.argmax(np.mean(ref**2, axis=0))
        ref = ref[:, channel].astype(float)
        search = y[start-radius:center+2*radius, channel].astype(float)
        energy = np.cumsum(np.r_[0, search**2])
        energy = energy[RATE:] - energy[:-RATE]
        norm = np.sqrt(np.maximum(energy * (ref @ ref), 1e-12))
        # Valid cross-correlation via circular FFT, with only the non-wrapping lags retained.
        n = len(search)
        corr = np.fft.irfft(np.fft.rfft(search) * np.fft.rfft(ref, n).conj(), n)[:len(norm)] / norm
        peak = int(corr.argmax())
        lag = peak - radius
        if abs(lag) < 48 or corr[peak] < 0.85:
            return None
        score = corr[peak]
        corr[max(0, peak-48):peak+49] = 0
        if corr.max() >= score - 0.1:
            return None
        lags.append(lag)
    return lags[0] / RATE if abs(lags[0] - lags[1]) <= 1 else None


def _sound(a, b, parts, changes, cancel, aac, follows):
    x, y = a.audio, b.audio
    if x is None or y is None:
        if x is not None or y is not None:
            changes.append(dict(track="mix", kind="insert" if x is None else "delete",
                                before_s=None if x is None else [0, len(x)/RATE],
                                after_s=None if y is None else [0, len(y)/RATE], anchor_s=0))
        return
    spots = []
    for left, right, n, lag, _ in parts:
        j = round(b.times[right]*RATE)
        length = round((b.times[right+n] - b.times[right])*RATE)
        i, stays = j + round(lag*RATE), True
        if follows:
            i = max(range(i-2, i+3), key=lambda at: _alike(x, y, at, j, length))  # each start was rounded to a sample
            if i != j and _alike(x, y, j, j, length) > max(.5, _alike(x, y, i, j, length) + .1):
                i, stays = j, False  # music that plays straight on over a cut
        # Keep any audio beyond the last picture when the two pictures end together.
        ends = stays and left+n == len(a.picture) and right+n == len(b.picture)
        if ends:
            length = max(length, len(x)-i, len(y)-j)
        skip = max(0, -i)
        spots.append((i+skip, j+skip, length-skip, (follows and left+right > 0, follows)))
    level = _level(x, y, spots)
    if abs(level) >= TOLERANCES["mix_level_db"]:
        changes.append(dict(track="mix", kind="level", gain_db=round(level, 2),
                            before_s=[0, len(x)/RATE], after_s=[0, len(y)/RATE]))
    for i, j, length, cut in spots:
        changes += _mix(x, y, i, j, length, cancel, aac=aac, cut=cut, level=level)


def _alike(x, y, i, j, length):
    """How well two stretches of sound match at any level, up to 1."""
    skip, length = max(0, -i), min(length, 20*RATE)
    old, new = x[i+skip:i+length], y[j+skip:j+length]
    n = min(len(old), len(new))
    old, new = old[:n], new[:n]
    return float(np.vdot(old, new) / np.sqrt(max(np.vdot(old, old) * np.vdot(new, new), 1e-12)))


def _level(x, y, spots):
    """How many dB louder nearly all of the mix became. A cut changes its measured loudness, and so the level of the rest."""
    step = BLOCK * max(1, sum(length for *_, length, _ in spots) // BLOCK // 2000)
    at = [(i+k, j+k) for i, j, length, _ in spots for k in range(0, length-BLOCK, step) if i+k+BLOCK <= len(x) and j+k+BLOCK <= len(y)]
    if not at:
        return 0.
    old, new = (np.array([np.mean(track[s:s+BLOCK]**2) for s in starts]) for track, starts in zip((x, y), zip(*at)))
    audible = np.minimum(old, new) > TOLERANCES["mix_floor"]**2
    if audible.sum() < 50:
        return 0.
    gains = 10 * np.log10(new[audible] / old[audible])
    level = float(np.median(gains))
    return level if np.mean(np.abs(gains - level) < .5) > .75 else 0.


def _one_encode(x, y, i, j, length):
    """Whether some audible block is the same to the bit. Two encoders, or packets that start elsewhere, leave none."""
    return any(x[i+k:i+k+BLOCK].any() and np.array_equal(x[i+k:i+k+BLOCK], y[j+k:j+k+BLOCK]) for k in range(0, length, 10*BLOCK))


def _mix(x, y, i, j, length, cancel, *, aac=False, cut=(False, False), level=0.):
    """What differs beside a change of `level` dB."""
    count = (length + BLOCK - 1) // BLOCK
    flagged = np.zeros((count, 2), dtype=bool)
    confirmed, sustained = np.zeros_like(flagged), np.ones_like(flagged)
    energy = np.zeros((count, 2))
    peaks = np.zeros(count + 16, dtype=bool)  # block k is peaks[k + 15]
    # A trim across AAC frame boundaries, a new level or another encoder puts transients in different windows.
    # Require support over 200 ms for small residuals, retaining brief large changes.
    regroup = aac and (any(cut) or (i-j) % 1024 != 0 or not _one_encode(x, y, i, j, length))
    for k in range(0, count, 250):
        media.check_cancel(cancel)
        width = min(250, count - k)
        start, end = k * BLOCK, min(length, (k + width) * BLOCK)

        def blocks(track, offset):
            part = track[offset+start:offset+end]
            return np.pad(part, ((0, width*BLOCK-len(part)), (0, 0))).reshape(width, BLOCK, 2)

        old, new = blocks(x, i), blocks(y, j)
        if not np.isfinite(old).all() or not np.isfinite(new).all():
            raise ValueError("Non-finite samples in the mix")
        levels = np.mean(old**2, axis=1), np.mean(new**2, axis=1)
        energy[k:k+width] = np.column_stack([power.sum(axis=1) for power in levels])
        if level:
            # A limiter holds the peaks near full scale and lets go over 300 ms. There, a block changed by anything from
            # nothing to all of it.
            peaks[k+15:k+15+width] = np.maximum(np.abs(old), np.abs(new)).max(axis=(1, 2)) > .79
            held = np.lib.stride_tricks.sliding_window_view(peaks[k:k+width+16], 17).any(axis=1)[:, None]
            full = 10**(level/20)
            scale = np.where(held, np.sqrt(levels[1] / np.maximum(levels[0], 1e-12)).clip(*sorted((1., full))), full)
            old = old * scale[:, None].astype(np.float32)
            levels = levels[0] * scale**2, levels[1]
        residual = np.mean((new-old)**2, axis=1)
        # AAC can change the waveform of a transient with almost no change in level.
        # Keep a sensitive gain test separate from the larger same-level residual.
        loud, quiet = np.maximum(*levels), np.minimum(*levels)
        heard = loud
        if regroup or any(cut):  # an attack hides the noise AAC spreads just before and after it
            near = np.pad(loud, ((1, 1), (0, 0)))
            heard = np.maximum(loud, np.maximum(near[:-2], near[2:]))
        gain = loud - quiet > heard * (1 - 10**(-TOLERANCES["mix_level_db"] / 10))
        waveform = residual > heard * TOLERANCES["mix_residual"]**2
        mask = gain | waveform
        flagged[k:k+width] = (loud > TOLERANCES["mix_floor"]**2) & mask
        if aac:
            strong = ((loud - quiet > heard * (1 - 10**(-TOLERANCES["aac_strong_db"]/10)))
                      | (residual > heard * TOLERANCES["aac_strong_residual"]**2))
            if regroup:
                sums = [np.add.reduceat(matrix, np.arange(0, width, 10), axis=0) for matrix in (*levels, residual)]
                high, low = np.maximum(*sums[:2]), np.minimum(*sums[:2])
                lasting = ((high > low * 10**(TOLERANCES["mix_level_db"]/10))
                           | (sums[2] > high * TOLERANCES["mix_residual"]**2))
                sustained[k:k+width] = np.repeat(lasting, 10, axis=0)[:width]
            else:
                # Recover cosine similarity from the error power. A short, clean gain
                # preserves the waveform even when no neighbouring block changed.
                similar = loud + quiet - residual > 2 * TOLERANCES["aac_gain_correlation"] * np.sqrt(loud * quiet)
                strong |= gain & similar
            confirmed[k:k+width] = strong
    if aac:
        # Confirm weak transients on the same channel, across chunk boundaries.
        confirmed[1:] |= flagged[:-1] & sustained[1:]
        confirmed[:-1] |= flagged[1:] & sustained[:-1]
        flagged &= confirmed
    changed = flagged.any(axis=1)
    changed[:JOIN if cut[0] else 0] = changed[max(0, count-JOIN) if cut[1] else count:] = False
    if regroup or any(cut):  # what plays under the shots is now at another point. It shows wherever they are quiet
        for (_, end), (start, _) in pairwise(_ranges(changed)):
            changed[end:start] |= start - end <= RATE // BLOCK
    offset = _audio_offset(x[i:i+length], y[j:j+length], cancel) if changed.mean() > 0.8 else None
    if offset is not None:
        # The full span stays marked as changed, including any coincident level edits.
        return [dict(track="mix", kind="shift", offset_s=offset,
                     before_s=[i/RATE, (i+length)/RATE], after_s=[j/RATE, (j+length)/RATE])]
    changes = []
    for s, e in _ranges(changed):
        start, end = s*BLOCK, min(length, e*BLOCK)
        old, new = energy[s:e].sum(axis=0)
        muted = old > 0 and np.median(energy[s:e, 1]) < 1e-8
        audible = energy[s:e].min(axis=1) > TOLERANCES["mix_floor"]**2
        gains = 10 * np.log10(energy[s:e, 1][audible] / energy[s:e, 0][audible])
        changes.append(dict(track="mix", kind="mute" if muted else "replace",
                            before_samples=[i+start, i+end], after_samples=[j+start, j+end],
                            before_s=[(i+start)/RATE, (i+end)/RATE], after_s=[(j+start)/RATE, (j+end)/RATE],
                            median_gain_db=round(float(np.median(gains)), 2) if len(gains) else None,
                            gain_db=round(float(10*np.log10(new/old)), 2) if old and new else None))
    return changes


def _windows(changes, side, duration):
    windows = []
    for start, end in sorted(c[side] or [c["anchor_s"]]*2 for c in changes):
        start, end = max(0, min(duration, start)-1), min(duration, end+1)
        if windows and start <= windows[-1][1]:
            windows[-1][1] = max(windows[-1][1], end)
        else:
            windows.append([start, end])
    return windows


def review_queue(result):
    """Pair padded windows on both clocks. A deletion keeps its playable old side."""
    changes = result["changes"]
    failed = {cid for r in result["rules"] if r["state"] == "fail" for cid in r["changes"]}
    missing = any(r.get("op") in ("change_within", "move_region") and r["state"] == "fail" and not r["changes"]
                  for r in result["rules"])
    if missing or not result["alignment"] or any(r["state"] == "unknown" for r in result["rules"]) or not changes:
        return [dict(before_s=[0, result["base"]["duration_s"]], after_s=[0, result["candidate"]["duration_s"]],
                     ids=[c["id"] for c in changes], full=True)]
    queue = []
    last_group = None
    for c in changes:
        pair = {key: _windows([c], key, result[side]["duration_s"])[0]
                for key, side in (("before_s", "base"), ("after_s", "candidate"))}
        # Keep a deletion playable even if a long violation overlaps it on both clocks.
        group = (c["id"] in failed, c["before_s"] is None, c["after_s"] is None, c.get("kind") == "level")
        if queue and group == last_group and all(pair[key][0] <= queue[-1][key][1] for key in pair):
            for key, (a, b) in pair.items():
                queue[-1][key] = [min(a, queue[-1][key][0]), max(b, queue[-1][key][1])]
            queue[-1]["ids"].append(c["id"])
        else:
            queue.append(dict(**pair, ids=[c["id"]]))
        last_group = group
    # A sustained violation is more useful to audition first than isolated codec transients.
    spans = {c["id"]: max(end - start for start, end in filter(None, (c["before_s"], c["after_s"])))
             for c in changes if c["id"] in failed}
    return sorted(queue, key=lambda window: -max((spans.get(cid, 0) for cid in window["ids"]), default=0))


def highlights(result, focus=None):
    """Short listening/viewing cues. Only measured changes qualify. The complete queue remains authoritative."""
    if result["verification"] not in ("pass", "not_requested") or len(result["alignment"]) != 1:
        return []
    clock = result["alignment"][0]
    if clock["before_s"] != clock["after_s"]:
        return []
    duration = min(clock["after_s"][1], result["base"]["duration_s"], result["candidate"]["duration_s"])
    if duration <= 0:
        return []
    # An inserted or removed soundtrack is audible against silence on the same
    # picture clock. Use that span only for listening, not for the evidence.
    changes = []
    for c in result["changes"]:
        if c["track"] == "timeline":
            return []
        if not c["before_s"] or not c["after_s"]:
            span = c["after_s"] or c["before_s"]
            if c["track"] != "mix" or c["kind"] not in ("insert", "delete") or not span:
                return []
            c = {**c, "after_s": [span[0], min(span[1], duration)], "stream_change": True}
        changes.append(c)
    cues = []
    labels = {"mix": "Audio", "picture": "Picture"}

    def add(change, at=None, label=None):
        start, end = change["after_s"]
        track = change["track"]
        length = min(duration, 2. if change.get("stream_change") else max(2., min(2.5, end - start)))
        center = (start + end) / 2 if at is None else at
        left = center - length / 2
        if end - start <= length:
            left = max(end - length, min(start, left))
        left = max(0., min(duration - length, left))
        if any(c["track"] == track and min(left + length, c["after_s"][1]) - max(left, c["after_s"][0]) > length / 2
               for c in cues):
            return
        title = " ".join(label.split())[:64] if isinstance(label, str) else ""
        span = [round(left, 6), round(left + length, 6)]
        cues.append(dict(track=track, label=title or labels[track], ids=[change["id"]], before_s=span, after_s=span))

    # Suggestions can name and order real evidence, never create evidence or change a verdict.
    for hint in focus[:3] if isinstance(focus, list) else ():
        if not isinstance(hint, dict) or type(hint.get("at")) not in (int, float):
            continue
        at = hint["at"]
        match = next((c for c in changes if c["track"] == hint.get("track")
                      and c["track"] in labels and c["after_s"][0] <= at < c["after_s"][1]), None)
        if match:
            add(match, at, hint.get("label"))
    # Fill in missing tracks with their longest sustained change.
    ranked = sorted((c for c in changes if c["track"] in labels),
                    key=lambda c: c["after_s"][0] - c["after_s"][1])
    for c in ranked:
        if len(cues) < 3 and not any(q["track"] == c["track"] for q in cues):
            add(c)
    if not focus:
        cues.sort(key=lambda c: c["after_s"][0])
    return cues


def export_ab(result, output):
    """A listening copy. Keep both sides at the same level and never replace either delivery."""
    from . import timeline
    dest = Path(output).expanduser().absolute()
    if dest.suffix.lower() != ".mp4" or dest.exists():
        raise ValueError("Give a new .mp4 path for the A/B review.")
    if not result["highlights"]:
        raise ValueError("No safe A/B excerpts. Review the full comparison.")
    base = result["base"]
    w, h = base["width"], base["height"]
    # Use one common frame clock. Round down the cap so six excerpts still fit in 15 s.
    fps = Fraction(base["fps"])
    video, labels = [], []
    frame = 0
    for i, cue in enumerate(result["highlights"], 1):
        for side, key, title in (("base", "before_s", "A  Before"), ("candidate", "after_s", "B  After")):
            a, b = cue[key]
            count = min(round((b - a) * fps), int(2.5 * fps))
            if count < 1:
                raise ValueError("No complete A/B frame at this frame rate.")
            length = float(count / fps)
            start = max(0., min(a, result[side]["duration_s"] - length))
            video.append({"source": result[side]["path"], "in": start, "out": start + length, "fit": "pad"})
            labels.append({"text": f"{i:02}   {cue['label'][:26]}     {title}", "position": "top", "size": 0.046,
                           "start": float(frame / fps), "end": float((frame + count) / fps), "background": "#171526"})
            frame += count
    cut = timeline.normalize(dict(video=video, overlays=labels, size=f"{w}x{h}", fps=base["fps"],
                                  captions=False, loudness=False))
    dest.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=dest.parent) as folder:
        movie = Path(folder) / "review.mp4"
        render._encode(cut, movie, captioning.caption_cues(cut, []), False)
        storage.link(movie, dest)
    return str(dest)


def _identity(path):
    stat = path.stat()
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def native_similarity(paths, frames, cancel, *, masks=(), offsets=None):
    """Per-frame YUV SSIM. Compare matching content, even if a shot has moved in time."""
    cover = ",".join(f"drawbox=x={x}:y={y}:w={w}:h={h}:color=black:t=fill:enable='between(n,{a},{b-1})'"
                     for x, y, w, h, a, b in masks)
    graph = "[0:V:0][1:V:0]"
    if offsets is not None:
        graph = "".join(f"[{i}:V:0]trim=start_frame={start}:end_frame={start + frames},"
                        f"setpts=PTS-STARTPTS[s{i}];" for i, start in enumerate(offsets)) + "[s0][s1]"
    elif cover:
        graph = f"[0:V:0]{cover}[a];[1:V:0]{cover}[b];[a][b]"
    graph += "ssim=shortest=1:stats_file=-"
    args = [media.ffmpeg(), "-v", "error", "-nostdin", "-xerror", "-i", str(paths[0]), "-i", str(paths[1]),
            "-filter_complex", graph, "-an", "-f", "null", "-"]
    r = media.capture(args, cancel=cancel)
    rows = re.findall(rb"^n:(\d+) .*?All:([\d.-]+)", r.stdout, re.M)
    if r.returncode or len(rows) != frames or any(int(row[0]) != i + 1 for i, row in enumerate(rows)):
        raise ValueError("Could not verify all matching frames. Your edit is unchanged.")
    return [float(value) for _, value in rows]


def _picture_guard(a, b, window, paths, cancel):
    """A visual proposal may change one span only. Reuse both decodes, including the full PCM mix."""
    start, end = window
    exact = a.checksums[:start] == b.checksums[:start] and a.checksums[end:] == b.checksums[end:]
    clock = np.array_equal(a.times, b.times)
    outside = None
    if clock and not exact:
        scores = native_similarity(paths, len(a.picture), cancel)
        outside = min(scores[:start] + scores[end:])
    return {
        "window_frames": [start, end],
        "clock_equal": clock,
        "mix_equal": (a.audio is b.audio if a.audio is None or b.audio is None else np.array_equal(a.audio, b.audio)),
        "outside_exact": exact,
        "outside_min_ssim": outside,
    }


@contextmanager
def reference(path):
    """A decoded master for one sequential set of comparisons. No frames persist between requests."""
    path = Path(path).resolve(strict=True)
    expected = _identity(path)
    saved = None
    with TemporaryDirectory(prefix="framx-master-") as folder:
        def load(info, cancel):
            nonlocal saved
            media.check_cancel(cancel)
            if Path(info["path"]) != path or _identity(path) != expected:
                raise ValueError("The master changed between comparisons. Reopen it before exporting.")
            if saved is None:
                decoded = _decode(info, Path(folder) / "base", cancel)
                if _identity(path) != expected:
                    raise ValueError("The master changed during decoding. Reopen it before exporting.")
                saved = decoded, dict(info)
            info.update(saved[1])
            return saved[0]
        try:
            yield load
        finally:
            saved = None


def compare(before, after, rules=None, report=lambda frac, msg: None, cancel=None, *, focus=None,
            picture_window=None, load_reference=None, spans=None, same=None):
    """`spans` says where the timelines of the two movies show the same moments (timeline_diff.aligned). With another length,
    the pictures and the sound are compared there, and the rest is what was cut, added or replaced. `same` is what
    partial.unchanged found of an edit framx has just made. Those frames are equal and are not decoded."""
    from . import displacement, verify
    request = verify.parse(rules)
    paths = [Path(p).expanduser().resolve(strict=True) for p in (before, after)]
    versions = [_identity(p) for p in paths]
    base, candidate = [inspect(p, cancel) for p in paths]
    changes, alignment, coverage = [], [], []
    with TemporaryDirectory(prefix="framx-diff-") as folder:
        report(0.05, "Decoding both movies")
        copied, sizes = same or ([], None)
        seen = [np.ones(size, dtype=bool) for size in sizes] if copied else (None, None)
        for first, end, shift in copied:
            seen[0][first+shift:end+shift] = seen[1][first:end] = False
        with ThreadPoolExecutor(2) as pool:
            a = pool.submit(load_reference, base, cancel) if load_reference else pool.submit(_decode, base, Path(folder) / "before", cancel, seen[0])
            b = pool.submit(_decode, candidate, Path(folder) / "after", cancel, seen[1])
        a, b = a.result(), b.result()
        if picture_window is not None:
            guard = _picture_guard(a, b, picture_window, paths, cancel)
        report(0.75, "Comparing pictures and sound")
        same_length = len(a.picture) == len(b.picture)
        parts = _follow(a, b, spans, cancel) if spans and not same_length else None
        basis = "timeline" if parts else "clock" if same_length else "decoded"
        if not parts and (match := _align(a, b, cancel)):
            parts = [(*match, float(a.times[match[0]] - b.times[match[1]]), False)]
        if (not parts or same_length) and not copied:
            shift = _picture_shift(a, b, cancel)
            if shift is not None:
                changes.append(dict(track="picture", kind="shift", offset_s=shift,
                                    before_s=[0, base["duration_s"]], after_s=[0, candidate["duration_s"]]))
        if not parts:
            coverage.append(dict(track="timeline", state="unknown", reason="No unique common clock. Review both files."))
        else:
            runs = _joined(parts)
            for left, right, n, _ in runs:
                alignment.append(dict(before_s=_seconds(a.times, left, left+n), after_s=_seconds(b.times, right, right+n),
                                      frame_s=float(a.times[left+1] - a.times[left]), basis=basis))
            _apart(a, b, runs, changes)
            if (base["width"], base["height"]) != (candidate["width"], candidate["height"]):
                changes.append(dict(track="picture", kind="resize", before_s=[0, base["duration_s"]],
                                    after_s=[0, candidate["duration_s"]]))
            between = None
            if basis == "timeline":
                between, step = np.zeros(len(b.picture), dtype=bool), a.times[1] - a.times[0]
                for _, right, n, lag, _ in parts:
                    between[right:right+n] = abs(lag/step - round(lag/step)) > .01
            exact = all([_pictures(a, b, *run[:3], changes, cancel, between) for run in runs])
            coverage.append(dict(track="picture", state="checked" if exact else "approximate",
                                 reason="Frame checksums match." if exact else "RGB tiles can miss small or low-contrast edits."))
            _sound(a, b, parts, changes, cancel, any("aac" in f["format"] for f in (base, candidate)), basis == "timeline")
            coverage.append(dict(track="mix", state="checked", reason="Stereo mix only. Individual stems are unverified."))
        movements = displacement.measure(request, base, candidate, a, b, cancel)
    media.check_cancel(cancel)
    if versions != [_identity(p) for p in paths]:
        raise ValueError("A file changed during comparison. Run the comparison again.")
    changes.sort(key=lambda c: (c["kind"] == "level", c["before_s"][0] if c["before_s"] else c["anchor_s"]))
    for i, change in enumerate(changes, 1):
        change.update(id=f"d{i}", evidence=["decoded"])
    review = {key: _windows([c for c in changes if c["kind"] != "level"] or changes, key, info["duration_s"]) if parts else [[0, info["duration_s"]]]
              for key, info in (("before_s", base), ("after_s", candidate))}
    result = dict(schema=1, base=base, candidate=candidate, alignment=alignment, changes=changes, review=review,
                  tolerances=TOLERANCES, coverage=coverage)
    if picture_window is not None:
        result["picture_guard"] = guard
    verify.evaluate(request, result, movements)
    result["highlights"] = highlights(result, focus)
    first = review_queue(result)[0]
    # Compute this before MCP pagination. Do not repeat an unbounded list of IDs.
    ids = first["ids"][:12]
    removed = any(c["id"] in ids and c["after_s"] is None for c in changes)
    side = "both" if first.get("full") else "before" if removed else "after"
    result["first_review"] = {**first, "side": side, "ids": ids, "total_changes": len(first["ids"])}
    if first.get("full") and (request or any(c["state"] == "approximate" for c in coverage)):
        result["review"] = {key: [first[key]] for key in ("before_s", "after_s")}
    report(1, "Comparison complete")
    return result


def summary(result):
    total = result.get("total_changes", len(result["changes"]))
    lines = [f"{total} detected changes. Verification {result['verification']}."]
    if not result["alignment"]:
        lines.insert(0, "Alignment unresolved. Review both movies in full.")
    elif first := result.get("first_review"):
        if first.get("full"):
            lines.append("Review both movies in full.")
        else:
            side = first["side"] + "_s"
            start, end = first[side]
            lines.append(f"Review first on the {'original' if side == 'before_s' else 'revision'} "
                         f"from {start:.3f} to {end:.3f} s.")
    for cue in result.get("highlights", []):
        a, b = cue["after_s"]
        lines.append(f"A/B {cue['label']} ({cue['track']}, {cue['ids'][0]}) {a:.3f} to {b:.3f} s.")
    if total > len(result["changes"]):
        lines.append(f"Page starts at offset {result['offset']} and contains {len(result['changes'])} changes.")
    for row in result["changes"][:12]:
        def span(times):
            return f"[{times[0]:.3f}, {times[1]:.3f}) s" if times else "absent"
        gain = f" ({row['gain_db']:+g} dB)" if row.get("gain_db") is not None else ""
        offset = f" ({row['offset_s']:+.3f} s)" if "offset_s" in row else ""
        lines.append(f"{row['id']} {row['track']} {row['kind']} {span(row['before_s'])} to {span(row['after_s'])}{gain}{offset}")
    if len(result["changes"]) > 12:
        lines.append("See the structured report for the remaining changes.")
    lines += [f"{row['id']} {row['state']}. {row['reason']}" for row in result["rules"]]
    return "\n".join(lines + [row["reason"] for row in result["coverage"]])
