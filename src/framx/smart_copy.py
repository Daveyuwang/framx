"""Copy verified H.264 packets for sound edits and trims."""
from fractions import Fraction
import math
import re
from pathlib import Path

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


def encoder_options(n, first=0):
    rate = timeline.rate(n)
    points = ",".join(f"{float((k-first)/rate):.9f}" for k in boundaries(n) if k > first)
    return ["-force_key_frames", points, "-forced-idr", "1"] if points else []


def _run(*args, cancel):
    proc = media.capture([media.ffmpeg(), "-nostdin", "-loglevel", "error", "-xerror", *map(str, args)],
                         cancel=cancel, text=True, check=True)
    return proc.stdout


def seek(frame, rate):
    """Open an input on this frame. Round up to the microsecond, so a keyframe there is not missed."""
    return ["-ss", f"{math.ceil(frame / rate * 1_000_000) / 1_000_000:.6f}"] if frame else []


def packets(path, n, cancel, first=None):
    """Only accept one square-pixel SDR frame per tick, beginning at zero, including B-frame reorder. Many files leave the shape
    of their pixels open (0/1), and players show those square.
    Give first to read the timeline out of a longer movie. It must open on a keyframe there and need no later packet."""
    count = n["frames"] + (first is None)  # one more proves that a whole movie ends with the timeline
    record = media.capture([media.ffmpeg(), "-nostdin", "-hide_banner", "-xerror", *seek(first, timeline.rate(n)),
                            "-i", str(path), "-map", "0:v:0", "-c:v", "copy", "-frames:v", str(count),
                            "-f", "framehash", "-hash", "sha256", "-"], text=True, cancel=cancel)
    report = record.stdout
    w, h = n["size"]
    tb = re.search(r"^#tb 0: (\d+/\d+)$", report, re.M)
    codec = n.get("codec", "h264")
    if (record.returncode or not tb or f"#codec_id 0: {codec}\n" not in report or not re.search(r"^#sar 0: [01]/1$", report, re.M)
            or f"#dimensions 0: {w}x{h}\n" not in report or "rotation of" in record.stderr
            or not re.search(rf"Video: {codec} .*, yuvj?420p(?:\(|,)", record.stderr)):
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
    if len(n["video"]) != 1 or any(
            n.get(k) for k in ("overlays", "subtitles", "captions", "caption_file", "fade_in", "fade_out", "filters")):
        return None
    c = n["video"][0]
    if (c["kind"] != "clip" or c["speed"] != 1 or c["focus"] != [.5, .5] or c.get("hide") or c.get("smooth") or
            any(c.get(k) for k in (
                "hdr", "stabilize", "filters", "zoom", "look", "reverse", "camera", "caption_safe", "slide_window", "link", "auto_window", "auto_surround", "slide_panels", "blur_edges"))):
        return None
    path = Path(c["source"])
    if path.suffix.lower() not in ((".mp4", ".mov", ".m4v") if part else (".mp4",)):
        return None
    if c["in"] or c["out"] != media.probe(path, cancel=cancel)["duration"]:
        return excerpt(path, round(c["in"] * timeline.rate(n)), n, cancel) if part else None
    if digests := packets(path, n, cancel):
        return path, digests, None
