"""Package the actual recommended MP4 pairs. No remote model or voice analysis required."""
import argparse
import base64
import secrets
from pathlib import Path

from framx import proposals, render, review, review_frames, self_review, timeline

from ..ballot import arrange, fingerprint, write_page
from ..models import digest, read
from . import titles
from .films import CASES, RESULTS, prepare, setup, sources

ARMS = ["original", "reviewed"]


def entries():
    delivery = read(RESULTS / "delivery.json")
    for group, cases, source in [("study", CASES, "records"), ("titles", titles.cases(), "titles")]:
        trials = read(RESULTS / f"{source}.json")["trials"]
        for name, result in delivery[group].items():
            if result["decision"] == "proposed":
                key, goal, _ = name.split("-")
                yield (group, name, key, goal, cases[key][goal], trials[name])


def movies():
    return {f"{group}-{name}": [brief, r["movie"], r["candidate"]]
            for group, name, _, _, brief, r in entries()}


def rebuild(root, assets):
    """Apply the frozen numeric edits to the frozen cuts. Reject a different delivery at packaging."""
    study = root / "study"
    setup(study)
    prepare(study, sources(study, assets), frozen=read(RESULTS / "records.json")["authors"])
    setup(root / "titles")
    titles.prepare(root / "titles", assets)
    for group, name, key, _, _, trial in entries():
        folder = root / group
        setup(folder)
        video = folder / "cuts" / f"{key}.mp4"
        target = folder / "candidates" / f"{name}.mp4"
        if target.exists():
            continue
        rec = review.record(video)
        n = timeline.normalize(rec["request"])
        frames = review_frames.pick(n)
        delta, _ = self_review.edit(trial["calls"][0]["answer"], self_review.choices(n, frames), frames, rec["request"], n)
        render.render_timeline(proposals.revised(rec["request"], delta), target, use_defaults=False,
                               reuse_from=(video, rec))


def build(root, target, seed=None):
    records = movies()
    seed = secrets.randbits(48) if seed is None else seed
    keys = list(records)
    sides = arrange(keys, seed)
    rows = []
    for case, swap in zip(keys, sides, strict=True):
        group, name = case.split("-", 1)
        key = name.split("-")[0]
        paths = [root / group / "cuts" / f"{key}.mp4", root / group / "candidates" / f"{name}.mp4"]
        reels = []
        for path, checksum in zip(paths, records[case][1:], strict=True):
            data = path.read_bytes()
            if digest(data) != checksum:
                raise ValueError(f"Export mismatch for {case}. Check renderer and font versions.")
            reels.append("data:video/mp4;base64," + base64.b64encode(data).decode("ascii"))
        size = CASES[key]["size"] if group == "study" else "960x540"
        shape = {"540x960": "tall", "720x720": "square", "960x540": "wide"}[size]
        rows.append(dict(case=case, brief=records[case][0], shape=shape, reels=reels[::-1] if swap else reels))
    total = sum(len(cases) for cases in read(RESULTS / "delivery.json").values())
    payload = dict(rows=rows, arms=ARMS, reversed=sides, seed=seed, excluded=total - len(rows),
                   fingerprint=fingerprint(ARMS, records), overlap=False, review=True)
    return write_page(target, payload)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("target", type=Path)
    p.add_argument("--seed", type=int)
    p.add_argument("--rebuild", action="store_true", help="recreate the exports in an empty work directory")
    p.add_argument("--assets", type=Path, help="use already-rendered motion sources with --rebuild")
    args = p.parse_args()
    root = args.root.resolve()
    if args.rebuild:
        if root.exists() and any(root.iterdir()):
            p.error("Give an empty work directory for --rebuild.")
        rebuild(root, args.assets.resolve() if args.assets else None)
    print(build(root, args.target, args.seed), "pairs")
