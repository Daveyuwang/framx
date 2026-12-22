"""Exercise a local agent's real MCP path from the first picture to a checked set of exports.

Run with uv run eval/agent_workflow.py /absolute/path/to/new-folder.
No agent subscription, downloaded models, network service or private media required.
"""

import argparse
import asyncio
import base64
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys

from mcp import Client
from mcp.client.stdio import StdioServerParameters

from framx import local_cut


def cut(root):
    source = str(shutil.copyfile(local_cut.MOVIE, root / "Speaker.mp4"))
    logo = str(shutil.copyfile(local_cut.SAMPLE / "wordmark.png", root / "Wordmark.png"))

    def shot(name, start, end):
        return {"source": source, "story": name, "in": start, "out": end, "mute": True}

    return {
        "size": "1280x720", "fps": 30,
        "video": [
            shot("Turn the dial", 0, 2.5),
            shot("Pulse on the grille", 2.5, 4.5),
            {"title": ["On the move."], "duration": 2, "story": "Promise",
             "background": "#111214", "motion": {"style": "wave", "label": "MONO / M01", "accent": "#FF602D"}},
            shot("Reveal the speaker", 4.5, 8),
            shot("Name the product", 8, 10),
        ],
        "overlays": [{"image": logo, "box": [0, 0, 1, 1], "start": 10.125, "end": 12, "fade": .15}],
        "audio": [{"source": source, "role": "music"}],
        "fade_out": .2, "loudness": -16, "captions": False,
    }


# Macro shots can fill a tall frame. Reserve a separate band for the logo on the final reveal.
LAYOUTS = {
    "9:16": {"video": {
        "0": {"focus": [.63, .5]},
        "1": {"focus": [.63, .5]},
        "3": {"focus": [.653, .5]},
        "4": {"fit": "pad", "region": [.315, 0, .685, 1], "background": "#E9E8E4"},
    }, "overlays": {"0": {"region": [.065, .31, .27, .31], "box": [.34, .14, .32, .11]}}},
    "1:1": {"video": {"0": {"focus": [.63, .5]}, "1": {"focus": [.36, .5]},
                       "3": {"focus": [.52, .5]}, "4": {"fit": "pad", "region": [.16, 0, .84, 1], "background": "#E9E8E4"}},
            "overlays": {"0": {"region": [.065, .31, .27, .31], "box": [.406, .018, .188, .13]}}},
}


def verify(condition, detail):
    if not condition:
        raise RuntimeError(str(detail))


async def run(client, root):
    async def call(tool, *, evidence=None, **args):
        result = await client.call_tool(tool, args)
        verify(not result.is_error and result.structured_content, result.content[0].text)
        row = result.structured_content
        print(tool, row.get("status") or row.get("mode"), flush=True)
        if evidence:
            for kind, path in evidence.items():
                item = next((c for c in result.content if c.type == kind), None)
                verify(item, row.get("preview_errors", f"Missing {kind}"))
                data = item.data
                (root / path).write_bytes(base64.b64decode(data) if isinstance(data, str) else data)
        return row

    first, revised = root / "Mono.mp4", root / "Mono v2.mp4"
    plan = cut(root)
    v1 = await call("edit_video", output=str(first), timeline=plan, check="full",
                    evidence={"image": "First cut.jpg"})
    verify(v1["status"] == "ready", v1.get("check"))
    original = hashlib.sha256(first.read_bytes()).digest()
    saved = await call("prepare_edit", video=str(first), pictures=False)
    verify(saved["timeline"] == plan and saved["version"] == v1["version"], "First edit was not recoverable")
    v2 = await call(
        "edit_video", base=str(first), version=saved["version"], output=str(revised),
        replace={"/video/2/title/0": "Turn it up."}, check="full", listen_from=0,
        rules={"version": 1, "preserve": [{"track": "mix"}],
               "require": [{"op": "change_within", "track": "picture", "window_s": [4.5, 6.5]}]},
        evidence={"image": "Revised.jpg", "audio": "Listen.wav"},
    )
    verify(v2["status"] == "ready" and v2["comparison"]["verification"] == "pass",
           [v2.get("comparison"), v2.get("check")])
    verify(hashlib.sha256(first.read_bytes()).digest() == original, "The original film changed")
    expected = deepcopy(plan)
    expected["video"][2]["title"] = ["Turn it up."]
    final = await call("prepare_edit", video=str(revised), pictures=False)
    verify(final["timeline"] == expected, "The revision modified more than one line")
    pair = final["revision"]
    verify(pair["available"] and pair["verification"] == "pass" and pair["base"] == str(first)
           and pair["version"] == v1["version"] and pair["edits"] == [
               {"path": "/video/2/title/0", "before": "On the move.", "after": "Turn it up."}], pair)
    export = dict(video=str(revised), version=final["version"], directory=str(root / "Social"),
                  sizes=list(LAYOUTS), layouts=LAYOUTS, check="full")
    await call("deliver_versions", **export, dry_run=True, preview_times=[1, 8.4, 11],
               evidence={"image": "Framing.jpg"})
    verify(not (root / "Social").exists(), "The draft preview published a delivery")
    delivery = await call("deliver_versions", **export)
    rows = delivery["versions"]
    verify(len(rows) == 2 and delivery["status"] == "ready" and all(r["mix"] == "pass" for r in rows), delivery)
    verify(all(r["frames"] == 360 for r in [v1, v2, *rows]), "Expected twelve seconds at thirty fps")
    (root / "Layouts.json").write_text(json.dumps(LAYOUTS, indent=2) + "\n")
    report = {"frames": v2["frames"], "seconds": v2["duration"], "edit": "Turn it up.",
              "original_unchanged": True, "rules": pair["rules"], "timeline_changes": pair["edits"],
              "measured": pair["changes"], "coverage": pair["coverage"],
              "deliveries": json.loads(Path(delivery["manifest"]).read_text())}
    (root / "Results.json").write_text(json.dumps(report, indent=2) + "\n")
    print(revised, delivery["sheet"], sep="\n")


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, help="A new folder for the sources, edits and local state")
    root = parser.parse_args().folder.expanduser().resolve()
    if root.exists():
        parser.error(f"{root} already exists. Choose a new folder.")
    root.mkdir(parents=True)
    env = {"FRAMX_DATA": str(root / "state/data"), "FRAMX_CACHE": str(root / "state/cache"),
           "FRAMX_NO_BROWSER": "1", "FRAMX_NONINTERACTIVE": "1", "HF_HUB_OFFLINE": "1",
           "HOME": str(root / "state"), "PATH": os.environ["PATH"]}
    server = StdioServerParameters(command=sys.executable, args=["-m", "framx", "mcp"], env=env)
    async with Client(server) as client:
        await run(client, root)


if __name__ == "__main__":
    asyncio.run(main())
