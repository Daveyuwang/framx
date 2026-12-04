"""The same agent on the same briefs, with framx and without it, or with framx and its optional generator.

Each brief runs on Claude Code (`claude -p`, the subscription login) once per arm: "framx" has framx's MCP server and
the framx skill, "bare" has neither, and "framx-gen" is "framx" with the generator (generate) set up from the FRAMX_GEN_*
variables of the environment the benchmark runs in, never from its command line or prompt. Its limits (FRAMX_GEN_LIMIT)
hold per run, daily ones included: each run keeps its own FRAMX_DATA, so a benchmark of N runs may spend N times a day's
limit. Everything else is the same: model, effort, the shell, ffmpeg on PATH, a per-run Python environment
with the same pinned mlx-whisper and numpy packages (the Whisper model is already downloaded), the web, and full permission,
as a run from the framx app has. Neither run starts with an index or a profile. The two runs of a brief go at the
same time, so they share the machine's load.

Every output is then measured the same way, as a plain file: it is remuxed first, so check_video cannot use a
framx render record for either arm. What is measured: whether the file exists at the asked path, its size and
length against the brief, check_video's findings (caption words against the speech, captions past a cut, speech
cut mid-word, captions out of time, distortion, dead air), people or faces cut by the frame's edge in crops, the
loudness, and for the montage how far each cut sits from the music's beat. A blind pairwise judge from another
model family (Codex) compares the two clips' transcripts for each spoken brief, in both orders.

The recordings are the sources of AgenticVBench's Repurpose tasks (a TED talk, two more talks, a conference
keynote, a panel, boxing and skateboarding footage) and a Mandarin reading from Wikimedia Commons; put them, under
the names TASKS uses, in the folder FRAMX_BENCH_SOURCES names.
Two opt-in creative briefs run with --only kinetic-data hybrid-dance. The first supplies its data in the prompt.
For the second, put ted.mp4 and the prior generator run's radio_on_desk.png and feet_dancing_final.mp4 in
OUT/material or FRAMX_BENCH_SOURCES. Both arms edit the same generated assets.
To include the released baseline, install tag v0.3.0 in its checkout's .venv, set FRAMX_BENCH_V030 to
that checkout, and pass --arms bare v0.3.0 framx. The baseline loads that release's vidx server and skill.
Run saves the arms in OUT/arms.json. Score and report include them all, and judge compares the first two.

Usage (framx's environment):
  agent_bench.py run OUT [--only TASK ...] [--arms framx bare framx-gen v0.3.0] [--parallel 4]
  agent_bench.py score OUT     measures every output, writes OUT/scores.json
  agent_bench.py judge OUT     the pairwise editorial judge of the first two --arms, writes OUT/judge.json
  agent_bench.py report OUT    writes OUT/results.json and prints the tables
OUT holds the runs; keep it outside any repository, since Claude Code reads CLAUDE.md files above its folder.
"""
import argparse
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import median

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
FRAMX_PY = REPO / ".venv" / "bin" / "python"
SOURCES = Path(os.environ.get("FRAMX_BENCH_SOURCES", ".")).expanduser().resolve()
MODEL, EFFORT = "claude-sonnet-5-5", "xhigh"  # EFFORT as the framx app runs agents
JUDGE = "gpt-6.2-sol"
CODEX = os.environ.get("FRAMX_EVAL_CODEX") or shutil.which("codex") or \
    "/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex"
WHISPER = "mlx-community/whisper-large-v3-turbo"

