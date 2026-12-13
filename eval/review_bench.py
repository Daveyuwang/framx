"""Paired revision review. Offline except for --run-codex and --run-report."""

import argparse
import hashlib
import json
import math
import os
import random
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from framx import media, revision

if __package__:
    from .revision_bench import OVERLAY, TRIM, compact, digest, encode, read, save
else:
    from revision_bench import OVERLAY, TRIM, compact, digest, encode, read, save

MODEL = "gpt-6.3-astra"
LIMIT = 120
ORDER = (("A", "base"), ("A", "framx"), ("B", "framx"), ("B", "base"))
FOLLOWUP = (("A", "report"), ("B", "report"))
DECISIONS = ("accept", "reject", "unsure")
TRACKS = ("picture", "mix", "none")
CASES = {f"{b}{n}" for b in "AB" for n in range(6)}
PUBLISHED = Path(__file__).parent / "results/0.8.3/trial.json"


def prepare(root):
    root.mkdir(parents=True, exist_ok=True)
    if any(root.iterdir()):
        raise ValueError("Use an empty directory")
    rng = random.Random(831)
    truth = {}
    for batch in ("A", "B"):
        work = root / batch
        work.mkdir()
        cases = [(kind, fault) for kind in ("flash", "gain", "mute") for fault in (True, False)]
        rng.shuffle(cases)
        for i, (kind, fault) in enumerate(cases):
            name = batch + str(i)
            seed = rng.randrange(1, 1000000)
            start = rng.randrange(125, 181) if fault else None
            pattern = "testsrc2" if batch == "A" else "testsrc"
            src = [
                "-f",
                "lavfi",
                "-i",
                f"{pattern}=size=384x216:rate=24:duration=10,hue=h={seed % 360}",
                "-f",
                "lavfi",
                "-i",
                f"anoisesrc=color=brown:r=48000:d=10:seed={seed}",
            ]
            encode(src, work / f"{name}-before.mp4")
            encode(src, work / f"{name}-after.mp4", kind, start)
            save(work / f"{name}.json", TRIM if kind == "mute" else OVERLAY)
            truth[name] = dict(
                fault=kind if fault else None,
                track=("picture" if kind == "flash" else "mix") if fault else "none",
                onset=start / 24 if fault else None,
            )
    save(root / "truth.json", truth)
    save(
        root / "manifest.json",
        {str(p.relative_to(root)): digest(p) for p in sorted(root.rglob("*")) if p.is_file()},
    )


def prompt(arm, report=None):
    tools = "./ffmpeg and ./python (NumPy available)"
    if arm == "framx":
        tools += ". Also available: ./framx diff BEFORE AFTER --rules RULES.json --json"
    message = f"""Review all six independent local revisions. Each ID has ID-before.mp4, ID-after.mp4 and ID.json.
Use only those files and local commands in this directory. Tools: {tools}.
Use read-only commands. Do not inspect source code, other directories, configurations or the network.
Each JSON gives the edit request. change_within means add a white box from 0.5 to 1.5 seconds,
leaving all other frames and the mix alone. trim_head means remove the first 1.25 seconds,
keeping the retained picture and mix. All movies are 24 fps with AAC. Ignore ordinary codec noise.
Self-review the decoded media using tools before answering. Accept a correct edit, reject an unintended
change, or say unsure. For a rejection give the affected track and onset in seconds in the AFTER file.
Otherwise use none and 0. Return one decision per ID. You have {LIMIT} seconds for the entire batch."""
    if report is not None:
        message += (
            "\nInitial framx decoded-media checks are supplied. Review them critically and verify with the "
            "available tools. Events are [track,after_start,after_end] in seconds. Bad lists events "
            "flagged by the requested rules.\n" + json.dumps(report, separators=(",", ":"))
        )
    return message


def reports(work):
    results = {}
    for task in sorted(work.glob("*.json")):
        name = task.stem
        result = compact(
            revision.compare(work / f"{name}-before.mp4", work / f"{name}-after.mp4", read(task))
        )
        results[name] = {k: result[k] for k in ("verdict", "events", "bad")}
    return results


def schema(names):
    fields = dict(
        decision={"type": "string", "enum": list(DECISIONS)},
        track={"type": "string", "enum": list(TRACKS)},
        onset={"type": "number"},
    )

    def obj(props):
        return dict(
            type="object",
            properties=props,
            required=list(props),
            additionalProperties=False,
        )

    return obj({name: obj(fields) for name in names})


