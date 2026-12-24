"""ffmpeg helpers. framx runs the static ffmpeg that imageio-ffmpeg ships, so nothing else needs
installing and every machine has the same filters (libass for captions) and encoders."""
import atexit
import functools
import hashlib
import io
import math
import os
import re
import select
import signal
import stat
import subprocess
import tempfile
import threading
import time
from collections import OrderedDict
from concurrent.futures import CancelledError, ThreadPoolExecutor, wait
from fractions import Fraction
from pathlib import Path

import numpy as np

from .storage import cache_dir, made

SR = 16000  # sample rate the speech models take
APPLE = (".heic", ".heif", ".avif")  # FFmpeg reads these as tiles or as a video
IMAGES = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff", ".gif", *APPLE)
FONT = "/System/Library/Fonts/Supplemental/Arial.ttf"
# HDR to SDR BT.709 in linear light: the nits that become 1.0, and the curve that brings the highlights down.
# Fitted to Apple's own conversion (avconvert to H.264) of grey ramps. HLG, as iPhones film by default: 4 of 255
# grey levels off on average, 9 at most. PQ: 0.5 on average and 3 at most up to 1000 nits.
TONEMAP = {"arib-std-b67": (250, "hable:desat=0:peak=5"), "smpte2084": (203, "mobius:desat=0:peak=3:param=0.5")}


def swift_binary(source: str, binary: str) -> Path:
    """Where a compiled Swift helper is kept. Two versions of framx that share a cache each have their own."""
    return cache_dir() / "bin" / hashlib.sha1(Path(__file__).with_name(source).read_bytes()).hexdigest()[:12] / binary


def compile_swift(source: str, binary: str, needed_for: str, flags: tuple[str, ...] = (), *, cancel=None) -> str:
    """Compile a bundled Apple Vision Swift helper on first use (or after source edits) into the cache."""
    src, exe = Path(__file__).with_name(source), swift_binary(source, binary)
    if not exe.exists():
        exe.parent.mkdir(parents=True, exist_ok=True)
        tmp = exe.with_name(f".{binary}.{os.getpid()}.{threading.get_ident()}.tmp")
        try:
            try:
                r = capture(["swiftc", "-O", *flags, str(src), "-o", str(tmp)], cancel=cancel, text=True)
            except FileNotFoundError:
                raise RuntimeError(f"{needed_for} needs Apple's Swift compiler: run xcode-select --install") from None
            if r.returncode:
                raise RuntimeError(f"building the {binary} helper failed: {r.stderr[-500:]}")
            tmp.replace(exe)
        finally:
            tmp.unlink(missing_ok=True)
    return str(exe)


def check_cancel(cancel):
    if cancel is not None and cancel.is_set():
        raise CancelledError("operation cancelled")


# FFmpeg is slow at AV1. The media engine of a Mac with an M3 or later gives the same pictures several times faster, in a fraction of the
# memory. A command that reads AV1 asks for software, which works everywhere, and `attempts` lets the engine try first.
SOFTWARE, ENGINE = ["-hwaccel", "none"], ["-hwaccel", "videotoolbox"]


def attempts(args) -> list[list]:
    """The ways to run an FFmpeg command, from the fastest on. The next one is for when one fails, and the engine stops at any error."""
    args = list(args)
    quick = [ENGINE[1] if before == ENGINE[0] else arg for before, arg in zip([None, *args], args)]
    return [[quick[0], "-xerror", *quick[1:]], args] if quick != args else [args]


def capture(args, *, cancel=None, input=None, stdin=None, stdout=subprocess.PIPE, text=False, env=None, timeout=None, check=False, cwd=None):
    """Capture a media helper's output, or send it to the file `stdout`, and reap the helper on cancellation or timeout."""
    for command in attempts(args):
        result = _captured(command, cancel, input, stdin, stdout, text, env, timeout, cwd)
        if not result.returncode:
            break
    if check:
        result.check_returncode()
    return result


def _captured(args, cancel, input, stdin, stdout, text, env, timeout, cwd):
    if cancel is None:
        return subprocess.run(args, input=input, stdin=stdin, stdout=stdout, stderr=subprocess.PIPE, text=text, env=env, timeout=timeout, cwd=cwd)
    check_cancel(cancel)
    deadline = time.monotonic() + timeout if timeout is not None else None
    with subprocess.Popen(args, stdin=subprocess.PIPE if input is not None else stdin or subprocess.DEVNULL,
                          stdout=stdout, stderr=subprocess.PIPE, text=text, env=env, cwd=cwd, start_new_session=True) as proc, \
            ThreadPoolExecutor(max_workers=1) as io:
        try:
            # One communicate call owns all three pipes until EOF, even when a large stdin write blocks.
            transfer = io.submit(proc.communicate, input)
            while not transfer.done():
                check_cancel(cancel)
                delay = 0.2 if deadline is None else min(0.2, deadline - time.monotonic())
                if delay <= 0:
                    raise subprocess.TimeoutExpired(args, timeout)
                wait([transfer], timeout=delay)
            output, stderr = transfer.result()
        except BaseException:
            try:
                os.killpg(proc.pid, signal.SIGKILL)  # swiftc can start its own compiler process
            except ProcessLookupError:
                pass
            raise
        check_cancel(cancel)
        return subprocess.CompletedProcess(args, proc.returncode, output, stderr)


class _Helper:
    """A program that reads lines and answers each with one. It stays open for a while after its last answer, since Apple Vision takes
    longer to start than to look at a short shot."""
    STAY = 30  # s
    idle, lock = [], threading.Lock()

    def __init__(self, args):
        self.args, self.log = args, tempfile.TemporaryFile()
        self.process = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.log, text=True)
        self.answered = select.poll()
        self.answered.register(self.process.stdout, select.POLLIN)

    @classmethod
    def take(cls, args):
        with cls.lock:
            for helper in [helper for helper in cls.idle if helper.args == args]:
                cls.idle.remove(helper)
                helper.timer.cancel()
                if helper.process.poll() is None:
                    return helper
                helper.end()
        return cls(args)

    def rest(self):
        self.timer = threading.Timer(self.STAY, self.leave)
        self.timer.daemon = True
        with self.lock:
            self.idle.append(self)
        self.timer.start()

    def leave(self):
        with self.lock:
            if self not in self.idle:  # asked again just now
                return
            self.idle.remove(self)
        self.end()

    def end(self):
        self.process.kill()
        self.process.communicate()
        self.log.close()


@atexit.register
def _end_helpers():
    for helper in list(_Helper.idle):
        helper.leave()


def ask(args, lines, cancel=None) -> list[str]:
    """The answers of a helper to these lines, one for each. A blank line before them tells it that a new series starts."""
    check_cancel(cancel)
    helper, answers = _Helper.take(list(args)), []
    try:
        print(file=helper.process.stdin)
        for line in lines:
            check_cancel(cancel)
            print(line, file=helper.process.stdin, flush=True)
            while not helper.answered.poll(200):  # ms
                check_cancel(cancel)
            answers.append(helper.process.stdout.readline())
            if not answers[-1]:
                raise BrokenPipeError
    except BrokenPipeError:
        code = helper.process.wait()
        helper.log.seek(0)
        said = helper.log.read().decode(errors="replace").strip()[-300:]
        helper.end()
        raise RuntimeError(f"the {Path(args[0]).name} helper stopped with exit code {code}: {said}") from None
    except BaseException:
        helper.end()
        raise
    helper.rest()
    return answers


