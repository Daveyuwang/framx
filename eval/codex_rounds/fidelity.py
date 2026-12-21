"""Frame preservation on the unadorned, same-size trims and the file-size revisions.

Use decoded full-size luma. Seek to the nearest nominal frame, with no alignment
search or per-arm corrections. A single-frame difference in a moving shot can
affect this measure. Report the trimmed audio level separately. Neither measure
can rank creative decisions.
"""
import argparse
from functools import lru_cache
import json
from pathlib import Path
import re

import numpy as np

from .evidence import read, sha
from .measure import execute, probe


@lru_cache(maxsize=128)
def ssim(reference, copy, offset, count):
    src, out = probe(reference, False), probe(copy, False)
    if src["size"] != out["size"] or abs(src["fps"]-out["fps"]) > .001:
        return {"skipped":"Different size or clock"}
    start = round(offset*src["fps"])
    vf = (f"[0:v:0]trim=start_frame={start}:end_frame={start+count},settb=1/1000,setpts=N*40[ref];"
          "[1:v:0]settb=1/1000,setpts=N*40[out];[out][ref]ssim=stats_file=-:shortest=1")
    lines = execute("ffmpeg", "-nostdin", "-v", "error", "-xerror", "-i", str(reference), "-i", str(copy),
                    "-filter_complex", vf, "-an", "-fps_mode", "passthrough", "-f", "null", "-")
    scores = np.array([float(v) for v in re.findall(rb"\bY:([-0-9.]+)", lines)])
    if len(scores) != count or not np.isfinite(scores).all():
        raise ValueError(f"Expected {count} scores, found {len(scores)}")
    return {"start_frame": start, "count": count, "mean": round(float(scores.mean()), 6),
            "p10": round(float(np.percentile(scores,10)), 6), "minimum": round(float(scores.min()), 6)}


def cut_audio(reference, copy, start, duration):
    """RMS over both channels at the requested times, excluding 200 ms on each edge.

    Small shifts are reported independently by the mono timing check. Do not shift one
    copy to improve the level match or include the fades in only one of the two samples.
    """
    def samples(path, offset):
        raw = execute("ffmpeg", "-v", "error", "-nostdin", "-xerror", "-i", str(path), "-map", "0:a:0",
                      "-af", f"aresample=48000:async=1:first_pts=0,atrim=start={offset+.2:.6f}:duration={duration-.4:.6f}",
                      "-ac", "2", "-f", "f32le", "-")
        return np.frombuffer(raw, dtype="<f4")

    before, after = samples(reference, start), samples(copy, 0)
    if len(before) != len(after) or len(before) != 2*round((duration-.4)*48000):
        return {"skipped": "Incomplete sound window"}
    power = [np.mean(x*x, dtype=np.float64) for x in (before, after)]
    if not all(np.isfinite(x) and x > 1e-10 for x in power):
        return {"skipped": "No measurable signal"}
    return {"rms_change_db":round(float(10*np.log10(power[1]/power[0])), 4),
            "seconds":round(duration-.4, 4)}


def report(docs, sources, movie_path):
    """movie_path maps a complete SHA256 to a local movie. Only digests appear in the result."""
    rows = {}
    for doc in docs:
        for pair in doc["pairs"]:
            case = pair["case"]
            if case not in ("quick", "mix", "trim"):
                continue
            for arm in ("alone", "framx"):
                previous = None
                for row in pair[arm]["turns"]:
                    t = row["turn"]
                    path = None
                    if row["movies"]:
                        movie, = row["movies"]
                        path = movie_path(movie["sha256"])
                        if sha(path) != movie["sha256"]:
                            raise ValueError("Unexpected movie hash")
                        target = None
                        if case in ("quick", "trim") and t < 3:
                            target = sources / ("Night.mp4" if case == "quick" else "Snow.mp4")
                            start = {"quick": (7,8.5), "trim": (14,16)}[case][t-1]
                        elif t == 3 and case != "quick":
                            target, start = previous, 0
                        if target:
                            score = ssim(target, path, start, movie["media"]["decoded_frames"])
                            if case == "quick" and movie["media"]["audio"]:
                                score = {**score, "audio":cut_audio(target, path, start, (9,7)[t-1])}
                            rows["/".join((doc["tag"],case,arm,str(t)))] = {
                                "reference": sha(target), "movie": movie["sha256"], **score}
                    previous = path
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sources", type=Path)
    parser.add_argument("media", type=Path, help="SHA256 prefix folders, each with movie.mp4")
    parser.add_argument("reports", nargs="+", type=Path)
    args = parser.parse_args()
    results = report(map(read, args.reports), args.sources, lambda k: args.media / k[:18] / "movie.mp4")
    print(json.dumps(results, sort_keys=True, indent=2))
