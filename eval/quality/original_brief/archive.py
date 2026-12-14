"""Secondary check on the exact twelve authored cuts from the earlier same-brief study."""
import argparse
import random
from pathlib import Path

from ..models import digest, read, save
from ..self_review import films
from ..self_review.ballots import ballot, board
from ..self_review.score import check_ballot, require
from .ballots import first_side
from .delivery import audit
from .run import freeze, run
from .score import RESULTS, costs, group, validate_trial

CASES = films.CASES
FIRST = films.RESULTS / "records.json"


def rebuild(root, assets):
    films.setup(root)
    if (root / "prepared.json").exists():
        require(read(root / "prepared.json") == freeze(), "Use the original code for this replay")
        return
    originals = read(FIRST)["authors"]
    films.prepare(root, films.sources(root, assets), frozen=originals)
    for key, case in CASES.items():
        path = root / "authors" / f"{key}.json"
        require(read(path)["movie"] == originals[key]["movie"], "Original file mismatch")
        save(path, dict(read(path), brief=digest(case["brief"])))
    save(root / "prepared.json", freeze())


def review(root, assets):
    rebuild(root, assets)
    keys = list(CASES)
    random.Random(9025).shuffle(keys)
    for k in keys:
        run(root, k, {"brief": CASES[k]["brief"]}, "brief")


def judge(root, calibration):
    films.setup(root)
    controls = read(calibration)
    require(check_ballot(controls["same"])[0] == "tie" and check_ballot(controls["reveal"])[0] == "win",
            "Calibration failed")
    data = dict(files=read(root / "prepared.json"), calibration=digest(calibration.read_bytes()),
                trials={}, ballots={}, boards={})
    for k in CASES:
        name = k + "-brief"
        data["trials"][name] = read(root / "trials" / f"{name}.json")
    data["delivery"] = audit(root, CASES, data)
    for name, trial in data["trials"].items():
        key = name.split("-")[0]
        if trial["status"] != "proposed":
            continue
        files = [root / "cuts" / f"{key}.mp4", root / "candidates" / f"{name}.mp4"]
        hashes = [digest(path.read_bytes()) for path in files]
        require(hashes == [trial["movie"], trial["candidate"]], "Changed exports")
        data["boards"][key] = [digest(board(path)) for path in files]
        data["ballots"][key] = ballot(root, name, CASES[key]["brief"], files, first_side(name))
    save(root / "archive.json", data)


def recount(data):
    originals = read(FIRST)["authors"]
    trials, delivery = data["trials"], data["delivery"]
    require(set(trials) == set(delivery) == {key + "-brief" for key in CASES}, "Missing archived cut")
    pairs, runs = {}, []
    for name, trial in trials.items():
        key = name.split("-")[0]
        brief = CASES[key]["brief"]
        require(trial["movie"] == originals[key]["movie"] and digest(brief) == trial["brief"], "Changed input")
        validate_trial(key, "brief", trial, trials)
        runs.append((trial["calls"], trial["seconds"]))
        row = delivery[name]
        require(trial["status"] == row["decision"], "Replay changed the decision")
        if trial["status"] != "proposed":
            pairs[key] = ("kept", [])
            continue
        require(row["candidate"] == trial["candidate"] and row["guard"] == trial["guard"], "Changed delivery")
        pair = data["ballots"][key]
        require(pair["reversed"][0] == first_side(name), "Different sides")
        for v, flip in zip(pair["votes"], pair["reversed"], strict=True):
            images = data["boards"][key]
            require(v["image_sha256"] == (images[::-1] if flip else images), "Unexpected pictures")
        pairs[key] = check_ballot(pair, brief)
    require(set(data["boards"]) == set(data["ballots"]) == {k for k, (r, _) in pairs.items() if r != "kept"},
            "Unaccounted comparisons")
    issues = sum(bool(r.get("added")) or not r.get("audio_packets_equal", True) for r in delivery.values())
    return dict(results=group(pairs), reviews=costs(runs), regressions=issues,
                ballots=costs([([v], v["seconds"]) for pair in data["ballots"].values() for v in pair["votes"]]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", nargs="?", type=Path, default=RESULTS)
    parser.add_argument("--assets", type=Path, help="Folder containing the 36 original motion illustrations")
    parser.add_argument("--review", action="store_true")
    parser.add_argument("--judge", type=Path, help="Use the calibrated judge from this study")
    args = parser.parse_args()
    root = args.root.resolve()
    if args.review:
        require(root != RESULTS.resolve(), "Use a fresh directory for model runs")
        review(root, args.assets.resolve() if args.assets else None)
    if args.judge:
        require(root != RESULTS.resolve(), "Use a fresh directory for model runs")
        judge(root, args.judge)
        save(root / "archive-scores.json", recount(read(root / "archive.json")))
    if not args.review:
        report = recount(read(root / "archive.json"))
        require(report == read(root / "archive-scores.json"), "Archive totals changed")
        print(report["results"])
