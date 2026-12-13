"""Follow-up on two archived screen demonstrations. See repairs.md before interpreting."""
import argparse
import subprocess
from pathlib import Path

from framx import media, render

from . import archive
from .editorial import interpret
from .models import digest, read, save, trial
from .score import JUDGES, RESULTS

# Half-open output frame window, source start in seconds, framing, narration cue within repair.
WINDOWS = {
    1: (210, 318, 33.0, "crop=640:280:0:514,pad=640:360:0:0:color=0x101010", 3, .73, 3.46),
    3: (792, 864, 184., "crop=1252:942:696:94,pad=1280:1078:14:0:color=0x101010", 13, .06, 1.29),
}
STORED = RESULTS / "editing" / "repairs.json"


def name(n, arm):
    return archive.pairs()[f"product-demo-{n}"]["arms"][arm]


def render_changes(folder, runs):
    folder.mkdir(parents=True, exist_ok=True)
    source = runs.parent / "material" / "screen-recording.mp4"
    for n, (start, end, at, frame, cue, a, b) in WINDOWS.items():
        srt = (runs / name(n, "framx") / "clip.srt").read_text().strip().split("\n\n")
        text = " ".join(srt[cue].splitlines()[2:])
        shot = {"source": str(source.resolve()), "in": at, "out": at + (end-start)/30,
                "filters": frame, "fit": "pad", "background": "#101010", "mute": True}
        tl = dict(size="1920x1080", fps=30, captions=False, video=[shot],
                  subtitles=[dict(start=a, end=b, text=text)],
                  caption_style=dict(size=.75, position=.96, keywords=["Remove"]))
        render.render_timeline(tl, folder / f"part-{n}.mp4", use_defaults=False)


def _ff(*args):
    return subprocess.check_output([media.ffmpeg(), "-nostdin", "-v", "error", *map(str, args)])


def verify(path):
    lines = _ff("-i", path, "-map", "0:v", "-pix_fmt", "yuv420p", "-f", "framemd5", "-")
    frames = [line.rsplit(b",", 1)[1] for line in lines.splitlines() if line and not line.startswith(b"#")]

    def soundtrack(codec):
        return _ff("-i", path, "-map", "0:a", "-c:a", codec, "-f", "hash", "-hash", "sha256", "-").decode().strip()

    return frames, dict(packets=soundtrack("copy"), decoded=soundtrack("pcm_f32le"))


def assemble(root, runs):
    folder = root / "repairs"
    for n, (start, end, *_) in WINDOWS.items():
        original = name(n, "framx")
        prior = runs / original / "clip.mp4"
        record = read(root / "media" / (original+".json"))
        if record["sha256"] != digest(prior.read_bytes()):
            raise ValueError("original changed")
        key = f"repair-{n}"
        target = folder / (key+".mp4")
        splice = (f"[0:v]split=2[a][b];[a]trim=end_frame={start},setpts=PTS-STARTPTS[open];"
                  f"[b]trim=start_frame={end},setpts=PTS-STARTPTS[close];"
                  "[open][1:v][close]concat=n=3:v=1:a=0[v]")
        _ff("-n", "-i", prior, "-i", folder / f"part-{n}.mp4", "-filter_complex", splice, "-map", "[v]",
            "-map", "0:a:0", "-c:a", "copy", "-c:v", "libx264", "-threads", "4", "-qp", "0",
            "-preset", "veryfast", "-pix_fmt", "yuv420p", target)
        before, original_audio = verify(prior)
        after, audio = verify(target)
        changed = [i for i, (a,b) in enumerate(zip(before, after, strict=True)) if a != b]
        if original_audio != audio or len(after) != 900 or not changed or min(changed) < start or max(changed) >= end:
            raise ValueError("failed picture or audio protection")
        meta = media.probe(target)
        if meta["duration"] != record["duration"] or meta["fps"] != 30:
            raise ValueError("duration changed")
        pictures, times = archive.frames(target, meta)
        report = dict(start=start, end=end, frames=len(after), changed=len(changed), first=min(changed), last=max(changed),
                      before=record["sha256"], after=digest(target.read_bytes()), audio=audio, original_audio=original_audio)
        save(folder / f"check-{n}.json", report)
        save(root / "media" / (key+".json"), dict(record, sha256=report["after"], times=times,
             boards=archive.boards(root, key, pictures, times)))
        print(n, len(changed), "changed frames", flush=True)


