"""Recompute delivery, blind preferences, token accounting and the six release conditions.

Only the unopened confirmation set can establish an advantage. A null means
evidence is missing. Never coerce it to a tie, zero usage or a favorable vote.
"""
import argparse
from collections import Counter
import json
import math
from pathlib import Path
from statistics import median

ARMS = ("framx", "skill", "alone")
HALVES = ("published", "editor")
USAGE = ("input", "cached", "uncached", "output")


def preference(pair, other, *, owner=False):
    """Votes are translated back from presentation order before comparison."""
    pick = pair.get("owner" if other == "skill" else "owner_alone")
    if pair.get("stills") or (owner and pick is not None):
        return pick
    a, b = pair["votes"][other]
    if a is None or b is None:
        return None
    return a if a == b else "tie"


def tally(pairs, other, *, owner=False):
    labels = [preference(p, other, owner=owner) for p in pairs]
    counts = Counter(labels)
    return {"losses": counts[other], "ties": counts["tie"], "wins": counts["framx"],
            "unverified": counts[None]}


def validate(pairs, seen):
    if len(pairs) != 12 or Counter(p["half"] for p in pairs) != {"published": 6, "editor": 6}:
        raise ValueError("Need six published cases and six editor cases.")
    for p in pairs:
        name = p["id"]
        if name in seen or p["request_sha256"] in seen:
            raise ValueError(f"Task reused: {name}")
        seen.update([name, p["request_sha256"]])
        for other in ARMS[1:]:
            votes = p["votes"][other]
            if len(votes) != 2 or any(v not in ("framx", other, "tie", None) for v in votes):
                raise ValueError(f"Invalid order votes for {name}.")
        for other, key in (("alone", "owner_alone"), ("skill", "owner")):
            if p.get(key) not in ("framx", other, "tie", None):
                raise ValueError(f"Invalid human preference for {name}.")
        for extra in p.get("extras", []):
            if extra["turn"] not in (1, 2) or extra["owner"] not in ("framx", "skill", "tie", None):
                raise ValueError(f"Invalid extra pair for {name}.")
        if set(p["runs"]) != set(ARMS):
            raise ValueError(f"Missing primary arm in {name}.")
        other = p.get("other_runs", {})
        if set(other) - {"handicapped"}:
            raise ValueError(f"Unexpected extra arm in {name}.")
        if p.get("archived_order_vote") not in (None, "tie", "framx", "skill"):
            raise ValueError(f"Invalid archived assessment for {name}.")
        for arm, turns in {**p["runs"], **other}.items():
            if len(turns) != 3:
                raise ValueError(f"Missing turn in {name} for {arm}.")
            for t in turns:
                if type(t["delivered"]) is not bool:
                    raise ValueError(f"Missing delivery decision in {name}.")
                if not math.isfinite(t["seconds"]) or t["seconds"] <= 0:
                    raise ValueError(f"Missing elapsed time in {name}.")
                if not t["delivered"] and not t.get("defect"):
                    raise ValueError(f"Missing explanation of failure in {name}.")
                if any(type(t[k]) is not int or t[k] < 0 for k in USAGE):
                    raise ValueError(f"Invalid token count in {name}.")
                if t["input"] != t["cached"] + t["uncached"]:
                    raise ValueError(f"Input accounting mismatch in {name}.")
                if any(type(t[k]) is not int for k in ("original", "records", "exports")):
                    raise ValueError(f"Invalid file count in {name}.")
                if not 0 <= t["original"] <= t["records"] <= t["exports"]:
                    raise ValueError(f"Invalid edit record count in {name}.")


def summarize(pairs):
    summary = {}
    count = sum(bool(p.get("other_runs")) for p in pairs)
    if 0 < count < len(pairs):
        raise ValueError("Incomplete earlier skill arm.")
    arms = (*ARMS, "handicapped") if count else ARMS
    for arm in arms:
        key = "other_runs" if arm == "handicapped" else "runs"
        runs = [p[key][arm] for p in pairs]
        turns = [t for run in runs for t in run]
        durations = [sum(t["seconds"] for t in run) for run in runs]
        summary[arm] = {
            "delivered": sum(t["delivered"] for t in turns),
            "conversations": sum(all(t["delivered"] for t in run) for run in runs),
            "median": round(median(durations), 4),
            "range": [round(min(durations), 3), round(max(durations), 3)],
            "seconds": round(sum(durations), 3),
            "turn_medians": [median(t["seconds"] for t in col) for col in zip(*runs)],
            "first_use": sum(run[0]["used"] for run in runs),
            **{k: sum(t[k] for t in turns) for k in (*USAGE, "exports", "records", "original")},
        }
    return {"arms": summary, "blind": {k: tally(pairs, k) for k in ARMS[1:]},
            "after_picks": tally(pairs, "skill", owner=True)}


def evaluate(pairs, route):
    overall = summarize(pairs)
    halves = {h: summarize([p for p in pairs if p["half"] == h]) for h in HALVES}
    arms = overall["arms"]
    f, s, a = (arms[k] for k in ARMS)
    blind = overall["blind"]["skill"]
    published, editor = (halves[h]["blind"]["skill"] for h in HALVES)
    human = Counter(p.get("owner") for p in pairs)
    elapsed = {a: median(sum(t["seconds"] for t in p["runs"][a]) for p in pairs) for a in ARMS}

    def win(total, public, own):
        return (total["wins"] > total["losses"] and own["wins"] >= 4
                and public["losses"] <= public["wins"] + 1)

    gate = {
        "human_coverage": True if (
            all(p.get("owner") is not None for p in pairs if p.get("stills"))
            and all(e.get("owner") is not None for p in pairs for e in p.get("extras", []))
        ) else None,
        "source": route in ("owner", "independent-pattern-checked"),
        "delivery": f["delivered"] >= max(s["delivered"], a["delivered"]),
        "blind": None if blind["unverified"] else win(blind, published, editor),
        "owner": None if human[None] else human["framx"] > human["skill"],
        "time": (elapsed["framx"] <= elapsed["alone"]
                 and elapsed["framx"] * 10 <= elapsed["skill"] * 11),
    }
    return {"all": overall, **halves, "human_missing": human[None], "criteria": gate,
            "eligible": all(v is True for v in gate.values())}


def compare(doc):
    seen = set()
    for key in ("baseline", "candidate"):
        validate(doc[key], seen)
    if any(p.get("other_runs") for p in doc["candidate"]):
        raise ValueError("The supplementary skill comparison is only for the baseline.")
    baseline = doc["baseline"]
    return {"baseline": {"all": summarize(baseline), **{
        h: summarize([p for p in baseline if p["half"] == h]) for h in HALVES}},
        "candidate": evaluate(doc["candidate"], doc.get("source"))}


def main():
    default = Path(__file__).parent / "results" / "0.9.3" / "agents" / "edits.json"
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", nargs="?", default=default, type=Path)
    args = parser.parse_args()
    print(json.dumps(compare(json.loads(args.evidence.read_text())), indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
