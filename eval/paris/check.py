"""Check Paris sources, poses and both decoded deliveries without an agent or a judge."""

import argparse
import copy
import filecmp
import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

import cv2
import numpy as np

from framx import media, revision


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def motion(original, revised):
    require(len(original) == len(revised) == 288, "Missing pose samples")
    for i, (old, new) in enumerate(zip(original, revised)):
        require(old["camera"] == new["camera"], f"Camera changed at {i}")
        for sample, start in ((old, 72), (new, 96)):
            t = np.clip((i - start) / (216 - start), 0, 1)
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


def check_source(base, candidate):
    changed = []
    for i in range(288):
        name = f"street-{i:04d}.png"
        if not filecmp.cmp(base / name, candidate / name, shallow=False):
            require(72 <= i < 216, f"Changed protected frame {i}")
            changed.append(i)
    require(len(changed) >= 100, "Missing retiming")
    require(
        filecmp.cmp(base / "courtyard.wav", candidate / "courtyard.wav", shallow=False),
        "Changed source sound",
    )
    return len(changed)


def grid(folder):
    # Independent decoder and resampler. Check every delivered frame against its intended source.
    frames = []
    for i in range(288):
        im = cv2.imread(str(folder / f"street-{i:04d}.png"))
        require(im is not None and im.shape == (1080, 1920, 3), f"Source dimensions at {i}")
        frames.append(cv2.resize(im, (160, 90), interpolation=cv2.INTER_AREA))
    return np.array(frames)


def delivery(movie, expected, audio=None):
    info = media.probe(movie)
    require(
        (info["width"], info["height"]) == (1920, 1080) and "stereo 48 kHz" in info["format"],
        "Incorrect streams",
    )
    capture = cv2.VideoCapture(str(movie))
    try:
        require(capture.get(cv2.CAP_PROP_FPS) == 24, "Wrong cadence")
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
    require(len(pcm) == 12 * 48000 * 2 * 4, "Wrong sample count")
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
    old, new = [json.loads((p / "poses.json").read_text()) for p in (base, cut)]
    motion(old, new)
    count = check_source(base / "material", cut / "material")
    a, b = [p / "courtyard.mp4" for p in (base, cut)]
    audio, err1 = delivery(a, grid(base / "material"))
    target = grid(cut / "material")
    _, err2 = delivery(b, target, audio)
    result = revision.compare(a, b, {"version": 1, "preserve": [{"track": "mix"}]})
    require(
        result["verification"] == "pass" and result["alignment"][0]["before_s"] == [0, 12], "Unaligned sound"
    )
    require(any(row["track"] == "picture" for row in result["changes"]), "No visible edit")
    report = dict(
        frames=288,
        seconds=12,
        source_frames_changed=count,
        protected_frames_identical=144,
        camera_samples_identical=288,
        decoded_stereo_samples_per_channel=len(audio) // 8,
        peak_frame_mean_error=[err1, err2],
        decoded_picture_windows_s=result["review"]["after_s"],
    )
    if controls:
        altered = copy.deepcopy(new)
        altered[144]["camera"][0] += 0.1
        caught = [
            reject("camera drift", "Camera changed at 144", lambda: motion(old, altered)),
            reject("old timing", "Fold timing", lambda: motion(old, old)),
            reject("old movie under new metadata", "Picture mismatch", lambda: delivery(a, target, audio)),
        ]
        with TemporaryDirectory() as temp:
            bad = Path(temp) / "bad.mp4"
            for name, reason, opts in [
                (
                    "250 ms delay",
                    "Changed decoded mix",
                    ["-c:v", "copy", "-af", "adelay=250:all=1,atrim=duration=12", "-c:a", "aac"],
                ),
                (
                    "flash after hold",
                    "Picture mismatch at 240",
                    [
                        "-vf",
                        "drawbox=color=white:t=fill:enable='eq(n,240)'",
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
                caught.append(reject(name, reason, lambda: delivery(bad, target, audio)))
        report["rejected"] = caught
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", type=Path)
    parser.add_argument("revision", type=Path)
    parser.add_argument("--controls", action="store_true")
    args = parser.parse_args()
    print(json.dumps(check(args.base, args.revision, args.controls), indent=2))
