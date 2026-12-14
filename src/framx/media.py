"""ffmpeg helpers. framx runs the static ffmpeg that imageio-ffmpeg ships, so nothing else needs
installing and every machine has the same filters (libass for captions) and encoders."""
import functools
import os
import re
import signal
import subprocess
import tempfile
import threading
import time
from concurrent.futures import CancelledError, ThreadPoolExecutor, wait
from pathlib import Path

import numpy as np

from .edit import cache_dir

SR = 16000  # sample rate the speech models take
FONT = "/System/Library/Fonts/Supplemental/Arial.ttf"
# HDR to SDR BT.709 in linear light: the nits that become 1.0, and the curve that brings the highlights down.
# Fitted to Apple's own conversion (avconvert to H.264) of grey ramps. HLG, as iPhones film by default: 4 of 255
# grey levels off on average, 9 at most. PQ: 0.5 on average and 3 at most up to 1000 nits.
TONEMAP = {"arib-std-b67": (250, "hable:desat=0:peak=5"), "smpte2084": (203, "mobius:desat=0:peak=3:param=0.5")}


def compile_swift(source: str, binary: str, needed_for: str, flags: tuple[str, ...] = (), *, cancel=None) -> str:
    """Compile a bundled Apple Vision Swift helper on first use (or after source edits) into the cache."""
    src, exe = Path(__file__).with_name(source), cache_dir() / "bin" / binary
    if not exe.exists() or exe.stat().st_mtime < src.stat().st_mtime:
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


def capture(args, *, cancel=None, input=None, text=False, env=None, timeout=None, check=False, cwd=None):
    """Capture a media helper's output and reap the helper on cancellation or timeout."""
    if cancel is None:
        return subprocess.run(args, input=input, capture_output=True, text=text, env=env, timeout=timeout, check=check, cwd=cwd)
    check_cancel(cancel)
    deadline = time.monotonic() + timeout if timeout is not None else None
    with subprocess.Popen(args, stdin=subprocess.PIPE if input is not None else subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=text, env=env, cwd=cwd, start_new_session=True) as proc, \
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
            stdout, stderr = transfer.result()
        except BaseException:
            try:
                os.killpg(proc.pid, signal.SIGKILL)  # swiftc can start its own compiler process
            except ProcessLookupError:
                pass
            raise
        check_cancel(cancel)
        result = subprocess.CompletedProcess(args, proc.returncode, stdout, stderr)
        if check:
            result.check_returncode()
        return result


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


def probe(path, *, cancel=None) -> dict:
    """Duration (0 for a still picture), picture size as displayed (after rotation), frame rate, whether
    there is sound, the codecs in words ("hevc HDR (HLG), aac stereo 48 kHz"), and for an HDR picture its
    colours as "matrix/primaries/transfer" under "hdr" (None for SDR)."""
    p = str(Path(path).expanduser().resolve())
    err = capture([ffmpeg(), "-hide_banner", "-i", p], cancel=cancel).stderr.decode("utf-8", errors="replace")
    m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", err)
    if not m and "Duration: N/A" not in err:
        raise ValueError(f"{path}: ffmpeg cannot read it as a video, a picture or a sound")
    info = {"duration": round(int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3]), 3) if m else 0.0,  # a still has none
            "audio": bool(re.search(r"^\s*Stream #[^\n]*?: Audio: ", err, re.M)), "width": None, "height": None, "fps": None}
    v = re.search(r"^\s*Stream #[^\n]*?: Video: (?!.*attached pic).*?(\d{2,5})x(\d{2,5})(?:.*?([\d.]+) fps)?", err, re.M)
    if v:
        w, h = int(v[1]), int(v[2])
        if re.search(r"rotation of -?(90|270)\.00 degrees|rotate\s*:\s*-?(90|270)\b", err):
            w, h = h, w
        info.update(width=w, height=h, fps=float(v[3]) if v[3] else None)
    codec = re.search(r"^\s*Stream #[^\n]*?: Video: (?!.*attached pic)(\w+)[^\n]*", err, re.M)
    if codec and codec[1] in ("vp8", "vp9"):
        metadata = err[codec.end():].split("\n  Stream #", 1)[0]
        if re.search(r"^\s*alpha_mode\s*:\s*1\s*$", metadata, re.I | re.M):
            info["alpha_decoder"] = "libvpx" if codec[1] == "vp8" else "libvpx-vp9"
    if codec:
        # FFmpeg reports the decoded pixel format after the codec. A palette can carry
        # transparency, and WebM signals its separate alpha plane in stream metadata.
        info["alpha"] = bool(info.get("alpha_decoder") or re.search(
            r", (?:rgba|bgra|argb|abgr|yuva|gbrap|ya|ayuv|vuya|uyva|pal8)\w*\b", codec[0]))
    hdr = re.search(r"\((?:(?:tv|pc), )?([\w-]+)/([\w-]+)/(arib-std-b67|smpte2084)\b", codec[0]) if codec else None
    info["hdr"] = f"{hdr[1].replace('unknown', 'bt2020nc')}/{hdr[2].replace('unknown', 'bt2020')}/{hdr[3]}" if hdr else None
    sound = re.search(r"^\s*Stream #[^\n]*?: Audio: (\w+)[^,\n]*, (\d+) Hz, ([\w.() ]+?)(?:,|\n)", err, re.M)
    picture = [codec[1] + (f" HDR ({'HLG' if hdr[3] == 'arib-std-b67' else 'PQ'})" if hdr else "")] if codec and v else []
    info["format"] = ", ".join(picture + ([f"{sound[1]} {sound[3].strip()} {int(sound[2]) / 1000:g} kHz"] if sound else []))
    return info


