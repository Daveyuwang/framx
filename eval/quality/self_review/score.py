"""Offline scoring. Independently recover the conditions, side assignments and votes from the records."""
import argparse
import json
import math
import random
import statistics
import subprocess
from collections import Counter
from pathlib import Path

from framx import media, revision, self_review

from ..models import CLAUDE, digest, read, save
from ..score import binomial
from . import titles
from .ballots import JUDGE, board, classify
from .films import AUTHOR, CASES, RESULTS
from .run import RECHECK, assignments
from .transfer import order, portraits

STUDY = "517078d5629104aeb3cc89b5751b3766bfa64e8a"
FOLLOW_UP = "20561ac12fa22cb0fb61f4ef120e035a79c60bfc"
TITLES = "ca7091293b23d79def78f0970872eca3a37f6f40"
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


def validate_trials(data, cases, mode):
    require(set(data["authors"]) == set(cases), "First cut missing")
    q = titles.order() if mode == "titles" else order(cases) if mode == "portrait" else assignments()
    require(set(data["trials"]) == {"-".join(row[:3]) for row in q}, "Review queue changed")
    images = {}
    for key, goal, arm, side in q:
        name = "-".join((key, goal, arm))
        r = data["trials"][name]
        first = data["authors"][key]
        if mode in ("portrait", "titles"):
            require(first["asset"] == cases[key]["asset"], "Unexpected transfer input")
        else:
            require(all(first[k] == v for k, v in AUTHOR.items()), "Unexpected author")
        if "movie" not in first:
            require(r["status"] == "missing", "Invalid first cut counted")
            continue
        require(first["movie"] == r["movie"], "Different starting export")
        calls, status = r["calls"], r["status"]
        require(1 <= len(calls) <= (1 if arm == "plain" else 2), "Call count outside protocol")
        require(sum(t.get("seconds", 0) for t in calls) <= 90.5 or status == "timeout", "Inference budget exceeded")
        require(images.setdefault(key, calls[0]["image"]) == calls[0]["image"], "Unequal starting evidence")
        if status == "timeout":
            continue
        if status == "kept":
            require(calls[0]["answer"]["move"] == "keep" and "candidate" not in r, "Unexpected abstention")
        if "candidate" not in r:
            require(status in ("kept", "invalid", "blocked"), "Unexpected missing render")
            continue
        guard = r["guard"]
        expected = self_review.protection(dict(r, picture_guard=guard), r)
        require(bool(expected) == bool(r["blocked"]), "Incorrect local decision")
        if not r["blocked"]:
            require(guard["clock_equal"] and guard["mix_equal"] and (guard["outside_exact"] or
                    guard["outside_min_ssim"] >= .99) and not r["clipped"], "Technical protection failed")
            a, b = guard["window_frames"]
            require(r["changes"] and all(c["track"] == "picture" and (
                    (c["kind"] == "detail_loss" and max(guard.get("swap_min_ssim", 0),
                     guard.get("title_context_min_ssim") or 0) >= .99) or (c["kind"] == "replace"
                    and a <= c["after_frames"][0] < c["after_frames"][1] <= b)) for c in r["changes"]),
                    "Unprotected change")
        if status == "invalid":
            continue
        if r["blocked"]:
            require(status == "blocked" and len(calls) == 1, "Veto ignored")
        elif arm == "focused":
            require(len(calls) == 2 and side == r["candidate_side"], "Missing or mislabeled second look")
            answer = calls[1]["answer"]
            in_change = any(c["kind"] == "replace" and c["after_frames"][0] <= answer["frame"] < c["after_frames"][1]
                            for c in r["changes"])
            accepted = answer["choice"] == side and answer["risk"] is False and in_change
            require(status == ("proposed" if accepted else "declined"), "Wrong recommendation")
        else:
            require(status == "staged", "Invalid plain review")


def score(data, mode="original"):
    single = mode in ("portrait", "titles")
    cases = titles.cases() if mode == "titles" else portraits() if mode == "portrait" else CASES
    goals = ("brief",) if single else GOALS
    validate_trials(data, cases, mode)
    calibration = data["calibration"]
    require(check_ballot(calibration["same"])[0] == "tie" and check_ballot(calibration["reveal"])[0] == "win",
            "Calibration failed")
    votes = {}
    for name, pair in data["ballots"].items():
        key, goal, prefix = name.split("-")
        result = check_ballot(pair, cases[key][goal])
        for trial in pair["keys"]:
            require(trial.startswith(f"{key}-{goal}-") and trial not in votes, "Ballot assigned twice")
            require(data["trials"][trial]["candidate"].startswith(prefix), "Wrong candidate")
            votes[trial] = result
    needed = {k for k, r in data["trials"].items() if r.get("candidate") and r["candidate"] != r["movie"]}
    require(set(votes) == needed, "Unscored candidate")
    output = {}
    required_direct = set()
    for goal in goals:
        arms = {}
        for arm in ARMS:
            if mode == "titles" and arm.startswith("plain"):
                continue
            pairs = {}
            for key in cases:
                name = f"{key}-{goal}-" + ("plain" if arm.startswith("plain") else "focused")
                r = data["trials"][name]
                if r["status"] == "missing":
                    pairs[key] = ("missing", [])
                elif chosen(r, arm) and name in votes:
                    pairs[key] = votes[name]
                else:
                    pairs[key] = ("kept", [])
            arms[arm] = analysis(pairs)
        if mode != "original":
            output[goal] = arms
            continue
        direct = {}
        for key in cases:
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
                direct[key] = check_ballot(data["direct"][name], cases[key][goal])
        require(len(direct) == len(cases), "Dropped pair")
        output[goal] = dict(arms, versus_plain=analysis(direct))
    require(set(data["direct"]) == required_direct, "Mismatched direct comparisons")
    costs = {}
    for goal in (("all",) if single else (*goals, "all")):
        costs[goal] = {}
        for condition in ("plain", "focused", "checked"):
            runs = []
            for key, r in data["trials"].items():
                if (goal != "all" and key.split("-")[1] != goal or r["status"] == "missing"
                        or not key.endswith("focused" if condition == "checked" else condition)):
                    continue
                runs.append((r["calls"], r["seconds"]) if condition == "checked" else
                            (r["calls"][:1], r.get("first_seconds", r["seconds"])))
            if runs:
                costs[goal][condition] = summarize(runs)
    if not single:
        costs["authors"] = summarize([([r["stats"]], r["stats"]["seconds"]) for r in data["authors"].values()])
    groups = ("ballots",) if single else ("ballots", "direct", "calibration")
    costs["ballots"] = summarize([([v], v["seconds"]) for group in groups
                                  for pair in data[group].values() if isinstance(pair, dict) for v in pair["votes"]])
    if mode != "replay":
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


