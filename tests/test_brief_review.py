import contextlib
import io
import json
import sys
import threading
import unittest.mock as mock

from framx import proposals, render, review, review_agent, review_preview, self_review, media
from tests.helpers import IsolatedTestCase, make_video


def ballot(choice="B", frame=48, risk=False):
    return dict(choice=choice, frame=frame, risk=risk, reason="At this moment the subject has the frame.")


class OriginalBrief(IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.source = make_video(self.media_dir / "secret.mp4", duration=5, fps=24).resolve()
        self.out = self.root / "export.mp4"
        self.tl = dict(fps=24, size="640x360", loudness=False, captions=False,
                       video=[{"source": str(self.source), "in": 0, "out": 4, "mute": True}],
                       overlays=[dict(text="Cloud", start=0, end=4, size=.09)])
        render.render_timeline(self.tl, self.out, use_defaults=False)
        self.original = self.out.read_bytes()
        self.goal = "An atmospheric opener"
        self.version = review.record(self.out)["mtime"]
        self.enterContext(mock.patch.object(review_preview, "order", lambda count: list(range(count))))

    def proposal(self, goal=None, **kw):
        p = proposals.Proposal(self.out, {"version": self.version}, goal or self.goal, "codex", kw.pop("model", None),
                               saved=True, visual=True, original_brief=True, **kw)
        self.addCleanup(p.close)
        return p

    def run_once(self, p, response=None, *, seconds=2):
        def ask(meta, prompt, schema, sheet, cancel, timeout):
            self.assertEqual(timeout, 30)
            self.assertIn(p.request_text, prompt)
            self.assertNotIn(str(self.root), prompt)
            self.assertNotIn("Cloud", prompt)
            self.assertNotIn("secret", prompt)
            self.assertLess(len(sheet), 350000)
            return response or ballot(), dict(seconds=seconds, usage={"input_tokens": 6318})
        with mock.patch.object(review_agent, "ask", side_effect=ask) as request:
            p.worker.run()
        self.assertEqual(self.out.read_bytes(), self.original)
        self.assertLessEqual(request.call_count, 1)
        return request.call_count

    def test_clear_blind_win_needs_just_one_turn_before_full_verification(self):
        p = self.proposal()
        self.assertEqual(self.run_once(p), 1)
        self.assertEqual(p.stats.get("decision"), "proposed", p.run.events[-1])
        self.assertTrue(p.comparison["picture_guard"]["mix_equal"])
        self.assertTrue(p.comparison["picture_guard"]["clock_equal"])
        self.assertEqual(p.comparison["self_review"]["mode"], "brief")
        self.assertEqual(p.comparison["self_review"]["checked_at"], 2.)
        self.assertTrue(p.movie.exists())
        self.assertEqual(len(p.stats["turns"]), 1)
        self.assertFalse(p.stats["cached"])
        q = self.proposal()
        self.assertEqual(self.run_once(q), 0)
        self.assertTrue(q.stats["cached"])
        self.assertEqual(q.movie.read_bytes(), p.movie.read_bytes())
        self.assertEqual(self.run_once(self.proposal("A new opening"), ballot("tie")), 1)
        self.assertEqual(self.run_once(self.proposal(model="other-model"), ballot("tie")), 1)

    def test_every_title_review_checks_the_background_even_without_a_loss_flag(self):
        p = self.proposal()
        with mock.patch.object(self_review.revision, "native_similarity", return_value=[.989] * 96) as compare:
            self.assertEqual(self.run_once(p), 1)
        self.assertEqual(p.stats["decision"], "blocked")
        self.assertIsNone(p.comparison)
        self.assertEqual(len(compare.call_args.kwargs["masks"]), 2)
        self.assertIn("around the title", p.run.events[-1]["text"])

    def test_never_render_on_tie_original_risk_unchanged_evidence_or_invalid_vote(self):
        for i, answer in enumerate([ballot("A"), ballot("tie"), ballot("unsure"), ballot(risk=True),
                                    ballot(frame=14), ballot(frame=True), ballot(risk=0), ballot("C")]):
            with self.subTest(answer=answer):
                p = self.proposal(self.goal + ' ' + str(i))
                with mock.patch.object(p, "stage", side_effect=AssertionError("unexpected export")) as stage:
                    self.assertEqual(self.run_once(p, answer), 1)
                stage.assert_not_called()
                self.assertIsNone(p.comparison)
                self.assertFalse(p.movie.exists())
                self.assertEqual(p.run.meta["status"], "done" if i < 5 else "failed", p.run.events[-1])

    def test_cache_expires_and_never_replaces_file_validation(self):
        p = self.proposal()
        self.assertEqual(self.run_once(p, ballot("tie")), 1)
        q = self.proposal()
        self.assertEqual(self.run_once(q), 0)
        self.assertEqual(q.stats["decision"], "declined")
        with mock.patch.object(review_preview, "_votes", review_preview._votes.copy()), \
                mock.patch.object(review_preview, "time") as clock:
            clock.monotonic.return_value = 10**12
            self.assertEqual(self.run_once(self.proposal(), ballot("tie")), 1)
        stale = self.proposal()
        self.source.touch()
        self.assertEqual(self.run_once(stale), 0)
        self.assertEqual(stale.run.meta["status"], "failed")

    def test_randomized_column_map_does_not_favor_a_letter(self):
        with mock.patch.object(review_preview, "order", return_value=[1, 0]):
            p = self.proposal()
            self.assertEqual(self.run_once(p), 1)
            self.assertEqual(p.stats["decision"], "declined")
            self.assertIsNone(p.comparison)

    def test_named_title_requires_verified_local_choice_and_stays_editable(self):
        p = self.proposal("A quiet opener called Cloud")
        def choice(meta, prompt, schema, image, cancel, timeout):
            self.assertNotIn("values", schema["properties"])
            return ballot("B", frame=12), dict(seconds=1)
        # The cited frame must come from the actual sample clock.
        from framx import review_intent, timeline
        n = timeline.normalize(self.tl)
        option, = review_intent.options(n, review_intent.read(p.request_text))
        frame = review_preview.sample_frames(n, option)[0]
        with mock.patch.object(review_agent, "ask", side_effect=choice):
            p.worker.run()
        self.assertEqual(frame, 12)
        self.assertEqual(p.stats["decision"], "proposed", p.run.events[-1])
        self.assertEqual(set(p.changes), {"overlays"})
        self.assertEqual(p.changes["overlays"][0]["text"], "Cloud")
        self.assertEqual(p.comparison["self_review"]["move"], "title")
        self.assertGreaterEqual(p.comparison["picture_guard"]["title_context_min_ssim"], .99)
        self.assertEqual(self.out.read_bytes(), self.original)

    def test_locked_request_never_copies_or_sends_footage(self):
        p = self.proposal("Leave it unchanged")
        with mock.patch.object(p, "prepare_base") as prepare:
            self.assertEqual(self.run_once(p), 0)
            prepare.assert_not_called()
        self.assertEqual(p.stats["decision"], "kept")
        self.assertEqual(p.stats["previews"], 0)

    def test_no_second_attempt_when_clock_or_export_cannot_be_trusted(self):
        p = self.proposal()
        self.assertEqual(self.run_once(p, seconds=31), 1)
        self.assertIsNone(p.comparison)
        self.assertFalse(p.movie.exists())
        q = self.proposal()
        with mock.patch.object(review_preview, "matches", return_value=False):
            self.assertEqual(self.run_once(q), 1)
        self.assertIsNone(q.comparison)
        self.assertEqual(q.stats["decision"], "blocked")

    def test_mid_vote_source_replacement_cannot_be_offered_or_cached(self):
        p = self.proposal()
        def replace(*args, **kwargs):
            self.source.touch()
            return ballot(), {"seconds": 1}
        with mock.patch.object(review_agent, "ask", replace):
            p.worker.run()
        self.assertEqual(p.run.meta["status"], "failed")
        self.assertIsNone(p.comparison)
        self.assertFalse(p.movie.exists())

    def test_cli_passes_the_original_brief_without_a_second_direction(self):
        from framx import cli
        out = self.root / "separate.mp4"
        args = ["framx", "self-review", str(self.out), "--agent", "codex", "--brief", self.goal, "--out", str(out), "--json"]
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), mock.patch.object(sys, "argv", args), \
                mock.patch.object(review_agent, "ask", return_value=(ballot(), dict(seconds=1))) as ask:
            cli.main()
        self.assertEqual(ask.call_count, 1)
        self.assertIn(self.goal, ask.call_args.args[1])
        self.assertEqual(json.loads(buf.getvalue())["decision"], "proposed")
        self.assertTrue(out.exists())
        self.assertEqual(self.original, self.out.read_bytes())
        with mock.patch.object(sys, "argv", [*args, "--goal", "two directions"]), \
                contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            cli.main()

    def test_standalone_copy_respects_cancellation(self):
        cancel = threading.Event()
        cancel.set()
        target = self.root / "new.mp4"
        with mock.patch.object(review_agent, "ask") as ask, self.assertRaises(media.CancelledError) as exc:
            self_review.review_copy(self.out, self.goal, "codex", target, cancel=cancel, original_brief=True)
        self.assertIn("cancel", str(exc.exception))
        self.assertFalse(target.exists())
        ask.assert_not_called()