TASKS = {
    "ted-linkedin": {"sources": ["ted.mp4"], "size": (1080, 1920), "length": 45,
                     "brief": "Make a 45-second vertical (1080x1920) clip for LinkedIn from this TED talk: its strongest "
                              "argument, with captions burned in."},
    "tim-tiktok": {"sources": ["talk-tim-urban-procrastinator-ted.mp4"], "size": (1080, 1920), "length": 30,
                   "brief": "Make a 30-second vertical (1080x1920) TikTok from this talk. Start on the funniest moment, "
                            "with captions burned in."},
    "greta-square": {"sources": ["talk-greta-un-climate-2019.mp4"], "size": (1080, 1080), "length": 40,
                     "brief": "Make a 40-second square (1080x1080) Instagram clip of the most forceful passage of this "
                              "speech, with captions burned in."},
    "keynote-exact": {"sources": ["conf-tech.mp4"], "size": (1920, 1080), "length": 60, "exact": True,
                      "brief": "Make a landscape (1920x1080) YouTube highlight of the main announcement in this "
                               "keynote, with captions burned in. It must be exactly 60 seconds long."},
    "panel-exchange": {"sources": ["panel.mp4"], "size": (1080, 1920), "length": 45,
                       "brief": "Make a 45-second vertical (1080x1920) clip of one good exchange between two of the "
                                "panelists in this recording, with captions burned in."},
    "mandarin-vertical": {"sources": ["zh-reading.mp4"], "size": (1080, 1920), "length": 40,
                          "brief": "Make a 40-second vertical (1080x1920) clip from this Mandarin reading, with Chinese "
                                   "captions burned in."},
    "sports-montage": {"sources": ["boxing.mp4", "sports-tony-hawk-900-1999-v2.mp4"], "music": "song.wav",
                       "size": (1920, 1080), "length": 20, "speech": False,
                       "brief": "Make a 20-second landscape (1920x1080) sports montage from these two videos, cut to "
                                "the beat of this track. The track is the only sound."},
    "tim-short-music": {"sources": ["talk-tim-urban-procrastinator-ted.mp4"], "music": "song.wav",
                        "size": (1080, 1920), "length": 45,
                        "brief": "Make a 45-second vertical (1080x1920) YouTube Short from this talk with this track "
                                 "under the voice, captions burned in, and an end card naming the speaker, Tim Urban."},
    "tim-cards": {"sources": ["talk-tim-urban-procrastinator-ted.mp4"], "size": (1080, 1920), "length": 45,
                  "brief": "Make a 45-second vertical (1080x1920) clip from this talk: the story of his college thesis, "
                           "with its numbers, and captions burned in. Cards or pictures that show the numbers are welcome."},
    "ted-broll": {"sources": ["ted.mp4"], "size": (1080, 1920), "length": 45,
                  "brief": "Make a 45-second vertical (1080x1920) clip from this TED talk: the story of Gillian Lynne, the "
                           "girl who could not sit still at school, with captions burned in. Shots of the places and moments "
                           "the story describes, between the speaker's shots, are welcome."},
}
DEFAULT_TASKS = tuple(TASKS)
TASKS.update({
    "kinetic-data": {"sources": [], "size": (1280, 720), "length": 12, "exact": True, "speech": False,
                     "brief": "Make a 12-second 1280x720 motion graphic for a transit rider explaining a fictional "
                              "schedule change: a bus that came every 12 minutes now comes every 4. Show how many "
                              "departures a rider sees from 8:00 through 8:11 if both schedules start at 8:00, "
                              "with animation timed to sound. "
                              "Create the visuals with code. The piece must also make sense on mute."},
    "hybrid-dance": {"sources": ["ted.mp4", "radio_on_desk.png", "feet_dancing_final.mp4"],
                     "size": (1280, 720), "length": 18,
                     "brief": "Tell the turning point in Gillian Lynne's story in an 18-second 1280x720 short. "
                              "Use the speaker's real voice and picture, the generated radio still and the generated "
                              "dance footage. Let sound carry the cut from the radio to movement."},
})
ARMS = ("framx", "bare")  # the default pair
ALL_ARMS = (*ARMS, "framx-gen", "v0.3.0")
GEN = ("With this session you also have framx's generate tool, which makes pictures and short video shots with an API. "
       "It counts against a limit for this video's material folder: {limit}, drafts included. Make a 480p draft of a shot "
       "and look at it with shots before you make the finished shot from it (from_draft, 1080p on this API). The video API "
       "takes no picture with a real person's face, so never start a shot from a frame of the speaker. Shots come at 24 "
       "fps; render brings them to the timeline's rate.")


def material(out: Path, name: str) -> Path:
    """A source by name: its copy in OUT/material if there is one (setup makes the synthetic 120 BPM song there with
    check_bench), else the file of that name in FRAMX_BENCH_SOURCES."""
    own = out / "material" / name
    return own if own.exists() else SOURCES / name


