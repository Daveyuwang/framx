"""Recount the frozen film pairs, including abstentions, and check the review and delivery records."""
import argparse
import json
from collections import Counter
from pathlib import Path

from framx import self_review
from ..models import digest, read, save
from ..self_review.score import analysis, check_ballot, require, summarize
from .ballots import contrasts, outcomes
from .films import AUTHOR, HERE, SPLITS, assignment
from .run import BASE, CAMERA, PREVIEW, RIDGE_BASE, V092, budget, methods, order, queue

RESULTS = HERE.parents[1] / "results" / "0.9.2"


def validate(records, cases):
    authors, trials, inputs = (records[k] for k in ("authors", "trials", "inputs"))
    split = inputs["split"]
    base = RIDGE_BASE if split in V092 else BASE
    require(inputs["base"] == base and inputs["author"] == AUTHOR, "Unexpected comparator")
    require(split in SPLITS and cases == read(HERE / f"{split}.json"), "Unexpected sample")
    files = ["sources.json", "protocol.md", split + ".json"]
    if split in ("canyon", *V092):
        source = "camera" if split in CAMERA else split
        files.extend([split + ".md", source + "-sources.json"])
    for filename in files:
        archived = inputs["files"]
        expected = archived.get(f"original_brief/{filename}", archived.get(filename))
        require(expected == digest((HERE / filename).read_bytes()), "Changed study inputs")
    require(set(authors) == set(cases) and set(trials) == {f"{k}-{a}" for k, a in queue(cases, split)}, "Missing trial")
    calibration = records["calibration"]
    require(check_ballot(calibration["same"])[0] == "tie" and check_ballot(calibration["reveal"])[0] == "win",
            "Failed calibration")
    for key, case in cases.items():
        author = authors[key]
        require(digest(case["brief"]) == author["brief"], "Different brief")
        if case["kind"] != "default":
            prompt, schema = assignment(case)
            require(author["prompt"] == digest(prompt) and author["schema"] == schema
                    and all(author[k] == v for k, v in AUTHOR.items()), "Unexpected author")
            if author.get("timeouts"):
                require(not any(k in author for k in ("movie", "answer", "stats")) and
                        all(t == 90 for t in author["timeouts"]), "Invalid author timeout")
        else:
            require("answer" not in author and "stats" not in author, "Altered default")
        if not author.get("movie"):
            require(all(trials[f"{key}-{arm}"] == {"status": "missing"} for arm in methods(split)),
                    "Missing original was counted")
            continue
        for arm in methods(split):
            r = trials[f"{key}-{arm}"]
            require((r["brief"], r["movie"]) == (author["brief"], author["movie"]), "Different starting edit")
            if split != "dev":
                require(r.get("native_base"), "No version-specific render record")
                if "candidate" in r:
                    require(r["reused"] == "mix", "Unbalanced encoder cache")
            validate_trial(key, arm, r, trials)
            if split in ("canyon", "ridge") and arm in PREVIEW:
                if split == "canyon":
                    require(not any("reused_from" in call for call in r["calls"]), "Unexpected shared review")
                if r["status"] == "proposed" and r["options"][0]["target"] == "t1":
                    require((r["guard"].get("title_context_min_ssim") or 0) >= self_review.MIN_SSIM,
                            "Missing native title check")
        if "checked" in methods(split) and trials[key + "-plain"]["calls"] and trials[key + "-checked"]["calls"]:
            require(trials[key + "-plain"]["calls"][0]["image"] == trials[key + "-checked"]["calls"][0]["image"],
                    "Baseline input changed")


