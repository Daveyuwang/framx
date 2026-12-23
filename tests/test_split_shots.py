"""What a shot shows stays on screen when Studio cuts it in two, holds one of its frames or takes one part away."""
import subprocess
from unittest import mock

import numpy as np
from PIL import Image

from framx import media, review, timeline
from tests.helpers import SessionTestCase

FPS, LONG, CUT, HELD = 10, 12, 5, 3  # frames of a shot, before the cut, and of the frame held there
SHOTS = {  # of a wide picture in a tall frame
    "push in": {"zoom": [1, 1.6], "focus": [.3, .4]},
    "pull out, backwards": {"zoom": [1.5, 1.1], "reverse": True, "region": [.1, .1, .8, .8], "focus": [.6, .5]},
    "graded, on a colour": {"look": {"brightness": .15, "saturation": .3}, "fit": "pad", "background": "#204060"},
    "blurred sides": {"fit": "blur"},
    "automatic": {"fit": "auto"},
    "camera": {"camera": {"from": [.3, .4, 1.2], "to": [.7, .6, 1.8], "ease": "linear"}},
    "followed": {"focus": "follow"},
    "followed push in": {"focus": "follow", "zoom": [1, 1.4]},
}


class TestSplitShots(SessionTestCase):
    def setUp(self):
        super().setUp()
        blocks = np.random.default_rng(5).integers(20, 235, (9, 16, 3), np.uint8)
        self.picture = str(self.media_dir / "Wall.png")
        Image.fromarray(blocks).resize((640, 360), Image.Resampling.BICUBIC).save(self.picture)
        self.wall = str(self.media_dir / "Wall.mp4")  # it stands still, so only the framing moves
        subprocess.run([media.ffmpeg(), "-v", "error", "-loop", "1", "-framerate", str(FPS), "-t", "2", "-i", self.picture,
                        "-vf", "format=yuv420p", "-c:v", "libx264", "-crf", "8", self.wall], check=True)
        for name, stand_in in (("subjects", lambda *args, **more: [{}]),
                               ("plan", lambda rows, native, cuts=(): ([(0.0, .2), (1.2, .8)], native, 0.0))):
            patch = mock.patch(f"framx.follow.{name}", stand_in)
            patch.start()
            self.addCleanup(patch.stop)

    def frames(self, movie):
        raw = subprocess.run([media.ffmpeg(), "-v", "error", "-i", movie, "-vf", "scale=90:160:flags=area", "-f", "rawvideo",
                              "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
        return np.frombuffer(raw, np.uint8).reshape(-1, 160, 90, 3).astype(float)

    def test_a_cut_and_a_held_frame_leave_every_picture_as_it_was(self):
        shot = {"source": self.wall, "in": .2, "out": .2 + LONG / FPS}
        photo = {"image": self.picture, "duration": LONG / FPS, "zoom": [1, 1.6]}
        movie = self.edit("Wall.mp4", timeline={"size": "180x320", "fps": FPS, "captions": False,
                                                "video": [*({**shot, **more} for more in SHOTS.values()), photo]})[0]["output"]
        before, rows = self.frames(movie), []
        for i, more in enumerate(SHOTS.values()):
            ends = [shot["out"] - CUT / FPS, shot["out"]] if more.get("reverse") else [shot["in"], shot["in"] + CUT / FPS]
            rest = [shot["in"], ends[0]] if more.get("reverse") else [ends[1], shot["out"]]
            middle = (CUT + .5) / FPS
            rows += [{"i": i, "in": ends[0], "out": ends[1], "since": 0},
                     {"source": self.wall, "at": shot["out"] - middle if more.get("reverse") else shot["in"] + middle, "duration": HELD / FPS},
                     {"i": i, "in": rest[0], "out": rest[1], "since": CUT / FPS}]
        rows += [{"i": len(SHOTS), "duration": CUT / FPS, "since": 0}, {"i": len(SHOTS), "duration": (LONG - CUT) / FPS, "since": CUT / FPS}]
        self.studio(movie, clips=rows, settings={"size": "180x320"})
        after, at = self.frames(movie), 0
        for i, name in enumerate([*SHOTS, "photo"]):
            was = [*range(CUT), *[CUT] * (HELD if name in SHOTS else 0), *range(CUT, LONG)]
            for k, frame in enumerate(was):
                with self.subTest(shot=name, frame=k):
                    self.assertLess(np.abs(after[at + k] - before[i * LONG + frame]).mean(), 4)
            at += len(was)
        self.assertEqual(at, len(after))
        self.assertEqual(timeline.seamless(review.record(movie)["timeline"]), set())  # a held frame or a photo comes between

    def test_a_held_frame_keeps_its_look_away_from_its_shot(self):
        movie = self.edit("Wall.mp4", timeline={"size": "180x320", "fps": FPS, "captions": False, "video": [
            {"source": self.wall, "in": 0, "out": 1, "zoom": [1.5, 1.5], "focus": [.3, .4], "look": {"saturation": 0}},
            {"source": self.wall, "in": 1, "out": 2, "fit": "blur"}]})[0]["output"]
        record, held = review.record(movie), {"source": self.wall, "at": .55, "duration": .3}
        save = lambda rows, **more: review._edited_timeline(record, {"clips": rows, **more}, lambda path: None)["video"]
        same = {"fit": None, "zoom": [1.5, 1.5], "focus": [.3, .4], "look": {"saturation": 0}}
        looks = lambda c: {key: c.get(key) for key in same}
        self.assertEqual(looks(save([{"i": 1}, held])[-1]), same)
        self.assertEqual(looks(save([{"i": 0}, {"i": 1}, held])[-1]), same)
        self.assertEqual(looks(save([{"i": 0}, held, {"i": 1}], settings={"focus": [.6, .5]})[1]), {**same, "focus": None})  # one for the whole video
        self.assertEqual(looks(save([{"i": 1}, {**held, "at": 1.55}])[-1]), {"fit": "blur", "zoom": None, "focus": None, "look": None})

    def test_a_part_keeps_its_look_when_the_other_one_goes_and_the_cut_cannot_be_seen(self):
        movie = self.edit("Wall.mp4", timeline={"size": "320x180", "fps": FPS, "captions": False, "video": [
            {"source": self.wall, "in": 0, "out": 1.1, "zoom": [1, 1.5]}, {"image": self.picture, "duration": 1.1, "zoom": [1, 1.5]}]})[0]["output"]
        record = review.record(movie)
        zooms = lambda *rows: [c["zoom"] for c in review._edited_timeline(record, {"clips": list(rows)}, lambda path: None)["video"]]
        whole, part = {"i": 0}, {"i": 0, "in": .4, "out": 1.1, "since": .4}
        self.assertEqual(zooms(part, {"i": 1, "duration": .7, "since": .4}), [[1.2, 1.5], [1.2, 1.5]])
        self.assertEqual(zooms({"i": 0, "in": 0, "out": .7}, {"i": 1, "duration": .7}), [[1, 1.5], [1, 1.5]])  # a trim keeps all of it
        self.assertEqual(zooms({"i": 0, "in": 0, "out": .4}, {"i": 0, "in": .4, "out": 1.1}), [[1, 1.15], [1.2, 1.5]])
        cut = {**record["request"], "video": review._edited_timeline(record, {"clips": [{"i": 0, "in": 0, "out": .4}, part]}, lambda path: None)["video"]}
        self.assertEqual(timeline.seamless(timeline.normalize(cut)), {1})
        twice = {**cut, "video": [{**c, "zoom": [1, 1.5]} for c in cut["video"]]}
        self.assertEqual(timeline.seamless(timeline.normalize(twice)), set())
        self.assertEqual(zooms(whole), [[1, 1.5]])
