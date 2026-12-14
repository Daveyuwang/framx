"""Offline scoring. Independently recover the conditions, side assignments and votes from the records."""
import argparse
import json
import math
import random
import statistics
import subprocess
from collections import Counter
from pathlib import Path

from framx import media, revision

from ..models import CLAUDE, digest, read, save
from ..score import binomial
from .ballots import JUDGE, board, classify
from .films import AUTHOR, CASES, RESULTS
from .run import assignments

STUDY = "517078d5629104aeb3cc89b5751b3766bfa64e8a"
ARMS = ("plain_raw", "plain_local", "focused_raw", "focused_local", "checked")
GOALS = ("brief", "note")
OUTCOMES = ("win", "loss", "tie", "unresolved", "kept", "same", "missing")


def require(value, message):
    if not value:
        raise ValueError(message)


def usage(record):
    """Codex input includes cache hits. Claude lists three disjoint categories."""
    v = record["usage"]
    inputs = v["input_tokens"] + v.get("cache_creation_input_tokens", 0) + v.get("cache_read_input_tokens", 0)
    return {"input": inputs, "cached": v.get("cache_read_input_tokens", v.get("cached_input_tokens", 0)),
            "output": v["output_tokens"], "tokens": inputs + v["output_tokens"]}


def summarize(runs):
    # Each observation is a film review. Include declined and vetoed attempts.
    rows = []
    for calls, elapsed in runs:
        counts = Counter()
        for c in calls:
            if "usage" in c:
                counts.update(usage(c))
        rows.append(dict(counts, calls=len(calls), seconds=elapsed, unknown=sum("usage" not in c for c in calls)))
    fields = ("calls", "seconds", "input", "cached", "output", "tokens", "unknown")
    out = {"n": len(rows)}
    if rows:
        for f in fields:
            values = sorted(r.get(f, 0) for r in rows)
            out[f] = dict(median=round(statistics.median(values), 3), total=round(sum(values), 3),
                          p95=values[math.ceil(.95 * len(values))-1], maximum=max(values))
    return out


def check_ballot(pair, goal=None):
    votes, order = pair["votes"], pair["reversed"]
    require(order in ([True, False], [False, True]) and len(votes) == 2, "Missing reverse order")
    require(votes[0]["image_sha256"] == votes[1]["image_sha256"][::-1], "Mismatched review pictures")
    for v in votes:
        require(v["model"] == CLAUDE and v["effort"] == "high" and not v.get("tools"), "Unexpected judge")
        require(v.get("served") == [CLAUDE], "Unknown judge identity")
        require(not goal or digest(JUDGE + goal) == v["prompt_sha256"], "Ballot goal changed")
    label, decisions = classify(votes, order)
    require(label == pair["outcome"] and decisions == pair["decisions"], "Invalid decision")
    return label, decisions


def opposite(pair):
    flip = {"win": "loss", "loss": "win"}
    return flip.get(pair[0], pair[0]), [flip.get(d, d) for d in pair[1]]


def chosen(trial, arm):
    if arm == "checked":
        return trial["status"] == "proposed"
    if arm.endswith("_local"):
        return trial["status"] in ("staged", "proposed", "declined")
    return "candidate" in trial


def analysis(pairs):
    cnt = Counter(x for x, _ in pairs.values())
    require(set(cnt) <= set(OUTCOMES), "Unexpected outcome")
    return {**{k: cnt[k] for k in OUTCOMES}, "any_adverse": sum("loss" in v for _, v in pairs.values()),
            "test": binomial(cnt["win"], cnt["loss"]), "cases": {k: v[0] for k, v in pairs.items()}}