def prompt(task: dict, files: list[Path], music: Path | None, output: Path) -> str:
    lines = [task["brief"], "",
             "Material: " + (", ".join(str(f) for f in files) or "use the data in the brief") + (f"\nTrack: {music}" if music else ""),
             f"Save the finished video as {output}.", "",
             "Nobody will answer questions or look at the video before it is posted, so make it ready to post and "
             "check your own work as well as you can. End with two or three sentences on what you chose and why.", "",
             "On this Mac, ffmpeg is on PATH, and python3 has mlx_whisper (the model mlx-community/whisper-large-v3-turbo "
             "is downloaded) and numpy; you may pip install more into it."]
    return "\n".join(lines)


def skill(brief: str, repo: Path, name: str, run: Path) -> str:
    """The skill shipped with the arm being tested, minus the interactive review step."""
    directory = repo / "plugins" / "claude-code" / "skills" / name
    text = (directory / "SKILL.md").read_text()
    shutil.copytree(directory / "references", run / "references", dirs_exist_ok=True)
    body = text.split("---", 2)[2].replace("$ARGUMENTS", brief)
    return body + ("\n\nIn this session nobody reviews the video: skip `review` and `feedback`, and hand the video "
                   "over when check_video says READY or you have said which problem you leave and why.")


def env_for(run: Path, tools: Path, arm: str = "framx") -> dict:
    keep = {k: os.environ[k] for k in ("HOME", "USER", "LOGNAME") if k in os.environ}
    if arm == "framx-gen":  # inherited by name, so the key is in no command line or prompt; the agent's shell has it,
        # so run_one blanks it out of the log if the agent prints its environment
        keep |= {k: v for k, v in os.environ.items() if k.startswith("FRAMX_GEN_")}
    venv = run / ".venv"
    path = f"{tools / 'bin'}:{venv / 'bin'}:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin"
    return keep | {"PATH": path, "VIRTUAL_ENV": str(venv), "LANG": "en_US.UTF-8", "TERM": "dumb"} | server_env(run, arm)


def server_env(run: Path, arm: str) -> dict:
    prefix = "VIDX" if arm == "v0.3.0" else "FRAMX"
    return {f"{prefix}_DATA": str(run / ".framx-data"), f"{prefix}_CACHE": str(run / ".framx-cache"),
            f"{prefix}_NONINTERACTIVE": "1"}


def command(arm: str, text: str, run: Path, brief: str) -> list[str]:
    if arm != "bare":
        name = "vidx" if arm == "v0.3.0" else "framx"
        repo = Path(os.environ["FRAMX_BENCH_V030"]).expanduser().resolve() if arm == "v0.3.0" else REPO
        server = {"type": "stdio", "command": str(repo / ".venv/bin/python"), "args": ["-m", name, "mcp"],
                  "env": server_env(run, arm)}
        mcp = {"mcpServers": {name: server}}
    else:
        mcp = {"mcpServers": {}}
    cmd = ["claude", "-p", text, "--model", MODEL, "--effort", EFFORT, "--output-format", "stream-json", "--verbose",
           "--permission-mode", "bypassPermissions", "--setting-sources", "project", "--disable-slash-commands",
           "--no-session-persistence", "--strict-mcp-config", "--mcp-config", json.dumps(mcp)]
    if arm != "bare":
        system = skill(brief, repo, name, run) + ("\n\n" + GEN.format(limit=limit_text()) if arm == "framx-gen" else "")
        cmd += ["--append-system-prompt", system, "--disallowedTools", f"mcp__{name}__review", f"mcp__{name}__app"]
    return cmd


def limit_text() -> str:
    from framx import generate
    lim = generate.config()["limits"]
    return f"{lim['images']:g} pictures and {lim['video_seconds']:g} seconds of video"


