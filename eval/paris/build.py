"""Assemble the local courtyard delivery from an immutable set of numbered images."""

import argparse
import json
import os
import shutil
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np

from framx import records, render, sequence

RATE = 48000
FRAMES = 288
FPS = 24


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


def parse_size(spec: str) -> list[int]:
    parts = spec.lower().split("x")
    if len(parts) != 2 or not all(p.isdigit() for p in parts):
        raise argparse.ArgumentTypeError(f"Expected WxH size such as 1920x1080, got {spec!r}")
    w, h = int(parts[0]), int(parts[1])
    if w < 16 or h < 16:
        raise argparse.ArgumentTypeError(f"Size dimensions must be at least 16, got {spec!r}")
    return [w, h]


def stamp(path: Path) -> list[int]:
    st = path.stat()
    return [st.st_size, st.st_mtime_ns]


def read_base(base: Path) -> tuple[dict, dict]:
    rec = records.made(base / "material" / "street-%04d.png")
    if rec is None:
        settings_path = base / "settings.json"
        rec = {"settings": json.loads(settings_path.read_text())} if settings_path.is_file() else {}
    shot = rec.get("shot") if isinstance(rec.get("shot"), dict) else {}
    return rec, shot


def in_ranges(frame: int, ranges: list[list[int]]) -> bool:
    return any(a <= frame < b for a, b in ranges)


def scene_command(folder: Path, config: dict, base: Path | None, *, blender_py: str | None = None) -> list[str]:
    scene_script = Path(__file__).resolve().with_name("scene.py")
    bpy_bin = blender_py or os.environ.get("BLENDER_PY")
    cmd = [bpy_bin, str(scene_script)] if bpy_bin else ["blender", "-b", "--python", str(scene_script), "--"]
    cmd += [
        str(folder),
        "--width",
        str(config["width"]),
        "--samples",
        str(config["samples"]),
        "--start",
        str(config["start"]),
    ]
    if int(config.get("end", 216)) != 216:
        cmd += ["--end", str(config["end"])]
    if config.get("device") == "GPU":
        cmd.append("--metal")
    if config.get("clay"):
        cmd.append("--clay")
    if base:
        cmd += ["--base", str(base)]
    return cmd


def rebuild_command(
    folder: Path,
    base: Path | None,
    *,
    stage: str,
    final_size: list[int],
    take: str,
    blender_py: str | None = None,
) -> list[str]:
    build_script = Path(__file__).resolve()
    cmd = [
        sys.executable,
        str(build_script),
        str(folder),
        "--rebuild",
        "--stage",
        stage,
        "--final-size",
        f"{final_size[0]}x{final_size[1]}",
        "--take",
        take,
    ]
    if base:
        cmd += ["--base", str(base)]
    bpy_bin = blender_py or os.environ.get("BLENDER_PY")
    if bpy_bin:
        cmd += ["--blender-py", bpy_bin]
    return cmd


