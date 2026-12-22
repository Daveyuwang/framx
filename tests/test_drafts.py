"""Changes the user has not saved in Studio outlive the page, the app and an agent's new version."""
import shutil
import urllib.error
from pathlib import Path

from framx import app, render
from tests.helpers import SessionTestCase, make_video


class TestDrafts(SessionTestCase):
    def setUp(self):
        super().setUp()
        self.shots = [str(make_video(self.media_dir / f"{name}.mp4", duration=3, size="320x180")) for name in "abc"]
        self.timeline = {"size": "320x180", "video": [{"source": s, "in": 0, "out": 2} for s in self.shots[:2]],
                         "overlays": [{"text": "Day one", "start": 0, "end": 2}]}
        self.trip = self.edit("Trip.mp4", timeline=self.timeline)[0]["output"]
        self.changes = {"clips": [{"i": 0, "set": {"out": 1.2}}, {"i": 1, "set": {}}], "overlays": [], "audio": []}

    def keep(self, state, changes):
        return self.page(self.trip, "/draft", {"start": state["timeline_id"], "changes": changes})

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
        back = self.page(self.trip, "/revert", {"id": "v1"})["state"]
        self.assertEqual(back["draft"]["changes"]["note"], "Shorter")
        self.assertEqual([(save["id"], "draft" in save) for save in back["history"]], [("v2", False), ("v1", False)])

        saved = self.studio(self.trip, clips=[{"i": 0, "in": 0, "out": 1.2}, {"i": 1}],
                            overlays=[{"i": 0, "text": "Day one", "start": 0, "end": 2, "position": "top"}])["state"]
        self.assertIsNone(saved["draft"])
        self.assertFalse(any("draft" in save for save in saved["history"]))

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

    def test_a_renamed_movie_takes_them_along_and_a_copy_does_not(self):
        self.keep(self.page(self.trip), self.changes)
        renamed = Path(self.trip).rename(self.root / "Final.mp4")
        self.assertEqual(self.open(renamed)["draft"]["changes"], self.changes)
        self.assertIsNone(self.open(shutil.copy2(renamed, self.root / "Copy.mp4"))["draft"])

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
