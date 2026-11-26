"""Tests for review round-trips, preference storage/formatting, and rule promotion."""
import json
import threading
import unittest

from vidx import app, edit, feedback, proposals, render, review
from tests.helpers import IsolatedTestCase, make_index, make_video, sample_words


class TestReviewAndFeedback(IsolatedTestCase):

    def test_review_save_preserves_text_overlay_position(self):
        """Regression test for review.py:175 silently dropping edited text overlay position."""
        src = make_video(self.media_dir / "talk.mp4", duration=3.0, size="640x360", fps=30)
        make_index(src, sample_words())
        out = self.root / "clip.mp4"
        render.render_timeline({
            "size": "640x360",
            "fps": 30,
            "captions": True,
            "purpose": "LinkedIn reel",
            "video": [{"source": str(src), "in": 0.13, "out": 1.27}],
            "overlays": [{"text": "Key point", "start": 0.1, "end": 1.0, "position": "top"}],
        }, out)

        st = review.state(str(out))
        self.assertEqual(st["overlays"][0]["position"], "top")
        body = {
            "clips": [{"i": 0, "first": st["clips"][0]["first"], "last": st["clips"][0]["last"]}],
            "overlays": [{"i": 0, "text": "Key point", "start": 0.1, "end": 1.0, "position": "bottom"}],
            "settings": {"size": "source", "fit": "crop", "focus": [0.5, 0.5], "captions": True, "length": None},
        }
        res = review.save(str(out), body, threading.Lock())
        self.assertEqual(res["state"]["overlays"][0]["position"], "bottom")
        self.assertEqual(review.record(str(out))["timeline"]["overlays"][0]["position"], "bottom")

    def test_review_save_preserves_per_clip_focus_on_unrelated_edit(self):
        """Regression test for review.py:82+145 wiping clip-level focus overrides on unrelated save."""
        src = make_video(self.media_dir / "wide.mp4", duration=3.0, size="640x360", fps=30)
        make_index(src, sample_words())
        out = self.root / "mixed-focus.mp4"
        render.render_timeline({
            "size": "360x640",
            "fps": 30,
            "captions": True,
            "purpose": "TikTok clip",
            "video": [
                {"source": str(src), "in": 0.13, "out": 1.27, "focus": [0.2, 0.5]},
                {"source": str(src), "in": 1.53, "out": 2.75, "focus": "follow"},
            ],
        }, out)

        st = review.state(str(out))
        # Simulate the app saving an unrelated edit (toggling captions off) without touching focus/follow.
        body = {
            "clips": [
                {"i": 0, "first": st["clips"][0]["first"], "last": st["clips"][0]["last"]},
                {"i": 1, "first": st["clips"][1]["first"], "last": st["clips"][1]["last"]},
            ],
            "settings": {
                "size": st["settings"]["size"],
                "fit": st["settings"]["fit"],
                "focus": st["settings"]["focus"],
                "captions": False,
                "length": None,
            },
        }
        review.save(str(out), body, threading.Lock())
        saved_tl = review.record(str(out))["timeline"]
        self.assertEqual(saved_tl["video"][0]["focus"], [0.2, 0.5])
        self.assertEqual(saved_tl["video"][1]["focus"], "follow")

    def test_feedback_blur_formatting_and_proposals(self):
        """Regression test for feedback.py:69 formatting fit='blur' as 'crop'."""
        self.assertNotEqual(feedback.show("fit", "blur"), "crop")
        self.assertIn("blur", feedback.show("fit", "blur").lower())
        props = feedback.proposals(
            None,
            [{"op": "set", "field": "fit", "from": "crop", "to": "blur"}],
            "LinkedIn reel",
            [],
            "",
        )
        self.assertEqual(len(props), 1)
        self.assertNotIn("crop", props[0]["label"].lower())

    def test_remembers_formats_all_typed_defaults_and_stated_length(self):
        """Regression test for remembers() handling blur, caption_style, audio defaults, and stated length."""
        purpose = "LinkedIn reel for managers"
        feedback.keep([
            {"kind": "defaults", "field": "fit", "value": "blur", "purpose": purpose},
            {"kind": "defaults", "field": "caption_style", "value": {"size": 0.065, "background": "#000000AA"}, "purpose": purpose},
            {"kind": "defaults", "field": "music", "value": 15, "purpose": purpose},
            {"kind": "defaults", "field": "reframe", "value": "follow", "purpose": purpose},
            {"kind": "defaults", "field": "duck", "value": True, "purpose": purpose},
            {"kind": "defaults", "field": "music_fade", "value": 2.0, "purpose": purpose},
            {"kind": "defaults", "field": "length", "value": 52.0, "purpose": purpose},
        ])
        feedback.answer(purpose, None, "Keep concrete stories", seconds=30)

        data = app.remembers()
        # Server should supply already-formatted default display rows so UI never duplicates logic.
        self.assertIn("defaults", data)
        by_field = {row["field"]: row for row in data["defaults"]}
        self.assertIn("blur", by_field["fit"]["text"].lower())
        self.assertNotIn("crop", by_field["fit"]["text"].lower())
        self.assertNotIn("object", by_field["caption_style"]["text"].lower())
        self.assertIn("box", by_field["caption_style"]["text"].lower())
        self.assertIn("15 dB", by_field["music"]["text"])
        self.assertIn("follow", by_field["reframe"]["text"].lower())
        self.assertIn("30 s", by_field["length"]["text"])

    def test_rule_promotion_requires_two_different_videos(self):
        e1 = feedback.log({"output": "/tmp/a.mp4", "source": "/tmp/talk1.mp4", "purpose": "YouTube recap",
                           "before": {}, "after": {}, "ops": [], "cost": {"total": 5}, "note": "", "proposals": []})
        e2 = feedback.log({"output": "/tmp/b.mp4", "source": "/tmp/talk2.mp4", "purpose": "YouTube recap",
                           "before": {}, "after": {}, "ops": [], "cost": {"total": 2}, "note": "", "proposals": []})
        r1 = feedback.remember("End on the main conclusion", purpose="YouTube recap", review=e1["id"])
        active, tentative = feedback.rules_for("YouTube highlights")
        self.assertEqual(active, [])
        self.assertEqual([r["id"] for r in tentative], [r1["id"]])

        r2 = feedback.remember("End on the main conclusion", purpose="YouTube recap", review=e2["id"], replaces=[r1["id"]])
        active, tentative = feedback.rules_for("YouTube highlights")
        self.assertEqual([r["id"] for r in active], [r2["id"]])
        self.assertEqual(tentative, [])


