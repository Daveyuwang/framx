"""Assemble the local courtyard delivery from an immutable set of numbered images."""

import argparse
import json
import shutil
import wave
from pathlib import Path

import numpy as np

from framx import render

RATE = 48000


def sound(path):
    """Original stereo air, distant tyres, runoff and one resonant water drop."""
    rng = np.random.default_rng(448)
    t = np.arange(12 * RATE) / RATE
    channels = []
    for side in (-1, 1):
        air = rng.normal(size=len(t))
        hiss = np.convolve(air, np.ones(7) / 7, mode="same")
        traffic = np.convolve(air, np.ones(240) / 240, mode="same")
        track = 0.22 * traffic + 0.012 * hiss
        track += (0.13 * traffic + 0.026 * hiss) * np.exp(-(((t - 3.5 - side * 0.5) / 1.8) ** 2))
        for _ in range(1200):
            i = int(rng.uniform(0, len(t) - 1200))
            v = t[:1200]
            track[i : i + 1200] += (
                rng.uniform(0.001, 0.015) * np.exp(-v * 195) * np.sin(v * rng.uniform(9500, 24000))
            )
        u = np.maximum(0, t - 231 / 24 - side * 0.00012)
        track += 0.108 * np.sin(2 * np.pi * (720 * u + 2600 * u**2)) * np.exp(-u * 19)
        track += 0.044 * np.sin(2 * np.pi * (1160 * u + 1100 * u**2)) * np.exp(-u * 34)
        channels.append(track * np.clip(4 * np.minimum(t, 12 - t), 0, 1))
    with wave.open(str(path), "wb") as stream:
        stream.setparams((2, 2, RATE, 0, "NONE", ""))
        stream.writeframes((np.stack(channels, axis=1) * 32767).astype("<i2").tobytes())


def write(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def build(folder, base=None):
    folder = folder.resolve()
    config = json.loads((folder / "settings.json").read_text())
    source = folder / "material"
    source.mkdir(exist_ok=True)
    for i in range(288):
        name = f"street-{i:04d}.png"
        if base and not 72 <= i < 216:
            frame = base / "material" / name
        else:
            frame = folder / name
        shutil.copyfile(frame, source / name)
    audio = source / "courtyard.wav"
    if base:
        shutil.copyfile(base / "material" / audio.name, audio)
    else:
        sound(audio)
    pattern = source / "street-%04d.png"
    provenance = dict(how="code", ai_generated=False, license="Original procedural assets, no external media")
    write(
        Path(str(pattern) + ".made.json"),
        dict(
            **provenance,
            tool="Blender Cycles",
            settings=config,
            scene="../street.blend",
            camera_and_hinges="../poses.json",
            frames=[0, 288],
            colour="AgX to sRGB",
        ),
    )
    write(Path(str(audio) + ".made.json"), dict(**provenance, tool="NumPy", seed=448, rate=RATE))
    width = config["width"]
    timeline = dict(
        size=f"{width}x{width * 9 // 16}",
        fps=24,
        captions=False,
        video=[{"sequence": dict(pattern=str(pattern), start_number=0, count=288, fps=24)}],
        audio=[dict(source=str(audio), role="effect", start=0)],
    )
    write(folder / "timeline.json", timeline)
    result = render.render_timeline(timeline, folder / "courtyard.mp4", use_defaults=False)
    print(result["output"], result["duration"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--base", type=Path)
    args = parser.parse_args()
    build(args.folder, args.base)
