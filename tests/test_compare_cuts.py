"""After a cut in the middle, the comparison says what went, and whether the rest is as it was."""
import subprocess

from framx import media
from tests.helpers import SessionTestCase, make_music


class TestCompareCuts(SessionTestCase):
    def setUp(self):
        super().setUp()
        self.talk = self.recording("talk", "30000/1001")
        self.shots = [{"source": str(self.talk), "in": a, "out": b} for a, b in ((0, 5), (6, 12.03), (13, 17))]
        self.cut = {"size": "320x180", "captions": False, "video": self.shots}
        self.movie = self.root / "v1.mp4"

    def recording(self, name, rate):
        """No two moments of it look or sound alike."""
        path = self.media_dir / f"{name}.mp4"
        subprocess.run([media.ffmpeg(), "-v", "error", "-f", "lavfi", "-i", f"testsrc2=s=320x180:r={rate}:d=20,boxblur=2", "-f", "lavfi", "-i",
                        "aevalsrc='0.3*sin(2*PI*(150+20*t)*t)*(0.6+0.4*sin(9*t))':s=44100:d=20", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                        "-c:a", "aac", str(path)], check=True)
        return path

    def revise(self, first, second):
        """Deliver a cut and a revision of it. Returns what the agent reads about the difference."""
        self.edit(self.movie, timeline=first, check="media")
        version = self.agent("prepare_edit", video=str(self.movie))[0]["version"]
        return self.edit("v2.mp4", base=str(self.movie), version=version, timeline=second, check="media")[0]["comparison"]

    def spans(self, comparison):
        return [(c["track"], c["kind"], *(c[k] and [round(s, 1) for s in c[k]] for k in ("before_s", "after_s"))) for c in comparison["changes"]]

    def test_a_sentence_cut_from_the_middle_is_the_only_change(self):
        self.edit(self.movie, timeline=self.cut, check="media")
        said = self.edit("v2.mp4", video=str(self.movie), remove=[[6.21, 8.54]], check="media")[0]["comparison"]
        self.assertEqual(self.spans(said), [("timeline", "delete", [6.2, 8.5], None)])
        first = said["first_review"]
        self.assertEqual((first["side"], [round(s, 1) for s in first["before_s"]], [round(s, 1) for s in first["after_s"]]),
                         ("before", [5.2, 9.5], [5.2, 7.2]))
        found, text = self.agent("diff_video", before=str(self.movie), after=str(self.root / "v2.mp4"),
                                 rules={"version": 1, "preserve": [{"track": "mix", "scope": "retained"}]})
        self.assertEqual((self.spans(found), found["verification"]), (self.spans(said), "pass"))
        self.assertNotIn("in full", text)
        self.assertEqual([part["basis"] for part in found["alignment"]], ["timeline"] * 2)

    def test_a_film_cut_between_two_of_its_frames(self):
        """Each picture of a 24 fps film plays for one or two frames at 30 fps, and which ones changes with the cut."""
        film = {"source": str(self.recording("film", 24)), "in": 0}
        said = self.revise({**self.cut, "fps": 30, "video": [{**film, "out": 9}]},
                           {**self.cut, "fps": 30, "video": [{**film, "out": 3.52}, {**film, "in": 5.23, "out": 9}]})
        self.assertEqual(self.spans(said), [("timeline", "delete", [3.5, 5.2], None)])

    def test_new_words_show_on_a_moving_picture_behind_a_cut(self):
        title = {"text": "Before", "start": 12, "end": 14}
        said = self.revise({**self.cut, "overlays": [title]},
                           {**self.cut, "video": [{**self.shots[0], "out": 2.98}, *self.shots[1:]], "overlays": [{"text": "After", "start": 9.98, "end": 11.98}]})
        self.assertEqual(self.spans(said), [("timeline", "delete", [3.0, 5.0], None), ("picture", "replace", [12.0, 14.0], [10.0, 12.0])])

    def test_a_shot_that_was_added_and_a_title_that_changed(self):
        title = {"text": "Before", "start": 1, "end": 3}
        said = self.revise({**self.cut, "overlays": [title]}, {
            **self.cut, "video": [*self.shots[:2], {"title": "Two", "duration": 1}, self.shots[2]], "overlays": [{**title, "text": "After"}]})
        self.assertEqual(self.spans(said), [("picture", "replace", [1.0, 3.0], [1.0, 3.0]), ("timeline", "insert", None, [11.0, 12.0])])

    def test_music_that_plays_on_and_a_new_level_are_told_from_a_cut(self):
        silent = [{**shot, "mute": True} for shot in self.shots]
        montage = {**self.cut, "video": silent, "audio": [{"source": str(make_music(self.root / "beat.wav", 20)), "role": "music"}]}
        self.assertEqual(self.spans(self.revise(montage, {**montage, "video": [silent[0], silent[2]]})), [("timeline", "delete", [5.0, 11.0], None)])
