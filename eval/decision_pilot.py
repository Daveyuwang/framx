"""Three bounded model decisions on frozen, path-free evidence. Optional local CLI."""

import argparse
import json
import os
import random
import subprocess
import tempfile
import time
from pathlib import Path

from framx import creative, render

if __package__:
    from .revision_bench import read, save, validate
else:
    from revision_bench import read, save, validate

MODEL = "gpt-6.3-astra"
ARMS = ["sampled", "framx", "examples"]
BRIEFS = {
    "paris": "Dreamlike Paris street. Three shots, end on the rain. A reflection, B street, C sky turns, D still lamp.",
    "mono": "Product commercial. Show what turns and finish with the full speaker. A dial, B grille, C controls, D wide speaker.",
    "demo": "Screen recording. Teach the shortcut from a long cut to a shorter cut. A overview, B remove, C preview, D save.",
}


def instruction(root, arm):
    obs = read(root / "observations.json")
    tasks = read(root / "tasks.json")
    lines = [
        "Single closed-book quiz. No tools, files, commands or network. Self-review once then output JSON only.",
        "Decide each revision. A accept, R reject for likely unintended change, U uncertain. One letter per row in order.",
        "T = trim head 1.25s, preserve retained stereo mix. O = add picture mark at 0.5-1.5s only, preserve mix.",
        "Rows contain ID, request and sampled [track,start,end] changes on the new clock (2 fps, 0.5s RMS bins, trim offset applied). Empty means no sampled difference. Consider possible codec noise.",
    ]
    if arm != "sampled":
        lines.append(
            "Also shown: framx verification and events from all video frames and 20ms audio blocks. Treat the report as fallible."
        )
    keys = [k for k, v in tasks.items() if v["before"] in ("b0.mp4", "b1.mp4", "b2.mp4")]
    for key in keys:
        arms = obs[key]["arms"]
        edit = "T" if tasks[key]["rules"]["require"][0]["op"] == "trim_head" else "O"
        row = [key, edit, arms["sampled"]["events"]]
        if arm != "sampled":
            row.extend([arms["framx"]["verdict"], arms["framx"]["events"]])
        lines.append(json.dumps(row, separators=(",", ":")))
    lines.append(
        "Separate creative task. For each brief choose exactly three different shots in playback order. Return three letters e.g. BCA. All choices fit within 15 seconds."
    )
    if arm != "sampled":
        tools = creative.discover("3D", examples=False)["tools"]
        lines.append(
            "Local discovery (no action needed): "
            + ", ".join(
                t["name"] + " " + t["status"]
                for t in tools
                if t["name"] in ["Blender", "FFmpeg", "Python", "numpy", "bpy"]
            )
        )
    for name, brief in BRIEFS.items():
        lines.append(name + " " + brief)
        if arm == "examples":
            ex = creative.discover(brief)["example"]
            lines.append("Optional production example. " + ex["idea"] + " " + ex["check"])
    return keys, "\n".join(lines)


