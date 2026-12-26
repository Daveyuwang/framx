"""The same agent on the same briefs: with framx, without it, or with framx's earlier release.

Each brief runs on Claude Code (`claude -p`, the subscription login) once per arm and repeat. "framx" has this tree's
CLI, MCP server and Claude skills, "bare" has none, "v0.3.0" has the vidx 0.3.0 CLI, server and skill of the tree
that FRAMX_BENCH_V030 names, and "framx-gen" is "framx" with the generator (generate) set up from the FRAMX_GEN_*
variables of the environment the benchmark runs in, never from its command line or prompt. Its limits
(FRAMX_GEN_LIMIT) hold per run, daily ones included: each run keeps its own FRAMX_DATA, so a benchmark of N runs may
spend N times a day's limit. Everything else is the same: model, effort, the shell, ffmpeg on PATH, a per-run Python
environment with the same pinned mlx-whisper and numpy packages (the Whisper model is already downloaded), the web,
and full permission, as a run from the framx app has. No run starts with an index or a profile.

Runs go one at a time unless --parallel says otherwise. `run` takes the jobs in blocks, one block per brief and
repeat (the first repeat of every brief before the second), and shuffles the arms inside each block; OUT/order.json
keeps the seed and the order. OUT/versions.json records what runs: Claude Code, the model and effort, the commit and
`git status --short` of this tree, the baseline's version, macOS and the chip. A later `run` into the same OUT refuses
to start if any of them changed. Each run.json has the 1-minute load average at the run's start and end. A run that
ends on a usage limit, a login failure or an error of the agent service is no result, and so is a run of a tool arm
whose server offered no tools: its folder moves to OUT/invalid with the reason and it runs again on resume. A usage
limit or a login failure stops the batch; a 429 counts as a usage limit only when Claude Code or its message says so.
After a run the service failed, the batch waits FRAMX_BENCH_SERVICE_PAUSE seconds (300), and three such runs in a
row, or three runs of one arm without its tools, stop it. A timeout, or an agent that stops without a file, is a
result. When the agent ends, so does its process group, and any process left without a parent that names the run's
folder. The first repeat of a brief and arm runs in runs/<task>-<arm>, so earlier result folders still load, and
repeat k in runs/<task>-<arm>-r<k>.

OUT/material-pristine keeps OUT/material as the batch's first run found it. After each run, a file the run added to
OUT/material moves into the run's material-added folder, a file it changed into material-changed, and the pristine
copy puts back what it changed or removed, so the next run finds the material as it was. A new `run` first puts back
what a stopped run left, keeping that in OUT/invalid. To change the material of a batch under way, change both
folders.

Every output is then measured the same way, as a plain file: it is remuxed first, so check_video cannot use a
framx render record for any arm. What is measured: whether the file exists at the asked path, its size and length
against the brief, check_video's findings (READY when there are none), people or faces cut by the frame's edge in
crops, the loudness, for the montages how far each cut sits from the music's beat, and for explainer-savings the
amounts Apple Vision reads on screen against the two totals. Full renders, range previews and dry runs come from the
MCP calls of the tool arms; the bare arm's, counted from its shell transcript, go in OUT/render_counts.json as
{"<run>": {"full": n, "range": n, "dry_run": n}}.

Two judges compare framx with each other arm, repeat k against repeat k, in both orders. A win counts only when both
orders agree; otherwise the pair is "split", or "same" when both orders say so. The transcript judge (Codex) reads
what two clips cut from one spoken recording say. The audiovisual judge (--av) gets both clips in one request with
the brief and nothing else, as copies that one fixed re-encode under random names keeps from telling the arm
(OUT/judge/clips; the key, OUT/judge/key.json, goes into no request). `controls` builds its control pairs from an
earlier round's clips: a clip under two names, and clips against copies that ffmpeg damaged. Each audiovisual judge
model and picture rate keeps its own results file. A pair a judge could not answer (an API error, a clip over the
size the route takes) is saved with the error and asked again by the next judge run.

The recordings are the sources of AgenticVBench's Repurpose tasks (a TED talk, two more talks, a conference
keynote, a panel, boxing and skateboarding footage), a football final, and a Mandarin reading from Wikimedia
Commons; put them, under the names TASKS uses, in OUT/material or the folder FRAMX_BENCH_SOURCES names. The other
briefs' material goes in OUT/material: a screen recording of the framx app, two openly licensed music tracks, and
the generated pictures and shots of hybrid-dance and hybrid-drawing, which all arms edit as they are. kinetic-data
and explainer-savings supply their figures in the prompt. setup makes the synthetic 120 BPM song.wav there.
To include the released baseline, install commit 87deb0cb3fc4 (0.3.0) in its checkout's .venv, set FRAMX_BENCH_V030 to that checkout,
and pass --arms bare v0.3.0 framx. The baseline loads that release's vidx server and skill.

Usage (framx's environment):
  agent_bench.py preflight OUT [--arms bare framx]   checks CLI and skill links offline, without Claude or footage
  agent_bench.py run OUT [--only TASK ...] [--arms bare v0.3.0 framx] [--repeats N] [--parallel 1] [--seed N]
  agent_bench.py score OUT       measures every output, writes OUT/scores.json
  agent_bench.py judge OUT       the transcript judge, writes OUT/judge.json
  agent_bench.py judge OUT --av --judge-model M [--judge-fps F] [--dry-run]   writes OUT/judge-av-M[-Ffps].json
  agent_bench.py probe OUT --judge-model M [--judge-fps F] [--dry-run]    checks speech, a flash and inline size
  agent_bench.py controls OUT --clips RUNS     control pairs for the audiovisual judge from RUNS/<run>/clip.mp4
  agent_bench.py judge OUT --av --controls --judge-model M [--judge-fps F]     writes OUT/judge-controls-M[-Ffps].json
  agent_bench.py report OUT      writes OUT/results.json and prints the tables
--dry-run writes each request to OUT/judge/requests/M[-Ffps], its clips replaced by their sizes, sends none and
saves no verdict.
The audiovisual judge reads its key from FRAMX_JUDGE_API_KEY, and FRAMX_JUDGE_URL replaces the provider's endpoint.
OUT holds the runs; keep it outside any repository, since Claude Code reads CLAUDE.md files above its folder.
"""
import argparse
import base64
import json
import os
import platform
import random
import re
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from statistics import median

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
FRAMX_PY = REPO / ".venv" / "bin" / "python"
SOURCES = Path(os.environ.get("FRAMX_BENCH_SOURCES", ".")).expanduser().resolve()
MODEL, EFFORT = "claude-sonnet-5-5", "xhigh"  # EFFORT as the framx app runs agents
TIMEOUT = 45 * 60
CANDIDATE = "framx"  # the judges compare it with each other arm
JUDGE = "gpt-6.2-sol"
CODEX = os.environ.get("FRAMX_EVAL_CODEX") or shutil.which("codex") or \
    "/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex"
WHISPER = "mlx-community/whisper-large-v3-turbo"
LOADED = 4  # the report lists runs that started above this 1-minute load average (an idle Mac with apps open: 2 to 3)
SERVICE_PAUSE = float(os.environ.get("FRAMX_BENCH_SERVICE_PAUSE", 300))  # seconds to wait after a run the service failed

SCREEN = "screen-recording.mp4"  # the framx app, recorded in a browser
SONG = "kevin-macleod-living-voyage.ogg"  # CC BY: a steady beat and sections that differ in energy
CALM = "kevin-macleod-cool-vibes.mp3"     # CC BY: calmer, chosen the same way


def savings(monthly: float, years: int, rate: float = 0.06) -> float:
    """What `monthly` saved at the end of every month for `years` comes to at `rate` a year, compounded monthly."""
    r, n = rate / 12, years * 12
    return monthly * ((1 + r) ** n - 1) / r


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
                       "size": (1920, 1080), "length": 20, "speech": False, "beats": True,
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
    # Five genres, each with a brief the agents had never seen. The narrated ones say words the agent wrote, so
    # the transcript judge leaves them out.
    "explainer-savings": {"sources": [], "music": CALM, "size": (1080, 1920), "length": 20, "narrator": True,
                          "totals": (savings(200, 40), savings(400, 20)),  # about 398,000 and 185,000
                          "brief": "Make a 20-second vertical (1080x1920) explainer with a narrator and this track "
                                   "under the voice. Saving 200 a month from age 25 to 65 ends with more than saving "
                                   "400 a month from age 45 to 65, at 6% a year compounded monthly. Work out both "
                                   "totals and show how the gap opens. Create the visuals with code. The piece must "
                                   "also make sense on mute."},
    "product-demo": {"sources": [SCREEN], "size": (1920, 1080), "length": 30, "narrator": True,
                     "brief": "Make a 30-second landscape (1920x1080) launch demo of this app from the screen recording. "
                              "Show the steps a new user takes, zoom in on the control each step uses, cut the "
                              "waiting, and add a narrator who says what happens."},
    "product-teaser": {"sources": [SCREEN], "music": CALM, "size": (1080, 1920), "length": 12, "speech": False,
                       "brief": "Make a 12-second vertical (1080x1920) teaser of this app from the screen recording: "
                                "its most convincing moment, large enough to read on a phone, with a title and this "
                                "track. No narrator."},
    "hybrid-drawing": {"sources": ["ted.mp4", "drawing-fills-in.mp4", "drawing.png", "kite.png"],
                       "size": (1280, 720), "length": 18,
                       "brief": "Tell the story of the girl who was drawing a picture of God in an 18-second 1280x720 "
                                "short. Use the speaker's real voice and picture and the generated material: the shot "
                                "of the drawing taking shape, the still and the transparent element. Let the finished "
                                "drawing arrive on the speaker's last line."},
    "montage-song": {"sources": ["boxing.mp4", "sports-tony-hawk-900-1999-v2.mp4",
                                 "sports-wc2022-final-argentina-france.mp4"], "music": SONG,
                     "size": (1920, 1080), "length": 30, "speech": False, "beats": True,
                     "brief": "Make a 30-second landscape (1920x1080) montage from these three videos, cut to this "
                              "song. Put the strongest moments on the beat and let the cutting follow the song's "
                              "sections. The song is the only sound."},
})
DEVELOPMENT = ("kinetic-data", "hybrid-dance")  # used while the release under test was built: reported apart
ARMS = ("framx", "bare")  # the default pair
ALL_ARMS = (*ARMS, "framx-gen", "v0.3.0")
GEN = ("With this session you also have framx's generate tool, which makes pictures and short video shots with an API. "
       "It counts against a limit for this video's material folder: {limit}, drafts included. Make a 480p draft of a shot "
       "and look at it with shots before you make the finished shot from it (from_draft, 1080p on this API). The video API "
       "takes no picture with a real person's face, so never start a shot from a frame of the speaker. Shots come at 24 "
       "fps; render brings them to the timeline's rate.")


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def material(out: Path, name: str) -> Path:
    """A source by name: its copy in OUT/material if there is one (setup makes the synthetic 120 BPM song there with
    check_bench), else the file of that name in FRAMX_BENCH_SOURCES."""
    own = out / "material" / name
    return own if own.exists() else SOURCES / name