def validate_trials(data):
    require(set(data["authors"]) == set(CASES), "First cut missing")
    q = assignments()
    require(set(data["trials"]) == {"-".join(row[:3]) for row in q}, "Review queue changed")
    images = {}
    for key, goal, arm, side in q:
        name = "-".join((key, goal, arm))
        r = data["trials"][name]
        first = data["authors"][key]
        require(all(first[k] == v for k, v in AUTHOR.items()), "Unexpected author")
        if "movie" not in first:
            require(r["status"] == "missing", "Invalid first cut counted")
            continue
        require(first["movie"] == r["movie"], "Different starting export")
        calls, status = r["calls"], r["status"]
        require(1 <= len(calls) <= (1 if arm == "plain" else 2), "Call count outside protocol")
        require(images.setdefault(key, calls[0]["image"]) == calls[0]["image"], "Unequal starting evidence")
        if status == "timeout":
            continue
        if status == "kept":
            require(calls[0]["answer"]["move"] == "keep" and "candidate" not in r, "Unexpected abstention")
        if "candidate" not in r:
            require(status in ("kept", "invalid", "blocked"), "Unexpected missing render")
            continue
        guard = r["guard"]
        if not r["blocked"]:
            require(guard["clock_equal"] and guard["mix_equal"] and (guard["outside_exact"] or
                    guard["outside_min_ssim"] >= .99) and not r["clipped"], "Technical protection failed")
            a, b = guard["window_frames"]
            require(r["changes"] and all(c["track"] == "picture" and c["kind"] == "replace"
                    and a <= c["after_frames"][0] < c["after_frames"][1] <= b for c in r["changes"]),
                    "Unprotected change")
        if status == "invalid":
            continue
        if r["blocked"]:
            require(status == "blocked" and len(calls) == 1, "Veto ignored")
        elif arm == "focused":
            require(len(calls) == 2 and side == r["candidate_side"], "Missing or mislabeled second look")
            answer = calls[1]["answer"]
            in_change = any(c["after_frames"][0] <= answer["frame"] < c["after_frames"][1] for c in r["changes"])
            accepted = answer["choice"] == side and answer["risk"] is False and in_change
            require(status == ("proposed" if accepted else "declined"), "Wrong recommendation")
        else:
            require(status == "staged", "Invalid plain review")


def score(data):
    validate_trials(data)
    calibration = data["calibration"]
    require(check_ballot(calibration["same"])[0] == "tie" and check_ballot(calibration["reveal"])[0] == "win",
            "Calibration failed")
    votes = {}
    for name, pair in data["ballots"].items():
        key, goal, prefix = name.split("-")
        result = check_ballot(pair, CASES[key][goal])
        for trial in pair["keys"]:
            require(trial.startswith(f"{key}-{goal}-") and trial not in votes, "Ballot assigned twice")
            require(data["trials"][trial]["candidate"].startswith(prefix), "Wrong candidate")
            votes[trial] = result
    needed = {k for k, r in data["trials"].items() if r.get("candidate") and r["candidate"] != r["movie"]}
    require(set(votes) == needed, "Unscored candidate")
    output = {}
    required_direct = set()
    for goal in GOALS:
        arms = {}
        for arm in ARMS:
            pairs = {}
            for key in CASES:
                name = f"{key}-{goal}-" + ("plain" if arm.startswith("plain") else "focused")
                r = data["trials"][name]
                if r["status"] == "missing":
                    pairs[key] = ("missing", [])
                elif chosen(r, arm) and name in votes:
                    pairs[key] = votes[name]
                else:
                    pairs[key] = ("kept", [])
            arms[arm] = analysis(pairs)
        direct = {}
        for key in CASES:
            name = f"{key}-{goal}"
            p, f = [data["trials"][f"{name}-{arm}"] for arm in ("plain", "focused")]
            old = p.get("movie")
            a = p["candidate"] if chosen(p, "plain_local") else old
            b = f["candidate"] if chosen(f, "checked") else old
            if not old:
                direct[key] = ("missing", [])
            elif a == b:
                direct[key] = ("same", [])
            elif a == old:
                direct[key] = votes[f"{name}-focused"]
            elif b == old:
                direct[key] = opposite(votes[f"{name}-plain"])
            else:
                required_direct.add(name)
                direct[key] = check_ballot(data["direct"][name], CASES[key][goal])
        require(len(direct) == len(CASES), "Dropped pair")
        output[goal] = dict(arms, versus_plain=analysis(direct))
    require(set(data["direct"]) == required_direct, "Mismatched direct comparisons")
    costs = {}
    for goal in (*GOALS, "all"):
        costs[goal] = {}
        for mode in ("plain", "focused", "checked"):
            runs = []
            for key, r in data["trials"].items():
                if (goal != "all" and key.split("-")[1] != goal or r["status"] == "missing"
                        or not key.endswith("focused" if mode == "checked" else mode)):
                    continue
                runs.append((r["calls"], r["seconds"]) if mode == "checked" else
                            (r["calls"][:1], r.get("first_seconds", r["seconds"])))
            costs[goal][mode] = summarize(runs)
    costs["authors"] = summarize([([r["stats"]], r["stats"]["seconds"]) for r in data["authors"].values()])
    costs["ballots"] = summarize([([v], v["seconds"]) for group in ("ballots", "direct", "calibration")
                                  for pair in data[group].values() if isinstance(pair, dict) for v in pair["votes"]])
    output["cost"] = costs
    checked = [r for r in data["trials"].values() if r["status"] == "proposed"]
    output["delivery"] = dict(proposed=len(checked), clock=sum(r["guard"]["clock_equal"] for r in checked),
                              mix=sum(r["guard"]["mix_equal"] for r in checked),
                              exact_outside=sum(r["guard"]["outside_exact"] for r in checked),
                              unchanged_packets=sum(r["packets"] for r in checked))
    output["status"] = {arm: dict(Counter(t["status"] for k, t in data["trials"].items() if k.endswith(arm)))
                        for arm in ("plain", "focused")}
    return output


