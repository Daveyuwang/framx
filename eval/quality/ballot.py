"""Build an offline, self-contained human ballot from anonymous final exports."""
import argparse
import base64
import json
import random
import secrets
from pathlib import Path
from urllib.parse import quote

from .models import digest, read
from .study import ARMS, HERE, BRIEFS, OVERLAP


def arrange(usable, seed):
    if not usable:
        raise ValueError("No complete pairs.")
    if type(seed) is not int or abs(seed) >= 2**53:
        raise ValueError("Use an integer seed that a browser can represent exactly.")
    rng = random.Random(seed)
    rng.shuffle(usable)
    sides = [i % 2 for i in range(len(usable))]
    if rng.randrange(2):
        sides = [1 - side for side in sides]
    rng.shuffle(sides)
    return sides


def write_page(target, payload):
    # No raw SVG, model text or remote assets in the page.
    data = json.dumps(payload, ensure_ascii=False).replace("<", r"\u003c")
    template = (HERE / "ballot.html").read_text()
    if payload.get("sound"):
        template = template.replace("media-src data:", "media-src file:")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(template.replace("__BALLOT__", data), encoding="utf-8")
    return len(payload["rows"])


def fingerprint(arms, movies):
    """Bind each ballot to the exact requests, files and contrast without storing the films in a vote."""
    return digest(json.dumps([arms, movies], ensure_ascii=False, sort_keys=True))


def shots(checks, arms, include_overlap):
    if len(set(arms)) != 2 or len(arms) != 2 or set(arms) - set(ARMS):
        raise ValueError("choose two different arms")
    cases = {**BRIEFS, **(OVERLAP if include_overlap else {})}
    return {k: [brief, *[checks[f"{k}-{a}"]["sha256"] for a in arms]] for k, brief in cases.items()
            if all(not checks[f"{k}-{a}"]["failure"] for a in arms)}


def edits(media):
    from .archive import TASKS, pairs
    return {k: [TASKS[v["task"]]["brief"], *[media[v["arms"][arm]]["sha256"] for arm in ("bare", "framx")]]
            for k, v in pairs().items()}


def build(root, target, *, seed=None, include_overlap=False, left="base", right="full"):
    checks = read(root / "checks.json")
    arms = [left, right]
    movies = shots(checks, arms, include_overlap)
    seed = seed if seed is not None else secrets.randbits(48)
    usable = list(movies)
    sides = arrange(usable, seed)
    rows = []
    for k, swap in zip(usable, sides, strict=True):
        reels = []
        for arm in ([right, left] if swap else [left, right]):
            name = f"{k}-{arm}"
            data = (root / "exports" / f"{name}.mp4").read_bytes()
            if digest(data) != checks[name]["sha256"]:
                raise ValueError(f"Movie changed: {name}")
            reels.append("data:video/mp4;base64," + base64.b64encode(data).decode("ascii"))
        rows.append(dict(case=k, brief=movies[k][0], reels=reels))
    total = len(BRIEFS) + (len(OVERLAP) if include_overlap else 0)
    payload = dict(rows=rows, arms=arms, reversed=sides, seed=seed, excluded=total - len(rows),
                   fingerprint=fingerprint(arms, movies), overlap=include_overlap)
    return write_page(target, payload)


def editing(root, target, runs, seed=None):
    """A local ballot with the original sound. Never copy the benchmark videos into the repository."""
    from .archive import pairs
    seed = seed if seed is not None else secrets.randbits(48)
    cases = pairs()
    arms = ["bare", "framx"]
    movies = edits({n: read(root / "media" / (n+".json")) for row in cases.values() for n in row["arms"].values()})
    keys = list(cases)
    sides = arrange(keys, seed)
    folder = target.with_name(target.stem + "-media")
    if target.exists() or folder.exists():
        raise FileExistsError(target)
    rows, links = [], []
    for i, (key, swap) in enumerate(zip(keys, sides, strict=True)):
        reels = []
        for j, arm in enumerate(arms):
            name = cases[key]["arms"][arm]
            path = (runs / name / "clip.mp4").resolve()
            if digest(path.read_bytes()) != movies[key][j+1]:
                raise ValueError(f"Movie changed: {name}")
            label = f"{i:02}-{'AB'[j ^ swap]}.mp4"
            links.append((folder / label, path))
            reels.append(quote(folder.name) + "/" + label)
        rows.append(dict(case=key, brief=movies[key][0], reels=reels[::-1] if swap else reels))
    folder.mkdir(parents=True)
    for link, source in links:
        link.symlink_to(source)
    return write_page(target, dict(rows=rows, arms=arms, reversed=sides, seed=seed, sound=True, excluded=0,
                                   fingerprint=fingerprint(arms, movies)))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path)
    cli.add_argument("target", type=Path)
    cli.add_argument("--seed", type=int)
    cli.add_argument("--editing-runs", type=Path, help="build a separate ballot from the original 0.4.0 run directories")
    cli.add_argument("--include-overlap", action="store_true")
    cli.add_argument("--left", default="base")
    cli.add_argument("--right", default="full")
    args = cli.parse_args()
    runs = vars(args).pop("editing_runs")
    if runs and (args.include_overlap or (args.left, args.right) != ("base", "full")):
        cli.error("the archive uses only held-out bare and framx pairs")
    total = editing(args.root, args.target, runs, args.seed) if runs else build(**vars(args))
    print(total, "complete pairs")