def video_input(path, info: dict) -> list[str]:
    """Input arguments for a picture stream. FFmpeg's native VP8/VP9 decoders discard WebM alpha."""
    decoder = ["-c:v:0", info["alpha_decoder"]] if info.get("alpha_decoder") else []
    return [*decoder, "-i", str(path)]


@functools.lru_cache(maxsize=128)
def first_video_pts(path, seek, decoder, revision):
    """Source timestamp and time base of the first frame an accurate input seek actually delivers."""
    r = subprocess.run([ffmpeg(), "-hide_banner", "-nostats", "-copyts", "-ss", seek,
                        *video_input(path, {"alpha_decoder": decoder}), "-map", "0:v:0", "-vf", "showinfo=checksum=0",
                        "-frames:v", "1", "-an", "-f", "null", "-"], capture_output=True, text=True)
    base = re.search(r"config in time_base: (\d+/\d+)", r.stderr)
    frame = re.search(r"\bn:\s*0 pts:\s*(-?\d+)", r.stderr)
    return (int(frame[1]), base[1]) if not r.returncode and base and frame else None


def filtered_size(path, filters: str, at: float = 0.0, *, cancel=None) -> tuple[int, int]:
    """The size of a video's picture once ffmpeg `filters` have run on its frame at `at`: what a clip with filters of
    its own brings to the frame, smaller than the source's after a crop in them."""
    check_cancel(cancel)
    p = Path(path).expanduser().resolve()
    return _filtered_size(str(p), p.stat().st_mtime_ns, round(float(at), 3), filters)


@functools.lru_cache(maxsize=256)
def _filtered_size(path: str, mtime: int, at: float, filters: str) -> tuple[int, int]:
    r = subprocess.run([ffmpeg(), "-v", "error", "-ss", f"{at:.3f}", *video_input(path, probe(path)), "-frames:v", "1", "-vf", filters,
                        "-c:v", "ppm", "-f", "image2pipe", "-"], capture_output=True)
    m = re.match(rb"P[56]\s+(\d+)\s+(\d+)\s", r.stdout)
    if r.returncode or not m:
        raise ValueError(f"filters {filters!r}: ffmpeg could not run them on {Path(path).name}: "
                         + r.stderr.decode("utf-8", errors="replace").strip()[-300:])
    return int(m[1]), int(m[2])


def sdr(hdr: str | None, *, alpha: bool = False, rgb: bool = False) -> str:
    """The filters, each after a comma, that bring a picture with probe's "hdr" colours to SDR BT.709: what
    every framx render shows and what it looks at. Nothing for an SDR picture."""
    if not hdr:
        return ""
    matrix, primaries, transfer = hdr.split("/")
    npl, curve = TONEMAP[transfer]
    linear, output = ("gbrapf32le", "yuva420p") if alpha else ("gbrpf32le", "yuv420p")
    encoding = "m=gbr:r=full" if rgb else "m=bt709:r=tv"
    if rgb:
        output = "gbrap16le" if alpha else "gbrp16le"
    return (f",setparams=colorspace={matrix}:color_primaries={primaries}:color_trc={transfer},zscale=t=linear:npl={npl},"
            f"format={linear},zscale=p=bt709,tonemap={curve},zscale=t=bt709:{encoding},format={output}")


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