def piped(*commands, cancel=None, cwd=None) -> tuple[subprocess.CompletedProcess, list[int], str]:
    """Run commands that each read what the one before them writes. The result of the last, the exit codes of the others and what
    they all reported."""
    for first in attempts(commands[0]):
        done = _piped([first, *commands[1:]], cancel, cwd)
        if not (done[0].returncode or any(done[1])):
            break
    return done


def _piped(commands, cancel, cwd):
    running = []
    with tempfile.TemporaryFile() as log:
        try:
            for args in commands[:-1]:
                running.append(subprocess.Popen(args, stdin=running[-1].stdout if running else subprocess.DEVNULL,
                                                stdout=subprocess.PIPE, stderr=log, cwd=cwd))
            last = capture(commands[-1], stdin=running[-1].stdout, cancel=cancel, cwd=cwd)
            for process in running:
                process.stdout.close()
            codes = [process.wait() for process in running]
        finally:
            for process in running:
                if process.poll() is None:
                    process.kill()
                    process.wait()
        log.seek(0)
        return last, codes, (last.stderr + log.read()).decode(errors="replace").strip()


TEXT = {"mov_text", "subrip", "ass", "ssa", "webvtt", "text"}  # subtitle streams that hold words


def ffmpeg() -> str:
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


MEASURED: dict[str, tuple[float, float]] = {}  # fonts found installed, by name: a font installed later is still found


FALLBACKS = ("Helvetica", "LucidaGrande", "Monaco", "Apple-Chancery")  # faces libass draws on a Mac for a name it lacks


def font(name: str) -> tuple[float, float] | None:
    """How wide a font draws in captions, as libass on this Mac draws it in bold: a Latin letter and a Chinese
    character, as shares of the font size (measured on the lowercase alphabet, as timeline.CAPTION_FONTS is). None
    when libass cannot find it on this Mac and would draw one of its fallback faces (FALLBACKS) instead."""
    if name in MEASURED:
        return MEASURED[name]
    latin, han, w, h = "abcdefghijklmnopqrstuvwxyz", "我们每年花更多时间看屏幕", 4000, 200
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "font.ass").write_text("\n".join([
            "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {w}", f"PlayResY: {h}", "", "[V4+ Styles]",
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
            "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, "
            "MarginV, Encoding",
            f"Style: P,{name},100,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1", "",
            "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
            f"Dialogue: 0,0:00:00.00,0:00:00.10,P,,0,0,0,,{{\\pos(10,40)}}{latin}",
            f"Dialogue: 0,0:00:00.10,0:00:00.20,P,,0,0,0,,{{\\pos(10,40)}}{han}", ""]))
        r = subprocess.run([ffmpeg(), "-hide_banner", "-v", "verbose", "-f", "lavfi", "-i", f"color=c=black:s={w}x{h}:r=10:d=0.2",
                            "-vf", "subtitles=filename=font.ass,format=gray", "-frames:v", "2", "-f", "rawvideo", "-"],
                           capture_output=True, cwd=tmp)
    # the first face libass picks is the font's own; later ones are fallbacks for characters it lacks
    face = re.search(r"fontselect: \(.*?\) -> .*?, -?\d+, (\S+)", r.stderr.decode("utf-8", errors="replace"))
    bare = lambda s: re.sub(r"[^0-9a-z]", "", s.lower())  # "Helvetica Neue Bold" is the face HelveticaNeue-Bold
    asked = bare(name)  # empty for a name in Chinese or Japanese, which no fallback face's name holds
    if r.returncode or not face or (face[1].startswith(FALLBACKS) and not (asked and bare(face[1]).startswith(asked))):
        return None
    wide = []
    for frame in np.frombuffer(r.stdout, np.uint8)[:2 * w * h].reshape(-1, h, w):
        lit = np.flatnonzero(frame.max(axis=0) > 128)
        wide.append(int(lit[-1] - lit[0] + 1) if len(lit) else 0)
    if len(wide) < 2 or not all(wide):
        return None
    MEASURED[name] = (round(wide[0] / len(latin) / 100, 3), round(wide[1] / len(han) / 100, 3))
    return MEASURED[name]


# Metadata only. Never use the cache as proof of content, identity or delivery.
# Manifests, image sequences and growing streams can depend on other files.
_SELF_CONTAINED = frozenset("""
    .mp4 .m4v .mov .mkv .webm .avi .mxf .mts .m2ts .flv .wmv .mpg .mpeg
    .wav .mp3 .flac .aac .m4a .aif .aiff .opus .ogg .caf
    .png .jpeg .jpg .webp .gif .bmp .tiff .tif .avif .heic .heif
""".split())
_PROBES = OrderedDict()
_PROBE_LOCK = threading.Lock()


def _revision(path):
    s = path.stat()
    if stat.S_ISREG(s.st_mode):
        return s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns


@functools.lru_cache(maxsize=1024)
def _noted(path, revision) -> tuple[bool, bool]:
    """Whether a still picture needs a copy to show as it is meant, and whether it lies on its side in its file. FFmpeg turns it
    upright without a word, but takes its colours for those of video, and the photos and screenshots of Apple's devices have wider
    ones (Display P3). Only macOS reads HEIC like any other picture."""
    from PIL import Image, ImageCms
    if path.suffix.lower() in APPLE:
        return True, False
    primaries = lambda profile: np.array([getattr(profile, f"{name}_primary")[1][:2] for name in ("red", "green", "blue")])
    side = False
    try:
        with Image.open(path) as picture:
            said, side = picture.info.get("icc_profile"), picture.getexif().get(274) in (5, 6, 7, 8)
        return bool(said) and bool(np.abs(primaries(ImageCms.ImageCmsProfile(io.BytesIO(said)).profile)
                                          - primaries(ImageCms.createProfile("sRGB"))).max() > .01), side
    except TypeError:  # a profile of inks or greys has no primaries
        return True, side
    except (OSError, Image.DecompressionBombError):
        return False, side


def opaque(path) -> bool:
    """Whether a still picture covers all behind it. Screenshots and cards often have an alpha channel that hides nothing."""
    p = Path(path).expanduser().resolve()
    return _opaque(p, _revision(p))


@functools.lru_cache(maxsize=1024)
def _opaque(path, revision) -> bool:
    from PIL import Image
    try:
        with Image.open(path) as picture:
            return getattr(picture, "n_frames", 1) == 1 and picture.convert("RGBA").getchannel("A").getextrema()[0] == 255
    except (OSError, ValueError, Image.DecompressionBombError):
        return False


def plays(path) -> bool:
    """Whether a picture file changes by itself: a GIF, or an animated WebP or PNG."""
    kind = Path(str(path)).suffix.lower()
    return kind == ".gif" or kind in (".webp", ".png") and probe(path)["duration"] > 0


def photo(path, *, cancel=None) -> str:
    """The file to read for a still picture: its own, or a copy in the cache with the colours of video that FFmpeg and browsers can read."""
    p = Path(path).expanduser()
    kind = p.suffix.lower()
    if kind not in IMAGES or not p.is_file():
        return str(path)
    p = p.resolve()
    revision = _revision(p)
    if not _noted(p, revision)[0]:
        return str(path)
    form, end = ("jpeg", ".jpg") if kind in (".jpg", ".jpeg", ".heic", ".heif") else ("png", ".png")
    copy = cache_dir() / "photos" / (hashlib.sha1(repr((str(p), revision)).encode()).hexdigest()[:16] + end)

    def convert(to):
        capture(["sips", "-s", "format", form, "-s", "formatOptions", "95", "--matchTo", "/System/Library/ColorSync/Profiles/sRGB Profile.icc",
                 str(p), "--out", str(to)], cancel=cancel)
        if not to.exists():
            raise ValueError(f"{path}: macOS cannot read it as a picture")
    try:
        return str(made(copy, convert, 2e9))
    except ValueError:
        if kind in APPLE:
            raise
        return str(path)


