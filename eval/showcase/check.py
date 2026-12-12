"""Acceptance checks for the local edits. These files are development fixtures."""

import hashlib
import json
import subprocess
from pathlib import Path

import cv2
import numpy as np

from framx import media, revision

ROOT = Path(__file__).resolve().parents[2]
WORK = ROOT / ".plans/milestone-2"
OUT = ROOT / "showcase/milestone-2"
RULES = {"version": 1, "preserve": [{"track": "mix"}], "require": [{"op": "duration_under", "seconds": 15}]}

# Allowed edit windows in output frames at 24 fps. The end is exclusive.
CASES = {"Paris-a-l-envers": (348, 72, 102), "Mono-M01": (288, 195, 288), "Framx-Trim": (264, 79, 200)}


def require(ok, why):
    if not ok:
        raise ValueError(why)


def audio(p, count):
    raw = subprocess.check_output(
        [
            media.ffmpeg(),
            "-v",
            "error",
            "-xerror",
            "-i",
            str(p),
            "-map",
            "0:a:0",
            "-ar",
            "48000",
            "-ac",
            "2",
            "-f",
            "f32le",
            "-",
        ]
    )
    samples = np.frombuffer(raw, dtype="<f4").reshape(-1, 2)
    require(
        abs(len(samples) - count * 2000) < 1024 and np.isfinite(samples).all() and np.std(samples) > 0.001,
        f"Missing or invalid audio in {p.name}",
    )
    return hashlib.sha256(raw).hexdigest()


def pictures(p, count):
    cap = cv2.VideoCapture(str(p))
    try:
        require(cap.isOpened() and abs(cap.get(cv2.CAP_PROP_FPS) - 24) < 0.001, f"Bad clock in {p.name}")
        frames = []
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            require(len(frames) < count, f"Long video in {p.name}")
            frames.append(cv2.resize(frame, (192, 96), interpolation=cv2.INTER_AREA))
        require(len(frames) == count, f"Short decode in {p.name}")
        return np.stack(frames)
    finally:
        cap.release()


def check_pair(first, final, case):
    count, start, stop = case
    digest = audio(first, count)
    require(digest == audio(final, count), f"PCM changed in {final.name}")
    old = pictures(first, count)
    new = pictures(final, count)
    # A separate decoder checks timing. H.264 prediction can affect pixels beyond a cut.
    delta = np.abs(old.astype(np.int16) - new)
    peak = delta.max(axis=(1, 2, 3))
    outside = np.r_[peak[:start], peak[stop:]]
    require(outside.max() < 40, f"Strong change outside the edit in {final.name}")
    require(peak[start:stop].max() > 60, f"Missing edit in {final.name}")
    window = dict(op="change_within", track="picture", window_s=[start / 24, stop / 24])
    report = revision.compare(first, final, dict(RULES, require=[*RULES["require"], window]))
    require(report["verification"] == "pass", f"Failed protection for {final.name}")
    hits = report["changes"]
    require(
        hits
        and all(
            h["track"] == "picture"
            and h["kind"] == "replace"
            and start <= h["after_frames"][0] < h["after_frames"][1] <= stop
            for h in hits
        ),
        f"Unexpected localisation for {final.name}",
    )
    return dict(
        frames=count,
        seconds=count / 24,
        allowed_frames=[start, stop],
        outside_peak=int(outside.max()),
        mix_sha256=digest,
        changes=[h["after_frames"] for h in hits],
        verification=report["verification"],
    )


def check_paris():
    court = ROOT / ".plans/paris-after-rain"
    old, new = [json.loads((court / p / "poses.json").read_text()) for p in ("original", "revision")]
    require(
        len(old) == len(new) == 288 and all(a["camera"] == b["camera"] for a, b in zip(old, new)),
        "Camera changed or missing",
    )
    for poses, frame in [(old, 72), (new, 96)]:
        first = next(i for i, p in enumerate(poses) if abs(p["wings"][0][3]) > 1e-7)
        require(first == frame + 1, "Unexpected start of the courtyard fold")
    return dict(camera_samples_matched=len(old), first_motion_after_frames=[72, 96])


def main():
    results = {"courtyard": check_paris()}
    for name, case in CASES.items():
        movie = name + ".mp4"
        results[name] = check_pair(WORK / "first" / movie, OUT / movie, case)
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