def setup(out: Path) -> Path:
    """The shared tools: ffmpeg on PATH, a Python with mlx-whisper and numpy, and the material made here."""
    tools = out / "tools"
    (tools / "bin").mkdir(parents=True, exist_ok=True)
    ff = subprocess.run([str(FRAMX_PY), "-c", "import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())"],
                        capture_output=True, text=True, check=True).stdout.strip()
    link = tools / "bin" / "ffmpeg"
    if not link.exists():
        link.symlink_to(ff)
    requirements = tools / "requirements.txt"
    if not requirements.exists():
        subprocess.run(["uv", "pip", "compile", "--python", str(FRAMX_PY), "-", "--output-file", str(requirements)],
                       input="mlx-whisper\nnumpy\npip\n", text=True, check=True, stdout=subprocess.DEVNULL)
    mat = out / "material"
    mat.mkdir(exist_ok=True)
    song = mat / "song.wav"
    if not song.exists():  # check_bench's synthetic song: 120 BPM, 4/4, 24 bars, beats at exact multiples of 0.5 s
        code = (f"import sys; sys.argv = ['check_bench', {str(out / 'check-bench')!r}]; sys.path.insert(0, {str(HERE)!r}); "
                f"import check_bench; from pathlib import Path; check_bench.make_song(Path({str(song)!r}))")
        subprocess.run([str(FRAMX_PY), "-c", code], check=True)
    return tools


def redact(log: Path):
    """Blank out of a run's log the value of any key or token the run was given."""
    secrets = [v for k, v in os.environ.items() if re.search(r"KEY|TOKEN|SECRET|PASSWORD", k) and len(v) >= 8]
    text = log.read_text(errors="replace")
    if any(v in text for v in secrets):
        for v in secrets:
            text = text.replace(v, "[redacted]")
        log.write_text(text)


def use_model_cache(cache: Path):
    """Reuse this Mac's quantized model when present, otherwise let the run build its own."""
    cache.mkdir(parents=True, exist_ok=True)
    models = cache / "models"
    shared = Path("~/.cache/framx/models").expanduser()
    if models.is_symlink() and not models.exists():
        models.unlink()
    if shared.is_dir() and not models.exists():
        models.symlink_to(shared)