def probe(path, *, cancel=None) -> dict:
    """Duration (0 for a still picture), picture size as displayed (after rotation, with square pixels), frame rate, whether
    there is sound, the codecs in words ("hevc HDR (HLG), aac stereo 48 kHz"), and for an HDR picture its
    colours as "matrix/primaries/transfer" under "hdr" (None for SDR). Footage with wide or narrow pixels, such as DV and HDV,
    has "stored", the width and height in the file and the shape of a pixel. "starts" tells how many seconds into the file its
    picture ("v") and its sound ("a") start. A picture not in RGB has a "matrix": how its
    colours are coded or, where the file does not say, what players assume. "half_colour" is true when it has one colour
    for every four pixels, as most photos and videos do, and "primaries" names those of Display P3 and of PAL."""
    check_cancel(cancel)
    p = Path(path).expanduser().resolve()
    exe = ffmpeg()
    try:
        revision = _revision(p) if p.suffix.lower() in _SELF_CONTAINED and "%" not in p.name else None
    except OSError:
        revision = None  # preserve the original probe error
    if not revision:
        return _inspect(p, exe, cancel)
    key = (exe, p, revision)
    with _PROBE_LOCK:
        if key in _PROBES:
            _PROBES.move_to_end(key)
            return _PROBES[key].copy()
    # Don't block a parallel export on a slow volume or retain its cancellation token.
    info = _inspect(p, exe, cancel)
    check_cancel(cancel)
    if revision == _revision(p):
        with _PROBE_LOCK:
            _PROBES[key] = info.copy()
            if len(_PROBES) > 256:
                _PROBES.popitem(last=False)
    return info


def _inspect(path, exe, cancel):
    kind, file = path.suffix.lower(), path
    if kind in (".webp", ".avif"):  # a copy as PNG is coded in another way. Those of other pictures only differ in their colours
        file = Path(photo(path, cancel=cancel))
    copied, side = _noted(file, _revision(file)) if kind in IMAGES and file.is_file() else (False, False)
    err = capture([exe, "-hide_banner", "-i", str(file)], cancel=cancel).stderr.decode("utf-8", errors="replace")
    m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", err)
    if not m and "Duration: N/A" not in err:
        raise ValueError(f"{path}: " + ("ffmpeg cannot read it as a video, a picture or a sound" if path.exists() else "no such file"))
    info = {"duration": round(int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3]), 3) if m
            else 0.0 if kind in IMAGES and not re.search(r": Video: (?:webp_anim|apng)\b", err) else _length(path, exe, cancel),  # a still has none
            "audio": bool(re.search(r"^\s*Stream #[^\n]*?: Audio: ", err, re.M)), "width": None, "height": None, "fps": None,
            "alpha": False, "starts": {}}
    v = re.search(r"^\s*Stream (?:group )?#[^\n]*?: (?:Video|Tile Grid): (?!.*attached pic).*?(\d{2,5})x(\d{2,5})(?:.*?([\d.]+) fps)?", err, re.M)
    if v:
        w, h = int(v[1]), int(v[2])
        # What the container says comes last, and counts for players. They ignore the density of a still picture.
        said = re.findall(r"\bSAR (\d+):(\d+)", re.match(".*", err[v.start(1):])[0]) if kind not in IMAGES else []
        shape = Fraction(int(said[-1][0]), int(said[-1][1]) or 1) if said else Fraction(1)
        if side or re.search(r"rotation of -?(90|270)\.00 degrees|rotate\s*:\s*-?(90|270)\b", err):
            w, h, shape = h, w, 1 / (shape or 1)
        if abs(shape - 1) > .01 and .25 < shape < 4:  # closer to square is a rounding error, farther off a broken file
            info["stored"] = [w, h, str(shape)]
            w, h = (2 * math.floor(w * shape / 2 + Fraction(1, 2)), h) if shape > 1 else (w, 2 * math.floor(h / shape / 2 + Fraction(1, 2)))
        info.update(width=w, height=h, fps=float(v[3]) if v[3] else None)
    if texts := sum(name in TEXT for name in re.findall(r"^\s*Stream #[^\n]*?: Subtitle: (\w+)", err, re.M)):
        info["subtitle_tracks"] = texts
    codec = re.search(r"^\s*Stream (?:group )?#[^\n]*?: (?:Video|Tile Grid): (?!.*attached pic)(\w+)[^\n]*", err, re.M)
    if codec and codec[1] in ("vp8", "vp9"):
        metadata = err[codec.end():].split("\n  Stream #", 1)[0]
        if re.search(r"^\s*alpha_mode\s*:\s*1\s*$", metadata, re.I | re.M):
            info["alpha_decoder"] = "libvpx" if codec[1] == "vp8" else "libvpx-vp9"
    if codec:
        # FFmpeg reports the decoded pixel format after the codec. A palette can carry
        # transparency, and WebM signals its separate alpha plane in stream metadata.
        info["alpha"] = bool(info.get("alpha_decoder") or re.search(
            r", (?:rgba|bgra|argb|abgr|yuva|gbrap|ya|ayuv|vuya|uyva|pal8)\w*\b", codec[0]))
        if codec[1] == "hevc" and kind not in IMAGES:  # FFmpeg decodes the transparency that Apple's apps add, but does not mention it here
            first = capture([exe, "-v", "error", "-i", str(file), "-map", "0:V:0", "-c", "copy", "-frames:v", "1", "-f", "hevc", "-"], cancel=cancel).stdout
            if note := re.search(rb"\x00\x00\x01\x4e\x01\xa5.(.)", first, re.S):
                info.update(alpha=True, premultiplied=note[1][0] >> 4 == 1)
    hdr = re.search(r"\((?:(?:tv|pc), )?([\w-]+)/([\w-]+)/(arib-std-b67|smpte2084)\b", codec[0]) if codec and not copied else None
    info["hdr"] = f"{hdr[1].replace('unknown', 'bt2020nc')}/{hdr[2].replace('unknown', 'bt2020')}/{hdr[3]}" if hdr else None
    if v and (yuv := re.search(r", (?:yuv|nv\d|p\d{3}|uyvy|yuyv)\w*(?:\(([^)]*))?", codec[0])):
        said = re.search(r"(?:^|, )((?:bt|smpte|fcc|ycgco|chroma|ictcp)[\w-]*)", yuv[1] or "")
        large = int(v[1]) > (704 if codec[1] in ("h264", "hevc") else 1279) or int(v[2]) > 576  # for Apple's players and Chrome
        info["matrix"] = said[1] if said else "bt2020nc" if hdr else "bt709" if large else "smpte170m"
        info["half_colour"] = bool(re.match(r", (?:yuvj?420|nv12|nv21|p01)", yuv[0]))
        # Those that both Chrome and Apple's players bring to BT.709. Chrome leaves SMPTE 170M as it is, and so does framx.
        other = None if hdr else re.search(r"/(smpte432|bt470bg)/", yuv[1] or "")
        info["primaries"] = other and other[1]
    sound = re.search(r"^\s*Stream #[^\n]*?: Audio: (\w+)[^,\n]*, (\d+) Hz, ([\w.() ]+?)(?:,|\n)", err, re.M)
    picture = [codec[1] + (f" HDR ({'HLG' if hdr[3] == 'arib-std-b67' else 'PQ'})" if hdr else "")] if codec and v else []
    info["format"] = ", ".join(picture + ([f"{sound[1]} {sound[3].strip()} {int(sound[2]) / 1000:g} kHz"] if sound else []))
    began = re.search(r"^  Duration: [^\n]*, start: (-?[\d.]+)", err, re.M)
    for kind, track in ("v", codec), ("a", sound):
        late = began and track and re.match(r"[^\n]*, start (-?[\d.]+)", err[track.start(1):])  # left out when it is zero
        info["starts"][kind] = max(0, round(float(late[1]) - float(began[1]), 6)) if late else 0
    info["own_times"] = bool(re.search(r"^Input #0, mpeg(ts)?,", err, re.M))
    return info