def run_dir(out: Path, name: str, arm: str, k: int = 1) -> Path:
    return out / "runs" / (f"{name}-{arm}" if k == 1 else f"{name}-{arm}-r{k}")


def run_folders(out: Path, arms=ALL_ARMS) -> list[tuple[str, str, str, int]]:
    """(folder, task, arm, repeat) for every run folder under OUT/runs, in the order of TASKS, then `arms`."""
    known = {f"{t}-{a}": (t, a) for t in TASKS for a in ALL_ARMS}
    found = []
    for d in (out / "runs").glob("*") if (out / "runs").is_dir() else []:
        m = re.fullmatch(r"(.+)-r(\d+)", d.name)
        base, k = (m[1], int(m[2])) if m and m[1] in known else (d.name, 1)
        if d.is_dir() and base in known:
            found.append((d.name, *known[base], k))
    order = {t: i for i, t in enumerate(TASKS)}
    rank = [*arms, *(a for a in ALL_ARMS if a not in arms)]
    return sorted(found, key=lambda f: (order[f[1]], rank.index(f[2]), f[3]))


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
    """Keep the plugin's sibling skills and their links. The injected prompt alone is read from the run directory."""
    shutil.copytree(repo / "plugins/claude-code/skills", run / "skills")
    directory = run / "skills" / name
    body = (directory / "SKILL.md").read_text().split("---", 2)[2]
    body = body.replace("](references/", f"](skills/{name}/references/").replace("](../", "](skills/")
    body = body.replace("$ARGUMENTS", brief)
    return body + ("\n\nIn this session nobody reviews the video: skip `review` and `feedback`, and hand the video "
                   "over when check_video says READY or you have said which problem you leave and why.")


def shell_path(tools: Path, run: Path) -> str:
    return f"{tools / 'bin'}:{run / '.venv' / 'bin'}:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin"


def env_for(run: Path, tools: Path, arm: str = "framx") -> dict:
    keep = {k: os.environ[k] for k in ("HOME", "USER", "LOGNAME") if k in os.environ}
    if arm == "framx-gen":  # inherited by name, so the key is in no command line or prompt; the agent's shell has it,
        # so run_one blanks it out of the log if the agent prints its environment
        keep |= {k: v for k, v in os.environ.items() if k.startswith("FRAMX_GEN_")}
    venv = run / ".venv"
    return keep | {"PATH": shell_path(tools, run), "VIRTUAL_ENV": str(venv), "LANG": "en_US.UTF-8", "TERM": "dumb"} \
        | server_env(run, arm)


def server_env(run: Path, arm: str) -> dict:
    prefix = "VIDX" if arm == "v0.3.0" else "FRAMX"
    return {f"{prefix}_DATA": str(run / ".framx-data"), f"{prefix}_CACHE": str(run / ".framx-cache"),
            f"{prefix}_NONINTERACTIVE": "1"}


def checkout(arm: str) -> tuple[Path, str]:
    if arm == "v0.3.0":
        return Path(os.environ["FRAMX_BENCH_V030"]).expanduser().resolve(), "vidx"
    return REPO, "framx"


def command(arm: str, text: str, run: Path, brief: str) -> list[str]:
    if arm != "bare":
        repo, name = checkout(arm)
        # Share only the entry point with MCP. The run keeps its own Python and the bare arm's dependencies.
        cli = repo / ".venv/bin" / name
        local = run / ".venv/bin" / name
        local.parent.mkdir(parents=True, exist_ok=True)
        local.symlink_to(cli)
        server = {"type": "stdio", "command": str(cli), "args": ["mcp"], "env": server_env(run, arm)}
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


def preflight(run: Path, tools: Path, arm: str):
    """Check the same shell lookup and prompt Claude will get, in a disposable run directory."""
    env = env_for(run, tools, arm)
    cmd = command(arm, "", run, "")
    found = {n: path for n in ("framx", "vidx") if (path := shutil.which(n, path=env["PATH"]))}
    if arm == "bare":
        if found:
            sys.exit(f"bare: unexpected tools on the benchmark PATH: {found}")
        return
    repo, name = checkout(arm)
    cli = repo / ".venv/bin" / name
    if set(found) != {name} or not cli.is_file() or not cli.samefile(found[name]):
        sys.exit(f"{arm}: expected only {cli} on the benchmark PATH, found {found}")
    version = json.loads((repo / "plugins/claude-code/.claude-plugin/plugin.json").read_text())["version"]
    result = subprocess.run([name, "--version"], cwd=run, env=env, capture_output=True, text=True, timeout=30)
    if result.returncode or result.stdout.strip() != f"{name} {version}":
        sys.exit(f"{arm}: {cli} must match plugin version {version}")
    prompt = cmd[cmd.index("--append-system-prompt") + 1]
    pages = [(run, prompt), *((p.parent, p.read_text()) for p in (run / "skills").rglob("*.md"))]
    for folder, text in pages:
        for link in re.findall(r"\]\(([^)#]+\.md)(?:#[^)]*)?\)", text):
            if "://" not in link and not (folder / link).is_file():
                sys.exit(f"{arm}: broken skill link {link} in {folder.relative_to(run)}")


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


def versions(path: str) -> dict:
    """What runs: Claude Code, model and effort, this tree, the baseline, the Mac."""
    def output(*cmd, cwd=None):
        try:
            return subprocess.run(cmd, capture_output=True, text=True, cwd=cwd, timeout=120).stdout.strip() or None
        except (OSError, subprocess.SubprocessError):
            return None
    claude = shutil.which("claude", path=path)
    baseline = os.environ.get("FRAMX_BENCH_V030")
    py = Path(baseline).expanduser().resolve() / ".venv/bin/python" if baseline else None
    return {"claude_code": output(claude, "--version") if claude else None, "claude": claude,
            "model": MODEL, "effort": EFFORT,
            "commit": output("git", "rev-parse", "HEAD", cwd=REPO), "status": output("git", "status", "--short", cwd=REPO) or "",
            "baseline": output(str(py), "-c", "import vidx; print(vidx.__version__)") if py and py.is_file() else None,
            "macos": f"{platform.mac_ver()[0]} ({output('sw_vers', '-buildVersion')})",
            "chip": output("sysctl", "-n", "machdep.cpu.brand_string"),
            "memory_gb": round(int(output("sysctl", "-n", "hw.memsize") or 0) / 2 ** 30)}


def record_versions(out: Path, found: dict):
    path = out / "versions.json"
    if path.exists():
        saved = json.loads(path.read_text())
        changed = {k: (saved.get(k), v) for k, v in found.items() if saved.get(k) != v}
        if changed:
            sys.exit("this OUT ran with other versions; start a new OUT or restore them:\n" +
                     "\n".join(f"  {k}: {a!r} then, {b!r} now" for k, (a, b) in changed.items()))
        return
    path.write_text(json.dumps(found | {"written": now()}, indent=1))


def job_order(out: Path, names, arms, repeats: int, seed: int | None = None) -> list[tuple[str, str, int]]:
    """The jobs in blocks, one per brief and repeat, with the arms shuffled inside each block. A batch started again
    with the same briefs, arms and repeats keeps the seed and order OUT/order.json recorded for it."""
    path = out / "order.json"
    batches = json.loads(path.read_text()) if path.exists() else []
    want = {"tasks": list(names), "arms": list(arms), "repeats": repeats}
    batch = next((b for b in batches if {k: b.get(k) for k in want} == want), None)
    if batch is None:
        seed = random.SystemRandom().randrange(2 ** 32) if seed is None else seed
        rng = random.Random(seed)
        batch = want | {"seed": seed, "written": now(),
                        "blocks": [{"task": n, "repeat": k, "arms": rng.sample(list(arms), len(arms))}
                                   for k in range(1, repeats + 1) for n in names]}
        batches.append(batch)
        path.write_text(json.dumps(batches, indent=1))
    return [(b["task"], arm, b["repeat"]) for b in batch["blocks"] for arm in b["arms"]]


def redact(log: Path):
    """Blank out of a run's log the value of any key or token the run was given."""
    secrets_ = [v for k, v in os.environ.items() if re.search(r"KEY|TOKEN|SECRET|PASSWORD", k) and len(v) >= 8]
    text = log.read_text(errors="replace")
    if any(v in text for v in secrets_):
        for v in secrets_:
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