def run_one(out: Path, tools: Path, name: str, arm: str) -> dict:
    task = TASKS[name]
    run = out / "runs" / f"{name}-{arm}"
    done = run / "run.json"
    if done.exists():
        return json.loads(done.read_text())
    if run.exists():
        shutil.rmtree(run)
    run.mkdir(parents=True)
    venv = run / ".venv"
    subprocess.run(["uv", "venv", "--python", str(FRAMX_PY), str(venv)], check=True)
    subprocess.run(["uv", "pip", "sync", "--python", str(venv / "bin/python"), str(tools / "requirements.txt")], check=True)
    use_model_cache(run / ".framx-cache")
    files = [material(out, f) for f in task["sources"]]
    music = material(out, task["music"]) if task.get("music") else None
    output = run / "clip.mp4"
    text = prompt(task, files, music, output)
    (run / "prompt.txt").write_text(text)
    t0 = time.time()
    with open(run / "log.jsonl", "w") as log:
        try:
            p = subprocess.run(command(arm, text, run, task["brief"]), cwd=run, env=env_for(run, tools, arm),
                               stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, timeout=45 * 60)
            code = p.returncode
        except subprocess.TimeoutExpired:
            code = "timeout"
    seconds = round(time.time() - t0, 1)
    redact(run / "log.jsonl")
    result, tools_used, offered = {}, {}, None
    for line in (run / "log.jsonl").read_text().splitlines():
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if ev.get("type") == "system" and ev.get("subtype") == "init" and offered is None:
            offered = ev.get("tools") or []  # whether the framx server reached the session, and with generate
        if ev.get("type") == "result":
            result = ev
        for block in (ev.get("message") or {}).get("content") or [] if ev.get("type") == "assistant" else []:
            if isinstance(block, dict) and block.get("type") == "tool_use":
                n = block["name"]
                if n == "Bash":
                    cmd = block.get("input", {}).get("command", "")
                    n = "Bash:ffmpeg" if "ffmpeg" in cmd else "Bash:python" if "python" in cmd else "Bash"
                tools_used[n] = tools_used.get(n, 0) + 1
    u = result.get("usage") or {}
    r = {"task": name, "arm": arm, "exit": code, "seconds": seconds, "turns": result.get("num_turns"),
         "notional_usd": result.get("total_cost_usd"), "tool_calls": sum(tools_used.values()), "tools": tools_used,
         "tokens_in": sum(u.get(k) or 0 for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")),
         "tokens_out": u.get("output_tokens"), "summary": (result.get("result") or "")[-1500:],
         "output": str(output) if output.exists() else None,
         "framx_tools": sum(t.startswith(("mcp__framx__", "mcp__vidx__")) for t in offered or []),
         "generate_offered": "mcp__framx__generate" in (offered or []),
         "generated": [{k: v for k, v in json.loads(f.read_text()).items() if k in ("images", "video_seconds")}
                       | {"tasks": len(json.loads(f.read_text()).get("tasks", {}))} for f in run.rglob(".gen-usage.json")]}
    done.write_text(json.dumps(r, indent=1))
    print(f"{name} {arm}: {seconds:.0f} s, exit {code}, output {'yes' if output.exists() else 'NO'}", flush=True)
    return r


# --- measuring ---

def remux(src: Path, dst: Path, ff: str) -> Path:
    dst.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([ff, "-v", "error", "-y", "-i", str(src), "-map", "0", "-c", "copy", str(dst)], check=True)
    return dst


def edge_seconds(rows: list[dict], every: float, faces_only=False) -> float:
    """Seconds where a person or face (or only a face) touches the left or right edge, with check_video's framing
    thresholds: runs of a second or more."""
    hits = []
    for row in rows:
        boxes = [x for x in row.get("faces", []) if x[3] >= 0.15]
        if not faces_only:
            boxes += [x for x in row.get("people", []) if x[4] >= 0.5 and x[3] >= 0.3]
        hits.append(any(x[0] <= 0.01 or x[0] + x[2] >= 0.99 for x in boxes))
    total, run = 0.0, 0
    for h in [*hits, False]:
        if h:
            run += 1
        else:
            if run * every >= 1.0:
                total += run * every
            run = 0
    return total


def beat_offsets(video: Path, cuts: list[float]) -> list[float]:
    """How far each picture cut sits from the nearest beat of the music in the output's own sound."""
    from framx import sound
    m = sound.music(str(video))
    beats = m.get("beats") or []
    return [round(min(abs(c - b) for b in beats), 3) for c in cuts if beats]


def score_one(out: Path, name: str, arm: str) -> dict:
    from framx import capcheck, follow, sound
    from framx.media import ffmpeg, probe
    task = TASKS[name]
    run = out / "runs" / f"{name}-{arm}"
    clip = run / "clip.mp4"
    s = {"task": name, "arm": arm, "delivered": clip.exists()}
    if not clip.exists():
        return s
    p = probe(clip)
    w, h, dur = p["width"], p["height"], p["duration"]
    want_w, want_h = task["size"]
    tol = 0.1 if task.get("exact") else 0.1 * task["length"]
    s |= {"size": [w, h], "size_ok": (w, h) == (want_w, want_h), "seconds": round(dur, 2),
          "length_off": round(dur - task["length"], 2), "length_ok": abs(dur - task["length"]) <= tol}
    plain = remux(clip, out / "scored" / f"{name}-{arm}.mp4", ffmpeg())
    t0 = time.time()
    r = capcheck.check_video(str(plain), use_cloud=False)
    s["check_s"] = round(time.time() - t0, 1)
    found = [f["detail"] for f in r["findings"]]
    s["findings"] = found
    s["measurements"] = r["measurements"]
    m = re.search(r"checked (\d+) caption lines against (\d+) spoken words", " ".join(r["measurements"]))
    s["caption_lines"] = int(m[1]) if m else 0
    kinds = {"caption wrong": "wrong caption words", "caption unsure": "possibly wrong caption words",
             "unsettled": "could not settle", "past cut": "stays on screen past a cut",
             "mid-word": "inside a word", "out of time": "out of time with the speech",
             "distortion": "sound is clipped", "dead air": "dead air"}
    s["kinds"] = {k: sum(v in d for d in found) for k, v in kinds.items()}
    s["lufs"], s["peak"] = sound.measure(sound.decode(str(plain))) if p["audio"] else (None, None)
    src = probe(material(out, task["sources"][0])) if task["sources"] else None
    if src and abs(w / h - src["width"] / src["height"]) > 0.1:  # reframed: did the frame cut people off?
        rows = follow.subjects(str(plain), 0, dur, every=0.5)
        s["edge_cut_s"] = edge_seconds(rows, 0.5)
        s["face_cut_s"] = edge_seconds(rows, 0.5, faces_only=True)
    if p["audio"] and task.get("music") and not task.get("speech", True):
        cuts = capcheck.scene_cuts(plain)
        offs = beat_offsets(plain, cuts)
        s["cuts"] = len(cuts)
        s["beat_offsets"] = offs
        s["on_beat"] = sum(o <= 0.035 for o in offs)
    return s


def transcript(video: Path) -> str:
    import mlx_whisper
    from framx.media import load_audio
    r = mlx_whisper.transcribe(load_audio(video), path_or_hf_repo=WHISPER, condition_on_previous_text=False, temperature=0)
    return " ".join(seg["text"].strip() for seg in r["segments"])


JUDGE_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["better", "why"],
                "properties": {"better": {"type": "string", "enum": ["A", "B", "same"]},
                               "why": {"type": "string"}}}


