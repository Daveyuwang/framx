"""First request metrics on the public Codex event stream."""
import json
from pathlib import Path
import tempfile
import unittest

from eval.codex_discovery import audit_first_calls, first_call


def mcp(ident, tool, error=False, start=False):
    return {"type": "item.started" if start else "item.completed", "item": {"id": ident, "type": "mcp_tool_call",
            "server": "framx", "tool": tool, "result": {"isError": error}}}


def shell(ident, command, exit_code=0, output=""):
    return {"type": "item.completed", "item": {"id": ident, "type": "command_execution",
            "command": command, "aggregated_output": output, "exit_code": exit_code}}


class TestFirstRequest(unittest.TestCase):
    def test_skip_lookups_and_reject_masked_failures(self):
        events = [mcp("a", "profile"), shell("b", "framx edit_video --help"),
                  shell("c", "cat .agents/skills/create-and-edit-video-with-framx/SKILL.md"),
                  shell("d", "framx call edit_video '{}' | cat", output='{"isError": true}'), mcp("e", "edit_video")]
        self.assertEqual(first_call(events), dict(id="d", via="cli", tool="edit_video", read=True, accepted=False))
        self.assertFalse(first_call(events[:3])["accepted"])
        self.assertTrue(first_call(events[4:])["accepted"])

    def test_path_lookup_and_compound_help_are_not_edits(self):
        query = shell("a", "which framx ffprobe; framx tools")
        self.assertIsNone(first_call([query])["tool"])
        request = shell("b", "framx call export --help; framx call prepare_edit --video /cut.mp4",
                        output='usage: framx call export [-h]\n{"_meta": {}, "content": []}')
        result = first_call([query, request])
        self.assertEqual(result["tool"], "prepare_edit")
        self.assertTrue(result["accepted"])
        request["item"]["aggregated_output"] += '\n{"isError":true}'
        self.assertFalse(first_call([request])["accepted"])

    def test_parallelism_interruptions_and_fallback(self):
        first = mcp("first", "prepare_edit", start=True)
        later = mcp("later", "edit_video")
        for events in ([first, later], [first, later, mcp("first", "prepare_edit", True)],
                       [shell(1, "framx call prepare_edit --video /a", 1)],
                       [shell(1, "ffmpeg -i /a /b")], []):
            self.assertFalse(first_call(events)["accepted"])
        self.assertEqual(first_call([first, later, mcp("first", "prepare_edit")])["id"], "first")
        accepted = shell(1, "/usr/bin/framx edit-video x.mp4 --video y.mp4")
        self.assertEqual(first_call([accepted]), dict(id=1, via="cli", tool="edit_video", read=False, accepted=True))

    def test_audit_counts_misses_and_rejects_missing_costs(self):
        with tempfile.TemporaryDirectory() as root:
            for i, record in enumerate([shell(1, "ffmpeg -version"), mcp(2, "frames")]):
                p = Path(root) / str(i)
                p.mkdir()
                (p / "events.jsonl").write_text(json.dumps(record) + "\n")
                (p / "summary.json").write_text(json.dumps({"usage": {
                    "input_tokens": 123, "cached_input_tokens": 100, "output_tokens": 41}}))
            report = audit_first_calls(Path(root))
            self.assertEqual((report["attempted"], report["accepted"]), (2, 1))
            self.assertEqual(report["tokens"], {"input": 246, "cached": 200, "uncached": 46, "output": 82})
            (p / "summary.json").write_text("{}")
            with self.assertRaisesRegex(ValueError, "token"):
                audit_first_calls(Path(root))