def _length(path, exe, cancel) -> float:
    """How many seconds a recording has whose file does not say, as browsers and interrupted recorders leave it: up to where its
    last packet ends."""
    rows = capture([exe, "-v", "error", "-i", str(path), "-map", "0:V:0?", "-map", "0:a:0?", "-c", "copy", "-f", "framecrc", "-"],
                   cancel=cancel).stdout.decode().splitlines()
    tick = dict(re.findall(r"^#tb (\d): (\S+)", "\n".join(rows[:20]), re.M))
    ends = [(int(due) + int(long)) * Fraction(tick[track]) for track, due, long in
            re.findall(r"^(\d),\s*-?\d+,\s*(-?\d+),\s*(\d+),", "\n".join(rows[-999:]), re.M)]
    return round(float(max([0, *ends])), 3)


def alone(path, track, seek=0) -> list[str]:
    """Input arguments for reading only the picture ("v") or the sound ("a") of a file, from `seek` on. ffmpeg counts the times in
    a transport stream from the start of what it reads, which can be half a second after the start of the file."""
    info = probe(path)
    late = info["starts"][track] - seek if info["own_times"] else 0
    return ["-itsoffset", f"{late:.6f}"] if late > 0 else []


def video_input(path, info: dict) -> list[str]:
    """Input arguments for a picture stream. FFmpeg's native VP8/VP9 decoders discard WebM alpha."""
    decoder = ["-c:v:0", info["alpha_decoder"]] if info.get("alpha_decoder") else []
    return [*decoder, "-i", photo(path)]


def av1_planes(path) -> str | None:
    """How the pictures of an AV1 file lie in memory, "yuv420p" or "yuv420p10le", when this Mac's media engine gives the same ones as
    software. Else None: at an odd size its last column or row differs, and where two files were joined and the way they are coded
    changes, it goes on with wrong pictures and may not report an error."""
    return _av1_planes(str(path), _revision(Path(path))) if probe(path)["format"].startswith("av1") else None


@functools.lru_cache(maxsize=512)
def _av1_planes(path, revision):
    # Decode one picture, and list how each keyframe says that it is coded.
    r = subprocess.run([ffmpeg(), "-hide_banner", "-nostdin", "-xerror", *ENGINE, "-discard:v", "nokey", "-i", path,
                        "-map", "0:v:0", "-frames:v", "1", "-f", "null", "-",
                        "-map", "0:v:0", "-c:v", "copy", "-bsf:v", "filter_units=pass_types=1", "-f", "framecrc", "-"],
                       capture_output=True, text=True, errors="replace")
    said = re.search(r"^\s*Stream #0:[^\n]*?: Video: av1\b[^\n]*?, (yuv420p(?:10le)?)\b[^\n]*?, (\d+)x(\d+)", r.stderr, re.M)
    coded = {row.split(",", 4)[4] for row in r.stdout.splitlines() if not row.startswith("#")}
    return said[1] if said and not (r.returncode or int(said[2]) % 2 or int(said[3]) % 2 or len(coded) > 1) else None


@functools.lru_cache(maxsize=512)
def _preroll(path, second, revision):
    """Seek before the picture on screen. A keyframe can decode *before* a long hold and display after it."""
    step = 1
    while second > 0:
        # Inspect just the first packet without decoding the GOP. framecrc columns start with stream, DTS, PTS.
        r = subprocess.run([ffmpeg(), "-v", "error", "-ss", str(second), "-noaccurate_seek", "-i", path,
                            "-map", "0:v:0", "-c:v", "copy", "-frames:v", "1", "-f", "framecrc", "-"],
                           capture_output=True, text=True)
        pts = re.search(r"^0,\s*-?\d+,\s*(-?\d+),", r.stdout, re.M)
        if not r.returncode and pts and int(pts[1]) <= 0:
            return second
        second -= step
        step *= 4
    return 0


def named(info) -> str:
    """The filter, after a comma, that tells FFmpeg how a video's colours are coded (probe's "matrix"). Without a name
    in the stream itself, it would take HD for BT.601."""
    return f",setparams=colorspace={info['matrix']}" if info.get("matrix") else ""


def plain(info) -> str:
    """The filters, after a comma, for the colours of some movies from Apple's apps. They take out the black that is mixed into a HEVC
    movie where it is clear, and bring Display P3 and the primaries of PAL to BT.709."""
    return ",setparams=alpha_mode=premultiplied,format=yuva444p:alpha_modes=straight" * bool(info.get("premultiplied")) \
        + (f",zscale=pin={info['primaries']}:tin=709:p=709:t=709" if info.get("primaries") else "")


def square(info) -> str:
    """The filters, after a comma, that give footage with wide or narrow pixels the shape that players show."""
    return f",scale={info['width']}:{info['height']},setsar=1" if info.get("stored") else ""


def on_stored(filters: str, info) -> str:
    """Filters that were written for the picture as such a file stores it, to run on the one that `square` gives."""
    w, h, shape = info["stored"]
    return (f"scale={w}:{h},setsar={shape},{filters},scale=w='if(gt(sar,1),2*round(iw*sar/2),iw)'"
            ":h='if(lt(sar,1),2*round(ih/sar/2),ih)',setsar=1")


def added(terms: list[str]) -> str:
    """The terms as one sum for an FFmpeg expression. FFmpeg refuses a hundred in a row, so longer sums get brackets."""
    while len(terms) > 20:
        terms = [f"({'+'.join(terms[k:k+20])})" for k in range(0, len(terms), 20)]
    return "+".join(terms)


def _picture_clock(path, at, info, near=None):
    path = str(path)
    second = int(near if near is not None else at)
    seek = _preroll(path, second, _revision(Path(path))) if second > 0 else 0
    said, planes = probe(path), av1_planes(path)
    args = [*(["-ss", str(seek), "-noaccurate_seek"] if seek else []), *(SOFTWARE if planes else []),
            *alone(path, "v", seek), *video_input(path, info or {})]
    return args, f"PTS-round(({at - seek:.9f})/TB)", (f",format={planes}" if planes else "") + named(said) + plain(said) + square(said)


def picture_input(path, at, info=None, *, near=None, speed=1, early=False):
    """Read the picture visible at the in point. Seeking directly to the next frame can skip a long hold.

    Retain preroll at zero until fps selects the last such picture, or with `early` at the time it is due. A preview can
    seek later, keeping timestamps relative to the same in point as the full cut.
    """
    args, pts, colours = _picture_clock(path, at, info, near)
    scale = f"/{speed:g}" if speed != 1 else ""
    return args, f"setpts='{f'({pts})' if early else f'max(0,{pts})'}{scale}'{colours}"