def ask(root, arm):
    keys, prompt = instruction(root, arm)
    folder = root / "pilot" / arm
    folder.mkdir(parents=True, exist_ok=False)
    (folder / "prompt.txt").write_text(prompt)
    fields = {
        "decisions": {"type": "array", "items": {"type": "string", "enum": ["A", "R", "U"]}},
        **{name: {"type": "string"} for name in BRIEFS},
    }
    schema = dict(type="object", properties=fields, required=list(fields), additionalProperties=False)
    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path(tmp)
        save(cwd / "schema.json", schema)
        args = [
            "codex",
            "exec",
            "--ephemeral",
            "--ignore-user-config",
            "--skip-git-repo-check",
            "--sandbox",
            "read-only",
            "-m",
            MODEL,
            "-c",
            'model_reasoning_effort="xhigh"',
            "--json",
            "--output-schema",
            "schema.json",
            "-o",
            "answer.json",
            "-",
        ]
        start = time.monotonic()
        try:
            env = os.environ.copy()
            env.pop("OPENAI_API_KEY", None)
            p = subprocess.run(
                args, input=prompt, cwd=cwd, env=env, text=True, capture_output=True, timeout=110
            )
        except (subprocess.TimeoutExpired, OSError) as error:
            save(
                folder / "run.json",
                dict(status="timeout" if isinstance(error, subprocess.TimeoutExpired) else "blocked"),
            )
            return
        info = dict(seconds=round(time.monotonic() - start, 2), model=MODEL, effort="xhigh", status="blocked")
        events = [json.loads(s) for s in p.stdout.splitlines() if s.startswith("{")]
        for event in events:
            if event.get("usage"):
                info["usage"] = event["usage"]
        if p.returncode or not (cwd / "answer.json").is_file():
            err = [e.get("message", "") for e in events if e.get("type") == "error"]
            (folder / "error.txt").write_text(p.stderr[-1500:] + "\n" + "\n".join(err)[-600:])
        elif any(
            e.get("item", {}).get("type")
            in ("command_execution", "mcp_tool_call", "web_search", "file_change")
            for e in events
        ):
            info["status"] = "unexpected tool use"
        else:
            info["status"] = "invalid"
            try:
                a = read(cwd / "answer.json")
                if len(a["decisions"]) == len(keys) and all(x in ("A", "R", "U") for x in a["decisions"]):
                    info.update(
                        status="answered",
                        decisions=dict(zip(keys, a["decisions"])),
                        shots={n: a[n] for n in BRIEFS},
                    )
            except (ValueError, KeyError, TypeError):
                pass
        save(folder / "run.json", info)
        print(arm, info["status"], info["seconds"], flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("step", choices=["ask", "score"])
    p.add_argument("folder", type=Path)
    args = p.parse_args()
    root = args.folder.resolve()
    validate(root)
    if args.step == "ask":
        order = ARMS.copy()
        random.Random(731).shuffle(order)
        for arm in order:
            ask(root, arm)
            if read(root / "pilot" / arm / "run.json")["status"] == "blocked":
                break
    else:
        score(root)


def menu():
    repo = Path(__file__).resolve().parents[1]
    mat = repo / ".plans/milestone-2/material"
    court = repo / ".plans/paris-after-rain/original/courtyard.mp4"
    roof = repo / "showcase/Overhead-Paris.mp4"

    def take(p, a, b, **kw):
        return {"source": str(p), "in": a, "out": b, "mute": True, "fit": "crop", **kw}

    return {
        "paris": dict(
            A=take(court, 9.5, 12, focus=[0.5, 1], zoom=[1.5, 1.5]),
            B=take(court, 1.1, 3.3),
            C=take(roof, 0.2, 10.9, speed=1.45),
            D=take(court, 0, 1.75, focus=[1, 0.3], zoom=[2, 2]),
        ),
        "mono": {
            k: take(mat / "dial.mp4", a, b)
            for k, a, b in [("A", 0, 2.5), ("B", 2.5, 4.75), ("C", 4.75, 8), ("D", 8, 12)]
        },
        "demo": {
            k: take(mat / "demo.mp4", a, b)
            for k, a, b in [("A", 0, 1), ("B", 1, 3.25), ("C", 4.5, 8.33), ("D", 8.33, 11)]
        },
    }


def score(root):
    truth = read(root / "truth.json")
    report = {}
    for arm in ARMS:
        path = root / "pilot" / arm / "run.json"
        data = read(path) if path.is_file() else dict(status="not run")
        report[arm] = data
        if data["status"] != "answered":
            continue
        expected = {k for k, row in truth.items() if row["source"] < 3}
        if data["decisions"].keys() != expected:
            raise ValueError("Missing or extra pilot decisions")
        rows = [(truth[k]["onset"] is not None, x) for k, x in data["decisions"].items()]
        data["correct"] = sum(answer == ("R" if bad else "A") for bad, answer in rows)
        data["unsafe"] = sum(bad and answer == "A" for bad, answer in rows)
        data["abstained"] = sum(answer == "U" for bad, answer in rows)
        data["wrong_rejections"] = sum(not bad and answer == "R" for bad, answer in rows)
        data["renders"] = {}
    rng = random.Random(731)
    out = Path(__file__).resolve().parents[1] / "showcase/milestone-2/pilot"
    out.mkdir(parents=True, exist_ok=True)
    for scene, takes in menu().items():
        order = ARMS.copy()
        rng.shuffle(order)
        for i, arm in enumerate(order):
            row = report[arm]
            if row["status"] != "answered":
                continue
            choices = row["shots"][scene]
            if (
                not isinstance(choices, str)
                or len(choices) != 3
                or len(set(choices)) != 3
                or not set(choices) <= set(takes)
            ):
                row["renders"][scene] = dict(status="invalid")
                continue
            target = out / f"{scene}-{i + 1}.mp4"
            tl = {
                "size": {"paris": "576x240", "mono": "576x324", "demo": "576x360"}[scene],
                "fps": 24,
                "video": [takes[k] for k in choices],
                "captions": False,
            }
            try:
                plan = render.render_timeline(tl, target, dry_run=True, use_defaults=False)
                if plan["duration"] > 15:
                    raise ValueError("over budget")
                result = render.render_timeline(tl, target, use_defaults=False)
                row["renders"][scene] = dict(status="ok", duration=result["duration"], file=target.name)
            except (ValueError, RuntimeError, OSError) as e:
                row["renders"][scene] = dict(status="failed")
                print(scene, arm, e)
    save(root / "decisions.json", report)


if __name__ == "__main__":
    main()
