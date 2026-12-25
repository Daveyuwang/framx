"""Wire-level tests for framx's MCP 2026 protocol layer:
Skills over MCP (SEP-2640), MCP Resources, task-optional MCP Tasks, capability-gated Form and URL
Elicitation (plus FRAMX_NONINTERACTIVE guard), MCP App review card (SEP-1865), and Streamable HTTP auth.
"""
import asyncio
import hashlib
import json
import os
import signal
import subprocess
import sys
import threading
import time
import unittest
from concurrent.futures import CancelledError
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlparse

import httpx
import mcp_types as types
from mcp import Client
from mcp.client.extension import ClientExtension
from mcp.client.stdio import StdioServerParameters
from mcp.shared.exceptions import MCPError

from tests.helpers import IsolatedTestCase, make_music
from framx import app as app_mod
from framx import briefing, edit_log, memory, storage
from framx import capcheck, checks, headless, index, lessons, render, revision, runs, server, skill, versions
from framx.jobs import JobManager


class _TasksClientExt(ClientExtension):
    identifier = "io.modelcontextprotocol/tasks"


class _UiClientExt(ClientExtension):
    identifier = "io.modelcontextprotocol/ui"


class _SkillsClientExt(ClientExtension):
    identifier = "io.modelcontextprotocol/skills"


def _make_clip(root: Path, name: str = "sample.mp4", purpose: str = "LinkedIn") -> Path:
    out = root / name
    render.render_timeline(
        {"size": "160x160", "captions": False, "purpose": purpose, "video": [{"color": "#202430", "duration": 1.0}]},
        out,
    )
    return out


