"""Recount the human-readable, blinded editing decisions. No movies or model needed for replay."""
import argparse
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

from .archive import RUNS, PROMPT, TASKS, inputs, packet, pairs, positions
from .models import CLAUDE, digest, read, save
from .score import JUDGES, RESULTS, binomial, totals

STORED = RESULTS / "editing"
TIME = re.compile(r"(?<![\d.])(\d+(?:\.\d+)?)\s*s(?:ec(?:ond)?s?)?\b|(\d{1,2}):(\d\d(?:\.\d+)?)|(\d+\.\d+)")


def observation(text):
    if isinstance(text, str) and (m := TIME.search(text)):
        return 60 * int(m[2]) + float(m[3]) if m[2] else float(m[1] or m[4])


def interpret(record, side):
    answer = record.get("answer")
    if record["status"] != "answered" or not isinstance(answer, dict) or set(answer) != {"pick","A","B","violations"}:
        return "?"
    if not isinstance(answer["violations"], str) or any(observation(answer[k]) is None for k in "AB"):
        return "?"
    return {"A": side[0], "B": side[1], "tie": "tie"}.get(answer["pick"], "?") if isinstance(answer["pick"], str) else "?"


def counts(values):
    c = Counter(values)
    return {k: c[k] for k in "WLT?"}


def compare(eligible, votes):
    details = {}
    groups = defaultdict(list)
    runs = {row["run"]: row for row in read(RUNS)["runs"]}
    for k, info in pairs().items():
        individual = {j: "".join({"framx":"W", "bare":"L", "tie":"T", "?":"?"}[p] for p in votes[j][k])
                      for j in eligible}
        choices = set("".join(individual.values()))
        verdict = next(iter(choices)) if len(choices) == 1 else "?"
        groups[info["task"]].append(verdict)
        edited, bare = [runs[info["arms"][arm]] for arm in ("framx", "bare")]
        both = all(edited[key] < bare[key] for key in ("tokens_in", "seconds"))
        details[k] = dict(result=verdict, votes=individual, faster_with_fewer_inputs=both)
    briefs = {}
    for key, values in groups.items():
        winner, n = Counter(values).most_common(1)[0]
        briefs[key] = winner if n > len(values) / 2 else "?"
    summary = counts(briefs.values())
    return dict(pairs=counts(row["result"] for row in details.values()), cases=details, tasks=briefs, briefs=summary,
                faster_with_fewer_inputs=counts(row["result"] for row in details.values() if row["faster_with_fewer_inputs"]),
                test=binomial(summary["W"], summary["L"]),
                any_loss_vote=[k for k, r in details.items() if "L" in "".join(r["votes"].values())],
                order_sensitive=[k for k, r in details.items()
                                 if any("?" not in pair and pair[0] != pair[1] for pair in r["votes"].values())])


def recount(data):
    cases, queue, edits = inputs(), positions(), pairs()
    if data["runs_sha256"] != digest(RUNS.read_bytes()) or data["prompt"] != PROMPT:
        raise ValueError("source report or judge instructions changed")
    if data["briefs"] != {row["task"]: TASKS[row["task"]]["brief"] for row in cases.values()}:
        raise ValueError("brief changed")
    if set(data["judges"]) != set(JUDGES) or len(data["prompts"]) != len(queue):
        raise ValueError("incomplete comparison")
    votes, calibration, flags = {}, {}, {}
    for judge, model in JUDGES.items():
        records = data["judges"][judge]
        if len(records) != len(queue):
            raise ValueError("missing votes")
        decisions = defaultdict(list)
        off_grid = 0
        for i, (case, sides) in enumerate(queue):
            record = records[i]
            if record["model"] != model or record["effort"] != "high" or record["status"] == "blocked":
                raise ValueError("wrong judge or unresolved call")
            if record["status"] == "answered" and (record["tools"] or (model == CLAUDE and record["served"] != [model])):
                raise ValueError("outside protocol")
            media = [data["media"][cases[case]["arms"][side]] for side in sides]
            expected = [m["boards"][label+n] for label, m in zip("AB", media) for n in "12"]
            if record["image_sha256"] != expected or record["prompt_sha256"] != data["prompts"][i]:
                raise ValueError(f"changed comparison {i} for {judge}")
            pick = interpret(record, sides)
            decisions[case].append(pick)
            if pick != "?":
                for label, m in zip("AB", media):
                    t = observation(record["answer"][label])
                    off_grid += min(abs(t - actual) for actual in m["times"]) > .06
                issue = record["answer"]["violations"].strip()
                if issue and case in edits:
                    flags.setdefault(judge, []).append(dict(case=case, record=i, sides=sides, issue=issue))
        checks = {k: [p == ("tie" if k.endswith("-same") else "intact") for p in pair]
                  for k, pair in decisions.items() if k not in edits}
        votes[judge] = decisions
        eligibility = all(all(pair) for pair in checks.values())
        calibration[judge] = dict(checks=checks, eligible=eligibility, off_grid=off_grid,
                                  invalid=sum(pair.count("?") for pair in decisions.values()))
    ok = [j for j in JUDGES if calibration[j]["eligible"]]
    return dict(eligible=ok, calibration=calibration, flags=flags,
                costs={j: totals(records) for j, records in data["judges"].items()},
                joint=compare(ok, votes), **{j: compare([j], votes) for j in JUDGES})


def collect(root):
    # Keep speech, pictures and all local paths out of the distributable record.
    sources = {}
    for case in inputs().values():
        for name in case["arms"].values():
            item = read(root / "media" / (name+".json"))
            item["words_sha256"] = digest(json.dumps(item.pop("words"), ensure_ascii=False))
            sources[name] = item
    hashes = [digest(packet(root, case, sides)[0]) for case, sides in positions()]
    judges = {j: [read(root / "judges" / j / f"{i:02}.json") for i in range(len(hashes))] for j in JUDGES}
    return dict(runs_sha256=digest(RUNS.read_bytes()), prompt=PROMPT, prompts=hashes, judges=judges, media=sources,
                briefs={c["task"]: TASKS[c["task"]]["brief"] for c in inputs().values()})


def replay(folder=STORED):
    outcome = recount(read(folder / "trial.json"))
    if outcome != read(folder / "summary.json"):
        raise ValueError("editing summary changed")
    return outcome


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--records", type=Path, default=STORED)
    parser.add_argument("--collect", type=Path)
    args = parser.parse_args()
    if args.collect:
        records = collect(args.collect)
        result = recount(records)
        save(args.records / "trial.json", records)
        save(args.records / "summary.json", result)
    result = replay(args.records)
    print("Calibration:", result["calibration"])
    for key in ["joint", *JUDGES]:
        row = result[key]
        print(key, "pairs", row["pairs"], "briefs", row["briefs"], row["test"])
