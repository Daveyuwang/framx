"""Agent learning with isolated review histories. No model, network, or user media required."""
import json
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor

from framx import app, briefing, edit_log, habits, memory, render, review, runs
from framx.learning import learn_rules
from tests.helpers import IsolatedTestCase, make_index, make_video, sample_words


class TestLearning(IsolatedTestCase):
    def review(self, src, purpose="LinkedIn demo", op="drop", **extra):
        data = dict(source=f"/video/{src}.mov", output=f"/private/{src}.mp4", purpose=purpose,
                    before={"cuts": [[0, 30]]}, ops=[dict(op=op, s=0, text="Welcome")])
        return edit_log.log({**data, **extra})["id"]

    def test_logged_transcript_cuts_reach_the_agent(self):
        for i in range(2):
            src = make_video(self.root / f"talk{i}.mp4", fps=24 + i)
            make_index(src, sample_words())
            out = self.root / f"out{i}.mp4"
            render.render_timeline({"purpose": "LinkedIn demo", "captions": False, "video": [{"source": str(src), "in": .1, "out": 2.8}]}, out)
            shown = review.state(out)
            review.save(str(out), {"version": str(shown["version"]), "clips": [{"i": 0, "in": 1.5, "out": 2.8}],
                                   "settings": shown["settings"]}, threading.Lock())
        report = learn_rules("LinkedIn", save=True)
        self.assertTrue(report["saved"])
        self.assertEqual(report["rules"][0]["videos"], 2)
        self.assertIn("Hello world.", report["reviews"][0]["changes"][0])
        self.assertEqual(len(briefing.pending_feedback()[2]), 2)

    def test_scan_recovers_seen_reviews_and_retracts_withdrawn_evidence(self):
        self.review("a")
        a = self.review("a")
        self.assertFalse(learn_rules("LinkedIn", save=True)["saved"])
        b = self.review("b")
        briefing.mark_seen([a, b])
        preview = learn_rules("LinkedIn")
        self.assertEqual(preview["rules"][0]["reviews"], [a, b])
        self.assertFalse(memory.profile()["rules"])
        self.assertNotIn("/private", json.dumps(preview))
        self.assertEqual(briefing.pending_feedback()[2], ["e1"])
        self.assertTrue(learn_rules("LinkedIn", save=True)["saved"])
        self.assertIn(memory.OPENING_RULE, briefing.profile_text("LinkedIn"))
        self.assertNotIn(memory.OPENING_RULE, memory.confirmed_guidance("LinkedIn"))
        old = app.remembers()["profile"]["rules"][0]
        self.assertTrue(old["active"])
        self.assertFalse(old["stated"])
        self.assertEqual(old["videos"], 2)
        self.review("b", op="add")
        learned = learn_rules("LinkedIn", save=True)["rules"][0]
        self.assertEqual(learned["id"], old["id"])
        self.assertEqual(learned["status"], "tentative")
        self.assertNotIn(memory.OPENING_RULE, briefing.profile_text("LinkedIn"))
        with self.assertRaisesRegex(ValueError, "changed"):
            memory.change_rule(old["id"], old["version"], "confirm")
        self.review("a", op="add")
        preview = learn_rules("LinkedIn")
        self.assertEqual(preview["rules"][0]["status"], "withdrawn")
        self.assertEqual(len(memory.profile()["rules"]), 1)
        self.assertTrue(learn_rules("LinkedIn", save=True)["saved"])
        self.assertFalse(memory.profile()["rules"])
        self.assertFalse(learn_rules("LinkedIn", save=True)["saved"])

    def test_semantic_promotion_one_vote_per_source_and_strict_scope(self):
        purpose = "museum trailers"
        text = "Leave a beat after each reveal."
        a = self.review("a", purpose, ops=[], note="Let that reveal breathe")
        a2 = self.review("a", purpose, instruction="Stay on the subject longer", kind="chat_edit", outcome="applied")
        item = learn_rules(purpose, text, [a, a2, a], save=True)["rules"][0]
        self.assertEqual(item["status"], "tentative")
        self.assertEqual(item["reviews"], [a2])
        self.assertEqual(learn_rules(purpose)["tentative"][0]["id"], item["id"])
        b = self.review("b", purpose, outcome="accepted", instruction="Hold on the reaction")
        promoted = learn_rules(purpose, text.lower().rstrip("."), [b], save=True)["rules"][0]
        self.assertEqual(promoted["id"], item["id"])
        self.assertEqual(promoted["videos"], 2)
        self.assertIn(text, briefing.profile_text(purpose))
        self.assertNotIn(text, briefing.profile_text("school trailers"))
        self.assertNotIn(text, briefing.profile_text("TikTok"))
        self.assertFalse(memory.defaults(purpose))
        self.assertFalse(learn_rules(purpose, text, [b, a2], save=True)["saved"])
        self.assertEqual(len(memory.profile()["rules"]), 1)

    def test_invalid_evidence_has_no_side_effects(self):
        a = self.review("a")
        for other in ("e99", self.review("b", "TikTok"), self.review("c", kind="proposal_rejected"),
                      self.review("d", outcome="failed"), self.review("e", ops=[], instruction="a question"),
                      self.review("f", kind="chat_edit"), self.review("g", purpose=None)):
            with self.assertRaises(ValueError):
                learn_rules("LinkedIn", "Skip greetings", [a, other], save=True)
        for kwargs in ({"rule": "X"}, {"reviews": [a]}, {"rule": "  ", "reviews": [a]},
                       {"rule": "x" * 501, "reviews": [a]}):
            with self.assertRaises(ValueError):
                learn_rules("LinkedIn", save=True, **kwargs)
        with self.assertRaises(ValueError):
            learn_rules(" ", save=True)
        self.assertFalse(learn_rules("LinkedIn", save=True)["saved"])
        self.assertFalse(memory.profile()["rules"])

    def test_removed_edited_paused_and_confirmed_are_respected(self):
        ids = [self.review("a"), self.review("b")]
        def infer():
            return learn_rules("LinkedIn", "Keep audience reactions", ids, save=True)

        rid = infer()["rules"][0]["id"]
        def change(action, *args):
            memory.change_rule(rid, memory.memory_version(memory.profile()["rules"][0]), action, *args)

        change("pause")
        self.assertFalse(infer()["saved"])
        change("resume")
        change("confirm")
        self.assertFalse(infer()["saved"])
        change("edit", "Leave the room quiet", "LinkedIn")
        self.assertFalse(infer()["saved"])
        self.assertEqual(len(memory.profile()["rules"]), 1)
        memory.forget(rid)
        self.assertFalse(learn_rules("LinkedIn", "Leave the room quiet", ids, True)["saved"])
        self.assertNotIn("Leave the room quiet", json.dumps(memory.profile()))
        self.assertFalse(memory.profile()["rules"])
        memory.remember("Keep the intro", "LinkedIn", confirmed=True)
        self.assertFalse(learn_rules("LinkedIn", save=True)["saved"])

    def test_direct_chat_cannot_vote_for_its_own_cut(self):
        for name in ("a", "b"):
            self.review(name, kind="chat_edit", outcome="applied", instruction="Make a shorter trailer")
        report = learn_rules("LinkedIn", save=True)
        self.assertEqual(len(report["reviews"]), 2)
        self.assertFalse(report["saved"])
        self.assertFalse(habits.suggestions())

    def test_later_explicit_opening_takes_priority(self):
        self.review("a")
        self.review("b")
        learn_rules("LinkedIn", save=True)
        explicit = memory.remember("保留开场白", "LinkedIn", confirmed=True)
        self.assertEqual(learn_rules("LinkedIn", save=True)["rules"][0]["status"], "withdrawn")
        self.assertEqual(memory.profile()["rules"], [explicit])

    def test_general_pause_prevents_new_scoped_copy(self):
        ids = [self.review("a"), self.review("b")]
        item = memory.remember("Hold still.", confirmed=True)
        memory.change_rule(item["id"], memory.memory_version(item), "pause")
        self.assertFalse(learn_rules("LinkedIn", "hold still", ids, save=True)["saved"])
        self.assertEqual(len(memory.profile()["rules"]), 1)

    def test_dismissal_tracks_scope_across_purpose_labels(self):
        for purpose, alias in (("X post", "X video"), ("Company Talks", "company talk")):
            self.review("a", purpose)
            self.review("b", purpose)
            pick = next(s for s in habits.suggestions() if s["purpose"] == purpose)
            memory.dismiss(pick["key"])
            self.review("c", alias)
            self.assertFalse(learn_rules(alias, save=True)["saved"])
            self.assertFalse(habits.suggestions())

    def test_detector_respects_dismiss_restore_and_forget(self):
        self.review("a")
        self.review("b")
        key = habits.suggestions()[0]["key"]
        memory.dismiss(key)
        self.assertFalse(learn_rules("LinkedIn", save=True)["saved"])
        item = habits.suggestions(include_dismissed=True)[0]
        habits.decide_suggestion(key, item["version"], "restore")
        self.assertTrue(learn_rules("LinkedIn", save=True)["saved"])
        old = memory.profile()["rules"][0]
        memory.change_rule(old["id"], memory.memory_version(old), "forget")
        self.assertFalse(learn_rules("LinkedIn", save=True)["saved"])
        self.assertFalse(memory.profile()["rules"])

    def test_concurrent_updates_merge_under_one_id(self):
        ids = [self.review(str(i)) for i in range(8)]
        def submit(eid):
            return learn_rules("LinkedIn", "Keep the audience laughing.", [eid], True)["rules"][0]["id"]

        with ThreadPoolExecutor(max_workers=8) as pool:
            self.assertEqual(len(set(pool.map(submit, ids * 2))), 1)
        self.assertEqual(memory.profile()["rules"][0]["support"], ids)

    def test_cli_and_run_guidance(self):
        args = [sys.executable, "-m", "framx", "learn-rules", "--purpose", "LinkedIn"]
        self.review("a")
        self.review("b")
        self.assertFalse(json.loads(subprocess.check_output(args))["saved"])
        self.assertTrue(json.loads(subprocess.check_output([*args, "--save"]))["saved"])
        self.assertFalse(json.loads(subprocess.check_output([*args, "--save"]))["saved"])
        first = runs.first_prompt(dict(video="/tmp/a.mp4", output="/tmp/b.mp4", purpose="LinkedIn",
                                       size=None, length=None, want="A film"))
        self.assertIn("learn_rules", first)
        self.assertNotIn(memory.OPENING_RULE, first)
