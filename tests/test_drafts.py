"""Changes the user has not saved in Studio outlive the page, the app and an agent's new version."""
import shutil
import urllib.error
from pathlib import Path
from unittest import mock

from framx import app, render, review
from tests.helpers import SessionTestCase, make_index, make_video, sample_words


class TestDrafts(SessionTestCase):
    def setUp(self):
        super().setUp()
        self.shots = [str(make_video(self.media_dir / f"{name}.mp4", duration=3, size="320x180")) for name in "abc"]
        self.timeline = {"size": "320x180", "video": [{"source": s, "in": 0, "out": 2} for s in self.shots[:2]],
                         "overlays": [{"text": "Day one", "start": 0, "end": 2}]}
        self.trip = self.edit("Trip.mp4", timeline=self.timeline)[0]["output"]
        self.changes = {"clips": [{"i": 0, "set": {"out": 1.2}}, {"i": 1, "set": {}}], "overlays": [], "audio": []}

    def keep(self, state, changes, **save):
        return self.page(self.trip, "/draft", {"start": state["timeline_id"], "changes": changes, **save})

    def open(self, movie):
        self.app.clip_url(movie)
        return self.page(movie)

    def in_library(self):
        return next(row["draft"] for row in app.clips(with_checks=True) if row["output"] == self.trip)

    def test_unsaved_changes_open_with_their_version_until_they_are_saved(self):
        first = self.page(self.trip)
        self.assertIsNone(first["draft"])
        self.keep(first, self.changes)
        self.assertEqual(self.page(self.trip)["draft"]["changes"], self.changes)
        self.assertGreater(self.in_library(), 0)

        # An agent renders over the movie meanwhile. The changes wait on the version they were made to.
        render.render_timeline({**self.timeline, "overlays": [{"text": "Day 1", "start": 0, "end": 2}]}, self.trip)
        now = self.page(self.trip)
        self.assertIsNone(now["draft"])
        self.assertIsNone(self.in_library())
        self.assertEqual([(save["id"], "draft" in save) for save in now["history"]], [("v1", True)])
        self.keep(first, {**self.changes, "note": "Shorter"})  # the page was still open on the first version
        waiting = self.page(self.trip)["waiting"]
        self.assertEqual([waiting["on"], waiting["changes"]["note"], waiting["places"]["overlays"], waiting["gone"]["overlays"]], ["v1", "Shorter", [[0]], {}])
        back = self.page(self.trip, "/revert", {"id": "v1"})["state"]
        self.assertEqual(back["draft"]["changes"]["note"], "Shorter")
        self.assertNotIn("waiting", back)
        self.assertEqual([(save["id"], "draft" in save) for save in back["history"]], [("v2", False), ("v1", False)])

        saved = self.studio(self.trip, clips=[{"i": 0, "in": 0, "out": 1.2}, {"i": 1}],
                            overlays=[{"i": 0, "text": "Day one", "start": 0, "end": 2, "position": "top"}])["state"]
        self.assertIsNone(saved["draft"])
        self.assertFalse(any("draft" in save for save in saved["history"]))

    def test_a_page_can_take_its_own_along_when_another_tab_saved_since(self):
        first = self.page(self.trip)
        self.keep(first, self.changes)
        self.studio(self.trip, clips=[{"i": 0}, {"i": 1, "in": 0, "out": 1}])
        self.keep(first, self.changes)  # the save cleared them, and the page that still has them open stores them again
        self.assertNotIn("waiting", self.page(self.trip))  # to other pages this version is what the user decided on
        mine = self.page(self.trip, f"?start={first['timeline_id']}")["waiting"]
        self.assertEqual([mine["on"], mine["changes"]], ["v1", self.changes])

    def test_they_are_offered_on_what_agents_made_since_until_the_user_decides(self):
        rendered = lambda text, **by: render.render_timeline({**self.timeline, "overlays": [{"text": text, "start": 0, "end": 2}]}, self.trip, **by)
        on = lambda movie: self.page(movie).get("waiting", {}).get("on")
        self.keep(self.page(self.trip), {**self.changes, "clips": [{"set": {"i": None, "kind": "clip", "source": self.shots[2],
                                                                            "media_id": self.app.media_entry(self.shots[2])["media_id"]}}]})
        first = self.edit("First.mp4", video=self.trip, trim=[0, .5])[0]["output"]
        second = self.edit("Second.mp4", video=first, trim=[0, .5])[0]["output"]  # from a movie that does not have them either
        self.assertEqual([on(first), on(second)], ["Trip.mp4"] * 2)
        [added] = self.page(second)["waiting"]["changes"]["clips"]
        self.assertEqual(self.app.sources.lookup(added["set"]["media_id"])[0].name, "c.mp4")
        for text in ("Day 1", "Day 2"):
            rendered(text)
        self.assertEqual([on(self.trip), on(first)], ["v1", None])  # First.mp4 came from a file that is no more

        self.page(self.trip, "/draft", {"settle": True})
        now = self.page(self.trip)
        self.assertNotIn("waiting", now)
        self.assertEqual([(save["id"], "draft" in save) for save in now["history"]], [("v2", False), ("v1", True)])  # still kept there
        self.keep(now, self.changes)
        rendered("Day 3")
        self.assertEqual(on(self.trip), "v3")
        rendered("Day 4", by="user")
        self.assertIsNone(on(self.trip))

    def test_an_agent_is_told_about_them_before_it_builds_on_the_saved_movie(self):
        asks = lambda: ["Trip.mp4 in Studio, last edited" in text for text in (
            self.agent("prepare_edit", video=self.trip, pictures=False)[1],
            self.edit("Next.mp4", video=self.trip, trim=[0, 3], dry_run=True)[1],
            self.agent("deliver_versions", video=self.trip, directory=str(self.root / "All"), sizes=["1:1"], dry_run=True)[1])]
        self.assertEqual(asks(), [False] * 3)
        first = self.page(self.trip)
        self.keep(first, self.changes)
        self.assertEqual(asks(), [True] * 3)
        self.keep(first, None)
        self.assertEqual(asks(), [False] * 3)

    def test_an_agent_builds_on_them_without_a_save(self):
        now = self.page(self.trip)
        settings = {**{k: now["settings"][k] for k in ("fit", "focus", "captions", "length", "caption_style")}, "size": "source"}
        self.keep(now, self.changes, save={
            "clips": [{"i": 0, "in": 0, "out": 1.2}, {"i": 1}], "audio": [], "settings": settings, "fixes": [], "note": "",
            "overlays": [{"i": 0, "text": "Morning", "start": 0, "end": 2, "position": "center"}]})
        seen, text = self.agent("prepare_edit", video=self.trip, pictures=False)
        self.assertEqual(seen["unsaved"]["total_edits"], 2)
        self.assertRegex(text, r"(?s)unsaved changes to Trip\.mp4 .*\n2 changes\..*Morning.*call edit_video on this movie with unsaved=true\..*ask the user")

        credit = {"text": "By Lin", "position": "bottom-right", "end": 1}
        plain, text = self.edit("Plain.mp4", video=self.trip, add_text=credit)
        self.assertRegex(text, r"(?s)This edit leaves them out.*Morning.*unsaved=true")
        both, text = self.edit("Both.mp4", video=self.trip, add_text=credit, unsaved=True)
        self.assertIn("Includes the changes the user has not saved in Studio", text)
        self.assertEqual(both["total_edits"], 3)
        self.assertEqual([round(x["duration"], 2) for x in (plain, both)], [4, 3.2])
        self.assertEqual(["waiting" in self.page(self.root / name) for name in ("Plain.mp4", "Both.mp4")], [True, False])
        titles = lambda movie: [o["text"] for o in self.page(movie)["overlays"]]
        self.assertEqual([titles(self.root / name) for name in ("Plain.mp4", "Both.mp4")], [["Day one", "By Lin"], ["Morning", "By Lin"]])
        self.assertEqual(self.page(self.trip)["draft"]["changes"], self.changes)  # still there, in case the user goes on
        shorter = self.edit("Short.mp4", video=self.trip, trim=[.5, 0], unsaved=True, dry_run=True)[0]
        self.assertAlmostEqual(shorter["duration"], 2.7, 2)

        self.keep(now, None)
        for refused, why in (({"video": self.trip}, "no unsaved changes to Trip.mp4 to build on"),
                             ({"video": self.shots[0]}, "Give the saved movie as video"),
                             ({"video": self.trip, "selection": {"transcript": "a", "sentences": [1, 1]}}, "Sentence numbers.*use quotes")):
            with self.assertRaisesRegex(AssertionError, why):
                self.edit("No.mp4", **refused, unsaved=True)

    def test_an_agent_gets_an_unsaved_format_laid_out(self):
        now = self.page(self.trip)
        settings = {**{k: now["settings"][k] for k in ("focus", "captions", "length", "caption_style")}, "size": "180x320", "fit": None}
        self.keep(now, self.changes, save={"clips": [{"i": 0}, {"i": 1}], "audio": [], "settings": settings, "fixes": [], "note": "",
                                           "overlays": [{"i": 0, "text": "Day one", "start": 0, "end": 2, "position": "center"}]})
        with mock.patch("framx.follow.subjects", side_effect=AssertionError("reading a draft looks at no footage")):
            seen, text = self.agent("prepare_edit", video=self.trip, pictures=False)
        self.assertIn("size 320x180 → 180x320", text)
        self.assertEqual(seen["unsaved"]["total_edits"], 1)
        layout = lambda movie: {k: review.record(movie)["timeline"][k] for k in ("size", "video", "overlays")}
        mine, asked = (self.edit(name, video=self.trip, **options)[0]["output"] for name, options in (
            ("Mine.mp4", {"unsaved": True}), ("Asked.mp4", {"size": "180x320"})))
        self.assertEqual(layout(mine), layout(asked))

    def test_a_cut_on_an_unsaved_draft_leaves_the_line_the_user_rewrote(self):
        talk = make_video(self.media_dir / "talk.mp4", duration=6, size="320x180")
        make_index(talk, sample_words())
        line = {"start": 0, "end": 3, "text": "Hello world. Build fast."}
        self.trip = self.edit("Talk.mp4", video=str(talk), cuts=[[0, 3]], subtitles=[line], check="media")[0]["output"]
        now = self.page(self.trip)
        settings = {**{k: now["settings"][k] for k in ("fit", "focus", "captions", "length", "caption_style")}, "size": "source"}
        changed = {**line, "text": "Hello world. Build faster!"}
        self.keep(now, {"subtitles": [{"i": 0, "set": {"text": changed["text"]}}]}, save={
            "clips": [{"i": 0}], "audio": [], "overlays": [], "settings": settings, "note": "", "subtitles": [changed]})
        for use, text in ((False, "Hello fast."), (True, changed["text"])):
            result = self.edit(f"Cut-{use}.mp4", video=self.trip, remove=[[.64, 2.04]], unsaved=use, check="media")[0]
            self.assertEqual(review.record(result["output"])["request"]["subtitles"][0]["text"], text)
            self.assertEqual(self.page(result["output"])["subtitles"][0].get("typed", False), use)

    def test_words_corrected_there_reach_the_captions_an_agent_exports(self):
        talk = make_video(self.media_dir / "talk.mp4", duration=6, size="320x180")
        make_index(talk, sample_words())
        self.trip = self.edit("Talk.mp4", video=str(talk), cuts=[[0, 3]], captions=True)[0]["output"]
        now = self.page(self.trip)
        word = now["clips"][0]["words"][0]
        settings = {**{k: now["settings"][k] for k in ("fit", "focus", "captions", "length", "caption_style")}, "size": "source"}
        self.keep(now, {"clips": [{"i": 0, "set": {}}], "overlays": [], "audio": []}, save={
            "clips": [{"i": 0}], "audio": [], "overlays": [], "settings": settings, "note": "",
            "fixes": [{"source": str(talk), "k": word["k"], "text": "Howdy"}]})
        self.assertIn("1 corrected word in the transcript.", self.agent("prepare_edit", video=self.trip, pictures=False)[1])
        said = lambda name, **options: self.edit(name, video=self.trip, trim=[0, .2], **options)[0]["output"]
        captions = lambda movie: " ".join(cue[2] for cue in self.page(movie)["cues"])
        self.assertNotIn("Howdy", captions(said("Plain.mp4")))
        self.assertIn("Howdy", captions(said("Both.mp4", unsaved=True)))

        # The recording is transcribed again while the page is open, with one more word at the start.
        first, last = now["clips"][0]["words"][1:3]
        make_index(talk, [{"w": "So", "s": 0, "e": .1, "on": 0, "off": .1, "p": .9, "cut_after": .1, "cut_db": -60}, *sample_words()])
        saved = self.page(self.trip, "/save", {"version": now["version"], "settings": settings, "audio": [], "overlays": [], "note": "",
                                               "clips": [{"i": 0, "first": first["k"], "last": last["k"], "on": [first["s"], last["s"]]}],
                                               "fixes": [{"source": str(talk), "k": last["k"], "on": last["s"], "text": "Folks"}]})
        clip = saved["state"]["clips"][0]
        self.assertEqual([w["w"] for w in clip["words"] if clip["first"] <= w["k"] <= clip["last"]], [first["w"], "Folks"])

    def test_a_renamed_movie_takes_them_along_and_a_copy_does_not(self):
        self.keep(self.page(self.trip), self.changes)
        renamed = Path(self.trip).rename(self.root / "Final.mp4")
        self.assertEqual(self.open(renamed)["draft"]["changes"], self.changes)
        self.assertIsNone(self.open(shutil.copy2(renamed, self.root / "Copy.mp4"))["draft"])

    def test_a_movie_that_takes_the_name_of_another_keeps_its_own_changes_and_versions(self):
        """Those of an earlier cut stay before them."""
        def renamed_to_trip(name, text, **how):
            made = self.edit(name, **how)[0]["output"]
            self.studio(made, overlays=[{"i": 0, "text": text, "start": 0, "end": 1, "position": "top"}])
            self.page(made, "/draft", {"start": self.page(made)["timeline_id"], "changes": {**self.changes, "note": text}})
            now = self.open(Path(made).replace(self.trip))
            self.assertEqual(now["draft"]["changes"]["note"], text)
            return [(save["id"], save["by"]) for save in now["history"]]

        self.keep(self.page(self.trip), self.changes)
        other = {"size": "320x180", "video": [{"source": self.shots[2], "in": 0, "out": 2}], "overlays": [{"text": "Sea", "start": 0, "end": 1}]}
        self.assertEqual(renamed_to_trip("Other.mp4", "The sea", timeline=other), [("v1", "agent")])
        self.assertIn('text Sea → "The sea"', self.agent("prepare_edit", video=self.trip, pictures=False)[1])
        self.assertEqual(renamed_to_trip("Newer.mp4", "At sea", video=self.trip, trim=[0, .5]), [("v3", "agent"), ("v2", "user"), ("v1", "agent")])

        newest = self.edit("Newest.mp4", video=self.trip, trim=[0, .1])[0]["output"]
        self.assertEqual(self.open(Path(newest).replace(self.trip))["waiting"]["changes"]["note"], "At sea")

    def test_undoing_the_changes_drops_them_and_an_unknown_version_is_refused(self):
        first = self.page(self.trip)
        self.keep(first, self.changes)
        self.keep(first, None)
        self.assertIsNone(self.page(self.trip)["draft"])
        with self.assertRaises(urllib.error.HTTPError):
            self.keep({"timeline_id": "../../renders/x"}, self.changes)
        self.assertEqual(list(self.root.rglob("x.json")), [])

    def test_added_files_play_again_after_the_app_restarts(self):
        first = self.page(self.trip)
        added = self.app.media_entry(self.shots[2])
        row = lambda handle: {"set": {"i": None, "kind": "clip", "source": self.shots[2], "media_id": handle}}
        for handle, plays in ((added["media_id"], True), (first["clips"][0]["media_id"], False)):  # a handle for that file, or for another
            self.keep(first, {**self.changes, "clips": [row(handle)]})
            restarted = app.App()
            [kept] = restarted.edit_state(first["id"])["draft"]["changes"]["clips"]
            self.assertEqual("media_id" in kept["set"], plays)
            if plays:
                self.assertEqual(str(restarted.sources.lookup(kept["set"]["media_id"])[0]), str(self.root.resolve() / "media" / "c.mp4"))
