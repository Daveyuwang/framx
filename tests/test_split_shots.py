"""What a shot shows stays on screen when Studio cuts it in two, holds one of its frames or takes one part away."""
import subprocess
from unittest import mock

import numpy as np
from PIL import Image

from framx import auto_frame, framing, media, render, review, timeline
from tests.helpers import SessionTestCase, make_video

FPS, LONG, CUT, HELD = 10, 12, 5, 3  # frames of a shot, before the cut, and of the frame held there
SHOTS = {  # of a wide picture in a tall frame
    "push in": {"zoom": [1, 1.6], "focus": [.3, .4]},
    "pull out, backwards": {"zoom": [1.5, 1.1], "reverse": True, "region": [.1, .1, .8, .8], "focus": [.6, .5]},
    "graded, on a colour": {"look": {"brightness": .15, "saturation": .3}, "fit": "pad", "background": "#204060"},
    "blurred sides": {"fit": "blur"},
    "automatic": {"fit": "auto"},
    "automatic, steadied": {"fit": "auto", "stabilize": True},
    "camera": {"camera": {"from": [.3, .4, 1.2], "to": [.7, .6, 1.8], "ease": "linear"}},
    "followed": {"focus": "follow"},
    "followed push in": {"focus": "follow", "zoom": [1, 1.4]},
    "followed, graded": {"filters": "eq=contrast=1.2"},
    "followed, steadied": {"stabilize": True},
    "a crowd": {"source": "Crowd.mp4"},
    "a crowd, on a colour": {"source": "Crowd.mp4", "background": "#204060", "region": [.1, .1, .8, .8]},
    "a crowd, blurred sides, push in": {"source": "Crowd.mp4", "background": "blur", "zoom": [1, 1.4]},
}


