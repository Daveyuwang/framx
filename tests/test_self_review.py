"""Rendered, isolated review workflows. No model or network required."""
import asyncio
import io
import json
import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from unittest import TestCase, mock

from PIL import Image

from framx import (briefing, edit_log, learning, proposals, render, review, review_agent, review_frames, revision, runs,
                   self_review, timeline)
from tests.helpers import IsolatedTestCase, make_video


def decision(move="time", target="t1", values=None, frame=12):
    return dict(move=move, target=target, frame=frame, values=[2, 3] if values is None else values,
                reason="The name appears before the reveal.")


def prefer(side="B", risk=False, frame=12):
    return dict(choice=side, risk=risk, frame=frame, reason="The name now follows the action.")


class ReviewTurn(TestCase):
    def test_commands_disallow_tools_and_keep_the_goal_and_images_off_the_command_line(self):
        for engine in review_agent.AGENTS:
            def run(args, **kw):
                self.assertNotIn("private goal", " ".join(args))
                self.assertIn("private goal", kw["input"])
                self.assertNotIn("FRAMX_GEN_API_KEY", kw["env"])
                self.assertGreater(kw["timeout"], 0)
                if engine == "codex":
                    self.assertIn("read-only", args)
                    self.assertIn("--ignore-user-config", args)
                    self.assertIn("shell_tool", args)
                    self.assertIn("--ephemeral", args)
                    self.assertEqual((Path(kw["cwd"]) / "frame.jpg").read_bytes(), b"sample")
                    (Path(kw["cwd"]) / "result.json").write_text(json.dumps(prefer()))
                    event = dict(type="turn.completed", usage={"input_tokens": 123})
                else:
                    self.assertEqual(args[args.index("--tools") + 1], "")
                    self.assertIn("--strict-mcp-config", args)
                    self.assertIn("--no-session-persistence", args)
                    event = dict(type="result", result=json.dumps(prefer()), usage={"input_tokens": 123})
                return subprocess.CompletedProcess(args, 0, json.dumps(event))
            with self.subTest(engine=engine), mock.patch.object(review_agent.runs, "find", return_value="agent"), \
                    mock.patch.object(review_agent.media, "capture", run), mock.patch.dict(os.environ, FRAMX_GEN_API_KEY="no"):
                res, stats = review_agent.ask(dict(agent=engine, model="test", effort="high"), "private goal",
                                              self_review.VOTE, b"sample", threading.Event(), 10)
                self.assertEqual(res, prefer())
                self.assertEqual(stats["usage"], {"input_tokens": 123})

    def test_timeout_bad_reply_and_tool_use_fail_closed_without_retrying(self):
        for engine in review_agent.AGENTS:
            tool = (dict(type="item.completed", item={"type": "command_execution"}) if engine == "codex" else
                    dict(type="assistant", message={"content": [{"type": "tool_use"}]}))
            for response in [subprocess.TimeoutExpired("secret", 1), subprocess.CompletedProcess([], 1, "secret"),
                             subprocess.CompletedProcess([], 0, json.dumps(tool))]:
                with mock.patch.object(review_agent.runs, "find", return_value="agent"), \
                        mock.patch.object(review_agent.media, "capture", side_effect=[response]) as send:
                    with self.assertRaisesRegex(ValueError, "unchanged") as exc:
                        review_agent.ask(dict(agent=engine, effort="auto"), "a", {}, b"", threading.Event(), 1)
                    self.assertNotIn("secret", str(exc.exception))
                    self.assertEqual(send.call_count, 1)

    def test_checks_are_strict_about_frame_risk_and_side(self):
        for vote in (prefer("A"), prefer(risk=True), prefer("tie"), prefer(risk=0), prefer(frame=23)):
            self.assertFalse(self_review.preferred(vote, [12, 23], [[12, 23]], "B"))
        self.assertTrue(self_review.preferred(prefer(), [12, 23], [[12, 23]], "B"))
        with self.assertRaises(ValueError):
            self_review.preferred(prefer(frame=True), [1], [[0, 2]], "B")

    def test_guards_cover_leaks_detail_loss_and_unknown_protections(self):
        ok = dict(clock_equal=True, mix_equal=True, outside_exact=False, outside_min_ssim=.995, window_frames=[10, 22])
        picture = dict(track="picture", kind="replace", after_frames=[11, 21])
        result = dict(verification="pass", alignment=[{}], changes=[picture], picture_guard=ok)
        self.assertEqual(self_review.protection(result, {"clipped": []}), "")
        for bad in [dict(mix_equal=False), dict(clock_equal=False), dict(outside_min_ssim=.989),
                    dict(outside_min_ssim=None), dict(title_gap_frames=[15, 17]), dict(swap_min_ssim=.96)]:
            self.assertTrue(self_review.protection(dict(result, picture_guard=dict(ok, **bad)), {"clipped": []}))
        for bad in [dict(after_frames=[9, 21]), dict(kind="black"), dict(kind="detail_loss"),
                    dict(kind="shift"), dict(track="mix")]:
            self.assertTrue(self_review.protection(dict(result, changes=[dict(picture, **bad)]), {"clipped": []}))
        for bad in [dict(verification="unknown"), dict(alignment=[]), dict(changes=[])]:
            self.assertTrue(self_review.protection(dict(result, **bad), {"clipped": []}))
        self.assertTrue(self_review.protection(result, {"clipped": ["caption"]}))
        base = {"width": 1920, "height": 1080, "fps": "24/1", "frames": 30}
        for key in base:
            self.assertTrue(self_review.protection(dict(result, base=base, candidate={**base, key: 0}), {"clipped": []}))