def cases():
    return {f"{n}-{arm}": dict(task="product-demo", arms={"repair":f"repair-{n}", arm:name(n, arm)})
            for n in WINDOWS for arm in ("framx", "bare")}


def review(root, judge):
    group = cases()
    for i, (case, order) in enumerate(archive.positions(group, 909)):
        prompt, images = archive.packet(root, case, order, group)
        trial(root / "repairs" / judge / f"{i:02}.json", JUDGES[judge], prompt, archive.SCHEMA, images)


def collect(root):
    group = cases()
    checks = {}
    for n in WINDOWS:
        checks[str(n)] = read(root / "repairs" / f"check-{n}.json")
        if checks[str(n)]["after"] != digest((root / "repairs" / f"repair-{n}.mp4").read_bytes()):
            raise ValueError("repair changed")
    records = []
    for i, (case, order) in enumerate(archive.positions(group, 909)):
        prompt, pictures = archive.packet(root, case, order, group)
        ballots = {j:read(root / "repairs" / j / f"{i:02}.json") for j in JUDGES}
        records.append(dict(case=case, sides=order, votes=ballots, prompt=digest(prompt),
                            images=[digest(p) for p in pictures]))
    return dict(checks=checks, comparisons=records)


def score(data):
    choices = {case: {j: "" for j in JUDGES} for case in cases()}
    for n, (start, end, *_) in WINDOWS.items():
        check = data["checks"][str(n)]
        if (check["frames"] != 900 or check["audio"] != check["original_audio"] or check["changed"] != end-start
                or (check["first"], check["last"]) != (start, end-1)):
            raise ValueError("repair exceeds allowed scope")
    for (case, sides), row in zip(archive.positions(cases(), 909), data["comparisons"], strict=True):
        if (row["case"], row["sides"]) != (case, sides):
            raise ValueError("case order changed")
        for judge, model in JUDGES.items():
            rec = row["votes"][judge]
            if (rec["model"] != model or rec["effort"] != "high" or rec["status"] == "blocked"
                    or rec["image_sha256"] != row["images"] or rec["prompt_sha256"] != row["prompt"]
                    or rec.get("tools") or (judge == "opus" and rec["status"] == "answered" and rec["served"] != [model])):
                raise ValueError("judge input mismatch")
            pick = interpret(rec, sides)
            choices[case][judge] += {"repair":"W", "tie":"T", "?":"?"}.get(pick, "L")
    for row in choices.values():
        results = set("".join(row.values()))
        row["joint"] = next(iter(results)) if len(results) == 1 else "?"
    return choices


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("stage", choices=("preview","assemble",*JUDGES,"collect","replay"), nargs="?", default="replay")
    p.add_argument("--root", type=Path, help="working directory from archive.prepare")
    p.add_argument("--runs", type=Path, help="folder containing original benchmark runs")
    p.add_argument("--records", type=Path, default=STORED)
    args = p.parse_args()
    if args.stage != "replay" and not args.root:
        p.error("supply --root for fresh review")
    if args.stage in ("preview","assemble") and not args.runs:
        p.error("supply --runs to render from source")
    if args.stage == "preview":
        render_changes(args.root / "repairs", args.runs)
    elif args.stage == "assemble":
        assemble(args.root, args.runs)
    elif args.stage in JUDGES:
        review(args.root, args.stage)
    else:
        if args.stage == "collect":
            data = collect(args.root)
            save(args.records, dict(data, results=score(data)))
        data = read(args.records)
        if score(data) != data["results"]:
            raise ValueError("inconsistent decisions")
        print(data["results"])
