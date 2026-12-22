"""Check Paris sources, poses and both decoded deliveries without an agent or a judge."""

import argparse
import copy
import filecmp
import json
import subprocess
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory

import cv2
import numpy as np

from framx import media, records, revision


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def take_spec(folder: Path, *, default_start: int) -> dict:
    """Read shot timing, protect ranges, frames, fps and target size from .made.json, with defaults."""
    rec = records.made(folder / "material" / "street-%04d.png") or {}
    shot = rec.get("shot") if isinstance(rec.get("shot"), dict) else {}
    settings = rec.get("settings") if isinstance(rec.get("settings"), dict) else {}
    params = shot.get("params") if isinstance(shot.get("params"), dict) else {}
    frames = shot.get("frames") or rec.get("frames") or [0, 288]
    first, last = int(frames[0]), int(frames[1])
    fps = Fraction(shot.get("fps") or "24")
    if shot.get("size"):
        size = tuple(int(v) for v in shot["size"])
    elif settings.get("width") is not None:
        w = int(settings["width"])
        size = (w, w * 9 // 16)
    else:
        size = (1920, 1080)
    timing = shot.get("timing") if isinstance(shot.get("timing"), dict) else {}
    start = int(timing.get("fold_start", params.get("start", settings.get("start", default_start))))
    end = int(timing.get("open", params.get("end", settings.get("end", 216))))
    raw_protect = shot.get("protect")
    protect = [[int(a), int(b)] for a, b in raw_protect] if raw_protect is not None else None
    return dict(
        first=first,
        last=last,
        count=last - first,
        fps=fps,
        size=size,
        start=start,
        end=end,
        protect=protect,
    )


def motion(original, revised, *, old_timing=(72, 216), new_timing=(96, 216), count=288):
    require(len(original) == len(revised) == count, "Missing pose samples")
    for i, (old, new) in enumerate(zip(original, revised)):
        require(old["camera"] == new["camera"], f"Camera changed at {i}")
        for sample, (start, end) in ((old, old_timing), (new, new_timing)):
            t = np.clip((i - start) / (end - start), 0, 1)
            angle = np.deg2rad(68) * t**2 * (3 - 2 * t)
            wings = np.array(sample["wings"])
            np.testing.assert_allclose(
                wings[:, 3], angle * np.array([-1, 1, -1, 1]), atol=1e-6, err_msg=f"Fold timing at {i}"
            )
            # Reconstruct each edge from its rigid transform. Neighbours meet at both moving joints.
            edge = 2.275 * np.stack((np.cos(wings[:, 3]), np.sin(wings[:, 3])), axis=1)
            left, right = wings[:, :2] - edge, wings[:, :2] + edge
            np.testing.assert_allclose([left[0], right[3]], [[-9.1, 21], [9.1, 21]], atol=3e-6)
            np.testing.assert_allclose(right[[0, 2]], left[[1, 3]], atol=3e-6)
            require(right[1, 0] <= left[2, 0] + 1e-5, "Crossed the centre seam")


def check_source(base, candidate, *, frames=(0, 288), protect=((0, 72), (216, 288))):
    first, last = frames
    changed = []
    for i in range(first, last):
        name = f"street-{i:04d}.png"
        if not filecmp.cmp(base / name, candidate / name, shallow=False):
            require(not any(a <= i < b for a, b in protect), f"Changed protected frame {i}")
            changed.append(i)
    protected_count = len({i for a, b in protect for i in range(a, b)})
    unprotected = (last - first) - protected_count
    min_changed = 100 if unprotected >= 120 else max(1, unprotected // 2)
    require(len(changed) >= min_changed, "Missing retiming")
    require(
        filecmp.cmp(base / "courtyard.wav", candidate / "courtyard.wav", shallow=False),
        "Changed source sound",
    )
    return len(changed)


def grid(folder, *, frames=(0, 288), size=(1920, 1080)):
    # Independent decoder and resampler. Check every delivered frame against its intended source.
    first, last = frames
    frames_out = []
    for i in range(first, last):
        im = cv2.imread(str(folder / f"street-{i:04d}.png"))
        require(im is not None and im.shape == (size[1], size[0], 3), f"Source dimensions at {i}")
        frames_out.append(cv2.resize(im, (160, 90), interpolation=cv2.INTER_AREA))
    return np.array(frames_out)


def delivery(movie, expected, audio=None, *, size=(1920, 1080), fps=Fraction(24), count=288):
    info = media.probe(movie)
    require(
        (info["width"], info["height"]) == size and "stereo 48 kHz" in info["format"],
        "Incorrect streams",
    )
    capture = cv2.VideoCapture(str(movie))
    try:
        require(abs(capture.get(cv2.CAP_PROP_FPS) - float(fps)) < 1e-3, "Wrong cadence")
        errors = []
        for i, source in enumerate(expected):
            ok, frame = capture.read()
            require(ok, f"Missing decoded frame {i}")
            small = cv2.resize(frame, (160, 90), interpolation=cv2.INTER_AREA)
            error = float(cv2.absdiff(source, small).mean())
            require(error < 5, f"Picture mismatch at {i}")
            errors.append(error)
        require(not capture.read()[0], "Unexpected extra frames")
    finally:
        capture.release()
    pcm = subprocess.check_output(
        [media.ffmpeg(), "-v", "error", "-i", str(movie), "-vn", "-f", "f32le", "-"]
    )
    expected_bytes = round(float(Fraction(count, 1) / fps) * 48000) * 2 * 4
    require(len(pcm) == expected_bytes, "Wrong sample count")
    if audio is not None:
        require(audio == pcm, "Changed decoded mix")
    return pcm, round(max(errors), 3)


def reject(name, reason, fn):
    try:
        fn()
    except (ValueError, AssertionError) as e:
        if reason in str(e):
            return name
        raise
    raise ValueError(f"Missed {name}")


def check(base, cut, controls):
    base_spec = take_spec(base, default_start=72)
    cut_spec = take_spec(cut, default_start=96)
    require((base_spec["first"], base_spec["last"]) == (cut_spec["first"], cut_spec["last"]), "Frame range mismatch")
    require(base_spec["fps"] == cut_spec["fps"], "Frame rate mismatch")
    require(base_spec["size"] == cut_spec["size"], "Size mismatch")
    frames = (cut_spec["first"], cut_spec["last"])
    count = cut_spec["count"]
    fps = cut_spec["fps"]
    size = cut_spec["size"]
    if cut_spec["protect"] is not None:
        protect = cut_spec["protect"]
    elif base_spec["protect"] is not None:
        protect = base_spec["protect"]
    else:
        protect = [
            [a, b]
            for a, b in (
                (frames[0], min(base_spec["start"], cut_spec["start"])),
                (max(base_spec["end"], cut_spec["end"]), frames[1]),
            )
            if a < b
        ]
    protected_count = len({i for a, b in protect for i in range(a, b)})
    seconds_exact = float(Fraction(count, 1) / fps)
    seconds = int(seconds_exact) if seconds_exact.is_integer() else seconds_exact
    old_timing = (base_spec["start"], base_spec["end"])
    new_timing = (cut_spec["start"], cut_spec["end"])

    old, new = [json.loads((p / "poses.json").read_text()) for p in (base, cut)]
    motion(old, new, old_timing=old_timing, new_timing=new_timing, count=count)
    changed_count = check_source(base / "material", cut / "material", frames=frames, protect=protect)
    a, b = [p / "courtyard.mp4" for p in (base, cut)]
    audio, err1 = delivery(a, grid(base / "material", frames=frames, size=size), size=size, fps=fps, count=count)
    target = grid(cut / "material", frames=frames, size=size)
    _, err2 = delivery(b, target, audio, size=size, fps=fps, count=count)
    result = revision.compare(a, b, {"version": 1, "preserve": [{"track": "mix"}]})
    require(
        result["verification"] == "pass" and result["alignment"][0]["before_s"] == [0, seconds], "Unaligned sound"
    )
    require(any(row["track"] == "picture" for row in result["changes"]), "No visible edit")
    report = dict(
        frames=count,
        seconds=seconds,
        source_frames_changed=changed_count,
        protected_frames_identical=protected_count,
        camera_samples_identical=count,
        decoded_stereo_samples_per_channel=len(audio) // 8,
        peak_frame_mean_error=[err1, err2],
        decoded_picture_windows_s=result["review"]["after_s"],
    )
    if controls:
        drift_frame = 144 if 0 <= 144 < count else count // 2
        flash_frame = 240 if cut_spec["end"] <= 240 < frames[1] else max(cut_spec["end"], frames[1] - 1)
        altered = copy.deepcopy(new)
        altered[drift_frame]["camera"][0] += 0.1
        caught = [
            reject(
                "camera drift",
                f"Camera changed at {drift_frame}",
                lambda: motion(old, altered, old_timing=old_timing, new_timing=new_timing, count=count),
            ),
            reject(
                "old timing",
                "Fold timing",
                lambda: motion(old, old, old_timing=old_timing, new_timing=new_timing, count=count),
            ),
            reject(
                "old movie under new metadata",
                "Picture mismatch",
                lambda: delivery(a, target, audio, size=size, fps=fps, count=count),
            ),
        ]
        with TemporaryDirectory() as temp:
            bad = Path(temp) / "bad.mp4"
            for name, reason, opts in [
                (
                    "250 ms delay",
                    "Changed decoded mix",
                    ["-c:v", "copy", "-af", f"adelay=250:all=1,atrim=duration={seconds_exact:g}", "-c:a", "aac"],
                ),
                (
                    "flash after hold",
                    f"Picture mismatch at {flash_frame}",
                    [
                        "-vf",
                        f"drawbox=color=white:t=fill:enable='eq(n,{flash_frame})'",
                        "-c:v",
                        "libx264",
                        "-crf",
                        "15",
                        "-preset",
                        "veryfast",
                        "-c:a",
                        "copy",
                    ],
                ),
            ]:
                subprocess.run(
                    [media.ffmpeg(), "-v", "error", "-y", "-i", str(b), *opts, str(bad)], check=True
                )
                caught.append(reject(name, reason, lambda: delivery(bad, target, audio, size=size, fps=fps, count=count)))
        report["rejected"] = caught
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", type=Path)
    parser.add_argument("revision", type=Path)
    parser.add_argument("--controls", action="store_true")
    args = parser.parse_args()
    print(json.dumps(check(args.base, args.revision, args.controls), indent=2))
