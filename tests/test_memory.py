"""Independent sources, user consent and stale Memory views."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from threading import Barrier

from PIL import Image

from framx import app, briefing, edit_log, habits, memory, review
from tests.helpers import IsolatedTestCase, SessionTestCase, make_index, make_video, sample_words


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
        self.assertEqual(habits.repeated(), [])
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
        self.assertEqual((shown["label"], len(shown["reviews"]), shown["videos"], shown["after_first"]),
                         ("caption look large (1.35x)", 2, 2, True))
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
        self.assertEqual(next(x["text"] for x in app.remembers()["defaults"]), "title look 12.5% of the short edge, yellow, no box")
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
            edit_log.log(dict(output=f"/clips/{source}.mp4", source=f"/library/{source}.mp4", before={}, cost={"total": 1},
                              ops=[dict(op="set", field="caption_style", **{"from": None, "to": {"size": size}})]))
        look("a", 1.4)
        look("b", 1.4)
        self.assertEqual(habits.repeated()[0]["settings"], {"caption_style": {"size": 1.4}})
        [row] = json.loads(self.agent("app", page="memory/suggestions", action="inspect")[1])["items"]
        self.agent("app", page="memory/suggestions", action="dismiss", item=row["key"], version=row["version"])
        self.assertEqual(habits.repeated(), [])
        look("c", 1.45)  # about the same size again
        self.assertEqual(habits.repeated(), [])
        look("d", 1.8)
        look("e", 1.8)
        look("f", 1.8)
        look("g", 1.8)
        self.assertEqual(habits.repeated()[0]["settings"], {"caption_style": {"size": 1.8}})

    def test_a_setting_the_user_forgets_is_not_suggested_again(self):
        def save(source, fade):
            edit_log.log(dict(output=f"/clips/{source}.mp4", source=f"/library/{source}.mp4", purpose="LinkedIn demo",
                              before={"fade_out": 0}, seconds={"before": 50, "after": 30}, cost={"total": 1},
                              ops=[dict(op="set", field="fade_out", **{"from": 0, "to": fade})]))

        def offers():
            return {s["kind"]: s.get("seconds") or s["item"]["value"] for s in habits.suggestions()}
        for source in "ab":
            save(source, 1)
        self.assertEqual(offers(), {"default": 1, "length": 30})
        memory.set_defaults("LinkedIn demo", {"fade_out": 1})
        memory.answer("LinkedIn demo", None, seconds=30)
        self.assertEqual(offers(), {})
        ids = {d["field"]: d["id"] for d in memory.profile()["defaults"]}
        self.agent("forget", item=ids["fade_out"])
        memory.forget_defaults([ids["length"]])  # as Studio does
        self.assertEqual(offers(), {})
        self.assertNotIn("repeated", self.agent("profile", purpose="LinkedIn demo")[1])
        for source in "cde":  # another value is another question
            save(source, 3)
        self.assertEqual(offers(), {"default": 3})

    def test_only_what_the_user_chose_in_two_videos_is_a_habit(self):
        def versions(name, first, *changes):
            made = [self.edit(f"{name} 1.mp4", timeline={"size": "160x90", "video": first})[0]]
            for k, change in enumerate(changes, 2):
                made.append(self.edit(f"{name} {k}.mp4", video=made[-1]["output"], version=made[-1]["version"], **change)[0])
            return [r["repeated"] for r in made if "repeated" in r]
        photos = []
        for k in range(2):
            photos.append(str(self.media_dir / f"{k}.png"))
            Image.new("RGB", (160, 90), (90 * k, 60, 120)).save(photos[-1])
        clips = [str(make_video(self.media_dir / f"{name}.mp4", duration=1, size="160x90")) for name in "ab"]
        # Two versions of one slideshow are one video, and so are those of a montage that starts with another shot now.
        # The order of its shots also says nothing about how the user likes them framed.
        shots = [{"source": v, "in": 0, "out": .5, "fit": fit} for v, fit in zip(clips, ("crop", "blur"))]
        slides = [{"image": v, "duration": .5, "fit": fit} for v, fit in zip(photos, ("crop", "blur"))]
        swap = {"order": [1, 0]}
        self.assertEqual(versions("Slides", slides, {"loudness": -16}, swap, {"loudness": -15.5}), [])
        self.assertEqual(versions("Montage", shots, {"replace": {"/fade_in": .2}}, swap, {"replace": {"/fade_in": .3}}), [])
        # A fade tried in two videos and taken back is no choice.
        fade, none = ({"replace": {"/fade_out": v}} for v in (.3, 0))
        self.assertEqual([versions(name, [shot], fade, none) for name, shot in zip(("Third", "Fourth"), shots)], [[], []])
        # Without sound the captions go too, which nobody asked for. The fade is chosen in both.
        for v in clips:
            make_index(Path(v), sample_words())
        fifth, sixth = (versions(name, [{"source": v, "in": 0, "out": 1}], {"mute": True}, fade)
                        for name, v in zip(("Fifth", "Sixth"), clips))
        self.assertEqual(fifth, [])
        self.assertEqual(sixth, [[{"chosen_in": {"fade_out": "2 of 2 videos"}, "settings": {"fade_out": .3}}]])
        self.assertEqual([s["label"] for s in habits.suggestions()], ["fade out over 0.3 s"])


class TestMemory(IsolatedTestCase):
    def vote(self, source, value="blur", *, to=30, purpose="LinkedIn demo", **extra):
        return edit_log.log(dict(output=f"/clips/{source}.mp4", source=f"/library/{source}.mp4", purpose=purpose,
                                 before={"fit": "crop", "cuts": [[0, 50]]}, seconds={"before": 50, "after": to},
                                 ops=[dict(op="set", field="fit", to=value), dict(op="drop", s=0)],
                                 cost={"total": 1}, **extra))

    def test_one_vote_per_source_with_conflicts_and_reversals(self):
        for _ in range(6):
            self.vote("a", to=12)
        self.assertEqual(habits.suggestions(), [])
        self.vote("b", to=32)
        choices = {s["kind"]: s for s in habits.suggestions()}
        self.assertEqual(choices["length"]["seconds"], 22)
        self.assertEqual(choices["default"]["reviews"], ["e6", "e7"])
        self.vote("a", "pad", to=54)
        self.assertEqual([s["kind"] for s in habits.suggestions()], ["rule"])
        self.vote("c", "pad", to=54)
        pick = next(s for s in habits.suggestions() if s["kind"] == "default")
        self.assertEqual(pick["item"]["value"], "pad")
        self.assertEqual((len(pick["reviews"]), pick["videos"], pick["after_first"]), (2, 3, False))
        self.vote("d", "blur", to=54)
        self.assertFalse(any(s["kind"] == "default" for s in habits.suggestions()))

    def test_rejections_and_foreign_purposes_cannot_vote(self):
        self.vote("a")
        self.vote("b", kind="proposal_rejected")
        self.vote("c", purpose="TikTok")
        self.assertEqual(habits.suggestions(), [])
        self.assertFalse(memory.active({"confirmed": False, "support": ["e1", "e399"]}, edit_log.edit_sources()))

    def test_videos_with_no_purpose_suggest_choices_for_every_clip(self):
        def saved(source, *ops, purpose=None, **before):
            edit_log.log(dict(output=f"/clips/{source}.mp4", source=f"/library/{source}.mp4", purpose=purpose, before=before,
                              seconds={"before": 50, "after": 20}, cost={"total": 1},
                              ops=[dict(op="set", field=f, **{"from": was, "to": now}) for f, was, now in ops]))
        for source, level in ("a", 24), ("b", 22):
            saved(source, ("music", 18, level), ("size", "1920x1080", "1080x1920"), ("fit", "crop", "blur"),
                  ("caption_style", {"background": "#000000AA"}, {"highlight": False}), caption_style={"background": "#000000AA"})
        found = {tuple(s["choice"][:2]) for s in habits.suggestions()}
        # The shape and the length depend on where a clip goes, so they need a purpose. No default draws a box.
        self.assertEqual(found, {("music", 22), ("fit", "blur"), ("caption_style.highlight", False)})
        self.assertEqual({s["group"] for s in habits.suggestions()}, {None})
        every = {"music": 22, "fit": "blur", "caption_style": {"highlight": False}}
        self.assertEqual(habits.repeated("TikTok post"), [{"chosen_in": dict.fromkeys(
            ("music", "fit", "caption_style.highlight"), "2 of 2 videos"), "settings": every}])
        # What the user chose or kept for LinkedIn comes before what they chose elsewhere.
        for source in "xy":
            saved(source, ("fit", "crop", "pad"), purpose="LinkedIn demo")
        memory.set_defaults("LinkedIn", {"music": 15})
        self.assertEqual([(x.get("purpose"), x["settings"]) for x in habits.repeated("LinkedIn reel")],
                         [("LinkedIn demo", {"fit": "pad"}), (None, {"caption_style": {"highlight": False}})])

        memory.set_defaults(None, {"caption_style": {"background": "#000000AA", "size": 1.2}})
        box = next(s for s in habits.suggestions() if s["choice"][0] == "caption_style.background")
        self.assertEqual((box["item"]["value"], box["replaces"]), ({"size": 1.2}, {"background": "#000000AA", "size": 1.2}))
        self.assertEqual(habits.repeated()[0]["settings"]["caption_style"], {"size": 1.2, "highlight": False})
        for wrong, why in ({"font": "Impact"}, r"title_style \({size, color, background, bold}\)"), ({"size": 9}, "0.01 to 0.4"):
            with self.assertRaisesRegex(ValueError, why):
                memory.set_defaults(None, {"title_style": wrong})
        # Music the user adds plays at framx's own level, which is no choice of theirs.
        for source in "cd":
            saved(source, ("music", None, 18), purpose="TikTok post")
        self.assertEqual([s for s in habits.suggestions() if s["purpose"] == "TikTok post" and s["kind"] == "default"], [])

    def test_suggestion_revalidated_and_dismissal_is_reversible(self):
        self.vote("a")
        self.vote("b")
        def pick():
            return next(s for s in habits.suggestions(include_dismissed=True) if s["kind"] == "default")

        old = pick()
        habits.decide_suggestion(old["key"], old["version"], "dismiss")
        self.assertTrue(pick()["dismissed"])
        self.assertNotIn(old["key"], [s["key"] for s in habits.suggestions()])
        habits.decide_suggestion(old["key"], pick()["version"], "restore")
        self.vote("c")
        with self.assertRaisesRegex(ValueError, "changed"):
            habits.decide_suggestion(old["key"], old["version"], "keep")
        current = pick()
        self.assertFalse(memory.defaults("LinkedIn"))
        habits.decide_suggestion(current["key"], current["version"], "keep")
        self.assertEqual(memory.defaults("LinkedIn")["fit"], "blur")
        self.assertFalse(memory.defaults("TikTok"))
        self.assertEqual(memory.profile()["defaults"][0]["support"], ["e1", "e2", "e3"])
        with self.assertRaises(ValueError):
            habits.decide_suggestion(current["key"], current["version"], "keep")

    def test_concurrent_keep_writes_one_default(self):
        self.vote("a")
        self.vote("b")
        choice = next(s for s in habits.suggestions() if s["kind"] == "default")
        ready = Barrier(8, timeout=10)

        def submit(_):
            ready.wait()
            try:
                habits.decide_suggestion(choice["key"], choice["version"], "keep")
                return True
            except ValueError as err:
                self.assertIn("changed", str(err))
                return False

        with ThreadPoolExecutor(max_workers=8) as pool:
            self.assertEqual(sum(pool.map(submit, range(8))), 1)
        self.assertEqual(len(memory.profile()["defaults"]), 1)

    def test_rule_pause_edit_and_replay_across_surfaces(self):
        self.vote("a")
        self.vote("b")
        sug = next(s for s in habits.suggestions() if s["kind"] == "rule")
        habits.decide_suggestion(sug["key"], sug["version"], "keep")

        def current():
            return app.remembers()["profile"]["rules"][0]
        rule = current()
        self.assertEqual(rule["videos"], 2)
        rid, text = rule["id"], rule["text"]
        self.assertIn(text, memory.confirmed_guidance("LinkedIn"))
        memory.change_rule(rid, rule["version"], "pause")
        self.assertFalse(current()["active"])
        self.assertEqual(memory.rules_for("LinkedIn"), ([], []))
        self.assertNotIn(text, memory.confirmed_guidance("LinkedIn"))
        self.assertNotIn(text, briefing.profile_text("LinkedIn"))
        with self.assertRaisesRegex(ValueError, "changed"):
            memory.change_rule(rid, rule["version"], "forget")
        with self.assertRaisesRegex(ValueError, "paused"):
            memory.remember(text, "LinkedIn", confirmed=True)
        memory.change_rule(rid, current()["version"], "edit", "Keep the opening question", "TikTok")
        self.assertTrue(current()["paused"])
        self.assertEqual(current()["videos"], 0)
        memory.change_rule(rid, current()["version"], "resume")
        self.assertIn("opening question", memory.confirmed_guidance("TikTok launch"))
        self.assertNotIn("opening question", briefing.profile_text("LinkedIn"))
        memory.change_rule(rid, current()["version"], "forget")
        self.assertFalse(memory.profile()["rules"])

    def test_inferred_rules_cannot_borrow_another_platforms_evidence(self):
        a = self.vote("a")
        b = self.vote("b", purpose="TikTok")
        rule = memory.remember("Skip introductions", review=a["id"])
        self.assertEqual(rule["purpose"], a["purpose"])
        with self.assertRaisesRegex(ValueError, "same purpose"):
            memory.remember("Skip introductions", a["purpose"], b["id"])
        with self.assertRaisesRegex(ValueError, "different purposes"):
            memory.remember("Skip introductions", b["purpose"], b["id"], [rule["id"]])
        self.assertEqual(memory.rules_for("TikTok"), ([], []))
        self.assertEqual(memory.rules_for("LinkedIn")[0], [])

    def test_brief_prioritizes_specific_rules_and_never_includes_paused_rules(self):
        memory.remember("Keep the intro", "LinkedIn", confirmed=True)
        for i in range(14):
            memory.remember(f"General rule {i}", confirmed=True)
        brief = memory.brief_rules("LinkedIn demo")
        self.assertEqual(len(brief), 12)
        self.assertIn("Keep the intro", brief)
        self.assertNotIn("Keep the intro", memory.brief_rules("TikTok"))
        self.assertNotIn("Keep the intro", memory.brief_rules(None))

    def test_grouped_removal_is_atomic(self):
        def add(length):
            memory.keep([dict(kind="defaults", field="length", value=length, purpose="LinkedIn")])
        add(20)
        old = memory.display_defaults()[0]
        add(25)
        with self.assertRaises(ValueError):
            memory.forget_defaults(old["ids"])
        self.assertEqual(len(memory.profile()["defaults"]), 2)
        memory.forget_defaults(memory.display_defaults()[0]["ids"])
        self.assertEqual(memory.profile()["defaults"], [])