def judge_pair(brief: str, a: str, b: str, cwd: Path) -> dict:
    text = ("Two editors each cut a short clip from the same long recording for this brief:\n\n" + brief +
            "\n\nBelow is what each clip says, transcribed from its sound. Judge only the editing of the content: "
            "which clip better serves the brief as a clip someone would post: it makes sense to a viewer who has not "
            "seen the recording, it opens with a reason to keep watching, it does not start or end in the middle "
            "of a thought, and it is what the brief asked for. Ignore transcription slips and length. Answer A, B, "
            "or same when neither is clearly better.\n\nClip A:\n" + a + "\n\nClip B:\n" + b)
    spec = cwd / f"schema-{time.time_ns()}.json"
    ans = cwd / f"answer-{time.time_ns()}.json"
    spec.write_text(json.dumps(JUDGE_SCHEMA))
    try:
        subprocess.run([CODEX, "exec", "--skip-git-repo-check", "--ephemeral", "-s", "read-only", "--ignore-user-config",
                        "-m", JUDGE, "-c", "model_reasoning_effort=medium", "--output-schema", str(spec), "-o", str(ans),
                        text], cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=600)
        return json.loads(ans.read_text())
    finally:
        spec.unlink(missing_ok=True)
        ans.unlink(missing_ok=True)


def previous_arms(out: Path) -> list[str]:
    path = out / "arms.json"
    if path.exists():
        return json.loads(path.read_text())
    # Runs made before arms were recorded still have a directory per task and arm.
    return [arm for arm in ALL_ARMS if any((out / "runs" / f"{n}-{arm}").is_dir() for n in TASKS)]


