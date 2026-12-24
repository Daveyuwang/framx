"""Constrain whole movie files without changing the timeline, frame size or audio mix."""
import os
import re

from . import media


def validate(max_bytes):
    if max_bytes is not None and (type(max_bytes) is not int or max_bytes <= 0):
        raise ValueError("max_bytes must be a positive whole number of bytes per movie.")
    return max_bytes


def _run(args, tmp, cancel):
    result = media.capture(args, cwd=tmp, cancel=cancel, text=True)
    if result.returncode:
        raise RuntimeError(f"Could not encode within the file size limit. {result.stderr[-500:]}")
    return result.stdout


def _picture_bytes(movie, tmp, cancel):
    # Count packet payloads without allocating a second copy of the video. The difference
    # from the file size includes the actual AAC track, container and sample tables.
    progress = _run([media.ffmpeg(), "-nostdin", "-v", "error", "-i", str(movie), "-map", "0:v:0",
                     "-c", "copy", "-y", "-f", "data", "-progress", "pipe:1", "-nostats", os.devnull], tmp, cancel)
    sizes = re.findall(r"^total_size=(\d+)", progress, re.M)
    if not sizes or not 0 < int(sizes[-1]) <= movie.stat().st_size:
        raise RuntimeError("Could not measure the picture stream for this file size limit.")
    return int(sizes[-1])


def fit(movie, limit, picture, mux, duration, tmp, report, cancel, *, reference=None):
    """Use the verified previous file for sizing only. Encode from the original graph."""
    measured = reference or movie
    actual = measured.stat().st_size
    limit["original_bytes"] = actual
    maximum = limit["max_bytes"] - limit.get("subtitle_bytes", 0)
    if actual <= maximum:
        if reference:
            raise ValueError("The reference movie changed during compression. Reopen the edit.")
        return
    if reference:
        limit["measured_previous"] = True
    overhead = actual - _picture_bytes(measured, tmp, cancel)
    available = maximum - overhead
    if available < 1000 * duration / 8:
        raise ValueError(f"The {limit['max_bytes']:,} byte limit leaves too little room for video. "
                         f"Audio and container data alone use about {overhead:,} bytes. "
                         "Allow more space or choose a shorter cut. No oversized file was saved.")
    # Reserve room for the codec's rate error. A short or complex shot can overshoot
    # even after two passes, so check the real file and allow one corrected second pass.
    kbps = max(1, int(.96 * available * 8 / duration / 1000))
    def encode_pass(number):
        args = [*picture, "-b:v", f"{kbps}k"]
        if "-x265-params" in args:
            # libx265 reads its own pass number and stats path, in this render's private directory.
            args[args.index("-x265-params") + 1] += f":pass={number}:stats=framx-rate"
        else:
            args.extend(("-passlogfile", "framx-rate", "-pass", str(number)))
        return args

    report(.8, "Measuring picture complexity for the file size limit")
    _run([*encode_pass(1), "-an", "-f", "null", os.devnull], tmp, cancel)
    for attempt in range(2):
        report(.88 + attempt * .06, f"Encoding at {kbps} kb/s for the file size limit")
        _run([*encode_pass(2), *mux, str(movie)], tmp, cancel)
        size = movie.stat().st_size
        if size <= maximum:
            limit["video_kbps"] = kbps
            return
        if kbps == 1:
            break
        kbps = max(1, int(kbps * .94 * available / (size - overhead)))
    raise ValueError(f"The encoded file needs {size:,} bytes, above the {limit['max_bytes']:,} byte limit. "
                     "Allow more space, choose a smaller frame size or shorten the cut. No oversized file was saved.")