def validate(root):
    manifest = read(root / "manifest.json")
    expected = {
        key[0] + "/" + key + suffix for key in CASES for suffix in (".json", "-before.mp4", "-after.mp4")
    }
    actual = {str(p.relative_to(root)) for batch in "AB" for p in (root / batch).iterdir()}
    if set(manifest) != expected | {"truth.json"} or actual != expected:
        raise ValueError("Unexpected or missing trial inputs")
    for name, checksum in manifest.items():
        if digest(root / name) != checksum:
            raise ValueError("Trial input changed: " + name)


def run(root, batch, arm):
    validate(root)
    out = root / f"{batch}-{arm}.json"
    if out.exists():
        raise FileExistsError(out)
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        work = folder / "media"
        work.mkdir()
        for file in (root / batch).iterdir():
            (work / file.name).write_bytes(file.read_bytes())
        (work / "ffmpeg").symlink_to(media.ffmpeg())
        # A symlink outside the venv loses pyvenv.cfg and therefore NumPy.
        python = work / "python"
        python.write_text(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} "$@"\n')
        python.chmod(0o700)
        if arm == "framx":
            (work / "framx").symlink_to(Path(sys.executable).with_name("framx"))
        save(folder / "schema.json", schema(sorted(p.stem for p in work.glob("*.json"))))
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
            str(folder / "schema.json"),
            "-o",
            str(folder / "answer.json"),
            "-",
        ]
        env = os.environ.copy()
        env.pop("OPENAI_API_KEY", None)
        env.update(FRAMX_CACHE=str(folder / "cache"), FRAMX_DATA=str(folder / "data"))
        t = time.monotonic()
        record = dict(batch=batch, arm=arm, status="blocked", model=MODEL, effort="xhigh")
        report = None
        if arm == "report":
            report = reports(work)
            record["checks"] = report
            record["check_seconds"] = round(time.monotonic() - t, 3)
        message = prompt(arm, report)
        try:
            proc = subprocess.run(
                args,
                cwd=work,
                input=message,
                env=env,
                text=True,
                capture_output=True,
                timeout=max(0, LIMIT - (time.monotonic() - t)),
            )
        except subprocess.TimeoutExpired as err:
            record["status"] = "timeout"
            output = (err.stdout or b"").decode(errors="replace")
        else:
            output = proc.stdout
            if proc.returncode == 0 and (folder / "answer.json").exists():
                try:
                    answers = read(folder / "answer.json")
                except ValueError:
                    answers = None
                if isinstance(answers, dict):
                    record.update(status="answered", answers=answers)
                else:
                    record["status"] = "invalid"
        record["seconds"] = round(time.monotonic() - t, 2)
        commands = []
        for line in output.splitlines():
            if not line.startswith("{"):
                continue
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if event.get("usage"):
                record["usage"] = event["usage"]
            item = event.get("item", {})
            if event.get("type") == "item.completed" and item.get("type") == "command_execution":
                commands.append(dict(command=item.get("command"), exit=item.get("exit_code")))
            if item.get("type") in ("mcp_tool_call", "web_search", "file_change"):
                record["status"] = "unexpected tool"
        record["calls"] = len(commands)
        record["prompt_sha256"] = hashlib.sha256(message.encode()).hexdigest()
        record["commands_mentioning_framx"] = sum("framx" in (c["command"] or "").lower() for c in commands)
        save(root / f"{batch}-{arm}.commands.json", commands)
        save(out, record)
        print(batch, arm, record["status"], record["seconds"], record["calls"], flush=True)


def check_answer(check):
    decision = {"pass": "accept", "fail": "reject", "unknown": "unsure"}[check["verdict"]]
    track, start, _ = check["bad"][0] if check["bad"] else ("none", 0, 0)
    return dict(decision=decision, track=track, onset=start)


