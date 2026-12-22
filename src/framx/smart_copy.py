"""Copy verified H.264 packets for sound edits and unchanged regions around revised layers."""
from fractions import Fraction
import math
import re
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from . import media, timeline


def boundaries(n):
    """Give short opening titles and ordinary clip boundaries clean edit points."""
    rate = timeline.rate(n)
    starts = {clip["start"] for clip in n["video"][:32]}
    for second in range(1, 7):
        starts.update((round(second * rate), n["frames"] - round(second * rate)))
    starts.update(round(second * rate) for second in range(8, int(n["duration"]), 2))
    for layer in n["overlays"][:24]:
        starts.update(timeline.overlay_frames(layer, rate))
    return sorted(k for k in starts if 0 < k < n["frames"])


def encoder_options(n):
    rate = timeline.rate(n)
    points = ",".join(f"{float(k/rate):.9f}" for k in boundaries(n))
    return ["-force_key_frames", points, "-forced-idr", "1"] if points else []


def _run(*args, cancel):
    proc = media.capture([media.ffmpeg(), "-nostdin", "-loglevel", "error", "-xerror", *map(str, args)],
                         cancel=cancel, text=True, check=True)
    return proc.stdout


def seek(frame, rate):
    """Open an input on this frame. Round up to the microsecond, so a keyframe there is not missed."""
    return ["-ss", f"{math.ceil(frame / rate * 1_000_000) / 1_000_000:.6f}"] if frame else []


def packets(path, n, cancel, first=None):
    """Only accept one square-pixel SDR frame per tick, beginning at zero, including B-frame reorder.
    Give first to read the timeline out of a longer movie. It must open on a keyframe there and need no later packet."""
    count = n["frames"] + (first is None)  # one more proves that a whole movie ends with the timeline
    record = media.capture([media.ffmpeg(), "-nostdin", "-hide_banner", "-xerror", *seek(first, timeline.rate(n)),
                            "-i", str(path), "-map", "0:v:0", "-c:v", "copy", "-frames:v", str(count),
                            "-f", "framehash", "-hash", "sha256", "-"], text=True, cancel=cancel)
    report = record.stdout
    w, h = n["size"]
    tb = re.search(r"^#tb 0: (\d+/\d+)$", report, re.M)
    codec = n.get("codec", "h264")
    if (record.returncode or not tb or f"#codec_id 0: {codec}\n" not in report or "#sar 0: 1/1\n" not in report
            or f"#dimensions 0: {w}x{h}\n" not in report or "rotation of" in record.stderr
            or not re.search(rf"Video: {codec} .*, yuv420p(?:\(|,)", record.stderr)):
        return None
    step = Fraction(tb[1]) * timeline.rate(n)
    packets = re.findall(r"^0,\s*-?\d+,\s*(-?\d+),\s*(\d+),\s*\d+,\s*([a-f0-9]{64})$", report, re.M)
    if len(packets) != n["frames"] or any(int(d) * step != 1 for _, d, _ in packets):
        return None
    ordered = sorted((int(pts) * step, digest) for pts, _, digest in packets)
    if all(pts == i for i, (pts, _) in enumerate(ordered)):
        return [digest for _, digest in ordered]


def _edges(path, first, n, cancel):
    """The nearest frames where a copy could start and end, for a range that misses them."""
    rate = timeline.rate(n)
    rows = _run(*seek(first, rate), "-i", path, "-map", "0:v:0", "-c:v", "copy",
                "-frames:v", n["frames"] + round(30 * rate), "-f", "framecrc", "-", cancel=cancel)
    step = Fraction(re.search(r"^#tb 0: (\d+/\d+)$", rows, re.M)[1]) * rate
    order = [(first + round(int(pts) * step), "F=" not in rest)  # framecrc flags every packet except a keyframe
             for pts, rest in re.findall(r"^0,\s*-?\d+,\s*(-?\d+),(.*)$", rows, re.M)]
    starts, ends, low, high, seen, later = [], [], order[0][0], 0, 0, math.inf
    for k, key in reversed(order):
        if key and k < later:  # an open group also shows pictures from before its keyframe
            starts.append(k)
        later = min(later, k)
    for k, _ in order:
        high, seen = max(high, k), seen + (k >= low)
        if high - low + 1 == seen:  # every picture up to here has been sent, none waits for a later packet
            ends.append(high + 1)
    stop = first + n["frames"]

    def near(edges, k):
        return sorted({*[e for e in edges if e <= k][-1:], *[e for e in edges if e >= k][:1]})
    return near([k for k in reversed(starts) if k < stop], first), near(ends, stop)