class TestSplitShots(SessionTestCase):
    def setUp(self):
        super().setUp()
        blocks = np.random.default_rng(5).integers(20, 235, (9, 16, 3), np.uint8)
        self.picture = str(self.media_dir / "Wall.png")
        Image.fromarray(blocks).resize((640, 360), Image.Resampling.BICUBIC).save(self.picture)
        self.wall, self.crowd = (str(self.media_dir / f"{name}.mp4") for name in ("Wall", "Crowd"))
        for movie in (self.wall, self.crowd):  # they stand still, so only the framing moves
            subprocess.run([media.ffmpeg(), "-v", "error", "-loop", "1", "-framerate", str(FPS), "-t", "2", "-i", self.picture,
                            "-vf", "format=yuv420p", "-c:v", "libx264", "-crf", "8", movie], check=True)
        for name, stand_in in (("subjects", lambda movie, *args, **more: [{"crowd": str(movie) == self.crowd}]),  # it needs a wider crop
                               ("plan", lambda rows, native, cuts=(): ([(0.0, .2), (1.2, .8)], native * (1.6 if rows[0]["crowd"] else 1), 0.0))):
            patch = mock.patch(f"framx.follow.{name}", stand_in)
            patch.start()
            self.addCleanup(patch.stop)

    def frames(self, movie):
        raw = subprocess.run([media.ffmpeg(), "-v", "error", "-i", movie, "-vf", "scale=90:160:flags=area", "-f", "rawvideo",
                              "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
        return np.frombuffer(raw, np.uint8).reshape(-1, 160, 90, 3).astype(float)

    def shot(self, more):
        return {"in": .2, "out": .2 + LONG / FPS, **more, "source": str(self.media_dir / more.get("source", "Wall.mp4"))}

    def parts(self, more, **held):
        """A shot as an agent cuts it, with a frame held where it was cut."""
        shot, cut, middle = self.shot(more), CUT / FPS, (CUT + .5) / FPS
        if more.get("reverse"):
            return [{**shot, "in": shot["out"] - cut}, {"source": shot["source"], "at": shot["out"] - middle, "duration": HELD / FPS, **held},
                    {**shot, "out": shot["out"] - cut}]
        return [{**shot, "out": .2 + cut}, {"source": shot["source"], "at": .2 + middle, "duration": HELD / FPS, **held},
                {**shot, "in": .2 + cut}]

    def test_a_cut_and_a_held_frame_leave_every_picture_as_it_was(self):
        photo = {"image": self.picture, "duration": LONG / FPS, "zoom": [1, 1.6]}
        movie = self.edit("Wall.mp4", timeline={"size": "180x320", "fps": FPS, "captions": False,
                                                "video": [*map(self.shot, SHOTS.values()), photo]})[0]["output"]
        before, rows = self.frames(movie), []
        for i, more in enumerate(SHOTS.values()):
            first, held, rest = self.parts(more)
            rows += [{"i": i, "in": first["in"], "out": first["out"], "since": 0}, held,
                     {"i": i, "in": rest["in"], "out": rest["out"], "since": CUT / FPS}]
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

    def test_a_frame_that_an_agent_holds_is_framed_like_its_shot(self):
        looks = {"followed": {}, "backwards": {"reverse": True}, "steadied": {"stabilize": True}, "a crowd": {"source": "Crowd.mp4"},
                 "a crowd on a colour": {"source": "Crowd.mp4", "background": "#204060"}, "automatic": {"fit": "auto"}}
        edit = lambda name, rows: self.edit(name, timeline={"size": "180x320", "fps": FPS, "captions": False, "video": rows})[0]["output"]
        whole = self.frames(edit("Whole.mp4", [*map(self.shot, looks.values())]))
        for rows, was in ((slice(None), [*range(CUT), *[CUT] * HELD, *range(CUT, LONG)]), (slice(None, None, 2), [*range(LONG)])):  # held, or just cut
            cut = self.frames(edit(f"Cut {len(was)}.mp4", [row for more in looks.values() for row in self.parts(more)[rows]]))
            for i, name in enumerate(looks):
                with self.subTest(name, frames=len(was)):
                    self.assertLess(np.abs(cut[i * len(was):][:len(was)] - whole[i * LONG:][was]).mean(axis=(1, 2, 3)).max(), 4)

        def framed(more, **held):
            tl = {"size": "180x320", "fps": FPS, "captions": False, "video": self.parts(more, **held)}
            return timeline.normalize(tl)["video"]
        for name, more, held in (("in black and white", {}, {"filters": "hue=s=0"}), ("on its own ground", {"source": "Crowd.mp4"}, {"background": "blur"}),
                                 ("a part of the picture", {"region": [.1, .1, .8, .8]}, {"filters": "hue=s=0,crop=iw*.8:ih*.8:iw*.1:ih*.1"})):
            with self.subTest(name):
                first, still, rest = framed(more, **held)
                place = lambda c, k: render.crop_window(c, (180, 320), (640, 360), k, FPS)
                np.testing.assert_allclose(place(still, 0), place(rest, 0))
                self.assertLess(abs(place(still, 0)[0] - place(first, CUT - 1)[0]), .06)
                self.assertEqual(still["background"], held.get("background", "#000000"))
        self.assertEqual(framed({"fit": "auto", "source": "Crowd.mp4"}, fit="crop")[1]["fit"], "crop")  # as it asked
        for more, held, focus in (({"focus": [.3, .5]}, {}, [.5, .5]), ({}, {"focus": [.3, .5]}, [.3, .5]), ({}, {"filters": "hflip"}, [.5, .5]),
                                  ({"camera": {"from": [.3, .4, 1.2], "to": [.7, .6, 1.8]}}, {}, [.5, .5])):  # either was framed by hand
            with self.subTest(shot=more, held=held):
                self.assertEqual(framed(more, **held)[1]["focus"], focus)

    def test_parts_that_play_on_are_framed_as_one_shot(self):
        def framed(*spans, source=self.wall):
            rows = [{"source": source, "in": a, "out": b, "speed": speed} for a, b, speed in spans]
            return timeline.normalize({"size": "180x320", "fps": FPS, "captions": False, "video": rows})["video"]
        place = lambda c, k: render.crop_window(c, (180, 320), (640, 360), k, FPS)
        first, slow, last = framed((0, .8, 1), (.8, 1.2, .5), (1.2, 2, 2))
        np.testing.assert_allclose([place(first, 8), place(slow, 8)], [place(slow, 0), place(last, 0)], atol=.002)
        self.assertGreater(abs(place(last, 0)[0] - place(first, 0)[0]), .3)
        apart = framed((0, .8, 1), (1, 2, 1))  # what is between them was cut out
        self.assertEqual(place(apart[0], 0), place(apart[1], 0))
        film = str(self.media_dir / "Film.mp4")
        subprocess.run([media.ffmpeg(), "-v", "error", "-i", self.wall, "-f", "lavfi", "-t", "2", "-i", f"testsrc=s=640x360:r={FPS}", "-filter_complex",
                        "[0:v]setsar=1[a];[1:v]format=yuv420p,setsar=1[b];[a][b]concat=n=2", "-crf", "8", film], check=True)
        for cut in (2, 2.1):  # the footage cuts to another shot there
            before, after = framed((1, cut, 1), (cut, 4, 1), source=film)
            self.assertEqual(place(before, 0), place(after, 0))

    def test_every_part_of_a_shot_fills_the_frame_or_none_does(self):
        looks = lambda movie, start, end, *args, **more: [{"screen": k < 12} for k in range(round(start * 10), round(end * 10))]
        for parts, fit in ((((0, 1), (1, 2)), "auto"), (((0, .5), (.5, 2)), "auto"), (((.6, 1), (1, 2)), "crop")):
            tl = {"size": "180x320", "fps": FPS, "video": [{"source": self.wall, "in": a, "out": b} for a, b in parts]}
            with self.subTest(parts), mock.patch("framx.follow.subjects", looks), mock.patch("framx.follow.tool"):
                auto_frame.fill(tl, tl["size"])
                self.assertEqual({c.get("fit") or tl.get("fit", "auto") for c in tl["video"]}, {fit})

    def test_a_shot_that_stays_whole_keeps_its_place_in_every_part(self):
        box = str(make_video(self.media_dir / "Box.mp4", fps=FPS))  # it moves over a plain ground, so each part alone would get a window of its own
        movie = self.edit("Tall.mp4", timeline={"size": "180x320", "fps": FPS, "captions": False, "fit": "auto",
                                                "video": [{"source": box, "in": 0, "out": 3}]})[0]["output"]
        before = self.frames(movie)

        def shows(movie, was):
            after = self.frames(movie)
            self.assertEqual(len(after), len(was))
            self.assertLess(np.abs(after - before[was]).mean(axis=(1, 2, 3)).max(), 2)
        with self.subTest("an agent takes the middle out"):
            shows(self.edit("Cut.mp4", video=movie, remove=[[1, 2]])[0]["output"], [*range(10), *range(20, 30)])
        with self.subTest("a cut and a held frame in Studio"):
            self.studio(movie, settings={"size": "180x320"}, clips=[{"i": 0, "in": 0, "out": 1, "since": 0}, {"source": box, "at": 1.05, "duration": .3},
                                                                   {"i": 0, "in": 1, "out": 3, "since": 1}])
            shows(movie, [*range(10), 10, 10, 10, *range(10, 30)])
        with self.subTest("then only the held frame and the end"):
            self.studio(movie, settings={"size": "180x320"}, clips=[{"i": 1}, {"i": 2, "in": 2.5, "out": 3, "since": 1.5}])
            shows(movie, [10, 10, 10, *range(25, 30)])
        with self.subTest("then only the held frame"):
            self.studio(movie, settings={"size": "180x320"}, clips=[{"i": 0}])
            shows(movie, [10, 10, 10])

    def test_a_version_in_another_shape_frames_a_held_frame_like_its_shot(self):
        looks = {"plain": {}, "push in": {"zoom": [1, 1.6], "focus": [.4, .5]}, "closer": {"zoom": [1.5, 1.5], "focus": [.3, .4]},
                 "by hand": {"focus": [.3, .5]}, "a crowd": {"source": "Crowd.mp4"}}
        with mock.patch("framx.follow.tool"):
            for name, more in looks.items():
                with self.subTest(name):
                    rows = self.parts(more)
                    movie = self.edit(f"{name}.mp4", timeline={"size": "320x180", "fps": FPS, "captions": False, "video": [self.shot(more)]})[0]["output"]
                    self.studio(movie, settings={"size": "320x180"}, clips=[
                        {"i": 0, "in": rows[0]["in"], "out": rows[0]["out"], "since": 0}, rows[1],
                        {"i": 0, "in": rows[2]["in"], "out": rows[2]["out"], "since": CUT / FPS}])
                    record, tall = review.record(movie), str(self.root / f"{name}, tall.mp4")
                    render.render_timeline(framing.adapt(record["request"], "180x320", None, saved=record), tall)
                    made = self.frames(tall)
                    self.assertLess(np.abs(made[CUT:CUT + HELD] - made[CUT + HELD]).mean(axis=(1, 2, 3)).max(), 2)  # goes on from it
                    self.assertEqual({c["fit"] for c in review.record(tall)["timeline"]["video"]}, {"crop"})  # none stands in a strip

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
