"""Independent sources, user consent and stale Memory views."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from framx import app, feedback as fb
from tests.helpers import IsolatedTestCase


class TestMemory(IsolatedTestCase):
    def vote(self, source, value="blur", *, to=30, purpose="LinkedIn demo", **extra):
        return fb.log(dict(output=f"/clips/{source}.mp4", source=f"/library/{source}.mp4", purpose=purpose,
                           before={"fit": "crop", "cuts": [[0, 50]]}, seconds={"before": 50, "after": to},
                           ops=[dict(op="set", field="fit", to=value), dict(op="drop", s=0)],
                           cost={"total": 1}, **extra))

    def test_one_vote_per_source_with_conflicts_and_reversals(self):
        for _ in range(6):
            self.vote("a", to=12)
        self.assertEqual(fb.suggestions(), [])
        self.vote("b", to=32)
        choices = {s["kind"]: s for s in fb.suggestions()}
        self.assertEqual(choices["length"]["seconds"], 22)
        self.assertEqual(choices["default"]["reviews"], ["e6", "e7"])
        self.vote("a", "pad", to=54)
        self.assertEqual([s["kind"] for s in fb.suggestions()], ["rule"])
        self.vote("c", "pad", to=54)
        pick = next(s for s in fb.suggestions() if s["kind"] == "default")
        self.assertEqual(pick["item"]["value"], "pad")
        self.assertIn("2 of 3", pick["evidence"])
        self.vote("d", "blur", to=54)
        self.assertFalse(any(s["kind"] == "default" for s in fb.suggestions()))

    def test_rejections_and_foreign_purposes_cannot_vote(self):
        self.vote("a")
        self.vote("b", kind="proposal_rejected")
        self.vote("c", purpose="TikTok")
        self.assertEqual(fb.suggestions(), [])
        self.assertFalse(fb.active({"confirmed": False, "support": ["e1", "e399"]}, fb.edit_sources()))

    def test_suggestion_revalidated_and_dismissal_is_reversible(self):
        self.vote("a")
        self.vote("b")
        def pick():
            return next(s for s in fb.suggestions(include_dismissed=True) if s["kind"] == "default")

        old = pick()
        fb.decide_suggestion(old["key"], old["version"], "dismiss")
        self.assertTrue(pick()["dismissed"])
        self.assertNotIn(old["key"], [s["key"] for s in fb.suggestions()])
        fb.decide_suggestion(old["key"], pick()["version"], "restore")
        self.vote("c")
        with self.assertRaisesRegex(ValueError, "changed"):
            fb.decide_suggestion(old["key"], old["version"], "keep")
        current = pick()
        self.assertFalse(fb.defaults("LinkedIn"))
        fb.decide_suggestion(current["key"], current["version"], "keep")
        self.assertEqual(fb.defaults("LinkedIn")["fit"], "blur")
        self.assertFalse(fb.defaults("TikTok"))
        self.assertEqual(fb.profile()["defaults"][0]["support"], ["e1", "e2", "e3"])
        with self.assertRaises(ValueError):
            fb.decide_suggestion(current["key"], current["version"], "keep")

    def test_concurrent_keep_writes_one_default(self):
        self.vote("a")
        self.vote("b")
        choice = next(s for s in fb.suggestions() if s["kind"] == "default")
        ready = Barrier(8, timeout=10)

        def submit(_):
            ready.wait()
            try:
                fb.decide_suggestion(choice["key"], choice["version"], "keep")
                return True
            except ValueError as err:
                self.assertIn("changed", str(err))
                return False

        with ThreadPoolExecutor(max_workers=8) as pool:
            self.assertEqual(sum(pool.map(submit, range(8))), 1)
        self.assertEqual(len(fb.profile()["defaults"]), 1)

    def test_rule_pause_edit_and_replay_across_surfaces(self):
        self.vote("a")
        self.vote("b")
        sug = next(s for s in fb.suggestions() if s["kind"] == "rule")
        fb.decide_suggestion(sug["key"], sug["version"], "keep")

        def current():
            return app.remembers()["profile"]["rules"][0]
        rule = current()
        self.assertEqual(rule["videos"], 2)
        rid, text = rule["id"], rule["text"]
        self.assertIn(text, fb.confirmed_guidance("LinkedIn"))
        fb.change_rule(rid, rule["version"], "pause")
        self.assertFalse(current()["active"])
        self.assertEqual(fb.rules_for("LinkedIn"), ([], []))
        self.assertNotIn(text, fb.confirmed_guidance("LinkedIn"))
        self.assertNotIn(text, fb.profile_text("LinkedIn"))
        with self.assertRaisesRegex(ValueError, "changed"):
            fb.change_rule(rid, rule["version"], "forget")
        with self.assertRaisesRegex(ValueError, "paused"):
            fb.remember(text, "LinkedIn", confirmed=True)
        fb.change_rule(rid, current()["version"], "edit", "Keep the opening question", "TikTok")
        self.assertTrue(current()["paused"])
        self.assertEqual(current()["videos"], 0)
        fb.change_rule(rid, current()["version"], "resume")
        self.assertIn("opening question", fb.confirmed_guidance("TikTok launch"))
        self.assertNotIn("opening question", fb.profile_text("LinkedIn"))
        fb.change_rule(rid, current()["version"], "forget")
        self.assertFalse(fb.profile()["rules"])

    def test_inferred_rules_cannot_borrow_another_platforms_evidence(self):
        a = self.vote("a")
        b = self.vote("b", purpose="TikTok")
        rule = fb.remember("Skip introductions", review=a["id"])
        self.assertEqual(rule["purpose"], a["purpose"])
        with self.assertRaisesRegex(ValueError, "same purpose"):
            fb.remember("Skip introductions", a["purpose"], b["id"])
        with self.assertRaisesRegex(ValueError, "different purposes"):
            fb.remember("Skip introductions", b["purpose"], b["id"], [rule["id"]])
        self.assertEqual(fb.rules_for("TikTok"), ([], []))
        self.assertEqual(fb.rules_for("LinkedIn")[0], [])

    def test_brief_prioritizes_specific_rules_and_never_includes_paused_rules(self):
        fb.remember("Keep the intro", "LinkedIn", confirmed=True)
        for i in range(14):
            fb.remember(f"General rule {i}", confirmed=True)
        brief = fb.brief_rules("LinkedIn demo")
        self.assertEqual(len(brief), 12)
        self.assertIn("Keep the intro", brief)
        self.assertNotIn("Keep the intro", fb.brief_rules("TikTok"))
        self.assertNotIn("Keep the intro", fb.brief_rules(None))

    def test_grouped_removal_is_atomic(self):
        def add(length):
            fb.keep([dict(kind="defaults", field="length", value=length, purpose="LinkedIn")])
        add(20)
        old = fb.display_defaults()[0]
        add(25)
        with self.assertRaises(ValueError):
            fb.forget_defaults(old["ids"])
        self.assertEqual(len(fb.profile()["defaults"]), 2)
        fb.forget_defaults(fb.display_defaults()[0]["ids"])
        self.assertEqual(fb.profile()["defaults"], [])
