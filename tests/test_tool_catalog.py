"""The short catalog and the published tools use the same implementation."""
import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path
from unittest import mock

from mcp import Client

from framx import contract, server, usage
from tests.helpers import IsolatedTestCase


class Catalog(IsolatedTestCase):
    def run_cli(self, *args, **kwargs):
        return subprocess.run([sys.executable, "-m", "framx", *args], capture_output=True, text=True, **kwargs)

    @mock.patch.dict(os.environ, {"FRAMX_MCP_FULL": "0"})
    def test_short_catalog_and_legacy_calls_in_both_protocol_versions(self):
        async def run(mode):
            async with Client(server.mcp, mode=mode) as client:
                listed = {t.name for t in (await client.list_tools()).tools}
                self.assertEqual(listed - contract.OPTIONAL,
                                 {"prepare_edit", "edit_video", "deliver_versions", "diff_video", "check_video",
                                  "frames", "review", "app", "framx_app_action"})
                lookup = await client.call_tool("creative_tools", {"tool": "list"})
                catalog = json.loads(lookup.content[0].text)
                self.assertEqual(set(catalog["listed"]), listed - {"framx_app_action"})
                self.assertTrue({"export", "remember", "render"} <= set(catalog["on_demand"]))
                definition = await client.call_tool("creative_tools", {"tool": "render"})
                schema = json.loads(definition.content[0].text)["inputSchema"]
                self.assertFalse(schema["additionalProperties"])
                result = await client.call_tool("render", {"timeline": {
                    "video": [{"color": "#F7CA59", "duration": 2}], "size": "320x180", "captions": False},
                    "output": str(self.root / "via MCP.mp4"), "dry_run": True})
                self.assertFalse(result.is_error, result.content[0].text)
                with mock.patch.dict(os.environ, {"FRAMX_MCP_FULL": "1"}):
                    tools = {t.name: t for t in (await client.list_tools()).tools}
                    self.assertEqual(tools["render"].input_schema, schema)
                    self.assertEqual(set(tools) - listed, set(catalog["on_demand"]))

        for mode in ("legacy", "auto"):
            asyncio.run(run(mode))
        costs = usage.static()
        core = [t for t in costs["tools"] if t["name"] not in contract.OPTIONAL]
        self.assertTrue(8 <= len(core) <= 12)
        self.assertLessEqual(costs["total"]["chars"], 18_000)

    def test_cli_and_mcp_share_lookup_errors_and_raw_input(self):
        item = json.loads(self.run_cli("tools", "edit_video", check=True).stdout)
        self.assertEqual(item, server.mcp.describe("edit_video"))
        self.assertEqual(item["command"], "framx edit-video")
        self.assertIn("preview_times", item["inputSchema"]["properties"])
        bad = self.run_cli("edit_video", "out.mp4", "--fit", "padd")
        job = {"fit": "padd", "output": str(self.root / "out.mp4")}
        failed = self.run_cli("call", "edit_video", json.dumps(job))
        self.assertNotEqual(bad.returncode, 0)
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn(json.loads(failed.stdout)["content"][0]["text"], bad.stderr)
        request = {**job, "fit": "cover", "timeline": {"size": "320x180", "fps": 24,
                   "video": [{"color": "#ABBADA", "duration": 1}]}, "preview_times": [0, .5], "dry_run": True}
        result = self.run_cli("call", "edit_video", "-", input=json.dumps(request), check=True,
                              env={**os.environ, "TMPDIR": str(self.root)})
        data = json.loads(result.stdout)
        self.assertEqual(data["structuredContent"]["preview_frames"], [0, 12])
        self.assertTrue(Path(data["content"][1]["path"]).read_bytes().startswith(b"\xff\xd8"))
        self.assertNotIn("data", data["content"][1])
        typed = self.run_cli("call", "edit_video", "--output", job["output"], "--no-pictures", "--fit", "cover",
                             "--timeline", json.dumps(request["timeline"]), "--dry-run", "--preview-times", "[0,0.5]",
                             check=True, env={**os.environ, "TMPDIR": str(self.root)})
        response = json.loads(typed.stdout)
        self.assertEqual(response["structuredContent"]["preview_frames"], data["structuredContent"]["preview_frames"])
        self.assertEqual(len(response["content"]), 1)
        self.assertFalse(Path(job["output"]).exists())

    def test_named_cli_call_can_validate_hidden_results_without_expanding_chat(self):
        result = self.run_cli("call", "profile", check=True)
        self.assertNotIn("not listed by server", result.stderr)
        self.assertTrue(json.loads(result.stdout)["content"])
        self.assertIsNone(server.CLI_TOOL.get())
        self.assertIn("profile", server.mcp.describe()["on_demand"])

    def test_disabled_and_app_only_tools_are_unavailable_even_in_full_mode(self):
        env = {**os.environ, "FRAMX_DISABLED_TOOLS": "forget,render,media", "FRAMX_MCP_FULL": "1"}
        result = json.loads(self.run_cli("tools", env=env, check=True).stdout)
        for name in ("forget", "render", "media", "framx_app_action"):
            self.assertNotIn(name, result["listed"] + result["on_demand"])
            response = self.run_cli("call", name, env=env)
            self.assertNotEqual(response.returncode, 0)
            self.assertIn("unavailable", json.loads(response.stdout)["error"])
