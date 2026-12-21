"""Write one CSV row per actual request, including failed attempts."""
import argparse
import csv
from pathlib import Path
import sys

from .evidence import read
from .score import ARMS, summarize


# Picture-only revisions that keep the previous edit's entire soundtrack.
# The first track's encoded bytes can differ after a legitimate remux or transcode.
# Report identity as a diagnostic, never a delivery condition.
KEEP_AUDIO = {
    "field": (2, 3), "wild": (2,), "ride": (3,), "mix": (3,),
    "survey": (3,), "trim": (3,), "playlist": (3,), "radio": (2, 3), "cutaway": (2,),
    "meetup": (3,), "lobby": (2, 3),
    "duet": (2, 3), "reminder": (2, 3), "bed": (2,)
}


def same_audio(case, row):
    if row["turn"] not in KEEP_AUDIO.get(case, ()):
        return None
    expected = 2 if case == "field" and row["turn"] == 3 else 1
    if len(row["movies"]) != expected or any("same_audio" not in m["media"] for m in row["movies"]):
        return None
    return all(m["media"]["same_audio"] for m in row["movies"])


def export_call(row):
    """A call can be a dry run or fail. Test the file and edit record separately."""
    return any(t.split(".")[-1] in ("edit_video", "deliver_versions", "render") for t in row["tools"])


def all_saved(row):
    return bool(row["requested_files"] and row["movies"] and all(m["saved"] for m in row["movies"]))


def handoff(report, origins):
    """Count requests, not files. A two-size delivery must retain both records."""
    rows = []
    for pair in report["pairs"]:
        steps = []
        for r in pair["framx"]["turns"]:
            original = all_saved(r) and all(
                origins["movies"][f"{pair['run']}/{pair['case']}/{r['turn']}/{m['sha256']}"] in ("original", "motion")
                for m in r["movies"])
            steps.append((r["trigger"], export_call(r), all_saved(r), r["delivered"] and original))
        rows.append(steps)
    def counts(steps):
        return dict(zip(("invoked", "export_call", "records", "direct_delivery"),
                        map(sum, zip(*steps, strict=True)), strict=True))
    return {**{k: counts(steps) for k, steps in zip(("initial","resumed","fresh"), zip(*rows, strict=True), strict=True)},
            "pairs":len(rows), "direct_all_three":sum(all(s[-1] for s in row) for row in rows)}


def records(report):
    if report["summary"] != summarize(report["pairs"], confirm=report["kind"] == "suite"):
        raise ValueError("Report summary does not match its turns")
    for pair in report["pairs"]:
        for arm in ARMS:
            for row in pair[arm]["turns"]:
                yield {
                    "experiment": report["tag"], "build": report["edition"], "run": pair["run"],
                    "task": pair["case"], "started_first": pair["first"] == arm, "arm": arm,
                    "turn": row["turn"], "stage": ["initial", "resumed", "fresh"][row["turn"]-1],
                    **{key: row[key] for key in ("seconds", "input", "cached", "uncached", "output",
                                                 "actions", "tool_s", "nonzero", "trigger", "delivered",
                                                 "prior_intact", "sources_intact", "extra_files")},
                    "export_call": export_call(row), "all_movies_saved": all_saved(row),
                    "keep_soundtrack": row["turn"] in KEEP_AUDIO.get(pair["case"], ()),
                    "same_encoded_audio": same_audio(pair["case"], row),
                    "movies": len(row["movies"]), "native_records": sum(m["saved"] for m in row["movies"]),
                }


def write(reports, stream):
    out = None
    for report in reports:
        for row in records(report):
            if out is None:
                out = csv.DictWriter(stream, fieldnames=list(row))
                out.writeheader()
            out.writerow(row)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reports", nargs="+", type=Path)
    parser.add_argument("--handoff", type=Path, help="path to lineage.json for a per-stage continuity report")
    args = parser.parse_args()
    docs = map(read, args.reports)
    if args.handoff:
        import json
        origins = read(args.handoff)
        print(json.dumps({d["tag"]: handoff(d, origins[d["tag"]]) for d in docs}, indent=2))
    else:
        write(docs, sys.stdout)
