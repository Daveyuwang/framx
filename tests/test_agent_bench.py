"""The agent benchmark's own logic, on canned Claude Code logs: no test calls a model."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from eval import agent_bench as bench
from framx.media import ffmpeg

FAKE_CLAUDE = """#!/bin/sh
canned="$(dirname "$0")/../../canned"
if [ "$1" = "--version" ]; then cat "$canned/version"; exit 0; fi
run="$(basename "$PWD")"
echo "$run" >> "$canned/calls"
cat "$canned/$run.jsonl"
if [ -f "$canned/$run.clip" ]; then cp "$canned/$run.clip" clip.mp4; fi
"""


def events(result: dict, error: str | None = None, version="9.9.9",
           tools=("Bash", "Read", "mcp__framx__render", "mcp__vidx__render")) -> str:
    """A stream-json log as `claude -p --output-format stream-json --verbose` writes it."""
    init = {"type": "system", "subtype": "init", "claude_code_version": version, "tools": list(tools)}
    said = {"type": "assistant", "message": {"content": [
        {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "ffmpeg -i in.mp4 clip.mp4"}}]}}
    last = {"type": "assistant", "message": {"content": [{"type": "text", "text": result.get("result", "")}]}}
    if error:
        last["error"] = error
    usage = {"input_tokens": 10, "cache_creation_input_tokens": 1000, "cache_read_input_tokens": 20000, "output_tokens": 500}
    end = {"type": "result", "subtype": "success", "is_error": False, "num_turns": 3, "total_cost_usd": 0.5,
           "usage": usage, "result": "done"} | result
    return "\n".join(json.dumps(e) for e in (init, said, last, end)) + "\n"


DONE = events({"result": "Saved the clip."})
LIMIT = events({"is_error": True, "api_error_status": 429, "api_error": "usage_limit_reached",
                "result": "You've hit your limit · resets 3am (UTC)"}, error="rate_limit")
LOGIN = events({"is_error": True, "result": "Not logged in · Please run /login"}, error="authentication_failed")
OVERLOADED = events({"is_error": True, "api_error_status": 529, "terminal_reason": "api_error",
                     "result": "API Error: 529 Overloaded"}, error="overloaded")


class TestAgentBench(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)
        pause = patch.dict(os.environ, FRAMX_BENCH_SERVICE_PAUSE="0")
        pause.start()
        self.addCleanup(pause.stop)

    def cli(self, step, *args, check=True):
        return subprocess.run([sys.executable, bench.__file__, step, self.out, *args],
                              capture_output=True, text=True, check=check)

    def bench_home(self, version="9.9.9 (Claude Code)"):
        """What `run` needs before it starts, made cheaply, and a `claude` on its PATH that replays canned logs."""
        (self.out / "tools/bin").mkdir(parents=True, exist_ok=True)
        (self.out / "tools/requirements.txt").touch()
        (self.out / "material").mkdir(exist_ok=True)
        (self.out / "material/song.wav").touch()
        fake = self.out / "tools/bin/claude"
        fake.write_text(FAKE_CLAUDE)
        fake.chmod(0o755)
        (self.out / "canned").mkdir(exist_ok=True)
        (self.out / "canned/version").write_text(version)

    def can(self, run: str, log: str, clip=False):
        (self.out / "canned" / f"{run}.jsonl").write_text(log)
        if clip:
            (self.out / "canned" / f"{run}.clip").write_text("a clip")

    def calls(self) -> list[str]:
        path = self.out / "canned/calls"
        return path.read_text().split() if path.exists() else []

    def completed(self, task, arms, k=1, **extra):
        for arm in arms:
            run = bench.run_dir(self.out, task, arm, k)
            run.mkdir(parents=True)
            (run / "run.json").write_text(json.dumps({"task": task, "arm": arm, "seconds": 3, "tools": {},
                "tool_calls": 0, "tokens_in": 0, "tokens_out": 0, "notional_usd": 0} | extra))

    def test_repeats_run_in_shuffled_blocks_and_record_load_and_versions(self):
        self.bench_home()
        task, arms = "kinetic-data", ["bare", "v0.3.0", "framx"]
        for arm in arms:
            for k in (1, 2):
                self.can(bench.run_dir(self.out, task, arm, k).name, DONE, clip=True)
        with patch.dict(os.environ, FRAMX_BENCH_V030=str(self.out / "nowhere")):
            # v0.3.0 needs its release tree; without one the run refuses before anything starts
            self.assertIn("FRAMX_BENCH_V030", self.cli("run", "--only", task, "--arms", *arms, check=False).stderr)
        arms = ["bare", "framx"]
        self.cli("run", "--only", task, "--arms", *arms, "--repeats", "2", "--seed", "5")
        order = json.loads((self.out / "order.json").read_text())
        self.assertEqual(len(order), 1)
        self.assertEqual((order[0]["seed"], order[0]["repeats"]), (5, 2))
        self.assertEqual([(b["task"], b["repeat"]) for b in order[0]["blocks"]], [(task, 1), (task, 2)])
        for b in order[0]["blocks"]:
            self.assertCountEqual(b["arms"], arms)
        ran = [bench.run_dir(self.out, task, arm, b["repeat"]).name for b in order[0]["blocks"] for arm in b["arms"]]
        self.assertEqual(self.calls(), ran)
        self.assertEqual(sorted(ran), ["kinetic-data-bare", "kinetic-data-bare-r2", "kinetic-data-framx",
                                       "kinetic-data-framx-r2"])
        for name in ran:
            r = json.loads((self.out / "runs" / name / "run.json").read_text())
            self.assertEqual(r["repeat"], 2 if name.endswith("-r2") else 1)
            self.assertEqual(len(r["load"]), 2)
            self.assertTrue(all(isinstance(x, float) for x in r["load"]))
            self.assertEqual((r["claude_code"], r["tokens_in"], r["tokens_out"]), ("9.9.9", 21010, 500))
            self.assertTrue(r["output"].endswith(f"{name}/clip.mp4"))
            self.assertNotIn("invalid", r)
        versions = json.loads((self.out / "versions.json").read_text())
        self.assertEqual(versions["claude_code"], "9.9.9 (Claude Code)")
        self.assertEqual((versions["model"], versions["effort"]), (bench.MODEL, bench.EFFORT))
        self.assertRegex(versions["commit"], r"^[0-9a-f]{40}$")
        self.assertIn("status", versions)
        self.assertTrue(versions["chip"] and versions["macos"])
        # Started again, the batch keeps its order and runs nothing twice.
        self.cli("run", "--only", task, "--arms", *arms, "--repeats", "2")
        self.assertEqual(len(json.loads((self.out / "order.json").read_text())), 1)
        self.assertEqual(self.calls(), ran)
        # Another Claude Code under the same OUT would mix versions: refused.
        (self.out / "canned/version").write_text("9.9.10 (Claude Code)")
        r = self.cli("run", "--only", task, "--arms", *arms, "--repeats", "2", check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("claude_code", r.stderr)
        # The report reads every repeat. Their scores are written here: measuring needs real clips.
        scores = {name: {"delivered": True, "findings": []} for name in ran}
        (self.out / "scores.json").write_text(json.dumps(scores))
        self.cli("score")
        self.cli("report")
        data = json.loads((self.out / "results.json").read_text())
        self.assertEqual(sorted(r["run"] for r in data["runs"]), sorted(ran))
        self.assertEqual(data["cells"][task]["framx"]["runs"], 2)

    def test_runs_that_end_on_a_limit_or_service_error_run_again(self):
        self.bench_home()
        task, arms = "kinetic-data", ["bare", "framx"]
        self.cli("run", "--only", task, "--arms", *arms, "--seed", "1", check=False)  # no canned logs yet: no result
        first, second = [bench.run_dir(self.out, task, arm).name for arm in
                         json.loads((self.out / "order.json").read_text())[0]["blocks"][0]["arms"]]
        self.assertEqual(self.calls(), [first, second])
        for name in (first, second):
            self.assertTrue(json.loads((self.out / "runs" / name / "run.json").read_text())["invalid"].startswith(
                "service: no result event"))
        # A usage limit stops the batch: the next run would hit it too.
        self.can(first, LIMIT)
        self.can(second, DONE, clip=True)
        r = self.cli("run", "--only", task, "--arms", *arms, check=False)
        self.assertEqual(r.returncode, 3)
        self.assertIn("limit resets", r.stdout)
        self.assertEqual(self.calls(), [first, second, first])
        self.assertTrue(json.loads((self.out / "runs" / first / "run.json").read_text())["invalid"].startswith("usage limit"))
        self.assertEqual(sorted(p.name for p in (self.out / "invalid").iterdir()), [f"{first}.1", f"{second}.1"])
        # A login failure stops it too; an overloaded service does not.
        self.can(first, LOGIN)
        self.assertEqual(self.cli("run", "--only", task, "--arms", *arms, check=False).returncode, 3)
        self.can(first, OVERLOADED)
        self.assertEqual(self.cli("run", "--only", task, "--arms", *arms).returncode, 0)
        self.assertEqual(self.calls()[-2:], [first, second])
        self.assertTrue(json.loads((self.out / "runs" / first / "run.json").read_text())["invalid"].startswith("service"))
        self.assertNotIn("invalid", json.loads((self.out / "runs" / second / "run.json").read_text()))
        # Resumed with the service back, the run counts; an agent that stops without a file is a result too.
        self.can(first, DONE)
        self.cli("run", "--only", task, "--arms", *arms)
        r = json.loads((self.out / "runs" / first / "run.json").read_text())
        self.assertNotIn("invalid", r)
        self.assertIsNone(r["output"])
        self.assertEqual(sorted(p.name for p in (self.out / "invalid").iterdir()),
                         [f"{first}.{i}" for i in (1, 2, 3, 4)] + [f"{second}.1"])
        self.cli("report")
        data = json.loads((self.out / "results.json").read_text())
        self.assertEqual(len(data["runs"]), 2)
        self.assertEqual([x["reason"].split(":")[0] for x in data["invalid"]],
                         ["service", "usage limit", "login", "service", "service"])

    def test_which_endings_are_results(self):
        ok = {"type": "result", "subtype": "success", "is_error": False}
        self.assertIsNone(bench.invalid_reason(0, ok, None))
        self.assertIsNone(bench.invalid_reason("timeout", {}, None))
        too_long = ok | {"is_error": True, "result": "Prompt is too long", "terminal_reason": "prompt_too_long"}
        self.assertIsNone(bench.invalid_reason(1, too_long, "invalid_request"))
        self.assertEqual(bench.invalid_reason(1, {}, None), "service: no result event (exit 1)")
        for text, error, want in (("Claude AI usage limit reached|1764900000", None, "usage limit"),
                                  ("Credit balance is too low", "billing_error", "usage limit"),
                                  ("OAuth token revoked · Please run /login", None, "login"),
                                  ("API Error: 500 Internal server error", "server_error", "service"),
                                  ("Request timed out", None, "service")):
            failed = ok | {"is_error": True, "result": text, "terminal_reason": "api_error"}
            self.assertTrue(bench.invalid_reason(1, failed, error).startswith(want), text)
        ended = ok | {"subtype": "error_during_execution", "is_error": True}
        self.assertTrue(bench.invalid_reason(1, ended, None).startswith("service"))
        # A 429 is a usage limit only when it says so; otherwise a capacity limit that passes.
        busy = ok | {"is_error": True, "api_error_status": 429,
                     "result": "API Error: Request rejected (429) · this may be a temporary capacity issue."}
        self.assertTrue(bench.invalid_reason(1, busy, "rate_limit").startswith("service"))
        for limited in ({"api_error": "usage_limit_reached"}, {"api_error": "model_requires_usage_credits"},
                        {"result": "You've hit your limit · resets 3am (UTC)"}):
            self.assertTrue(bench.invalid_reason(1, busy | limited, "rate_limit").startswith("usage limit"), limited)

    def test_a_tool_arm_without_its_tools_or_service_runs_again(self):
        self.bench_home()
        task = "kinetic-data"
        self.can(f"{task}-framx", events({"result": "Saved the clip."}, tools=["Bash", "Read"]), clip=True)
        self.can(f"{task}-bare", events({"result": "Saved the clip."}, tools=["Bash", "Read"]), clip=True)
        self.assertEqual(self.cli("run", "--only", task, "--arms", "bare", "framx").returncode, 0)
        record = lambda name: json.loads((self.out / "runs" / name / "run.json").read_text())  # noqa: E731
        self.assertTrue(record(f"{task}-framx")["invalid"].startswith("tools: the framx arm"))
        self.assertNotIn("invalid", record(f"{task}-bare"))
        # Three runs in a row without a result from the service (or the tools) stop the batch.
        r = self.cli("run", "--only", task, "--arms", "bare", "framx", "--repeats", "3", check=False)
        self.assertEqual(r.returncode, 3)
        self.assertIn("three runs in a row", r.stdout)
        self.assertIn(f"{task}-framx-r3", r.stdout)

    def test_material_a_run_adds_moves_into_its_folder(self):
        self.bench_home()
        task = "kinetic-data"
        self.can(f"{task}-bare", DONE, clip=True)
        fake = self.out / "tools/bin/claude"
        fake.write_text(FAKE_CLAUDE + 'echo "notes" > ../../material/notes.txt\necho "x" >> ../../material/song.wav\n')
        self.cli("run", "--only", task, "--arms", "bare")
        run = self.out / "runs" / f"{task}-bare"
        self.assertEqual(json.loads((run / "run.json").read_text())["material_added"], ["notes.txt", "song.wav (changed)"])
        self.assertEqual(sorted(p.name for p in (self.out / "material").iterdir()), ["song.wav"])
        self.assertEqual((self.out / "material/song.wav").read_text(), "")
        self.assertEqual((run / "material-added/notes.txt").read_text(), "notes\n")
        self.assertEqual((run / "material-changed/song.wav").read_text(), "x\n")
        # What a stopped run left is put back when the batch starts again.
        (self.out / "material/stray.txt").write_text("left")
        (self.out / "material/song.wav").unlink()
        self.cli("run", "--only", task, "--arms", "bare")
        self.assertEqual(sorted(p.name for p in (self.out / "material").iterdir()), ["song.wav"])
        self.assertEqual([p.name for p in self.out.glob("invalid/material-*/material-added/*")], ["stray.txt"])

    def test_report_gives_each_brief_and_arm_its_median_and_range(self):
        task = "montage-song"
        for k, (minutes, tokens, load) in enumerate([(10, 2e6, 2.5), (14, 5e6, 5.2), (11, 3e6, 3.0)], 1):
            self.completed(task, ["framx"], k, seconds=minutes * 60, tokens_in=tokens, load=[load, 3.0])
            self.completed(task, ["bare"], k, seconds=minutes * 30, tokens_in=tokens / 2, load=[2.0, 2.0])
        self.completed(task, ["bare"], 4, invalid="usage limit: You've hit your limit")
        for k in (2, 3):  # logs without a render
            (bench.run_dir(self.out, task, "framx", k) / "log.jsonl").write_text(DONE)
        log = self.out / "runs" / f"{task}-framx" / "log.jsonl"
        blocks = [{"type": "tool_use", "id": str(i), "name": "mcp__framx__render", "input": args}
                  for i, args in enumerate([{}, {"preview_frames": [0, 30]}, {"dry_run": True}, {}])]
        answers = [{"type": "tool_result", "tool_use_id": str(i), "content": "done"} for i in range(4)]
        log.write_text(json.dumps({"type": "assistant", "message": {"content": blocks}}) + "\n" +
                       json.dumps({"type": "user", "message": {"content": answers}}) + "\n")
        scores = {f"{task}-framx": {"delivered": True, "findings": []},
                  f"{task}-framx-r2": {"delivered": True, "findings": ["a cut inside a word"]},
                  f"{task}-bare": {"delivered": True, "findings": []}, f"{task}-bare-r2": {"delivered": False}}
        (self.out / "scores.json").write_text(json.dumps(scores))
        (self.out / "render_counts.json").write_text(json.dumps({f"{task}-bare": {"full": 3, "range": 0, "dry_run": 0},
                                                                 f"{task}-bare-r2": {"full": 5, "range": 0, "dry_run": 1}}))
        (self.out / "arms.json").write_text(json.dumps(["bare", "framx"]))
        printed = self.cli("report").stdout
        data = json.loads((self.out / "results.json").read_text())
        framx, bare = data["cells"][task]["framx"], data["cells"][task]["bare"]
        self.assertEqual((framx["runs"], framx["delivered"], framx["ready"]), (3, 2, 1))
        self.assertEqual(framx["minutes"], {"median": 11, "min": 10, "max": 14})
        self.assertEqual(framx["tokens_in"], {"median": 3e6, "min": 2e6, "max": 5e6})
        self.assertEqual(framx["full_renders"], {"median": 0, "min": 0, "max": 2})
        self.assertEqual(framx["range_previews"], {"median": 0, "min": 0, "max": 1})
        self.assertEqual(framx["dry_runs"], {"median": 0, "min": 0, "max": 1})
        self.assertEqual((bare["runs"], bare["delivered"], bare["ready"]), (3, 1, 1))  # r3 is not scored yet
        self.assertEqual(bare["full_renders"], {"median": 4, "min": 3, "max": 5})
        self.assertEqual(data["loaded"], [f"{task}-framx-r2"])
        self.assertEqual(data["invalid"], [{"run": f"{task}-bare-r4", "reason": "usage limit: You've hit your limit"}])
        self.assertIn(f"| {task} | framx | 3 | 2 | 1 | 11 (10-14) | 3.0 (2.0-5.0) | 0 (0-2) |", printed)
        self.assertIn(f"- {task}-framx-r2", printed)

    def test_resuming_a_run_keeps_arm_order_for_followup_commands(self):
        task, arms = "kinetic-data", ["bare", "framx"]
        self.completed(task, arms)
        self.bench_home()
        self.cli("run", "--only", task, "--arms", *arms)
        self.cli("run", "--only", task, "--arms", "framx")
        self.assertEqual(json.loads((self.out / "arms.json").read_text()), arms)
        self.assertEqual(self.calls(), [])
        self.cli("score")
        self.cli("report")
        self.assertEqual(list(json.loads((self.out / "scores.json").read_text())), [f"{task}-{arm}" for arm in arms])
        self.assertEqual([r["arm"] for r in json.loads((self.out / "results.json").read_text())["runs"]], arms)

    def test_the_transcript_judge_compares_framx_with_each_arm_per_repeat(self):
        task, arms = "ted-linkedin", ["bare", "v0.3.0", "framx"]
        for k in (1, 2):
            self.completed(task, arms, k)
            for arm in arms:
                (bench.run_dir(self.out, task, arm, k) / "clip.mp4").write_text(f"{arm} {k}")
        self.completed("product-demo", arms)  # narrated by the agent: not a cut of a recording
        (self.out / "arms.json").write_text(json.dumps(arms))
        old = {"transcripts": {"bare": "opening", "framx": "opening"}, "winner": "framx", "votes": []}
        (self.out / "judge.json").write_text(json.dumps({task: old}))  # a file from before repeats
        with patch("sys.argv", [bench.__file__, "judge", str(self.out)]), \
                patch.object(bench, "transcript", side_effect=Path.read_text), \
                patch.object(bench, "judge_pair", side_effect=lambda brief, a, b, cwd: {
                    "better": "A" if a.startswith("framx") else "B"}) as vote:
            bench.main()
            bench.main()  # judged pairs are kept
        asked = [call.args[1:3] for call in vote.call_args_list]
        self.assertEqual(len(asked), 6)  # two arms, two repeats, two orders, less the pair the old file judged
        for k in (1, 2):
            for other in ("bare", "v0.3.0"):
                self.assertCountEqual([a for a in asked if f"{other} {k}" in a], [] if (k, other) == (1, "bare") else
                                      [(f"framx {k}", f"{other} {k}"), (f"{other} {k}", f"framx {k}")])
        saved = json.loads((self.out / "judge.json").read_text())
        self.assertEqual(saved[f"{task}:bare:r2"]["winner"], "framx")
        self.cli("report")
        tally = json.loads((self.out / "results.json").read_text())["judge"]["tally"]["transcript"]
        self.assertEqual(tally["bare"], {"framx": 2, "bare": 0, "split": 0, "same": 0})
        self.assertEqual(tally["v0.3.0"], {"framx": 2, "v0.3.0": 0, "split": 0, "same": 0})

    def test_both_orders_must_agree_for_a_win(self):
        self.assertEqual(bench.outcome([{"winner": "framx"}, {"winner": "framx"}]), "framx")
        self.assertEqual(bench.outcome([{"winner": "framx"}, {"winner": "bare"}]), "split")
        self.assertEqual(bench.outcome([{"winner": "framx"}, {"winner": "same"}]), "split")
        self.assertEqual(bench.outcome([{"winner": "same"}, {"winner": "same"}]), "same")

    def test_the_audiovisual_judge_gets_anonymous_copies_and_the_brief_only(self):
        task = "montage-song"
        for arm, colour in (("framx", "red"), ("bare", "blue")):
            run = bench.run_dir(self.out, task, arm)
            run.mkdir(parents=True)
            (run / "run.json").write_text(json.dumps({"task": task, "arm": arm}))
            subprocess.run([ffmpeg(), "-v", "error", "-f", "lavfi", "-i", f"color=c={colour}:s=160x90:r=10:d=1",
                            "-f", "lavfi", "-i", "sine=f=440:d=1", "-c:v", "libx264", "-c:a", "aac",
                            "-metadata", f"title={arm} edit", "-metadata:s:v", f"handler_name={arm}", "-shortest",
                            str(run / "clip.mp4")], check=True)
        with patch("sys.argv", [bench.__file__, "judge", str(self.out), "--av", "--arms", "framx", "bare",
                                "--judge-model", "doubao-seed-2-1-lite", "--judge-fps", "2", "--dry-run"]):
            bench.main()
        key = json.loads((self.out / "judge/key.json").read_text())
        self.assertEqual(sorted(v["run"] for v in key.values()), [f"{task}-bare", f"{task}-framx"])
        for name in key:
            self.assertRegex(name, r"^[0-9a-f]{12}\.mp4$")
            # FFmpeg echoes the input path. A parent directory named framx would look like a leaked tag.
            tags = subprocess.run([ffmpeg(), "-hide_banner", "-i", name], cwd=self.out / "judge/clips",
                                  capture_output=True, text=True).stderr
            self.assertNotRegex(tags, r"framx|bare|title|Lavf|edit")
            self.assertRegex(tags, r"yuv420p\(tv, bt709[,)]")  # primaries, transfer and matrix all BT.709
        requests = sorted((self.out / "judge/requests/doubao-seed-2-1-lite-2fps").glob("*.json"))
        self.assertEqual(len(requests), 2)
        for path in requests:
            text = path.read_text()
            body = json.loads(text)
            parts = body["messages"][0]["content"]
            self.assertEqual([p["type"] for p in parts], ["text", "video_url", "text", "video_url", "text"])
            self.assertEqual({p["video_url"]["fps"] for p in parts if p["type"] == "video_url"}, {2})
            self.assertIn(bench.TASKS[task]["brief"], parts[-1]["text"])
            self.assertNotRegex(text, r"framx|bare|runs/|/Users|" + re.escape(str(self.out)))
        self.assertEqual(list(self.out.glob("judge-av*.json")), [])
        # A clip over the route's limit is that pair's error, which the next judge run asks again.
        with patch("sys.argv", [bench.__file__, "judge", str(self.out), "--av", "--arms", "framx", "bare",
                                "--judge-model", "qwen3.8-omni-flash"]), \
                patch.dict(bench.JUDGES["qwen3.8-omni-flash"], mb=1e-6), patch.object(bench, "av_send") as send:
            bench.main()
        send.assert_not_called()
        saved = json.loads((self.out / "judge-av-qwen3.8-omni-flash.json").read_text())
        self.assertIn("over the", saved[f"{task}:bare:r1"]["error"])
        self.assertEqual(bench.judgements(saved), [])
        # --dry-run and --controls belong to the audiovisual judge.
        for flag in ("--dry-run", "--controls"):
            self.assertIn("--av", self.cli("judge", flag, check=False).stderr)

    def test_probe_checks_both_speech_orders_and_pins_gemini(self):
        folder, keyfile, _ = bench.judge_folder(self.out)
        key = {}
        for i in range(2):
            name = f"{i}.mp4"
            (folder / name).write_bytes(b"test clip")
            key[name] = {"run": f"sample-{i}"}
        keyfile.write_text(json.dumps(key))
        answers = iter([{"video": "A", "number": 73}, {"video": "B", "number": 73},
                        {"video": "B", "seconds": 2.4}, {"A": "red", "B": "blue"}])
        def send(judge, body, parse):
            self.assertEqual(body["provider"], {"order": ["google-vertex"], "allow_fallbacks": False})
            self.assertNotIn(str(self.out), json.dumps(body))
            self.assertNotIn("sample-", json.dumps(body))
            return parse(json.dumps(next(answers))), {"total_tokens": 123}
        result = bench.probe_judge(self.out, "gemini-4-carbon", None, send=send)
        self.assertTrue(result["hears_number"])
        self.assertEqual(len(result["requests"]), 4)
        self.assertEqual(result["requests"]["speech_second"]["usage"]["total_tokens"], 123)
        for p in (self.out / "judge/probe").glob("*.mp4"):
            info = subprocess.run([ffmpeg(), "-i", str(p)], capture_output=True, text=True).stderr
            self.assertIn("00:00:05.00", info)
            self.assertEqual("Audio:" in info, p.stem == "spoken")

    def test_one_oversize_edit_raises_the_crf_for_its_whole_brief(self):
        def encode(src, dst, crf):
            dst.write_bytes(b"x" * (105 if src.parent.name == "large" and crf == 18 else 70))
        with patch.object(bench, "judge_encode", side_effect=encode) as encoded:
            copies = bench.brief_copies(self.out, ["large", "small"], limit=100)
            self.assertEqual(encoded.call_count, 4)
            self.assertEqual(bench.brief_copies(self.out, ["large", "small"], limit=100), copies)
            self.assertEqual(encoded.call_count, 4)
        key = json.loads((self.out / "judge/key.json").read_text())
        self.assertEqual({v["crf"] for v in key.values()}, {21})
        self.assertTrue(all(p.stat().st_size < 96 for p in copies.values()))

    def test_control_pairs_pass_on_twelve_damaged_and_every_identical(self):
        key, saved = {}, {}
        kinds = [k for k, _ in bench.CONTROLS]
        for i, kind in enumerate(kinds, 1):
            pid, a, b = f"c{i:02d}", f"a{i}", f"b{i}"
            key[a] = {"control": pid, "kind": kind, "role": "copy" if kind == "same" else "clean"}
            key[b] = {"control": pid, "kind": kind, "role": "copy" if kind == "same" else "damaged"}
            # The judge misses both "louder" pairs, and answers by position on the first identical pair.
            if kind == "same":
                votes = [{"A": a, "B": b, "better": "A", "winner": a}, {"A": b, "B": a, "better": "A", "winner": b}] \
                    if i == 1 else [{"A": a, "B": b, "better": "same", "winner": "same"}] * 2
            else:
                pick = b if kind == "louder-8db" else a
                votes = [{"A": a, "B": b, "winner": pick, "better": "A" if pick == a else "B"},
                         {"A": b, "B": a, "winner": pick, "better": "B" if pick == a else "A"}]
            saved[pid] = {"files": [a, b], "votes": votes, "winner": bench.outcome(votes)}
        (self.out / "judge").mkdir()
        (self.out / "judge/key.json").write_text(json.dumps(key))
        saved["c99"] = {"files": ["x", "y"], "error": "the judge's API answered 500"}
        r = bench.control_results(self.out, saved)
        self.assertEqual((r["damaged_ok"], r["damaged"], r["identical_ok"], r["identical"]), (12, 14, 6, 6))
        self.assertTrue(r["passed"])
        self.assertEqual(r["blind_to"], ["louder-8db"])
        self.assertEqual((r["order_differs"], r["same_position"]), (1, 1))
        self.assertEqual(r["errors"], ["c99"])

    def test_a_first_word_cut_starts_inside_the_sound(self):
        import numpy as np
        sr = 16000
        quiet = np.random.default_rng(1).normal(0, 0.001, int(0.16 * sr))  # a lead-in Whisper counts as the word
        voice = 0.3 * np.sin(2 * np.pi * 220 * np.arange(int(0.5 * sr)) / sr)
        self.assertEqual(bench.attack(np.concatenate([quiet, voice]), sr, 0.0), 0.16)
        self.assertEqual(bench.attack(voice, sr, 0.0), 0.0)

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
        for arm in ("framx", "framx-gen", "v0.3.0", "bare"):
            run = self.out / arm
            run.mkdir()
            with patch.dict(os.environ, FRAMX_BENCH_V030=str(self.out / "release"), FRAMX_GEN_API_KEY="unused"):
                cmd = bench.command(arm, "task", run, "brief")
                env = bench.env_for(run, self.out / "tools", arm)
            self.assertEqual("FRAMX_GEN_API_KEY" in env, arm == "framx-gen")
            servers = json.loads(cmd[cmd.index("--mcp-config") + 1])["mcpServers"]
            if arm == "bare":
                self.assertNotIn("--append-system-prompt", cmd)
                self.assertEqual(servers, {})
                self.assertFalse((run / "skills").exists())
                self.assertIsNone(shutil.which("framx", path=env["PATH"]))
                continue
            prompt = cmd[cmd.index("--append-system-prompt") + 1]
            name = "vidx" if arm == "v0.3.0" else "framx"
            plugin = (self.out / "release" if arm == "v0.3.0" else bench.REPO) / "plugins/claude-code"
            self.assertIn(f"](skills/{name}/references/timelines.md)", prompt)
            if name == "framx":
                self.assertIn("](skills/create-and-edit-video-with-framx/SKILL.md)", prompt)
                self.assertIn("The request is brief", prompt)
                cli = shutil.which(name, path=env["PATH"])
                self.assertTrue(Path(cli).samefile(servers[name]["command"]))
                self.assertTrue(Path(cli).samefile(bench.REPO / ".venv/bin/framx"))
                tools = subprocess.run([name, "tools"], cwd=run, env=env, capture_output=True, text=True, check=True)
                self.assertIn("edit_video", json.loads(tools.stdout)["listed"])
            for page in (plugin / "skills").rglob("*.md"):
                self.assertEqual((run / page.relative_to(plugin)).read_bytes(), page.read_bytes())

    def test_preflight_needs_no_agent_or_material_and_rejects_a_contaminated_path(self):
        result = self.cli("preflight")
        self.assertIn("framx: preflight passed", result.stdout)
        self.assertIn("bare: preflight passed", result.stdout)
        self.assertEqual(list(self.out.iterdir()), [])
        self.bench_home()
        leaked = self.out / "tools/bin/framx"
        leaked.write_text("#!/bin/sh\nexit 1\n")
        leaked.chmod(0o755)
        for arm in ("bare", "framx"):
            result = self.cli("run", "--only", "kinetic-data", "--arms", arm, check=False)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("benchmark PATH", result.stderr)
        self.assertEqual(self.calls(), [])

    def test_preflight_detects_a_stale_cli_or_missing_sibling_skill(self):
        checkout = self.out / "checkout"
        plugin = checkout / "plugins/claude-code"
        shutil.copytree(bench.REPO / "plugins/claude-code", plugin)
        (checkout / ".venv/bin").mkdir(parents=True)
        (checkout / ".venv/bin/framx").symlink_to(bench.REPO / ".venv/bin/framx")
        manifest = plugin / ".claude-plugin/plugin.json"
        current = manifest.read_text()
        with patch.object(bench, "REPO", checkout):
            manifest.write_text('{"version":"0.0.0"}')
            with self.assertRaisesRegex(SystemExit, "match plugin version"):
                bench.preflight(self.out / "stale", self.out / "tools", "framx")
            manifest.write_text(current)
            (plugin / "skills/create-and-edit-video-with-framx/SKILL.md").unlink()
            with self.assertRaisesRegex(SystemExit, "broken skill link"):
                bench.preflight(self.out / "missing", self.out / "tools", "framx")

    def test_amounts_on_screen_and_the_savings_totals(self):
        self.assertEqual([round(t) for t in bench.TASKS["explainer-savings"]["totals"]], [398298, 184816])
        read = {"$398,298": [398298], "Total: $185K": [185000], "$0.4M by 65": [400000], "1.2 million": [1.2e6],
                "age 25 to 65": [], "$184,816.43": [184816], "398 298": [398298],
                "398,298 184,816": [398298, 184816], "At 65 398,298": [398298]}
        for text, want in read.items():
            self.assertEqual(bench.amounts(text), want, text)