def judgement_key(task, pair, judged):
    # Old files have one result per task. Keep it when judging a second pair in the same directory.
    if task not in judged or set(judged[task]["transcripts"]) == set(pair):
        return task
    return "+".join([task, *sorted(pair)])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("step", choices=["run", "score", "judge", "report"])
    ap.add_argument("out", type=Path)
    ap.add_argument("--only", nargs="+", choices=list(TASKS))
    ap.add_argument("--arms", nargs="+", choices=ALL_ARMS)
    ap.add_argument("--parallel", type=int, default=4)
    a = ap.parse_args()
    out = a.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    previous = previous_arms(out)
    if a.step == "judge" and not a.arms and not (out / "arms.json").exists() and len(previous) > 2:
        ap.error("this run predates arms.json. Pass --arms in the order to judge (the first two are compared).")
    a.arms = a.arms or previous or list(ARMS)
    if len(a.arms) != len(set(a.arms)):
        ap.error("each arm may appear only once")
    if a.step == "judge" and len(a.arms) < 2:
        ap.error("judge needs at least two arms")
    names = a.only or DEFAULT_TASKS
    if not a.only and a.step in ("score", "judge"):
        names = [n for n in TASKS if any((out / "runs" / f"{n}-{arm}").is_dir() for arm in a.arms)]
    if a.step == "run":
        if "v0.3.0" in a.arms:
            baseline = os.environ.get("FRAMX_BENCH_V030")
            py = Path(baseline).expanduser().resolve() / ".venv/bin/python" if baseline else None
            if not py or not py.is_file() or subprocess.run([str(py), "-c", "import vidx; print(vidx.__version__)"],
                                                           capture_output=True, text=True).stdout.strip() != "0.3.0":
                sys.exit("set FRAMX_BENCH_V030 to the v0.3.0 checkout with vidx 0.3.0 installed in its .venv")
        if "framx-gen" in a.arms:
            from framx import generate
            if not generate.config():
                sys.exit("the framx-gen arm needs FRAMX_GEN_API_KEY (and FRAMX_GEN_LIMIT) in this environment")
        for name in names:
            for source in TASKS[name]["sources"]:
                if not material(out, source).is_file():
                    sys.exit(f"{name} needs {source} in {out / 'material'} or {SOURCES}")
        tools = setup(out)
        # A subset rerun keeps the original judging order. New arms join the existing comparison.
        order = a.arms if set(previous).issubset(a.arms) else list(dict.fromkeys([*previous, *a.arms]))
        with tempfile.NamedTemporaryFile(mode="w", dir=out, delete=False) as manifest:
            json.dump(order, manifest)
        Path(manifest.name).replace(out / "arms.json")
        jobs = [(n, arm) for n in names for arm in a.arms]
        with ThreadPoolExecutor(a.parallel) as pool:
            list(pool.map(lambda j: run_one(out, tools, *j), jobs))
    elif a.step == "score":
        os.environ["FRAMX_DATA"], os.environ["FRAMX_CACHE"] = str(out / "score-data"), str(out / "score-cache")
        use_model_cache(out / "score-cache")
        path = out / "scores.json"
        scores = json.loads(path.read_text()) if path.exists() else {}
        for n in names:
            for arm in a.arms:
                key = f"{n}-{arm}"
                run = out / "runs" / key
                delivered = (run / "clip.mp4").exists()
                if not delivered and not (run / "run.json").exists():
                    continue
                if key not in scores or (delivered and not scores[key].get("delivered")):
                    scores[key] = score_one(out, n, arm)
                    path.write_text(json.dumps(scores, indent=1))
                    print(key, json.dumps({k: v for k, v in scores[key].items() if k not in ("findings", "measurements")}),
                          flush=True)
    elif a.step == "judge":
        path = out / "judge.json"
        got = json.loads(path.read_text()) if path.exists() else {}
        rng = random.Random(7)
        pair = a.arms[:2]
        for n in names:
            key = judgement_key(n, pair, got)
            if key in got or not TASKS[n].get("speech", True):
                continue
            clips = {arm: out / "runs" / f"{n}-{arm}" / "clip.mp4" for arm in pair}
            if not all(c.exists() for c in clips.values()):
                continue
            said = {arm: transcript(c) for arm, c in clips.items()}
            order = list(pair)
            rng.shuffle(order)
            votes = []
            for first, second in (order, order[::-1]):  # both orders: a position preference cancels out
                with tempfile.TemporaryDirectory() as tmp:
                    v = judge_pair(TASKS[n]["brief"], said[first], said[second], Path(tmp))
                votes.append({"A": first, "B": second, **v,
                              "winner": {"A": first, "B": second}.get(v["better"], "same")})
            w = {v["winner"] for v in votes}
            got[key] = {"transcripts": said, "votes": votes, "winner": w.pop() if len(w) == 1 else "split"}
            path.write_text(json.dumps(got, indent=1, ensure_ascii=False))
            print(n, got[key]["winner"], flush=True)
    else:
        report(out, a.arms)


