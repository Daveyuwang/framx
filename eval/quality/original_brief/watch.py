"""Play the actual published files in sync. Blind pages can be scored separately from model votes."""
import argparse
import base64
import secrets
from pathlib import Path

from framx import agent_settings
from ..ballot import arrange, fingerprint, write_page
from ..models import digest, read, save
from ..self_review.score import require
from .delivery import replay
from .films import AUTHOR, HERE, prepare, setup
from .score import RESULTS

ARMS = ["original", "brief"]


def collection(records):
    split = records["inputs"]["split"]
    require(split in ("test", "canyon"), "Use the held-out films")
    return read(HERE / f"{split}.json")


def movies(records=None):
    records = records if records is not None else read(RESULTS / "records.json")
    cases = collection(records)
    return {k: [case["brief"], r["movie"], r["candidate"]] for k, case in cases.items()
            if (r := records["trials"][k + "-brief"])["status"] == "proposed"}


def rebuild(root, sources, records):
    """Use the archived author decisions and votes. Fail if any preview or export differs."""
    if root.exists() and any(root.iterdir()):
        raise ValueError("Give a new work directory")
    setup(root)
    save(agent_settings.settings_path(), dict(agents={AUTHOR["agent"]: {k: AUTHOR[k] for k in ("model", "effort")}}))
    cases = collection(records)
    keys = movies(records)
    prepare(root, {k: cases[k] for k in keys}, sources, download=True, archive=records["authors"])
    (root / "candidates").mkdir()
    for k in keys:
        name = k + "-brief"
        replay(root, name, cases[k], records["trials"][name],
               root / "cuts" / f"{k}.mp4", root / "candidates" / f"{name}.mp4")


def build(root, target, *, seed=None, preview=False, records=None):
    records = records if records is not None else read(RESULTS / "records.json")
    versions = movies(records)
    cases = collection(records)
    seed = secrets.randbits(48) if seed is None else seed
    keys = list(versions)
    sides = [False] * len(keys) if preview else arrange(keys, seed)
    rows = []
    for key, swap in zip(keys, sides, strict=True):
        brief, *hashes = versions[key]
        reels = []
        files = [root / "cuts" / f"{key}.mp4", root / "candidates" / f"{key}-brief.mp4"]
        for path, sha in zip(files, hashes, strict=True):
            data = path.read_bytes()
            require(digest(data) == sha, f"Different movie for {key}")
            reels.append("data:video/mp4;base64," + base64.b64encode(data).decode("ascii"))
        shape = {"540x960": "tall", "720x720": "square", "960x540": "wide"}[cases[key]["size"]]
        rows.append(dict(case=key, brief=brief, shape=shape, reels=reels[::-1] if swap else reels))
    canyon = records["inputs"]["split"] == "canyon"
    payload = dict(rows=rows, arms=ARMS, reversed=sides, review=True, nps=True, canyon=canyon)
    if preview:
        payload.update(preview=True, verified=True)
    else:
        payload.update(seed=seed, excluded=len(cases) - len(rows), fingerprint=fingerprint(ARMS, versions), overlap=False)
    return write_page(target, payload)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("target", type=Path)
    p.add_argument("--seed", type=int)
    p.add_argument("--preview", action="store_true")
    group = p.add_mutually_exclusive_group()
    group.add_argument("--canyon", action="store_true", help="Use the frozen Grand Canyon study")
    group.add_argument("--current", action="store_true", help="Only show candidates retained after the safety fix")
    p.add_argument("--rebuild", type=Path, metavar="SOURCES", help="Download and verify missing footage for offline replay")
    args = p.parse_args()
    study = RESULTS / "canyon" if args.canyon or args.current else RESULTS
    data = read(study / "records.json")
    if args.current:
        from .recheck import current
        data = current(data, read(study / "current.json"))
    if args.rebuild and not args.current:
        p.error("Use --current to rebuild. See the study guide for frozen renderer revisions.")
    if args.rebuild:
        rebuild(args.root.resolve(), args.rebuild.resolve(), data)
    print(build(args.root.resolve(), args.target, seed=args.seed, preview=args.preview, records=data), "pairs")
