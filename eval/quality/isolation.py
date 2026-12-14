"""Offline release comparison. Run in a full checkout with tiktoken and local check models."""
import argparse
import asyncio
import hashlib
import json
import math
import os
import statistics
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

PREVIEW = "d48d95f310ea29fc2bb9180bd9dcbf8b87b55be0"


def stats(samples):
    return dict(n=len(samples), p50=round(statistics.median(samples), 4),
                p95=round(sorted(samples)[math.ceil(.95 * len(samples))-1], 4))


def timed(call):
    start = time.perf_counter_ns()
    value = call()
    return value, (time.perf_counter_ns() - start) / 1e6


async def context():
    from mcp import Client
    from framx import server
    async with Client(server.mcp) as client:
        tools = [t.model_dump(mode="json", exclude_none=True) for t in (await client.list_tools()).tools]
        instructions = server.mcp.instructions
    folder = Path(server.__file__).parent / "skills/framx"
    return dict(tools=json.dumps(tools, ensure_ascii=False, separators=(",", ":")), instructions=instructions,
                skill=(folder / "SKILL.md").read_text(), material=(folder / "references/material.md").read_text())


def requests(data):
    from framx import creative, feedback, runs
    feedback.remember("Keep the requested ending.", "Portfolio", confirmed=True, origin="note")
    cases = {}
    for key, task in data["tasks"].items():
        sources = task["sources"]
        size = "x".join(map(str, task["size"]))
        for mode in ("single", "variants", "proposal"):
            if mode == "proposal" and sources:
                continue
            out = ["/work/a.mp4", "/work/b.mp4"] if mode == "variants" else "/work/out.mp4"
            original = {"video_prompt": "off"} if data["preview"] and not sources else {}
            m = runs.new_run("codex", sources[0] if sources else None, task["brief"],
                             "Portfolio" if mode == "variants" else None, task["length"], size, out,
                             more=sources[1:], propose=mode == "proposal", **original).meta
            cases[f"{key}/{mode}"] = m

    # Repeat a short scene to isolate the cost of scanning long descriptions.
    single = next(m for m in cases.values() if not m["video"] and len(m["outputs"]) == 1 and not m["propose"])
    long = {name: dict(single, want=(line * (15000 // len(line) + 1))[:15000]) for name, line in (
        ("long_en", "A city street in the rain, cinematic camera. "),
        ("long_zh", "拍一段写实的街景，慢慢压暗路灯，镜头固定在车站。"))}

    def read():
        return dict(first={key: runs.first_prompt(m) for key, m in cases.items()},
                    revision={key: runs.change_prompt(m, "Keep the last frame.") for key, m in cases.items()},
                    long={key: runs.first_prompt(m) for key, m in long.items()},
                    discovery={key: creative.report(creative.discover(t["brief"])) for key, t in data["tasks"].items()})
    return read, cases, long


def preview(data):
    from framx import app, prompts, runs, server
    queries = data["queries"]
    # New interpreters for both builds. The previous discovery path already used the catalogue.
    python = [sys.executable, "-I", "-c"]
    setup = "import sys,time;sys.path.insert(0,'src');"
    cold = [timed(lambda: subprocess.check_output(
        [*python, setup + "from framx.cli import main;main()", "video-prompts", queries[0]]))[1] for _ in range(20)]
    first = [float(subprocess.check_output([*python, setup + "import framx;t=time.perf_counter_ns();"
             "from framx import prompts;prompts.search(sys.argv[1]);print((time.perf_counter_ns()-t)/1e6)",
             queries[0]])) for _ in range(20)]
    for q in queries:
        prompts.search(q)
    lookups = [timed(lambda: prompts.search(q))[1] for _ in range(25) for q in queries]
    hits = data["hits"]
    messages = [server.video_prompts(q) for q in hits]
    runs.statuses = lambda: [dict(id="codex", name="Codex", ready=True, detail="Available")]
    instance = app.App()
    port = instance.start(0)

    def send(brief):
        body = json.dumps(dict(want=brief, length=8, size=None)).encode()
        req = urllib.request.Request(f"http://127.0.0.1:{port}/api/video-prompts", body,
                                     {"X-Framx-Key": instance.key, "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=10) as reply:
            return reply.read()

    try:
        send(hits[0])
        samples = [timed(lambda: send(q)) for _ in range(20) for q in hits]
        long = "A Parisian city street. " + "A tram shimmers in the rain. " * 512
        long_body = send(long)
        cli_json = subprocess.check_output([*python, setup + "from framx.cli import main;main()",
                                            "video-prompts", long, "--json"])
        if not all(json.loads(body)["choices"] for body, _ in samples) or len(json.loads(long_body)["choices"]) != 2:
            raise ValueError("Unexpected empty or missing suggestion")
        browser = {}
        if data["browser"]:
            browser = json.loads(subprocess.check_output(["node", Path(__file__).with_name("response.cjs")],
                input=json.dumps(dict(url=instance.url("/new"), queries=hits)), text=True))
            for name in ("open", "replace"):
                browser[name] = stats(browser[name])
    finally:
        instance.server.shutdown()
        instance.server.server_close()
    return dict(first_ms=stats(first), warm_ms=stats(lookups), cli_ms=stats(cold), messages=messages, chrome_ms=browser,
                http_ms=stats([elapsed for _, elapsed in samples]), bytes=stats([len(b) for b, _ in samples]),
                long_chars=len(long), long_bytes=len(long_body), long_json_bytes=len(cli_json),
                ids=[[m["id"] for m in prompts.search(q)["matches"]] for q in queries])


def decode(command, *args):
    total, digest = 0, hashlib.sha256()
    with subprocess.Popen([*command, *args, "-"], stdout=subprocess.PIPE) as proc:
        for block in iter(lambda: proc.stdout.read(1 << 20), b""):
            digest.update(block)
            total += len(block)
        if proc.wait() or not total:
            raise ValueError("Could not decode the whole export")
    return total, digest.hexdigest()


def delivery(exports):
    """Three fresh exports, plus a broken music join to check that the gate is live."""
    from framx import capcheck, media, render
    from tests.helpers import make_music, make_video
    src = make_video(Path.cwd() / "input.mp4", fps=24)
    music = make_music(Path.cwd() / "beat.wav")
    cut = dict(size="640x360", fps=24, captions=False, video=[{"source": str(src), "in": 0, "out": 3}])
    turn = dict(cut, size="360x640", video=[dict(cut["video"][0], **{"in": 1.5}), dict(cut["video"][0], out=1.5)])
    bed = dict(source=str(music), role="music")
    title = dict(cut, overlays=[dict(text="The turn", start=1.2, end=2.9)])
    timelines = dict(original=cut, vertical=turn, title=dict(title, audio=[dict(bed, fade_out=.5)]),
                     broken=dict(title, audio=[bed]))
    for key, path in exports.items():
        timelines[key] = dict(size="960x540", fps=24, captions=False, video=[{"source": path, "in": 0, "out": 6}])
    result = {}
    for name, timeline in timelines.items():
        output = Path.cwd() / f"{name}.mp4"
        render.render_timeline(timeline, output, use_defaults=False)
        report = capcheck.check_video(str(output), use_cloud=False)
        issues = [f["kind"] for f in report["findings"]]
        expected = ["music_off_bar"] if name == "broken" else []
        if name not in exports and issues != expected:
            raise ValueError(f"Unexpected check for {name}: {issues}")
        info = media.probe(output)
        ffmpeg = [media.ffmpeg(), "-v", "error", "-xerror", "-i", str(output)]
        rgb, picture = decode(ffmpeg, "-fps_mode", "passthrough", "-pix_fmt", "rgb24", "-f", "rawvideo")
        pcm, audio = decode(ffmpeg, "-ac", "2", "-ar", "48000", "-f", "s16le")
        seconds = 6 if name in exports else 3
        if (rgb != 24 * seconds * info["width"] * info["height"] * 3 or info["fps"] != 24
                or abs(pcm//4 - 48000 * seconds) > 1024 or info["duration"] != seconds):
            raise ValueError(f"Unexpected length, frame rate or missing frames in {name}")
        silent = audio == hashlib.sha256(bytes(pcm)).hexdigest()
        if silent != (name in exports):
            raise ValueError(f"Unexpected silence or sound in {name}")
        result[name] = dict(ready=not issues, issues=issues, frames=24*seconds, stereo_samples=pcm//4, silent=silent,
                            media=info, rgb_sha256=picture, pcm_sha256=audio)
    return result


def clean_env():
    for key in list(os.environ):
        if key.startswith("FRAMX_"):
            del os.environ[key]
    os.environ.update(FRAMX_DATA=str(Path.cwd() / "data"), FRAMX_CACHE=str(Path.cwd() / "cache"),
                      FRAMX_NONINTERACTIVE="1", HF_HUB_OFFLINE="1")


def probe_inputs(rows, legacy):
    """Run in an archived build. Keep only a digest of each row's exact messages."""
    from functools import partial
    from unittest.mock import patch
    clean_env()
    from framx import creative, feedback, runs
    feedback.remember("Hold on the last frame.", "Portfolio", confirmed=True, origin="note")

    def digest(brief):
        m = dict(want=brief, video=None, length=9, size="1920x1080", output="/work/a.mp4", purpose=None)
        variants = dict(m, purpose="Portfolio", outputs=[m["output"], "/work/b.mp4"])
        messages = [creative.report(creative.discover(brief))]
        for case in (m, dict(m, propose=True), variants, dict(m, video="/work/source.mov")):
            messages.extend([runs.first_prompt(case), runs.change_prompt(case, "Make it quieter.")])
        return hashlib.sha256(json.dumps(messages).encode()).hexdigest()

    before = {key: digest(text) for key, text in rows.items()}
    if "framx.prompts" in sys.modules:
        raise ValueError("Ordinary production loaded the search index")
    if legacy:
        # Independent control for rows where the user declined examples or requested only an edit.
        with patch.object(creative, "discover", partial(creative.discover, examples=False)):
            return before, {key: digest(text) for key, text in rows.items()}
    from framx import prompts
    for key, text in rows.items():
        prompts.preview(text, 9, "1920x1080", [])
        if before[key] != digest(text):
            raise ValueError(f"Preview changed production input at {key}")
    return before


def compare_inputs(revision, datasets):
    """Permit only the removal of old examples on rows labelled for no suggestion."""
    from . import study
    rows = {f"{name}.{i}": row for name, cases in datasets.items() for i, row in enumerate(cases, 1)}
    queries = {key: text for key, (text, _) in rows.items()}

    def probe(ref, legacy):
        return study._archived(ref, "from eval.quality.isolation import probe_inputs;"
                               "print(json.dumps(probe_inputs(**data)))", dict(rows=queries, legacy=legacy))

    original, without_examples = probe(study.LEGACY, True)
    candidate = probe(revision, False)
    changed = [key for key in rows if candidate[key] != original[key]]
    unexpected = [key for key in changed if rows[key][1] or candidate[key] != without_examples[key]]
    if unexpected:
        raise ValueError(f"Unexpected production changes at {unexpected}")
    return dict(baseline=study.LEGACY, rows={k: len(v) for k, v in datasets.items()},
                identical_before_after_preview=len(rows), identical_to_baseline=len(rows)-len(changed),
                removed_legacy_examples=changed)


def sample(data):
    # This function runs inside each archive. Never import the checkout's matcher in the worker.
    clean_env()
    from framx import creative, runs
    os.environ["FRAMX_DISABLED_TOOLS"] = ",".join(runs.LOOP)
    if data.get("mode") == "interactive":
        del os.environ["FRAMX_NONINTERACTIVE"], os.environ["FRAMX_DISABLED_TOOLS"]
    if data.get("mode") == "generator":
        os.environ["FRAMX_GEN_API_KEY"] = "dummy"  # List tools only. Never call generate.
    ctx = asyncio.run(context())
    if "mode" in data:
        return ctx
    read, cases, long = requests(data)
    before = read()
    result = dict(context=ctx, loaded="framx.prompts" in sys.modules, requests=before)
    result["assembly_ms"] = {
        label: stats([timed(lambda: runs.first_prompt(m))[1] for _ in range(10)
                      for m in cases.values() if bool(m["video"]) == source])
        for label, source in (("footage", True), ("description", False))
    }
    for label, message in long.items():
        result["assembly_ms"][label] = stats([timed(lambda: runs.first_prompt(message))[1] for _ in range(60)])
    if data["search"]:
        result["search"] = preview(data)
    if data["check"]:
        if before != read():
            raise ValueError("Preview changed production input")
        for key, expected in data["examples"].items():
            example = creative.discover(data["tasks"][key]["brief"]).get("example")
            if example != expected:
                raise ValueError(f"The frozen base brief changed at {key}")
        result["delivery"] = delivery(data["exports"])
    return result


def run(candidate, browser=False, exports=None):
    import tiktoken
    from eval.agent_bench import TASKS
    from . import lookup, score, study
    plan = study.inputs()  # validates all 60 locked experimental inputs
    tasks = {k: dict(brief=v["brief"], sources=[], size=[1920, 1080], length=6) for k, v in plan["cases"].items()}
    tasks.update(TASKS)
    trial = score.read(score.RESULTS / "trial.json")
    files = {}
    for key in plan["cases"]:
        name = f"{key}-base"
        if study.digest(study.author_prompt(plan, key, "base")) != trial["art"][name]["prompt_sha256"]:
            raise ValueError(f"Unexpected author input for {key}")
        if exports and not trial["checks"][name]["failure"]:
            path = exports.resolve() / f"{name}.mp4"
            if study.digest(path.read_bytes()) != trial["checks"][name]["sha256"]:
                raise ValueError(f"Not the archived export for {key}")
            files[name] = str(path)
    queries = list(lookup.queries())
    data = dict(tasks=tasks, queries=[q for q, _ in queries], hits=[q for q, allowed in queries if allowed],
                browser=browser, exports=files, examples={k: v["old"] for k, v in plan["cases"].items()})
    command = "from eval.quality.isolation import sample;print(json.dumps(sample(data)))"

    def worker(rev):
        return study._archived(rev, command, dict(data, search=rev != study.LEGACY, check=rev != PREVIEW,
                                                  preview=rev == PREVIEW))

    base, previous, current = map(worker, (study.LEGACY, PREVIEW, candidate))
    for key in ("context", "requests", "delivery"):
        for name, value in base[key].items():
            if current[key][name] != value:
                raise ValueError(f"0.8.3 differed at {key}/{name}")
    if current["loaded"] or previous["search"]["ids"] != current["search"]["ids"]:
        raise ValueError("Unexpected catalogue load or different matches")
    modes = {}
    for mode in ("interactive", "generator"):
        old, new = (study._archived(ref, command, dict(mode=mode)) for ref in (study.LEGACY, candidate))
        if old != new:
            raise ValueError(f"MCP context differs for {mode}")
        modes[mode] = len(json.loads(new["tools"]))
    enc = tiktoken.get_encoding("o200k_base")

    def tokens(text):
        return len(enc.encode_ordinary(text))

    def profile(row):
        out = dict(loaded_after_discovery=row["loaded"], assembly_ms=row["assembly_ms"],
                   tools=len(json.loads(row["context"]["tools"])),
                   tokens={k: tokens(v) for k, v in row["context"].items()})
        if report := row.get("search"):
            report.pop("ids")
            report["reply_tokens"] = stats([tokens(t) for t in report.pop("messages")])
            out["search"] = report
        return out

    return dict(revisions=dict(base=study.LEGACY, preview=PREVIEW, candidate=candidate),
                unchanged_mcp_tool_counts=modes,
                frozen_inputs=study.INPUT_SHA256, app_requests={k: len(v) for k, v in current["requests"].items()},
                encoding=enc.name, base=profile(base), preview=profile(previous), candidate=profile(current),
                delivery=current["delivery"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("revision", nargs="?", default="HEAD")
    parser.add_argument("--browser", action="store_true", help="also measure Chrome with Playwright")
    parser.add_argument("--exports", type=Path, help="also re-export the original fingerprinted base films")
    args = parser.parse_args()
    revision = subprocess.check_output(["git", "rev-parse", "--verify", args.revision + "^{commit}"], text=True).strip()
    print(json.dumps(run(revision, args.browser, args.exports), indent=2, ensure_ascii=False))
