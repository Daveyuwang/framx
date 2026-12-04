"""Numbered image sequences read by FFmpeg's image2 demuxer."""
import hashlib
import math
import re
from fractions import Fraction
from pathlib import Path

from PIL import Image


def frame_path(seq, index):
    return Path(seq["pattern"] % (seq["start_number"] + index))


def offset(item):
    seq = item["sequence"]
    return min(seq["count"] - 1, math.ceil(Fraction(str(item["in"])) * Fraction(seq["fps"]) - Fraction(1, 10**8)))


def inspect(spec, *, headers=True):
    if not isinstance(spec, dict):
        raise ValueError("sequence needs pattern, count and fps")
    raw = Path(str(spec.get("pattern", ""))).expanduser()
    if not raw.is_absolute() or not re.fullmatch(r"[^%]*%(?:0[1-9][0-9]?)?d[^%]*\.(?:png|webp)", raw.name, re.I) or "%" in str(raw.parent):
        raise ValueError("sequence pattern needs an absolute numbered PNG or WebP path such as /tmp/frame-%04d.png")
    start, count = spec.get("start_number", 0), spec.get("count")
    if type(start) is not int or start < 0 or type(count) is not int or count < 1 or start + count > 2**31 - 1:
        raise ValueError("sequence needs a nonnegative integer start_number and a positive integer count in image2's range")
    try:
        fps = Fraction(str(spec.get("fps")))
    except (ValueError, ZeroDivisionError):
        raise ValueError("sequence fps needs a frame rate such as 30 or 30000/1001") from None
    if not 1 <= fps <= 120:
        raise ValueError("sequence fps must be between 1 and 120")
    seq = {"pattern": str(raw.resolve()), "count": count, "start_number": start, "fps": str(fps)}
    digest, expected = hashlib.sha256(), None
    for k in range(count):
        path = frame_path(seq, k)
        try:
            st = path.stat()
            digest.update(f"{st.st_dev}/{st.st_ino}/{st.st_size}/{st.st_mtime_ns}/{st.st_ctime_ns}\n".encode())
            if headers:
                with path.open("rb") as stream, Image.open(stream) as im:
                    if im.format != raw.suffix[1:].upper() or getattr(im, "is_animated", False):
                        raise ValueError(f"sequence needs a single {raw.suffix} image at {path}")
                    if im.format == "PNG":
                        stream.seek(24)  # IHDR bit depth and colour type, including 16-bit RGB
                        codec = stream.read(2)
                    else:
                        stream.seek(12)
                        while chunk := stream.read(8):
                            codec = chunk[:4]
                            if codec in (b"VP8L", b"VP8 "):
                                break
                            size = int.from_bytes(chunk[4:], "little")
                            stream.seek(size + size % 2, 1)
                    layout = (im.size, im.mode, codec, "transparency" in im.info)
                if expected and expected != layout:
                    raise ValueError(f"sequence frame {path} has different dimensions or pixel format from the first frame")
                expected = layout
        except OSError as exc:
            raise ValueError(f"cannot read sequence frame {start + k} at {path}: {exc}") from exc
    if expected:
        seq["width"], seq["height"] = expected[0]
    seq["identity"] = digest.hexdigest()
    return seq


def inputs(seq, start=0, count=None):
    remaining = seq["count"] - start
    frames = remaining if count is None else min(count, remaining)
    duration = Fraction(frames) / Fraction(seq["fps"])
    return ["-f", "image2", "-pattern_type", "sequence", "-framerate", seq["fps"], "-start_number",
            str(seq["start_number"] + start), "-start_number_range", "1", "-t", f"{float(duration):.9f}", "-i", seq["pattern"]]


def check_current(seq):
    if inspect(seq, headers=False)["identity"] != seq["identity"]:
        raise ValueError(f"sequence changed since the timeline was prepared: {seq['pattern']}. Render it again.")
