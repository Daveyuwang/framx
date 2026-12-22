"""Supplementary wall-time breakdown from the same CLI sessions as the primary audit."""
import argparse
import json
from pathlib import Path

from .audit import requests
from .evidence import read


def parts(folder, rows):
    base = Path((folder / "path").read_text())
    calls = requests(base / "home/.codex/sessions")
    parts = []
    for row in rows:
        summary = read(folder / str(row["turn"]) / "summary.json")
        trace = calls[summary["thread_id"]].pop(0)
        if (trace["open_calls"] or trace["requests"] < 1 or round(trace["tool_s"], 3) != row["tool_s"]
                or any(trace[k] != row[k] for k in ("input", "cached", "output", "exchanges"))):
            raise ValueError("Timing evidence differs from a measured turn")
        windows = round(trace["tool_union_s"], 3)
        elapsed = row["seconds"]
        if not 0 <= windows <= min(elapsed, row["tool_s"]):
            raise ValueError("Invalid union of tool windows")
        parts.append({"tool_seconds": windows, "other_seconds": round(elapsed-windows, 3),
                      "usage_events": trace["requests"], "first_input": trace["first_input"],
                      "first_uncached": trace["first_uncached"]})
    if any(calls.values()):
        raise ValueError("Unexpected turns")
    return parts


def report(data, docs):
    return {doc["tag"]: {
        f"{p['run']}/{p['case']}": {
            arm: parts(data / f"{p['run']}-{p['case']}-{version}", p[arm]["turns"])
            for arm, version in (("alone", "plain"), ("framx", doc["edition"]))}
        for p in doc["pairs"]} for doc in docs}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trials", type=Path)
    parser.add_argument("reports", nargs="+", type=Path)
    args = parser.parse_args()
    print(json.dumps(report(args.trials, map(read, args.reports)), sort_keys=True, allow_nan=False))