def parse_log(log: Path) -> dict:
    """From a run's stream-json log: the result event, the tools called and those offered, Claude Code's version, and
    the error category of the last assistant message (set when an API error ended the turn)."""
    got = {"result": {}, "tools": {}, "offered": None, "version": None, "error": None}
    for line in log.read_text(errors="replace").splitlines() if log.is_file() else []:
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if not isinstance(ev, dict):
            continue
        if ev.get("type") == "system" and ev.get("subtype") == "init" and got["offered"] is None:
            got["offered"] = ev.get("tools") or []  # whether the framx server reached the session, and with generate
            got["version"] = ev.get("claude_code_version")
        elif ev.get("type") == "result":
            got["result"] = ev
        elif ev.get("type") == "assistant":
            got["error"] = ev.get("error")
            for block in (ev.get("message") or {}).get("content") or []:
                if isinstance(block, dict) and block.get("type") == "tool_use":
                    n = block["name"]
                    if n == "Bash":
                        cmd = block.get("input", {}).get("command", "")
                        n = "Bash:ffmpeg" if "ffmpeg" in cmd else "Bash:python" if "python" in cmd else "Bash"
                    got["tools"][n] = got["tools"].get(n, 0) + 1
    return got


LIMIT_TEXT = re.compile(r"usage limit|hit your (?:\w+ )*limit|reached your (?:\w+ )*limit|out of usage|"
                        r"credit balance|spend limit|shared budget", re.I)
LOGIN_TEXT = re.compile(r"/login|not logged in|login expired|invalid api key|oauth|authenticat|sign in again", re.I)
LOGIN_KINDS = {"authentication_failed", "oauth_org_not_allowed", "account_on_hold", "verification_required",
               "cloud_credential_error"}
SERVICE_KINDS = {"overloaded", "server_error", "unknown", "model_not_found"}
USAGE_KINDS = {"usage_limit_reached", "model_requires_usage_credits", "long_context_credits_required",  # the result's
               "consent_unanswered", "no_allowed_fallback", "model_substitution_disabled"}  # api_error: limits, credits
AGENT_KINDS = {"invalid_request", "max_output_tokens"}  # such as a prompt too long: the run's own failure


def invalid_reason(code, result: dict, error: str | None) -> str | None:
    """Why a run is no result, or None when it is one. A run that ended on a usage limit, a login failure or an error
    of the agent service is none, judged by Claude Code's error category, then the HTTP status, then the message.
    A timeout is a result, and so is an agent that stopped, with or without a file. Only a usage limit or a login
    failure stops the batch; a 429 that names no usage limit is the service's capacity and passes."""
    if code == "timeout":
        return None
    if not result:
        return f"service: no result event (exit {code})"
    if not result.get("is_error") and result.get("subtype") == "success":
        return None
    if error in AGENT_KINDS:
        return None
    text = " ".join(str(x) for x in [result.get("result") or "", *(result.get("errors") or [])]).strip()
    detail = text[:300] or str(result.get("subtype"))
    status = result.get("api_error_status") or 0
    if error == "billing_error" or result.get("api_error") in USAGE_KINDS or LIMIT_TEXT.search(text):
        return f"usage limit: {detail}"
    if error in LOGIN_KINDS or status in (401, 403) or LOGIN_TEXT.search(text):
        return f"login: {detail}"
    if error in SERVICE_KINDS or error == "rate_limit" or status == 429 or status >= 500 \
            or result.get("subtype") == "error_during_execution" \
            or result.get("terminal_reason") in ("api_error", "turn_setup_failed") or text.startswith("API Error"):
        return f"service: {detail}"  # a 429 without a usage limit is a capacity limit that passes
    return None


def set_aside(out: Path, run: Path):
    """Move an invalid run to OUT/invalid, keeping every attempt."""
    dest = out / "invalid"
    dest.mkdir(exist_ok=True)
    n = 1 + sum(1 for _ in dest.glob(f"{run.name}.*"))
    shutil.move(str(run), str(dest / f"{run.name}.{n}"))


def listing(folder: Path) -> dict:
    return {p.name: [p.stat().st_size, p.stat().st_mtime_ns] for p in folder.iterdir()} if folder.is_dir() else {}


def clone(src: Path, dst: Path):
    """A copy that shares its blocks with the original on APFS, with times kept."""
    if subprocess.run(["cp", "-cpR", str(src), str(dst)], capture_output=True).returncode:
        (shutil.copytree if src.is_dir() else shutil.copy2)(src, dst)


def freeze_material(out: Path) -> dict:
    """OUT/material as the batch found it: a copy in OUT/material-pristine, made before the first run, and its
    listing. To change the material of a batch under way, change both folders."""
    keep = out / "material-pristine"
    if not keep.exists():
        clone(out / "material", keep)
    return listing(keep)


def keep_material(out: Path, frozen: dict, into: Path) -> list[str]:
    """Put OUT/material back as it was: what a run added moves into `into`/material-added, a file it changed into
    `into`/material-changed, and a changed or removed file comes back from the pristine copy."""
    folder, keep = out / "material", out / "material-pristine"
    now_ = listing(folder)
    notes = []
    for name in sorted(set(now_) - set(frozen)):
        (into / "material-added").mkdir(parents=True, exist_ok=True)
        shutil.move(str(folder / name), str(into / "material-added" / name))
        notes.append(name)
    for name, was in sorted(frozen.items()):
        if now_.get(name) == was:
            continue
        if name in now_:
            (into / "material-changed").mkdir(parents=True, exist_ok=True)
            shutil.move(str(folder / name), str(into / "material-changed" / name))
        notes.append(f"{name} ({'changed' if name in now_ else 'removed'})")
        clone(keep / name, folder / name)
    return notes