@functools.lru_cache(maxsize=64)
def _picture_times(path, revision):
    """When each picture of a video is due, in ticks, the ticks in a second, and when its keyframes are due. None when a second
    is no whole number of ticks, or when reading the whole file takes too long to be worth it."""
    try:
        listing = subprocess.run([ffmpeg(), "-v", "error", *alone(path, "v"), "-i", path, "-map", "0:v:0", "-c:v", "copy", "-f", "framecrc", "-"],
                                 capture_output=True, text=True, timeout=5).stdout
    except subprocess.TimeoutExpired:
        return None
    second = re.search(r"^#tb 0: 1/(\d+)$", listing, re.M)
    due = lambda rows: np.sort(np.array([row for row, _ in rows], dtype=np.int64))
    rows = re.findall(r"^0,\s*-?\d+,\s*(-?\d+),(.*)$", listing, re.M)
    return (due(rows), int(second[1]), due(row for row in rows if "F=" not in row[1])) if second and rows else None


def _times(path):
    try:
        return _picture_times(str(path), _revision(Path(path)))
    except OSError:
        return None


def shown(path, at, frames, rate):
    """Which picture of a video, by number, a clip that starts `at` seconds into it has on each of these output frames, or None
    when that is unknown. As picture_input and FFmpeg's fps filter choose them: the last one whose nearest frame has come."""
    if not (known := _times(path)):
        return None
    times, second, _ = known
    until = math.floor(at * second + .5) + (2 * np.asarray(frames) + 1) * second * rate.denominator / (2 * rate.numerator)
    return np.maximum(0, np.searchsorted(times, until) - 1)


def opening(path, at, rate):
    """When the picture is due that a clip starting there opens with, at most half a frame before or after it. None when the
    video has no picture that close, or that is unknown."""
    if (first := shown(path, at, 0, rate)) is None:
        return None
    times, second, _ = _times(path)
    due = float(times[first] / second)
    return due if abs(due - at) <= .5 / rate + 1 / second else None


def keyframes(path):
    """When the pictures of a video are due that can be decoded on their own, in seconds. None when that is unknown."""
    known = _times(path)
    return known and known[2] / known[1]


def busy_rate(path, info) -> Fraction:
    """The frames a second of a video while its picture changes. A screen recording leaves out what stays the same, so its average is
    lower."""
    rate, known = Fraction(info["fps"] or 30).limit_denominator(1001), _times(path)
    step = float(np.median(np.diff(known[0]))) / known[1] if known and len(known[0]) > 2 else 0
    return Fraction(1 / step).limit_denominator(1001) if 0 < step < .9 / rate else rate


def frames_later(path, old, new, rate):
    """How many output frames into a clip that starts at `old` one that starts at `new` begins: where the clip has the picture
    that the other opens with."""
    near = round((new - old) * rate) + np.array([0, -1, 1])
    there, first = shown(path, old, near, rate), shown(path, new, 0, rate)
    return int(near[0] if first is None else near[np.argmax(there == first)])


def sampled_pictures(path, start, duration, rate, info=None, steady=("", "")):
    """Timed frames for motion, subject tracking and search on the same clock as the render. `steady` goes ahead of that clock
    and after it (stabilize.filters)."""
    args, clock = picture_input(path, start, info)
    return args, f"{steady[0]}{clock}{steady[1]},fps={rate}:start_time=0,trim=duration={duration:.9f}"


def held_frame(path, at, info=None, *, max_tail=None, steady=("", "")):
    """Read the frame displayed at a given time. Search can limit how far to extend an audio-only tail. `steady` goes around the
    clock as in sampled_pictures."""
    if max_tail is None:
        args, clock = picture_input(path, at, info)
        clock = f"{steady[0]}{clock}{steady[1]},tpad=stop_mode=clone:stop=1"
    else:
        args, pts, colours = _picture_clock(path, at, info)
        clock = f"tpad=stop_mode=clone:stop_duration={max_tail:g},setpts={pts}{colours}"
    return args, f"{clock},fps=1:start_time=0:round=up:eof_action=pass,trim=end_frame=1"


def filtered_size(path, filters: str, at: float = 0.0, *, cancel=None) -> tuple[int, int]:
    """The size of a video's picture once ffmpeg `filters` have run on its frame at `at`: what a clip with filters of
    its own brings to the frame, smaller than the source's after a crop in them."""
    check_cancel(cancel)
    p = Path(path).expanduser().resolve()
    return _filtered_size(str(p), _revision(p), round(float(at), 3), filters)


@functools.lru_cache(maxsize=256)
def _filtered_size(path: str, revision, at: float, filters: str) -> tuple[int, int]:
    info = probe(path)
    r = subprocess.run([ffmpeg(), "-v", "error", "-ss", f"{at:.3f}", *video_input(path, info), "-frames:v", "1", "-vf", f"null{square(info)},{filters}",
                        "-c:v", "ppm", "-f", "image2pipe", "-"], capture_output=True)
    m = re.match(rb"P[56]\s+(\d+)\s+(\d+)\s", r.stdout)
    if r.returncode or not m:
        raise ValueError(f"filters {filters!r}: ffmpeg could not run them on {Path(path).name}: "
                         + r.stderr.decode("utf-8", errors="replace").strip()[-300:])
    return int(m[1]), int(m[2])