class SelfReview(IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.src = make_video(self.media_dir / "a-private-name.mp4", duration=4, size="480x270", fps=24).resolve()
        self.out = self.root / "cut.mp4"
        self.tl = dict(video=[{"source": str(self.src), "in": 0, "out": 3}], captions=False, fps=24,
                       size="480x270", loudness=False, overlays=[dict(text="REVEAL", start=.5, end=3,
                                                                   position="center", size=.12, background="#111111")])
        render.render_timeline(self.tl, self.out, use_defaults=False)
        self.version = str(review.record(self.out)["mtime"])
        self.original = self.out.read_bytes()

    def proposal(self, **kw):
        p = proposals.Proposal(self.out, kw.pop("body", {"version": self.version}), "Reveal in the last second.",
                               kw.pop("agent", "codex"), None, saved=kw.pop("saved", True), visual=True, **kw)
        self.addCleanup(p.close)
        return p

    def test_assistant_only_delegates_an_available_review_on_its_own(self):
        lock = {"version": 1, "preserve": [{"track": "picture"}]}
        for agent, allow, rules, reply in [
            ("codex", False, None, {"visual_review": "feedback"}),
            ("dsh", True, None, {"visual_review": "feedback"}),
            ("claude", True, lock, {"visual_review": "suggest"}),
            ("codex", True, None, {"visual_review": "brief"}),
            ("codex", True, None, {"visual_review": "feedback", "changes": {"video": []}}),
        ]:
            with self.subTest(agent=agent, allow=allow, rules=rules, reply=reply):
                p = proposals.Proposal(self.out, {"version": self.version}, "Does this work?", agent, None,
                                       saved=True, rules=rules, allow_visual_review=allow)
                self.addCleanup(p.close)
                with self.assertRaisesRegex(ValueError, "unavailable review"):
                    p.finish(json.dumps(reply))
                self.assertFalse(p.visual)
                self.assertFalse(p.before.exists())
                self.assertIsNone(p.comparison)

    def test_assistant_uses_the_recorded_brief_for_an_original_brief_review(self):
        brief = "Keep everything unchanged."
        runs.new_run("codex", str(self.src), brief, None, None, None, str(self.out.resolve()))
        p = proposals.Proposal(self.out, {"version": self.version}, "对照原来的要求看看能不能改进。",
                               "codex", None, saved=True, allow_visual_review=True)
        self.addCleanup(p.close)
        summary = p.finish('{"visual_review":"brief"}')
        self.assertEqual(p.request_text, brief)
        self.assertEqual(p.stats["mode"], "brief")
        self.assertEqual(p.stats["turns"], [])
        self.assertIn("Kept your edit", summary)
        self.assertEqual(self.out.read_bytes(), self.original)

    def exercise(self, p, edit=None, vote=None, side="B"):
        calls = []
        def ask(meta, text, schema, sheet, cancel, timeout):
            self.assertNotIn(self.src.name, text)
            self.assertNotIn(str(self.root), text)
            self.assertLessEqual(timeout, 90 - len(calls))
            self.assertLessEqual(Image.open(io.BytesIO(sheet)).width, 1280)
            calls.append(text)
            if len(calls) == 1:
                return edit or decision(), {"seconds": 1}
            self.assertNotIn(decision()["reason"], text)
            return vote or prefer(), {"seconds": 1}
        with mock.patch.object(review_agent, "ask", ask), mock.patch("secrets.choice", return_value=side):
            p.worker.run()
        self.assertEqual(self.out.read_bytes(), self.original)
        return calls

    def test_verified_candidate_preserves_mix_and_needs_explicit_acceptance(self):
        p = self.proposal(rules={"version": 1, "preserve": [{"track": "mix"}]})
        calls = self.exercise(p)
        self.assertEqual(len(calls), 2, p.run.events[-1])
        self.assertEqual(p.stats["decision"], "proposed")
        self.assertEqual(p.comparison["reused"], "mix")
        self.assertTrue(p.comparison["picture_guard"]["mix_equal"])
        self.assertEqual(p.comparison["self_review"]["move"], "time")
        self.assertEqual(p.comparison["verification"], "pass")
        with self.assertRaises(ValueError):
            p.retry("bypass second look", None)
        preview = p.movie.read_bytes()
        p.accept()
        self.assertEqual(self.out.read_bytes(), preview)
        self.assertNotEqual(preview, self.original)
        self.assertEqual(review.record(self.out)["request"]["overlays"][0]["start"], 2)
        self.assertEqual(len(review.record(self.out)["history"]), 1)
        self.assertEqual(review.record(self.out)["self_review"]["move"], "time")
        self.assertFalse(review.state(str(self.out))["asks"])
        told = briefing.feedback_text(self.out)  # the agent hears of it, and learns nothing from it
        self.assertRegex(told, r'\n- \(from accepted proposal\) /overlays/0 "REVEAL" start 0.5 → 2\n')
        self.assertFalse(learning._eligible(edit_log.edits(self.out)[0]))

    def test_abstention_and_invalid_output_stop_before_render(self):
        with mock.patch.object(proposals, "render_timeline", side_effect=AssertionError("rendered on keep")):
            for edit in [decision("keep", "", []), decision(frame=600), decision(values=[-1, 5]),
                         decision("filter", "v1", []), dict(decision(), changes={"video": []})]:
                p = self.proposal()
                self.assertEqual(len(self.exercise(p, edit=edit)), 1)
                self.assertFalse(p.movie.exists())
                self.assertIsNone(p.comparison)
                self.assertEqual(p.run.meta["status"], "done" if edit["move"] == "keep" else "failed")
                with self.assertRaises(ValueError):
                    p.accept()

    def test_unsaved_trim_is_the_baseline_and_survives_the_proposal(self):
        body = dict(version=self.version, settings={"size": "480x270"},
                    clips=[{"i": 0, "in": .5, "out": 3.5}])
        p = self.proposal(saved=False, body=body)
        calls = self.exercise(p)
        self.assertEqual(len(calls), 2, p.run.events[-1])
        self.assertNotEqual(p.before.read_bytes(), self.original)
        self.assertEqual(p._before_record["request"]["video"][0]["in"], .5)
        self.assertEqual(p.stats["decision"], "proposed")
        self.assertEqual(json.loads(p.record.read_text())["request"]["video"][0]["in"], .5)
        self.assertEqual(json.loads(p.record.read_text())["request"]["overlays"][0]["start"], 2)
        self.assertEqual(review.record(self.out)["request"]["video"][0]["in"], 0)
        p.body["clips"][0]["in"] = 1
        with self.assertRaisesRegex(ValueError, "changed"):
            p.accept()
        self.assertEqual(self.out.read_bytes(), self.original)

    def test_review_stops_when_the_first_model_uses_the_budget(self):
        p = self.proposal()
        with mock.patch.object(review_agent, "ask", return_value=(decision(), {"seconds": 90})) as ask:
            p.worker.run()
        self.assertEqual(ask.call_count, 1)
        self.assertFalse(p.movie.exists())
        self.assertIn("timed out", p.run.events[-1]["text"])
        self.assertIsNone(p.comparison)
        self.assertEqual(self.out.read_bytes(), self.original)

    def test_uncertainty_or_changed_source_blocks_acceptance(self):
        p = self.proposal()
        self.exercise(p, side="A")
        self.assertEqual(p.stats["decision"], "declined")
        self.assertIsNone(p.comparison)
        with self.assertRaises(ValueError):
            p.accept()
        q = self.proposal()
        self.exercise(q, side="A", vote=prefer("A"))
        self.assertIsNotNone(q.comparison)
        self.src.touch()
        with self.assertRaises(ValueError):
            q.accept()
        self.assertEqual(self.out.read_bytes(), self.original)

    def test_mcp_is_opt_in_and_not_available_in_inner_agent_runs(self):
        from mcp import Client
        from mcp.client.stdio import StdioServerParameters

        def start(*args, **env):
            settings = {"FRAMX_DATA": str(self.data_dir), "FRAMX_CACHE": str(self.cache_dir), **env}
            return Client(StdioServerParameters(command=sys.executable, args=["-m", "framx", "mcp", *args], env=settings))

        async def check():
            for args, env in [([], {}), (["--self-review"], {"FRAMX_DISABLED_TOOLS": "self_review"}),
                              (["--self-review"], {"FRAMX_NONINTERACTIVE": "1"})]:
                async with start(*args, **env) as client:
                    self.assertNotIn("self_review", {t.name for t in (await client.list_tools()).tools})
            async with start("--self-review") as client:
                tool, = [t for t in (await client.list_tools()).tools if t.name == "self_review"]
                self.assertTrue(tool.annotations.open_world_hint)
                self.assertFalse(tool.annotations.read_only_hint)
                result = await client.call_tool("self_review", dict(video=str(self.out), goal="Reveal",
                                                agent="codex", output=str(self.out)))
                self.assertTrue(result.is_error)
                self.assertIn("fresh", result.content[0].text)
                result = await client.call_tool("self_review", dict(video=str(self.out), goal="Leave it unchanged",
                                                agent="codex", output=str(self.root / "skipped.mp4"),
                                                original_brief=True))
                self.assertFalse(result.is_error)
                info = json.loads(result.content[0].text)
                self.assertEqual((info["mode"], info["calls"], info["decision"]), ("brief", 0, "kept"))
        asyncio.run(check())

    def test_user_constraints_apply_before_and_after_review(self):
        with self.assertRaisesRegex(ValueError, "protected"):
            self.proposal(rules={"version": 1, "preserve": [{"track": "picture"}]})
        with self.assertRaisesRegex(ValueError, "Codex"):
            self.proposal(agent="dsh")
        with self.assertRaisesRegex(ValueError, "newer"):
            self.proposal(body={"version": "stale"})
        p = self.proposal(rules={"version": 1, "preserve": [{"track": "narration"}]})
        self.assertEqual(len(self.exercise(p)), 1)
        self.assertEqual(p.stats["decision"], "blocked")
        self.assertIsNone(p.comparison)
        self.assertFalse(any(e["kind"] == "proposal" for e in p.run.events))

    def test_never_reviews_stale_movie_even_with_restored_mtime(self):
        st = self.out.stat()
        self.out.write_bytes(self.original + b"tampered")
        os.utime(self.out, ns=(st.st_atime_ns, st.st_mtime_ns))
        p = self.proposal()
        with mock.patch.object(review_agent, "ask") as ask:
            p.worker.run()
        ask.assert_not_called()
        self.assertEqual(p.run.meta["status"], "failed")

    def test_low_resolution_export_is_not_a_review_base(self):
        draft = self.root / "low.mp4"
        render.render_timeline(self.tl, draft, draft=True, use_defaults=False)
        with self.assertRaisesRegex(ValueError, "full-quality"):
            proposals.Proposal(draft, {"version": review.record(draft)["mtime"]}, "Timing", "codex", None,
                               saved=True, visual=True)

    def test_only_selected_shot_or_title_can_change(self):
        tl = dict(self.tl, video=[{"source": str(self.src), "in": k, "out": k + 1, "mute": True} for k in range(3)])
        n = timeline.normalize(tl)
        frames = review_frames.pick(n)
        options = self_review.choices(n, frames)
        self.assertLessEqual(len(frames), 12)
        self.assertIn(12, frames)
        self.assertIn("swap", options["v1"]["moves"])
        self.assertNotIn("swap", self_review.choices(timeline.normalize(self.tl), frames)["v1"]["moves"])
        for move, key, values in [("frame", "v1", [.5, .5, 1, 1.15]), ("fit", "v1", []), ("pace", "v1", [1.2]),
                                  ("swap", "v1", []), ("time", "t1", [1, 2]), ("place", "t1", [.5, .15])]:
            changes, window = self_review.edit(decision(move, key, values), options, frames, tl, n)
            self.assertEqual(len(changes), 1)
            adjusted = timeline.normalize(proposals.revised(tl, changes))
            self.assertEqual(n["frames"], adjusted["frames"])
            self.assertEqual(n["video"][2], adjusted["video"][2])
            self.assertEqual(n["overlays"][0]["text"], adjusted["overlays"][0]["text"])
            self.assertLessEqual(window[1], n["frames"])
        for move, values in [("pace", [2]), ("frame", [0, 0, 1, 9]), ("frame", [False, 0, 1, 1]),
                             ("frame", [0, 0, 1, float("nan")]), ("swap", [0])]:
            with self.assertRaises(ValueError):
                self_review.edit(decision(move, "v1", values), options, frames, tl, n)
        self.assertNotIn("speed", tl["video"][0])

    def test_native_title_bounds_and_moving_mix(self):
        n = timeline.normalize(self.tl)
        title = {**n["overlays"][0], "text": "A LONGER NAME"}
        self.assertTrue(review_frames.title_fits(n, title, [.5, .5], None))
        self.assertFalse(review_frames.title_fits(n, title, [.15, .5], None))
        other = self.root / "alt.mp4"
        render.render_timeline(dict(self.tl, video=[dict(self.tl["video"][0], gain=-5)]), other, use_defaults=False)
        diff = revision.compare(self.out, other, picture_window=(0, 72))
        self.assertFalse(diff["picture_guard"]["mix_equal"])

    def test_preserves_reading_time_for_long_titles(self):
        for text in ["WALK BACK TO THE STATION", "回到我们第一次见面的车站"]:
            tl = dict(self.tl, overlays=[dict(self.tl["overlays"][0], text=text)])
            n = timeline.normalize(tl)
            frames = review_frames.pick(n)
            with self.assertRaisesRegex(ValueError, "outside"):
                self_review.edit(decision(values=[2.5, 3]), self_review.choices(n, frames), frames, tl, n)

    def test_moving_a_title_cannot_cite_the_clear_gap_between_placements(self):
        tl = dict(self.tl, overlays=[dict(self.tl["overlays"][0], start=0, end=1)])
        n = timeline.normalize(tl)
        with self.assertRaisesRegex(ValueError, "outside the title"):
            self_review.edit(decision(frame=36), self_review.choices(n, [0, 36]), [0, 36], tl, n)

    def test_swap_matches_unequal_shots_and_rejects_blur(self):
        src = str(self.src)
        parts = [{"source": src, "in": 0, "out": 1, "mute": True},
                 {"source": src, "in": 2, "out": 3.5, "mute": True}]
        tl = dict(self.tl, video=parts, overlays=[])
        n = timeline.normalize(tl)
        paths = [self.root / f"order-{i}.mp4" for i in range(3)]
        render.render_timeline(tl, paths[0], use_defaults=False)
        render.render_timeline(dict(tl, video=parts[::-1]), paths[1], use_defaults=False)
        blurred = [parts[1], dict(parts[0], filters="gblur=sigma=18")]
        render.render_timeline(dict(tl, video=blurred), paths[2], use_defaults=False)
        for i in (1, 2):
            score = review_frames.swapped_similarity([paths[0], paths[i]], n, 0, None)
            self.assertEqual(score >= self_review.MIN_SSIM, i == 1, score)
        self.assertIsNone(review_frames.swapped_similarity(paths[:2], dict(n, captions=True), 0, None))
        with_title = timeline.normalize(dict(tl, overlays=[dict(self.tl["overlays"][0], end=1)]))
        self.assertIsNone(review_frames.swapped_similarity(paths[:2], with_title, 0, None))

    def test_a_moved_title_does_not_hide_a_real_loss_of_detail(self):
        src = make_video(self.media_dir / "scene.mp4", duration=4, size="640x360", fps=24)
        paths = []
        for i, start in enumerate((.5, 2, 2)):
            shot = {"source": str(src), "in": 0, "out": 3}
            if i == 2:
                shot["filters"] = "gblur=sigma=18"
            tl = dict(size="640x360", fps=24, captions=False, loudness=False, video=[shot],
                      overlays=[dict(text="AFTER HOURS", position="center", size=.085,
                                     start=start, end=3, background="#161616")])
            paths.append(self.root / f"take-{i}.mp4")
            render.render_timeline(tl, paths[-1], use_defaults=False)
        for i in (1, 2):
            pair = paths[0], paths[i]
            score = review_frames.title_context(pair, [review.record(s) for s in pair], 0, None)
            self.assertEqual(score >= self_review.MIN_SSIM, i == 1)
            diff = revision.compare(*pair, picture_window=(0, 72))
            self.assertIn("detail_loss", {c["kind"] for c in diff["changes"]})
            self.assertTrue(self_review.protection(diff, {"clipped": []}))
            diff["picture_guard"]["title_context_min_ssim"] = score
            self.assertEqual(bool(self_review.protection(diff, {"clipped": []})), i == 2)

    def test_cli_keeps_an_editable_copy_and_refuses_overwrite(self):
        target = (self.root / "review.mp4").resolve()
        with mock.patch.object(review_agent, "ask", side_effect=[(decision(), {"seconds": 1}), (prefer(), {"seconds": 1})]), \
                mock.patch("secrets.choice", return_value="B"):
            result = self_review.review_copy(self.out, "Save reveal for the end", "codex", target)
        self.assertEqual(self.out.read_bytes(), self.original)
        self.assertEqual(Path(result["candidate"]), target)
        self.assertEqual((result["move"], result["at"], result["checked_at"]), ("time", .5, .5))
        self.assertEqual(render._movie_hash(target), review.record(target)["movie_hash"])
        self.assertEqual(review.record(target)["request"]["overlays"][0]["start"], 2)
        self.assertEqual(json.loads(target.with_suffix(".words.json").read_text())["output"], str(target))
        copied = shutil.copyfile(target, self.root / "copy of review.mp4")
        self.assertEqual(review.record(copied)["request"], review.record(target)["request"])
        with self.assertRaisesRegex(ValueError, "fresh"):
            self_review.review_copy(self.out, "Try again", "codex", target)
        target.unlink()
        with self.assertRaisesRegex(ValueError, "fresh"):
            self_review.review_copy(self.out, "Try again", "codex", target)

    def test_cancelled_run_never_enters_the_agent(self):
        p = self.proposal()
        review_agent.runs.cancel(p.run)
        with mock.patch.object(review_agent, "ask") as ask:
            p.worker.run()
        ask.assert_not_called()
        self.assertEqual(p.run.meta["status"], "cancelled")
        self.assertEqual(len([e for e in p.run.events if e["kind"] == "done"]), 1)

    def test_cancel_during_copy_rolls_back_files(self):
        cancel = threading.Event()
        out = self.root / "new.mp4"
        link = os.link

        def stop_after_one_file(source, dest):
            link(source, dest)
            cancel.set()

        with mock.patch.object(review_agent, "ask", side_effect=[(decision(), {"seconds": 1}), (prefer(), {"seconds": 1})]), \
                mock.patch("secrets.choice", return_value="B"), mock.patch.object(os, "link", stop_after_one_file):
            with self.assertRaises(self_review.media.CancelledError):
                self_review.review_copy(self.out, "Save the reveal", "codex", out, cancel=cancel)
        self.assertFalse(out.exists())
        self.assertFalse(render.record_path(out).exists())
        self.assertFalse(out.with_suffix(".words.json").exists())
        self.assertEqual(self.out.read_bytes(), self.original)
