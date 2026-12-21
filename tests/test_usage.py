"""framx usage: the per-call log the MCP server writes, the static footprint, and attribution of a Claude Code log."""
import asyncio
import base64
import json
import os
import struct
import subprocess
import sys
from pathlib import Path
from unittest import mock

from mcp import Client
from mcp.types import Implementation

from tests.helpers import IsolatedTestCase, make_music
from framx import doctor, feedback, render, server, usage


def rows() -> list[dict]:
    path = feedback.data_dir() / "usage.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


class TestUsageLog(IsolatedTestCase):

    def setUp(self):
        super().setUp()
        server.JOBS._jobs.clear()

    def tearDown(self):
        server.JOBS._jobs.clear()
        super().tearDown()

    def test_each_call_writes_one_line_of_sizes_with_stages_notes_and_pictures(self):
        out, task_out = self.root / "card.mp4", self.root / "card-task.mp4"
        timeline = {"size": "160x160", "captions": False, "purpose": "a private purpose",
                    "video": [{"title": ["a private title"], "duration": 1.0, "background": "#202430"}]}

        async def run():
            async with Client(server.mcp, mode="legacy", client_info=Implementation(name="usage-test", version="1")) as client:
                rpc = client.session._dispatcher.send_raw_request
                args = {"output": str(out), "timeline": timeline}
                done = await rpc("tools/call", {"name": "render", "arguments": args,
                                                "_meta": {"claudecode/toolUseId": "toolu_render"}})
                self.assertFalse(done.get("isError"), done)
                seen = await rpc("tools/call", {"name": "frames", "arguments": {"video": str(out), "times": [0.2, 0.6],
                                                                                 "width": 160}})
                created = await rpc("tools/call", {"name": "render", "arguments": {"output": str(task_out), "timeline": timeline},
                                                   "task": {"ttl": 60000}})
                await rpc("tasks/result", {"taskId": created["task"]["taskId"]})
                return args, done, seen

        with mock.patch.dict(os.environ, {"FRAMX_RUN": "run-7"}):
            args, done, seen = asyncio.run(run())
        lines = (feedback.data_dir() / "usage.jsonl").read_text()
        self.assertNotIn("a private title", lines)
        self.assertNotIn("a private purpose", lines)
        first, frames, task = rows()
        self.assertEqual({k: first[k] for k in ("v", "framx", "pid", "run", "call", "tool", "task", "ok", "error")},
                         {"v": 1, "framx": server.__version__, "pid": os.getpid(), "run": "run-7", "call": "toolu_render",
                          "tool": "render", "task": False, "ok": True, "error": None})
        self.assertEqual(first["client"], "usage-test 1")
        self.assertEqual(first["args"], {"chars": len(json.dumps(args, separators=(",", ":"))), "output": str(out),
                                         "timeline": 4})
        self.assertEqual(first["out"], {"text_chars": len(done["content"][0]["text"]), "images": []})
        self.assertGreater(first["wall_s"], 0)
        self.assertEqual([m for _, m in first["stages"]],
                         ["building timeline graph", "mixing sound", "encoding video", "finalising output", "done"])
        self.assertEqual([t for t, _ in first["stages"]], sorted(t for t, _ in first["stages"]))
        self.assertEqual({k: first["notes"][k] for k in ("mode", "frames", "changed")}, {"mode": "full", "frames": 30,
                                                                                        "changed": None})
        self.assertLessEqual(first["notes"]["seconds"], first["wall_s"] + 0.01)  # each rounded
        pictures = [base64.b64decode(c["data"]) for c in seen["content"] if c["type"] == "image"]
        self.assertEqual(frames["out"]["images"], [[160, 160, len(p)] for p in pictures])
        self.assertEqual(frames["args"], {"chars": frames["args"]["chars"], "video": str(out), "times": 2, "width": 160})
        self.assertIsNone(frames["call"])
        self.assertEqual((task["tool"], task["task"], task["notes"]["mode"]), ("render", True, "full"))
        self.assertIn("encoding video", [m for _, m in task["stages"]])
        self.assertGreaterEqual(task["wall_s"] + 0.01, task["notes"]["seconds"])

        s = usage.summary(usage.read(run="run-7"))
        self.assertEqual((s["render"]["calls"], s["render"]["errors"], s["frames"]["pictures"]), (2, 0, len(pictures)))
        self.assertEqual(len(s["render"]["stages"]), 3)
        self.assertEqual(s["frames"]["tokens_est"], round(frames["out"]["text_chars"] / 3.0) + len(pictures) * (6 * 6 + 39))
        self.assertEqual(usage.read(run="another"), [])
        self.assertEqual(len(usage.read(since_days=1)), 3)
        self.assertIn("render | 2 | 0 |", usage.summary_text(usage.read(), "usage.jsonl"))

    def test_off_or_failing_recording_leaves_the_call_alone(self):
        async def call():
            async with Client(server.mcp) as client:
                return await client.call_tool("profile", {})

        with mock.patch.dict(os.environ, {"FRAMX_USAGE_LOG": "0"}):
            quiet = asyncio.run(call())
        self.assertFalse(quiet.is_error)
        self.assertFalse((feedback.data_dir() / "usage.jsonl").exists())
        (feedback.data_dir() / "usage.jsonl").mkdir()  # the log cannot be written
        result = asyncio.run(call())
        self.assertFalse(result.is_error)
        self.assertEqual(result.content[0].text, quiet.content[0].text)
        usage.note("render", mode="full")  # outside a call: nothing
        usage.stage(None, "done")

    def test_notes_stay_with_the_tool_they_describe(self):
        bed = make_music(self.media_dir / "bed.wav")

        async def run():
            async with Client(server.mcp) as client:
                for name, args in (("music", {"file": str(bed)}), ("snap", {"times": [1.1], "to": "beats", "file": str(bed)}),
                                   ("music", {"file": str(bed)})):
                    self.assertFalse((await client.call_tool(name, args)).is_error)

        asyncio.run(run())
        self.assertEqual([(r["tool"], r["notes"]) for r in rows()],
                         [("music", {"music_cache": "miss"}), ("snap", {}), ("music", {"music_cache": "hit"})])
        card = {"size": "160x160", "captions": False, "video": [{"color": "#202430", "duration": 1.0}]}
        notes = {}
        for tool in ("check_video", "render"):  # check_video draws frames again with render's code
            token = usage.CURRENT.set({"tool": tool, "notes": {}})
            try:
                render.render_timeline(card, self.root / f"{tool}.mov", use_defaults=False, preview_frames=[0, 2])
                notes[tool] = usage.CURRENT.get()["notes"]
            finally:
                usage.CURRENT.reset(token)
        self.assertEqual(notes["check_video"], {})
        self.assertEqual((notes["render"]["mode"], notes["render"]["frames"]), ("preview", 2))

    def test_a_failed_call_records_its_error(self):
        async def call():  # the 2026-07-28 protocol, where the client names itself in each request
            async with Client(server.mcp, client_info=Implementation(name="usage-test", version="1")) as client:
                return await client.call_tool("frames", {"video": str(self.root / "missing.mp4"), "times": [1]})

        self.assertTrue(asyncio.run(call()).is_error)
        (row,) = rows()
        self.assertEqual((row["tool"], row["ok"], row["error"], row["client"]), ("frames", False, "ValueError", "usage-test 1"))
        self.assertEqual(row["args"]["video"], str(self.root / "missing.mp4"))