def frames(path, times: list[float], width: int = 640, grid: bool | str = False,
           region=None) -> list[tuple[float, bytes]]:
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
        for seek in (t, t - 0.5, t - 2.0):
            r = subprocess.run([ffmpeg(), "-v", "error", "-ss", f"{max(0.0, seek):.3f}", "-i", p, "-frames:v", "1",
                                "-vf", f"{size}{sdr(info['hdr'])}{lines}", "-f", "image2pipe", "-c:v", "mjpeg", "-q:v", "4", "-"],
                               capture_output=True)
            if not r.returncode and r.stdout:
                out.append((round(max(0.0, seek), 2), r.stdout))
                break
        else:
            raise RuntimeError(f"ffmpeg could not read the picture at {t:.2f} s: {r.stderr.decode(errors='replace')[-300:]}")
    return out


def sheet(path, marks: list[tuple[float, str]], cols=5) -> bytes:
    """One JPEG of several moments of a video in reading order, each with its label: how an agent looks over
    many shots at once. At most 20 marks."""
    p = str(Path(path).expanduser().resolve())
    info = probe(p)
    if not info["width"]:
        raise ValueError(f"{path} has no picture")
    if not 1 <= len(marks) <= 20:
        raise ValueError("give 1 to 20 marks")
    w = 320 if info["width"] >= info["height"] else 180
    h = round(w * info["height"] / info["width"] / 2) * 2
    for backoff in (0.05, 0.5, 2.0):
        args, parts = [ffmpeg(), "-v", "error"], []
        cap = max(0.0, info["duration"] - backoff)
        for i, (t, label) in enumerate(marks):
            args += ["-ss", f"{max(0.0, min(t, cap)):.3f}", "-i", p]
            text = label.replace("\\", "").replace("'", "").replace(":", "\\:").replace("%", "")
            parts.append(f"[{i}:v:0]setpts=PTS-STARTPTS,scale={w}:{h}{sdr(info['hdr'])},drawtext=fontfile={FONT}:text='{text}':fontsize=16:"
                         f"fontcolor=white:box=1:boxcolor=black@0.7:boxborderw=4:x=5:y=5[t{i}]")
        if len(marks) > 1:
            layout = "|".join(f"{(i % cols) * w}_{(i // cols) * h}" for i in range(len(marks)))
            parts.append("".join(f"[t{i}]" for i in range(len(marks))) + f"xstack=inputs={len(marks)}:layout={layout}:fill=black[o]")
        r = subprocess.run(args + ["-filter_complex", ";".join(parts), "-map", "[o]" if len(marks) > 1 else "[t0]", "-frames:v", "1",
                                   "-f", "image2pipe", "-c:v", "mjpeg", "-q:v", "5", "-"], capture_output=True)
        if not r.returncode and r.stdout:
            return r.stdout
    raise RuntimeError(f"ffmpeg could not draw the sheet: {r.stderr.decode(errors='replace')[-300:]}")


def load_audio(path, cancel=None) -> np.ndarray:
    """Mono 16 kHz float32 samples of the whole file."""
    p = str(Path(path).expanduser().resolve())
    r = capture([ffmpeg(), "-v", "error", "-i", p, "-vn", "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"],
                       cancel=cancel)
    if r.returncode:
        raise RuntimeError(f"ffmpeg could not decode the sound of {path}: {r.stderr.decode(errors='replace')[-300:]}")
    return np.frombuffer(r.stdout, dtype=np.float32)


def mp3(samples: np.ndarray) -> bytes:
    """A 48 kbit/s mono MP3 of 16 kHz samples, for the short clips sent to a cloud listener."""
    return subprocess.run([ffmpeg(), "-v", "error", "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", "-",
                           "-b:a", "48k", "-f", "mp3", "-"],
                          input=samples.astype(np.float32).tobytes(), capture_output=True, check=True).stdout
