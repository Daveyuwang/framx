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
            m = runs.new_run("codex", sources[0] if sources else None, task["brief"],
                             "Portfolio" if mode == "variants" else None, task["length"], size, out,
                             more=sources[1:], propose=mode == "proposal").meta
            cases[f"{key}/{mode}"] = m

    def read():
        return dict(first={key: runs.first_prompt(m) for key, m in cases.items()},
                    revision={key: runs.change_prompt(m, "Keep the last frame.") for key, m in cases.items()},
                    discovery={key: creative.report(creative.discover(t["brief"])) for key, t in data["tasks"].items()})
    return read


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
                long_chars=len(long), long_bytes=len(long_body),
                ids=[[m["id"] for m in prompts.search(q)["matches"]] for q in queries])


def delivery():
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
    result = {}
    for name, timeline in timelines.items():
        output = Path.cwd() / f"{name}.mp4"
        render.render_timeline(timeline, output, use_defaults=False)
        report = capcheck.check_text(str(output), use_cloud=False)
        ready = report.startswith("READY")
        if ready != (name != "broken") or (not ready and "between bar lines" not in report):
            raise ValueError(f"Unexpected check for {name}\n{report}")
        info = media.probe(output)
        decode = [media.ffmpeg(), "-v", "error", "-i", str(output)]
        rgb = subprocess.check_output([*decode, "-pix_fmt", "rgb24", "-f", "rawvideo", "-"])
        pcm = subprocess.check_output([*decode, "-ac", "2", "-ar", "48000", "-f", "s16le", "-"])
        if len(rgb) != 72 * info["width"] * info["height"] * 3 or not pcm or not any(pcm):
            raise ValueError("Incomplete footage or silent audio")
        result[name] = dict(ready=ready, frames=72, stereo_samples=len(pcm)//4, media=info,
                            rgb_sha256=hashlib.sha256(rgb).hexdigest(), pcm_sha256=hashlib.sha256(pcm).hexdigest())
    return result


def sample(data):
    # This function runs inside each archive. Never import the checkout's matcher in the worker.
    for key in list(os.environ):
        if key.startswith("FRAMX_"):
            del os.environ[key]
    os.environ.update(FRAMX_DATA=str(Path.cwd() / "data"), FRAMX_CACHE=str(Path.cwd() / "cache"),
                      FRAMX_NONINTERACTIVE="1", HF_HUB_OFFLINE="1")
    from framx import runs
    os.environ["FRAMX_DISABLED_TOOLS"] = ",".join(runs.LOOP)
    ctx = asyncio.run(context())
    read = requests(data)
    before = read()
    result = dict(context=ctx, loaded="framx.prompts" in sys.modules, requests=before)
    if data["search"]:
        result["search"] = preview(data)
    if data["check"]:
        if before != read():
            raise ValueError("Preview changed production input")
        result["delivery"] = delivery()
    return result


def run(candidate, browser=False):
    import tiktoken
    from eval.agent_bench import TASKS
    from . import lookup, study
    plan = study.inputs()  # validates all 60 locked experimental inputs
    tasks = {k: dict(brief=v["brief"], sources=[], size=[1920, 1080], length=6) for k, v in plan["cases"].items()}
    tasks.update(TASKS)
    queries = list(lookup.queries())
    data = dict(tasks=tasks, queries=[q for q, _ in queries], hits=[q for q, allowed in queries if allowed], browser=browser)
    command = "from eval.quality.isolation import sample;print(json.dumps(sample(data)))"

    def worker(rev):
        return study._archived(rev, command, dict(data, search=rev != study.LEGACY, check=rev != PREVIEW))

    base, previous, current = map(worker, (study.LEGACY, PREVIEW, candidate))
    for key in ("context", "requests", "delivery"):
        for name, value in base[key].items():
            if current[key][name] != value:
                raise ValueError(f"0.8.3 differed at {key}/{name}")
    if current["loaded"] or previous["search"]["ids"] != current["search"]["ids"]:
        raise ValueError("Unexpected catalogue load or different matches")
    enc = tiktoken.get_encoding("o200k_base")

    def tokens(text):
        return len(enc.encode_ordinary(text))

    def profile(row):
        out = dict(default_catalogue_loaded=row["loaded"], tools=len(json.loads(row["context"]["tools"])),
                   tokens={k: tokens(v) for k, v in row["context"].items()})
        if report := row.get("search"):
            report.pop("ids")
            report["reply_tokens"] = stats([tokens(t) for t in report.pop("messages")])
            out["search"] = report
        return out

    return dict(revisions=dict(base=study.LEGACY, preview=PREVIEW, candidate=candidate),
                frozen_inputs=study.INPUT_SHA256, app_requests={k: len(v) for k, v in current["requests"].items()},
                encoding=enc.name, base=profile(base), preview=profile(previous), candidate=profile(current),
                delivery=current["delivery"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("revision", nargs="?", default="HEAD")
    parser.add_argument("--browser", action="store_true", help="also measure Chrome with Playwright")
    args = parser.parse_args()
    revision = subprocess.check_output(["git", "rev-parse", "--verify", args.revision + "^{commit}"], text=True).strip()
    print(json.dumps(run(revision, args.browser), indent=2, ensure_ascii=False))
