"""Replay the paired arithmetic and objective delivery gates against exported reports."""
import argparse
from pathlib import Path
import json
from statistics import median

from .evidence import BRIEFS, METER, SUBTITLES, compare, totals

ARMS = "alone", "framx"
COUNTERS = "actions", "nonzero", "skill_reads", "tool_s", "trigger", "prior_intact", "extra_files"


def required(case, turn, row):
    """A human pass cannot override missing outputs, altered inputs or invalid streams."""
    if not (row["completed"] and row["prior_intact"] and row["sources_intact"] and row["requested_files"]):
        return False
    movies = row["movies"]
    if not movies or any(not m.get("media", {}).get("decoded_frames") for m in movies):
        return False
    if case == "field" and turn == 3 and sorted(m["media"]["size"][0] / m["media"]["size"][1]
                                                for m in movies) != [9/16, 1]:
        return False
    for file in movies:
        meta = file["media"]
        seconds, size, rate = meta["seconds"], meta["size"], meta["fps"]
        if not (seconds > 0 and rate > 0 and file["bytes"] == meta["bytes"] > 0):
            return False
        if case in ("field", "wild", "ride", "quick", "mix", "survey", "trim", "playlist", "radio", "cutaway",
                    "duet", "reminder", "bed", "meetup", "lobby") and not meta["audio"]:
            return False
        if case in SUBTITLES and turn <= 2 and not (file["srt"] and meta.get("valid_srt")):
            return False
        if case == "field" and (seconds > 20.001 or (turn < 3 and size[0] <= size[1])):
            return False
        if case in ("ride", "meetup") and turn == 3 and size[0] != size[1]:
            return False
        if case == "wild" and (size != [1280, 720] or not 9 <= seconds <= 12):
            return False
        if case == "type" and (size != ([1920,1080] if turn == 3 else [1080,1920])
                               or meta.get("peak", 0) > 1e-4 or not meta["motion"]["frames_with_motion"]):
            return False
        if case == "mix" and (size != [1280,720] or abs(rate-30) > .001
                              or (turn == 3 and file["bytes"] > 2_000_000)):
            return False
        if case == "quick" and size != [1920,1080]:
            return False
        if case == "survey" and ((turn == 1 and seconds >= 25) or (turn == 3 and size[0] != size[1])):
            return False
        if case == "travel" and (not 5 <= seconds <= 7 or meta.get("peak", 0) > 1e-4
                                 or (size[0] <= size[1] if turn < 3 else size[0] * 5 != size[1] * 4)):
            return False
        if case == "invite" and (size != ([1080, 1920] if turn == 3 else [1080, 1080])
                                 or meta.get("peak", 0) > 1e-4 or not meta["motion"]["frames_with_motion"]):
            return False
        if case == "trim" and (size != [960, 540] or (turn == 3 and file["bytes"] >= 900_000)):
            return False
        if case == "playlist" and turn == 3 and size[0] != size[1]:
            return False
        if case == "radio" and (size != ([1920, 1080] if turn == 3 else [1080, 1080])
                                or not meta["motion"]["frames_with_motion"]):
            return False
        if case == "duet" and (size != [1920, 540] or abs(rate-30) > .001):
            return False
        if case == "reminder" and turn == 3 and size[0]*16 != size[1]*9:
            return False
        if case in ("cutaway", "bed") and (size != [1280, 720] or abs(rate - 30) > .001):
            return False
        if case == "lobby" and (meta["channels"] != 2 or not meta["motion"]["frames_with_motion"]
                                or (size[0] <= size[1] if turn < 3 else size[0]*16 != size[1]*9)):
            return False
        if case == "loop" and (meta.get("peak", 0) > 1e-4 or not meta["motion"]["frames_with_motion"]
                               or (turn == 3 and (file["bytes"] >= 2_000_000 or not meta.get("same_size")))):
            return False
        expected = {"lobby": (7, 7, 7), "loop": (4, 8, 8), "duet": (6, 6, 6), "bed": (7, 7, 5),
                    "radio": (7, 7, 7), "cutaway": (8, 8, 6), "trim": (7, 5, 5), "invite": (4, 4, 4), "quick": (9, 7, 3.5), "type": (5, 5, 5), "mix": (8, 8, 8)}
        if case in expected and abs(seconds-expected[case][turn-1]) > 1/rate+.001:
            return False
    return True


def grade(report, decisions):
    """Apply the masked observations and the subsequent media review, each keyed by X or Y."""
    assert set(decisions) == {report[arm]["mask"] for arm in ARMS} == {"X", "Y"}
    for arm in ARMS:
        trial = report[arm]
        judgments = decisions[trial["mask"]]
        if len(judgments) != 3 or len(trial["turns"]) != 3 or len(trial["visual"]) != 3:
            raise ValueError("Incomplete trial")
        for i, (row, reason) in enumerate(zip(trial["turns"], judgments), 1):
            if row["turn"] != i or not isinstance(reason, str):
                raise ValueError("Record a failure reason or an empty string for acceptance")
            if not required(report["case"], i, row) and not reason:
                raise ValueError(f"{report['case']} {arm} {i} failed a required check. Supply a reason.")
            row.update(delivered=not reason, defect=reason)
    return report