def sound_hash(path):
    return subprocess.check_output([media.ffmpeg(), "-v", "error", "-xerror", "-nostdin", "-i", str(path),
                                    "-map", "0:a:0", "-c:a", "copy", "-f", "hash", "-hash", "sha256", "-"])


def collect(root):
    def folder(k):
        return {p.stem: read(p) for p in sorted((root / k).glob("*.json"))}
    data = {k: folder(k) for k in ("authors", "trials", "ballots", "direct")}
    data.update(calibration=read(root / "calibration.json"), freeze=read(root / "freeze.json"), revision=STUDY)
    images = {}

    def picture(clip, sha):
        if sha not in images:
            require(digest(clip.read_bytes()) == sha, "Changed export")
            images[sha] = digest(board(clip))
        return images[sha]

    def verify_pictures(pair, a, b):
        for flip, vote in zip(pair["reversed"], pair["votes"], strict=True):
            require(vote["image_sha256"] == ([b, a] if flip else [a, b]), "Incorrect presentation")

    for name, r in data["trials"].items():
        if "candidate" not in r:
            continue
        old = root / "cuts" / (name.split("-")[0] + ".mp4")
        new = root / "candidates" / f"{name}.mp4"
        a, b = picture(old, r["movie"]), picture(new, r["candidate"])
        for pair in data["ballots"].values():
            if name in pair["keys"]:
                verify_pictures(pair, a, b)
        r["packets"] = sound_hash(old) == sound_hash(new)
        if r["status"] == "proposed":
            result = revision.compare(old, new, picture_window=r["guard"]["window_frames"])
            require(result["picture_guard"] == r["guard"] and result["changes"] == r["changes"], "Guard mismatch")
            require(all(result["base"][k] == result["candidate"][k] for k in ("width", "height", "fps", "frames")),
                    "Delivery changed")
    for name, pair in data["direct"].items():
        verify_pictures(pair, *(images[data["trials"][f"{name}-{arm}"]["candidate"]] for arm in ("plain", "focused")))
    order = sorted(data["ballots"])
    random.Random(9012).shuffle(order)
    rng = random.Random(9013)
    for name in order:
        require(data["ballots"][name]["reversed"][0] == bool(rng.randrange(2)), "Wrong ballot order")
    return data


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--collect", type=Path)
    args = p.parse_args()
    evidence = collect(args.collect) if args.collect else read(RESULTS / "records.json")
    result = score(evidence)
    if args.collect:
        save(RESULTS / "records.json", evidence)
        save(RESULTS / "summary.json", result)
    else:
        require(result == read(RESULTS / "summary.json"), "Summary mismatch")
    print(json.dumps(result, indent=2))
