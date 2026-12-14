"""Package verified MP4 pairs or play local, unscored reconstructions of the same edits."""
import argparse
import base64
import secrets
import subprocess
from pathlib import Path

from framx import proposals, render, review, review_frames, self_review, timeline

from ..ballot import arrange, fingerprint, write_page
from ..models import digest, read
from ..score import replay, source_hash
from . import films, titles
from .films import CASES, RESULTS, setup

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


def drawings(root):
    """Render each archived source once. Chrome can rasterize the same SVG differently on replay."""
    work = root / "drawings"
    replay(films.ART.parent, work)
    keys = {s for case in CASES.values() for s in case["sources"]}
    keys.update(c["asset"] for c in titles.cases().values())
    subprocess.run(["node", films.HERE.parent / "render.cjs", work, *sorted(keys)], check=True)
    paths = {k: work / "exports" / f"{k}.mp4" for k in keys}
    for k, path in paths.items():
        manifest = read(path.with_suffix(".json"))
        if (manifest["failure"] or manifest["input"] != source_hash(read(work / "art" / f"{k}.json"))
                or manifest["mp4"] != digest(path.read_bytes())):
            raise ValueError(f"Failed to render drawing {k}.")
    return paths


def rebuild(root, assets=None, *, preview=False):
    """Replay the recorded numeric choices. Never call either reviewer or overwrite a study."""
    if root.exists() and any(root.iterdir()):
        raise ValueError("Give an empty work directory.")
    setup(root)
    authors = read(RESULTS / "records.json")["authors"]
    templates = titles.cases()
    sound = films.bed(root)
    paths = drawings(root) if preview else films.sources(root, assets)
    for group, name, key, _, _, trial in entries():
        folder = root / group
        video = folder / "cuts" / f"{key}.mp4"
        target = folder / "candidates" / f"{name}.mp4"
        if not video.exists():
            if group == "study":
                case = CASES[key]
                tl = films.timeline(case, [paths[k] for k in case["sources"]], authors[key]["answer"], sound)
            else:
                item = templates[key]
                tl = titles.template(item, paths[item["asset"]], sound)
            render.render_timeline(tl, video, use_defaults=False)
        if not preview and digest(video.read_bytes()) != trial["movie"]:
            raise ValueError(f"First cut changed for {key}.")
        rec = review.record(video)
        n = timeline.normalize(rec["request"])
        frames = review_frames.pick(n)
        delta, _ = self_review.edit(trial["calls"][0]["answer"], self_review.choices(n, frames), frames, rec["request"], n)
        render.render_timeline(proposals.revised(rec["request"], delta), target, use_defaults=False,
                               reuse_from=(video, rec))


def build(root, target, seed=None, *, preview=False):
    records = movies()
    seed = secrets.randbits(48) if seed is None else seed
    keys = list(records)
    sides = [False] * len(keys) if preview else arrange(keys, seed)
    rows = []
    verified = True
    for case, swap in zip(keys, sides, strict=True):
        group, name = case.split("-", 1)
        key = name.split("-")[0]
        paths = [root / group / "cuts" / f"{key}.mp4", root / group / "candidates" / f"{name}.mp4"]
        reels = []
        for path, checksum in zip(paths, records[case][1:], strict=True):
            data = path.read_bytes()
            if digest(data) != checksum:
                if not preview:
                    raise ValueError(f"Export mismatch for {case}. Check renderer and font versions.")
                verified = False
            reels.append("data:video/mp4;base64," + base64.b64encode(data).decode("ascii"))
        size = CASES[key]["size"] if group == "study" else "960x540"
        shape = {"540x960": "tall", "720x720": "square", "960x540": "wide"}[size]
        rows.append(dict(case=case, brief=records[case][0], shape=shape, reels=reels[::-1] if swap else reels))
    payload = dict(rows=rows, arms=ARMS, reversed=sides, review=True)
    if preview:
        payload.update(preview=True, verified=verified)
    else:
        total = sum(len(cases) for cases in read(RESULTS / "delivery.json").values())
        payload.update(seed=seed, excluded=total - len(rows), fingerprint=fingerprint(ARMS, records), overlap=False)
    return write_page(target, payload)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("target", type=Path)
    p.add_argument("--seed", type=int)
    p.add_argument("--preview", action="store_true", help="show both versions with labels and disable voting")
    p.add_argument("--rebuild", action="store_true", help="recreate the exports in an empty work directory")
    p.add_argument("--assets", type=Path, help="use already-rendered motion sources with --rebuild")
    args = p.parse_args()
    root = args.root.resolve()
    if args.assets and not args.rebuild:
        p.error("--assets requires --rebuild.")
    if args.preview and args.seed is not None:
        p.error("--seed is for blind ballots only.")
    try:
        if args.rebuild:
            rebuild(root, args.assets.resolve() if args.assets else None, preview=args.preview and not args.assets)
        print(build(root, args.target, args.seed, preview=args.preview), "preview pairs" if args.preview else "verified pairs")
    except (OSError, ValueError) as exc:
        p.error(str(exc))
