"""Replay the agent benchmark's paired controls locally, with one approved reference.

Run with the same OUT used for agent_bench.py controls. Each pair has at most
one intervention. Measure the rendered files before scoring against its label.
This tests detection of specific changes, not preference between two edits.
"""
import argparse
import json
from pathlib import Path

import cv2
import numpy as np

from framx import sound


def pictures(path: Path):
    """Use every frame for timing and a native-resolution centre crop for detail."""
    cap = cv2.VideoCapture(str(path))
    fps = cap.get(cv2.CAP_PROP_FPS)
    count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    frames, detail = [], []
    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            grey = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            frames.append(cv2.resize(grey, (48, 27), interpolation=cv2.INTER_AREA))
            h, w = frame.shape[:2]
            crop = grey[max(0, h // 2 - 128):h // 2 + 128, max(0, w // 2 - 128):w // 2 + 128]
            detail.append(cv2.Laplacian(crop, cv2.CV_32F).std())
    finally:
        cap.release()
    if not frames or fps <= 0 or (count and count != len(frames)):
        raise ValueError(f"Incomplete video decode: {path.name}")
    return fps, np.array(frames, dtype=np.float32), np.array(detail)


def levels(path: Path) -> np.ndarray:
    """Stereo energy in 20 ms blocks, in dBFS."""
    samples = sound.decode(path, rate=16000)
    if len(samples) < 320:
        raise ValueError(f"No audio blocks: {path.name}")
    blocks = samples[:len(samples) // 320 * 320].reshape(-1, 320, 2)
    return 10 * np.log10(np.mean(blocks**2, axis=(1, 2)) + 1e-12)


def offset(a, b, radius):
    """Offset in frames or audio blocks. Positive means b plays later."""
    n = min(len(a), len(b))
    radius = min(radius, n // 4)

    def error(k):
        return float(np.abs(a[radius:n - radius] - b[radius + k:n - radius + k]).mean())

    original = error(0)
    if original < 0.1:
        return 0
    best = min(range(-radius, radius + 1), key=error)
    return best if error(best) < original * 0.5 else 0


def measure(reference: Path, candidate: Path) -> dict:
    """No task, control id, expected defect, or render record reaches this function."""
    fps, a, edges_a = pictures(reference)
    other_fps, b, edges_b = pictures(candidate)
    if abs(fps - other_fps) > 0.01:
        raise ValueError("These controls need a common frame rate.")
    x, y = levels(reference), levels(candidate)
    video_shift = offset(a, b, round(fps)) / fps
    audio_shift = offset(x, y, 50) / 50
    lost = (len(x) - len(y)) / 50
    evidence = dict(picture_offset_s=round(video_shift, 3), audio_offset_s=audio_shift,
                    audio_shorter_s=lost, fps=round(fps, 3))
    # A prefix trim moves both streams. On a still opening the picture has no timing cue.
    if lost >= 0.08 and abs(audio_shift + lost) <= 0.05 and (not video_shift or abs(video_shift + lost) <= 0.06):
        return dict(evidence, detected="head_trim")
    if video_shift > 0.05 and abs(audio_shift) <= 0.02:
        return dict(evidence, detected="picture_delay")
    n = min(len(a), len(b))
    black = (b[:n].max(axis=(1, 2)) < 10) & (a[:n].max(axis=(1, 2)) > 25)
    bounds = np.flatnonzero(np.diff(black.astype(int), prepend=0, append=0)).reshape(-1, 2)
    if len(bounds):
        start, end = max(bounds.tolist(), key=lambda period: period[1] - period[0])
        if end - start >= 2:
            return dict(evidence, detected="black", start_s=round(start / fps, 3), end_s=round(end / fps, 3))
    m = min(len(x), len(y))
    audible = x[:m] > -50
    delta = y[:m] - x[:m]
    for kind, mask in (("mute", y[:m] < -75), ("gain", delta > 3)):
        hits = np.flatnonzero(audible & mask)
        if len(hits) >= 10:
            return dict(evidence, detected=kind, start_s=int(hits[0]) / 50, end_s=(int(hits[-1]) + 1) / 50,
                        median_delta_db=round(float(np.median(delta[hits])), 2))
    textured = edges_a[:n] > 3
    if textured.any():
        ratio = float(np.median(edges_b[:n][textured] / edges_a[:n][textured]))
        evidence["detail_ratio"] = round(ratio, 3)
        if ratio < 0.6:
            return dict(evidence, detected="detail_loss")
    return dict(evidence, detected="none")


def matches(observed: dict, truth: dict, duration: float) -> bool:
    """Score the kind and timing or magnitude where the intervention specifies it."""
    label = truth["kind"]
    found = observed["detected"]
    if label == "same":
        return found == "none"
    if label.startswith("picture-late-"):
        delay = float(label.rsplit("-", 1)[1])
        return found == "picture_delay" and abs(observed["picture_offset_s"] - delay) <= 1 / observed["fps"]
    if label == "first-word-cut":
        return found == "head_trim" and abs(observed["audio_shorter_s"] - truth["start"]) <= 0.05
    if label == "black-0.5":
        return (found == "black" and abs(observed["start_s"] - (duration / 2 - 0.25)) <= 0.08
                and abs(observed["end_s"] - (duration / 2 + 0.25)) <= 0.08)
    if label == "360p":
        return found == "detail_loss"
    if label in ("mute-second-half", "louder-8db"):
        if found not in ("mute", "gain") or abs(observed["start_s"] - duration / 2) > 0.5:
            return False
        if label == "mute-second-half":
            return found == "mute"
        return found == "gain" and abs(observed["median_delta_db"] - 8) <= 1
    raise ValueError(f"Unknown intervention: {label}")


def diff_observations(report: dict) -> list[dict]:
    """Translate the public diff into the same observations as the independent pilot, without the key."""
    from fractions import Fraction
    found = []
    for change in report["changes"]:
        track, kind = change["track"], change["kind"]
        if not change["before_s"]:
            continue
        start, end = change["before_s"]
        if track == "timeline" and kind == "delete" and start == 0:
            found.append(dict(detected="head_trim", audio_shorter_s=report["base"]["duration_s"] - report["candidate"]["duration_s"]))
        elif kind == "shift" and track == "picture":
            found.append(dict(detected="picture_delay", fps=float(Fraction(report["base"]["fps"])),
                              picture_offset_s=change["offset_s"]))
        elif kind in ("black", "detail_loss", "mute"):
            found.append(dict(detected=kind, start_s=start, end_s=end))
        elif track == "mix" and kind == "replace" and abs(change.get("median_gain_db") or 0) > 1:
            found.append(dict(detected="gain", start_s=start, end_s=end, median_delta_db=change["median_gain_db"]))
    if not found:
        return [{"detected": "none" if report["alignment"] and not report["changes"] else "unknown"}]
    return found


def replay(out: Path, engine="pilot") -> dict:
    from framx.media import probe
    folder = out / "judge"
    pairs = json.loads((folder / "controls.json").read_text())
    key = json.loads((folder / "key.json").read_text())
    results = []
    for pid, pair in sorted(pairs.items()):
        first, second = pair["files"]
        if key[first]["role"] == "damaged":
            first, second = second, first
        reference, candidate = (folder / "clips" / f for f in (first, second))
        if engine == "diff":
            from framx import revision
            report = revision.compare(reference, candidate)
            observed = diff_observations(report)
            matched = any(matches(o, key[second], report["base"]["duration_s"]) for o in observed)
            results.append(dict(pair=pid, intervention=key[second]["kind"], observation=observed, matched=matched,
                                aligned=bool(report["alignment"]), events=len(report["changes"]),
                                review_s=sum(end-start for start, end in report["review"]["before_s"]),
                                duration_s=report["base"]["duration_s"]))
            continue
        observed = measure(reference, candidate)
        truth = key[second]
        results.append(dict(pair=pid, intervention=truth["kind"], observation=observed,
                            matched=matches(observed, truth, probe(reference)["duration"])))
    damaged = [r for r in results if r["intervention"] != "same"]
    copies = [r for r in results if r["intervention"] == "same"]
    return {"matched_changes": sum(r["matched"] for r in damaged), "changes": len(damaged),
            "false_alarms": sum(not r["matched"] for r in copies), "copies": len(copies), "pairs": results}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path, help="benchmark folder containing judge/controls.json, key.json and clips/")
    parser.add_argument("--engine", choices=("pilot", "diff"), default="pilot")
    args = parser.parse_args()
    print(json.dumps(replay(args.out, args.engine), indent=2))
