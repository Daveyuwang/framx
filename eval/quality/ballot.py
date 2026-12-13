"""Build an offline, self-contained human ballot from anonymous final exports."""
import argparse
import base64
import json
import random
import secrets
from pathlib import Path
from urllib.parse import quote

from .models import digest, read
from .study import HERE, BRIEFS, OVERLAP


def arrange(usable, seed):
    if not usable:
        raise ValueError("No complete pairs.")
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


def build(root, target, *, seed=None, include_overlap=False, left="base", right="full"):
    if left == right or {left, right} - {"base", "timing", "match", "full"}:
        raise ValueError("choose two different arms")
    checks = read(root / "checks.json")
    cases = {**BRIEFS, **(OVERLAP if include_overlap else {})}
    seed = seed if seed is not None else secrets.randbits(48)
    usable = [k for k in cases if all(not checks[f"{k}-{a}"]["failure"] for a in [left, right])]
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
        rows.append(dict(case=k, brief=cases[k], reels=reels))
    payload = dict(rows=rows, arms=[left, right], reversed=sides, seed=seed, excluded=len(cases) - len(rows))
    return write_page(target, payload)


def editing(root, target, runs, seed=None):
    """A local ballot with the original sound. Never copy the benchmark videos into the repository."""
    from .archive import TASKS, pairs
    seed = seed if seed is not None else secrets.randbits(48)
    cases = pairs()
    keys = list(cases)
    sides = arrange(keys, seed)
    folder = target.with_name(target.stem + "-media")
    if target.exists() or folder.exists():
        raise FileExistsError(target)
    rows, links = [], []
    for i, (key, swap) in enumerate(zip(keys, sides, strict=True)):
        reels = []
        for j, arm in enumerate(("bare", "framx")):
            name = cases[key]["arms"][arm]
            path = (runs / name / "clip.mp4").resolve()
            if digest(path.read_bytes()) != read(root / "media" / (name+".json"))["sha256"]:
                raise ValueError(f"Movie changed: {name}")
            label = f"{i:02}-{'AB'[j ^ swap]}.mp4"
            links.append((folder / label, path))
            reels.append(quote(folder.name) + "/" + label)
        rows.append(dict(case=key, brief=TASKS[cases[key]["task"]]["brief"], reels=reels[::-1] if swap else reels))
    folder.mkdir(parents=True)
    for link, source in links:
        link.symlink_to(source)
    return write_page(target, dict(rows=rows, arms=["bare", "framx"], reversed=sides, seed=seed, sound=True, excluded=0))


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