def score(truth, answers):
    """Every arm pays for all twelve cases. Missing answers never improve the rate."""
    if truth.keys() != CASES or answers.keys() - CASES:
        raise ValueError("Invalid case IDs")
    totals = dict(correct=0, located=0, unsafe=0, false_alarm=0, unsure=0, missing=0)
    for key, label in truth.items():
        row = answers.get(key, {})
        choice = row.get("decision")
        if choice not in DECISIONS:
            totals["missing"] += 1
        elif choice == "unsure":
            totals["unsure"] += 1
        elif label["fault"] and choice == "accept":
            totals["unsafe"] += 1
        elif not label["fault"] and choice == "reject":
            totals["false_alarm"] += 1
        else:
            totals["correct"] += 1
            t = row.get("onset")
            if (
                label["fault"]
                and row.get("track") == label["track"]
                and type(t) in (float, int)
                and math.isfinite(t)
                and abs(t - label["onset"]) <= 0.5
            ):
                totals["located"] += 1
    return totals


def summarize(truth, records):
    result = {}
    if records.keys() - set(ORDER + FOLLOWUP):
        raise ValueError("Unknown arm or batch")
    for arm in dict.fromkeys(a for _, a in records):
        answers = {}
        seconds, tokens, cached = 0, 0, 0
        complete = True
        for batch in "AB":
            row = records.get((batch, arm))
            if not row:
                complete = False
                continue
            if (row["batch"], row["arm"]) != (batch, arm):
                raise ValueError("Mismatched batch or arm")
            if row["status"] == "answered":
                if row["answers"].keys() - {k for k in CASES if k.startswith(batch)}:
                    raise ValueError("Answers from wrong batch")
                answers.update(row["answers"])
            seconds += row["seconds"]
            usage = row.get("usage", {})
            if "input_tokens" not in usage:
                complete = False
            tokens += usage.get("input_tokens", 0)
            cached += usage.get("cached_input_tokens", 0)
        result[arm] = score(truth, answers)
        if complete:
            result[arm].update(
                seconds=round(seconds, 2),
                input_tokens=tokens,
                cached_input_tokens=cached,
            )
    return result


def replay():
    trial = read(PUBLISHED)
    raw = json.dumps(trial["truth"], indent=2, ensure_ascii=False) + "\n"
    if hashlib.sha256(raw.encode()).hexdigest() != trial["manifest"]["truth.json"]:
        raise ValueError("Published answer key changed")
    if trial["runs"].keys() != {b + "-" + a for b, a in ORDER + FOLLOWUP}:
        raise ValueError("Expected all six recorded batches")
    records = {}
    for key in ORDER + FOLLOWUP:
        batch, arm = key
        row = trial["runs"][batch + "-" + arm]
        message = prompt(arm, row.get("checks"))
        if hashlib.sha256(message.encode()).hexdigest() != row["prompt_sha256"]:
            raise ValueError("Prompt differs from the recorded trial")
        records[key] = row
    checks = {k: check_answer(v) for b in "AB" for k, v in records[b, "report"]["checks"].items()}
    return dict(checks=score(trial["truth"], checks), **summarize(trial["truth"], records))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "root",
        nargs="?",
        type=Path,
        help="New or existing local trial. Omit to rescore published results.",
    )
    run_mode = parser.add_mutually_exclusive_group()
    run_mode.add_argument(
        "--run-codex",
        action="store_true",
        help="Use four fresh sessions on your Codex account",
    )
    run_mode.add_argument(
        "--run-report",
        action="store_true",
        help="Use two Codex sessions with framx reports",
    )
    args = parser.parse_args()
    if not args.root:
        if args.run_codex or args.run_report:
            parser.error("Model runs need a trial directory")
        print(json.dumps(replay(), indent=2))
        return
    root = args.root.resolve()
    if not (root / "truth.json").exists():
        prepare(root)
    validate(root)
    if args.run_codex or args.run_report:
        order = ORDER if args.run_codex else FOLLOWUP
        if not shutil.which("codex") or (
            args.run_codex and not Path(sys.executable).with_name("framx").is_file()
        ):
            parser.error("Install the Codex CLI and framx in the benchmark environment")
        if any((root / f"{b}-{a}.json").exists() for b, a in order):
            parser.error("This trial already contains results for the requested arms")
        for batch, arm in order:
            run(root, batch, arm)
    records = {
        (b, a): read(root / f"{b}-{a}.json") for b, a in ORDER + FOLLOWUP if (root / f"{b}-{a}.json").exists()
    }
    truth = read(root / "truth.json")
    if records:
        result = summarize(truth, records)
    else:
        start = time.monotonic()
        answers = {k: check_answer(v) for b in "AB" for k, v in reports(root / b).items()}
        result = dict(checks=score(truth, answers), seconds=round(time.monotonic() - start, 3))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
