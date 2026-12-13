"""Score independent, order-reversed decisions. No dependencies on an online service."""
import argparse
import json
import math
import re
from collections import Counter
from pathlib import Path

from .models import CLAUDE, CODEX, digest, read, save
from .study import ARMS, BRIEFS, OVERLAP, author_prompt, order, positions, verify_inputs

JUDGES = {"astra": CODEX, "opus": CLAUDE}
CONTRASTS = (("full", "base"), ("match", "base"), ("timing", "base"), ("full", "match"), ("full", "timing"))
RESULTS = Path(__file__).resolve().parents[1] / "results" / "0.9.0"


def source_hash(record):
    """Match the compact JSON tuple hashed before rendering in render.cjs."""
    answer = record.get("answer")
    svg = answer.get("svg") if isinstance(answer, dict) else None
    return digest(json.dumps([record["status"], svg], ensure_ascii=False, separators=(",", ":")))


def binomial(wins, losses):
    """Two-sided exact sign test and Clopper-Pearson bounds, omitting unresolved and tied briefs."""
    n = wins + losses
    if not n:
        return dict(n=0, p=None, interval=None)

    def cdf(k, p):
        return sum(math.comb(n, i) * p**i * (1-p)**(n-i) for i in range(k+1))

    def limit(k, target):
        lo, hi = 0., 1.
        for _ in range(70):
            mid = (lo + hi) / 2
            if cdf(k, mid) > target:
                lo = mid
            else:
                hi = mid
        return round((lo + hi) / 2, 5)

    return dict(n=n, p=round(min(1, 2 * cdf(min(wins, losses), .5)), 8),
                interval=[limit(wins-1, .975) if wins else 0, limit(wins, .025) if losses else 1])


def ballot(record, pos):
    """Reject malformed or empty ballots before revealing the arm key."""
    if record["status"] != "answered":
        return {}
    answer = record["answer"]
    if not isinstance(answer, dict) or set(answer) != set("ABCD"):
        return {}
    for item in answer.values():
        if not isinstance(item, dict) or set(item) != {"rank", "violation", "evidence"}:
            return {}
        if type(item["rank"]) is not int or item["rank"] not in (1, 2, 3, 4):
            return {}
        if not isinstance(item["violation"], str) or not isinstance(item["evidence"], str):
            return {}
        if not item["evidence"].strip():
            return {}
    if min(v["rank"] for v in answer.values()) != 1:
        return {}
    return {arm: answer[label] for label, arm in zip("ABCD", pos, strict=True)}


def _calibration(vote):
    if not vote:
        return False
    a, b, c, d = [vote[arm]["rank"] for arm in ARMS]
    return a == b and a < min(c, d)


def _vote(vote, left, right):
    if not vote:
        return "?"
    a, b = vote[left]["rank"], vote[right]["rank"]
    return "W" if a < b else "L" if a > b else "T"


def contrast(cases, checks, votes, judges, left, right):
    rows = {}
    valid_only = []
    for case in cases:
        individual = {judge: "".join(_vote(v, left, right) for v in votes[judge][case]) for judge in judges}
        all_votes = set("".join(individual.values()))
        fail_a = bool(checks[f"{case}-{left}"]["failure"])
        fail_b = bool(checks[f"{case}-{right}"]["failure"])
        if fail_a or fail_b:
            verdict = "X" if fail_a and fail_b else "L" if fail_a else "W"
        else:
            verdict = next(iter(all_votes)) if len(all_votes) == 1 else "?"
            valid_only.append(verdict)
        rows[case] = dict(votes=individual, result=verdict)
    counts = Counter(row["result"] for row in rows.values())
    complete = Counter(valid_only)
    return {"counts": {code: counts[code] for code in "WLT?X"}, "cases": rows,
            "test": binomial(counts["W"], counts["L"]),
            "valid_counts": {code: complete[code] for code in "WLT?"},
            "valid_only": binomial(complete["W"], complete["L"]),
            "any_loss_vote": [k for k, v in rows.items() if "L" in "".join(v["votes"].values())],
            "order_sensitive": [k for k, v in rows.items() if any(
                "?" not in pair and pair[0] != pair[1] for pair in v["votes"].values())]}