class TestMCPProtocol(IsolatedTestCase):

    def setUp(self):
        super().setUp()
        self._old_app = server.APP
        server.APP = None
        server.JOBS._jobs.clear()

    def tearDown(self):
        if server.APP is not None and server.APP is not self._old_app:
            try:
                server.APP.unpublish()
                if server.APP.server:
                    server.APP.server.shutdown()
                    server.APP.server.server_close()
            except Exception:  # noqa: BLE001
                pass
        server.APP = self._old_app
        server.JOBS._jobs.clear()
        super().tearDown()

    def test_skills_extension_and_resources_match_canonical_bundle(self):
        async def run():
            async with Client(server.mcp, mode="auto", extensions=[_SkillsClientExt()]) as client:
                self.assertEqual(client.protocol_version, "2026-07-28")
                exts = client.server_capabilities.extensions or {}
                self.assertIn("io.modelcontextprotocol/skills", exts)
                self.assertIn("io.modelcontextprotocol/tasks", exts)
                self.assertEqual(exts["io.modelcontextprotocol/tasks"], {})
                self.assertIn("io.modelcontextprotocol/ui", exts)

                listed = await client.session._dispatcher.send_raw_request("skills/list", {})
                self.assertEqual(listed["resultType"], "complete")
                self.assertEqual(len(listed["skills"]), 2)
                entry = listed["skills"][0]
                self.assertEqual(entry["uri"], "skill://framx/SKILL.md")
                self.assertEqual(entry["frontmatter"]["name"], "framx")
                self.assertGreaterEqual(len(entry["resources"]), 5)

                got = await client.session._dispatcher.send_raw_request("skills/get", {"uri": "skill://framx/SKILL.md"})
                self.assertEqual(got["skill"], entry)

                task = listed["skills"][1]
                self.assertEqual(task["frontmatter"]["name"], skill.TASK)
                self.assertIn("剪片", task["frontmatter"]["description"])
                task_uri = f"skill://{skill.TASK}/SKILL.md"
                self.assertEqual(task["uri"], task_uri)
                got = await client.session._dispatcher.send_raw_request("skills/get", {"uri": task_uri})
                self.assertEqual(got["skill"], task)
                read_task = (await client.read_resource(task_uri)).contents[0].text
                self.assertIn("(skill://framx/SKILL.md)", read_task)
                self.assertIn(f"({task_uri})", (await client.read_resource("skill://framx/SKILL.md")).contents[0].text)
                self.assertEqual(task["resources"], [{"uri": task_uri, "size": len(read_task.encode()),
                    "digest": f"sha256:{hashlib.sha256(read_task.encode()).hexdigest()}"}])

                with self.assertRaises(MCPError):
                    await client.session._dispatcher.send_raw_request("skills/get", {"uri": "skill://framx/missing.md"})

                # Verify every listed skill resource matches resources/read bytes, size, and SHA-256 digest
                res_list = await client.list_resources()
                uris = {str(r.uri) for r in res_list.resources}
                self.assertIn("framx://profile", uris)
                self.assertIn("ui://framx/review-card.html", uris)

                # Its link to the other skill names that one's own address here.
                bundle = {rel: text.replace(f"../{skill.TASK}/SKILL.md", task_uri) for rel, text in skill.bundle("generic", plugin=True).items()}
                for meta in entry["resources"]:
                    uri = meta["uri"]
                    self.assertIn(uri, uris)
                    read = await client.read_resource(uri)
                    text = read.contents[0].text
                    rel = uri.removeprefix("skill://framx/")
                    self.assertEqual(text, bundle[rel])
                    raw = text.encode("utf-8")
                    self.assertEqual(meta["size"], len(raw))
                    self.assertEqual(meta["digest"], f"sha256:{hashlib.sha256(raw).hexdigest()}")

                # framx://profile reflects newly stored preferences
                memory.answer("LinkedIn", None, "Open on a concrete claim", (), None)
                prof = await client.read_resource("framx://profile")
                self.assertIn("Open on a concrete claim", prof.contents[0].text)

        asyncio.run(run())

    def test_diff_video_returns_full_verdict_and_structured_evidence(self):
        original = _make_clip(self.root)
        async def run():
            async with Client(server.mcp) as client:
                args = {"before": str(original), "after": str(original),
                        "rules": {"version": 1, "require": [{"op": "duration_under", "seconds": 0.5}]}}
                result = await client.call_tool("diff_video", args)
                self.assertIn("Verification fail", result.content[0].text)
                self.assertEqual(result.structured_content["verification"], "fail")
                self.assertEqual(result.structured_content["total_changes"], 0)
                args["rules"]["require"] = [{"op": "change_within", "track": "picture", "window_s": [0, 1]}]
                result = await client.call_tool("diff_video", args)
                self.assertEqual(result.structured_content["verification"], "fail")
                self.assertEqual(result.structured_content["first_review"]["side"], "both")
        asyncio.run(run())

    def test_creative_tools_for_a_brief(self):
        async def run():
            async with Client(server.mcp) as client:
                for brief, expected, absent in (("巴黎街景", "Poly Haven", "NASA"), ("spacecraft", "NASA", "Poly Haven")):
                    result = await client.call_tool("creative_tools", {"brief": brief})
                    self.assertIn(expected, result.content[0].text)
                    self.assertIn("Blender", result.content[0].text)
                    self.assertNotIn(absent, result.content[0].text)
                titles = (await client.call_tool("creative_tools", {"brief":"动态海报"})).content[0].text
                self.assertIn("edit_video", titles)
                self.assertIn("ripple", titles)
                args = {"brief": "cinematic Paris street", "examples": False}
                output = (await client.call_tool("creative_tools", args)).content[0].text
                self.assertIn("Blender", output)
                self.assertNotIn("Optional example", output)
                self.assertNotIn("video-prompts", output)
        asyncio.run(run())

    def test_agent_controls_use_saved_state_without_opening_a_browser(self):
        output = _make_clip(self.root)
        rule = memory.remember("Hold the reaction", "YouTube", confirmed=True)
        run = runs.new_run("claude", None, "Opening", None, None, None, str(output))
        run.set(status="done")
        async def exercise():
            async with Client(server.mcp) as client:
                async def call(tool, **args):
                    result = await client.call_tool(tool, args)
                    self.assertFalse(result.is_error, result.content)
                    self.assertEqual(len(result.content), 1)
                    return json.loads(result.content[0].text)

                change = await call("settings", agent="claude", model="claude-opus-5-5", effort="max",
                                    default_agent="codex", appearance="light", access="own")
                self.assertEqual(change["default_agent"], "codex")
                self.assertEqual(change["effort"], "max")
                self.assertEqual(change["from"], "framx")
                brief = await call("settings", agent="claude")
                self.assertLess(len(json.dumps(brief)), 150)
                self.assertNotIn("presets", brief)
                choices = await call("settings", agent="claude", choices=True)
                self.assertEqual(choices["presets"], ["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"])
                self.assertIn("max", choices["levels"])
                self.assertTrue((await client.call_tool("settings", {"effort": "high"})).is_error)
                self.assertTrue((await client.call_tool("app", {"action": "inspect", "page": "../secret"})).is_error)
                self.assertEqual((await call("app", action="inspect", page="settings"))["agents"]["claude"]["effort"], "max")
                cid = runs.uid(output)
                found = await call("app", action="inspect", query="sample")
                self.assertEqual(found["total"], 1)
                self.assertIn("edit_video", found["edit"])
                self.assertIn('mode="timeline"', (await call("app", action="inspect", page="clip/" + cid))["edit"])
                self.assertNotIn("edit", await call("app", action="inspect", query="nonexistent"))
                self.assertEqual(found["items"][0]["id"], cid)
                self.assertEqual(found["items"][0]["output"], str(output.resolve()))
                self.assertEqual(found["items"][0]["version"], str(output.stat().st_mtime_ns))
                self.assertNotIn(server.the_app().key, json.dumps(found))
                self.assertTrue((await client.call_tool("app", {"query": "sample"})).is_error)
                for page in ("library", "new", "settings/appearance", "settings/cloud", "settings/storage",
                             "memory", "memory/references", "memory/suggestions", "memory/activity", "run/" + run.id,
                             "review/" + cid, "clip/" + cid, "clip/" + cid + "/checks", "clip/" + cid + "/settings",
                             "clip/" + cid + "/assistant"):
                    data = await call("app", action="inspect", page=page)
                    self.assertNotIn(server.the_app().key, json.dumps(data))
                saved = await call("app", action="inspect", page="memory/saved")
                row = next(r for r in saved["items"] if r["id"] == rule["id"])
                args = dict(action="pause", page="memory/saved", item=row["id"], version=row["version"])
                self.assertTrue((await call("app", **args))["saved"])
                self.assertTrue((await client.call_tool("app", args)).is_error)
                self.assertTrue(memory.profile()["rules"][0]["paused"])
                self.assertIsNone(server.the_app().server)
        asyncio.run(exercise())
        cli_result = subprocess.check_output([sys.executable, "-m", "framx", "settings", "--agent", "claude"], text=True)
        self.assertEqual(json.loads(cli_result)["effort"], "max")
        page = subprocess.check_output([sys.executable, "-m", "framx", "app", "--page", "settings/appearance", "--inspect"], text=True)
        self.assertEqual(json.loads(page), {"appearance": "light"})

    @mock.patch.dict(os.environ, {"FRAMX_MCP_FULL": "1"})
    def test_every_tool_is_also_a_framx_command(self):
        async def run():
            async with Client(server.mcp) as client:
                return [t.name for t in (await client.list_tools()).tools
                        if ((t.meta or {}).get("ui") or {}).get("visibility") != ["app"]]
        names = {"index_video": "index", "check_video": "check", "plan_cuts": "plan", "diff_video": "diff"}
        usage = subprocess.run([sys.executable, "-m", "framx", "--help"], capture_output=True, text=True, check=True).stdout
        commands = set(usage[usage.index("{") + 1:usage.index("}")].split(","))
        self.assertEqual([t for t in asyncio.run(run()) if names.get(t, t.replace("_", "-")) not in commands], [])
        # ask-to-accept runs the tool's code and fails as the other commands do
        own = self.root / "own.mp4"
        own.write_bytes(b"not a render")
        failed = subprocess.run([sys.executable, "-m", "framx", "ask-to-accept", str(own), "1", "the pause reads better"],
                                capture_output=True, text=True)
        self.assertEqual(failed.returncode, 1)
        self.assertIn("framx: own.mp4 is not a render framx made", failed.stderr)
        from framx import cli
        with mock.patch.object(checks, "ask", return_value="asked the user") as ask, \
                mock.patch.object(sys, "argv", ["framx", "ask-to-accept", str(own), "2", "the pause reads better"]), \
                mock.patch("builtins.print") as printed:
            cli.main()
        ask.assert_called_once_with(str(own), 2, "the pause reads better")
        printed.assert_called_once_with("asked the user")

    @mock.patch.dict(os.environ, {"FRAMX_MCP_FULL": "1"})
    def test_render_discovery_explains_overlay_box_units(self):
        async def run():
            async with Client(server.mcp) as client:
                catalog = (await client.list_tools()).tools
                description = next(t.input_schema["properties"]["timeline"]["description"] for t in catalog
                                   if t.name == "render")
                self.assertIn('"box": [0.1, 0.52, 0.8, 0.14]', description)
                self.assertIn("fractions of output width", description)
                self.assertIn("fractions of output height", description)
        asyncio.run(run())

    def test_legacy_task_discovery_creation_and_result(self):
        clip = _make_clip(self.root)

        async def run():
            async with Client(server.mcp, mode="legacy") as client:
                caps = client.server_capabilities.model_dump(by_alias=True, exclude_none=True)
                self.assertIn("call", caps["tasks"]["requests"]["tools"])
                tools = {t.name: t for t in (await client.list_tools()).tools}
                self.assertEqual(tools["review"].execution.task_support, "optional")
                rpc = client.session._dispatcher.send_raw_request
                args = {"name": "review", "arguments": {"video": str(clip)}}
                regular = await rpc("tools/call", args)
                self.assertIn(clip.name, regular["content"][0]["text"])
                created = await rpc("tools/call", {**args, "task": {"ttl": 60000}})
                self.assertEqual(created["task"]["ttl"], 60000)
                tid = {"taskId": created["task"]["taskId"]}
                result = await rpc("tasks/result", tid)
                self.assertIn(clip.name, result["content"][0]["text"])
                self.assertEqual(result["_meta"]["io.modelcontextprotocol/related-task"], tid)
                self.assertEqual((await rpc("tasks/get", tid))["status"], "completed")
        with mock.patch.dict(os.environ, {"FRAMX_NO_BROWSER": "1"}):
            asyncio.run(run())

    def test_modern_tasks_over_stateless_http(self):
        clip = _make_clip(self.root)
        version = "2026-07-28"
        caps = {"extensions": {"io.modelcontextprotocol/tasks": {}}, "elicitation": {"url": {}}}

        async def run():
            app = server.http_app()
            async with server.mcp.session_manager.run(), httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:8765"
            ) as client:
                async def rpc(method, params, capabilities=caps):
                    headers = {"Accept": "application/json, text/event-stream", "MCP-Protocol-Version": version,
                               "MCP-Method": method, "MCP-Name": params.get("name") or params["taskId"]}
                    meta = {"io.modelcontextprotocol/protocolVersion": version,
                            "io.modelcontextprotocol/clientCapabilities": capabilities}
                    response = await client.post("/mcp", headers=headers, json={"jsonrpc": "2.0", "id": 1,
                                                 "method": method, "params": {**params, "_meta": meta}})
                    response.raise_for_status()
                    if "text/event-stream" in response.headers["content-type"]:
                        reply = json.loads(next(line[6:] for line in response.text.splitlines() if line.startswith("data: ")))
                    else:
                        reply = response.json()
                    self.assertNotIn("error", reply)
                    return reply["result"]

                async def poll(tid, status):
                    async with asyncio.timeout(5):
                        while True:
                            got = await rpc("tasks/get", tid)
                            self.assertEqual(got["resultType"], "complete")
                            if got["status"] == status:
                                return got
                            self.assertNotIn(got["status"], {"failed", "completed", "cancelled"}, got)
                            await asyncio.sleep(0.02)

                args = {"name": "review", "arguments": {"video": str(clip)}}
                self.assertIn(clip.name, (await rpc("tools/call", args, {}))["content"][0]["text"])
                new = await rpc("tools/call", args)
                self.assertEqual(new["resultType"], "task")
                self.assertIn("ttlMs", new)
                self.assertIn("pollIntervalMs", new)
                self.assertTrue({"ttl", "pollInterval", "task"}.isdisjoint(new))
                tid = {"taskId": new["taskId"]}
                pending = await poll(tid, "input_required")
                key, req = next(iter(pending["inputRequests"].items()))
                self.assertEqual(req["method"], "elicitation/create")
                self.assertEqual(req["params"]["mode"], "url")
                url = urlparse(req["params"]["url"])
                for answer_key in ("unrelated", key):
                    ack = await rpc("tasks/update", {**tid, "inputResponses": {answer_key: {"action": "accept"}}})
                    self.assertEqual({k: v for k, v in ack.items() if k != "_meta"}, {"resultType": "complete"})
                    state = await rpc("tasks/get", tid)
                    self.assertEqual(state["status"], "input_required" if answer_key != key else "working")
                # Register another review of the same clip before finishing the first one.
                second = {"taskId": (await rpc("tools/call", args))["taskId"]}
                other = await poll(second, "input_required")
                other_key, other_req = next(iter(other["inputRequests"].items()))
                self.assertEqual(url.netloc, urlparse(other_req["params"]["url"]).netloc)
                self.assertEqual(url.netloc, standalone.netloc)
                self.assertIsNone(server.APP)
                select = await rpc("tools/call", {"name": "framx_app_action", "arguments": {"action": "select"}})
                card = select["structuredContent"]
                self.assertEqual(card["clip"]["output"], str(clip.resolve()))
                self.assertEqual(urlparse(card["editor_url"]).netloc, standalone.netloc)
                async with httpx.AsyncClient() as browser:
                    page = await browser.get(card["editor_url"])
                    self.assertEqual(page.status_code, 200)
                    self.assertIn("text/html", page.headers["content-type"])
                    done_url = f"http://{url.netloc}/api{url.fragment.replace('/clip/', '/clips/')}/done"
                    creds = {"X-Framx-Key": parse_qs(url.query)["k"][0]}
                    self.assertEqual((await browser.post(done_url, headers=creds, json={})).json()["notified"], 0)
                    marked = await rpc("tools/call", {"name": "framx_app_action", "arguments": {
                        "action": "done", "video": str(clip), "eid": req["params"]["elicitationId"]}})
                    self.assertIn("1 waiter", marked["content"][0]["text"])
                    self.assertIn("no new review", (await poll(tid, "completed"))["result"]["content"][0]["text"])
                    self.assertEqual((await rpc("tasks/get", second))["status"], "input_required")
                    # The second browser click arrives before the host acknowledges its URL prompt.
                    early = await browser.post(done_url, headers=creds, json={"eid": other_req["params"]["elicitationId"]})
                    self.assertEqual(early.json()["notified"], 1)
                    await rpc("tasks/update", {**second, "inputResponses": {other_key: {"action": "accept"}}})
                    await poll(second, "completed")

                tid = {"taskId": (await rpc("tools/call", args))["taskId"]}
                await poll(tid, "input_required")
                ack = await rpc("tasks/cancel", tid)
                self.assertEqual({k: v for k, v in ack.items() if k != "_meta"}, {"resultType": "complete"})
                await poll(tid, "cancelled")

                bad = await rpc("tools/call", {"name": "review", "arguments": {"video": str(self.root / "missing")}})
                self.assertTrue((await poll({"taskId": bad["taskId"]}, "completed"))["result"]["isError"])
        with mock.patch.dict(os.environ, {"FRAMX_NO_BROWSER": "1"}), subprocess.Popen(
            [sys.executable, "-m", "framx", "app"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
        ) as proc:
            try:
                standalone = urlparse(proc.stdout.readline().strip())
                self.assertTrue(standalone.netloc)
                asyncio.run(run())
            finally:
                proc.terminate()

    def test_jsonrpc_error_keeps_code_and_data_in_failed_task(self):
        from mcp.server.mcpserver import MCPServer
        from framx.mcp_tasks import FramxTasksExtension
        tasks = FramxTasksExtension(JobManager(persist=False))
        service = MCPServer("framx", extensions=[tasks], middleware=[tasks.middleware])

        @service.tool()
        def index_video() -> str:
            raise MCPError(code=-32602, message="invalid source", data={"field": "video"})

        async def run():
            async with Client(service) as client:
                rpc = client.session._dispatcher.send_raw_request
                meta = {"io.modelcontextprotocol/protocolVersion": "2026-07-28",
                        "io.modelcontextprotocol/clientCapabilities": {"extensions": {tasks.identifier: {}}}}
                handle = await rpc("tools/call", {"name": "index_video", "arguments": {}, "_meta": meta})
                async with asyncio.timeout(5):
                    while True:
                        got = await rpc("tasks/get", {"taskId": handle["taskId"], "_meta": meta})
                        if got["status"] != "working":
                            break
                        await asyncio.sleep(0.01)
                self.assertEqual(got["status"], "failed")
                self.assertEqual(got["error"], {"code": -32602, "message": "invalid source", "data": {"field": "video"}})
        asyncio.run(run())

    def test_cancel_index_holder_queued_index_and_active_check(self):
        first = make_music(self.root / "first.wav", duration=1)
        second = make_music(self.root / "second.wav", duration=1)
        clip = _make_clip(self.root)
        holding = threading.Event()
        checking = threading.Event()
        release = threading.Event()
        real_progress = server.progress

        def supervised_progress(ctx):
            report = real_progress(ctx)
            def checkpoint(fraction, message):
                report(fraction, message)
                if message == "telling the language" and not holding.is_set():
                    holding.set()  # build has acquired the real flock
                    release.wait(10)
                elif message == "reading the captions":
                    checking.set()
                    release.wait(10)
            return checkpoint

        async def run():
            async with Client(server.mcp) as client:
                rpc = client.session._dispatcher.send_raw_request
                meta = {"io.modelcontextprotocol/protocolVersion": "2026-07-28",
                        "io.modelcontextprotocol/clientCapabilities": {"extensions": {"io.modelcontextprotocol/tasks": {}}}}

                async def start(name, **args):
                    handle = await rpc("tools/call", {"name": name, "arguments": args, "_meta": meta})
                    return {"taskId": handle["taskId"], "_meta": meta}

                async def until(task, key, text):
                    async with asyncio.timeout(15):
                        while True:
                            got = await rpc("tasks/get", task)
                            if text in got[key]:
                                return got
                            self.assertNotIn(got["status"], ("failed", "completed", "cancelled"), got)
                            await asyncio.sleep(0.02)

                try:
                    active = await start("index_video", video=str(first), cloud=False)
                    self.assertTrue(await asyncio.to_thread(holding.wait, 10))
                    queued = await start("index_video", video=str(second), cloud=False)
                    await until(queued, "statusMessage", "waiting for another video's transcription")
                    await rpc("tasks/cancel", queued)
                    await until(queued, "status", "cancelled")
                    # Reusing the second source also proves its cancelled worker released build.lock.
                    successor = await start("index_video", video=str(second), cloud=False, language="en", other_languages=False)
                    await until(successor, "statusMessage", "waiting for another video's transcription")
                    await rpc("tasks/cancel", active)
                    release.set()
                    await until(active, "status", "cancelled")
                    async with asyncio.timeout(120):
                        while True:
                            got = await rpc("tasks/get", successor)
                            if got["status"] != "working":
                                break
                            await asyncio.sleep(0.1)
                    self.assertEqual(got["status"], "completed", got)
                    self.assertFalse(got["result"].get("isError"), got)
                    self.assertFalse((index.index_dir(first) / "meta.json").exists())
                    self.assertTrue((index.index_dir(second) / "meta.json").exists())

                    release.clear()
                    checking_task = await start("check_video", video=str(clip))
                    self.assertTrue(await asyncio.to_thread(checking.wait, 30))
                    await rpc("tasks/cancel", checking_task)
                    release.set()
                    await until(checking_task, "status", "cancelled")
                    self.assertIsNone(checks.latest(render.record_path(clip), str(clip.stat().st_mtime_ns)))
                    self.assertFalse(lessons.checks())
                finally:
                    release.set()

        # Exercise the real worker, flock and index publication. The tone fixture needs no
        # speech model. Stub inference while keeping the real decode loop around it.
        with (mock.patch.object(index, "asr_lock", return_value=self.root / "asr.lock"),
              mock.patch.object(server, "progress", supervised_progress),
              mock.patch.object(index, "detect_language", return_value="en"),
              mock.patch.object(index, "asr_model", return_value="fixture"),
              mock.patch("mlx_whisper.transcribe", return_value={"segments": []}) as transcribe):
            asyncio.run(run())
            transcribe.assert_called_once()

    @mock.patch.dict(os.environ, {"FRAMX_MCP_FULL": "1"})
    def test_a_call_that_the_host_cancels_stops_its_work(self):
        clip, new = str(_make_clip(self.root)), str(self.root / "new.mp4")
        card = {"video": [{"title": ["Hi"], "duration": 1}]}
        calls = [("edit_video", headless, "edit_video", {"video": clip, "output": new}),
                 ("prepare_edit", headless, "prepare_edit", {"video": clip}),
                 ("render", render, "render_timeline", {"timeline": card, "output": new}),
                 ("deliver_versions", versions, "deliver_versions", {"video": clip, "directory": str(self.root), "sizes": ["1x1"]}),
                 ("index_video", index, "build", {"video": clip}),
                 ("check_video", capcheck, "check_text", {"video": clip}),
                 ("diff_video", revision, "compare", {"before": clip, "after": clip}),
                 ("search", server, "search", {"video": clip, "query": "boat"}),
                 ("search", server, "ranged", {"video": clip, "query": "boat", "ranges": 1})]

        async def run():
            async with Client(server.mcp) as client:
                for name, module, work, args in calls:
                    started, ended, told = threading.Event(), threading.Event(), []

                    def busy(*args, cancel=None, **kwargs):
                        started.set()
                        told.append(cancel is not None and cancel.wait(5))
                        ended.set()
                        raise CancelledError
                    with self.subTest(work), mock.patch.object(module, work, busy):
                        call = asyncio.create_task(client.call_tool(name, args))
                        self.assertTrue(await asyncio.to_thread(started.wait, 10))
                        call.cancel()
                        self.assertTrue(await asyncio.to_thread(ended.wait, 10))
                        self.assertEqual(told, [True])
        asyncio.run(run())

    def test_a_program_told_to_end_takes_its_unfinished_files_away(self):
        """A host may end its server, and an agent's shell a command that takes too long. Both leave stdin open."""
        long = {"size": "1920x1080", "video": [{"color": "#202430", "duration": 600}]}
        call = {"name": "edit_video", "arguments": {"output": str(self.root / "server.mp4"), "timeline": long, "check": "media"}}
        hello = {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}}
        lines = "".join(json.dumps({"jsonrpc": "2.0", **message}) + "\n" for message in (
            {"id": 1, "method": "initialize", "params": hello}, {"method": "notifications/initialized"},
            {"id": 2, "method": "tools/call", "params": call}))
        for code, args, sent in ((-signal.SIGTERM, ["mcp"], lines),
                                 (143, ["edit-video", str(self.root / "command.mp4"), "--timeline", json.dumps(long)], "")):
            with self.subTest(args[0]), subprocess.Popen(
                    [sys.executable, "-m", "framx", *args], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL, text=True) as proc:
                proc.stdin.write(sent)
                proc.stdin.flush()
                deadline = time.monotonic() + 30
                while not (began := list(self.root.glob(".framx-*/*.mp4"))) and time.monotonic() < deadline:
                    time.sleep(.05)
                self.assertTrue(began)
                proc.terminate()
                self.assertEqual(proc.wait(10), code)
                self.assertEqual([p.name for p in self.root.iterdir() if p.is_file() or p.name.startswith(".framx")], [])

    @mock.patch.dict(os.environ, {"FRAMX_MCP_FULL": "1"})
    def test_learn_rules_discovery_preview_save_and_reuse(self):
        for i in range(2):
            edit_log.log(dict(output=f"/tmp/clip{i}.mp4", source=f"/tmp/input{i}.mov", purpose="LinkedIn",
                              before={"cuts": [[0, 35]]}, ops=[dict(op="drop", s=0, text="Hello")]))
        briefing.mark_seen(["e1", "e2"])

        async def run():
            async with Client(server.mcp) as client:
                tools = {t.name: t for t in (await client.list_tools()).tools}
                schema = tools["learn_rules"].input_schema
                self.assertFalse(schema["properties"]["save"]["default"])
                args = {"purpose": "LinkedIn"}
                result = await client.call_tool("learn_rules", args)
                self.assertEqual(result.structured_content["rules"][0]["reviews"], ["e1", "e2"])
                self.assertFalse(memory.profile()["rules"])
                result = await client.call_tool("learn_rules", {**args, "save": True})
                self.assertTrue(result.structured_content["saved"])
                self.assertFalse((await client.call_tool("learn_rules", {**args, "save": True})).structured_content["saved"])
                semantic = {**args, "rule": "Stay with the speaker", "save": True}
                self.assertTrue((await client.call_tool("learn_rules", {**semantic, "reviews": ["e9"]})).is_error)
                result = await client.call_tool("learn_rules", {**semantic, "reviews": ["e1", "e2"]})
                self.assertEqual(result.structured_content["rules"][0]["status"], "active")
                self.assertIn(semantic["rule"], (await client.call_tool("profile", args)).content[0].text)
                self.assertNotIn(semantic["rule"], memory.confirmed_guidance("LinkedIn"))
        asyncio.run(run())

    def test_proposal_server_restricts_catalog_and_dispatch(self):
        clip = _make_clip(self.root)
        movie = clip.read_bytes()
        rule = memory.remember("Keep the intro", "YouTube", confirmed=True)
        cmd = runs.command("opencode", "opencode", "proposal", None, self.root, proposal=True)
        self.assertIn("--standalone", cmd)
        entry = json.loads((self.root / "opencode.json").read_text())["mcp"]["servers"]["framx"]
        env = entry["environment"]
        disabled = set(env["FRAMX_DISABLED_TOOLS"].split(","))
        self.assertTrue({"render", "edit_video", "remember", "learn_rules", "framx_app_action", "app", "settings"} <= disabled)

        async def run():
            async with Client(StdioServerParameters(command=entry["command"][0], args=entry["command"][1:],
                                                    env=env)) as client:
                names = {t.name for t in (await client.list_tools()).tools}
                self.assertTrue(names.isdisjoint(disabled))
                self.assertIn("profile", names)
                rpc = client.session._dispatcher.send_raw_request
                for name, args in (("settings", {"access": "full"}), ("render", {"output": str(clip)}),
                                   ("export", {"video": str(clip)}), ("narrate", {}),
                                   ("edit_video", {"output": str(clip)}),
                                   ("learn_rules", {"purpose": "YouTube", "save": True}),
                                   ("framx_app_action", {"action": "forget", "id": rule["id"]})):
                    with self.assertRaisesRegex(MCPError, "disabled"):
                        await rpc("tools/call", {"name": name, "arguments": args, "_meta": {
                            "io.modelcontextprotocol/protocolVersion": "2026-07-28",
                            "io.modelcontextprotocol/clientCapabilities": {"extensions": {"io.modelcontextprotocol/tasks": {}}}
                        }})
                self.assertIn(rule["text"], (await client.call_tool("profile", {})).content[0].text)
                self.assertEqual(clip.read_bytes(), movie)
                self.assertFalse((self.cache_dir / "tasks").exists())
        asyncio.run(run())

    def test_card_finishes_embedded_review_after_standalone_app_starts(self):
        clip = _make_clip(self.root)
        embedded = server.the_app()
        eid = "in-progress"
        cid = runs.uid(clip)
        embedded.register_waiter(cid, eid)
        embedded.start()
        other = app_mod.App()
        try:
            other.publish()
            result = server.framx_app_action("select", str(clip), eid=eid)
            url = urlparse(result.structured_content["editor_url"])
            self.assertEqual(url.port, embedded.server.server_port)
            server.framx_app_action("done", str(clip), eid=eid)
            self.assertTrue(embedded.wait_done(cid, eid, 0))
        finally:
            other.unpublish()
            other.server.shutdown()
            other.server.server_close()

    def test_clip_only_done_requires_one_registered_review(self):
        app = app_mod.App()
        app.register_waiter("clip", "first")
        app.register_waiter("clip", "second")
        self.assertEqual(app.notify_done("clip", "first"), 1)
        self.assertEqual(app.notify_done("clip"), 0)
        self.assertFalse(app.wait_done("clip", "second", 0))
        app.unregister_waiter("clip", "first")
        self.assertEqual(app.notify_done("clip"), 1)
        self.assertTrue(app.wait_done("clip", "second", 0))

    def test_job_manager_snapshots_and_ttl_expiry(self):
        async def run():
            jm = JobManager(persist=True)
            job = jm.create("render", ttl_ms=10, message="encoding")
            jm.update_progress(job, 0.5, "halfway")
            snap = Path(os.environ["FRAMX_CACHE"]) / "tasks" / f"{job.id}.json"
            self.assertTrue(snap.is_file())
            self.assertEqual(json.loads(snap.read_text())["progress"], 50.0)
            jm.supply_input(job.id, {"ok": True})
            self.assertEqual(job.status, "working")
            jm.complete(job, "done")
            job.created_ts -= 1.0  # force past 10 ms TTL
            self.assertIsNone(jm.get(job.id))
            self.assertFalse(snap.exists())

        asyncio.run(run())

    def test_form_elicitation_for_remember_and_feedback_and_noninteractive_guard(self):
        kept = memory.answer("LinkedIn", None, "Keep captions off", (), None)[0]
        rid = kept["id"]

        async def run():
            # 1. Without elicitation capability -> ToolError requiring confirmed=true
            async with Client(server.mcp, mode="legacy") as client:
                r = await client.call_tool("remember", {"rule": "Always show captions", "purpose": "LinkedIn", "replaces": [rid]})
                self.assertTrue(r.is_error)
                self.assertIn("confirmed=true", r.content[0].text)

            # 2. With elicitation declining -> keeps existing rule unchanged
            async def decline_cb(_ctx, _params):
                return types.ElicitResult(action="decline")

            async with Client(server.mcp, mode="legacy", elicitation_callback=decline_cb) as client:
                r = await client.call_tool("remember", {"rule": "Always show captions", "purpose": "LinkedIn", "replaces": [rid]})
                self.assertFalse(r.is_error)
                self.assertIn("kept existing user-confirmed rule unchanged", r.content[0].text)
                self.assertEqual([x["text"] for x in memory.profile()["rules"]], ["Keep captions off"])

            # 3. With FRAMX_NONINTERACTIVE=1 -> never calls elicitation_callback even if client supports it
            called = []

            async def track_cb(_ctx, params):
                called.append(params.message)
                return types.ElicitResult(action="accept", content={"replace_rule": True, "rule_text": "Should not run"})

            with mock.patch.dict(os.environ, {"FRAMX_NONINTERACTIVE": "1"}):
                async with Client(server.mcp, mode="legacy", elicitation_callback=track_cb) as client:
                    r = await client.call_tool("remember", {"rule": "Always show captions", "purpose": "LinkedIn", "replaces": [rid]})
                    self.assertTrue(r.is_error)
                    self.assertEqual(called, [])

            # 4. With elicitation accepting -> replaces the user-confirmed rule with user-edited wording
            async def accept_replace(_ctx, params):
                self.assertIn("Keep captions off", params.message)
                return types.ElicitResult(action="accept", content={"replace_rule": True, "rule_text": "Use bold captions"})

            async with Client(server.mcp, mode="legacy", elicitation_callback=accept_replace) as client:
                r = await client.call_tool("remember", {"rule": "Always show captions", "purpose": "LinkedIn", "replaces": [rid]})
                self.assertFalse(r.is_error)
                self.assertIn("Use bold captions", r.content[0].text)
                self.assertEqual([x["text"] for x in memory.profile()["rules"]], ["Use bold captions"])

            for action in ("decline", "cancel"):
                async def refuse(_ctx, params):
                    return types.ElicitResult(action=action)
                async with Client(server.mcp, mode="auto", elicitation_callback=refuse) as client:
                    r = await client.call_tool("remember", {"rule": "New rule", "replaces": [memory.profile()["rules"][0]["id"]]})
                    self.assertFalse(r.is_error, r.content)
                    self.assertIn("kept existing", r.content[0].text)
                    self.assertEqual([x["text"] for x in memory.profile()["rules"]], ["Use bold captions"])

            for mode in ("legacy", "auto"):
                purpose = f"TikTok {mode}"
                entry = edit_log.log({"output": str(self.root / f"{mode}.mp4"), "source": "talk", "purpose": purpose,
                                      "before": {}, "after": {}, "ops": [{"op": "drop", "text": "intro", "s": 0, "e": 1}],
                                      "proposals": [], "note": "use the punchline"})

                async def accept_taste(_ctx, params):
                    self.assertIn(entry["id"], params.message)
                    self.assertNotIn(entry["id"], storage.read_json(storage.data_dir() / "seen.json", []))
                    return types.ElicitResult(action="accept", content={"keep_and_cut": f"Keep the {mode} punchline"})

                async with Client(server.mcp, mode=mode, elicitation_callback=accept_taste) as client:
                    r = await client.call_tool("feedback", {"video": entry["output"]})
                    self.assertFalse(r.is_error, r.content)
                    self.assertIn("use the punchline", r.content[0].text)
                    self.assertIn("User answered directly", r.content[0].text)
                    self.assertIn(entry["id"], storage.read_json(storage.data_dir() / "seen.json", []))
                    saved = [rule for rule in memory.profile()["rules"] if rule["text"] == f"Keep the {mode} punchline"]
                    self.assertEqual(len(saved), 1)
                    self.assertIn(entry["id"], saved[0]["support"])
                    self.assertIn("no new review", (await client.call_tool("feedback", {})).content[0].text)

        asyncio.run(run())

    def test_feedback_decline_cancel_and_headless_deliver_the_review(self):
        async def run():
            for action in ("decline", "cancel", "headless"):
                entry = edit_log.log({"output": str(self.root / f"{action}.mp4"), "source": "talk", "purpose": "LinkedIn",
                                      "before": {}, "after": {}, "ops": [{"op": "drop", "text": "intro", "s": 0, "e": 1}],
                                      "proposals": [], "note": "Start at the punchline"})
                prompts = []

                async def answer(_ctx, params):
                    prompts.append(params.message)
                    return types.ElicitResult(action=action)

                with mock.patch.dict(os.environ, {"FRAMX_NONINTERACTIVE": "1" if action == "headless" else "0"}):
                    async with Client(server.mcp, elicitation_callback=answer) as client:
                        result = await client.call_tool("feedback", {"video": entry["output"]})
                        self.assertFalse(result.is_error, result.content)
                        self.assertIn("Start at the punchline", result.content[0].text)
                        self.assertEqual(len(prompts), 0 if action == "headless" else 1)
                        self.assertIn(entry["id"], storage.read_json(storage.data_dir() / "seen.json", []))
                        self.assertFalse(memory.profile()["rules"])
        asyncio.run(run())

    def test_url_elicitation_review_done_hook_and_app_reuse(self):
        clip = _make_clip(self.root, "rev.mp4")

        async def run():
            # 1. URL elicitation declined
            async def decline_url(_ctx, params):
                self.assertEqual(getattr(params, "mode", None), "url")
                return types.ElicitResult(action="decline")

            async with Client(server.mcp, mode="legacy", elicitation_callback=decline_url) as client:
                r = await client.call_tool("review", {"video": str(clip)})
                self.assertFalse(r.is_error)
                self.assertIn("Review declined by user", r.content[0].text)

            # 2. URL elicitation accepted + wait=True wakes when browser POSTs /api/clips/<id>/done
            seen_urls = []
            complete_events = []

            async def accept_and_finish(_ctx, params):
                seen_urls.append((params.url, params.elicitation_id))
                parsed = urlparse(params.url)
                qs = parse_qs(parsed.query)
                cid = (parsed.fragment or parsed.path).rstrip("/").split("/")[-1]
                token = qs["k"][0]
                eid = qs["eid"][0]

                async def _click_done():
                    await asyncio.sleep(0.1)
                    async with httpx.AsyncClient() as hc:
                        resp = await hc.post(
                            f"http://{parsed.netloc}/api/clips/{cid}/done?k={token}",
                            json={"eid": eid},
                        )
                        self.assertEqual(resp.status_code, 200)
                        self.assertEqual(resp.json()["notified"], 1)

                asyncio.create_task(_click_done())
                return types.ElicitResult(action="accept")

            async def on_msg(msg):
                inner = getattr(msg, "root", msg)
                if getattr(inner, "method", None) == "notifications/elicitation/complete":
                    complete_events.append(inner.params.elicitation_id)

            async with Client(
                server.mcp,
                mode="legacy",
                elicitation_callback=accept_and_finish,
                message_handler=on_msg,
            ) as client:
                r = await client.call_tool("review", {"video": str(clip), "wait": True})
                await asyncio.sleep(0.05)
                self.assertFalse(r.is_error)
                self.assertEqual(len(seen_urls), 1)
                self.assertIn("no new review", r.content[0].text)
                self.assertIn(seen_urls[0][1], complete_events)

            # 3. App.publish() / running_app() reuses a live framx app URL and ignores stale PIDs
            page = server.the_app()
            page.publish()
            port = page.server.server_address[1]
            reused = app_mod.running_app("/clip/abc", eid="e1")
            self.assertIsNotNone(reused)
            self.assertIn(f"127.0.0.1:{port}/?", reused)
            self.assertIn("#/clip/abc", reused)
            self.assertIn("eid=e1", reused)
            page.unpublish()
            self.assertIsNone(app_mod.running_app("/clip/abc"))
            # Stale PID file is ignored cleanly
            app_mod.app_state_path().write_text(json.dumps({"pid": 99999999, "port": 1, "token": "dead"}))
            self.assertIsNone(app_mod.running_app("/clip/abc"))

        asyncio.run(run())

    def test_mcp_app_review_card_and_actions(self):
        clip = _make_clip(self.root, "card.mp4", purpose="YouTube")
        tentative = memory.remember("Keep opening punchy", "YouTube", None, ())

        async def run():
            async with Client(server.mcp, mode="auto", extensions=[_UiClientExt()]) as client:
                tools = await client.list_tools()
                by_name = {t.name: t for t in tools.tools}
                self.assertEqual(by_name["framx_app_action"].meta, {"ui": {"visibility": ["app"]}})
                self.assertEqual(by_name["review"].meta["ui"]["resourceUri"], "ui://framx/review-card.html")
                self.assertIn("com.google.antigravity/ui", by_name["review"].meta)

                html_res = await client.read_resource("ui://framx/review-card.html")
                self.assertEqual(html_res.contents[0].mime_type, "text/html;profile=mcp-app")
                page = html_res.contents[0].text
                self.assertIn("ui/initialize", page)
                self.assertNotIn("__FRAMX", page)
                for said in ("Open in editor", "在编辑器中打开", "剪辑点切断了"):  # one page for both languages
                    self.assertIn(said, page)

                with mock.patch("framx.app.open_page", return_value=False):
                    r = await client.call_tool("review", {"video": str(clip)})
                self.assertFalse(r.is_error)
                sc = r.structured_content
                self.assertIsNotNone(sc)
                self.assertEqual(sc["clip"]["name"], "card.mp4")
                self.assertLess(len(json.dumps(sc)), 100_000)
                self.assertTrue(sc["poster"].startswith("data:image/jpeg;base64,"))
                self.assertEqual(sc["segments"], [{"t": 0.0, "d": 1.0, "kind": "color"}])
                self.assertNotIn("frames", sc)  # the frames to scrub through never ride in the model-facing result
                self.assertIsNone(sc["language"])  # the chat's own
                app_mod.update_settings({"language": "zh"})

                sel = await client.call_tool("framx_app_action", {"action": "select", "video": str(clip)})
                self.assertEqual(sel.structured_content["clip"]["name"], "card.mp4")
                self.assertEqual(sel.structured_content["language"], "zh")
                self.assertNotIn("frames", sel.structured_content)
                found = [{"kind": "flash", "title": "One-frame flash", "at": 14 - k} for k in range(14)]
                with mock.patch("framx.checks.latest", return_value={"findings": found}):
                    check = (await client.call_tool("framx_app_action", {"action": "select", "video": str(clip)})).structured_content["check"]
                self.assertEqual((check["total"], [f["at"] for f in check["findings"]]), (14, list(range(1, 11))))
                for ok in (True, False):
                    def signal(url):
                        from urllib.parse import parse_qs, urlsplit
                        endpoint, key = server._review_endpoint(url, "opened")
                        if ok:
                            ticket = parse_qs(urlsplit(url).query)["launch"][0]
                            httpx.post(endpoint, headers={"X-Framx-Key": key}, json={"ticket": ticket},
                                       trust_env=False).raise_for_status()
                        return ok

                    with mock.patch("framx.app.open_page", side_effect=signal) as launch:
                        opened = await client.call_tool("framx_app_action", {"action": "open", "video": str(clip)})
                        self.assertEqual(opened.structured_content, {"opened": ok, "editor_url": sel.structured_content["editor_url"]})
                        launch.assert_called_once()
                        self.assertIn("&launch=", launch.call_args.args[0])
                        self.assertNotIn("launch=", opened.structured_content["editor_url"])
                with mock.patch("framx.app.open_page") as launch:
                    bad = await client.call_tool("framx_app_action", {"action": "open", "video": "https://example.invalid"})
                    self.assertTrue(bad.is_error)
                    launch.assert_not_called()
                scrub = await client.call_tool("framx_app_action", {"action": "select", "video": str(clip), "scrub": True})
                frames = scrub.structured_content["frames"]
                self.assertEqual(len(frames), 4)
                self.assertTrue(all(0 <= f["t"] <= 1.0 and f["src"].startswith("data:image/jpeg;base64,") for f in frames))

                conf = await client.call_tool("framx_app_action", {"action": "confirm", "id": tentative["id"]})
                self.assertIn("Kept", conf.content[0].text)

                forg = await client.call_tool("framx_app_action", {"action": "forget", "id": tentative["id"]})
                self.assertIn("forgot", forg.content[0].text.lower())

                done = await client.call_tool("framx_app_action", {"action": "done", "video": str(clip)})
                self.assertIn("Review marked done", done.content[0].text)

        asyncio.run(run())

    def test_streamable_http_requires_loopback_and_bearer_auth(self):
        with self.assertRaisesRegex(ValueError, "non-loopback"):
            server.serve("streamable-http", host="0.0.0.0")

        async def run():
            live_app = server.http_app(host="127.0.0.1", token="tok-456")
            async with server.mcp._lowlevel_server.session_manager.run():
                async with httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=live_app),
                    base_url="http://127.0.0.1:8765",
                ) as hc:
                    no_auth = await hc.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "server/discover"})
                    self.assertEqual(no_auth.status_code, 401)
                    bad_auth = await hc.post(
                        "/mcp",
                        headers={"Authorization": "Bearer wrong"},
                        json={"jsonrpc": "2.0", "id": 1, "method": "server/discover"},
                    )
                    self.assertEqual(bad_auth.status_code, 401)

                    ok = await hc.post(
                        "/mcp",
                        headers={
                            "Authorization": "Bearer tok-456",
                            "Accept": "application/json, text/event-stream",
                            "Content-Type": "application/json",
                            "MCP-Protocol-Version": "2026-07-28",
                            "MCP-Method": "server/discover",
                        },
                        json={
                            "jsonrpc": "2.0",
                            "id": 1,
                            "method": "server/discover",
                            "params": {
                                "_meta": {
                                    "io.modelcontextprotocol/protocolVersion": "2026-07-28",
                                    "io.modelcontextprotocol/clientCapabilities": {},
                                }
                            },
                        },
                    )
                    self.assertEqual(ok.status_code, 200, ok.text)
                    self.assertIn("io.modelcontextprotocol/skills", ok.text)
                    self.assertIn("io.modelcontextprotocol/tasks", ok.text)

        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
