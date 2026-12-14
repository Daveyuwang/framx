"""A controlled exercise on the renderer's out-of-the-box title placement."""
import argparse
import random
from pathlib import Path

from framx import render

from ..models import digest, read, save
from .ballots import judge
from .films import ART, HERE, RESULTS, bed, setup, sources
from .run import freeze, run

NAMES = {"03": "DAYBREAK", "07": "SECONDS", "01": "NIGHT LINE", "12": "最后一晚", "08": "夜读", "06": "越过雪山"}


def cases():
    briefs = read(HERE.parent / "briefs.json")
    pool = sorted(k for k, v in read(ART)["checks"].items()
                  if k.endswith("-full") and k[:2] in briefs and not v["failure"])
    random.Random(9017).shuffle(pool)
    result = {}
    for asset in pool[:6]:
        key = asset[:2]
        title = NAMES[key]
        addition = f" Give the film the title {title}." if title.isascii() else f"片名是「{title}」。"
        result[key] = dict(asset=asset, brief=briefs[key] + addition, title=title)
    return result


def order():
    rng = random.Random(9018)
    return [(key, "brief", "focused", rng.choice("AB")) for key in cases()]


def template(item, source, sound):
    return dict(size="960x540", fps=24, captions=False, loudness=False, audio=[dict(role="music", source=str(sound))],
                video=[dict(source=str(source), mute=True)], overlays=[dict(text=item["title"])])


def prepare(root, assets):
    items = cases()
    shots = sources(root, assets, [v["asset"] for v in items.values()])
    sound = root / "bed.wav"
    if not sound.exists():
        bed(root)
    (root / "cuts").mkdir(exist_ok=True)
    for key, item in items.items():
        path = root / "cuts" / f"{key}.mp4"
        record = root / "authors" / f"{key}.json"
        if record.exists():
            if digest(path.read_bytes()) != read(record)["movie"]:
                raise ValueError("Changed template")
            continue
        tl = template(item, shots[item["asset"]], sound)
        result = render.render_timeline(tl, path, use_defaults=False)
        save(record, dict(asset=item["asset"], findings=len(result["clipped"]), movie=digest(path.read_bytes())))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("--assets", type=Path)
    parser.add_argument("--live", action="store_true", help="run reviews and blind votes through the CLIs")
    args = parser.parse_args()
    root = args.root.resolve()
    setup(root)
    hashes = freeze()
    for filename in ("titles.md", "titles.py"):
        hashes[filename] = digest((HERE / filename).read_bytes())
    config = root / "inputs.json"
    if config.exists() and read(config) != hashes:
        raise ValueError("Changed template test")
    save(config, hashes)
    prepare(root, args.assets.resolve() if args.assets else None)
    if args.live:
        control = read(RESULTS / "records.json")["calibration"]
        if not control["passed"]:
            raise ValueError("Calibration failed")
        save(root / "calibration.json", control)
        for row in order():
            run(root, row, cases())
        judge(root, cases(), ("brief",))