def selection(eligible, votes, checks):
    """Hold out one judge. Never promote a version using its eventual evaluation."""
    if len(eligible) != 2:
        return {}
    result = {}
    for selector, evaluator in (eligible, eligible[::-1]):
        outcomes = {}
        for case in BRIEFS:
            if any(checks[f"{case}-{arm}"]["failure"] for arm in ("base", "full")):
                outcomes[case] = "incomplete"
                continue
            pair = votes[selector][case]
            if not all(_vote(v, "full", "base") == "W" and not v["full"]["violation"].strip() for v in pair):
                outcomes[case] = "retained"
                continue
            outcomes[case] = "".join(_vote(v, "full", "base") for v in votes[evaluator][case])
        result[selector] = dict(evaluator=evaluator, cases=outcomes, counts=dict(Counter(outcomes.values())))
    return result


def totals(records):
    usage = Counter()
    for r in records:
        usage["attempts"] += 1 + len(r.get("failures", []))
        usage[r["status"]] += 1
        usage["seconds"] += r["seconds"] + sum(t["seconds"] for t in r.get("failures", []))
        usage.update(r.get("usage", {}))
    usage["seconds"] = round(usage["seconds"], 2)
    return dict(usage)


def score(data):
    checks, art, inputs = data["checks"], data["art"], data["inputs"]
    case_ids = [*BRIEFS, *OVERLAP]
    if set(art) != {f"{case}-{arm}" for case, arm in order()}:
        raise ValueError("missing or extra trial")
    if set(inputs["cases"]) != set(case_ids) or set(data["judges"]) != set(JUDGES):
        raise ValueError("unexpected cases or judges")
    if len(data["boards"]) != len(positions()):
        raise ValueError("unexpected number of comparisons")
    for name, record in art.items():
        case, arm = name.split("-")
        expected = digest(author_prompt(inputs, case, arm))
        if record["prompt_sha256"] != expected or record["model"] != CODEX or record["effort"] != "high":
            raise ValueError(f"author input mismatch for {name}")
        if record.get("tools") or record.get("image_sha256") or record["status"] == "blocked":
            raise ValueError(f"author outside protocol for {name}")
        if record["status"] != "answered" and not checks[name]["failure"]:
            raise ValueError(f"missing delivery failure for {name}")
        c = checks[name]
        if c["source_sha256"] != source_hash(record):
            raise ValueError(f"source changed after render for {name}")
        if not c["failure"] and (c["fps"], c["frames"], c["size"], c["duration"], c["audio"]) != (24, 144, [960,540], 6, False):
            raise ValueError(f"invalid delivery for {name}")
    votes, calibration, notes = {}, {}, {}
    for judge, records in data["judges"].items():
        if len(records) != len(positions()):
            raise ValueError(f"missing or extra ballots for {judge}")
        votes[judge] = {}
        notes[judge] = {}
        for i, (case, pos) in enumerate(positions()):
            item = records[i]
            prompt = inputs["judge"].format(brief=inputs["cases"][case]["brief"] if case in case_ids else data["controls"][case])
            if item["model"] != JUDGES[judge] or item["effort"] != "high" or digest(prompt) != item["prompt_sha256"]:
                raise ValueError(f"judge input mismatch for {judge} {case}")
            if (len(item["image_sha256"]) != 4 or item["image_sha256"] != data["boards"][i]
                    or item["status"] == "blocked"):
                raise ValueError("missing sheets")
            if item["status"] == "answered" and (item["tools"] or (judge == "opus" and item["served"] != [CLAUDE])):
                raise ValueError("review outside protocol")
            v = ballot(item, pos)
            votes[judge].setdefault(case, []).append(v)
            for arm, detail in v.items():
                flag = detail["violation"].strip()
                if flag and case in case_ids:
                    notes[judge].setdefault(case+"-"+arm, []).append(flag)
        official = [_calibration(v) for k in ("cal1", "cal2") for v in votes[judge][k]]
        calibration[judge] = dict(checks=official, eligible=all(official),
                                  sensitivity=[_calibration(v) for v in votes[judge]["sensitivity"]],
                                  invalid=sum(not v for pair in votes[judge].values() for v in pair),
                                  untimed=sum(not re.search(r"\d", detail["evidence"])
                                              for pair in votes[judge].values() for v in pair for detail in v.values()))
    eligible = [j for j in JUDGES if calibration[j]["eligible"]]
    results = dict(calibration=calibration, eligible=eligible, flags=notes,
                   selection=selection(eligible, votes, checks),
                   failures={k: checks[k]["failure"] for k in art if checks[k]["failure"]},
                   judge_cost={j: totals(rs) for j, rs in data["judges"].items()})
    for label, cases in [("primary", BRIEFS), ("overlap", OVERLAP)]:
        stats = {}
        for left, right in CONTRASTS:
            def compare(js):
                return contrast(cases, checks, votes, js, left, right)
            stats[left+"_"+right] = {"joint": compare(eligible),
                                     **{j: compare([j]) for j in JUDGES}}
        costs = {arm: totals([art[f"{case}-{arm}"] for case in cases]) for arm in ARMS}
        results[label] = dict(comparisons=stats, cost=costs)
    return results