def excerpt(path, first, n, cancel):
    """Packets for one kept range of a movie. When they cannot stand alone, name the closest cuts that can."""
    if digests := packets(path, n, cancel, first):
        return path, digests, first
    if packets(path, {**n, "frames": 1}, cancel, 0):  # a suitable movie, cut between keyframes
        starts, ends = (" or ".join(f"{float(k / timeline.rate(n)):.3f}".rstrip("0").rstrip(".") for k in edges) or "no nearby time"
                        for edges in _edges(path, first, n, cancel))
        raise ValueError(f"codec copy cannot cut there without re-encoding. The nearest clean start is {starts} "
                         f"and the nearest clean end is {ends} seconds. Use those times or omit codec for the exact range.")


def original_picture(n, cancel, *, part=False):
    """For an audio-only change, require an unmodified whole video. Only a request to copy may trim it, with part."""
    if len(n["video"]) != 1 or not part and (n["duration"] > 600 or n["frames"] > 36000) or any(
            n.get(k) for k in ("overlays", "subtitles", "captions", "caption_file", "fade_in", "fade_out", "filters")):
        return None
    c = n["video"][0]
    if (c["kind"] != "clip" or c["speed"] != 1 or c["focus"] != [.5, .5] or
            any(c.get(k) for k in (
                "hdr", "filters", "zoom", "look", "reverse", "camera", "caption_safe", "slide_window", "link", "auto_window", "auto_surround", "slide_panels", "blur_edges"))):
        return None
    path = Path(c["source"])
    if path.suffix.lower() not in ((".mp4", ".mov", ".m4v") if part else (".mp4",)):
        return None
    if c["in"] or c["out"] != media.probe(path, cancel=cancel)["duration"]:
        return excerpt(path, round(c["in"] * timeline.rate(n)), n, cancel) if part else None
    if digests := packets(path, n, cancel):
        return path, digests, None


def _decoded(path, cancel):
    # The per-frame records include each frame's timestamp, duration, size and checksum.
    lines = _run("-i", path, "-map", "0:v:0", "-fps_mode", "passthrough",
                 "-f", "framecrc", "-", cancel=cancel)
    return [line for line in lines.splitlines() if line and not line.startswith("#")]


def retain(base, movie, n, ranges, cancel):
    """Copy untouched prefix and suffix at clean boundaries. Verify both inputs against the full decode."""
    if not ranges or n["duration"] > 90:
        return []
    start, stop = ranges[0][0], ranges[-1][1]
    points = boundaries(n)
    start = start if start in points else 0
    stop = stop if stop in points else n["frames"]
    keep = [[a, b] for a, b in ((0, start), (stop, n["frames"])) if a < b]
    if not keep or start >= stop:
        return []
    # A recording that names its colours differently cannot share a stream with the new pictures.
    named = [re.search(r"Video: .*?, (yuv\w+(?:\([^)]*\))?)", media.capture(
        [media.ffmpeg(), "-hide_banner", "-i", str(path)], cancel=cancel, text=True).stderr)[1] for path in (base, movie)]
    if named[0] != named[1]:
        return []
    fps = timeline.rate(n)
    segments = [(0, start, base), (start, stop, movie), (stop, n["frames"], base)]
    try:
        with TemporaryDirectory(prefix=".splice-", dir=movie.parent) as name:
            folder = Path(name)
            lines = ["ffconcat version 1.0"]
            for i, (a, b, path) in enumerate(segments):
                if a == b:
                    continue
                part = folder / f"clip{i}.mp4"
                seek = ["-ss", f"{float(a / fps):.9f}"] if a else []
                _run(*seek, "-i", path, "-map", "0:v:0", "-frames:v", b-a, "-c:v", "copy", part, cancel=cancel)
                lines.extend((f"file {part.name}", f"duration {float((b-a)/fps):.9f}"))
            parts, joined = folder/"parts", folder/"joined.mp4"
            parts.write_text("\n".join(lines) + "\n")
            _run("-f", "concat", "-i", parts, "-i", movie, "-map", "0:v:0", "-map", "1:a:0?",
                 "-c", "copy", "-movflags", "+faststart", joined, cancel=cancel)
            actual = _decoded(joined, cancel)
            original, changed = _decoded(base, cancel), _decoded(movie, cancel)
            if (any(len(frames) != n["frames"] for frames in (actual, original, changed))
                    or actual != original[:start] + changed[start:stop] + original[stop:]):
                return []
            joined.replace(movie)
    except (OSError, subprocess.SubprocessError):
        media.check_cancel(cancel)
        return []
    return keep