def render_calls(log):
    """Count completed MCP renders by mode, matching successful results to their requests."""
    if not log.is_file():
        return {}
    requests, succeeded = {}, set()
    with log.open() as stream:
        for line in stream:
            if "__render" not in line and '"tool_result"' not in line:
                continue
            try:
                event = json.loads(line)
            except ValueError:
                continue
            blocks = event.get("message", {}).get("content")
            if not isinstance(blocks, list):
                continue
            for block in blocks:
                if not isinstance(block, dict):
                    continue
                if event.get("type") == "assistant" and block.get("type") == "tool_use" and block.get("id") \
                        and block.get("name") in ("mcp__framx__render", "mcp__vidx__render"):
                    args = block.get("input", {})
                    requests[block["id"]] = "dry_run" if args.get("dry_run") else "range" if args.get("preview_frames") else "full"
                elif event.get("type") == "user" and block.get("type") == "tool_result" and not block.get("is_error"):
                    succeeded.add(block.get("tool_use_id"))
    calls = {"full": 0, "range": 0, "dry_run": 0}
    for key in requests.keys() & succeeded:
        calls[requests[key]] += 1
    return calls


def report(out: Path, arms=None):
    arms = arms or previous_arms(out) or list(ARMS)
    runs = {p.parent.name: json.loads(p.read_text()) for p in (out / "runs").glob("*/run.json")}
    scores = json.loads((out / "scores.json").read_text()) if (out / "scores.json").exists() else {}
    saved = json.loads((out / "judge.json").read_text()) if (out / "judge.json").exists() else {}
    pair = arms[:2]
    judged = {n: saved[key] for n in TASKS if (key := judgement_key(n, pair, saved)) in saved}
    rows = []
    for n in TASKS:
        for arm in arms:
            key = f"{n}-{arm}"
            if key in runs:
                calls = render_calls(out / "runs" / key / "log.jsonl") if arm != "bare" else {}
                rows.append(runs[key] | {"score": scores.get(key, {}), "mcp_render_calls": calls})
    print("| task | arm | minutes | tool calls | full renders (MCP) | range previews (MCP) | delivered | size | length (s) | caption lines | findings | face at edge (s) | LUFS | judge |")
    print("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for r in rows:
        s = r["score"]
        calls = r["mcp_render_calls"]
        j = judged.get(r["task"], {}).get("winner", "") if r["arm"] in pair else ""
        print(f"| {r['task']} | {r['arm']} | {r['seconds'] / 60:.1f} | {r['tool_calls']} | {calls.get('full', '')} | {calls.get('range', '')} | "
              f"{'yes' if s.get('delivered') else 'no'} | {'ok' if s.get('size_ok') else s.get('size')} | "
              f"{s.get('seconds')} | {s.get('caption_lines')} | {len(s.get('findings') or [])} | "
              f"{s.get('face_cut_s', '')} | {s.get('lufs')} | {'win' if j == r['arm'] else j if j in ('split', 'same') else ''} |")
    summary = {}
    for arm in arms:
        mine = [r for r in rows if r["arm"] == arm]
        sc = [r["score"] for r in mine if r["score"].get("delivered")]
        summary[arm] = {
            "runs": len(mine), "delivered": len(sc),
            "median_minutes": round(median(r["seconds"] for r in mine) / 60, 1) if mine else None,
            "size_ok": sum(bool(s.get("size_ok")) for s in sc), "length_ok": sum(bool(s.get("length_ok")) for s in sc),
            "ready": sum(not s.get("findings") for s in sc),
            "findings": sum(len(s.get("findings") or []) for s in sc),
            "edge_cut_s": round(sum(s.get("edge_cut_s", 0) for s in sc), 1),
            "face_cut_s": round(sum(s.get("face_cut_s", 0) for s in sc), 1),
            "tokens_in": sum(r["tokens_in"] for r in mine), "tokens_out": sum(r["tokens_out"] or 0 for r in mine),
            "notional_usd": round(sum(r["notional_usd"] or 0 for r in mine), 2),
            "judge_wins": sum(j["winner"] == arm for j in judged.values()),
        }
    summary["judge_split_or_same"] = sum(j["winner"] in ("split", "same") for j in judged.values())
    (out / "results.json").write_text(json.dumps({"runs": rows, "summary": summary,
                                                   "judge": {n: {k: v for k, v in j.items() if k != "transcripts"}
                                                             for n, j in judged.items()}}, indent=1, ensure_ascii=False))
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