def build(folder, base=None, *, stage=None, final_size=None, take=None, blender_py=None):
    folder = folder.resolve()
    base = base.resolve() if base else None
    config = json.loads((folder / "settings.json").read_text())
    start = int(config["start"])
    end = int(config["end"])
    width = int(config["width"])
    height = width * 9 // 16
    base_rec, base_shot = read_base(base) if base else ({}, {})
    if base:
        base_timing = base_shot.get("timing") if isinstance(base_shot.get("timing"), dict) else {}
        base_params = base_shot.get("params") if isinstance(base_shot.get("params"), dict) else {}
        base_settings = base_rec.get("settings") if isinstance(base_rec.get("settings"), dict) else {}
        base_width = base_params.get("width", base_settings.get("width"))
        if base_width is None:
            base_first = base / "material" / "street-0000.png"
            if base_first.is_file():
                st = base_first.stat()
                rev = (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
                base_width = sequence.frame_layout(base_first, rev)[0][0]
        if base_width is not None and int(base_width) != width:
            raise ValueError(
                f"Rendered width {width} does not match base take width {int(base_width)} at {base}; "
                "re-render at the base take's width or build without --base"
            )
        old_start = int(base_timing.get("fold_start", base_params.get("start", base_settings.get("start", 72))))
        old_end = int(base_timing.get("open", base_params.get("end", base_settings.get("end", 216))))
        min_start, max_end = min(old_start, start), max(old_end, end)
        rendered = config.get("rendered")
        if rendered is not None:
            missing = [i for i in range(min_start, max_end) if not in_ranges(i, rendered)]
            if missing:
                raise ValueError(
                    f"Rendered ranges {rendered} do not cover required retiming window [{min_start}, {max_end}) "
                    f"against base take {base}"
                )
        else:
            rendered = [[min_start, max_end]]
    else:
        min_start, max_end = start, end
        rendered = [[0, FRAMES]]
    source = folder / "material"
    source.mkdir(exist_ok=True)
    for i in range(FRAMES):
        name = f"street-{i:04d}.png"
        frame = folder / name if (not base or in_ranges(i, rendered)) else base / "material" / name
        shutil.copyfile(frame, source / name)
    audio = source / "courtyard.wav"
    if base:
        shutil.copyfile(base / "material" / audio.name, audio)
    else:
        sound(audio)
    pattern = source / "street-%04d.png"
    base_size = base_shot.get("size") if isinstance(base_shot.get("size"), list) else None
    if final_size is not None:
        target_size = list(final_size)
        resolved_stage = stage or ("preview" if (width, height) != tuple(target_size) else "final")
    elif stage == "final":
        target_size = [width, height]
        resolved_stage = "final"
    elif stage == "preview":
        target_size = list(base_size) if base_size else [1920, 1080]
        resolved_stage = "preview"
    elif base_size:
        target_size = list(base_size)
        resolved_stage = "preview" if (width, height) != tuple(target_size) else "final"
    elif width < 1920:
        target_size = [1920, 1080]
        resolved_stage = "preview"
    else:
        target_size = [width, height]
        resolved_stage = "final"
    resolved_take = take or folder.name
    protect = [[a, b] for a, b in ((0, min_start), (max_end, FRAMES)) if a < b]
    shot = {
        "id": "courtyard",
        "take": resolved_take,
        "stage": resolved_stage,
        "frames": [0, FRAMES],
        "fps": str(FPS),
        "size": target_size,
        "alpha": False,
        "project": "../street.blend",
        "inputs": {
            "../street.blend": stamp(folder / "street.blend"),
            "../settings.json": stamp(folder / "settings.json"),
        },
        "timing": {"fold_start": start, "open": end},
        "protect": protect,
        "params": {
            "start": start,
            "end": end,
            "samples": config["samples"],
            "seed": config["seed"],
            "width": width,
            "clay": bool(config.get("clay", False)),
        },
        "rebuild": rebuild_command(
            folder,
            base,
            stage=resolved_stage,
            final_size=target_size,
            take=resolved_take,
            blender_py=blender_py,
        ),
    }
    if base:
        shot["base"] = {
            "take": base_shot.get("take") or base.name,
            "pattern": os.path.relpath(base / "material" / "street-%04d.png", source),
            "rendered": rendered,
        }
    provenance = dict(how="code", ai_generated=False, license="Original procedural assets, no external media")
    write(
        Path(str(pattern) + ".made.json"),
        dict(
            **provenance,
            tool="Blender Cycles",
            settings=config,
            scene="../street.blend",
            camera_and_hinges="../poses.json",
            frames=[0, FRAMES],
            colour="AgX to sRGB",
            shot=shot,
        ),
    )
    write(Path(str(audio) + ".made.json"), dict(**provenance, tool="NumPy", seed=448, rate=RATE))
    timeline = dict(
        fps=FPS,
        captions=False,
        video=[{"sequence": dict(pattern=str(pattern), start_number=0, count=FRAMES, fps=FPS)}],
        audio=[dict(source=str(audio), role="effect", start=0)],
    )
    write(folder / "timeline.json", timeline)
    result = render.render_timeline(timeline, folder / "courtyard.mp4", use_defaults=False)
    print(result["output"], result["duration"])


def rebuild(folder, base=None, *, stage=None, final_size=None, take=None, blender_py=None):
    """Re-run scene.py for this take, then reassemble material/, update .made.json and render."""
    folder = folder.resolve()
    base = base.resolve() if base else None
    config = json.loads((folder / "settings.json").read_text())
    subprocess.run(scene_command(folder, config, base, blender_py=blender_py), check=True)
    build(folder, base, stage=stage, final_size=final_size, take=take, blender_py=blender_py)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--base", type=Path)
    parser.add_argument("--stage", choices=("preview", "final"))
    parser.add_argument("--final-size", type=parse_size)
    parser.add_argument("--take")
    parser.add_argument("--blender-py")
    parser.add_argument("--rebuild", action="store_true")
    args = parser.parse_args()
    fn = rebuild if args.rebuild else build
    fn(
        args.folder,
        args.base,
        stage=args.stage,
        final_size=args.final_size,
        take=args.take,
        blender_py=args.blender_py,
    )
