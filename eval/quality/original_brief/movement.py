"""Describe continuous motion in different delivered files. This does not change the blind scores."""
import argparse
from pathlib import Path

from framx import media, motion
from ..models import digest, read, save
from ..self_review.score import require
from .ballots import exports
from .run import CAMERA


def measure(root, records):
    require(records["inputs"]["split"] in CAMERA, "Use a camera study")
    changes = {}
    for key in records["authors"]:
        versions = exports(records, key)
        if versions["brief"] == versions["previous"]:
            continue
        pair = changes[key] = {}
        for arm in ("previous", "brief"):
            path = (root / "cuts" / f"{key}.mp4" if versions[arm] == versions["original"]
                    else root / "candidates" / f"{key}-{arm}.mp4")
            require(digest(path.read_bytes()) == versions[arm], f"Different export for {key}")
            data = motion.measure(path, media.probe(path), [{"i": 0, "s": 0., "e": 6.}])
            require(data["frames"] == 144, "Incomplete motion measurement")
            shot = data["shots"][0]
            pair[arm] = dict(movie=versions[arm], frames=data["frames"], rate=data["rate"],
                             pan=shot["pan"], shake=shot["shake"], sharpness=shot["sharpness"])
    return changes


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("--records", type=Path, help="Use archived records with rebuilt exports")
    args = p.parse_args()
    save(args.root / "movement.json", measure(args.root, read(args.records or args.root / "records.json")))