@mock.patch.dict(os.environ, {"FRAMX_MCP_FULL": "1"})
class TestStatic(IsolatedTestCase):

    def test_static_sizes_are_the_tool_list_a_client_receives(self):
        s = usage.static(["render"])

        async def listed():
            async with Client(server.mcp) as client:
                return (await client.list_tools()).tools, client.instructions

        tools, instructions = asyncio.run(listed())
        seen = [t for t in tools if "model" in (((t.meta or {}).get("ui") or {}).get("visibility") or ["model"])]
        chars = {t.name: len(json.dumps({"name": "mcp__framx__" + t.name, "description": t.description or "",
                                         "input_schema": t.input_schema}, ensure_ascii=False, separators=(",", ":")))
                 for t in seen}
        self.assertNotIn("framx_app_action", chars)
        self.assertEqual({t["name"]: t["chars"] for t in s["tools"]}, chars)
        self.assertEqual(s["total"]["chars"], sum(chars.values()))
        self.assertEqual(s["without"]["chars"], sum(chars.values()) - chars["render"])
        self.assertEqual(s["instructions"]["chars"], len(instructions))
        self.assertEqual(bool(s["instructions"]["flags"]), len(instructions) > 4096)
        self.assertEqual(s["tools"][0]["name"], "render")
        render_def = next(t for t in tools if t.name == "render")
        self.assertEqual(bool(s["tools"][0]["flags"]), len(render_def.description) > 4096)
        check = doctor.instructions()
        self.assertEqual(check["ok"], True if len(instructions) <= 4096 else None)
        self.assertIn(f"{len(instructions):,}", check["detail"])
        seen = {}  # live, doctor reads what the server it starts sends: its launch script may set the generator
        self.assertTrue(doctor.handshake([sys.executable, "-m", "framx", "mcp"], seen)["ok"])
        self.assertEqual(seen["instructions"], instructions)
        self.assertIn("the last 904 never reach", doctor.instructions("x" * 5000)["detail"])
        with mock.patch.dict(sys.modules, {"framx.server": None}):  # a server that does not import: a warning
            self.assertEqual(doctor.instructions()["ok"], None)
            self.assertIn("could not read them: ModuleNotFoundError", doctor.instructions()["detail"])
        with self.assertRaises(ValueError):
            usage.static(["no_such_tool"])

    def test_static_counts_the_tools_this_shell_hides_and_names_them(self):
        whole = usage.static()
        env = {**os.environ, "FRAMX_DISABLED_TOOLS": "export,adopt"}
        run = lambda *args: subprocess.run([sys.executable, "-m", "framx", "usage", "--static", *args], env=env,
                                           capture_output=True, text=True, check=True).stdout
        s = json.loads(run("--without", "export,adopt", "--json"))
        self.assertEqual(s["total"], whole["total"])
        self.assertEqual(s["hidden_here"], ["adopt", "export"])
        sizes = {t["name"]: t["chars"] for t in s["tools"]}
        self.assertEqual(s["without"]["chars"], s["total"]["chars"] - sizes["export"] - sizes["adopt"])
        self.assertIn(f"all {whole['total']['tools']} |", run())
        self.assertIn("FRAMX_DISABLED_TOOLS in this shell hides adopt, export", run())
        self.assertEqual(whole["hidden_here"], [])