def collect(root, ref=STUDY):
    def folder(k):
        return {p.stem: read(p) for p in sorted((root / k).glob("*.json"))}
    data = {k: folder(k) for k in ("authors", "trials", "ballots", "direct")}
    data.update(calibration=read(root / "calibration.json"),
                freeze=read(root / ("freeze.json" if ref == STUDY else "inputs.json")), revision=ref)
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
            require(all(r["guard"][k] == v for k, v in result["picture_guard"].items())
                    and result["changes"] == r["changes"], "Guard mismatch")
            require(all(result["base"][k] == result["candidate"][k] for k in ("width", "height", "fps", "frames")),
                    "Delivery changed")
    for name, pair in data["direct"].items():
        verify_pictures(pair, *(images[data["trials"][f"{name}-{arm}"]["candidate"]] for arm in ("plain", "focused")))
    names = sorted(data["ballots"])
    random.Random(9012).shuffle(names)
    rng = random.Random(9013)
    for name in names:
        require(data["ballots"][name]["reversed"][0] == bool(rng.randrange(2)), "Wrong ballot order")
    return data


def collect_replay(root, original):
    """Retain only the new evidence. Do not publish mixed live and replay clocks as latency."""
    changes = {}
    for name, trial in original["trials"].items():
        new = read(root / "replay" / f"{name}.json")
        first, *second = new["calls"]
        require(first.pop("replay") and first == trial["calls"][0], "New first response")
        for key in ("movie", "candidate", "changes", "alignment", "clipped", "verification"):
            require(trial.get(key) == new.get(key), f"Changed {key} in replay")
        same = trial.get("guard", {})
        require(all(new["guard"][k] == v for k, v in same.items()), "Changed measurement")
        row = {k: new[k] for k in ("guard", "status", "blocked") if new.get(k) != trial.get(k)}
        if second and second[0].pop("replay", False):
            require(second == trial["calls"][1:], "Different second response")
        elif second:
            row.update(second=second[0], candidate_side=new["candidate_side"])
        else:
            require(len(trial["calls"]) == 1, "Dropped second response")
        if row:
            changes[name] = row
    return dict(revision=FOLLOW_UP, first_calls=len(original["trials"]),
                candidate_hashes=sum("candidate" in r for r in original["trials"].values()), changes=changes)


def replay_score(original, updates):
    data = dict(original, trials=original["trials"].copy(), direct={})
    fresh = []
    for key, diff in updates["changes"].items():
        require(set(diff) <= {"status", "guard", "blocked", "second", "candidate_side"}, "Unexpected replay change")
        r = dict(data["trials"][key], **diff)
        if second := r.pop("second", None):
            require(tuple(key.split("-")) in RECHECK, "Unplanned call")
            r["calls"] = [r["calls"][0], second]
            fresh.append(([second], second["seconds"]))
        data["trials"][key] = r
    return dict(score(data, "replay"), new_calls=summarize(fresh))


def recount(study=None, portrait=None, template=None):
    require(all((study, portrait, template)) or not any((study, portrait, template)), "Supply all three directories")
    original = collect(study) if study else read(RESULTS / "records.json")
    result = score(original)
    data = collect(portrait, FOLLOW_UP) if study else read(RESULTS / "portrait.json")
    cards = collect(template, TITLES) if study else read(RESULTS / "titles.json")
    changes = collect_replay(study, original) if study else read(RESULTS / "replay.json")
    extra = dict(replay=replay_score(original, changes), portrait=score(data, "portrait"), titles=score(cards, "titles"))
    for filename, value in [("records", original), ("summary", result), ("portrait", data),
                            ("titles", cards), ("replay", changes), ("additional", extra)]:
        path = RESULTS / f"{filename}.json"
        if study:
            save(path, value)
        else:
            require(value == read(path), f"{filename} mismatch")
    return dict(original=result, **extra)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--collect", type=Path)
    p.add_argument("--portrait", type=Path)
    p.add_argument("--titles", type=Path)
    args = p.parse_args()
    print(json.dumps(recount(args.collect, args.portrait, args.titles), indent=2))