class TestDraftProposal(IsolatedTestCase):
    def test_proposal_keeps_movie_words_and_review_private_until_acceptance(self):
        src = make_video(self.media_dir / "talk.mp4").resolve()
        make_index(src, sample_words())
        out = (self.root / "clip.mp4").resolve()
        video = [{"source": str(src), "in": 0.1, "out": 1.3}, {"source": str(src), "in": 1.5, "out": 2.8}]
        render.render_timeline({"video": video, "captions": True}, out)
        original = out.read_bytes()
        body = {"version": str(review.record(out)["mtime"]), "clips": [{"i": 1}, {"i": 0}],
                "settings": {"captions": True}, "note": "Keep this opening.",
                "fixes": [{"source": str(src), "k": 0, "text": "HELLO"}]}

        def draft():
            p = proposals.Proposal(str(out), body, "Shorten the ending", "codex", None)
            self.addCleanup(p.close)
            return p

        stale = draft()
        accepted = draft()
        for p in (accepted, stale):
            self.assertEqual(p.timeline["video"], list(reversed(video)))
            with self.assertRaisesRegex(ValueError, "editable timeline"):
                p.finish("Unable to propose a change.")
            p.finish(json.dumps({"changes": {"video": [video[1], {**video[0], "out": 1.2}]}, "at": 2}))
            p.run.set(status="done")
        self.assertEqual([row["output"] for row in app.clips()], [str(out)])
        self.assertEqual(out.read_bytes(), original)
        self.assertEqual(edit.Index(src).fixes(), {})
        self.assertEqual(feedback.edits(out), [])

        preview = accepted.movie.read_bytes()
        result = accepted.accept()
        self.assertEqual(accepted.accept(), result)
        self.assertEqual(out.read_bytes(), preview)
        with self.assertRaisesRegex(ValueError, "newer render"):
            stale.accept()
        self.assertEqual(out.read_bytes(), preview)
        saved = review.record(out)
        self.assertEqual(len(saved["history"]), 1)
        self.assertEqual(saved["request"]["video"][0], video[1])
        self.assertTrue(any("HELLO" in cue[2] for cue in saved["cues"]))
        self.assertEqual(len(edit.Index(src).fixes()), 1)
        entries = feedback.edits(out)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["note"], body["note"])
        self.assertEqual(entries[0]["after"]["cuts"], [[c["in"], c["out"]] for c in reversed(video)])


if __name__ == "__main__":
    unittest.main()