def collect(root):
    from .screen import CONTROLS, sheets
    data = dict(checks=read(root / "checks.json"), inputs=read(root / "inputs.json"), controls=CONTROLS)
    verify_inputs(data["inputs"])
    data["art"] = {f"{k}-{a}": read(root / "art" / f"{k}-{a}.json") for k, a in order()}
    data["judges"] = {j: [read(root / "judges" / j / f"{i:02}.json") for i in range(len(positions()))] for j in JUDGES}
    expected = set(data["art"]) | {f"{case}-{arm}" for case in CONTROLS for arm in ARMS}
    if set(data["checks"]) != expected:
        raise ValueError("unexpected movies or missing control")
    for name, check in data["checks"].items():
        if check["sha256"] != digest((root / "exports" / f"{name}.mp4").read_bytes()):
            raise ValueError(f"movie changed for {name}")
    data["boards"] = []
    for i, (case, pos) in enumerate(positions()):
        hashes = [digest(image) for image in sheets(root, case, pos)]
        data["boards"].append(hashes)
        if any(records[i]["image_sha256"] != hashes for records in data["judges"].values()):
            raise ValueError(f"judge saw different pictures for {case}")
    return data


def replay(root, unpack=None):
    data = read(root / "trial.json")
    verify_inputs(data["inputs"])
    observed = score(data)
    if read(root / "summary.json") != observed:
        raise ValueError("stored summary differs from the recorded decisions")
    if unpack is not None:
        # Never overwrite a live trial. Only fixed case identifiers can become file paths.
        unpack.mkdir(parents=True, exist_ok=False)
        save(unpack / "inputs.json", data["inputs"])
        for k, a in order():
            save(unpack / "art" / f"{k}-{a}.json", data["art"][f"{k}-{a}"])
        for j in JUDGES:
            for i, ballot in enumerate(data["judges"][j]):
                save(unpack / "judges" / j / f"{i:02}.json", ballot)
    return observed


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--collect", type=Path, help="verify actual movies and pictures before packing records")
    mode.add_argument("--unpack", type=Path, help="expand archived sources in a new directory for offline rendering")
    p.add_argument("--records", default=RESULTS, type=Path)
    args = p.parse_args()
    if args.collect:
        data = collect(args.collect)
        result = score(data)
        save(args.records / "trial.json", data)
        save(args.records / "summary.json", result)
    summary = replay(args.records, args.unpack)
    print("Calibrated reviewers", ", ".join(summary["eligible"]) or "none")
    print("Delivery failures", summary["failures"] or "none")
    print("W wins, L losses, T ties, ? unresolved, X both failed. First version scored.")
    for group in ("primary", "overlap"):
        for label, comparison in summary[group]["comparisons"].items():
            pair = comparison["joint"]
            print(group, label, "complete pairs", pair["valid_counts"], pair["valid_only"])
            if sum(pair["valid_counts"].values()) != len(pair["cases"]):
                print("  including delivery failures", pair["counts"], pair["test"])
