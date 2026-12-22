"""Check the published counts and rebuild summaries without media, model access or credentials."""
from collections import Counter
from datetime import datetime
from itertools import permutations
import json
from pathlib import Path
from statistics import median

from .compare_edits import ARMS, HALVES, USAGE, compare, summarize, validate

ROOT = Path(__file__).parent / "results" / "0.9.3" / "agents"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def totals(rows, clock="seconds"):
    for row in rows:
        require(all(type(row[k]) is int and row[k] >= 0 for k in USAGE), "Invalid token count")
        require(row["input"] == row["cached"] + row["uncached"], "Input accounting mismatch")
        require(row[clock] > 0, "Missing elapsed time")
    times = [row[clock] for row in rows]
    return dict(n=len(rows), median=round(median(times), 4), seconds=round(sum(times), 3),
                **{k: sum(r[k] for r in rows) for k in USAGE})


def first_calls(probes):
    summary = {}
    samples = []
    for name in ("prior", "table"):
        runs = probes[name]
        sample = {(r["id"], r["group"]) for r in runs}
        require(len({r["id"] for r in runs}) == len(runs) == 40, "Need 40 distinct first calls")
        require(Counter(r["group"] for r in runs) == {"adapted": 30, "speech": 5, "revision": 5},
                "Unexpected first-call categories")
        samples.append(sample)
        summary[name] = dict(**totals(runs, "wall"), accepted=sum(r["accepted"] for r in runs),
                             reads=sum(r["read"] for r in runs))
    require(samples[0] == samples[1], "First-call samples differ")
    return summary


def regress(cases):
    turns = [t for p in cases for t in p["turns"]]
    require(len({p["case"] for p in cases}) == len(cases) == 6, "Expected six regression cases")
    require(all(len(p["turns"]) == len(p["automatic"]) == 3 for p in cases),
            "Expected three turns per case")
    result = totals(turns)
    result["median_conversation"] = round(median(sum(t["seconds"] for t in p["turns"]) for p in cases), 4)
    result["median_turn"] = result.pop("median")
    result.update(delivered=sum(sum(p["automatic"]) for p in cases),
                  records=sum(t["reopened"] for t in turns), exports=sum(len(t["movies"]) for t in turns))
    return result


def creation(cases):
    require(len({p["case"] for p in cases}) == len(cases) == 3, "Expected three creation cases")
    for p in cases:
        require(p["judged_from_stills"] and set(p["runs"]) == set(ARMS), "Incorrect creation setup")
        for other in ARMS[1:]:
            votes = p["votes"][other]
            choices = {"framx", other, "tie"}
            require(len(votes) == 2 and set(votes) <= choices, "Invalid creation votes")
            require(p["human"][other] in choices | {None}, "Invalid playback vote")
    result = {}
    for name in ARMS:
        runs = [p["runs"][name] for p in cases]
        label = "video-shotcraft" if name == "skill" else name
        result[label] = dict(**totals(runs), delivered=sum(r["delivered"] for r in runs),
                             records=sum(r["records"] for r in runs),
                             motion_styles=sum(bool(r["embedded_motion_styles"]) for r in runs))
    result["awaiting_playback"] = {k: sum(p["human"][k] is None for p in cases) for k in ARMS[1:]}
    return result


def check_session(record, turns, reviews=0, *, sheets=None):
    require(record["turns"] == turns, "Unexpected number of turns")
    require(datetime.fromisoformat(record["first_run"]) < datetime.fromisoformat(record["last_completion"]),
            "Invalid session timestamps")
    if "seal" in record:
        require(datetime.fromisoformat(record["seal"]) < datetime.fromisoformat(record["first_run"]),
                "Late seal")
    for binary in record.get("binaries", {}).values():
        require(binary["probe"] and binary["frame"] and binary["offline"]
                and binary["completed"] < record.get("seal", record["first_run"]), "Invalid preflight")
    if reviews:
        expected = 2 * reviews if sheets is None else sheets
        require(record["verified_reviews"] == reviews and record["distinct_sheets_per_session_sum"] == expected,
                "Review or image count mismatch")


def replay(folder=ROOT):
    def read(stem):
        return json.loads((folder / (stem + ".json")).read_text(encoding="utf-8"))

    checks = read("checks")
    wheel = checks["candidate"]
    require(datetime.fromisoformat(wheel["time"]) < datetime.fromisoformat(wheel["owner_requests_opened"]),
            "Owner requests opened too early")
    check_session(checks["supplement"], 36)
    check_session(checks["regression"], 18)
    pilot, regression = read("creation"), read("regression")
    check_session(checks["creation"], 9, 12)
    require(pilot["judging"]["calls"] == 12, "Missing creation reviews")
    require(pilot["wheel"] == regression["candidate"] == wheel["sha256"]
            == checks["creation"]["wheel"] == checks["regression"]["wheel"], "Candidate mismatch")

    base = checks["baseline"]
    require(base["last_completion"] < checks["supplement"]["first_run"]
            and base["hashes_logged"] < base["first_decision"], "Unexpected discovery timing")
    full = (folder / "edits.json").exists()
    require(full == ("confirmation" in checks), "Incomplete confirmation")
    data = read("edits" if full else "discovery")
    keys = ("baseline", "candidate") if full else ("baseline",)
    for key in keys:
        original = key == "baseline"
        # Each available movie appears in both orders. Missing movies have no sheet.
        sheets = sum(2 * (2 if arm == "framx" else 1)
                     for p in data[key] for arm in ARMS if p["final"][arm] is not None)
        if original:
            sheets += sum((p["final"]["framx"] is not None) + (p["original_skill_cut"] is not None)
                          for p in data[key] if p["archived_order_vote"] is not None)
        check_session(checks["baseline" if original else "confirmation"], 108,
                      49 if original else 48, sheets=sheets)
        require(data["judging"][key]["calls"] == (49 if original else 48), "Missing edit reviews")
        votes = sum(v is not None for p in data[key] for arm in ARMS[1:] for v in p["votes"][arm])
        archived = sum(p.get("archived_order_vote") is not None for p in data[key])
        require(votes == 48 and archived == int(original), "Missing order votes")
        arms = ("framx", "handicapped", "alone") if original else ARMS
        for half in HALVES:
            orders = [tuple(p["order"]) for p in data[key] if p["half"] == half]
            require(Counter(orders) == Counter(permutations(arms)), "Unbalanced order")
    if full:
        require(checks["confirmation"]["wheel"] == wheel["sha256"], "Confirming a different candidate")
        require(all(p.get("speech") != "synthetic" or p.get("incidental") for p in data["candidate"]),
                "Synthetic voice in a speech edit")
        result = compare(data)
    else:
        rows = data["baseline"]
        validate(rows, set())
        result = {"baseline": {"all": summarize(rows), **{
            h: summarize([p for p in rows if p["half"] == h]) for h in HALVES}}, "candidate": None}
    result.update(first_calls=first_calls(read("interfaces")["probes"]),
                  regression=regress(regression["cases"]), creation=creation(pilot["cases"]))
    return result


if __name__ == "__main__":
    print(json.dumps(replay(), indent=2, allow_nan=False))
