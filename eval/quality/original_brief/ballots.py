"""Compare anonymized, distinct outputs. A repeated file pair gets only one pair of votes."""
import argparse
import random
from pathlib import Path

from ..models import digest, read, save
from ..self_review.ballots import ballot, board, calibrate
from ..self_review.score import check_ballot, opposite, require
from .films import HERE, SPLITS, setup
from .run import budget, methods


def contrasts(records):
    arms = methods(records["inputs"]["split"])
    return [("original", arm) for arm in arms] + [(arm, "brief") for arm in arms if arm != "brief"]


def exports(records, key):
    original = records["authors"][key].get("movie")
    versions = {"original": original}
    for arm in methods(records["inputs"]["split"]):
        trial = records["trials"][f"{key}-{arm}"]
        versions[arm] = trial["candidate"] if trial["status"] == "proposed" else original
    return versions


def pairs(records, cases):
    """Key the orientation by file digest so no arm name is visible to the judge."""
    for key in cases:
        versions = exports(records, key)
        for left, right in contrasts(records):
            a, b = versions[left], versions[right]
            if a and b and a != b:
                first, second = sorted((a, b))
                name = key + "-" + digest(first + second)[:20]
                yield name, key, first, second, a != first, left, right


def outcomes(records, cases):
    results = {}
    for key in cases:
        movies = exports(records, key)
        for left, right in contrasts(records):
            if not movies[left] or not movies[right]:
                results[key, left, right] = ("missing", [])
            elif movies[left] == movies[right]:
                results[key, left, right] = ("kept" if left == "original" else "same", [])
    expected = set()
    for name, key, a, b, flip, left, right in pairs(records, cases):
        expected.add(name)
        require(name in records["ballots"], "Missing ballot")
        pair = records["ballots"][name]
        require(pair["files"] == [a, b], "Different ballot files")
        require(pair["reversed"][0] == first_side(name), "Different first side")
        for vote, swap in zip(pair["votes"], pair["reversed"], strict=True):
            require(vote["image_sha256"] == [records["boards"][p] for p in ([b, a] if swap else [a, b])],
                    "Wrong comparison images")
        outcome = check_ballot(pair, cases[key]["brief"])
        results[key, left, right] = opposite(outcome) if flip else outcome
    require(expected == set(records["ballots"]), "Unexpected ballot")
    return results


def first_side(name):
    return bool(random.Random("9023/" + name).getrandbits(1))


def collect(root, cases):
    def folder(section, keys):
        return {k: read(root / section / f"{k}.json") for k in keys}
    inputs = read(root / "inputs.json")
    return dict(inputs=inputs, authors=folder("authors", cases),
                trials=folder("trials", [f"{k}-{arm}" for k in cases for arm in methods(inputs["split"])]))


def files(root, records, cases):
    paths = {}
    for key in cases:
        for arm, checksum in exports(records, key).items():
            if checksum and checksum not in paths:
                path = root / "cuts" / f"{key}.mp4" if arm == "original" else root / "candidates" / f"{key}-{arm}.mp4"
                require(digest(path.read_bytes()) == checksum, "An export changed")
                paths[checksum] = path
    return paths


def judge(root, cases):
    setup(root)
    calibration = read(root / "calibration.json")
    require(calibration["passed"] and check_ballot(calibration["reveal"])[0] == "win"
            and check_ballot(calibration["same"])[0] == "tie", "Failed calibration")
    records = collect(root, cases)
    paths = files(root, records, cases)
    queue = sorted({(name, key, a, b) for name, key, a, b, *_ in pairs(records, cases)})
    attempts = 4 + sum("stats" in r for r in records["authors"].values())  # Calibration plus first edits.
    attempts += sum("reused_from" not in c for r in records["trials"].values() for c in r.get("calls", []))
    ceiling = budget(records["inputs"]["split"])
    require(attempts + 2 * len(queue) <= ceiling, "Ballots would exceed the study budget")
    random.Random(9024).shuffle(queue)
    records.update(boards={checksum: digest(board(path)) for checksum, path in paths.items()},
                   calibration=calibration, ballots={})
    for name, key, a, b in queue:
        target = root / "ballots" / (name + ".json")
        if not target.exists():
            result = ballot(root, name, cases[key]["brief"], [paths[a], paths[b]], first_side(name))
            save(target, dict(files=[a, b], **result))
        records["ballots"][name] = read(target)
    outcomes(records, cases)
    save(root / "records.json", records)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("split", choices=SPLITS)
    p.add_argument("--calibrate", action="store_true")
    p.add_argument("--assets", type=Path)
    p.add_argument("--judge", action="store_true")
    args = p.parse_args()
    root = args.root.resolve()
    setup(root)
    if args.calibrate:
        calibrate(root, args.assets.resolve() if args.assets else None)
    if args.judge:
        judge(root, read(HERE / f"{args.split}.json"))