def end_group(p: subprocess.Popen, run: Path):
    """Stop what the agent started (shells, its tools' server, ffmpeg, python), so nothing writes to the run or loads
    the Mac once it has ended: first its process group, then what was left without a parent and names the run, such
    as an ffmpeg that framx started in a session of its own."""
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(p.pid, sig)
        except (ProcessLookupError, PermissionError):
            break
        try:
            p.wait(timeout=10)
        except subprocess.TimeoutExpired:
            pass
        time.sleep(1)
    ps = subprocess.run(["ps", "-axo", "pid=,ppid=,pgid=,command="], capture_output=True, text=True).stdout
    for line in ps.splitlines():
        pid, ppid, pgid, *cmd = line.split(None, 3)
        if ppid == "1" and cmd and f"{run}/" in cmd[0]:
            try:
                if pgid == pid:  # it leads a group of its own: the group goes with it
                    os.killpg(int(pgid), signal.SIGKILL)
                else:
                    os.kill(int(pid), signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass


def run_one(out: Path, tools: Path, name: str, arm: str, k: int = 1, stop: threading.Event | None = None,
            frozen: dict | None = None) -> dict | None:
    task = TASKS[name]
    run = run_dir(out, name, arm, k)
    done = run / "run.json"
    if done.exists():
        r = json.loads(done.read_text())
        if not r.get("invalid"):
            return r
        set_aside(out, run)
    if stop is not None and stop.is_set():
        return None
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
    cmd = command(arm, text, run, task["brief"])
    started, load0, t0 = now(), os.getloadavg()[0], time.time()
    with open(run / "log.jsonl", "w") as log:
        p = subprocess.Popen(cmd, cwd=run, env=env_for(run, tools, arm),
                             stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            code = p.wait(timeout=TIMEOUT)
        except subprocess.TimeoutExpired:
            code = "timeout"
        end_group(p, run)
    seconds, load1 = round(time.time() - t0, 1), os.getloadavg()[0]
    redact(run / "log.jsonl")
    got = parse_log(run / "log.jsonl")
    result, tools_used, offered = got["result"], got["tools"], got["offered"]
    u = result.get("usage") or {}
    r = {"task": name, "arm": arm, "repeat": k, "exit": code, "seconds": seconds, "turns": result.get("num_turns"),
         "started": started, "load": [round(load0, 2), round(load1, 2)], "claude_code": got["version"],
         "notional_usd": result.get("total_cost_usd"), "tool_calls": sum(tools_used.values()), "tools": tools_used,
         "tokens_in": sum(u.get(f) or 0 for f in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")),
         "tokens_out": u.get("output_tokens"), "summary": (result.get("result") or "")[-1500:],
         "output": str(output) if output.exists() else None,
         "framx_tools": sum(t.startswith(("mcp__framx__", "mcp__vidx__")) for t in offered or []),
         "generate_offered": "mcp__framx__generate" in (offered or []),
         "generated": [{f: v for f, v in json.loads(g.read_text()).items() if f in ("images", "video_seconds")}
                       | {"tasks": len(json.loads(g.read_text()).get("tasks", {}))} for g in run.rglob(".gen-usage.json")]}
    reason = invalid_reason(code, result, got["error"])
    if not reason and arm != "bare" and r["framx_tools"] == 0:
        reason = f"tools: the {arm} arm's server offered no tools, so the run was a bare one"
    if reason:
        r["invalid"] = reason
    elif result.get("is_error"):
        r["agent_error"] = (result.get("result") or "")[:300]
    if frozen is not None and (changed := keep_material(out, frozen, run)):
        r["material_added"] = changed
    done.write_text(json.dumps(r, indent=1))
    print(f"{run.name}: {seconds:.0f} s, exit {code}, output {'yes' if output.exists() else 'NO'}"
          + (f", INVALID ({reason})" if reason else ""), flush=True)
    if reason and reason.startswith(("usage limit", "login")) and stop is not None:
        stop.set()  # the next runs would end the same way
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


AMOUNT = re.compile(r"(\d{1,3}(?:[,.]\d{3})+|\d+(?:\.\d+)?)(?:\s*(k|m|thousand|million)(?![a-z]))?", re.I)
SPACED = re.compile(r"(?<![\d,.])\d{1,3}(?:\s\d{3})+(?!\d|[,.]\d)")  # 398 298: one number or two


def amounts(text: str) -> list[float]:
    """Numbers of a thousand or more in a line of text: 398,298, 398.3K, $0.4M, 1.2 million. Groups parted by
    spaces (398 298) are read as one number as well, since a space also parts two numbers."""
    found = []
    for m in AMOUNT.finditer(text):
        grouped = re.fullmatch(r"\d{1,3}(?:[,.]\d{3})+", m[1])
        value = float(re.sub(r"[,.]", "", m[1]) if grouped else m[1]) * {"k": 1e3, "thousand": 1e3, "m": 1e6, "million": 1e6}.get((m[2] or "").lower(), 1)
        if value >= 1000:
            found.append(value)
    return found + [float(re.sub(r"\s", "", m[0])) for m in SPACED.finditer(text)]


def totals_on_screen(video: Path, totals, every: float = 0.5) -> dict:
    """Whether the picture shows each total to 2%, as Apple Vision reads a frame every half second. Where OCR finds
    neither, look at the frames by eye."""
    from framx import ocr
    from framx.media import ffmpeg
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run([ffmpeg(), "-v", "error", "-i", str(video), "-vf", f"fps={1 / every:g}", f"{tmp}/f%05d.png"],
                       check=True)
        frames = sorted(Path(tmp).glob("f*.png"))
        r = subprocess.run([ocr.ocr_tool()], input="\n".join(map(str, frames)), capture_output=True, text=True,
                           env={**os.environ, "FRAMX_OCR_LANGUAGES": "en-US"}, check=True)
    seen = [(round(i * every, 2), v) for i, line in enumerate(r.stdout.splitlines())
            for x in json.loads(line)["lines"] for v in amounts(x.get("text", ""))]
    hits = [[t for t, v in seen if abs(v / total - 1) <= 0.02] for total in totals]
    return {"targets": [round(t) for t in totals], "found": [bool(h) for h in hits], "at": [h[:3] for h in hits],
            "read": sorted({round(v) for _, v in seen})[:60]}


def score_one(out: Path, name: str, arm: str, k: int = 1) -> dict:
    from framx import capcheck, follow, sound
    from framx.media import ffmpeg, probe
    task = TASKS[name]
    run = run_dir(out, name, arm, k)
    clip = run / "clip.mp4"
    s = {"task": name, "arm": arm, "repeat": k, "delivered": clip.exists()}
    if not clip.exists():
        return s
    p = probe(clip)
    w, h, dur = p["width"], p["height"], p["duration"]
    want_w, want_h = task["size"]
    tol = 0.1 if task.get("exact") else 0.1 * task["length"]
    s |= {"size": [w, h], "size_ok": (w, h) == (want_w, want_h), "seconds": round(dur, 2),
          "length_off": round(dur - task["length"], 2), "length_ok": abs(dur - task["length"]) <= tol}
    plain = remux(clip, out / "scored" / f"{run.name}.mp4", ffmpeg())
    t0 = time.time()
    r = capcheck.check_video(str(plain), use_cloud=False)
    s["check_s"] = round(time.time() - t0, 1)
    found = [f["detail"] for f in r["findings"]]
    s["findings"] = found
    s["ready"] = not found
    s["measurements"] = r["measurements"]
    m = re.search(r"checked (\d+) caption lines against (\d+) spoken words", " ".join(r["measurements"]))
    s["caption_lines"] = int(m[1]) if m else 0
    kinds = {"caption wrong": "wrong caption words", "caption unsure": "possibly wrong caption words",
             "unsettled": "could not settle", "past cut": "stays on screen past a cut",
             "loud stop": "while it is still loud", "out of time": "out of time with the speech",
             "distortion": "sound is clipped", "dead air": "dead air"}
    s["kinds"] = {k: sum(v in d for d in found) for k, v in kinds.items()}
    s["lufs"], s["peak"] = sound.measure(sound.decode(str(plain))) if p["audio"] else (None, None)
    src = probe(material(out, task["sources"][0])) if task["sources"] else None
    if src and src["width"] and abs(w / h - src["width"] / src["height"]) > 0.1:  # reframed: did the frame cut people off?
        rows = follow.subjects(str(plain), 0, dur, every=0.5)
        s["edge_cut_s"] = edge_seconds(rows, 0.5)
        s["face_cut_s"] = edge_seconds(rows, 0.5, faces_only=True)
    if p["audio"] and task.get("beats"):
        cuts = capcheck.scene_cuts(plain)
        offs = beat_offsets(plain, cuts)
        s["cuts"] = len(cuts)
        s["beat_offsets"] = offs
        s["on_beat"] = sum(o <= 0.035 for o in offs)
    if task.get("totals"):
        s["totals"] = totals_on_screen(plain, task["totals"])
    return s


# --- judging ---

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


def outcome(votes: list[dict]) -> str:
    """A win when both orders name the same clip, "same" when both say so, otherwise "split"."""
    w = {v["winner"] for v in votes}
    return w.pop() if len(w) == 1 else "split"


def judged(rng: random.Random, pair: list, ask) -> dict:
    """Both orders' votes and the winner, or the error that stopped this pair, which the next judge run asks again."""
    try:
        votes = both_orders(rng, pair, ask)
    except (RuntimeError, ValueError, LookupError, OSError, subprocess.SubprocessError) as e:
        return {"error": str(e)[:500]}
    return {"votes": votes, "winner": outcome(votes)}


def transcript_ask(brief: str, said: dict):
    """A function that asks the transcript judge about two arms' transcripts, A first."""
    def ask(first, second):
        with tempfile.TemporaryDirectory() as tmp:
            return judge_pair(brief, said[first], said[second], Path(tmp))
    return ask


def judge_tag(model: str, fps: float | None) -> str:
    """The name of an audiovisual judge's results: one file per model and picture rate, so they never mix."""
    return model + (f"-{fps:g}fps" if fps else "")


def both_orders(rng: random.Random, pair: list, ask) -> list[dict]:
    """Ask in both orders, the first chosen at random; each vote says which of the pair it picked."""
    order = list(pair)
    rng.shuffle(order)
    votes = []
    for first, second in (order, order[::-1]):
        v = ask(first, second)
        votes.append({"A": first, "B": second, **v, "winner": {"A": first, "B": second}.get(v.get("better"), "same")})
    return votes


# The audiovisual judge: an OpenAI-style chat request with both clips inline, as each route documented it on
# 2026-12-04. "mb" is the largest clip the route takes inline (None where it states no limit), and "fps" whether a
# request may set the rate at which the model samples the picture.
JUDGES = {
    "gemini-4-carbon": {"url": "https://openrouter.ai/api/v1/chat/completions", "model": "google/gemini-4-carbon",
                        "mb": None, "fps": False, "provider": {"order": ["google-vertex"], "allow_fallbacks": False}},
    "qwen3.8-omni-flash": {"url": "https://dashscope-intl.aliyuncs.com/compatible-mode/v1/chat/completions",
                           "model": "qwen3.8-omni-flash", "mb": 7.5, "fps": True},  # under 10 MB as base64
    "doubao-seed-2-1-lite": {"url": "https://ark.cn-beijing.volces.com/api/v3/chat/completions",
                             "model": "doubao-seed-2-1-lite-260915", "mb": 24, "fps": True},  # two in a 64 MB body
}
AV_PROMPT = ("Two editors each made a video for the brief below: video A and video B above, each with its sound. "
             "Watch and listen to both in full, then judge them as finished videos someone would post: the picture "
             "(framing, cuts, legible text, visual defects), the sound (clear speech or music, levels, cuts, sync with "
             "the picture) and how well each meets the brief. Say \"same\" when neither is clearly better.\n\n"
             "Brief: {brief}\n\n"
             "Answer with JSON only: {{\"better\": \"A\", \"B\" or \"same\", \"picture\": one sentence, "
             "\"sound\": one sentence, \"brief\": one sentence}}")
JUDGE_ENCODE = ["-c:v", "libx264", "-preset", "medium", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "192k", "-map_metadata", "-1", "-map_chapters", "-1",
                "-fflags", "+bitexact", "-flags:v", "+bitexact", "-flags:a", "+bitexact", "-movflags", "+faststart"]


def judge_encode(src: Path, dst: Path, vf: str = "", af: str = "", start: float = 0.0, crf: int = 18):
    """The re-encode every clip gets before a judge sees it, with any damage in the same pass: H.264 at the brief's CRF
    in BT.709 (an untagged picture taken as BT.709, as players take HD), AAC at 192 kb/s, no metadata, bit-exact."""
    from framx.media import ffmpeg
    tags = subprocess.run([ffmpeg(), "-hide_banner", "-i", str(src)], capture_output=True, text=True).stderr
    m = re.search(r"Video: .*?, (?:yuvj?\d+p\w*)\(([^)]*)\)", tags)
    tagged = m and re.search(r"\b(bt709|smpte170m|bt470bg|bt2020nc|smpte240m|fcc)\b", m[1].split("/")[0])
    matrix = ("scale=in_color_matrix=" + ("auto" if tagged else "bt709") + ":out_color_matrix=bt709:out_range=tv,"
              "format=yuv420p,setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709:range=tv")
    cmd = [ffmpeg(), "-v", "error", "-y", *(["-ss", f"{start:.3f}"] if start else []), "-i", str(src),
           "-map", "0:v:0", "-map", "0:a:0?", "-vf", ",".join(x for x in (vf, matrix) if x), *(["-af", af] if af else []),
           *JUDGE_ENCODE, "-crf", str(crf), str(dst)]
    subprocess.run(cmd, check=True)


def judge_folder(out: Path) -> tuple[Path, Path, dict]:
    folder = out / "judge" / "clips"
    folder.mkdir(parents=True, exist_ok=True)
    keyfile = out / "judge" / "key.json"
    return folder, keyfile, json.loads(keyfile.read_text()) if keyfile.exists() else {}


def judge_copy(out: Path, run: str, crf: int | None = None) -> Path:
    """The run's clip as the judge gets it: the same re-encode as every other clip, under a random name. The key that
    maps names to runs is OUT/judge/key.json."""
    folder, keyfile, key = judge_folder(out)
    name = next((n for n, v in key.items() if v.get("run") == run), None)
    old_crf = key[name].get("crf", 18) if name else 18
    if name and (folder / name).is_file() and crf in (None, old_crf):
        return folder / name
    crf = crf or old_crf
    name = name or f"{secrets.token_hex(6)}.mp4"
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        encoded = Path(tmp) / name
        judge_encode(out / "runs" / run / "clip.mp4", encoded, crf=crf)
        encoded.replace(folder / name)
    key[name] = {"run": run, "crf": crf}
    staging = keyfile.with_suffix(".tmp")
    staging.write_text(json.dumps(key, indent=1))
    staging.replace(keyfile)
    return folder / name


def brief_copies(out: Path, runs: list[str], limit: int = 24_000_000) -> dict:
    """All delivered edits of one brief share a CRF and fit in a two-video Ark request."""
    files = {run: judge_copy(out, run) for run in runs}
    if not files:
        return files
    _, _, key = judge_folder(out)
    levels = {key[p.name].get("crf", 18) for p in files.values()}
    crf = max(levels)
    # Finish a brief interrupted during a previous re-encode before judging its pairs.
    if len(levels) > 1:
        files = {run: judge_copy(out, run, crf) for run in runs}
    if max(p.stat().st_size for p in files.values()) <= limit and crf == 18:
        return files
    target = limit * 23 / 24
    while max(p.stat().st_size for p in files.values()) >= target:
        if crf == 51:
            raise ValueError("the brief's clips exceed the inline limit even at CRF 51")
        crf = min(crf + 3, 51)
        files = {run: judge_copy(out, run, crf) for run in runs}
    return files


def verdict(text: str) -> dict:
    m = re.search(r"\{.*\}", text or "", re.S)
    v = json.loads(m[0]) if m else {}
    if v.get("better") not in ("A", "B", "same"):
        raise ValueError(f"the judge gave no verdict: {(text or '')[:300]!r}")
    return {k: v.get(k) for k in ("better", "picture", "sound", "brief")}


def av_request(judge: dict, brief: str, a: Path, b: Path, fps: float | None = None, *, question: str = "") -> dict:
    """The request: the two clips and the brief, and nothing else (no path, run or arm)."""
    def clip(p: Path) -> dict:
        part = {"url": "data:video/mp4;base64," + base64.b64encode(p.read_bytes()).decode()}
        return {"type": "video_url", "video_url": part | ({"fps": fps} if fps else {})}
    content = [{"type": "text", "text": "Video A:"}, clip(a), {"type": "text", "text": "Video B:"}, clip(b),
               {"type": "text", "text": question or AV_PROMPT.format(brief=brief)}]
    body = {"model": judge["model"], "messages": [{"role": "user", "content": content}]}
    if "provider" in judge:
        body["provider"] = judge["provider"]
    return body


def av_send(judge: dict, body: dict, parse=verdict) -> tuple[dict, dict]:
    key = os.environ.get("FRAMX_JUDGE_API_KEY")
    if not key:
        sys.exit("set FRAMX_JUDGE_API_KEY in the environment")
    url = os.environ.get("FRAMX_JUDGE_URL") or judge["url"]
    req = urllib.request.Request(url, data=json.dumps(body).encode(),
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=900) as resp:
                if not body.get("stream"):
                    data = json.loads(resp.read())
                    return parse(data["choices"][0]["message"]["content"]), data.get("usage") or {}
                text, usage = "", {}
                for raw in resp:
                    line = raw.decode().strip()
                    if line.startswith("data:") and line != "data: [DONE]":
                        chunk = json.loads(line[5:])
                        text += "".join((c.get("delta") or {}).get("content") or "" for c in chunk.get("choices") or [])
                        usage = chunk.get("usage") or usage
                return parse(text), usage
        except urllib.error.HTTPError as e:
            if e.code not in (429, 500, 502, 503, 504) or attempt == 3:
                raise RuntimeError(f"the judge's API answered {e.code}: {e.read()[:300]!r}") from None
        except (urllib.error.URLError, TimeoutError):
            if attempt == 3:
                raise
        time.sleep(30 * (attempt + 1))


def av_ask(judge: dict, brief: str, files: dict, dry: Path | None = None, fps: float | None = None):
    """A function that asks the audiovisual judge about two of `files` (label: path), A first."""
    if fps and not judge["fps"]:
        sys.exit(f"{judge['model']} takes no fps on this route")
    def ask(first, second):
        a, b = files[first], files[second]
        for p in (a, b):
            if judge["mb"] and p.stat().st_size > judge["mb"] * 2 ** 20:
                raise RuntimeError(f"{p.name} is {p.stat().st_size / 2 ** 20:.1f} MB, over the {judge['mb']} MB this "
                                   f"route takes inline")
        body = av_request(judge, brief, a, b, fps)
        if dry:  # the request as it would go, each clip's data replaced by its size
            for part in body["messages"][0]["content"]:
                if part["type"] == "video_url":
                    part["video_url"]["url"] = f"<{len(part['video_url']['url'])} characters>"
            dry.mkdir(parents=True, exist_ok=True)
            (dry / f"{a.stem}-{b.stem}.json").write_text(json.dumps(body, indent=1))
            return {"better": "same", "dry_run": True}
        v, usage = av_send(judge, body)
        return v | {"usage": usage}
    return ask


def probe_judge(out: Path, model: str, fps: float | None, dry_run: bool = False, send=None):
    """Check that the route receives sound, a short visual event and two full-size clips before judging edits."""
    from framx.media import ffmpeg

    judge, tag = JUDGES[model], judge_tag(model, fps)
    if fps and not judge["fps"]:
        raise ValueError(f"{model} takes no fps on this route")
    folder = out / "judge" / "probe"
    folder.mkdir(parents=True, exist_ok=True)
    plain, spoken, flash = [folder / f"{n}.mp4" for n in ("plain", "spoken", "flash")]
    base = [ffmpeg(), "-v", "error", "-y"]
    picture = ["-f", "lavfi", "-i", "color=c=0x243348:s=320x180:r=30:d=5"]
    subprocess.run([*base, *picture, "-c:v", "libx264", str(plain)], check=True)
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        voice = Path(tmp) / "speech.aiff"
        subprocess.run(["say", "-v", "Samantha", "-o", str(voice), "Seventy three."], check=True)
        subprocess.run([*base, "-i", str(plain), "-i", str(voice), "-c:v", "copy", "-af", "adelay=1000,apad",
                        "-t", "5", "-c:a", "aac", str(spoken)], check=True)
    subprocess.run([*base, *picture, "-vf", "drawbox=c=white:t=fill:enable='between(n,72,74)'",
                    "-c:v", "libx264", str(flash)], check=True)
    clips, _, key = judge_folder(out)
    largest = sorted((clips / name for name, row in key.items() if "run" in row),
                     key=lambda p: p.stat().st_size, reverse=True)[:2]
    if len(largest) != 2:
        raise ValueError("prepare at least two run copies with judge --av --dry-run before the probe")
    speech = ('Which video contains speech and what number do you hear? Answer with JSON only: '
              '{"video": "A", "B" or "neither", "number": an integer or null}.')
    questions = [("speech_first", spoken, plain, speech), ("speech_second", plain, spoken, speech),
                 ("flash", plain, flash, 'Which video has a white flash, and at what time? Answer with JSON only: '
                                         '{"video": "A", "B" or "neither", "seconds": a number or null}.'),
                 ("size", *largest, 'Describe one visible detail from each video. Answer with JSON only: '
                                    '{"A": one short sentence, "B": one short sentence}.')]
    path = folder / f"dry-{tag}.json" if dry_run else folder.parent / "probe.json"
    results = json.loads(path.read_text()) if path.exists() else {}
    result = results.setdefault(tag, {"model": judge["model"], "fps": fps, "requests": {}})
    send = send or av_send
    for name, a, b, question in questions:
        if result["requests"].get(name, {}).get("answer") is not None:
            continue
        body = av_request(judge, "", a, b, fps, question=question)
        row = {"bytes": [a.stat().st_size, b.stat().st_size]}
        if dry_run:
            row["question"] = question
        else:
            try:
                reply, usage = send(judge, body, parse=str)
            except (OSError, RuntimeError, ValueError) as exc:
                row["error"] = str(exc)[:500]
            else:
                obj = re.search(r"\{.*\}", reply, re.S)
                try:
                    answer = json.loads(obj[0]) if obj else None
                except ValueError:
                    answer = None
                row.update(answer=answer, reply=reply, usage=usage)
        result["requests"][name] = row
        if not dry_run:
            rows = result["requests"]
            result["hears_number"] = all((rows.get(k, {}).get("answer") or {}).get("video") == letter and
                                         str(rows[k]["answer"].get("number")) == "73"
                                         for k, letter in (("speech_first", "A"), ("speech_second", "B")))
        staging = path.with_suffix(".tmp")
        staging.write_text(json.dumps(results, indent=1, ensure_ascii=False))
        staging.replace(path)
        if "error" in row:
            raise RuntimeError(row["error"])
    return result


# --- control pairs for the audiovisual judge, from an earlier round's clips ---

CONTROLS = [  # (damage, run): "same" is one clip under two names; each damage is applied to two clips
    ("same", "sports-montage-bare"), ("same", "sports-montage-vidx"), ("same", "keynote-exact-bare"),
    ("same", "mandarin-vertical-bare"), ("same", "panel-exchange-vidx"), ("same", "tim-short-music-bare"),
    ("mute-second-half", "sports-montage-bare"), ("mute-second-half", "sports-montage-vidx"),
    ("picture-late-0.25", "sports-montage-bare"), ("picture-late-0.25", "sports-montage-vidx"),
    ("picture-late-0.7", "ted-linkedin-bare"), ("picture-late-0.7", "tim-tiktok-vidx"),
    ("first-word-cut", "greta-square-bare"), ("first-word-cut", "tim-tiktok-bare"),
    ("black-0.5", "keynote-exact-vidx"), ("black-0.5", "panel-exchange-bare"),
    ("360p", "ted-linkedin-vidx"), ("360p", "tim-short-music-vidx"),
    ("louder-8db", "greta-square-vidx"), ("louder-8db", "mandarin-vertical-vidx"),
]


def attack(audio, sr: int, start: float) -> float:
    """Where the first loud syllable at or after `start` begins: the first 20 ms at most 12 dB below the loudest
    20 ms of the second that follows."""
    import numpy as np
    win = sr // 50
    seg = np.asarray(audio[int(start * sr):int(start * sr) + sr], dtype=float)
    blocks = seg[: len(seg) // win * win].reshape(-1, win)
    db = 10 * np.log10(np.mean(blocks ** 2, axis=1) + 1e-12)
    return round(float(start) + 0.02 * int(np.argmax(db >= db.max() - 12)), 3)


def first_word(video: Path) -> tuple[float, float, float]:
    """The first word Whisper hears in the first 20 s, as Whisper times it, and where its sound begins. Whisper
    often starts that word at 0.0 after a quiet lead-in, so the sound decides where it is heard."""
    import mlx_whisper
    from framx.media import SR, load_audio
    audio = load_audio(video)[: SR * 20]
    r = mlx_whisper.transcribe(audio, path_or_hf_repo=WHISPER, word_timestamps=True,
                               condition_on_previous_text=False, temperature=0)
    w = next(w for s in r["segments"] for w in s.get("words") or [])
    return float(w["start"]), float(w["end"]), attack(audio, SR, w["start"])


def damage(kind: str, clip: Path) -> dict:
    """ffmpeg's arguments for one kind of damage to a finished clip, and what was done."""
    from framx.media import probe
    p = probe(clip)
    d, w, h = p["duration"], p["width"], p["height"]
    mid = d / 2
    if kind == "mute-second-half":
        return {"af": f"volume=0:enable='gte(t,{mid:.3f})'"}
    if kind == "louder-8db":
        return {"af": f"volume=8dB:enable='gte(t,{mid:.3f})'"}
    if kind.startswith("picture-late-"):
        late = float(kind.rsplit("-", 1)[1])
        return {"vf": f"tpad=start_duration={late}:start_mode=clone,trim=duration={d:.3f},setpts=PTS-STARTPTS"}
    if kind == "black-0.5":
        return {"vf": f"drawbox=x=0:y=0:w=iw:h=ih:color=black:t=fill:enable='between(t,{mid - 0.25:.3f},{mid + 0.25:.3f})'"}
    if kind == "360p":
        small = (round(w * 360 / h / 2) * 2, 360) if w >= h else (360, round(h * 360 / w / 2) * 2)
        return {"vf": f"scale={small[0]}:{small[1]}:flags=bilinear,scale={w}:{h}:flags=bilinear"}
    if kind == "first-word-cut":  # the copy starts 50 ms into the first word's sound
        a, b, heard = first_word(clip)
        return {"start": round(heard + 0.05, 3), "word": [round(a, 3), round(b, 3)], "heard": heard}
    raise ValueError(kind)


def build_controls(out: Path, clips: Path):
    """The control pairs in OUT/judge: clips re-encoded like the runs' copies under random names, OUT/judge/controls.json
    with each pair and the brief its clips were made for, and their roles in OUT/judge/key.json."""
    folder, keyfile, key = judge_folder(out)
    pairs_file = out / "judge" / "controls.json"
    pairs = json.loads(pairs_file.read_text()) if pairs_file.exists() else {}
    clean = {}  # run: its re-encode, made once
    for i, (kind, run) in enumerate(CONTROLS, 1):
        pid = f"c{i:02d}"
        if pid in pairs:
            continue
        src = clips / run / "clip.mp4"
        task = max((t for t in TASKS if run.startswith(t + "-")), key=len)
        if run not in clean:
            clean[run] = folder / f"{secrets.token_hex(6)}.mp4"
            judge_encode(src, clean[run])
        a, b = f"{secrets.token_hex(6)}.mp4", f"{secrets.token_hex(6)}.mp4"
        shutil.copyfile(clean[run], folder / a)
        note = {}
        if kind == "same":
            shutil.copyfile(clean[run], folder / b)
        else:
            note = damage(kind, src)
            judge_encode(src, folder / b, vf=note.get("vf", ""), af=note.get("af", ""), start=note.get("start", 0.0))
        source = f"{clips.name}/{run}"
        key[a] = {"control": pid, "kind": kind, "role": "copy" if kind == "same" else "clean", "source": source}
        key[b] = {"control": pid, "kind": kind, "role": "copy" if kind == "same" else "damaged", "source": source} | note
        files = [a, b]
        random.shuffle(files)
        pairs[pid] = {"task": task, "files": files}
        keyfile.write_text(json.dumps(key, indent=1))
        pairs_file.write_text(json.dumps(pairs, indent=1))
        print(pid, kind, run, flush=True)
    for p in clean.values():
        p.unlink(missing_ok=True)


def control_results(out: Path, saved: dict) -> dict:
    """The pass rule for one audiovisual judge: the clean clip in both orders in at least 12 of the 14 damaged pairs,
    and never one file in both orders of an identical pair. Also: the pairs whose answer depends on the order, and
    those not judged for an error."""
    key = json.loads((out / "judge" / "key.json").read_text())
    rows, kinds = [], {}
    for pid, j in sorted((pid, j) for pid, j in saved.items() if "winner" in j):
        kind = key[j["votes"][0]["A"]]["kind"]
        clean = next((f for f in j["files"] if key[f]["role"] == "clean"), None)
        ok = j["winner"] in ("same", "split") if kind == "same" else j["winner"] == clean
        picks = [v["better"] for v in j["votes"]]
        rows.append({"pair": pid, "kind": kind, "winner": key.get(j["winner"], {}).get("role", j["winner"]),
                     "ok": ok, "differs": len({v["winner"] for v in j["votes"]}) > 1,
                     "position": picks[0] == picks[1] and picks[0] in ("A", "B")})
        kinds.setdefault(kind, []).append(ok)
    damaged = [r for r in rows if r["kind"] != "same"]
    same = [r for r in rows if r["kind"] == "same"]
    return {"pairs": rows, "damaged_ok": sum(r["ok"] for r in damaged), "damaged": len(damaged),
            "identical_ok": sum(r["ok"] for r in same), "identical": len(same),
            "passed": len(damaged) == 14 and len(same) == 6 and sum(r["ok"] for r in damaged) >= 12
            and all(r["ok"] for r in same),
            "blind_to": sorted(k for k, oks in kinds.items() if k != "same" and len(oks) == 2 and not any(oks)),
            "order_differs": sum(r["differs"] for r in rows), "same_position": sum(r["position"] for r in rows),
            "of": len(rows), "errors": sorted(pid for pid, j in saved.items() if "winner" not in j)}


def previous_arms(out: Path) -> list[str]:
    path = out / "arms.json"
    if path.exists():
        return json.loads(path.read_text())
    # Runs made before arms were recorded still have a directory per task and arm.
    return [arm for arm in ALL_ARMS if any((out / "runs" / f"{n}-{arm}").is_dir() for n in TASKS)]


def finished(run: Path) -> dict | None:
    """The run's record when it ended with a result; None while it runs, after it was stopped, or when it was none."""
    path = run / "run.json"
    r = json.loads(path.read_text()) if path.exists() else None
    return None if not r or r.get("invalid") else r


def put_back(out: Path, frozen: dict, why: str):
    """Put OUT/material back as `frozen` lists it, keeping what was there in OUT/invalid."""
    aside = out / "invalid" / f"material-{time.strftime('%Y%m%d-%H%M%S')}"
    if left := keep_material(out, frozen, aside):
        print(f"{why}: {', '.join(left)}. OUT/material is back as the batch found it; what was there is in {aside}",
              flush=True)


def repeats_of(out: Path, task: str, arm: str) -> set[int]:
    return {k for _, t, a, k in run_folders(out) if t == task and a == arm}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("step", choices=["preflight", "run", "score", "judge", "probe", "controls", "report"])
    ap.add_argument("out", type=Path)
    ap.add_argument("--only", nargs="+", choices=list(TASKS))
    ap.add_argument("--arms", nargs="+", choices=ALL_ARMS)
    ap.add_argument("--parallel", type=int, default=1)
    ap.add_argument("--repeats", type=int, default=1)
    ap.add_argument("--seed", type=int)
    ap.add_argument("--av", action="store_true", help="the audiovisual judge")
    ap.add_argument("--judge-model", choices=list(JUDGES))
    ap.add_argument("--controls", action="store_true", help="judge the control pairs instead of the runs")
    ap.add_argument("--judge-fps", type=float, help="the rate the judge samples the picture at, where the route takes one")
    ap.add_argument("--dry-run", action="store_true", help="write the judge's requests without their clips, send none")
    ap.add_argument("--clips", type=Path, help="controls: the folder of an earlier round's runs")
    a = ap.parse_args()
    out = a.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    previous = previous_arms(out)
    a.arms = a.arms or previous or list(ARMS)
    if len(a.arms) != len(set(a.arms)):
        ap.error("each arm may appear only once")
    if a.step == "judge" and not a.controls and (CANDIDATE not in a.arms or len(a.arms) < 2):
        ap.error(f"judge compares {CANDIDATE} with each other arm: pass --arms with it and at least one more")
    if (a.av or a.step == "probe") and not a.judge_model:
        ap.error("--av needs --judge-model")
    if a.step == "judge" and (a.controls or a.dry_run) and not a.av:
        ap.error("--controls and --dry-run are for the audiovisual judge: pass --av and --judge-model")
    names = a.only or DEFAULT_TASKS
    if not a.only and a.step in ("score", "judge"):
        names = list(dict.fromkeys(t for _, t, arm, _ in run_folders(out) if arm in a.arms))
    if a.step in ("preflight", "run"):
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
        for arm in a.arms:
            with tempfile.TemporaryDirectory(dir=out) as tmp:
                preflight(Path(tmp), out / "tools", arm)
            print(f"{arm}: preflight passed")
        if a.step == "preflight":
            return
        if (out / "material-pristine").is_dir():  # a batch under way: undo what an interrupted run left
            put_back(out, listing(out / "material-pristine"), "OUT/material differed from the batch's start")
        for name in names:
            for source in [*TASKS[name]["sources"], *filter(None, [TASKS[name].get("music")])]:
                if source != "song.wav" and not material(out, source).is_file():
                    sys.exit(f"{name} needs {source} in {out / 'material'} or {SOURCES}")
        tools = setup(out)
        record_versions(out, versions(shell_path(tools, out / "runs" / "-")))
        # A subset rerun keeps the original judging order. New arms join the existing comparison.
        order = a.arms if set(previous).issubset(a.arms) else list(dict.fromkeys([*previous, *a.arms]))
        with tempfile.NamedTemporaryFile(mode="w", dir=out, delete=False) as manifest:
            json.dump(order, manifest)
        Path(manifest.name).replace(out / "arms.json")
        jobs = job_order(out, names, a.arms, a.repeats, a.seed)
        frozen, stop = freeze_material(out), threading.Event()
        failing = {}  # runs in a row without a result: for the service, or for an arm's missing tools

        def job(j):
            # side by side, one run's changes to OUT/material cannot be told from another's: put back after the batch
            r = run_one(out, tools, *j, stop=stop, frozen=frozen if a.parallel == 1 else None)
            why = (r or {}).get("invalid", "")
            what = "service" if why.startswith("service") else r["arm"] if why.startswith("tools") else None
            if what:
                failing[what] = failing.get(what, 0) + 1
                if failing[what] >= 3:
                    stop.set()  # the next runs would end the same way
                elif not stop.is_set():
                    time.sleep(SERVICE_PAUSE)
            elif r and not why:
                failing.pop("service", None)
                failing.pop(r["arm"], None)
            return r
        with ThreadPoolExecutor(a.parallel) as pool:
            results = list(pool.map(job, jobs))
        if a.parallel > 1:
            put_back(out, frozen, "runs side by side changed OUT/material")
        left = [run_dir(out, n, arm, k).name for (n, arm, k), r in zip(jobs, results) if not r or r.get("invalid")]
        if left:
            down = ["the service works" if w == "service" else f"the {w} arm's tools work"
                    for w, n in failing.items() if n >= 3]
            why = (f" once {down[0]} again: three runs in a row failed on it" if down else
                   " once the limit resets or the login works" if stop.is_set() else "")
            print(f"{len(left)} of {len(jobs)} runs have no result yet: {' '.join(left)}. Run the same command again "
                  f"to run them{why}.", flush=True)
            sys.exit(3 if stop.is_set() else 0)
    elif a.step == "score":
        os.environ["FRAMX_DATA"], os.environ["FRAMX_CACHE"] = str(out / "score-data"), str(out / "score-cache")
        use_model_cache(out / "score-cache")
        path = out / "scores.json"
        scores = json.loads(path.read_text()) if path.exists() else {}
        for key, n, arm, k in run_folders(out, a.arms):
            if n not in names or arm not in a.arms:
                continue
            run = out / "runs" / key
            delivered = (run / "clip.mp4").exists()
            if not finished(run) or (key in scores and not scores[key].get("error")
                                     and (scores[key].get("delivered") or not delivered)):
                continue
            try:
                scores[key] = score_one(out, n, arm, k)
            except Exception as e:  # one clip that cannot be measured stops no other; the next score tries it again
                scores[key] = {"error": f"{type(e).__name__}: {e}"[:500]}
            path.write_text(json.dumps(scores, indent=1))
            print(key, json.dumps({f: v for f, v in scores[key].items() if f not in ("findings", "measurements")}),
                  flush=True)
    elif a.step == "controls":
        if not a.clips:
            ap.error("controls needs --clips, the folder of an earlier round's runs")
        build_controls(out, a.clips.expanduser().resolve())
    elif a.step == "probe":
        probe_judge(out, a.judge_model, a.judge_fps, dry_run=a.dry_run)
    elif a.step == "judge" and a.controls:
        judge, tag = JUDGES[a.judge_model], judge_tag(a.judge_model, a.judge_fps)
        pairs = json.loads((out / "judge" / "controls.json").read_text())
        path = out / f"judge-controls-{tag}.json"
        got = json.loads(path.read_text()) if path.exists() and not a.dry_run else {}
        dry = out / "judge" / "requests" / tag if a.dry_run else None
        rng = random.Random(7)
        for pid, pair in pairs.items():
            if "winner" in got.get(pid, {}):
                continue
            files = {f: out / "judge" / "clips" / f for f in pair["files"]}
            ask = av_ask(judge, TASKS[pair["task"]]["brief"], files, dry, a.judge_fps)
            entry = {"files": pair["files"], "model": a.judge_model, "fps": a.judge_fps}
            got[pid] = entry | judged(rng, pair["files"], ask)
            if not a.dry_run:
                path.write_text(json.dumps(got, indent=1))
            print(pid, got[pid].get("winner") or f"error: {got[pid]['error']}", flush=True)
    elif a.step == "judge":
        tag = judge_tag(a.judge_model, a.judge_fps) if a.av else None
        path = out / (f"judge-av-{tag}.json" if a.av else "judge.json")
        got = json.loads(path.read_text()) if path.exists() and not a.dry_run else {}
        asked = {(j["task"], j["repeat"], frozenset(j["pair"])) for j in judgements(got)}
        dry = out / "judge" / "requests" / tag if a.dry_run else None
        rng = random.Random(7)
        for n in names:
            if a.av:
                copies = brief_copies(out, [name for name, task, _, _ in run_folders(out) if task == n
                                            and finished(out / "runs" / name) and (out / "runs" / name / "clip.mp4").is_file()])
            if not a.av and (not TASKS[n].get("speech", True) or TASKS[n].get("narrator") or not TASKS[n]["sources"]):
                continue  # the transcript judge reads what clips cut from one spoken recording say
            for other in [arm for arm in a.arms if arm != CANDIDATE]:
                for k in sorted(repeats_of(out, n, CANDIDATE) & repeats_of(out, n, other)):
                    key, pair = f"{n}:{other}:r{k}", [CANDIDATE, other]
                    runs = {arm: run_dir(out, n, arm, k) for arm in pair}
                    if (n, k, frozenset(pair)) in asked or not all(
                            finished(r) and (r / "clip.mp4").exists() for r in runs.values()):
                        continue
                    entry = {"task": n, "repeat": k, "pair": pair}
                    if a.av:
                        files = {arm: copies[runs[arm].name] for arm in pair}
                        ask = av_ask(JUDGES[a.judge_model], TASKS[n]["brief"], files, dry, a.judge_fps)
                        entry |= {"files": {arm: f.name for arm, f in files.items()}, "model": a.judge_model,
                                  "fps": a.judge_fps}
                    else:
                        entry["transcripts"] = {arm: transcript(r / "clip.mp4") for arm, r in runs.items()}
                        ask = transcript_ask(TASKS[n]["brief"], entry["transcripts"])
                    got[key] = entry | judged(rng, pair, ask)
                    if not a.dry_run:
                        path.write_text(json.dumps(got, indent=1, ensure_ascii=False))
                    print(key, got[key].get("winner") or f"error: {got[key]['error']}", flush=True)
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


def judgements(saved: dict) -> list[dict]:
    """Every pair a judge gave a verdict on, once. Files from before repeats keyed a task's pair by the task alone;
    where a later key judged the same pair, the later one counts."""
    found, seen = [], set()
    for key, j in sorted(saved.items(), key=lambda kv: ":" not in kv[0]):
        task, k = j.get("task") or key.split("+")[0], j.get("repeat", 1)
        pair = j.get("pair") or sorted(j.get("transcripts", {}))
        if "winner" not in j or (task, k, frozenset(pair)) in seen:
            continue
        seen.add((task, k, frozenset(pair)))
        found.append({"task": task, "repeat": k, "pair": pair, "winner": j["winner"]})
    return found


def tally(found: list[dict], arms) -> dict:
    """Per arm compared with the candidate: its wins, the candidate's, and the split and same pairs."""
    out = {}
    for other in [a for a in arms if a != CANDIDATE]:
        mine = [j for j in found if set(j["pair"]) == {CANDIDATE, other}]
        if mine:
            out[other] = {CANDIDATE: sum(j["winner"] == CANDIDATE for j in mine),
                          other: sum(j["winner"] == other for j in mine),
                          "split": sum(j["winner"] == "split" for j in mine), "same": sum(j["winner"] == "same" for j in mine)}
    return out


def spread(values) -> dict | None:
    v = [x for x in values if x is not None]
    return {"median": round(median(v), 2), "min": min(v), "max": max(v)} if v else None


def report(out: Path, arms=None):
    arms = arms or previous_arms(out) or list(ARMS)
    scores = json.loads((out / "scores.json").read_text()) if (out / "scores.json").exists() else {}
    counted = json.loads((out / "render_counts.json").read_text()) if (out / "render_counts.json").exists() else {}
    rows, invalid = [], []
    for key, n, arm, k in run_folders(out, arms):
        path = out / "runs" / key / "run.json"
        if arm not in arms or not path.exists():
            continue
        r = json.loads(path.read_text())
        if r.get("invalid"):
            invalid.append({"run": key, "reason": r["invalid"]})
            continue
        calls = render_calls(out / "runs" / key / "log.jsonl") if arm != "bare" else counted.get(key, {})
        rows.append(r | {"run": key, "repeat": k, "development": n in DEVELOPMENT, "score": scores.get(key, {}),
                         "renders": calls})
    invalid += [{"run": p.parent.name, "reason": json.loads(p.read_text()).get("invalid")}
                for p in sorted((out / "invalid").glob("*/run.json"))]
    by_transcript = json.loads((out / "judge.json").read_text()) if (out / "judge.json").exists() else {}
    transcript_judge = judgements(by_transcript)
    av_runs = {p.stem.removeprefix("judge-av-"): json.loads(p.read_text()) for p in sorted(out.glob("judge-av-*.json"))}
    av_controls = {p.stem.removeprefix("judge-controls-"): json.loads(p.read_text())
                   for p in sorted(out.glob("judge-controls-*.json"))}
    av_judge = {tag: judgements(saved) for tag, saved in av_runs.items()}
    judge_errors = [f"{tag} {key}: {j['error']}" for files in ({"transcript": by_transcript}, av_runs, av_controls)
                    for tag, saved in files.items() for key, j in saved.items() if "error" in j]
    print("| run | minutes | input tokens (k) | full renders | range previews | dry runs | delivered | size | length (s) "
          "| READY | findings | LUFS | load at start |")
    print("|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for r in rows:
        s, c = r["score"], r["renders"]
        print(f"| {r['run']} | {r['seconds'] / 60:.1f} | {r['tokens_in'] / 1000:,.0f} | {c.get('full', '')} | "
              f"{c.get('range', '')} | {c.get('dry_run', '')} | {'yes' if s.get('delivered') else 'no'} | "
              f"{'ok' if s.get('size_ok') else s.get('size')} | {s.get('seconds')} | "
              f"{'' if not s.get('delivered') else 'yes' if s.get('ready', not s.get('findings')) else 'no'} | "
              f"{len(s.get('findings') or [])} | {s.get('lufs')} | {(r.get('load') or [''])[0]} |")
    cells = {}
    for n in TASKS:
        for arm in arms:
            mine = [r for r in rows if r["task"] == n and r["arm"] == arm]
            if not mine:
                continue
            sc = [r["score"] for r in mine if r["score"].get("delivered")]
            cells.setdefault(n, {})[arm] = {
                "runs": len(mine), "delivered": len(sc), "ready": sum(bool(s.get("ready", not s.get("findings"))) for s in sc),
                "minutes": spread(round(r["seconds"] / 60, 1) for r in mine),
                "tokens_in": spread(r["tokens_in"] for r in mine), "tokens_out": spread(r["tokens_out"] for r in mine),
                "full_renders": spread(r["renders"].get("full") for r in mine),
                "range_previews": spread(r["renders"].get("range") for r in mine),
                "dry_runs": spread(r["renders"].get("dry_run") for r in mine)}
    print("\n| brief | arm | runs | delivered | READY | minutes, median (range) | input tokens (M), median (range) "
          "| full renders | range previews | dry runs |")
    print("|---|---|---|---|---|---|---|---|---|---|")
    show = lambda x, f="{:g}": "" if not x else f"{f.format(x['median'])} ({f.format(x['min'])}-{f.format(x['max'])})"
    for n, by_arm in cells.items():
        for arm, c in by_arm.items():
            tokens = c["tokens_in"] and {k: v / 1e6 for k, v in c["tokens_in"].items()}
            print(f"| {n}{' (development)' if n in DEVELOPMENT else ''} | {arm} | {c['runs']} | {c['delivered']} | "
                  f"{c['ready']} | {show(c['minutes'])} | {show(tokens, '{:.1f}')} | {show(c['full_renders'])} | "
                  f"{show(c['range_previews'])} | {show(c['dry_runs'])} |")
    loaded = [r["run"] for r in rows if (r.get("load") or [0])[0] > LOADED]
    for title, items in (("No result, run again on resume or set aside", [f"{x['run']}: {x['reason']}" for x in invalid]),
                         (f"Started above a load of {LOADED}", loaded),
                         ("Agent failures (results)", [f"{r['run']}: {r.get('agent_error') or r['exit']}" for r in rows
                                                       if r.get("agent_error") or r.get("exit") == "timeout"]),
                         ("Not scored, for an error (score again)", [f"{r['run']}: {r['score']['error']}" for r in rows
                                                                     if r["score"].get("error")]),
                         ("Not judged, for an error (judge again)", judge_errors)):
        if items:
            print(f"\n{title}:\n" + "\n".join(f"- {x}" for x in items))
    from framx import usage
    by_tool = {}
    for arm in arms:  # each run's Claude Code log, joined with the usage log of its own FRAMX_DATA
        agg, total, runs = {}, 0, 0
        for r in rows:
            run = out / "runs" / r["run"]
            if r["arm"] != arm or r["development"] or not (run / "log.jsonl").is_file():
                continue
            a = usage.attribute(run / "log.jsonl", usage.read(run / ".framx-data" / "usage.jsonl"))
            total, runs = total + a["input"]["total"], runs + 1
            for name, x in a["tools"].items():
                t = agg.setdefault(name, dict.fromkeys(("calls", "pictures", "added", "reread", "price", "tool_s"), 0)
                                   | {"framx_s": None})  # None: no call of it found in framx's usage logs
                for k in t:
                    if x[k] is not None:
                        t[k] = (t[k] or 0) + x[k]
        if not agg:
            continue
        by_tool[arm] = {"runs": runs, "input": total, "tools": dict(sorted(agg.items(), key=lambda kv: -kv[1]["reread"]))}
        print(f"\nBy tool, {arm}, {runs} runs of the briefs not used in development: {total / 1e6:.1f} M input tokens; "
              "tokens added and re-read are estimates; framx min only for calls found in framx's usage logs")
        print("| tool | calls | pictures | tokens added | re-read | share of input | price | tool min | framx min |")
        print("|---|---|---|---|---|---|---|---|---|")
        for name, t in by_tool[arm]["tools"].items():
            own = "" if t["framx_s"] is None else f"{t['framx_s'] / 60:.1f}"
            print(f"| {name} | {t['calls']} | {t['pictures']} | {t['added']:,} | {t['reread']:,} | "
                  f"{t['reread'] / total if total else 0:.1%} | ${t['price']:.2f} | {t['tool_s'] / 60:.1f} | {own} |")
    summary = {}
    for arm in arms:
        mine = [r for r in rows if r["arm"] == arm]
        sc = [r["score"] for r in mine if r["score"].get("delivered")]
        summary[arm] = {
            "runs": len(mine), "delivered": len(sc),
            "median_minutes": round(median(r["seconds"] for r in mine) / 60, 1) if mine else None,
            "size_ok": sum(bool(s.get("size_ok")) for s in sc), "length_ok": sum(bool(s.get("length_ok")) for s in sc),
            "ready": sum(bool(s.get("ready", not s.get("findings"))) for s in sc),
            "findings": sum(len(s.get("findings") or []) for s in sc),
            "edge_cut_s": round(sum(s.get("edge_cut_s", 0) for s in sc), 1),
            "face_cut_s": round(sum(s.get("face_cut_s", 0) for s in sc), 1),
            "tokens_in": sum(r["tokens_in"] for r in mine), "tokens_out": sum(r["tokens_out"] or 0 for r in mine),
            "notional_usd": round(sum(r["notional_usd"] or 0 for r in mine), 2),
        }
    tallies = {"transcript": tally(transcript_judge, arms)} | {tag: tally(f, arms) for tag, f in av_judge.items()}
    controls = {tag: control_results(out, saved) for tag, saved in av_controls.items()}
    for name, t in tallies.items():
        for other, c in t.items():
            print(f"\n{name} judge, {CANDIDATE} against {other}: " + ", ".join(f"{k} {v}" for k, v in c.items()))
    for tag, c in controls.items():
        print(f"\n{tag} on the controls: clean clip picked in {c['damaged_ok']} of {c['damaged']} damaged pairs, "
              f"{c['identical_ok']} of {c['identical']} identical pairs never one file in both orders: "
              f"{'passed' if c['passed'] else 'failed'}; answer differs with the order in {c['order_differs']} of "
              f"{c['of']}; blind to: {', '.join(c['blind_to']) or 'none'}"
              + (f"; not judged: {', '.join(c['errors'])}" if c["errors"] else ""))
    (out / "results.json").write_text(json.dumps({
        "runs": rows, "cells": cells, "summary": summary, "tools": by_tool, "invalid": invalid, "loaded": loaded,
        "judge": {"transcript": transcript_judge, "audiovisual": av_judge, "tally": tallies, "controls": controls,
                  "errors": judge_errors},
        "versions": json.loads((out / "versions.json").read_text()) if (out / "versions.json").exists() else None,
    }, indent=1, ensure_ascii=False))
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
