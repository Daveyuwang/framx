"""The paired rerender and portrait transfer are separate from the original estimates."""
import argparse
import random
from pathlib import Path

from framx import render

from ..models import digest, read, save
from .ballots import judge
from .films import ART, AUTHOR, CASES, HERE, RESULTS, bed, setup, sources
from .run import assignments, freeze, run


def portraits():
    briefs = read(HERE.parent / "briefs.json")
    checks = read(ART)["checks"]
    used = {k for v in CASES.values() for k in v["sources"]}
    pool = sorted(k for k, v in checks.items()
                  if k.split("-")[0] in briefs and k not in used and not v["failure"])
    random.Random(9015).shuffle(pool)
    return {k[:2]: {"brief": briefs[k[:2]], "asset": k} for k in pool[:10]}


def order(cases):
    queue = [(key, "brief", arm) for key in cases for arm in ("plain", "focused")]
    rng = random.Random(9016)
    rng.shuffle(queue)
    return [(*row, rng.choice("AB")) for row in queue]


def lock(root):
    frozen = root / "inputs.json"
    hashes = freeze()
    for filename in ("transfer.py", "transfer.md"):
        hashes[filename] = digest((HERE / filename).read_bytes())
    if frozen.exists() and read(frozen) != hashes:
        raise ValueError("Study code or inputs changed")
    save(frozen, hashes)


def prepare(root, assets):
    cases = portraits()
    files = sources(root, assets, [c["asset"] for c in cases.values()])
    audio = root / "bed.wav"
    if not audio.exists():
        bed(root)
    for key, case in cases.items():
        path = root / "cuts" / f"{key}.mp4"
        record = root / "authors" / f"{key}.json"
        if record.exists():
            if digest(path.read_bytes()) != read(record)["movie"]:
                raise ValueError("Changed first cut")
            continue
        source = files[case["asset"]]
        tl = dict(size="540x960", fps=24, captions=False, loudness=False,
                  video=[dict(source=str(source), mute=True)], audio=[dict(role="music", source=str(audio))])
        path.parent.mkdir(exist_ok=True)
        result = render.render_timeline(tl, path, use_defaults=False)
        info = dict(asset=case["asset"], findings=len(result["clipped"]), movie=digest(path.read_bytes()))
        save(record, info)
        print(key, info["findings"], flush=True)


def replay(root):
    original = read(RESULTS / "records.json")
    for a in assignments():
        name = "-".join(a[:3])
        run(root, a, replay=original["trials"][name])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("--assets", type=Path)
    parser.add_argument("--live", choices=["review", "judge", "replay"], help="allow calls to agent CLIs")
    args = parser.parse_args()
    root = args.root.resolve()
    setup(root)
    lock(root)
    if not args.live:
        prepare(root, args.assets.resolve() if args.assets else None)
    elif args.live == "replay":
        replay(root)
    else:
        control = read(RESULTS / "records.json")["calibration"]
        if not control["passed"]:
            raise ValueError("No valid calibration")
        save(root / "calibration.json", control)
        if args.live == "review":
            print(AUTHOR)
            for a in order(portraits()):
                run(root, a, portraits())
        else:
            judge(root, portraits(), ("brief",))