def png(w: int, h: int) -> str:
    return base64.b64encode(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + struct.pack(">II", w, h) + b"\x08\x02\x00\x00\x00").decode()


def stream_log(path: Path) -> dict:
    """A small Claude Code stream-json log: three main-thread API calls, a frames call and a Bash call between them,
    and a subagent's call that is not the main thread's."""
    usage_of = lambda i, w, r: {"input_tokens": i, "cache_creation_input_tokens": w, "cache_read_input_tokens": r,
                                "cache_creation": {"ephemeral_5m_input_tokens": 0, "ephemeral_1h_input_tokens": w},
                                "output_tokens": 5}
    calls = [usage_of(3, 9000, 12000), usage_of(2, 2400, 21000), usage_of(2, 300, 23400)]
    at = lambda s: f"2026-12-06T10:00:{s:02d}.000Z"
    said = lambda mid, u, content, s, parent=None: {"type": "assistant", "parent_tool_use_id": parent, "timestamp": at(s),
                                                    "message": {"id": mid, "model": "claude-sonnet-5-5", "usage": u,
                                                                "content": content}}
    back = lambda uid, content, s: {"type": "user", "parent_tool_use_id": None, "timestamp": at(s),
                                    "message": {"content": [{"type": "tool_result", "tool_use_id": uid, "content": content}]}}
    events = [
        {"type": "system", "subtype": "init", "tools": ["Bash", "mcp__framx__frames"]},
        {"type": "system", "subtype": "thinking_tokens", "estimated_tokens": 600, "estimated_tokens_delta": 600},
        said("m0", calls[0], [{"type": "thinking", "thinking": ""}], 1),
        said("m0", calls[0], [{"type": "tool_use", "id": "tu1", "name": "mcp__framx__frames",
                               "input": {"video": "/a.mp4", "times": [1, 2]}}], 1),
        said("sub", usage_of(1, 50000, 0), [{"type": "text", "text": "x" * 900}], 2, parent="tu9"),
        back("tu1", [{"type": "text", "text": "a.mp4 at 1.00 s"}, {"type": "image", "source": {
            "type": "base64", "media_type": "image/png", "data": png(560, 280)}}], 3),
        said("m1", calls[1], [{"type": "tool_use", "id": "tu2", "name": "Bash", "input": {"command": "ls"}}], 4),
        back("tu2", "a.mp4", 5),
        said("m2", calls[2], [{"type": "text", "text": "Done."}], 6),
    ]
    totals = {k: sum(c[k] for c in calls) for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")}
    model = {"inputTokens": totals["input_tokens"], "outputTokens": 400, "cacheReadInputTokens": totals["cache_read_input_tokens"],
             "cacheCreationInputTokens": totals["cache_creation_input_tokens"], "cacheCreationEphemeral5mInputTokens": 0,
             "cacheCreationEphemeral1hInputTokens": totals["cache_creation_input_tokens"]}
    price = (model["inputTokens"] * 2 + model["cacheCreationInputTokens"] * 4 + model["cacheReadInputTokens"] * 0.1
             + model["outputTokens"] * 10) / 1e6
    events.append({"type": "result", "subtype": "success", "duration_ms": 6000, "duration_api_ms": 2500,
                   "total_cost_usd": price, "usage": {**totals, "output_tokens": 400},
                   "modelUsage": {"claude-sonnet-5-5": {**model, "costUSD": price}}})
    path.write_text("".join(json.dumps(e) + "\n" for e in events))
    return {"input": sum(totals.values()), "price": price, "ctx": [sum(c[k] for k in totals) for c in calls]}


class TestAttribute(IsolatedTestCase):

    def test_attribution_adds_up_to_the_logs_own_totals(self):
        log = self.root / "log.jsonl"
        made = stream_log(log)
        joined = [{"v": 1, "call": "tu1", "tool": "frames", "wall_s": 1.5, "stages": [[0.0, "reading"], [1.0, "drawing"]]}]
        a = usage.attribute(log, joined)
        self.assertEqual(a["calls"], 3)
        self.assertEqual(a["input"], {"total": made["input"], "logged": made["input"], "matches": True})
        self.assertAlmostEqual(a["price"]["total"], made["price"], places=4)
        self.assertAlmostEqual(a["price"]["logged"], made["price"], places=9)
        parts = list(a["own"].values()) + list(a["tools"].values())
        self.assertLessEqual(abs(sum(p["reread"] for p in parts) - made["input"]), len(parts))
        growth = made["ctx"][1] - made["ctx"][0]
        frames, own = a["tools"]["frames"], a["own"]
        estimate = {"thinking": 600, "own": len(json.dumps({"video": "/a.mp4", "times": [1, 2]})) / 3.0,
                    "frames": len("a.mp4 at 1.00 s") / 3.0 + 20 * 10 + 39}
        self.assertAlmostEqual(frames["added"], growth * estimate["frames"] / sum(estimate.values()), delta=1)
        self.assertAlmostEqual(own["thinking"]["added"], growth * 600 / sum(estimate.values()), delta=1)
        self.assertAlmostEqual(frames["reread"], 2 * frames["added"], delta=2)  # read by calls 1 and 2
        self.assertEqual(a["tools"]["Bash"]["reread"], a["tools"]["Bash"]["added"])  # read by call 2 only
        self.assertEqual(own["start context"]["reread"], 3 * made["ctx"][0])
        self.assertEqual((frames["calls"], frames["results"], frames["pictures"], frames["megapixels"]), (1, 1, 1, 0.16))
        self.assertEqual((frames["tool_s"], a["tools"]["Bash"]["tool_s"]), (2.0, 1.0))
        self.assertEqual(a["time"], {"wall_s": 6.0, "tool_s": 3.0, "model_s": 3.0, "api_s": 2.5})
        self.assertEqual((frames["framx_s"], frames["stages"]), (1.5, [["reading", 1.0], ["drawing", 0.5]]))
        self.assertIsNone(a["tools"]["Bash"]["framx_s"])
        self.assertIn("frames | 1 | 1 | 1 |", usage.attribution_text(a))

    def test_the_command_line_prints_the_same(self):
        log = self.root / "log.jsonl"
        stream_log(log)
        run = lambda *args: subprocess.run([sys.executable, "-m", "framx", "usage", *args], capture_output=True, text=True,
                                           check=True).stdout
        self.assertEqual(json.loads(run("--log", str(log), "--json")), json.loads(json.dumps(usage.attribute(log))))
        s = json.loads(run("--static", "--without", "frames,remember", "--json"))
        sizes = {t["name"]: t["chars"] for t in s["tools"]}
        self.assertEqual(s["without"]["chars"], s["total"]["chars"] - sizes["frames"] - sizes["remember"])
        self.assertIn("no tool calls recorded", run())