def validate_trial(key, arm, r, trials):
    calls, status = r["calls"], r["status"]
    require(status in ("kept", "declined", "proposed", "blocked", "timeout", "invalid"), "Unknown decision")
    limit = 2 if arm == "checked" else 0 if arm == "local" else 1
    require(len(calls) <= limit and (arm in PREVIEW or calls), "Unexpected review count")
    for c in calls:
        if peer := c.get("reused_from"):
            other = "previous" if key + "-previous" in trials else "generic"
            require(arm in (other, "brief") and peer == key + ("-brief" if arm == other else "-" + other)
                    and {k: v for k, v in c.items() if k != "reused_from"} == trials[peer]["calls"][0],
                    "Incorrectly shared call")
    elapsed = r["measured"] + sum(c["seconds"] for c in calls if "reused_from" in c or c.get("resumed"))
    require(abs(elapsed - r["seconds"]) <= .002 and r["seconds"] >= sum(c["seconds"] for c in calls) - .01,
            "Review time mismatch")
    if status in ("timeout", "invalid"):
        require("error" in r, "Failure omitted")
        return
    if arm in PREVIEW:
        if not r.get("options"):
            require(not calls and "candidate" not in r and status == "kept", "Unexpected bypass")
            return
        require(1 <= len(r["options"]) == len(r["evidence"]) <= 2, "Unexpected previews")
        if arm != "local":
            require(len(calls) == 1, "Missing vote")
            vote = calls[0]["answer"]
            labels = "ABC"[:len(r["options"]) + 1]
            choice = vote["choice"]
            slot = order(key, len(labels))[labels.index(choice)] if choice in labels else 0
            picked = slot and vote["risk"] is False and vote["frame"] in r["evidence"][slot-1]
            if not picked:
                require(status == "declined" and "candidate" not in r, "Invalid preview accepted")
                return
        require(status in ("proposed", "blocked"), "Unaccounted selection")
    elif calls[0]["answer"]["move"] == "keep":
        require(status == "kept" and "candidate" not in r and len(calls) == 1, "Wrong abstention")
        return
    if status == "blocked":
        require(bool(r["error"]), "Missing delivery veto")
        return
    require("candidate" in r and not self_review.protection(dict(r, picture_guard=r["guard"]), r),
            "Unsafe export")
    changed = [c["after_frames"] for c in r["changes"] if c["kind"] == "replace"]
    if arm == "checked":
        side = "AB"[order(key, 2).index(1)]
        require(side == r["candidate_side"] and len(calls) == 2, "Missing second vote")
        vote = calls[1]["answer"]
        picked = vote["choice"] == side and vote["risk"] is False and any(a <= vote["frame"] < b for a, b in changed)
        require(status == ("proposed" if picked else "declined"), "Wrong second decision")
    else:
        require(status == "proposed", "Unexpected decision")
        if arm in PREVIEW:
            frame = r["options"][0]["frame"] if arm == "local" else calls[0]["answer"]["frame"]
            require(any(a <= frame < b for a, b in changed), "Unverified evidence")


def costs(rows):
    result = summarize(rows)
    for name in ("seconds", "tokens", "calls"):
        if result["n"]:
            result[name]["mean"] = round(result[name]["total"] / result["n"], 3)
    return result


def group(pairs):
    stats = analysis(pairs)
    stats["adverse_votes"] = sum(votes.count("loss") for _, votes in pairs.values())
    stats["n"] = len(pairs)
    # Under an independent binomial sampling model, a zero count still permits nonzero risk.
    seen = len(pairs) - stats["missing"]
    changed = seen - stats["kept"] - stats["same"]
    if not stats["loss"] and seen:
        stats["loss_upper_95"] = round(1 - .05 ** (1 / seen), 5)
        if changed:
            stats["loss_upper_95_changed"] = round(1 - .05 ** (1 / changed), 5)
    return stats


def camera_decision(comparisons, timing, status, checks, delivery):
    first, prior = (comparisons["brief_vs_" + k] for k in ("original", "previous"))
    current, baseline = (timing[k]["all"] for k in ("brief", "previous"))
    if not current["n"]:
        return dict(advance=False, any_adverse=False, controls=False, endpoints=None,
                    extra_seconds=None, extra_tokens=None)
    seconds = round(current["seconds"]["mean"] - baseline["seconds"]["mean"], 3)
    tokens = None if current["unknown"]["total"] + baseline["unknown"]["total"] else round(
        current["tokens"]["mean"] - baseline["tokens"]["mean"], 3)
    adverse = bool(first["any_adverse"] or prior["any_adverse"])
    errors = sum(counts.get(k, 0) for counts in status.values() for k in ("timeout", "invalid", "missing"))
    controls = all(delivery[k + "-brief"]["decision"] == "kept" for k in ("m11", "m12"))
    preserved = True
    for name, row in delivery.items():
        if row["decision"] == "proposed" and name.endswith("-brief"):
            f = row["framing"]
            preserved &= (f["before"][0] != f["after"][0] and f["before"][1] == f["after"][1]
                          and f["rgb_mae"][0] > 0 and f["rgb_mae"][1] <= 4)
    advance = (prior["win"] >= 2 and first["win"] >= 1 and not adverse and not errors and controls
               and preserved and not checks["brief"]["regressions"] and seconds <= 8
               and tokens is not None and tokens <= 4000)
    return dict(advance=advance, any_adverse=adverse, controls=controls, endpoints=preserved,
                extra_seconds=seconds, extra_tokens=tokens)