def summarize(pairs, *, confirm=False):
    """Each pair counts once. Timings always include failures and repairs."""
    if not pairs:
        raise ValueError("No pairs")
    for pair in pairs:
        for arm in ARMS:
            run = pair[arm]
            rows = run["turns"]
            if len(rows) != 3 or run["totals"] != totals(rows):
                raise ValueError("Inconsistent three-turn totals")
            for row in rows:
                if (row["input"] != row["cached"] + row["uncached"] or min(row[k] for k in METER) < 0
                        or row["seconds"] <= 0 or row["trigger"] != bool(row["tools"]) or row["prompted"]):
                    raise ValueError("Counters or trigger conditions changed")
                if row["delivered"] and (row["defect"] or not required(pair["case"], row["turn"], row)):
                    raise ValueError("Cannot accept a failed check")

    def differences(indices):
        return compare([tuple(totals([pair[arm]["turns"][i] for i in indices]) for arm in ARMS) for pair in pairs])
    changes = differences(range(3))
    results = dict(changes=changes, initial=differences([0]), follow_up=differences([1,2]),
                   resumed=differences([1]), fresh=differences([2]))
    for arm in ARMS:
        turns = [row for p in pairs for row in p[arm]["turns"]]
        movies = [m for row in turns for m in row["movies"]]
        counters = {k: round(sum(row[k] for row in turns), 3) for k in COUNTERS}
        ranges = {}
        for k in METER:
            values = [p[arm]["totals"][k] for p in pairs]
            ranges[k] = [min(values), median(values), max(values)]
        results[arm] = {**totals(turns), **counters, "turns":len(turns), "movies":len(movies),
                        "first_use":sum(p[arm]["turns"][0]["trigger"] for p in pairs),
                        "delivered":sum(row["delivered"] for row in turns),
                        "saved":sum(m["saved"] for m in movies), "ranges":ranges}
    # Report both the raw descriptive statistic and a conservative win count.
    complete = [p for p in pairs if all(r["delivered"] for arm in ARMS for r in p[arm]["turns"])]
    results["complete_pairs"] = len(complete)
    results["complete_changes"] = compare([(p["alone"]["totals"], p["framx"]["totals"]) for p in complete])
    if confirm:
        if len(pairs) != 6 or set(p["case"] for p in pairs) != set(BRIEFS):
            raise ValueError("The primary criterion applies only to all six original pairs")
        def threshold(rows):
            return ((rows["seconds"]["median_pct"] or 0) >= 20 and rows["seconds"]["wins"] > 3
                    and (rows["output"]["median_pct"] or 0) >= 20)
        results["meets_target"] = bool(
            threshold(changes) and threshold(results["complete_changes"])
            and results["framx"]["first_use"] >= 5 and not results["alone"]["trigger"]
            and results["framx"]["delivered"] >= results["alone"]["delivered"])
    return results


def reversed_orders(first, second):
    """Require two distinct primary runs on exactly one wheel with all starting arms swapped."""
    docs = (first, second)
    if (not first.get("wheel") or first["wheel"] != second.get("wheel")
            or first["tag"] == second["tag"] or any(d["kind"] != "suite" for d in docs)):
        raise ValueError("Choose two different primary reports from the same wheel")
    for doc in docs:
        if doc["summary"] != summarize(doc["pairs"], confirm=True):
            raise ValueError("Report summary differs from the measured turns")
    pairs = list(zip(first["pairs"], second["pairs"], strict=True))
    for i, (p, q) in enumerate(pairs):
        if (p["case"] != q["case"] or {p["first"], q["first"]} != set(ARMS) or p["run"] == q["run"]
                or (i and p["first"] == pairs[i-1][0]["first"])):
            raise ValueError("Verify case order, run identities and alternating starting arms")
    stages = {"initial": [0], "resumed": [1], "fresh": [2], "follow_up": [1, 2], "changes": [0, 1, 2]}
    complete = [(p, q) for p, q in pairs
                if all(t["delivered"] for run in (p, q) for arm in ARMS for t in run[arm]["turns"])]

    def reduced(pair, key, indices):
        before, after = (sum(pair[a]["turns"][j][key] for j in indices) for a in ARMS)
        return after < before

    lower = {phase: {key: [p["case"] for p, q in complete if all(reduced(r, key, indices) for r in (p, q))]
                     for key in METER} for phase, indices in stages.items()}
    return {"wheel": first["wheel"], "passes": {d["tag"]: d["summary"]["meets_target"] for d in docs},
            "both_pass": all(d["summary"]["meets_target"] for d in docs),
            "complete_both": [p["case"] for p, q in complete], "lower_both": lower}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reports", nargs="+", type=Path)
    parser.add_argument("--orders", action="store_true", help="Check two primary runs in opposite starting orders")
    args = parser.parse_args()
    if args.orders:
        if len(args.reports) != 2:
            parser.error("--orders requires two reports")
        result = reversed_orders(*(json.loads(path.read_text()) for path in args.reports))
        print(json.dumps(result, indent=2))
        return
    for path in args.reports:
        report = json.loads(path.read_text())
        replay = summarize(report["pairs"], confirm=report["kind"] == "suite")
        if replay != report["summary"]:
            raise ValueError(f"Changed statistics in {path}")
        print(path.name, len(report["pairs"]), "pairs", "target", replay.get("meets_target", "n/a"))
        for k, diff in replay["changes"].items():
            print(f"{k:12} {diff['median_pct']:>7}% median reduction  {diff['wins']} lower")


if __name__ == "__main__":
    main()