def fitted_size(src: tuple, box: tuple, cover: bool = False, div: int = 1) -> tuple[int, int]:
    """The size ffmpeg's scale gives a picture of size `src` brought to `box` with its aspect kept: inside it
    (force_original_aspect_ratio=decrease), or covering it (increase), a multiple of `div` (force_divisible_by)."""
    (iw, ih), (bw, bh) = src, box
    near = lambda a, b, c: (a * b + c // 2) // c  # av_rescale: a * b / c rounded to the nearest
    tw, th = near(bh, iw, ih * div) * div, near(bw, ih, iw * div) * div
    if cover:
        return -(-max(tw, bw) // div) * div, -(-max(th, bh) // div) * div
    return min(tw, bw) // div * div, min(th, bh) // div * div


def bt709(pixels="yuv420p") -> str:
    """The filters that give a picture the colours of every framx render, BT.709 at video levels, and name them, so
    that all players show the same."""
    return f"format={pixels}:color_spaces=bt709:color_ranges=tv,setparams=color_primaries=bt709:color_trc=bt709"


JPEG = "format=yuvj444p|yuvj422p|yuvj420p:color_spaces=bt470bg"  # every reader takes a JPEG for BT.601


def sdr(hdr: str | None, *, alpha: bool = False, rgb: bool = False) -> str:
    """The filters, each after a comma, that bring a picture with probe's "hdr" colours to SDR BT.709: what
    every framx render shows and what it looks at. Nothing for an SDR picture."""
    if not hdr:
        return ""
    matrix, primaries, transfer = hdr.split("/")
    npl, curve = TONEMAP[transfer]
    # Where it halves the colours, zscale leaves the lower rows of the transparency empty.
    linear, output = ("gbrapf32le", "yuva444p") if alpha else ("gbrpf32le", "yuv420p")
    encoding = "m=gbr:r=full" if rgb else "m=bt709:r=tv"
    if rgb:
        output = "gbrap16le" if alpha else "gbrp16le"
    return (f",setparams=colorspace={matrix}:color_primaries={primaries}:color_trc={transfer},zscale=t=linear:npl={npl},"
            f"format={linear},zscale=p=bt709,tonemap={curve},zscale=t=bt709:{encoding},format={output}")


def size_text(info) -> str:
    """The size of a picture in words for an agent."""
    return f"{info['width']}x{info['height']}" + (" (stored as {}x{})".format(*info["stored"]) if info.get("stored") else "")


def rate(fps: float) -> str:
    """The exact frame rate ffmpeg rounded for display (29.97 is 30000/1001)."""
    for base in (24, 30, 60, 120):
        if abs(fps - base * 1000 / 1001) < 0.01:
            return f"{base * 1000}/1001"
    return f"{fps:g}"


# Safe zones that platforms publish, as (x, y, width, height) fractions of the picture, for the grid of frames.
ZONES = {
    # Meta's ads guide for Instagram Reels (https://www.facebook.com/business/ads-guide/update/video/instagram-reels):
    # keep the top 14%, the bottom 35% and 6% at each side of a 9:16 video free of text and logos.
    "instagram-reels": (0.06, 0.14, 0.88, 0.51),
}


def grid_filters(width: int, zone: str | None = None, region=(0, 0, 1, 1)) -> str:
    """The filters, each after a comma, that draw a line every 0.1 of a picture's width and height, labelled with
    its fraction from the top left as box, position and focus measure it: line f falls on pixel round(f * size),
    where render puts a box edge at f. Lines are white with dark edges, to show on any picture. A zone from ZONES is
    outlined in yellow. On a region (x, y, width, height) of the picture, the lines and the zone are the whole
    picture's, drawn where they fall inside it and labelled with the whole picture's fractions."""
    rx, ry, rw, rh = region
    size, out, across, down = max(10, width // 48), "", None, None
    text = f"drawtext=fontfile={FONT}:fontsize={size}:fontcolor=white:box=1:boxcolor=black@0.6:boxborderw=2"

    def beside(at, before, side, extent):
        """Where a label goes across its line: after it, or before it where it would cross the picture's edge and the
        room back to the label of the line before (or to the picture's start) holds it."""
        line = f"round({side}*{at})"
        back = f"round({side}*{before})+{extent}+6" if before else "0"
        return f"'if(gt({line}+{extent}+6,{side})*gte({line}-{extent}-6,{back}),{line}-{extent}-4,{line}+4)'"

    for k in range(1, 10):
        f = k / 10  # line f as a fraction of the region's width and of its height, where it falls inside
        x = f"{(f - rx) / rw:.6g}" if rx + 1e-9 < f < rx + rw - 1e-9 else None
        y = f"{(f - ry) / rh:.6g}" if ry + 1e-9 < f < ry + rh - 1e-9 else None
        if x:
            out += (f",drawbox=x=round(iw*{x})-1:y=0:w=3:h=ih:color=black@0.5:t=fill"
                    f",drawbox=x=round(iw*{x}):y=0:w=1:h=ih:color=white@0.9:t=fill")
        if y:
            out += (f",drawbox=x=0:y=round(ih*{y})-1:w=iw:h=3:color=black@0.5:t=fill"
                    f",drawbox=x=0:y=round(ih*{y}):w=iw:h=1:color=white@0.9:t=fill")
        out += f",{text}:text='{f:.1f}':x={beside(x, across, 'w', 'tw')}:y=4" if x else ""
        out += f",{text}:text='{f:.1f}':x=4:y={beside(y, down, 'h', 'th')}" if y else ""
        across, down = x or across, y or down
    if zone:  # drawbox leaves out the parts of the outline outside the picture
        zx, zy, zw, zh = ZONES[zone]
        left, top, right, bottom = (zx - rx) / rw, (zy - ry) / rh, (zx + zw - rx) / rw, (zy + zh - ry) / rh
        out += (f",drawbox=x=round(iw*{left:.6g}):y=round(ih*{top:.6g}):w=round(iw*{right:.6g})-round(iw*{left:.6g})"
                f":h=round(ih*{bottom:.6g})-round(ih*{top:.6g}):color=yellow@0.9:t=2")
        if 0 <= left < 1 and 0 <= top < 1:  # its name at its top left corner, when that is in the picture
            out += f",{text}:fontcolor=yellow:text='{zone} safe zone':x=round(w*{left:.6g})+4:y=round(h*{top:.6g})+4"
    return out


def zone_place(zone: str, region) -> str:
    """Where a region (x, y, width, height) lies against a zone from ZONES, and the zone's bounds: on a region the
    outline can be out of sight, so the picture alone does not say."""
    zx, zy, zw, zh = ZONES[zone]
    x, y, w, h = region
    e = 1e-9
    if x >= zx + zw - e or x + w <= zx + e or y >= zy + zh - e or y + h <= zy + e:
        where = "outside"
    elif x >= zx - e and x + w <= zx + zw + e and y >= zy - e and y + h <= zy + zh + e:
        where = "inside"
    else:
        where = "across the edge of"
    return f"{where} the {zone} safe zone (x {zx:g} to {zx + zw:g}, y {zy:g} to {zy + zh:g})"


def check_region(region) -> tuple[float, float, float, float]:
    """A region of the picture as (x, y, width, height), or the error that says what one is."""
    try:
        x, y, w, h = (float(v) for v in region)
        if not (all(0 <= v <= 1 for v in (x, y, w, h)) and w > 0 and h > 0 and x + w <= 1 + 1e-9 and y + h <= 1 + 1e-9):
            raise ValueError
    except (TypeError, ValueError):
        raise ValueError(f"region {region}: give [x, y, width, height], fractions of the picture from its top left, "
                         "each from 0 to 1, with width and height above 0 and x + width and y + height at most 1") from None
    return x, y, w, h


def output_frame(path, frame, fps, width, height, hdr, *, gray=False, cancel=None):
    """Decode the exact zero-based tick on a constant output clock, even next to a fractional-rate cut."""
    rate = Fraction(fps)
    start = max(0, float((frame-2) / rate))
    filters = f"select='eq(round(t*{rate}),{frame})'{named(probe(path))},scale={width}:{height}" + sdr(hdr)
    r = capture([ffmpeg(), "-v", "error", "-nostdin", "-copyts", "-ss", f"{start:.9f}",
                 "-t", f"{float(5 / rate):.9f}", "-i", str(path), "-map", "0:V:0", "-frames:v", "1",
                 "-vf", filters, "-pix_fmt", "gray" if gray else "rgb24", "-f", "rawvideo", "-"], cancel=cancel)
    if r.returncode or len(r.stdout) != width*height*(1 if gray else 3):
        raise RuntimeError(f"Could not read output frame {frame} of {Path(path).name}.")
    shape = (height, width) if gray else (height, width, 3)
    return np.frombuffer(r.stdout, np.uint8).reshape(shape)


def frame_time(t):
    """Keep hundredths for ordinary labels and all significant subframe digits at a cut."""
    return f"{t:.2f}" if round(t, 2) == t else f"{t:.9f}".rstrip("0").rstrip(".")


def frames(path, times: list[float], width: int = 640, grid: bool | str = False,
           region=None, *, cancel=None) -> list[tuple[float, bytes]]:
    """(time, JPEG) pictures of a video at the given times (at most 12), `width` pixels wide. Near the end,
    where the picture can stop before the sound does, the last picture before the time. grid: True draws
    the grid, a name from ZONES draws it with that platform's safe zone. region: only that part of the picture,
    [x, y, width, height] in fractions from the top left as overlay boxes measure them, never wider than its own
    pixels."""
    p = str(Path(path).expanduser().resolve())
    info = probe(p)
    if not info["width"]:
        raise ValueError(f"{path} has no picture")
    if not 1 <= len(times) <= 12:
        raise ValueError("give 1 to 12 times")
    outside = [t for t in times if not 0 <= t <= info["duration"]]
    if outside:
        raise ValueError(f"times outside the video, which runs 0 to {info['duration']:.2f} s: {outside}")
    if grid not in (False, True, *ZONES):
        raise ValueError(f"grid is true, false or one of these safe zones: {', '.join(ZONES)}")
    if isinstance(grid, str) and abs(info["width"] / info["height"] - 9 / 16) > 0.01:
        raise ValueError(f"the {grid} safe zone is for 9:16 video, and {Path(p).name} is {info['width']}x{info['height']}")
    width = max(160, min(1280, int(width))) // 2 * 2
    size = f"scale={width}:-2"
    if region is not None:
        x, y, w, h = region = check_region(region)
        left, top = round(x * info["width"]), round(y * info["height"])  # pixel edges as render places a box
        cw, ch = round((x + w) * info["width"]) - left, round((y + h) * info["height"]) - top
        if min(cw, ch) < 2:
            raise ValueError(f"the region is {cw}x{ch} pixels of the {info['width']}x{info['height']} picture: make it larger")
        width = min(width, cw) // 2 * 2  # no wider than the region's own pixels
        size = f"crop={cw}:{ch}:{left}:{top}:exact=1,scale={width}:{max(2, round(width * ch / cw / 2) * 2)}"
    lines = grid_filters(width, grid if isinstance(grid, str) else None, region or (0, 0, 1, 1)) if grid else ""
    out = []
    for t in times:
        args, hold = held_frame(p, t, info)
        r = capture([ffmpeg(), "-v", "error", *args, "-frames:v", "1",
                     "-vf", f"{hold},{size}{sdr(info['hdr'])}{lines},{JPEG}", "-f", "image2pipe", "-c:v", "mjpeg", "-q:v", "4", "-"],
                    cancel=cancel)
        if r.returncode or not r.stdout:
            raise RuntimeError(f"ffmpeg could not read the picture at {t:.2f} s: {r.stderr.decode(errors='replace')[-300:]}")
        out.append((t, r.stdout))
    return out


def sheet(path, marks: list[tuple[float, str]], cols=5) -> bytes:
    """One JPEG of several moments of a video in reading order, each with its label: how an agent looks over
    many shots at once. At most 20 marks."""
    if not 1 <= len(marks) <= 20:
        raise ValueError("give 1 to 20 marks")
    return grid([(path, t, label) for t, label in marks], cols)


def grid(cells: list[tuple[str, float, str]], cols=3, cancel=None, *, row_height=None) -> bytes:
    """One JPEG of moments of one or more videos, (path, time, label) each, in rows of `cols` in reading order, each
    with its label. Tiles are 320 pixels wide for landscape and 180 for portrait, at the videos' shape when they
    share one; otherwise each picture is letterboxed into 320x180 (180x320 when every video is portrait). At most 20
    cells. With row_height, put labels above the image and make room for vertical versions."""
    if not 1 <= len(cells) <= 20:
        raise ValueError("give 1 to 20 cells")
    infos = {path: probe(path, cancel=cancel) for path in dict.fromkeys(path for path, _, _ in cells)}
    if not all(i["width"] for i in infos.values()):
        raise ValueError(f"{next(p for p, i in infos.items() if not i['width'])} has no picture")
    tall = all(i["width"] < i["height"] for i in infos.values())
    w, one = 180 if tall else 320, len({round(i["width"] / i["height"], 2) for i in infos.values()}) == 1
    first = next(iter(infos.values()))
    h = round(w * first["height"] / first["width"] / 2) * 2 if one else (320 if tall else 180)
    if row_height:
        # Keep the frame intact. A label over the picture can hide a logo or a subtitle.
        aspect = max(i["width"] / i["height"] for i in infos.values())
        w, h, one = min(480, max(180, round(row_height * aspect / 2) * 2)), row_height, False
    args, parts = [ffmpeg(), "-v", "error", "-nostdin"], []
    for i, (path, t, label) in enumerate(cells):
        info = infos[path]
        inputs, hold = held_frame(Path(path).expanduser().resolve(), min(t, info["duration"]), info)
        args.extend(inputs)
        text = label.replace("\\", "").replace("'", "").replace(":", "\\:").replace("%", "")
        fit = f"scale={w}:{h}{sdr(info['hdr'])}" if one else (
            f"scale={w}:{h}:force_original_aspect_ratio=decrease:force_divisible_by=2{sdr(info['hdr'])},"
            f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2")
        if row_height:
            fit += f",pad={w}:{h+28}:0:28:color=0x131416"
        parts.append(f"[{i}:v:0]{hold},{fit},drawtext=fontfile={FONT}:text='{text}':fontsize=16:"
                     f"fontcolor=white:box=1:boxcolor=black@0.7:boxborderw=4:x=5:y=5[t{i}]")
    if len(cells) > 1:
        stride = h+28 if row_height else h
        layout = "|".join(f"{(i % cols) * w}_{(i // cols) * stride}" for i in range(len(cells)))
        parts.append("".join(f"[t{i}]" for i in range(len(cells))) + f"xstack=inputs={len(cells)}:layout={layout}:fill=black[t]")
    parts.append(f"[{'t' if len(cells) > 1 else 't0'}]{JPEG}[o]")
    r = capture(args + ["-filter_complex", ";".join(parts), "-map", "[o]", "-frames:v", "1",
                        "-f", "image2pipe", "-c:v", "mjpeg", "-q:v", "5", "-"], cancel=cancel)
    if not r.returncode and r.stdout:
        return r.stdout
    raise RuntimeError(f"ffmpeg could not draw the sheet: {r.stderr.decode(errors='replace')[-300:]}")


# Silence where a file's sound starts after its picture, or has a hole, as players leave it. A repair can be heard, so sound that
# drifts from the times in the file by less than 40 ms plays on.
ON_TIME = "aresample=async=1:min_hard_comp=0.04:first_pts=0"


def load_audio(path, cancel=None) -> np.ndarray:
    """Mono 16 kHz float32 samples of the whole file."""
    p = str(Path(path).expanduser().resolve())
    r = capture([ffmpeg(), "-v", "error", *alone(p, "a"), "-i", p, "-vn", "-af", ON_TIME, "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"],
                       cancel=cancel)
    if r.returncode:
        raise RuntimeError(f"ffmpeg could not decode the sound of {path}: {r.stderr.decode(errors='replace')[-300:]}")
    return np.frombuffer(r.stdout, dtype=np.float32)


def mp3(samples: np.ndarray) -> bytes:
    """A 48 kbit/s mono MP3 of 16 kHz samples, for the short clips sent to a cloud listener."""
    return subprocess.run([ffmpeg(), "-v", "error", "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", "-",
                           "-b:a", "48k", "-f", "mp3", "-"],
                          input=samples.astype(np.float32).tobytes(), capture_output=True, check=True).stdout


_SEQ_FILE_RE = re.compile(r"^([^%]*[^%\d]|)(\d+)(\.(?:png|webp))$", re.I)
_SEQ_PATTERN_RE = re.compile(r"^([^%]*)(%(?:0[1-9][0-9]?)?d)([^%]*\.(?:png|webp))$", re.I)


def is_sequence_pattern(path: Path) -> bool:
    """Whether `path` looks like a numbered PNG or WebP printf pattern (e.g. street-%04d.png)."""
    return "%" not in str(path.parent) and bool(_SEQ_PATTERN_RE.fullmatch(path.name))


def inspect_sequence_pattern(path: Path) -> dict | None:
    """Scan `path.parent` for frames matching a printf sequence pattern, returning a summary dict or None."""
    m = _SEQ_PATTERN_RE.fullmatch(path.name)
    if not m or "%" in str(path.parent) or not path.parent.is_dir():
        return None
    prefix, spec, suffix = m.groups()
    hits: list[tuple[int, Path]] = []
    for f in path.parent.iterdir():
        if f.name.startswith(".") or not f.is_file():
            continue
        name = f.name
        if not (name.startswith(prefix) and name.endswith(suffix)):
            continue
        mid = name[len(prefix):len(name) - len(suffix)]
        if not mid or not mid.isdigit():
            continue
        num = int(mid)
        if (spec % num) == mid:
            hits.append((num, f))
    if not hits:
        return None
    hits.sort(key=lambda x: x[0])
    start, end = hits[0][0], hits[-1][0] + 1
    count = len(hits)
    return {
        "kind": "sequence",
        "pattern": str(path),
        "start_number": start,
        "count": count,
        "end_number": end,
        "missing": (end - start) - count,
        "first": hits[0][1],
    }


def _infer_spec(run: list[tuple[int, str, Path]], parent: Path, prefix: str, suffix: str) -> str | None:
    zp = [len(d) for _, d, _ in run if len(d) > 1 and d.startswith("0")]
    if zp:
        w = zp[0]
        if len(set(zp)) == 1 and all((f"%0{w}d" % n) == d for n, d, _ in run):
            return f"%0{w}d"
        return None
    lens = {len(d) for _, d, _ in run}
    if len(lens) == 1:
        w = next(iter(lens))
        if w >= 2:
            if ((parent / f"{prefix}%d{suffix}.made.json").exists()
                    and not (parent / f"{prefix}%0{w}d{suffix}.made.json").exists()):
                return "%d"
            return f"%0{w}d"
    min_w = min(lens)
    if (min_w >= 2 and all((f"%0{min_w}d" % n) == d for n, d, _ in run)
            and (parent / f"{prefix}%0{min_w}d{suffix}.made.json").exists()):
        return f"%0{min_w}d"
    if all(("%d" % n) == d for n, d, _ in run):
        return "%d"
    return None


def _uniform_layout(run: list[tuple[int, str, Path]]) -> bool:
    """Whether every frame in `run` is a readable single-frame image sharing one size and pixel layout."""
    from . import sequence
    expected = None
    for _, _, f in run:
        try:
            st = f.stat()
            rev = (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
            layout = sequence.frame_layout(f, rev)
        except (OSError, ValueError):
            return False
        if expected is not None and layout != expected:
            return False
        expected = layout
    return expected is not None


def _has_unnumbered_sibling(parent: Path, prefix: str, suffix: str, plain_lower: set[tuple[Path, str]]) -> bool:
    """Whether an unnumbered sibling such as card.png exists beside card-2.png..card-4.png."""
    stem = prefix.rstrip("-_. ")
    if not stem:
        return False
    sibling = parent / f"{stem}{suffix}"
    return (parent, sibling.name.lower()) in plain_lower or sibling.is_file()


def _can_group_unrecorded(run: list[tuple[int, str, Path]], parent: Path, prefix: str, suffix: str,
                          plain_lower: set[tuple[Path, str]]) -> bool:
    if len(run) < 3:
        return False
    if _has_unnumbered_sibling(parent, prefix, suffix, plain_lower):
        return False
    if any(f.with_name(f.name + ".made.json").exists() for _, _, f in run):
        return False
    return _uniform_layout(run)


def _seq_entry(pat: Path, run: list[tuple[int, str, Path]]) -> dict:
    start, end = run[0][0], run[-1][0] + 1
    count = len(run)
    return {
        "kind": "sequence",
        "pattern": str(pat),
        "start_number": start,
        "count": count,
        "end_number": end,
        "missing": (end - start) - count,
        "first": run[0][2],
    }


def group_media(files: list[Path]) -> list[Path | dict]:
    """Group numbered PNG/WebP frame sequences into one entry per pattern; leave other files untouched."""
    plain: list[Path] = []
    buckets: dict[tuple[Path, str, str], list[tuple[int, str, Path]]] = {}
    for f in files:
        m = _SEQ_FILE_RE.fullmatch(f.name)
        if m:
            prefix, digits, suffix = m.groups()
            buckets.setdefault((f.parent, prefix, suffix), []).append((int(digits), digits, f))
        else:
            plain.append(f)

    plain_lower = {(f.parent, f.name.lower()) for f in plain}
    entries: list[Path | dict] = list(plain)
    for (parent, prefix, suffix), items in buckets.items():
        items.sort(key=lambda x: (x[0], len(x[1]), x[1]))
        # Split into groups if duplicate frame numbers exist with different padding.
        if len({n for n, _, _ in items}) != len(items):
            sub_groups: dict[int, list[tuple[int, str, Path]]] = {}
            for item in items:
                sub_groups.setdefault(len(item[1]), []).append(item)
            chunks = list(sub_groups.values())
        else:
            chunks = [items]

        for chunk in chunks:
            runs: list[list[tuple[int, str, Path]]] = []
            for item in chunk:
                if runs and item[0] == runs[-1][-1][0] + 1:
                    runs[-1].append(item)
                else:
                    runs.append([item])

            whole_spec = _infer_spec(chunk, parent, prefix, suffix)
            if whole_spec is not None:
                whole_pat = parent / f"{prefix}{whole_spec}{suffix}"
                if whole_pat.with_name(whole_pat.name + ".made.json").exists():
                    entries.append(_seq_entry(whole_pat, chunk))
                    continue
                if (len(runs) == 1 or (whole_spec != "%d" and any(len(r) >= 2 for r in runs))) \
                        and _can_group_unrecorded(chunk, parent, prefix, suffix, plain_lower):
                    entries.append(_seq_entry(whole_pat, chunk))
                    continue

            by_pat: dict[Path, list[tuple[list[tuple[int, str, Path]], bool]]] = {}
            for run in runs:
                spec = _infer_spec(run, parent, prefix, suffix)
                if spec is None:
                    entries.extend(f for _, _, f in run)
                    continue
                pat = parent / f"{prefix}{spec}{suffix}"
                has_record = pat.with_name(pat.name + ".made.json").exists()
                if has_record or _can_group_unrecorded(run, parent, prefix, suffix, plain_lower):
                    by_pat.setdefault(pat, []).append((run, has_record))
                else:
                    entries.extend(f for _, _, f in run)
            for pat, grouped in by_pat.items():
                if len(grouped) == 1:
                    entries.append(_seq_entry(pat, grouped[0][0]))
                else:
                    merged = sorted((item for run, _ in grouped for item in run), key=lambda x: x[0])
                    if any(hr for _, hr in grouped) or _can_group_unrecorded(merged, parent, prefix, suffix, plain_lower):
                        entries.append(_seq_entry(pat, merged))
                    else:
                        entries.extend(f for _, _, f in merged)

    entries.sort(key=lambda x: x["pattern"] if isinstance(x, dict) else str(x))
    return entries
