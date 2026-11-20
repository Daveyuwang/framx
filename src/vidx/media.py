"""ffmpeg helpers. vidx runs the static ffmpeg that imageio-ffmpeg ships, so nothing else needs
installing and every machine has the same filters (libass for captions) and encoders."""
import re
import subprocess

import numpy as np

SR = 16000  # sample rate the speech models take


def ffmpeg() -> str:
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def probe(path) -> dict:
    """Duration, picture size as displayed (after rotation), frame rate, and whether there is sound."""
    err = subprocess.run([ffmpeg(), "-hide_banner", "-i", str(path)], capture_output=True, text=True).stderr
    m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", err)
    if not m:
        raise ValueError(f"{path}: ffmpeg cannot read it as audio or video")
    info = {"duration": round(int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3]), 3), "audio": " Audio: " in err,
            "width": None, "height": None, "fps": None}
    v = re.search(r" Video: (?!.*attached pic).*?(\d{2,5})x(\d{2,5})(?:.*?([\d.]+) fps)?", err)
    if v:
        w, h = int(v[1]), int(v[2])
        if re.search(r"rotation of -?(90|270)\.00 degrees|rotate\s*:\s*(90|270)", err):
            w, h = h, w
        info.update(width=w, height=h, fps=float(v[3]) if v[3] else None)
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
    info = probe(path)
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
            r = subprocess.run([ffmpeg(), "-v", "error", "-ss", f"{max(0.0, seek):.3f}", "-i", str(path), "-frames:v", "1",
                                "-vf", f"scale={width}:-2", "-f", "image2pipe", "-c:v", "mjpeg", "-q:v", "4", "-"],
                               capture_output=True)
            if not r.returncode and r.stdout:
                out.append((round(max(0.0, seek), 2), r.stdout))
                break
        else:
            raise RuntimeError(f"ffmpeg could not read the picture at {t:.2f} s: {r.stderr.decode(errors='replace')[-300:]}")
    return out


def load_audio(path) -> np.ndarray:
    """Mono 16 kHz float32 samples of the whole file."""
    r = subprocess.run([ffmpeg(), "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"],
                       capture_output=True)
    if r.returncode:
        raise RuntimeError(f"ffmpeg could not decode the sound of {path}: {r.stderr.decode(errors='replace')[-300:]}")
    return np.frombuffer(r.stdout, dtype=np.float32)


def mp3(samples: np.ndarray) -> bytes:
    """A 48 kbit/s mono MP3 of 16 kHz samples, for the short clips sent to a cloud listener."""
    return subprocess.run([ffmpeg(), "-v", "error", "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", "-",
                           "-b:a", "48k", "-f", "mp3", "-"],
                          input=samples.astype(np.float32).tobytes(), capture_output=True, check=True).stdout
