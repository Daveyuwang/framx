"""Build the first cuts. See protocol.md for the population and the limitations."""
import argparse
import io
import os
import random
import subprocess
import threading
import wave
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from framx import render, review_agent, review_frames

from ..models import CODEX, digest, fields, read, save

HERE = Path(__file__).parent
CASES = read(HERE / "cases.json")
RESULTS = HERE.parents[1] / "results" / "0.9.1"
ART = RESULTS.with_name("0.9.0") / "trial.json"
AUTHOR = dict(agent="codex", model=CODEX, effort="xhigh")
NUMBER = {"type": "number"}
SHOT = fields(source={"type": "integer"}, start=NUMBER, seconds=NUMBER, fit={"type": "string", "enum": ["crop", "blur"]},
              x=NUMBER, y=NUMBER, zoom_in=NUMBER, zoom_out=NUMBER)
SCHEMA = fields(shots={"type": "array", "items": SHOT}, title=fields(start=NUMBER, end=NUMBER, x=NUMBER, y=NUMBER))
PROMPT = (
    "Make the strongest finished six-second film for the brief. You have three silent 16:9 motion illustrations, "
    "one per row. Each source is six seconds long. Use all three once, in the order that works best. "
    "Pick the best segment of each. Stage the cuts, movement, negative space and title for the target shape. "
    "Return JSON with shots (three objects with source 1..3, start in source seconds, seconds duration 1..4, "
    "fit crop to fill or blur to show all, x,y normalized crop focus, zoom_in and zoom_out as initial and final "
    "scale 1..1.35, 1 for natural framing). Durations must total 6s. Title object with start and end in output "
    "seconds and x,y for the center of a white title on a translucent black backing at 7% of short edge. "
    "Coordinates from top left, keep text in frame. "
)


def setup(root):
    # Never use the editor's real history, preferences or billable API keys.
    root.mkdir(parents=True, exist_ok=True)
    os.environ.update(FRAMX_DATA=str(root / "data"), FRAMX_CACHE=str(root / "cache"))
    for name in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "FRAMX_GEN_API_KEY"):
        os.environ.pop(name, None)


def sources(root, assets=None, keys=None):
    if keys is None:
        keys = sorted({k for c in CASES.values() for k in c["sources"]})
    original = read(ART)
    if not assets:
        for k in keys:
            save(root / "art" / (k + ".json"), original["art"][k])
        subprocess.run(["node", str(HERE.parent / "render.cjs"), str(root), *keys], check=True)
        assets = root / "exports"
    files = {k: assets / (k + ".mp4") for k in keys}
    for k, path in files.items():
        meta = original["checks"][k]
        if meta["failure"] or digest(path.read_bytes()) != meta["sha256"]:
            raise ValueError(f"Unverified source {k}. Check the browser and encoder versions in the 0.9.0 study.")
    return files


def board(paths):
    sample = Image.new("RGB", (1152, 552), "#181818")
    draw = ImageDraw.Draw(sample)
    for row, path in enumerate(paths):
        for i, im in enumerate(review_frames._sample(path, [9, 45, 81, 117], (288, 162), None)):
            x, y = i * 288, row * 184
            draw.text((x + 6, y + 3), f"Source {row+1}   {0.375+1.5*i}s", font=ImageFont.load_default(size=14))
            sample.paste(im, (x, y + 22))
    out = io.BytesIO()
    sample.save(out, format="JPEG", quality=90)
    return out.getvalue()


def bed(root):
    """A quiet, identical stereo bed for checking the delivered mix. It is not part of the ballot."""
    song = root / "bed.wav"
    t = np.arange(48000 * 6) / 48000
    env = .025 * np.sin(t * np.pi / 6) ** 2
    channels = np.column_stack([env * np.sin(2 * np.pi * f * t) for f in (196, 293.665)])
    with wave.open(str(song), "wb") as w:
        w.setparams((2, 2, 48000, 0, "NONE", "NONE"))
        w.writeframes((channels * 32767).astype("<i2").tobytes())
    return song


def timeline(case, paths, data, sound):
    shots = data["shots"]
    if sorted(s["source"] for s in shots) != [1, 2, 3] or abs(sum(s["seconds"] for s in shots) - 6) > .001:
        raise ValueError("Invalid first cut")
    clips = []
    for s in shots:
        end = round(s["start"] + s["seconds"], 6)
        if not (1 <= s["seconds"] <= 4 and end <= 6 and 1 <= min(s["zoom_in"], s["zoom_out"])
                and max(s["zoom_in"], s["zoom_out"]) <= 1.35):
            raise ValueError("Out of bounds")
        clips.append({"source": str(paths[s["source"] - 1]), "in": s["start"], "out": end, "mute": True,
                      "fit": s["fit"], "focus": [s["x"], s["y"]], "zoom": [s["zoom_in"], s["zoom_out"]]})
    t = data["title"]
    title = dict(text=case["title"], start=t["start"], end=t["end"], position=[t["x"], t["y"]],
                 background="#101010BF", size=.07)
    return dict(size=case["size"], fps=24, captions=False, video=clips, overlays=[title], loudness=False,
                audio=[dict(role="music", source=str(sound))])


def prepare(root, files, jobs=1, frozen=None):
    sound = bed(root)
    cuts = root / "cuts"
    cuts.mkdir(exist_ok=True)

    def first(key):
        case = CASES[key]
        paths = [files[k] for k in case["sources"]]
        source = board(paths)
        text = PROMPT + f"Shape {case['size']}. Title {case['title']}. Brief {case['brief']}"
        target = root / "authors" / f"{key}.json"
        identity = dict(prompt=digest(text), image=digest(source), **AUTHOR)
        if frozen is not None:
            save(target, frozen[key])
        if not target.exists():
            answer, stats = review_agent.ask(AUTHOR, text, SCHEMA, source, threading.Event(), 90)
            save(target, dict(identity, answer=answer, stats=stats))
        trial = read(target)
        if any(trial[k] != value for k, value in identity.items()):
            raise ValueError("First-cut inputs changed")
        out = cuts / f"{key}.mp4"
        if out.exists() and "movie" in trial and digest(out.read_bytes()) == trial["movie"]:
            return
        try:
            tl = timeline(case, paths, trial["answer"], sound)
            r = render.render_timeline(tl, out, use_defaults=False)
            result = dict(movie=digest(out.read_bytes()), findings=len(r["clipped"]))
            if "movie" in trial and trial["movie"] != result["movie"]:
                raise ValueError("First cut changed")
        except ValueError as error:
            if "movie" in trial:
                raise
            result = dict(invalid=True)
            print(key, error)
        save(target, dict(trial, **result))
        print(key, "ok" if "movie" in result else "invalid", flush=True)

    queue = list(CASES)
    random.Random(9010).shuffle(queue)
    with ThreadPoolExecutor(jobs) as executor:
        list(executor.map(first, queue))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("--assets", type=Path)
    p.add_argument("--author", action="store_true", help="request new first cuts from Codex")
    p.add_argument("--jobs", type=int, default=1)
    args = p.parse_args()
    root = args.root.resolve()
    setup(root)
    assets = sources(root, args.assets.resolve() if args.assets else None)
    prepare(root, assets, args.jobs, None if args.author else read(RESULTS / "records.json")["authors"])
