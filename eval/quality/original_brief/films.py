"""Prepare fixed footage and render one untouched cut per original request."""
import argparse
import io
import random
import subprocess
import threading
from pathlib import Path
from urllib.request import urlopen

from PIL import Image, ImageDraw, ImageFont

from framx import media, render, review_agent, review_frames
from ..models import digest, fields, read, save
from ..self_review.films import AUTHOR, NUMBER, SHOT, bed, setup

HERE = Path(__file__).parent
SPLITS = ("dev", "test", "canyon", "ridge", "camera", "neutral")
SOURCES = read(HERE / "sources.json")
CANYON = read(HERE / "canyon-sources.json")
CATALOG = SOURCES | CANYON | read(HERE / "ridge-sources.json") | read(HERE / "camera-sources.json")
TITLE = fields(start=NUMBER, end=NUMBER, x=NUMBER, y=NUMBER)


def verified(directory, key, download):
    path, item = directory / f"{key}.mp4", CATALOG[key]
    if not path.exists() and download:
        path.parent.mkdir(parents=True, exist_ok=True)
        with urlopen(item["url"], timeout=60) as response:
            data = response.read(60_000_000)
        if digest(data) != item["sha256"]:
            raise ValueError(f"Unexpected download for {key}")
        path.write_bytes(data)
    if digest(path.read_bytes()) != item["sha256"]:
        raise ValueError(f"Wrong footage for {key}")
    return path


def source(root, directory, key, download=False):
    path = verified(directory, key, download)
    out = root / "takes" / f"{key}.mp4"
    out.parent.mkdir(exist_ok=True)
    start = CATALOG[key]["seconds"] / 2 - 4
    if not out.exists():
        subprocess.run([media.ffmpeg(), "-nostdin", "-v", "error", "-xerror", "-ss", f"{start:.3f}", "-i", str(path),
                        "-map", "0:V:0", "-an", "-vf", "fps=24,scale=960:540:flags=lanczos,setsar=1",
                        "-frames:v", "192", "-c:v", "libx264", "-threads", "2", "-crf", "17", "-pix_fmt", "yuv420p",
                        "-map_metadata", "-1", str(out)], check=True)
    if abs(media.probe(out)["duration"] - 8) > .01:
        raise ValueError(f"Invalid duration for {key}")
    return out


