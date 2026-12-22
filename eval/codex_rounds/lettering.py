"""Supplementary frame-level title timing, independent of either editor.

Use the same pair of sampling times for both arms of each task. One should
contain stable lettering and the other should not. Report candidate ranges for
review. A static graphic, moving pattern or fade can confound the measurement.
Never infer a grade or a transcription from the pixel scores alone.
"""
import argparse
import json
import math
from pathlib import Path
import subprocess

import cv2
import numpy as np

from .evidence import read, sha
from .measure import probe


def outline(path, area, info):
    """Return luma and local contrast from one corner at the actual frame rate."""
    width, height = info["size"]
    x, y, w, h = area
    left, top = round(x*width/2)*2, round(y*height/2)*2
    cw = min(round(w*width/2)*2, width-left)
    ch = min(round(h*height/2)*2, height-top)
    tw = min(420, cw)
    th = round(ch*tw/cw)
    vf = f"crop={cw}:{ch}:{left}:{top},scale={tw}:{th}:flags=area,format=gray"
    raw = subprocess.check_output(["ffmpeg", "-v", "error", "-nostdin", "-xerror", "-i", str(path),
                                   "-map", "0:v:0", "-vf", vf, "-fps_mode", "passthrough", "-f", "rawvideo", "-"])
    values = np.frombuffer(raw, np.uint8).reshape(-1, th, tw)
    return info["fps"], np.stack([v.astype(np.float32)-cv2.GaussianBlur(v, (0,0), 2.0) for v in values])


def ranges(mask):
    edges = np.flatnonzero(np.diff(np.r_[0, mask, 0]))
    return edges.reshape(-1, 2).tolist()


def clock(path, count):
    """Use actual display times. A held opening frame can bias all subsequent frame/fps estimates."""
    data = subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                                    "frame=best_effort_timestamp_time,pkt_duration_time,duration_time", "-of", "json",
                                    str(path)])
    frames = json.loads(data)["frames"]
    if len(frames) != count:
        raise ValueError("Title evidence has inconsistent decoded frame counts")
    times = [float(row["best_effort_timestamp_time"]) for row in frames]
    last = frames[-1].get("duration_time") or frames[-1].get("pkt_duration_time")
    times.append(times[-1] + float(last) if last else times[-1] + (times[-1] - times[-2]))
    if any(b <= a for a, b in zip(times, times[1:])):
        raise ValueError("Title evidence needs increasing display times")
    return np.array(times)


def intervals(contrast, fps, on, off, times=None):
    """Project each frame onto the stationary edges present only during the title."""
    if times is None:
        times = np.arange(len(contrast)+1) / fps

    def sample(t):
        box = contrast[(times[:-1] >= t-.22) & (times[:-1] <= t+.22)]
        if not len(box):
            raise ValueError("Choose a time inside the movie")
        return box.mean(axis=0)

    active, empty = sample(on), sample(off)
    template = np.where((active > 19) & (active - empty > 16), active - empty, 0)
    den = float(np.sum(template**2))
    if den < 10_000:
        return None
    signal = (np.einsum("ijk,jk->i", contrast, template)-np.sum(empty*template))/den
    spans = ranges(signal >= .5)
    return {
        "samples_s": [round(on, 4), round(off, 4)],
        "template_pixels": int(np.count_nonzero(template)),
        "frame_spans": spans,
        "seconds": [[round(float(times[a]), 4), round(float(times[b]), 4)] for a, b in spans],
        "fps": float(fps),
    }


def window(case, turn, t):
    """Choose the target area and two reference times from the brief."""
    if case in ("field", "survey", "playlist", "meetup") and turn >= (2 if case == "field" else 3):
        region, on, off = (0.,0.,.5,.26), .9, min(4.5, t-.4)
    elif case == "wild" and turn in (2,3):
        region = (.6,0.,.4,.27)
        on, off = (t-1, 1) if turn == 2 else (1, t-1)
    elif case == "bed" and turn == 3:
        region, on, off = (.6, 0., .4, .27), 3.9, .8
    elif case == "duet" and turn == 3:
        region, on, off = (0., 0., .25, .3), 1., 3.
    elif case == "reminder" and turn == 3:
        region, on, off = (0., 0., .55, .26), .7, t-.45
    elif case == "cutaway" and turn >= 2:
        region, on, off = (.6, 0., .4, .27), (3 if turn == 2 else 2.6), .45
    elif case == "mix" and turn >= 2:
        region, on, off = (.6,0.,.4,.27), 3.9, 6.2
    elif case == "travel" and turn >= 2:
        region, on, off = (.12,.64,.76,.36), .9, t-.8
    elif case == "ride" and turn == 3:
        region, on, off = (.1,0.,.8,.26), 1.5, 5.5
    else:
        return None
    if not 0 < min(on, off) <= max(on, off) < t or not math.isfinite(t):
        return None
    return region, on, off


def timing(path, case, turn):
    info = probe(path, decode=False)
    spec = window(case, turn, info["seconds"])
    if spec is None:
        return None
    region, on, off = spec
    fps, frames = outline(path, region, info)
    times = clock(path, len(frames))
    result = intervals(frames, fps, on, off, times)
    if result is None and case in ("field", "survey", "reminder", "meetup") and info["size"][0] <= info["size"][1]:
        # A letterboxed interview may have its label inside the picture,
        # more than a quarter of the way down a square or vertical frame.
        fps, frames = outline(path, (0., .26, .5, .20), info)
        result = intervals(frames, fps, on, off, times)
    return result


def targets(docs):
    """Score a byte-identical copy once. Avoid confusing the samples for different briefs."""
    movies = {}
    for doc in docs:
        for pair in doc["pairs"]:
            for arm in ("alone", "framx"):
                for row in pair[arm]["turns"]:
                    job = pair["case"], row["turn"]
                    for movie in row["movies"]:
                        t, key = movie["media"]["seconds"], movie["sha256"]
                        spec = window(*job, t)
                        if spec is None:
                            continue
                        earlier = movies.setdefault(key, job)
                        if spec != window(*earlier, t):
                            raise ValueError("One movie appears in different title checks")
    return movies


def report(docs, media):
    evidence = {}
    for key, job in targets(docs).items():
        path = media / key[:18] / "movie.mp4"
        if sha(path) != key:
            raise ValueError("Unexpected movie hash")
        evidence[key] = timing(path, *job)
    return evidence


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("media", type=Path, help="SHA256 prefix folders, each with movie.mp4")
    parser.add_argument("reports", nargs="+", type=Path)
    args = parser.parse_args()
    print(json.dumps(report(map(read, args.reports), args.media), sort_keys=True, allow_nan=False))
