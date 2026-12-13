"""Re-score the 0.7 revision evidence and recorded Codex answers without media or model calls."""

import argparse
import hashlib
import json
from pathlib import Path

if __package__:
    from . import revision_bench as bench
else:
    import revision_bench as bench

PUBLISHED = Path(__file__).parent / "results/0.7.0"
CHECKS = {"sampled", "framx", "no_aac", "no_alignment", "no_window", "chronological"}
PILOT = {"sampled", "framx", "examples"}


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate key: {key}")
        result[key] = value
    return result


def score_case(row):
    trial, label = row["observations"], row["truth"]
    if trial["arms"].keys() != CHECKS:
        raise ValueError(f"Unexpected comparison arms for {row['id']}")
    onset = label["onset"]
    outcomes = {}
    for name, arm in (trial["arms"] | {"all_frames": row["supplement"]}).items():
        verdict = arm["verdict"]
        if verdict not in {"pass", "fail", "unknown"}:
            raise ValueError(f"Invalid verdict for {row['id']} in {name}")
        if verdict == "unknown":
            outcomes[name] = "unknown"
        elif onset is None:
            outcomes[name] = "clean" if verdict == "pass" else "false_alarm"
        else:
            outcomes[name] = "hit" if bench.hit(arm, label) else "miss"
    score = dict(label, wall_ms=[trial["sampled_ms"], trial["framx_ms"]], arms=outcomes)
    if outcomes["framx"] == "hit":
        score["arrival_s"] = [onset] + [
            bench.arrival(trial["arms"][arm], onset, trial["seconds"])
            for arm in ("chronological", "framx")
        ]
    return score


def score_pilot(rows, prompts, runs):
    if prompts.keys() != PILOT or runs.keys() != PILOT:
        raise ValueError("Expected all three Codex conditions")
    pilot = {k: rows[k] for k in sorted(rows) if rows[k]["truth"]["source"] < 3}
    faulty = {k for k, v in pilot.items() if v["truth"]["onset"] is not None}
    if len(pilot) != 18 or len(faulty) != 9:
        raise ValueError("Expected nine clean and nine faulty decisions")
    totals = {}
    for name, run in runs.items():
        answers = run["decisions"]
        if run["status"] != "answered" or answers.keys() != pilot.keys() or set(answers.values()) - {"A", "R", "U"}:
            raise ValueError(f"Incomplete or invalid answers for {name}")
        questions = []
        for key, row in pilot.items():
            arms = row["observations"]["arms"]
            request = "T" if row["tasks"]["rules"] == bench.TRIM else "O"
            question = [key, request, arms["sampled"]["events"]]
            if name != "sampled":
                question.extend([arms["framx"]["verdict"], arms["framx"]["events"]])
            questions.append(question)
        if questions != [json.loads(line) for line in prompts[name] if line.startswith("[")]:
            raise ValueError(f"Recorded prompt differs from evidence for {name}")
        counts = dict(
            correct=sum(a == ("R" if k in faulty else "A") for k, a in answers.items()),
            unsafe=sum(k in faulty and a == "A" for k, a in answers.items()),
            wrong_rejections=sum(k not in faulty and a == "R" for k, a in answers.items()),
            abstained=sum(a == "U" for a in answers.values()),
        )
        if any(run[key] != count for key, count in counts.items()):
            raise ValueError(f"Published decision counts disagree for {name}")
        totals[name] = counts
    return dict(cases=len(pilot), faults=len(faulty), counts=totals)


def replay(root=PUBLISHED):
    def read(name):
        return json.loads((root / name).read_text(), object_pairs_hook=unique)

    lines = (root / "evidence.jsonl").read_text().splitlines()
    records = (json.loads(line, object_pairs_hook=unique) for line in lines)
    rows = unique((row["id"], row) for row in records)
    if rows.keys() != {f"c{i:02}" for i in range(36)}:
        raise ValueError("Expected all 36 published cases")
    # Reconstruct the original task list and answer key using revision_bench.save's format.
    manifest = read("manifest.json")
    for field in ("tasks", "truth"):
        data = {k: rows[k][field] for k in sorted(rows)}
        raw = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
        if hashlib.sha256(raw.encode()).hexdigest() != manifest[field + ".json"]:
            raise ValueError(f"Frozen {field} changed")
    scores = {key: score_case(row) for key, row in rows.items()}
    if scores != read("scores.json"):
        raise ValueError("Recomputed case scores differ from published scores")
    faults = sum(s["onset"] is not None for s in scores.values())
    if faults != 18:
        raise ValueError("Expected 18 clean and 18 faulty revisions")
    checks = bench.report(scores)
    for name, counts in checks["counts"].items():
        counts.pop("unknown", None)
        unknown = [row for row in scores.values() if row["arms"][name] == "unknown"]
        counts["unknown_fault"] = sum(row["onset"] is not None for row in unknown)
        counts["unknown_clean"] = len(unknown) - counts["unknown_fault"]
    pilot = score_pilot(rows, read("prompts.json"), read("decisions.json"))
    return dict(checks=dict(cases=len(rows), faults=faults, **checks), recorded_codex=pilot)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", default=PUBLISHED)
    try:
        print(json.dumps(replay(parser.parse_args().folder), indent=2))
    except (KeyError, TypeError, OSError, ValueError) as error:
        parser.error(str(error))
