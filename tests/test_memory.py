"""Independent sources, user consent and stale Memory views."""
from concurrent.futures import ThreadPoolExecutor
import json
from threading import Barrier

from framx import app, feedback as fb, review
from tests.helpers import IsolatedTestCase, SessionTestCase, make_video


class TestRepeatedChoices(SessionTestCase):
    """The user makes the same change in two videos. The third should not need it."""

    def test_the_third_video_starts_from_what_the_user_changed_in_two(self):
        a, b, c = (str(make_video(self.media_dir / f"{name}.mp4", duration=2, size="320x180")) for name in "abc")
        line = [{"start": 0, "end": 1.5, "text": "Good morning"}]
        first, second = (self.edit(f"{name}.mp4", video=v, subtitles=line)[0]["output"] for name, v in (("One", a), ("Two", b)))
        # The words get larger in both, by nearly the same amount. They sit where each picture leaves room.
        self.studio(first, settings={"caption_style": {"size": 1.4, "position": .7}})
        self.assertNotIn("have now been changed", self.agent("feedback", video=first)[1])
        self.assertNotIn("repeated", self.agent("prepare_edit", video=c, pictures=False)[0]["preferences"])
        self.studio(second, settings={"caption_style": {"size": 1.45, "position": .5}})

        found = {"chosen_in": {"caption_style.size": "2 of 2 videos"}, "settings": {"caption_style": {"size": 1.45}}}
        told = self.agent("feedback", video=second)[1]
        self.assertIn("Two or more videos have now been changed to this. Please ask once", told)
        self.assertIn(json.dumps(found), told)
        self.assertNotIn("learn_rules", told)  # it needs a purpose, and these videos have none
        opened, text = self.agent("prepare_edit", video=c, pictures=False)
        self.assertEqual(opened["preferences"], {"defaults": {}, "confirmed": [], "repeated": [found]})
        self.assertIn('"repeated"', text)
        self.assertIn(json.dumps(found), self.agent("profile")[1])

        # The user says yes.
        self.agent("remember", settings=found["settings"], confirmed=True)
        third = self.edit("Three.mp4", video=c, subtitles=line)[0]["output"]
        self.assertEqual(review.record(third)["timeline"]["caption_style"], {"size": 1.45})
        self.assertEqual(self.agent("prepare_edit", video=a, pictures=False)[0]["preferences"],
                         {"defaults": {"caption_style": {"size": 1.45}}, "confirmed": []})

    def test_the_same_request_in_two_chats_is_worth_asking_about(self):
        clips = [str(make_video(self.media_dir / f"{name}.mp4", duration=2, size="320x180")) for name in "abc"]
        line = [{"start": 0, "end": 1.5, "text": "Good morning"}]
        one, two = (self.edit(f"{name}.mp4", video=v, subtitles=line)[0]["output"] for name, v in zip(("One", "Two"), clips))
        # “Make the subtitles bigger.” The agent also makes a square version of each, which says nothing about taste.
        first, text = self.edit("One big.mp4", video=one, caption_style={"size": 1.3})
        self.assertNotIn("repeated", first)
        self.edit("Two square.mp4", video=two, size="180x180", fit="blur")
        self.edit("One square.mp4", video=first["output"], size="180x180", fit="blur")
        self.assertEqual(fb.repeated(), [])
        self.assertNotIn("repeated", self.edit("Two plan.mp4", video=two, caption_style={"size": 1.35}, dry_run=True)[0])
        again, text = self.edit("Two big.mp4", video=two, caption_style={"size": 1.35})
        found = {"chosen_in": {"caption_style.size": "2 of 2 videos"}, "settings": {"caption_style": {"size": 1.35}}}
        self.assertEqual(again["repeated"], [found])
        self.assertIn("Another video was changed to this after its first version too. If the user asked for it here, ask once", text)
        self.assertIn(json.dumps(found), text)
        self.assertEqual(self.agent("prepare_edit", video=clips[2], pictures=False)[0]["preferences"]["repeated"], [found])
        # They are not reviews by the user, and Memory says where they come from.
        self.assertIn("no new reviews", self.agent("feedback")[1])
        [shown] = app.remembers()["suggestions"]
        self.assertEqual((shown["label"], shown["evidence"]), ("Caption look: large (1.35x)",
                         "Chosen after the first version in 2 of 2 videos where this setting changed"))
        self.assertEqual([app.remembers()["evidence"][e]["name"] for e in shown["reviews"]], ["One big.mp4", "Two big.mp4"])

    def test_titles_start_with_the_look_the_user_gave_them_twice(self):
        clips = [str(make_video(self.media_dir / f"{name}.mp4", duration=2, size="320x180")) for name in "abc"]
        words = [{"text": "Sunday"}, {"text": "Lisbon", "position": "top-left"}]
        one, two = (self.edit(f"{name}.mp4", video=v, add_text=words)[0]["output"] for name, v in zip(("One", "Two"), clips))
        # A larger yellow title, once in Studio and once in chat. Only the one in chat loses its box.
        shown = {"start": 0, "end": 2, "color": "#ffd60a"}
        self.studio(one, overlays=[{"i": 0, "text": "Sunday", "position": [.5, .4], "size": .12, **shown},
                                   {"i": 1, "text": "Lisbon", "position": "top-left", "size": .05, **shown}])
        look = {"color": "#FFD60A", "background": "none"}
        plan = self.agent("prepare_edit", video=two, pictures=False)[0]
        request = {**plan["timeline"], "overlays": [{**plan["timeline"]["overlays"][0], "size": .125, **look},
                                                    {**plan["timeline"]["overlays"][1], **look}]}
        again, text = self.edit("Two again.mp4", base=two, version=plan["version"], timeline=request)
        found = {"chosen_in": {f"title_style.{k}": "2 of 2 videos" for k in ("size", "color")},
                 "settings": {"title_style": {"size": .125, "color": "#FFD60A"}}}
        self.assertEqual(again["repeated"], [found])
        self.assertIn(json.dumps(found), text)
        self.assertIn('\n- /overlays/0 "Sunday" position center → [0.5, 0.4], size 0.08 → 0.12, color #FFFFFF → #ffd60a\n',
                      self.agent("feedback", video=one)[1])

        kept = {"size": .125, **look}
        self.agent("remember", settings={"title_style": kept}, confirmed=True)
        self.assertIn("titles: 12.5% of the short edge, yellow, no box for every clip", self.agent("profile")[1])
        self.assertEqual(next(x["text"] for x in app.remembers()["defaults"]), "Title look: 12.5% of the short edge, yellow, no box")
        self.assertEqual(review.state(one)["title_style"], {**kept, "background": None})  # for a title added in Studio
        # New titles take it, in the short form and in a whole timeline. A label keeps its size, and a style given wins.
        styled = {"text": "Monday", "size": .06}
        three = self.edit("Three.mp4", video=clips[2], add_text=[*words, styled])[0]["output"]
        four = self.edit("Four.mp4", timeline={"video": [{"source": clips[2], "in": 0, "out": 2}],
                                               "overlays": [{**o, "start": 0, "end": 2} for o in [*words, styled]]})[0]
        for movie, label in (three, .07), (four["output"], .06):
            self.assertEqual([(o["size"], o["color"], o["background"]) for o in review.record(movie)["timeline"]["overlays"]],
                             [(.125, "#FFD60A", None), (label, "#FFD60A", None), (.06, "#FFFFFF", None)])
        self.assertEqual(four["applied"], {"title_style": kept})

    def test_a_choice_the_user_declines_stays_away(self):
        def look(source, size):
            fb.log(dict(output=f"/clips/{source}.mp4", source=f"/library/{source}.mp4", before={}, cost={"total": 1},
                        ops=[dict(op="set", field="caption_style", **{"from": None, "to": {"size": size}})]))
        look("a", 1.4)
        look("b", 1.4)
        self.assertEqual(fb.repeated()[0]["settings"], {"caption_style": {"size": 1.4}})
        [row] = json.loads(self.agent("app", page="memory/suggestions", action="inspect")[1])["items"]
        self.agent("app", page="memory/suggestions", action="dismiss", item=row["key"], version=row["version"])
        self.assertEqual(fb.repeated(), [])
        look("c", 1.45)  # about the same size again
        self.assertEqual(fb.repeated(), [])
        look("d", 1.8)
        look("e", 1.8)
        look("f", 1.8)
        look("g", 1.8)
        self.assertEqual(fb.repeated()[0]["settings"], {"caption_style": {"size": 1.8}})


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

    def test_videos_with_no_purpose_suggest_choices_for_every_clip(self):
        def saved(source, *ops, purpose=None, **before):
            fb.log(dict(output=f"/clips/{source}.mp4", source=f"/library/{source}.mp4", purpose=purpose, before=before,
                        seconds={"before": 50, "after": 20}, cost={"total": 1},
                        ops=[dict(op="set", field=f, **{"from": was, "to": now}) for f, was, now in ops]))
        for source, level in ("a", 24), ("b", 22):
            saved(source, ("music", 18, level), ("size", "1920x1080", "1080x1920"), ("fit", "crop", "blur"),
                  ("caption_style", {"background": "#000000AA"}, {"highlight": False}), caption_style={"background": "#000000AA"})
        found = {tuple(s["choice"][:2]) for s in fb.suggestions()}
        # The shape and the length depend on where a clip goes, so they need a purpose. No default draws a box.
        self.assertEqual(found, {("music", 22), ("fit", "blur"), ("caption_style.highlight", False)})
        self.assertEqual({s["group"] for s in fb.suggestions()}, {"every clip"})
        every = {"music": 22, "fit": "blur", "caption_style": {"highlight": False}}
        self.assertEqual(fb.repeated("TikTok post"), [{"chosen_in": dict.fromkeys(
            ("music", "fit", "caption_style.highlight"), "2 of 2 videos"), "settings": every}])
        # What the user chose or kept for LinkedIn comes before what they chose elsewhere.
        for source in "xy":
            saved(source, ("fit", "crop", "pad"), purpose="LinkedIn demo")
        fb.set_defaults("LinkedIn", {"music": 15})
        self.assertEqual([(x.get("purpose"), x["settings"]) for x in fb.repeated("LinkedIn reel")],
                         [("LinkedIn demo", {"fit": "pad"}), (None, {"caption_style": {"highlight": False}})])

        fb.set_defaults(None, {"caption_style": {"background": "#000000AA", "size": 1.2}})
        box = next(s for s in fb.suggestions() if s["choice"][0] == "caption_style.background")
        self.assertEqual((box["item"]["value"], box["label"]), ({"size": 1.2}, "Caption look: large (1.2x)"))
        self.assertIn("Replaces large (1.2x), on a box", box["evidence"])
        self.assertEqual(fb.repeated()[0]["settings"]["caption_style"], {"size": 1.2, "highlight": False})
        for wrong, why in ({"font": "Impact"}, r"title_style \({size, color, background, bold}\)"), ({"size": 9}, "0.01 to 0.4"):
            with self.assertRaisesRegex(ValueError, why):
                fb.set_defaults(None, {"title_style": wrong})
        # Music the user adds plays at framx's own level, which is no choice of theirs.
        for source in "cd":
            saved(source, ("music", None, 18), purpose="TikTok post")
        self.assertEqual([s for s in fb.suggestions() if s["purpose"] == "TikTok post" and s["kind"] == "default"], [])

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
