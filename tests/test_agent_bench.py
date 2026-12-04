"""Regression tests for resuming a benchmark and loading each arm's skill."""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from eval import agent_bench as bench


class TestAgentBench(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)

    def cli(self, step, *args, check=True):
        return subprocess.run([sys.executable, bench.__file__, step, self.out, *args],
                              capture_output=True, text=True, check=check)

    def completed(self, task, arms):
        for arm in arms:
            run = self.out / "runs" / f"{task}-{arm}"
            run.mkdir(parents=True)
            (run / "run.json").write_text(json.dumps({"task": task, "arm": arm, "seconds": 3, "tools": {},
                "tool_calls": 0, "tokens_in": 0, "tokens_out": 0, "notional_usd": 0}))

    def test_resuming_a_run_keeps_arm_order_for_followup_commands(self):
        task, arms = "kinetic-data", ["bare", "framx"]
        self.completed(task, arms)
        (self.out / "tools").mkdir()
        (self.out / "tools/requirements.txt").touch()
        (self.out / "material").mkdir()
        (self.out / "material/song.wav").touch()
        self.cli("run", "--only", task, "--arms", *arms)
        self.cli("run", "--only", task, "--arms", "framx")
        self.assertEqual(json.loads((self.out / "arms.json").read_text()), arms)
        self.cli("score")
        self.cli("report")
        self.assertEqual(list(json.loads((self.out / "scores.json").read_text())), [f"{task}-{arm}" for arm in arms])
        self.assertEqual([r["arm"] for r in json.loads((self.out / "results.json").read_text())["runs"]], arms)

    def test_three_arm_reports_use_the_selected_judgement(self):
        task, arms = "ted-linkedin", ["bare", "v0.3.0", "framx"]
        self.completed(task, arms)
        # Older runs have no arm manifest. All completed arms can still be scored and reported.
        self.cli("score")
        self.assertEqual(set(json.loads((self.out / "scores.json").read_text())), {f"{task}-{a}" for a in arms})
        self.assertIn("predates arms.json", self.cli("judge", check=False).stderr)
        (self.out / "arms.json").write_text(json.dumps(arms))
        other = {"transcripts": {a: "opening" for a in arms[1:]}, "winner": "framx", "votes": []}
        (self.out / "judge.json").write_text(json.dumps({task: other}))
        for arm in arms:
            (self.out / "runs" / f"{task}-{arm}" / "clip.mp4").write_text(arm)
        # Exercise fresh judging and cache reuse without transcribing fixtures or calling the paid judge.
        with patch("sys.argv", [bench.__file__, "judge", str(self.out)]), \
                patch.object(bench, "transcript", side_effect=Path.read_text), \
                patch.object(bench, "judge_pair", return_value={"better": "same"}) as vote:
            bench.main()
            bench.main()
        self.assertCountEqual([call.args[1:3] for call in vote.call_args_list], [("bare", "v0.3.0"), ("v0.3.0", "bare")])
        report = self.cli("report").stdout
        self.assertIn("| same |", next(row for row in report.splitlines() if "| v0.3.0 |" in row))
        self.assertNotIn("| same |", next(row for row in report.splitlines() if "| framx |" in row))
        data = json.loads((self.out / "results.json").read_text())
        self.assertEqual([r["arm"] for r in data["runs"]], arms)
        self.assertEqual(data["judge"][task]["winner"], "same")
        self.cli("report", "--arms", *reversed(arms[1:]))
        data = json.loads((self.out / "results.json").read_text())
        self.assertEqual(data["summary"]["framx"]["judge_wins"], 1)
        self.assertEqual(data["summary"]["judge_split_or_same"], 0)

    def test_render_counts_match_successful_results_to_each_mode(self):
        log = self.out / "log.jsonl"
        tools = [
            ("mcp__vidx__render", {}), ("mcp__framx__render", {"draft": True}),
            ("mcp__framx__render", {"preview_frames": [0, 24]}),
            ("mcp__framx__render", {"dry_run": True, "preview_frames": [0, 24]}), ("Bash", {}),
            ("mcp__framx__render", {}), ("mcp__framx__render", {"preview_frames": [0, 8]})]
        blocks = [{"type": "tool_use", "id": str(i), "name": tool, "input": args} for i, (tool, args) in enumerate(tools)]
        event = {"type": "assistant", "message": {"content": blocks}}
        results = [{"type": "tool_result", "tool_use_id": str(i), "content": [{"type": "text", "text": "done"}]}
                   for i in (4, 3, 2, 1, 0)]
        results.append({"type": "tool_result", "tool_use_id": "5", "is_error": True, "content": "FFmpeg failed"})
        # One unanswered preview, an unrelated tool and replayed stream events.
        response = {"type": "user", "message": {"content": results}}
        log.write_text("\n".join(map(json.dumps, [event, response, event, response])))
        self.assertEqual(bench.render_calls(log), {"full": 2, "range": 1, "dry_run": 1})

    def test_skill_links_resolve_in_each_tool_arms_working_directory(self):
        old = self.out / "release" / "plugins/claude-code/skills/vidx"
        (old / "references").mkdir(parents=True)
        (old / "references/timelines.md").write_text("release reference")
        (old / "SKILL.md").write_text("---\nname: vidx\n---\n[timeline](references/timelines.md)")
        for arm in ("framx", "v0.3.0", "bare"):
            run = self.out / arm
            run.mkdir()
            with patch.dict(os.environ, FRAMX_BENCH_V030=str(self.out / "release")):
                cmd = bench.command(arm, "task", run, "brief")
            if arm == "bare":
                self.assertNotIn("--append-system-prompt", cmd)
                self.assertFalse((run / "references").exists())
                continue
            prompt = cmd[cmd.index("--append-system-prompt") + 1]
            links = re.findall(r"\]\((references/[^)]+)\)", prompt)
            self.assertIn("references/timelines.md", links)
            directory = old if arm == "v0.3.0" else bench.REPO / "plugins/claude-code/skills/framx"
            for link in links:
                self.assertEqual((run / link).read_bytes(), (directory / link).read_bytes())
