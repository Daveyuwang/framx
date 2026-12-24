"""Automatic framing uses a single observed window and never changes the edit clock."""
from pathlib import Path
from unittest import mock

import cv2
import numpy as np
from PIL import Image

from framx import auto_frame, captioning, delivery, framing, headless, media, render, review, timeline, timeline_checks, versions
from tests.helpers import IsolatedTestCase, make_index, make_video, sample_words


def frame(path, at):
    data = media.frames(path, [at], width=320)[0][1]
    return cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)


class TestAutoFrame(IsolatedTestCase):
    def test_auto_fills_a_narrower_frame_with_the_person_and_keeps_it(self):
        source = make_video(self.media_dir / "interview.mp4")
        make_index(source, sample_words())
        someone = [{"faces": [[.34 + i * .002, .11, .11, .24]]} for i in range(12)]
        master = self.root / "master.mp4"
        cues = [{"start": .4, "end": 1.6, "text": "Demo"}]
        headless.edit_video(master, video=source, subtitles=cues, check="media")
        saved = review.record(master)["request"]
        with mock.patch("framx.follow.subjects", return_value=someone):
            versions.deliver_versions(master, self.root / "cuts", ["320x400"], check="media", sidecars="none")
            headless.edit_video(self.root / "direct.mp4", video=source, subtitles=cues, size="320x400", fit="auto", check="media")
            written = {"size": "320x400", "fit": "auto", "captions": False, "video": [{"source": str(source)}]}
            headless.edit_video(self.root / "written.mp4", timeline=written, check="media")
        child = next((self.root / "cuts").glob("*.mp4"))
        for movie in (child, self.root / "direct.mp4", self.root / "written.mp4"):
            with self.subTest(movie.name):
                request = review.record(movie)["request"]
                self.assertEqual((request["fit"], request["background"]), ("crop", "blur"))
                self.assertFalse({"fit", "focus", "background"} & set(request["video"][0]))
                path = request["crop_paths"][0]
                self.assertEqual(path["window"], path["native"])
                self.assertTrue(all(.39 < x < .43 for _, x in path["keys"]))
        self.assertEqual(review.record(master)["request"], saved)
        self.assertEqual(review.record(child)["request"]["subtitles"], cues)
        self.assertEqual(written, {"size": "320x400", "fit": "auto", "captions": False, "video": [{"source": str(source)}]})
        with mock.patch("framx.follow.subjects", side_effect=AssertionError("looked again")):
            headless.edit_video(self.root / "revision.mp4", video=child, replace_text=["Demo", "Live"], check="media")
            self.assertEqual(review.record(self.root / "revision.mp4")["request"]["crop_paths"], review.record(child)["request"]["crop_paths"])

    def test_a_frame_nearly_as_wide_as_the_picture_keeps_who_is_at_its_side(self):
        source = self.media_dir / "Square.mp4"
        media.capture([media.ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "color=navy:s=360x360:r=30:d=1,drawbox=0:120:50:50:white:fill",
                       "-pix_fmt", "yuv420p", str(source)], check=True)
        with mock.patch("framx.follow.subjects", return_value=[{"faces": [[0, .33, .14, .14]]}] * 8):
            versions.deliver_versions(source, self.root / "cuts", ["288x360"], check="media", sidecars="none")
        [tall] = (self.root / "cuts").glob("*.mp4")
        self.assertGreater((frame(tall, .5)[160].min(axis=1) > 160).sum(), 50)  # of 320 columns: a crop of the middle shows 15

    def test_a_shot_takes_its_zoom_along_into_another_shape(self):
        shot = {"source": str(make_video(self.media_dir / "page.mp4")), "in": 0, "out": 2}
        page, face = [{"screen": True, "faces": []}] * 8, [{"faces": [[.3, .1, .1, .2]]}] * 8

        def framed(clip, fit, size="360x640", frame="640x360", seen=face, **own):
            """What a clip of a saved edit gets in a frame of another size, without its source and times."""
            request = {"size": frame, **own, "video": [{**shot, **clip}]}
            saved = {"request": request, "timeline": timeline.normalize(request), "cues": [], "caption_box": None}
            with mock.patch("framx.follow.subjects", return_value=seen):
                [clip] = framing.adapt(request, size, fit, saved=saved)["video"]
            return {key: value for key, value in clip.items() if key not in shot}

        near, part = {"zoom": [2, 2], "focus": [1, .2]}, [.5, .1, .5, .5]
        # What the wide frame showed is the picture now. In bars it stays whole, and a crop follows the subject in it.
        for fit in ("blur", "pad", "crop", "auto", None):
            with self.subTest(fit):
                self.assertEqual(framed(near, fit), {"region": part})
        self.assertEqual(framed(near, "auto", seen=page), {"region": part})
        self.assertEqual(framed({**near, "region": [0, .5, .5, .5]}, "blur"), {"region": [.25, .55, .25, .25]})
        # An edit on "auto" shows a picture of its own shape whole, so its zoom goes along as well.
        self.assertEqual(framed({**near, "fit": "auto"}, "blur"), {"region": part})
        # The middle of a wide frame does not say which side to keep. Another point does, and so does that of a square crop.
        self.assertEqual(framed({"focus": [.5, .3]}, "auto"), {})
        point = {"focus": [.2, .5]}
        self.assertEqual(framed(point, "auto"), point)
        self.assertEqual(framed({"focus": [.5, .5]}, "auto", frame="360x360"), {"focus": [.5, .5]})
        self.assertEqual(framed({**point, "zoom": [2, 2]}, "crop", frame="360x360"), {**point, "region": [.1, .25, .5, .5]})
        self.assertEqual(framed({"focus": [.5, .3]}, "crop", size="640x240"), {"focus": [.5, .3]})  # it cuts no side
        # A push in keeps its aim if a crop can have it in the middle, and over bars and on a photo in any case.
        self.assertEqual(framed({"zoom": [1.5, 3], "focus": [.7, 0]}, "crop"),
                         {"zoom": [1, 2], "focus": [.7, 0], "region": [.233333, 0, .666667, .666667]})
        push, closer = {"zoom": [1.5, 3], "focus": [1, 0]}, {"zoom": [1, 2], "region": [.333333, 0, .666667, .666667]}
        self.assertEqual(framed(push, "crop"), closer)
        self.assertEqual(framed({"zoom": [1, 1.1], "focus": [.5, .4]}, "auto"), {"zoom": [1, 1.1]})
        self.assertEqual(framed(push, "blur"), {**closer, "focus": [1, .3406]})
        photo = self.media_dir / "photo.png"
        cv2.imwrite(str(photo), np.zeros((360, 640, 3), np.uint8))
        shot = {"image": str(photo), "duration": 2}
        self.assertEqual(framed(push, "auto"), {**closer, "focus": [1, .3406]})
        shot = {"source": str(self.media_dir / "page.mp4"), "in": 0, "out": 2}
        # The same shape keeps its zoom, as do a crop that follows and a picture that had bars.
        for clip, fit, own in ((near, None, {"size": "1280x720"}), (near, "crop", {"size": "1280x720"}),
                               ({"zoom": [2, 2], "focus": "follow"}, "crop", {}), ({**near, "fit": "pad"}, None, {"frame": "360x360"})):
            with self.subTest(clip, fit=fit, **own):
                self.assertEqual(framed(clip, fit, **own), clip)

    def test_a_screen_recording_shows_the_part_it_was_zoomed_to(self):
        page = make_video(self.media_dir / "page.mp4")
        video = [{"source": str(page), "in": 0, "out": 1, "zoom": [2, 2], "focus": [0, 0]}, {"source": str(page), "in": 1, "out": 2}]
        wide = self.root / "wide.mp4"
        headless.edit_video(wide, timeline={"size": "640x360", "captions": False, "video": video}, check="media")
        seen = lambda *_, own=None, **__: [{"screen": own is None, "faces": []}] * 8  # a part of a page looks like a photo
        with mock.patch("framx.follow.subjects", side_effect=seen):
            for name, options in (("size", {}), ("auto", {"fit": "auto"})):
                with self.subTest(name):
                    tall = self.root / f"{name}.mp4"
                    headless.edit_video(tall, video=wide, size="360x640", check="media", **options)
                    rec = review.record(tall)
                    self.assertEqual([c["fit"] for c in rec["timeline"]["video"]], ["blur", "pad"])  # whole, both
                    self.assertEqual(rec["request"]["video"][0]["region"], [0, 0, .5, .5])
                    was, now = frame(wide, .5), frame(tall, .5)
                    band = now[round(.342 * len(now)):round(.658 * len(now))]
                    self.assertLess(np.abs(band.astype(float) - cv2.resize(was, band.shape[1::-1], interpolation=cv2.INTER_AREA)).mean(), 6)

    def test_auto_leaves_what_a_crop_would_spoil(self):
        source, tall = make_video(self.media_dir / "plain.mp4"), make_video(self.media_dir / "tall.mp4", size="360x640")
        busy = self.media_dir / "busy.mp4"
        media.capture([media.ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=2", "-pix_fmt", "yuv420p", str(busy)],
                      check=True)

        def framed(*clips, size="360x640", **layout):
            """The fit of a new shape and of each clip in it, where Vision sees nobody."""
            with mock.patch("framx.follow.subjects", return_value=[{"faces": []}] * 12):
                tl = framing.adapt({"video": [dict(clip) for clip in clips]}, size, "auto", **layout)
            return tl["fit"], *(clip.get("fit") for clip in tl["video"])
        shot = {"source": str(busy)}
        self.assertEqual(framed(shot, {**shot, "region": [0, 0, 1, .5]}, {**shot, "filters": "hue=s=0"}, {**shot, "zoom": [1, 1.2]}),
                         ("crop", None, None, None, None))
        self.assertEqual(framed(shot, {"source": str(source)}, {"source": str(tall)}, {**shot, "at": 1, "duration": 1},
                                {**shot, "caption_safe": True}, {**shot, "region": [0, 0, .3, 1]}, {**shot, "filters": "crop=200:360"},
                                {"title": ["End"], "duration": 1}), ("crop", None, *["auto"] * 6, None))
        for change in ({}, {"zoom": [1, 1.2]}, {"filters": "hue=s=0"}, {"region": [0, 0, .9, .9]}, {"stabilize": True}):  # on a plain ground
            self.assertEqual(framed({"source": str(source), **change}, {"title": ["End"], "duration": 1}), ("auto", None, None), change)
        self.assertEqual(framed({"source": str(tall)}, size="640x360"), ("auto", None))
        self.assertEqual(framed(shot, finished=True), ("crop", None))  # its shots and its text have tests of their own
        self.assertEqual(framed(shot, shot, layout={"video": {"0": {"focus": [.8, .4]}, "1": {"fit": "pad"}}}), ("auto", "crop", "pad"))
        with mock.patch.object(media, "frames", wraps=media.frames) as read:
            self.assertIsNone(auto_frame.window({**shot, "kind": "clip", "in": .1, "out": 1.8}, media.probe(busy), (360, 640)))
        self.assertEqual([len(call.args[1]) for call in read.call_args_list], [1])  # the first picture of a real shot decides
        with mock.patch("framx.follow.compile_swift", side_effect=RuntimeError("run xcode-select --install")):
            self.assertEqual(framed(shot), ("auto", None))

    def test_indexed_lower_thirds_reserve_caption_room_across_a_cut(self):
        shots = [{"s": 0, "e": 1, "tags":{"text": "Logo"}},
                 {"s": 1, "e": 3, "tags":{"text": "Opening hours", "lower_third": True}},
                 {"s": 3, "e": 5, "tags":{"text": "See all episodes at https://example.com/news"}},
                 {"s": 5, "e": 7, "tags":{"text": "See all episodes at https://example.com/news", "lower_third": False}},
                 {"s": 7, "e": 9, "tags":{"text": "Speaker", "lower_third": True, "faces": 1}}]
        self.assertEqual(auto_frame.graphic_spans(shots), [[1,5]])
        request = {"video":[{"source":"news","in":.5,"out":4}]}
        clips = auto_frame.protect_graphics(request, shots)["video"]
        self.assertEqual([c.get("caption_safe") for c in clips], [None, True])
        self.assertEqual([clips[1]["in"], clips[1]["out"]], [1,4])

    def test_scenic_shots_keep_their_frame_above_detected_lower_thirds(self):
        src = make_video(self.media_dir / "Walk.mp4")
        tags = {"clear_caption_band": True, "lower_third": True}
        shots = [{"i":0, "s":0, "e":1, "tags":{"clear_caption_band":True}},
                 {"i":1, "s":1, "e":3, "tags":tags}]
        make_index(src, sample_words(), shots)
        out = self.root / "Wide.mp4"
        headless.edit_video(out, video=src, subtitles=[{"start":0, "end":3, "text":"An evening walk"}],
                            check="media", sidecars="none")
        rec = review.record(out)
        clip, = rec["request"]["video"]
        self.assertEqual(clip["caption_safe"], "lower_third")
        self.assertAlmostEqual(rec["caption_box"][1], .70)
        for at in (.4, 2.2):
            a, b = (frame(p, at).astype(float) for p in (src, out))
            self.assertLess(np.mean(abs(a[140:] - b[140:])), 5)
            self.assertGreater(np.mean(abs(a[85:128] - b[85:128])), 1)
        square = self.root / "Square.mp4"
        result = headless.edit_video(square, video=out, size="640x640", check="media", sidecars="none")
        self.assertTrue(result["same_audio_packets"])
        self.assertGreater(review.record(square)["caption_box"][1], .9)
        manual = timeline.normalize({**rec["request"], "caption_style":{"position":.88}})
        self.assertEqual(captioning.caption_look(manual)["bottom"], .88)
        for change in ({"clear_caption_band":False}, {"labels":["diagram"]}, {"faces":1}):
            shots[0]["tags"] = {"clear_caption_band":True, **change}
            req = auto_frame.protect_graphics({"video":[{"source":"clip","in":0,"out":3}]}, shots)
            self.assertIs(req["video"][-1]["caption_safe"], True)
        gaps = [shots[1]]
        req = auto_frame.protect_graphics({"video":[{"source":"clip","in":0,"out":3}]}, gaps)
        self.assertIs(req["video"][-1]["caption_safe"], True)

    def test_indexed_chart_is_visible_above_subtitles_and_speech_keeps_playing(self):
        src = make_video(self.media_dir / "Speaker.mp4")
        shots = [{"s":0., "e":1.3, "tags":{"labels":["presentation"], "faces":1}},
                 {"s":1.3, "e":2., "tags":{"labels":["diagram"]}},
                 {"s":2., "e":3., "tags":{"labels":["chart"]}}]
        make_index(src, sample_words(), [dict(s, i=i) for i, s in enumerate(shots)])
        bare = self.root / "Original.mp4"
        safe = self.root / "Figures.mp4"
        headless.edit_video(bare, video=src)
        cues = [{"start":.3, "end":1.2, "text":"Introduction"}, {"start":1.6,"end":2.7,"text":"Results"}]
        result = headless.edit_video(safe, video=src, subtitles=cues, speed=1, check="media", sidecars="srt")
        self.assertEqual(result["captions"], 2)
        self.assertEqual(result["frames"], 90)
        rec = review.record(safe)
        speaker, chart = rec["request"]["video"]
        self.assertNotIn("caption_safe", speaker)
        self.assertTrue(chart["caption_safe"])
        self.assertEqual(speaker["out"], chart["in"])
        self.assertEqual(timeline.sound_runs(rec["timeline"]), [[0,1]])
        self.assertEqual(delivery._audio_hash(bare, None), delivery._audio_hash(safe, None))
        self.assertGreater(frame(safe, .7)[:, :10].mean(), 8)
        picture = frame(safe, 1.95)
        self.assertLess(picture[:, :10].mean(), 6)
        self.assertLess(picture[-30:, :35].mean(), 6)
        self.assertGreater(picture[-34:, 110:210].max(), 160)
        self.assertEqual(headless.prepare_edit(safe)["timeline"]["subtitles"], cues)

        portrait = framing.adapt(rec["request"], "360x640", "auto")
        n = timeline.normalize(portrait)
        self.assertLessEqual(captioning.caption_look(n)["bottom"], .74)
        self.assertFalse(timeline_checks.caption_place(n, [], captioning.caption_look(n)))
        prepared = headless.prepare_edit(src)
        self.assertEqual(prepared["graphics"], [[1.3, 3.]])
        self.assertIn("Picture changes at 1.3, 2 s", headless.summary(prepared))
        self.assertIn("slides, charts or on-screen text at 1.3–3 s", headless.summary(prepared))
        self.assertNotIn("graphics", headless.prepare_edit(src, query="zzzz"))
        self.assertFalse(auto_frame.graphic_spans(shots[:1]))

    def test_lower_manual_baseline_still_reserves_space_below_a_chart(self):
        src = make_video(self.media_dir / "Manual.mp4")
        make_index(src, sample_words(), [{"i":0, "s":0., "e":3., "tags":{"labels":["chart"]}}])
        for baseline, wanted in ((.94,True), (.7,False)):
            target = self.root / f"{baseline}.mp4"
            headless.edit_video(target, video=src, subtitles=[{"start":.3,"end":2.7,"text":"Elevation"}],
                                caption_style={"position":baseline}, check="media", sidecars="none")
            record = review.record(target)
            self.assertEqual(record["timeline"]["caption_style"]["position"], baseline)
            self.assertEqual(record["request"]["video"][0].get("caption_safe", False), wanted)

    def test_auto_portrait_slide_retains_a_single_frame_annotation(self):
        src = self.media_dir / "slides.mp4"
        media.capture([media.ffmpeg(), "-v", "error", "-f", "lavfi", "-i",
                       "color=black:s=640x360:r=30:d=2,drawbox=120:12:400:330:white:fill,"
                       "drawbox=15:20:8:16:red:fill:enable='eq(n,5)',drawbox=620:80:6:18:yellow:fill:enable='eq(n,50)'",
                       "-pix_fmt", "yuv420p", str(src)], check=True)
        clip = {"source": str(src), "in": 0, "out": 1, "caption_safe": True}
        request = {"size": "360x640", "fit": "auto", "video": [clip],
                   "subtitles": [{"start": .1, "end": .88, "text": "Plot"}]}
        first = timeline.normalize(request)["video"][0]
        x, y, width, height = first["slide_window"]
        self.assertLess(x, 15)
        self.assertGreater(x+width, 520)
        self.assertLess(width, 590)
        self.assertEqual((y, height), (0, 360))
        out = self.root / "Chart.mp4"
        headless.edit_video(out, timeline=request, check="media")
        pic = frame(out, .17)
        self.assertGreater((pic[:, :22, 2].astype(int) - pic[:, :22, 1]).max(), 80)
        self.assertNotIn("slide_window", timeline.normalize({**request, "fit":"pad"})["video"][0])
        clip["out"] = 2
        self.assertNotIn("slide_window", timeline.normalize(request)["video"][0])

    def test_a_slide_that_is_held_stays_above_the_captions(self):
        src = self.media_dir / "Slide.mp4"
        media.capture([media.ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "color=white:s=640x360:r=10:d=2,drawbox=60:40:500:280:navy:fill",
                       "-pix_fmt", "yuv420p", str(src)], check=True)
        shot, held = {"source": str(src), "in": 0, "out": 1, "caption_safe": True}, {"source": str(src), "at": 1, "duration": .5}
        for fit in ("auto", "crop"):
            with self.subTest(fit):
                out = self.root / f"{fit}.mp4"
                headless.edit_video(out, timeline={"size": "180x320", "fps": 10, "fit": fit, "video": [shot, held], "captions": False,
                                                   "subtitles": [{"start": 0, "end": 1.4, "text": "Figure"}]}, check="media")
                self.assertLess(abs(frame(out, .5).astype(int) - frame(out, 1.2)).mean(), 2)
                self.assertLess(frame(out, 1.2)[-40:].mean(), 40)  # nothing of the slide lies under the captions

    def test_portrait_plot_enlarges_only_with_an_empty_gutter_throughout(self):
        src = self.media_dir / "plot.mp4"
        media.capture([media.ffmpeg(), "-v", "error", "-f", "lavfi", "-i",
                       "color=black:s=640x360:r=30:d=2,drawbox=270:6:255:345:white:fill,"
                       "drawbox=60:50:142:40:yellow:fill,drawbox=60:155:155:70:yellow:fill,"
                       "drawbox=22:301:65:22:red:fill,drawbox=160:48:130:12:yellow:fill:enable='eq(n,45)'",
                       "-pix_fmt", "yuv420p", str(src)], check=True)
        clip = {"source": str(src), "in": 0, "out": 1, "caption_safe": True}
        request = {"size": "360x640", "fit": "auto", "video": [clip], "captions": False,
                   "subtitles": [{"start": .1, "end": .8, "text": "Plot"}]}
        out = self.root / "Phone.mp4"
        headless.edit_video(out, timeline=request, check="media")
        rec = review.record(out)
        c = rec["timeline"]["video"][0]
        self.assertEqual(len(c["slide_panels"]), 4)
        self.assertFalse(render.panel_layout(c, (360, 640), .38))
        # Measure the encoded image too. The plot, notes and credit must be separate,
        # in that order, with space between the bottom of the credit and the caption.
        image = frame(out, .36).astype(int)
        blue, green, red = cv2.split(image)
        top = int(rec["caption_box"][0]*len(image))
        white = np.nonzero((image[:top] > 200).all(axis=2))
        yellow = np.nonzero(((green > 180) & (blue < 60))[:top])
        logo = np.nonzero((red - green > 90)[:top])
        self.assertGreater(np.ptp(white[1]), 1.1*255*320/c["slide_window"][2])
        self.assertLess(white[0].max(), yellow[0].min())
        self.assertLess(yellow[1].max(), logo[1].min())
        self.assertLess(logo[0].max(), top-5)
        self.assertNotIn("slide_panels", timeline.normalize({**request, "fit":"pad"})["video"][0])
        clip["out"] = 2
        full = timeline.normalize(request)["video"][0]
        self.assertIn("slide_window", full)
        self.assertNotIn("slide_panels", full)

    def test_phone_plot_stays_readable_during_a_wipe(self):
        # A translucent rectangular band crosses two columns, then fades out.
        # Its edges must survive on both sides of the split after encoding.
        src = self.media_dir / "Reveal.mp4"
        media.capture([media.ffmpeg(), "-v", "error", "-f", "lavfi", "-i",
                       "color=black:s=640x360:r=24:d=4,drawbox=288:6:250:345:white:fill,"
                       "drawbox=48:82:184:38:yellow:fill,drawbox=46:238:181:60:yellow:fill,"
                       "drawbox=132:40:230:36:gray@0.30:fill:enable='between(n,12,19)',"
                       "drawbox=132:40:230:36:gray:fill:enable='between(n,14,17)',"
                       "drawbox=245:51:53:3:white:fill:enable='eq(n,18+48)'",
                       "-pix_fmt", "yuv420p", str(src)], check=True)
        clip = {"source": str(src), "in": 0, "out": 2, "caption_safe": True}
        request = {"size": "360x640", "fit": "auto", "video": [clip], "captions": False,
                   "subtitles": [{"start": 0, "end": 1.9, "text": "Reveal"}]}
        out = self.root / "Reveal.mp4"
        headless.edit_video(out, timeline=request, check="media")
        rec = review.record(out)
        c = rec["timeline"]["video"][0]
        self.assertGreater(len(c["slide_panels"]), 1)
        sizes, *_ = render.panel_layout(c, (360, 640), rec["caption_box"][0])
        self.assertGreaterEqual(sizes[0][1], 360*1.1*c["slide_panels"][0][3]/c["slide_window"][2])
        during, after = (frame(out, at).astype(float) for at in (.68, 1.45))
        delta = during.mean(axis=2)-after.mean(axis=2)
        # The reveal darkens the light plot and lights up the dark left margin.
        self.assertGreater((delta < -50).sum(), 100)
        self.assertGreater((delta > 50).sum(), 100)
        clip["out"] = 4
        self.assertNotIn("slide_panels", timeline.normalize(request)["video"][0])

    def test_column_gap_must_be_clear_or_a_smooth_sweep(self):
        a = np.zeros((100, 100, 12), np.uint8)
        a[20:30, 10:22] = np.linspace(30, 150, 10)[:, None, None]
        self.assertTrue(auto_frame._sweep_only(a))
        for change in (np.s_[23, 15, 5], np.s_[38, 10:22, :], np.s_[27, 33, :], np.s_[21, 12:18, 2:7]):
            b = a.copy()
            b[change] = 225
            self.assertFalse(auto_frame._sweep_only(b))
        a[20:30, 10:22] = 128
        self.assertFalse(auto_frame._sweep_only(a))

    def test_caption_layout_changes_only_the_requested_properties(self):
        master = {"video": [{"title": ["Talk"], "duration": 2}],
                  "caption_style": {"size": 1.1, "position": .88, "background":"#222222"}}
        variant = framing.adapt(master, "360x640", "auto", {"caption_style":{"position": .63}})
        self.assertEqual(master["caption_style"]["position"], .88)
        self.assertEqual(variant["caption_style"], {"size": 1.1, "position": .63, "background": "#222222"})
        for invalid in (None, {}, {"position": 1.3}, {"text":"rewrite"}, {"keywords":["test"]}):
            with self.assertRaises(ValueError):
                framing.adapt(master, "360x640", "auto", {"caption_style":invalid})

    def test_smooth_edge_test_falls_back_on_a_busy_frame(self):
        im = np.full((160, 240, 3), 30, np.int16)
        im[38:130, 50:190] = 215
        self.assertEqual(auto_frame._bounds(im)[:2], (50 / 240, 190 / 240))
        im[0:2, :40] = 150
        self.assertIsNone(auto_frame._bounds(im))
        im[:] = 100
        self.assertEqual(auto_frame._bounds(im), (0., 1., 0., 1.))

    def test_explicit_blur_keeps_the_sharp_subject_only_once(self):
        src = make_video(self.media_dir / "Wide.mp4")
        out = self.root / "Phone.mp4"
        headless.edit_video(out, video=src, size="320x568", fit="blur", captions=False, check="media")
        # At 2.33 s the moving 80 px square is centred. A recognisable second
        # box used to appear above the inset in the enlarged background.
        im = frame(out, 2.33).astype(float)
        self.assertGreater(im[271:281, 150:170].mean(), 200)
        field = im[:170].mean(axis=2)
        self.assertGreater(field.std(), 1)
        self.assertLess(np.abs(np.diff(field, axis=0)).max(), 10)
        self.assertLess(field.max(), 95)
        self.assertEqual(review.record(out)["timeline"]["frames"], 90)

    def test_blur_extends_dark_colour_and_still_dims_bright_surrounds(self):
        for name, colour in (("night", "#0B1A34"), ("day", "#EDEDED")):
            src = self.media_dir / f"{name}.mp4"
            media.capture([media.ffmpeg(), "-v", "error", "-f", "lavfi", "-i",
                           f"color={colour}:s=320x180:r=24:d=1", "-pix_fmt", "yuv420p", str(src)], check=True)
            out = self.root / f"{name}-post.mp4"
            headless.edit_video(out, video=src, size="320x320", fit="blur", check="media")
            rgb = frame(out, .5).astype(float)
            outside = rgb[15:45].mean(axis=(0,1))
            inside = rgb[125:195].mean(axis=(0,1))
            if name == "night":
                self.assertLess(abs(outside - inside).max(), 9)
                self.assertGreater(outside[0], outside[2]+25)  # OpenCV uses BGR
            else:
                self.assertGreater((inside-outside).min(), 23)

    def test_a_photo_gets_the_same_surround_in_every_format(self):
        levels = {}
        for name, how in (("photo.png", []), ("photo.jpg", ["-q:v", "2"]), ("full.mp4", ["-vf", "scale=out_range=pc,format=yuvj420p"]),
                          ("video.mp4", ["-pix_fmt", "yuv420p"])):
            src = self.media_dir / name
            media.capture([media.ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "color=#C8C4BE:s=320x180:r=24:d=1", *how,
                           *(["-frames:v", "1"] if not name.endswith("mp4") else []), str(src)], check=True)
            shot = {"source": str(src)} if name.endswith("mp4") else {"image": str(src), "duration": .5}
            for kind, edit in (("shot", {"video": [shot]}), ("layer", {"video": [{"color": "#000000", "duration": .5}], "overlays": [
                    {**{k: v for k, v in shot.items() if k != "duration"}, "start": 0, "end": .5, "box": [0, 0, 1, 1], "fit": "auto"}]})):
                out = self.root / f"{kind} {name.replace('.', ' ')}.mp4"
                headless.edit_video(out, timeline={"size": "320x320", "fit": "blur", "captions": False, **edit}, check="media")
                levels[kind, name] = frame(out, .2)[15:45].mean()
        for (kind, name), level in levels.items():
            with self.subTest(kind=kind, source=name):
                self.assertAlmostEqual(level, levels[kind, "video.mp4"], delta=2.5)

    def test_a_drawing_gets_a_surround_as_soft_as_a_png_as_it_does_as_a_jpeg(self):
        drawing, looks = np.full((180, 320, 3), (24, 80, 160), np.uint8), []
        drawing[30:150, 30:170] = 210, 80, 45
        for name in ("drawing.png", "drawing.jpg"):  # with all its colours, and with half of them each way
            Image.fromarray(drawing).save(self.media_dir / name, quality=95)
            out = self.root / f"{name.replace('.', ' ')}.mp4"
            headless.edit_video(out, timeline={"size": "320x568", "video": [
                {"image": str(self.media_dir / name), "duration": .5, "fit": "blur"}], "captions": False}, check="media")
            looks.append(frame(out, .2)[:180].astype(int))
        self.assertLess(np.abs(looks[0] - looks[1]).max(), 12)

    def test_actual_crop_edges_and_sound_on_two_formats(self):
        src = make_video(self.media_dir / "Wide.mp4")
        first = headless.edit_video(self.root / "Landscape.mp4", video=src, cuts=[[.65, 2.4]])
        dest = self.root / "Versions"
        delivered = versions.deliver_versions(first["output"], dest, ["320x568", "320x320"], version=first["version"],
                                               fit="auto", sidecars="none")
        self.assertEqual(delivered["status"], "decoded", delivered)
        self.assertEqual(len(delivered["versions"]), 2)
        for row in delivered["versions"]:
            self.assertEqual(row["frames"], first["frames"])
            self.assertEqual(row["mix"], "pass")
            self.assertTrue(row["same_audio_packets"])
            rec = review.record(row["output"])
            self.assertEqual(rec["request"]["fit"], "auto")
            self.assertNotIn("filters", rec["request"]["video"][0])
            x, y, w, h = rec["timeline"]["video"][0]["auto_window"]
            self.assertTrue(0 <= x < 78 and w < 640 and x+w > 368)
            self.assertEqual((y,h), (0,360))
            for t in (.03,.83,1.68):
                im = frame(row["output"], t)
                self.assertLess(np.ptp(im[:,1].astype(int), axis=0).max(), 12)
                ys, xs = np.where(im[:,:,0] > 170)
                self.assertGreater(len(ys), 900)
                self.assertGreater(xs.min(), 1)
                self.assertLess(xs.max(), im.shape[1]-1)
        self.assertEqual({Path(row["output"]) for row in delivered["versions"]}, set(dest.resolve().iterdir()))

    def test_vertical_source_widens_and_explicit_detail_can_fill_one_shot(self):
        src = self.media_dir / "Portrait.mp4"
        media.capture([media.ffmpeg(), "-v", "error", "-f", "lavfi", "-i",
                       "color=#172538:s=240x426:r=24:d=2,drawbox=x=40:y=112:w=160:h=182:color=white:t=fill",
                       "-c:v", "libx264", "-pix_fmt", "yuv420p", str(src)], check=True)
        layout = {"video":{"0":{"focus":[.5,.5]}}, "overlays":{"0":{"position":"top-right"}}}
        out = self.root / "Wide.mp4"
        title = {"text":"Explore", "last":.7, "background":"none", "position":"top-center"}
        result = headless.edit_video(out, video=src, size="320x180", layout=layout,
                                     cuts=[[0,1],[1,2]], add_text=title)
        self.assertEqual(result["frames"], 48)
        rec = review.record(out)
        a, b = rec["timeline"]["video"]
        self.assertEqual(a["fit"], "crop")
        self.assertIn("auto_window", b)
        self.assertEqual(rec["request"]["overlays"][0]["position"], "top-right")
        self.assertEqual(title["position"], "top-center")
        self.assertIsNone(rec["timeline"]["overlays"][0]["background"])
        im = frame(out, 1.03)
        self.assertGreater(im[90, 160].min(), 221)
        self.assertLess(np.ptp(im[70, :45].astype(int), axis=0).max(), 12)
        with self.assertRaisesRegex(ValueError, "destination size"):
            headless.edit_video(self.root / "No frame.mp4", video=src, layout=layout)
