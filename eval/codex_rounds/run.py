"""Capture one three-turn conversation in a pre-provisioned, isolated Codex environment.

Never provisions login credentials or changes the user's normal Codex setup. The host
is responsible for OS isolation, tools and the two clean, signed-in environments.
"""
import argparse
from pathlib import Path
import json
import os
import shutil
import signal
import subprocess
import time

from .evidence import ADDITIONAL, ALL_BRIEFS, BRIEFS, CASUAL, HOLDOUT, MIXED, read, sha

MODEL = "gpt-6.3-astra"
ATTACHMENTS = {".mp4", ".mov", ".m4v", ".mkv", ".webm", ".srt", ".vtt"}


SCHEDULES = {
    "primary": (BRIEFS, False), "reverse": (BRIEFS, True),
    "holdout": (HOLDOUT, True), "recheck": (HOLDOUT, False), "checked": (HOLDOUT, True),
    "additional": (ADDITIONAL, False), "follow": (ADDITIONAL, True),
    "casual": (CASUAL, False), "casual-recheck": (CASUAL, True),
    "mixed": (MIXED, False), "remixed": (MIXED, True),
    "repeat": (["field"] * 5, False),
}


def schedule(cases, assisted_first=False):
    for i, case in enumerate(cases):
        arms = ["alone", "framx"]
        if (i % 2 == 1) != assisted_first:
            arms.reverse()
        for arm in arms:
            yield case, arm


def write(path, data):
    with path.open("x", encoding="utf-8") as file:
        json.dump(data, file, ensure_ascii=False, indent=2, allow_nan=False)
        file.write("\n")


def snapshot(project, target, inputs):
    project = project.resolve(strict=True)
    manifest = {}
    for path in sorted(project.rglob("*")):
        rel = path.relative_to(project)
        if (".git" in rel.parts or path.is_symlink() or not path.is_file()
                or not path.resolve().is_relative_to(project)):
            continue
        size = path.stat().st_size
        entry = manifest[str(rel)] = {"bytes": size}
        if str(rel) in inputs or path.suffix.lower() in ATTACHMENTS:
            entry["hash"] = sha(path)
            if str(rel) not in inputs and size < 150_000_000:
                dest = target / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, dest)
    return manifest


def command(cli, thread=None):
    argv = [str(cli), "exec", "--skip-git-repo-check", "-m", MODEL,
            "-c", 'model_reasoning_effort="medium"', "--json"]
    if thread:
        argv += ["resume", thread]
    return [*argv, "-"]


def capture_turn(folder, project, prompt, cli, inputs, thread=None):
    if "framx" in prompt.casefold():
        raise ValueError("Prompt mentions the product")
    folder.mkdir()
    log = folder / "events.jsonl"
    (folder / "brief.txt").write_text(prompt)
    with log.open("xb") as events, (folder / "stderr.log").open("xb") as errors:
        start = time.time()
        clock = time.monotonic()
        child = subprocess.Popen(command(cli, thread), stdin=subprocess.PIPE, stdout=events,
                                 stderr=errors, cwd=project, start_new_session=True)
        try:
            child.communicate(prompt.encode(), timeout=800)
        except (subprocess.TimeoutExpired, KeyboardInterrupt):
            os.killpg(child.pid, signal.SIGTERM)
            try:
                child.wait(timeout=10)
            except subprocess.TimeoutExpired:
                os.killpg(child.pid, signal.SIGKILL)
                child.wait()
        wall = time.monotonic() - clock
        drift = time.time() - start - wall
    data = dict(start=round(start, 3), wall=round(wall, 3), clock_delta=round(drift, 3),
                mode="resume" if thread else "new", rc=child.returncode,
                error=False, usage=None, thread_id=None)
    for line in log.read_text().splitlines():
        event = json.loads(line)
        if event["type"] == "thread.started":
            data["thread_id"] = event["thread_id"]
        elif event["type"] == "turn.completed":
            data["usage"] = event["usage"]
        elif event["type"] == "turn.failed":
            data["error"] = True
    data["files"] = snapshot(project, folder / "snapshot", inputs)
    write(folder / "summary.json", data)
    if abs(drift) > 2 or not data["usage"] or not data["thread_id"] or child.returncode:
        raise RuntimeError("Incomplete conversation. Preserve the evidence and inspect the local logs.")
    return data["thread_id"]


def capture(base, sources, dest, arm, case, cli):
    """Run from a dedicated account or launcher with a new HOME for this arm only."""
    home, project = base / "home", base / "Movies"
    if (not home.is_dir() or home.is_symlink() or Path.home().resolve() != home
            or Path(os.environ.get("CODEX_HOME", home / ".codex")).resolve() != home / ".codex"):
        raise ValueError("Use the pre-provisioned, isolated home inside the new trial directory")
    if (home / ".codex/sessions").exists() and any((home / ".codex/sessions").rglob("*.jsonl")):
        raise ValueError("Use an empty session history")
    if dest.is_relative_to(base) or sources.is_relative_to(base):
        raise ValueError("Keep materials and evidence outside the agent's work folder")
    if not cli.is_file() or not os.access(cli, os.X_OK):
        raise ValueError("Provide a working Codex executable or isolated launcher")
    brief = ALL_BRIEFS[case]
    inputs = {name: sha(sources / name) for name in brief["files"]}
    dest.mkdir(mode=0o700, parents=True)
    project.mkdir()
    (project / ".git").mkdir()
    for name in inputs:
        shutil.copy2(sources / name, project / name)
    (dest / "path").write_text(str(base))
    write(dest / "setup.json", dict(arm=arm, files=inputs, model=MODEL, warm=False))
    thread = None
    for turn, prompt in enumerate(brief["steps"], 1):
        thread = capture_turn(dest / str(turn), project, prompt, cli, inputs, thread if turn == 2 else None)
        print(case, arm, turn, read(dest / str(turn) / "summary.json")["wall"], "s", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    plan = commands.add_parser("schedule", help="Print the run order without invoking a model")
    plan.add_argument("suite", choices=SCHEDULES)
    run = commands.add_parser("capture", help="Runs three real requests using the current Codex subscription")
    run.add_argument("case", choices=ALL_BRIEFS)
    run.add_argument("arm", choices=("alone", "framx"))
    for name in ("base", "sources", "dest", "cli"):
        run.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    if args.action == "schedule":
        for case, arm in schedule(*SCHEDULES[args.suite]):
            print(case, arm)
    else:
        capture(args.base.resolve(), args.sources.resolve(), args.dest.resolve(), args.arm, args.case, args.cli.absolute())


if __name__ == "__main__":
    main()
