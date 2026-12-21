"""Join independently decodable H.264 sections around a title-only revision."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from . import media, timeline


def boundaries(n):
    """Give short opening titles and ordinary clip boundaries clean edit points."""
    rate = timeline.rate(n)
    starts = {clip["start"] for clip in n["video"][:32]}
    starts.update(round(t * rate) for t in range(1, 7))
    return sorted(k for k in starts if 0 < k < n["frames"])


def encoder_options(n):
    rate = timeline.rate(n)
    points = ",".join(f"{float(k/rate):.9f}" for k in boundaries(n))
    return ["-force_key_frames", points, "-forced-idr", "1"] if points else []


def _run(*args, cancel):
    proc = media.capture([media.ffmpeg(), "-nostdin", "-loglevel", "error", "-xerror", *map(str, args)],
                         cancel=cancel, text=True, check=True)
    return proc.stdout


def _decoded(path, cancel):
    # The per-frame records include each frame's timestamp, duration, size and checksum.
    lines = _run("-i", path, "-map", "0:v:0", "-fps_mode", "passthrough",
                 "-f", "framecrc", "-", cancel=cancel)
    return [line for line in lines.splitlines() if line and not line.startswith("#")]


def retain(base, movie, n, ranges, cancel):
    """For a changed prefix or suffix, use original packets on the opposite side.

    The complete new render stays untouched until the splice passes a second
    decode against both inputs. An older file may have no keyframe at the join.
    """
    if len(ranges) != 1 or n["duration"] > 90:
        return None
    start, stop = ranges[0]
    boundary = start if stop == n["frames"] else stop if start == 0 else None
    if boundary not in boundaries(n):
        return None
    timestamp = f"{float(boundary / timeline.rate(n)):.9f}"
    first, last = (base, movie) if start else (movie, base)
    try:
        with TemporaryDirectory(prefix=".splice-", dir=movie.parent) as name:
            folder = Path(name)
            _run("-i", first, "-map", "0:v:0", "-frames:v", boundary, "-c:v", "copy",
                 folder/"first.mp4", cancel=cancel)
            _run("-ss", timestamp, "-i", last, "-map", "0:v:0", "-c:v", "copy",
                 folder/"last.mp4", cancel=cancel)
            parts, joined = folder/"parts", folder/"joined.mp4"
            parts.write_text(f"ffconcat version 1.0\nfile first.mp4\nduration {timestamp}\nfile last.mp4\n")
            _run("-f", "concat", "-i", parts, "-i", movie, "-map", "0:v:0", "-map", "1:a:0?",
                 "-c", "copy", "-movflags", "+faststart", joined, cancel=cancel)
            actual = _decoded(joined, cancel)
            if (len(actual) != n["frames"] or actual[:boundary] != _decoded(first, cancel)[:boundary]
                    or actual[boundary:] != _decoded(last, cancel)[boundary:]):
                return None
            joined.replace(movie)
    except (OSError, subprocess.SubprocessError):
        media.check_cancel(cancel)
        return None
    return [0, start] if start else [stop, n["frames"]]
