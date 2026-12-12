"""Reproduce the bounded trial in revision-study.md. No model or network calls."""

import argparse
import hashlib
import json
import random
import subprocess
import time
from pathlib import Path
from statistics import median
from unittest.mock import patch

import numpy as np
from framx import media, revision, verify

SHOWCASE = Path(__file__).resolve().parents[1] / "showcase/milestone-2"
CASES = ("Paris-a-l-envers", "Mono-M01", "Framx-Trim", "testsrc2", "testsrc", "smptebars")
MIX = dict(version=1, preserve=[dict(track="mix")])
OVERLAY = dict(MIX, require=[dict(op="change_within", track="picture", window_s=[0.5, 1.5])])
TRIM = dict(
    version=1, preserve=[dict(track="mix", scope="retained")], require=[dict(op="trim_head", seconds=1.25)]
)


def save(p, data):
    p.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def read(p):
    return json.loads(p.read_text())


def digest(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def ff(*args):
    return subprocess.check_output([media.ffmpeg(), "-nostdin", "-v", "error", "-xerror", *args])


def encode(src, dst, action=None, frame=None):
    cut = 30 if action == "mute" else 0
    vf = f"fps=24,scale=384:216,format=yuv420p,trim=start_frame={cut}:end_frame=240,setpts=PTS-STARTPTS"
    af = f"aresample=48000,atrim=start_sample={cut * 2000}:end_sample=480000,asetpts=PTS-STARTPTS"
    if action and not cut:
        vf += ",drawbox=x=20:y=20:w=92:h=30:color=white:t=fill:enable='between(n,12,35)'"
    if frame is not None:
        if action == "flash":
            vf += f",drawbox=color=red:t=fill:enable='eq(n,{frame})'"
        else:
            factor, end = ("0", 0.2) if cut else ("3dB", 1)
            af += f",asetnsamples=n=240:p=0,volume={factor}:enable='gte(t,{frame / 24})*lt(t,{frame / 24 + end})'"
    ff(
        *src,
        "-vf",
        vf,
        "-af",
        af,
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-crf",
        "0",
        "-ac",
        "2",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        str(dst),
    )


def prepare(root):
    root.mkdir(parents=True, exist_ok=True)
    if any(root.iterdir()):
        raise ValueError("Use an empty trial directory")
    rng = random.Random(731)
    rows = []
    for i, name in enumerate(CASES):
        src = (
            ["-i", str(SHOWCASE / (name + ".mp4"))]
            if i < 3
            else [
                "-f",
                "lavfi",
                "-i",
                f"{name}=size=384x216:rate=24:duration=10",
                "-f",
                "lavfi",
                "-i",
                f"anoisesrc=color=brown:r=48000:d=10:seed={100 + i}",
            ]
        )
        base = f"b{i}.mp4"
        encode(src, root / base)
        for action in ["gain", "flash", "mute"]:
            start = rng.randrange(125, 181)
            for faulty in [False, True]:
                rows.append((i, src, base, action, start if faulty else None))
    rng.shuffle(rows)
    tasks, labels = {}, {}
    for k, (i, src, base, action, start) in enumerate(rows):
        key = f"c{k:02d}"
        after = key + ".mp4"
        encode(src, root / after, action, start)
        tasks[key] = dict(before=base, after=after, rules=TRIM if action == "mute" else OVERLAY)
        labels[key] = dict(
            source=i,
            task=action,
            onset=start / 24 if start is not None else None,
            track="picture" if action == "flash" else "mix",
        )
    save(root / "tasks.json", tasks)
    save(root / "truth.json", labels)
    save(root / "manifest.json", {p.name: digest(p) for p in sorted(root.iterdir())})


def validate(root):
    for name, expected in read(root / "manifest.json").items():
        if digest(root / name) != expected:
            raise ValueError("Trial input changed: " + name)


def decode(p):
    pictures = ff("-i", str(p), "-vf", "scale=96:54:flags=area", "-pix_fmt", "gray", "-f", "rawvideo", "-")
    sound = ff("-i", str(p), "-map", "0:a", "-ac", "2", "-ar", "48000", "-f", "f32le", "-")
    return np.frombuffer(pictures, np.uint8).reshape(-1, 96 * 54), np.frombuffer(sound, "<f4").reshape(-1, 2)


def sampled(a, b, trim, *, all_frames=False):
    x, y = a
    u, v = b
    frames = len(u)
    shift = 30 if trim else 0
    if len(x) - shift != frames:
        raise ValueError("Unexpected source clock")
    idx = np.arange(frames) if all_frames else np.arange(6, frames, 12)
    events = []
    for n in idx[np.max(np.abs(x[idx + shift].astype(int) - u[idx]), axis=1) > 32]:
        events.append(["picture", round(n / 24, 4), round((n + 1) / 24, 4)])
    retained = y[shift * 2000 : len(x) * 2000]
    for i in range(0, frames * 2000, 24000):
        stop = min(frames * 2000, i + 24000)
        old, new = [np.mean(z[i:stop] ** 2, axis=0) for z in (retained, v)]
        if np.any((np.maximum(old, new) > 1e-6) & (np.maximum(old, new) > np.minimum(old, new) * 10**0.1)):
            events.append(["mix", i / 48000, stop / 48000])
    bad = [e for e in events if e[0] == "mix" or not (trim or 0.5 <= e[1] < 1.5)]
    return dict(verdict="fail" if bad else "pass", events=events, bad=bad)


def compact(result, ordered=True):
    ids = {c for rule in result["rules"] if rule["state"] == "fail" for c in rule["changes"]}
    queue = revision.review_queue(result)
    if not ordered:
        queue.sort(key=lambda w: w["after_s"][0])
    events = {
        e["id"]: [e["track"], *[round(t, 4) for t in e["after_s"]]] for e in result["changes"] if e["after_s"]
    }
    return dict(
        verdict=result["verification"],
        events=list(events.values()),
        bad=[event for k, event in events.items() if k in ids],
        queue=[w["after_s"] for w in queue],
    )


def assess(root, task):
    a, b = (root / task[k] for k in ("before", "after"))
    rules = task["rules"]
    trim = rules == TRIM
    t = time.monotonic()
    raw = sampled(decode(a), decode(b), trim)
    t1 = time.monotonic()
    full = revision.compare(a, b, rules)
    t2 = time.monotonic()

    def compare():
        return compact(revision.compare(a, b, rules))

    # Re-run the same comparator, disabling exactly one decision at a time.
    mix = revision._mix

    def unfiltered(*args, **kwargs):
        return mix(*args, aac=False)

    with patch.object(revision, "_mix", unfiltered):
        no_aac = compare()
    aligned = compact(full)
    no_align = aligned
    if trim:
        with patch.object(
            revision, "_align", lambda x, y, cancel: (0, 0, min(len(x.picture), len(y.picture)))
        ):
            no_align = compare()
    no_window = full.copy()
    if not trim:
        verify.evaluate(verify.parse(MIX), no_window)
    return dict(
        seconds=full["candidate"]["duration_s"],
        sampled_ms=round((t1 - t) * 1000),
        framx_ms=round((t2 - t1) * 1000),
        arms=dict(
            sampled=raw,
            framx=aligned,
            no_aac=no_aac,
            no_alignment=no_align,
            no_window=compact(no_window),
            chronological=compact(full, False),
        ),
    )


def run(root):
    validate(root)
    tasks = read(root / "tasks.json")
    out = {}
    for key, task in tasks.items():
        out[key] = assess(root, task)
    save(root / "observations.json", out)


def audit_pairs(root, labels):
    """Use decoded twin differences to confirm the generator actually introduced the scheduled fault."""
    tasks = read(root / "tasks.json")
    for key, label in labels.items():
        onset = label["onset"]
        if onset is None:
            continue
        twin = next(k for k, other in labels.items() if other == dict(label, onset=None))
        (old, x), (new, y) = [decode(root / tasks[k]["after"]) for k in (twin, key)]
        if label["track"] == "picture":
            changed = np.flatnonzero(np.any(old != new, axis=1))
            if changed.tolist() != [round(onset * 24)] or not np.array_equal(x, y):
                raise ValueError("Flash control failed: " + key)
        else:
            i = round((onset + 0.04) * 48000)
            j = i + 4800
            db = 10 * np.log10((np.mean(y[i:j] ** 2) + 1e-14) / (np.mean(x[i:j] ** 2) + 1e-14))
            if not np.array_equal(old, new) or not (db < -15 if label["task"] == "mute" else 2 < db < 4):
                raise ValueError(f"Audio control failed: {key}, {db:.2f} dB")


def hit(row, label):
    return row["verdict"] == "fail" and any(
        track == label["track"] and abs(a - label["onset"]) <= 0.5 and 0 < b - a <= 2
        for track, a, b in row["bad"]
    )


def arrival(row, onset, duration):
    elapsed = 0
    for a, b in row["queue"]:
        if a <= onset < b:
            return elapsed + onset - a
        elapsed += b - a
    return duration


def supplement(root):
    """Post-hoc challenge. Only change the visual sampling frequency of the simple baseline."""
    validate(root)
    tasks = read(root / "tasks.json")
    out = {}
    for key, task in tasks.items():
        t = time.monotonic()
        row = sampled(
            decode(root / task["before"]),
            decode(root / task["after"]),
            task["rules"] == TRIM,
            all_frames=True,
        )
        out[key] = dict(wall_ms=round(1000 * (time.monotonic() - t)), **row)
    save(root / "supplement.json", out)


def score(root):
    validate(root)
    labels = read(root / "truth.json")
    observations = read(root / "observations.json")
    if observations.keys() != labels.keys():
        raise ValueError("Missing or extra results")
    audit_pairs(root, labels)
    scores = {}
    extra = read(root / "supplement.json") if (root / "supplement.json").exists() else None
    if extra is not None and extra.keys() != labels.keys():
        raise ValueError("Incomplete supplement")
    for k, trial in observations.items():
        if extra is not None:
            trial["arms"]["all_frames"] = extra[k]
        label = labels[k]
        onset = label["onset"]
        scores[k] = dict(**label, wall_ms=[trial["sampled_ms"], trial["framx_ms"]], arms={})
        for name, arm in trial["arms"].items():
            if arm["verdict"] == "unknown":
                value = "unknown"
            elif onset is None:
                value = "clean" if arm["verdict"] == "pass" else "false_alarm"
            else:
                value = "hit" if hit(arm, label) else "miss"
            scores[k]["arms"][name] = value
        if scores[k]["arms"]["framx"] == "hit":
            scores[k]["arrival_s"] = [
                onset,
                *[arrival(trial["arms"][n], onset, trial["seconds"]) for n in ("chronological", "framx")],
            ]
    save(root / "scores.json", scores)


def report(scores):
    from collections import Counter

    names = next(iter(scores.values()))["arms"]
    totals = {n: dict(Counter(v["arms"][n] for v in scores.values())) for n in names}
    times = [s["arrival_s"] for s in scores.values() if "arrival_s" in s]
    return dict(
        counts=totals,
        observation_ms=[median(v["wall_ms"][i] for v in scores.values()) for i in range(2)],
        matched=len(times),
        median_arrival_s=[round(median(x), 3) for x in zip(*times)],
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("step", choices=["prepare", "run", "supplement", "score", "report"])
    p.add_argument("folder", type=Path)
    args = p.parse_args()
    if args.step == "report":
        print(json.dumps(report(read(args.folder / "scores.json")), indent=2))
    else:
        {"prepare": prepare, "run": run, "supplement": supplement, "score": score}[args.step](args.folder)
