"""Build an offline, self-contained human ballot from anonymous final exports."""
import argparse
import base64
import json
import random
import secrets
from pathlib import Path

from .models import digest, read
from .study import HERE, BRIEFS, OVERLAP


def build(root, target, *, seed=None, include_overlap=False, left="base", right="full"):
    if left == right or {left, right} - {"base", "timing", "match", "full"}:
        raise ValueError("choose two different arms")
    checks = read(root / "checks.json")
    cases = {**BRIEFS, **(OVERLAP if include_overlap else {})}
    seed = seed if seed is not None else secrets.randbits(48)
    rng = random.Random(seed)
    usable = [k for k in cases if all(not checks[f"{k}-{a}"]["failure"] for a in [left, right])]
    if not usable:
        raise ValueError("No complete pairs.")
    rng.shuffle(usable)
    sides = [i % 2 for i in range(len(usable))]
    if rng.randrange(2):
        sides = [1 - side for side in sides]
    rng.shuffle(sides)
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
    # No raw SVG, author output, model text or external assets in the page.
    html = (HERE / "ballot.html").read_text().replace("__BALLOT__", json.dumps(payload, ensure_ascii=False).replace("<", r"\u003c"))
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(html, encoding="utf-8")
    return len(rows)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path)
    cli.add_argument("target", type=Path)
    cli.add_argument("--seed", type=int)
    cli.add_argument("--include-overlap", action="store_true")
    cli.add_argument("--left", default="base")
    cli.add_argument("--right", default="full")
    args = cli.parse_args()
    print(build(**vars(args)), "complete pairs")
