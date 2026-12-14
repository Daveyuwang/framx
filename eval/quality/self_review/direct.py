"""Collect only the missing head-to-head comparisons. See comparison.md."""
import argparse
import random
from pathlib import Path

from .ballots import ballot
from .films import CASES, setup
from ..models import digest, read, save


def compare(root):
    if not read(root / "calibration.json")["passed"]:
        raise ValueError("Calibration failed")
    order = [(name, goal) for name in CASES for goal in ("brief", "note")]
    rng = random.Random(9014)
    rng.shuffle(order)
    for name, goal in order:
        key = f"{name}-{goal}"
        names = [f"{key}-{arm}" for arm in ("plain", "focused")]
        a, b = [read(root / "trials" / f"{k}.json") for k in names]
        if a["status"] != "staged" or b["status"] != "proposed" or a["candidate"] == b["candidate"]:
            continue
        paths = [root / "candidates" / f"{k}.mp4" for k in names]
        if [digest(p.read_bytes()) for p in paths] != [a["candidate"], b["candidate"]]:
            raise ValueError("Candidate changed")
        pair = ballot(root, f"{key}-direct", CASES[name][goal], paths, bool(rng.randrange(2)))
        save(root / "direct" / f"{key}.json", pair)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    root = parser.parse_args().root.resolve()
    setup(root)
    compare(root)
