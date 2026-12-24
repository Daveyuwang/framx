"""A finished movie comes back as footage, or with sound and subtitles from another tool. The reply names the edit behind it."""
import subprocess

from framx import headless, media
from tests.helpers import SessionTestCase, make_video


class TestOrigin(SessionTestCase):
    def setUp(self):
        super().setUp()
        self.a, self.b = (str(make_video(self.media_dir / f"{name}.mp4", duration=3, size="320x180")) for name in "ab")
        self.trip = self.edit("Trip.mp4", timeline={
            "size": "320x180", "video": [{"source": self.a, "in": 0, "out": 2}, {"source": self.b, "in": 1, "out": 3}],
            "overlays": [{"text": "Day one", "start": 0, "end": 2}]})[0]["output"]

    def copy(self, name, *args):
        """What an agent does with ffmpeg when only the sound or the subtitles change."""
        out = str(self.root / name)
        subprocess.run([media.ffmpeg(), "-v", "error", "-i", self.trip, *args, out], check=True)
        return out

    def test_a_timeline_that_plays_a_saved_edit_as_footage_says_how_to_keep_it_editable(self):
        plan = lambda **edit: self.edit("Next.mp4", dry_run=True, **edit)[1]
        note = ("Trip.mp4 is a saved edit, used here as one flat picture with 2 shots and 1 title in it. "
                "To keep those editable, pass it as video")
        flat = {"size": "320x180", "video": [{"source": self.trip, "in": 2, "out": 4}, {"source": self.trip, "in": 0, "out": 1}]}
        self.assertEqual(plan(timeline=flat).count(note + " with cuts, overlays or add_text, or as base with replace or timeline."), 1)
        self.assertIn(note + " without flatten.", plan(video=self.trip, flatten=True))
        self.assertNotIn("saved edit, used", plan(video=self.trip, cuts=[[2, 4]]))
        self.assertNotIn("saved edit", plan(timeline={"size": "320x180", "video": [{"source": self.a, "in": 0, "out": 2}]}))

    def test_a_copy_with_other_sound_or_subtitles_leads_back_to_its_edit(self):
        srt = self.root / "de.srt"
        srt.write_text("1\n00:00:00,500 --> 00:00:01,500\nHallo\n")
        louder = self.copy("Louder.mp4", "-c:v", "copy", "-af", "volume=0.5", "-c:a", "aac")
        tracks = self.copy("Tracks.mp4", "-i", str(srt), "-map", "0", "-map", "1", "-c", "copy", "-c:s", "mov_text")
        for name, path, changed in (("Louder.mp4", louder, "sound"), ("Tracks.mp4", tracks, "subtitle tracks")):
            note = (f"{name} is the saved edit {self.trip} with other {changed}. The file is one flat picture with 2 shots and 1 title in it. "
                    f"To change those, pass {self.trip} as video, then change the {changed} again.")
            self.assertIn(note, self.agent("prepare_edit", video=path, mode="shots", pictures=False)[1])
            self.assertIn(note, self.edit("Next.mp4", video=path, cuts=[[0, 2]], dry_run=True)[1])
            self.assertIn(note, self.agent("deliver_versions", video=path, directory=str(self.root / name[:-4]), sizes=["1:1"], dry_run=True)[1])
            with self.assertRaisesRegex(ValueError, f"original editable timeline. {name} is the saved edit {self.trip}"):
                headless.edit_video(self.root / "Next.mp4", video=path, replace_text=["Day one", "Day 1"], dry_run=True)
        graded = self.copy("Graded.mp4", "-vf", "eq=brightness=0.1", "-c:a", "copy")
        self.assertNotIn("saved edit", self.agent("prepare_edit", video=graded, mode="shots", pictures=False)[1])

    def test_the_video_that_subtitle_tracks_were_added_to_is_not_the_edit(self):
        srt = self.root / "en.srt"
        srt.write_text("1\n00:00:00,500 --> 00:00:01,500\nHello\n")
        self.edit("With tracks.mp4", video=self.a, subtitle_tracks=[{"source": str(srt), "language": "en"}])
        self.assertNotIn("saved edit", self.edit("Next.mp4", video=self.a, cuts=[[0, 2]], dry_run=True)[1])