def board(paths):
    image = Image.new("RGB", (1024, 332 * len(paths)), "#181818")
    draw, font = ImageDraw.Draw(image), ImageFont.load_default(size=14)
    for row, path in enumerate(paths):
        for i, frame in enumerate(review_frames._sample(path, range(12, 192, 24), (256, 144), None)):
            x, y = i % 4 * 256, (2 * row + i // 4) * 166
            draw.text((x + 6, y + 3), f"Source {row+1}  {i+.5}s", font=font)
            image.paste(frame, (x, y + 22))
    buf = io.BytesIO()
    image.save(buf, format="JPEG", quality=90)
    return buf.getvalue()


def assignment(case):
    count, title = len(case["sources"]), case["title"]
    seconds = "exactly six seconds" if count == 1 else "1 to 5 seconds each, total exactly 6 seconds"
    text = (
        f"Make the strongest six-second finished film for this brief. Shape {case['size']}. "
        f"Use each silent 16:9 source once. Each source is 8 seconds long. Choose the best segment, order, "
        "timing, framing and camera movement. JSON shots, each with source (integer starting at 1), start "
        f"(seconds into that source), seconds ({seconds}), fit (crop to fill or blur to show all), "
        "x,y (normalized focus from top left), zoom_in and zoom_out (initial and final scale 1..1.35, 1 natural). "
    )
    schema = {"shots": {"type": "array", "items": SHOT}}
    if title and case.get("design"):
        text += (f"Compose the white title {title}. Choose start and end in output seconds, x and y for its "
                 "normalized center, size as a fraction of the short side (.045 to .15), backing (true for a "
                 "translucent black box, false for a thin outline), fade in and out (0 to .5 seconds each). "
                 "Keep it readable. ")
        schema["title"] = fields(start=NUMBER, end=NUMBER, x=NUMBER, y=NUMBER, size=NUMBER,
                                 backing={"type": "boolean"}, fade=NUMBER)
    elif title:
        text += (f"Place the white title {title} on a translucent black backing, 7% of the short side. "
                 "Give title with start and end in output seconds, x and y for the normalized center. Keep it readable. ")
        schema["title"] = TITLE
    return text + "Brief\n" + case["brief"], fields(**schema)


def timeline(case, paths, data, sound):
    if case["kind"] == "default":
        start = case.get("start", 1)
        return dict(size=case["size"], fps=24, captions=False, loudness=False,
                    video=[{"source": str(paths[0]), "in": start, "out": round(start + 6, 6),
                            "focus": [.5, .5], "mute": True}],
                    overlays=[dict(text=case["title"], start=0, end=6)] if case["title"] else [],
                    audio=[dict(role="music", source=str(sound))])
    shots = data["shots"]
    if (sorted(s["source"] for s in shots) != list(range(1, len(paths) + 1))
            or abs(sum(s["seconds"] for s in shots) - 6) > .001):
        raise ValueError("The first edit does not use the requested material or duration.")
    clips = []
    for s in shots:
        end = round(s["start"] + s["seconds"], 6)
        if (s["seconds"] < 1 or not 0 <= s["start"] < end <= 8 or
                not all(1 <= s[z] <= 1.35 for z in ("zoom_in", "zoom_out"))):
            raise ValueError("Invalid trim or zoom.")
        clips.append({"source": str(paths[s["source"] - 1]), "in": s["start"], "out": end, "mute": True,
                      "fit": s["fit"], "focus": [s["x"], s["y"]], "zoom": [s["zoom_in"], s["zoom_out"]]})
    layers = []
    if case["title"]:
        t = data["title"]
        layers.append(dict(text=case["title"], start=t["start"], end=t["end"],
                           position=[t["x"], t["y"]], size=.07, background="#101010BF"))
        if case.get("design"):
            if not (.045 <= t["size"] <= .15 and 0 <= t["fade"] <= .5 and type(t["backing"]) is bool):
                raise ValueError("Invalid title design")
            layers[0].update(size=t["size"], fade=t["fade"], background="#101010BF" if t["backing"] else None)
    return dict(size=case["size"], fps=24, captions=False, loudness=False, video=clips, overlays=layers,
                audio=[dict(role="music", source=str(sound))])


def prepare(root, cases, directory, *, download=False, archive=None):
    setup(root)
    # Rewriting the same WAV on resume would invalidate render records for completed cases.
    song = root / "bed.wav"
    if not song.exists():
        song = bed(root)
    (root / "cuts").mkdir(exist_ok=True)
    queue = list(cases)
    random.Random(9020).shuffle(queue)
    for key in queue:
        case = cases[key]
        paths = [source(root, directory, k, download) for k in case["sources"]]
        identity = dict(files=[digest(p.read_bytes()) for p in paths], brief=digest(case["brief"]))
        target = root / "authors" / f"{key}.json"
        movie = root / "cuts" / f"{key}.mp4"
        if archive is not None:
            if target.exists() and read(target) != archive[key]:
                raise ValueError("Refusing to replace a completed first cut")
            save(target, archive[key])
        if case["kind"] != "default":
            prompt, schema = assignment(case)
            sheet = board(paths)
            identity.update(prompt=digest(prompt), sheet=digest(sheet), schema=schema, **AUTHOR)
            if not target.exists():
                try:
                    ans, stats = review_agent.ask(AUTHOR, prompt, schema, sheet, threading.Event(), 90)
                except ValueError as exc:
                    if not str(exc).startswith("Review timed out"):
                        raise
                    save(target, dict(identity, timeouts=[90]))
                else:
                    save(target, dict(identity, answer=ans, stats=stats))
        result = read(target) if target.exists() else identity
        if any(result[k] != v for k, v in identity.items()):
            raise ValueError("First-cut inputs changed")
        if result.get("timeouts"):
            print(key, "missing first cut", flush=True)
            continue
        if movie.exists() and result.get("movie") == digest(movie.read_bytes()):
            continue
        try:
            tl = timeline(case, paths, result.get("answer"), song)
            rendered = render.render_timeline(tl, movie, use_defaults=False)
        except (ValueError, KeyError, TypeError) as exc:
            if "movie" in result:
                raise
            print(key, "invalid", exc, flush=True)
            save(target, dict(result, invalid=True))
            continue
        value = digest(movie.read_bytes())
        if "movie" in result and value != result["movie"]:
            raise ValueError(f"Different first render for {key}")
        save(target, dict(result, movie=value, findings=len(rendered["clipped"])))
        print(key, case["kind"], "ok", len(rendered["clipped"]), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("split", choices=SPLITS)
    parser.add_argument("sources", type=Path)
    parser.add_argument("--download", action="store_true")
    parser.add_argument("--replay", type=Path)
    args = parser.parse_args()
    prepare(args.root.resolve(), read(HERE / f"{args.split}.json"), args.sources.resolve(), download=args.download,
            archive=read(args.replay)["authors"] if args.replay else None)
