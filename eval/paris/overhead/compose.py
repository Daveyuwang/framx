"""Two rendered 3D layers and synthetic sound. No footage input."""

import argparse
import json
import subprocess
import wave
from pathlib import Path

import cv2
import numpy as np

from framx import media, revision

N = 282
RATE = 48000
FPS = "24000/1001"
DURATION = N * 1001 / 24000


def ambience(path):
    rng = np.random.default_rng(551)
    t = np.arange(round(DURATION * RATE)) / RATE
    sweep = np.sin(np.pi * t / DURATION) ** 2
    air = []
    for side in [-1, 1]:
        noise = rng.normal(size=len(t))
        rumble = np.convolve(noise, np.ones(370) / 370, mode="same")
        rain = np.convolve(noise, np.ones(9) / 9, mode="same")
        creak = np.sin(2 * np.pi * (48 * t + 0.72 * t * t) + side * 0.15)
        tone = np.sin(2 * np.pi * (113 * t - 1.1 * t * t) + side * 0.17)
        track = 0.017 * rain + (0.24 + 1.25 * sweep) * rumble + sweep * (0.047 * creak + 0.012 * tone)
        for second in [1.2, 3.8, 6.2, 8.12]:
            u = np.maximum(0, t - second - side * 0.002)
            track += 0.09 * np.exp(-2.9 * u) * np.sin(2 * np.pi * (72 * u - 8 * u * u))
        air.append(track * np.clip(np.minimum(t * 2, (DURATION - t) * 0.9), 0, 1))
    with wave.open(str(path), "wb") as stream:
        stream.setparams((2, 2, RATE, 0, "NONE", ""))
        stream.writeframes((np.stack(air, axis=1).clip(-1, 1) * 32767).astype("<i2").tobytes())


def check_motion(root, movie):
    """Check every output transition and the reveal independently of the FFmpeg encode."""
    cap = cv2.VideoCapture(str(movie))
    previous = None
    deltas, sky = [], []
    try:
        for i in range(N):
            ok, picture = cap.read()
            if not ok:
                raise ValueError(f"Missing frame {i}")
            small = cv2.resize(picture, (384, 160), interpolation=cv2.INTER_AREA)
            if previous is not None:
                deltas.append(float(cv2.absdiff(previous, small).mean()))
            previous = small
            if i in (0, 80, 141, 220, 281):
                layer = cv2.imread(str(root / "street" / f"front-{i:04d}.png"), cv2.IMREAD_UNCHANGED)
                sky.append(float(np.mean(layer[:, :, 3] < 5)))
        if cap.read()[0] or min(deltas) < 0.1 or max(deltas) > 25:
            raise ValueError("Unexpected cut, hold or extra frame")
        if sky[0] > 0.3 or sky[-1] < 0.75 or min(np.diff(sky)) <= 0:
            raise ValueError("The camera missed the overhead reveal")
        return {"transitions": len(deltas), "sky_fraction": sky}
    finally:
        cap.release()


def compose(root):
    out = root / "Overhead-Paris.mp4"
    audio = root / "Air.wav"
    ambience(audio)
    for name, prefix in (("city", "city"), ("street", "front")):
        for frame in range(N):
            path = root / name / f"{prefix}-{frame:04d}.png"
            if not path.is_file():
                raise FileNotFoundError(path)
    filters = (
        "[0:v]scale=1536:640:flags=lanczos,eq=brightness=0.005:contrast=0.91:saturation=0.76,format=yuv444p[sky];"
        "[1:v]scale=1536:640:flags=lanczos,format=yuva444p[fg];"
        "[sky][fg]overlay=format=yuv444:shortest=1,eq=saturation=0.88,noise=alls=2:allf=t,format=yuv420p[v]"
    )
    subprocess.run(
        [
            media.ffmpeg(),
            "-loglevel",
            "error",
            "-y",
            "-framerate",
            FPS,
            "-i",
            str(root / "city/city-%04d.png"),
            "-framerate",
            FPS,
            "-i",
            str(root / "street/front-%04d.png"),
            "-i",
            str(audio),
            "-filter_complex",
            filters,
            "-map",
            "[v]",
            "-map",
            "2:a",
            "-c:v",
            "libx264",
            "-crf",
            "15",
            "-preset",
            "veryfast",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-movflags",
            "+faststart",
            str(out),
        ],
        check=True,
    )
    report = revision.compare(
        out,
        out,
        {"version": 1, "require": [{"op": "duration_under", "seconds": 15}], "preserve": [{"track": "mix"}]},
    )
    info = report["base"]
    if (
        report["verification"] != "pass"
        or info["frames"] != N
        or info["fps"] != FPS
        or abs(info["duration_s"] - DURATION) > 0.025
    ):
        raise ValueError("Unexpected delivery clock")
    del info["path"]
    info.update(check_motion(root, out))
    (root / "delivery.json").write_text(json.dumps(info, indent=2))
    print(info)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    compose(parser.parse_args().root)
