"""Offline post-study check. Reuse old votes only when both exports retain their exact identity."""
import argparse
import os
from pathlib import Path

from framx import review, review_intent
from ..models import digest, read, save
from ..self_review.score import require
from .ballots import outcomes
from .delivery import audit
from .films import HERE, setup
from .run import review_mode
from .score import RESULTS, group, recount

STUDY = RESULTS / "canyon"
CASES = read(HERE / "canyon.json")


@review_mode("canyon", "brief")
def check(root, data):
    """Recheck the 0.9.2 title safeguard without later alternatives."""
    setup(root)
    # Re-audit both methods that use local proposals. Neither may introduce a new inference or export.
    trials = {}
    for key, case in CASES.items():
        cut = root / "cuts" / f"{key}.mp4"
        n = review.record(cut)["timeline"]
        offers = review_intent.options(n, review_intent.read(case["brief"]))
        for arm in ("brief", "local"):
            name = f"{key}-{arm}"
            trial = data["trials"][name]
            trials[name] = trial if offers else dict(movie=trial["movie"], status="kept", calls=[])
    return audit(root, CASES, dict(inputs=data["inputs"], trials=trials))


def verify(data, rows):
    """A changed policy can keep another original. It cannot inherit a vote for different pixels."""
    require(set(rows) == {f"{k}-{a}" for k in CASES for a in ("brief", "local")}, "Incomplete replay")
    published = read(STUDY / "delivery.json")
    pairs = outcomes(data, CASES)
    report = {}
    for arm in ("brief", "local"):
        results = {}
        for key in CASES:
            name = f"{key}-{arm}"
            trial, row = data["trials"][name], rows[name]
            if row["decision"] == "proposed":
                require(trial["status"] == "proposed" and row["candidate"] == trial["candidate"] and
                        row["guard"] == trial["guard"] and row["audio_packets_equal"] and not row["added"] and
                        row == published[name], f"Changed proposal in replay for {name}")
                results[key] = pairs[key, "original", arm]
            else:
                require(row == {"decision": "kept"} or row == {"decision": trial["status"]} and
                        trial["status"] == "declined", "Unexpected decision in replay")
                results[key] = ("kept", [])
        report[arm] = group(results)
    return report


def current(data, result):
    require(result["source"] == digest((STUDY / "records.json").read_bytes()), "Wrong archived study")
    require(result["scores"] == verify(data, result["rows"]), "Replay totals changed")
    trials = dict(data["trials"])
    for name, row in result["rows"].items():
        if row["decision"] == "kept":
            trials[name] = dict(movie=trials[name]["movie"], status="kept", calls=[])
    return dict(data, trials=trials)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", nargs="?", type=Path, help="Existing study files for a fresh offline replay")
    root = parser.parse_args().root
    os.environ["HF_HUB_OFFLINE"] = "1"
    data = read(STUDY / "records.json")
    require(recount(STUDY) == read(STUDY / "scores.json"), "Frozen totals changed")
    if root:
        rows = check(root.resolve(), data)
        save(root / "recheck-delivery.json", rows)
        result = dict(source=digest((STUDY / "records.json").read_bytes()), rows=rows, scores=verify(data, rows))
        save(root / "current.json", result)
    else:
        result = read(STUDY / "current.json")
    current(data, result)
    for name, stats in result["scores"].items():
        print(name, {k: stats[k] for k in ("win", "loss", "tie", "unresolved", "kept")})
