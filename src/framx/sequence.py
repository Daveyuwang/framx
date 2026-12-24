"""Numbered image sequences read by FFmpeg's image2 demuxer."""
import functools
import hashlib
import math
import re
from fractions import Fraction
from pathlib import Path

from PIL import Image

from .media import bt709, capture, ffmpeg
from .storage import cache_dir, made


def frame_path(seq, index):
    return Path(seq["pattern"] % (seq["start_number"] + index))


def boundary(seq, seconds):
    """First source frame at or after the trim, tolerating the round trip from a rational time to JSON."""
    return min(seq["count"], math.ceil(Fraction(str(seconds)) * Fraction(seq["fps"]) - Fraction(1, 10**8)))


def source_range(clip):
    """The selected half-open range of source frame indices."""
    seq = clip["sequence"]
    return boundary(seq, clip["in"]), boundary(seq, clip["out"])


def frame_at(seq, seconds):
    return frame_path(seq, max(0, min(seq["count"] - 1, math.floor(Fraction(str(seconds)) * Fraction(seq["fps"]) + Fraction(1, 10**8)))))


@functools.lru_cache(maxsize=32768)
def frame_layout(path, revision):
    """Read each revision of an image header once per server, including the underlying PNG/WebP format."""
    with path.open("rb") as stream, Image.open(stream) as im:
        if im.format != path.suffix[1:].upper() or getattr(im, "is_animated", False):
            raise ValueError(f"sequence needs a single {path.suffix} image at {path}")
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
        return (im.size, im.mode, codec, "transparency" in im.info)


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
            revision = (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
            digest.update(("%d/%d/%d/%d/%d\n" % revision).encode())
            if headers:
                layout = frame_layout(path, revision)
                if expected and expected != layout:
                    raise ValueError(f"sequence frame {path} has different dimensions or pixel format from the first frame")
                expected = layout
        except OSError as exc:
            raise ValueError(f"cannot read sequence frame {start + k} at {path}: {exc}") from exc
    if expected:
        seq["width"], seq["height"] = expected[0]
        seq["alpha"] = "A" in expected[1].upper() or expected[3]  # alpha channel or PNG transparency key
    seq["identity"] = digest.hexdigest()
    return seq


def playback_rate(seq, speed):
    """Use the same representable AVRational in image2 and in held-frame selection."""
    rate = Fraction(seq["fps"]) * Fraction(str(speed))
    limit = 2**31 - 1
    if max(rate.numerator, rate.denominator) <= limit:
        return rate
    return rate.limit_denominator(limit // max(1, rate))


def inputs(seq, start=0, count=None, speed=1):
    remaining = seq["count"] - start
    frames = remaining if count is None else min(count, remaining)
    rate = playback_rate(seq, speed)
    duration = frames / rate
    return ["-f", "image2", "-pattern_type", "sequence", "-framerate", str(rate), "-start_number",
            str(seq["start_number"] + start), "-start_number_range", "1", "-t", f"{float(duration):.9f}", "-i", seq["pattern"]]


# The movies that a browser plays: filters, encoder and file type. Safari shows transparency only in HEVC, which wants its colours
# premultiplied.
MOVIES = {
    "opaque": (bt709(), ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "14"], ".mp4"),
    "clear": (bt709("yuva420p"), ["-c:v", "libvpx-vp9", "-deadline", "realtime", "-cpu-used", "8", "-row-mt", "1", "-auto-alt-ref", "0",
                                  "-crf", "18", "-b:v", "0"], ".webm"),
    "hevc": ("format=gbrap,premultiply=inplace=1:planes=7," + bt709("ayuv"),
             ["-c:v", "hevc_videotoolbox", "-allow_sw", "1", "-q:v", "80", "-alpha_quality", "1", "-tag:v", "hvc1"], ".mp4"),
}


def movie(seq, cancel=None, *, hevc=False) -> Path:
    """A small movie of all frames for a browser, which plays no numbered pictures. A transparent one can be asked for in HEVC."""
    check_current(seq)
    filters, coding, suffix = MOVIES["opaque" if not seq.get("alpha", True) else "hevc" if hevc else "clear"]
    w, h = seq["width"], seq["height"]
    share = min(1920 / max(w, h), max(1, 360 / h))  # Chrome on a Mac misreads the colours of a lower H.264 movie
    scale = "scale=" + ":".join(str(2 * math.ceil(side * share / 2)) for side in (w, h))

    def encode(to):
        r = capture([ffmpeg(), "-v", "error", "-nostdin", *inputs(seq), "-vf", f"{scale},{filters}", *coding, "-g", "12", str(to)], cancel=cancel)
        if r.returncode:
            raise RuntimeError(f"framx could not play the frames {seq['pattern']}. {r.stderr.decode(errors='replace')[-300:]}")
    name = hashlib.sha1(f"{seq['identity']} {seq['fps']}".encode()).hexdigest()[:16] + suffix
    return made(cache_dir() / "sequences" / name, encode, 2e9)


def check_current(seq):
    if inspect(seq, headers=False)["identity"] != seq["identity"]:
        raise ValueError(f"sequence changed since the timeline was prepared: {seq['pattern']}. Render it again.")
