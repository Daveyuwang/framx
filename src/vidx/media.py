"""ffmpeg helpers. vidx runs the static ffmpeg that imageio-ffmpeg ships, so nothing else needs
installing and every machine has the same filters (libass for captions) and encoders."""
import os
import re
import subprocess
import threading
from pathlib import Path

import numpy as np

from .edit import cache_dir

SR = 16000  # sample rate the speech models take
FONT = "/System/Library/Fonts/Supplemental/Arial.ttf"


def compile_swift(source: str, binary: str, needed_for: str, flags: tuple[str, ...] = ()) -> str:
    """Compile a bundled Apple Vision Swift helper on first use (or after source edits) into the cache."""
    src, exe = Path(__file__).with_name(source), cache_dir() / "bin" / binary
    if not exe.exists() or exe.stat().st_mtime < src.stat().st_mtime:
        exe.parent.mkdir(parents=True, exist_ok=True)
        tmp = exe.with_name(f".{binary}.{os.getpid()}.{threading.get_ident()}.tmp")
        try:
            try:
                r = subprocess.run(["swiftc", "-O", *flags, str(src), "-o", str(tmp)], capture_output=True, text=True)
            except FileNotFoundError:
                raise RuntimeError(f"{needed_for} needs Apple's Swift compiler: run xcode-select --install") from None
            if r.returncode:
                raise RuntimeError(f"building the {binary} helper failed: {r.stderr[-500:]}")
            tmp.replace(exe)
        finally:
            tmp.unlink(missing_ok=True)
    return str(exe)


def ffmpeg() -> str:
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def probe(path) -> dict:
    """Duration (0 for a still picture), picture size as displayed (after rotation), frame rate, whether
    there is sound, and the codecs in words ("h264, aac stereo 48 kHz")."""
    p = str(Path(path).expanduser().resolve())
    err = subprocess.run([ffmpeg(), "-hide_banner", "-i", p], capture_output=True).stderr.decode("utf-8", errors="replace")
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
    codec = re.search(r"^\s*Stream #[^\n]*?: Video: (?!.*attached pic)(\w+)", err, re.M)
    sound = re.search(r"^\s*Stream #[^\n]*?: Audio: (\w+)[^,\n]*, (\d+) Hz, ([\w.() ]+?)(?:,|\n)", err, re.M)
    info["format"] = ", ".join(([codec[1]] if codec and v else []) + ([f"{sound[1]} {sound[3].strip()} {int(sound[2]) / 1000:g} kHz"] if sound else []))
    return info


def rate(fps: float) -> str:
    """The exact frame rate ffmpeg rounded for display (29.97 is 30000/1001)."""
    for base in (24, 30, 60, 120):
        if abs(fps - base * 1000 / 1001) < 0.01:
            return f"{base * 1000}/1001"
    return f"{fps:g}"


def frames(path, times: list[float], width: int = 640) -> list[tuple[float, bytes]]:
    """(time, JPEG) pictures of a video at the given times (at most 12), `width` pixels wide. Near the end,
    where the picture can stop before the sound does, the last picture before the time."""
    p = str(Path(path).expanduser().resolve())
    info = probe(p)
    if not info["width"]:
        raise ValueError(f"{path} has no picture")
    if not 1 <= len(times) <= 12:
        raise ValueError("give 1 to 12 times")
    outside = [t for t in times if not 0 <= t <= info["duration"]]
    if outside:
        raise ValueError(f"times outside the video, which runs 0 to {info['duration']:.2f} s: {outside}")
    width = max(160, min(1280, int(width))) // 2 * 2
    out = []
    for t in times:
        for seek in (t, t - 0.5, t - 2.0):
            r = subprocess.run([ffmpeg(), "-v", "error", "-ss", f"{max(0.0, seek):.3f}", "-i", p, "-frames:v", "1",
                                "-vf", f"scale={width}:-2", "-f", "image2pipe", "-c:v", "mjpeg", "-q:v", "4", "-"],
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
            parts.append(f"[{i}:v:0]setpts=PTS-STARTPTS,scale={w}:{h},drawtext=fontfile={FONT}:text='{text}':fontsize=16:"
                         f"fontcolor=white:box=1:boxcolor=black@0.7:boxborderw=4:x=5:y=5[t{i}]")
        if len(marks) > 1:
            layout = "|".join(f"{(i % cols) * w}_{(i // cols) * h}" for i in range(len(marks)))
            parts.append("".join(f"[t{i}]" for i in range(len(marks))) + f"xstack=inputs={len(marks)}:layout={layout}:fill=black[o]")
        r = subprocess.run(args + ["-filter_complex", ";".join(parts), "-map", "[o]" if len(marks) > 1 else "[t0]", "-frames:v", "1",
                                   "-f", "image2pipe", "-c:v", "mjpeg", "-q:v", "5", "-"], capture_output=True)
        if not r.returncode and r.stdout:
            return r.stdout
    raise RuntimeError(f"ffmpeg could not draw the sheet: {r.stderr.decode(errors='replace')[-300:]}")


def load_audio(path) -> np.ndarray:
    """Mono 16 kHz float32 samples of the whole file."""
    p = str(Path(path).expanduser().resolve())
    r = subprocess.run([ffmpeg(), "-v", "error", "-i", p, "-vn", "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"],
                       capture_output=True)
    if r.returncode:
        raise RuntimeError(f"ffmpeg could not decode the sound of {path}: {r.stderr.decode(errors='replace')[-300:]}")
    return np.frombuffer(r.stdout, dtype=np.float32)


def mp3(samples: np.ndarray) -> bytes:
    """A 48 kbit/s mono MP3 of 16 kHz samples, for the short clips sent to a cloud listener."""
    return subprocess.run([ffmpeg(), "-v", "error", "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", "-",
                           "-b:a", "48k", "-f", "mp3", "-"],
                          input=samples.astype(np.float32).tobytes(), capture_output=True, check=True).stdout