def score(records, cases, delivery):
    validate(records, cases)
    results = outcomes(records, cases)
    trials = records["trials"]
    require(set(delivery) == set(trials), "Incomplete delivery replay")
    for name, row in delivery.items():
        r = trials[name]
        require(row["decision"] == r["status"], "Replay decision mismatch")
        if r["status"] == "proposed":
            require(row["candidate"] == r["candidate"] and row["guard"] == r["guard"], "Delivery changed")
            if records["inputs"]["split"] in ("canyon", *V092):
                require(row["before_bytes"] > 0 and row["after_bytes"] > 0, "Missing file sizes")
            require(sorted((Counter(row["after"]) - Counter(row["before"])).elements()) == row["added"],
                    "Incorrect new findings")
    comparisons = {}
    arms = methods(records["inputs"]["split"])
    for a, b in contrasts(records):
        comparisons[f"{b}_vs_{a}"] = group({k: results[k, a, b] for k in cases})
    cohorts = {}
    for kind in ("default", "solo", "pair", "authored", "text_free"):
        keys = [k for k, c in cases.items() if c["kind"] == kind or kind == "authored" and c["kind"] != "default"
                or kind == "text_free" and not c["title"]]
        cohorts[kind] = {a: group({k: results[k, "original", a] for k in keys}) for a in arms}
    timing, status, checks = {}, {}, {}
    for arm in arms:
        rows = [trials[f"{k}-{arm}"] for k in cases]
        status[arm] = dict(Counter(r["status"] for r in rows))
        runs = [(r["calls"], r["seconds"]) for r in rows if r["status"] != "missing"]
        timing[arm] = dict(all=costs(runs), active=costs([r for r in runs if r[0]]),
                           shared=sum("reused_from" in c for calls, _ in runs for c in calls))
        proposed = [delivery[f"{k}-{arm}"] for k in cases if trials[f"{k}-{arm}"]["status"] == "proposed"]
        checks[arm] = dict(proposed=len(proposed), clock=sum(r["guard"]["clock_equal"] for r in proposed),
                           mix=sum(r["guard"]["mix_equal"] for r in proposed),
                           outside_exact=sum(r["guard"]["outside_exact"] for r in proposed),
                           packets=sum(r["audio_packets_equal"] for r in proposed),
                           regressions=sum(bool(r["added"]) or not r["audio_packets_equal"] for r in proposed))
    scoring = [v for section in ("ballots", "calibration") for pair in records[section].values()
               if isinstance(pair, dict) for v in pair["votes"]]
    authors = [([r["stats"]], r["stats"]["seconds"]) for r in records["authors"].values() if "stats" in r]
    authors.extend(([{}], t) for r in records["authors"].values() for t in r.get("timeouts", []))
    overhead = dict(judging=costs([([v], v["seconds"]) for v in scoring]), authors=costs(authors))
    actual = sum(v["n"] for v in overhead.values()) + sum(
        d["all"]["calls"]["total"] - d["shared"] for d in timing.values() if d["all"]["n"])
    require(actual <= budget(records["inputs"]["split"]), "Model budget exceeded")
    primary = comparisons["brief_vs_original"]
    eligible = not (primary["loss"] or primary["missing"] or checks["brief"]["regressions"])
    new = timing["brief"]["all"]
    if records["inputs"]["split"] in CAMERA:
        decision = camera_decision(comparisons, timing, status, checks, delivery)
        if records["inputs"]["split"] == "neutral":
            decision.update(advance=False, diagnostic=True)
    elif records["inputs"]["split"] == "ridge":
        prior, plain = comparisons["brief_vs_previous"], timing["plain"]["all"]
        text_free = any(not cases[k]["title"] and v == "win" for k, v in prior["cases"].items())
        cheaper = None if new["unknown"]["total"] + plain["unknown"]["total"] else (
            new["tokens"]["mean"] < plain["tokens"]["mean"])
        faster = new["seconds"]["mean"] < plain["seconds"]["mean"]
        decision = dict(advance=bool(eligible and prior["win"] >= 2 and text_free and not prior["loss"]
                                     and not any(v["missing"] for v in comparisons.values()) and faster and cheaper),
                        any_adverse=bool(primary["any_adverse"] or prior["any_adverse"]),
                        faster=faster, cheaper=cheaper)
    else:
        threshold = len(cases) == 36 and primary["win"] >= 11 and cohorts["authored"]["brief"]["win"] >= 1
        base = timing["checked"]["all"]
        decision = dict(gain=bool(threshold and eligible and primary["test"]["p"] < .05),
                        any_adverse=bool(primary["any_adverse"]),
                        faster=new["seconds"]["median"] < base["seconds"]["median"],
                        cheaper=None if new["unknown"]["total"] + base["unknown"]["total"] else
                        new["tokens"]["mean"] < base["tokens"]["mean"])
    return dict(decision=decision, comparisons=comparisons, cohorts=cohorts, status=status, delivery=checks,
                costs=timing, overhead=overhead, model_calls=actual)


def recount(root):
    records = read(root / "records.json")
    split = records["inputs"]["split"]
    require(split in SPLITS, "Unknown split")
    return score(records, read(HERE / f"{split}.json"), read(root / "delivery.json"))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path, nargs="?", default=RESULTS)
    p.add_argument("--save", action="store_true")
    args = p.parse_args()
    row = recount(args.root)
    if args.save:
        save(args.root / "scores.json", row)
    else:
        require(row == read(args.root / "scores.json"), "Scores do not match")
    print(json.dumps({k: row[k] for k in ("decision", "status", "delivery", "model_calls")}, indent=2))
