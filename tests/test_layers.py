"""Titles, logos, name plates and small pictures in another shape of the same edit."""
import io
import shutil
import subprocess
import threading
import urllib.error
from concurrent.futures import CancelledError, ThreadPoolExecutor
from pathlib import Path
from unittest import mock

import numpy as np
from PIL import Image, ImageDraw

from framx import captioning, export, framing, headless, layers, media, panels, render, review, review_frames, timeline
from tests.helpers import SessionTestCase, make_index, make_video


class LayersTest(SessionTestCase):
    def setUp(self):
        super().setUp()
        self.shot = str(make_video(self.media_dir / "Shot.mp4", 2, "640x360"))
        self.plate = self.picture("plate.png", (200, 60), (255, 0, 0, 255))

    def picture(self, name, size, colour, *drawn):
        """A solid picture, or a transparent canvas with a solid part."""
        image = Image.new("RGBA", size, (0, 0, 0, 0) if drawn else colour)
        for part in drawn:
            ImageDraw.Draw(image).rectangle(part, fill=colour)
        image.save(self.media_dir / name)
        return str(self.media_dir / name)

    def laid(self, *overlays, **options):
        return self.reshaped(*overlays, **options)["overlays"]

    def reshaped(self, *overlays, size="360x640", fit="crop", layout=None, change=None, frame="640x360", **request):
        request = {"size": frame, "video": [{"source": self.shot, "focus": [.4, .5]}], "captions": False,
                   "overlays": [{"start": 0, "end": 2, **o} for o in overlays], **request}
        saved = {"request": request, "timeline": timeline.normalize(request), "cues": [], "caption_box": None}
        return framing.adapt({**request, **(change or {})}, size, fit, layout, saved=saved)

    def pixels(self, overlay, size=(360, 640)):
        """[left, top, right, bottom] of a box, in pixels of the frame."""
        x, y, w, h = overlay["box"]
        return [round(v) for v in (x * size[0], y * size[1], (x + w) * size[0], (y + h) * size[1])]

    def test_lower_third_fits_both_rows_and_keeps_the_role_editable(self):
        plate = {"text": "Naomi Reyes\nSenior marine biologist", "style": "lower-third"}
        path = self.root / "Name.mp4"
        headless.edit_video(path, video=self.shot, add_text=plate, check="media", sidecars="none")
        [view] = review.state(str(path))["overlays"]
        self.assertEqual((view["style"], view["position"], view["bold"]), ("lower-third", "bottom-left", True))
        self.assertLess(view["role_scale"], 1)
        self.assertEqual(headless.prepare_edit(path)["timeline"]["overlays"][0]["text"], plate["text"])
        changed = self.root / "Credit.mp4"
        headless.edit_video(changed, video=path, replace_text=["Senior marine biologist", "Field producer"], check="media", sidecars="none")
        [revised] = review.state(str(changed))["overlays"]
        self.assertEqual((revised["text"], revised["style"]), ("Naomi Reyes\nField producer", "lower-third"))
        for size in ("640x360", "360x640", "360x360"):
            sub = [{"start": 0, "end": 2, "text": "What we heard."}]
            n = timeline.normalize(self.reshaped(plate, size=size, subtitles=sub))
            [title] = n["overlays"]
            self.assertEqual(title["position"], "bottom-left")
            self.assertEqual(captioning.title_rows(title, n), plate["text"].splitlines())
            look = captioning.caption_look(n)
            box = captioning.caption_box(n, look, look["rows"])
            y = captioning.text_y(title, n, box)
            bounds = review_frames.title_bounds(n, title, None)
            self.assertTrue(review_frames.fits_at(n, bounds, (captioning.text_anchor(title)[0], y)))
            self.assertLess(y + bounds[-1]/n["size"][1], box[0])
            self.assertIn(r"\b0}Senior marine biologist", captioning.script(n, []))
        name = "Ramona Elizabeth Castro Fernández"
        [only] = self.laid({**plate, "text": name})
        self.assertEqual(only["text"], name)
        phone = timeline.normalize({"size": "360x640", "video": [{"source": self.shot}],
                                    "overlays": [{**plate, "text": "Lee\nHost", "size": .4}]})
        self.assertIsNotNone(review_frames.title_bounds(phone, phone["overlays"][0], None))
        for bad in ({"text": " "}, {"style": "low-third"}):
            with self.assertRaisesRegex(ValueError, "lower-third"):
                timeline.normalize({"video": [{"source": self.shot}], "overlays": [{**plate, **bad}]})

    def test_phone_name_stays_on_the_speaker_above_feed_controls(self):
        clips = [{"image": self.plate}, {"source": self.shot, "in": 0, "out": 2}]
        wide = panels.compose({"clips": clips, "sound": None}, "640x360", 24, None)
        wide["overlays"].append({"text": "Ada Lovelace\nAnalyst", "panel": 1, "style": "lower-third"})
        for written in ([], [{"start": .1, "end": 1.8, "text": "We started with\nthe first signal."}]):
            request = {**wide, "subtitles": written}
            panels.reflow(request)
            saved = {"request": request, "timeline": timeline.normalize(request), "caption_box": None, "cues": []}
            phone = framing.in_size(saved, "360x640", "auto")
            for layout in (phone, panels.arrange(phone, {"order": [1, 0]})):
                n = timeline.normalize(layout)
                _, speaker, name = n["overlays"]
                self.assertEqual(name["panel_box"], speaker["box"])
                _, top, _, height = name["panel_box"]
                look = captioning.caption_look(n)
                box = captioning.caption_box(n, look, look["rows"]) if written else None
                y = captioning.text_y(name, n, box)
                _, above, _, below = review_frames.title_bounds(n, name, None)
                self.assertGreater(y + above/640, top)
                self.assertLess(y + below/640, min(top + height, .74))
                if top:
                    self.assertLess(y + below/640, top + .25*height)
                if box:
                    self.assertTrue(y + below/640 < box[0] or y + above/640 > box[1])

    def test_marks_keep_their_size_and_their_margins(self):
        logo, plate = {"image": self.plate, "box": [.8, .05, .15, .08]}, {"image": self.plate, "box": [.05, .75, .3125, 60/360]}
        inset = {"source": self.shot, "mute": True, "box": [.69, .67, .28, .28]}
        self.assertEqual(self.pixels(self.laid(logo, plate, size="360x360")[1], (360, 360)), [18, 270, 218, 330])
        top, low = (self.pixels(o) for o in self.laid(logo, plate))
        self.assertEqual((top[2] - top[0], 360 - top[2], low[0], low[2] - low[0], low[3] - low[1]), (96, 18, 18, 200, 60))
        self.assertGreaterEqual(top[1], .08 * 640)  # below the names of an app's tabs
        self.assertLessEqual(low[3], round(.74 * 640))  # above its description
        [box] = self.laid(inset)
        self.assertEqual(self.pixels(box)[2:], [round(.88 * 360), round(.74 * 640)])  # beside its buttons
        self.assertEqual(self.laid(logo, plate, size="1280x720"), self.laid(logo, plate, size="640x360"))  # the same shape
        # and back again
        [wide] = self.laid({**plate, "box": [.05, .6, 200/360, 60/640]}, frame="360x640", size="640x360")
        self.assertEqual(self.pixels(wide, (640, 360)), [32, 190, 232, 250])
        # two marks that would now meet keep a gap, and the one nearer to the edge its place
        left, right = (self.pixels(o) for o in self.laid(plate, inset))
        self.assertLessEqual(left[3], right[1])
        self.assertEqual(right[3], round(.74 * 640))

    def test_marks_stay_clear_of_captions_and_padded_edges(self):
        plate = {"image": self.plate, "box": [.05, .6, .3125, 60/360]}
        inset = {"source": self.shot, "mute": True, "box": [.73, .7, .25, .25]}  # beside the captions of the wide frame
        written = [{"start": 0, "end": 2, "text": "Most of the day is spent getting ready."}]
        for size in ((360, 640), (360, 360), (360, 450)):
            name = "%dx%d" % size
            now = timeline.normalize({"size": name, "video": [{"source": self.shot}], "captions": False, "subtitles": written})
            for mark in (plate, inset, {**inset, "box": [.02, .7, .25, .25]}):
                [o] = self.laid(mark, size=name, subtitles=written)
                self.assertLess(self.pixels(o, size)[3], review_frames.captions_top(now, False, None) * size[1], (size, mark))
            for fit in ("pad", "blur"):
                [o] = self.laid({**plate, "box": [.05, .72, .3125, 60/360]}, size=name, fit=fit)
                top, bottom = (edge * size[1] for edge in render.placed_region((640, 360), size, None)[1::2])
                bottom += top
                self.assertFalse(self.pixels(o, size)[1] < bottom - 2 and self.pixels(o, size)[3] > bottom + 2, (size, fit, o))
        # what the captions are drawn on goes with them
        for box, style in ([.15, .79, .7, .1], {}), ([.54, .79, .38, .1], {"area": [.5, .95]}):
            words = {"subtitles": [{"start": 0, "end": 2, "text": "Ready."}], "caption_style": style}
            [o] = self.laid({"image": self.plate, "box": box}, **words)
            look = captioning.caption_look(now := timeline.normalize({"size": "360x640", "video": [{"source": self.shot}], "captions": False, **words}))
            block = captioning.caption_box(now, look, 1)
            self.assertTrue(o["box"][1] < sum(block) / 2 < o["box"][1] + o["box"][3], (o, block))

    def test_a_label_beside_a_product_goes_above_or_below_it(self):
        product = self.media_dir / "Product.mp4"
        subprocess.run([media.ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "color=0x9a9a9a:s=640x360:r=30:d=2,"
                        "drawbox=x=320:y=130:w=220:h=100:color=0x3050c0:t=fill", "-pix_fmt", "yuv420p", str(product)], check=True)
        self.shot = str(product)
        beside, on = {"image": self.plate, "box": [.05, .4, .3125, 60/360]}, {"image": self.plate, "box": [.55, .45, .1, .1]}
        for size in ((360, 640), (360, 360)):
            now = timeline.normalize({"size": "%dx%d" % size, "fit": "auto", "video": [{"source": self.shot}]})
            seen = layers._on_frame((.5, 130 / 360, 540 / 640, 230 / 360), layers.showing(now["video"][0], now, None, None))
            [label] = self.laid(beside, size="%dx%d" % size, fit="auto", video=[{"source": self.shot}])
            self.assertFalse(layers._hit(self.pixels(label, size), seen), (size, label, seen))
            [mark] = self.laid(on, size="%dx%d" % size, fit="auto", video=[{"source": self.shot}])
            self.assertTrue(layers._hit(self.pixels(mark, size), seen), (size, mark, seen))

    def test_layers_drawn_on_one_another_move_together(self):
        plate, name = self.laid({"image": self.plate, "box": [.05, .75, .3125, 60/360]}, {"text": "Rae", "position": [.2, .8], "size": .06})
        self.assertEqual(name.get("size"), .06)
        left, top, *_ = self.pixels(plate)
        self.assertAlmostEqual(name["position"][0] * 360 - left, .2 * 640 - 32, delta=1)
        self.assertAlmostEqual(name["position"][1] * 640 - top, .8 * 360 - 270, delta=1)
        # A corner title keeps its corner, and the mark drawn on it comes along.
        mark, title = self.laid({"image": self.plate, "box": [.03, .05, .1, .1]}, {"text": "Round three", "position": "top-left"})
        self.assertEqual(title["position"], "top-left")
        self.assertAlmostEqual(self.pixels(mark)[1], .12 * 640 - (.12 - .05) * 360, delta=2)
        # Not on screen together: each has its own place.
        plate, name = self.laid({"image": self.plate, "box": [.05, .75, .3125, 60/360], "end": 1},
                                {"text": "Rae", "position": [.2, .8], "size": .06, "start": 1})
        self.assertGreater(name["position"][1] * 640, self.pixels(plate)[1] + 40)

    def test_pictures_side_by_side_stay_a_pair(self):
        """In every shape, also where captions leave little room. Two logos in opposite corners have nothing to do with each other."""
        row, column = ([{"image": self.plate, "box": box} for box in boxes] for boxes in (
            ([.255, .15, .22, .29], [.525, .15, .22, .29]), ([.3, .15, .4, .17], [.3, .34, .4, .17])))
        words = {"subtitles": [{"start": 0, "end": 2, "text": "We left before dawn and drove along the empty coast road"}]}
        for pair, frame, along in ((row, "640x360", 0), (column, "360x640", 1)):
            for size in ((360, 640), (360, 360), (360, 450), (640, 360)):
                for options in ({}, words):
                    first, second = (self.pixels(o, size) for o in self.laid(*pair, size="%dx%d" % size, frame=frame, **options))
                    with self.subTest(size=size, frame=frame, **options):
                        self.assertLess(first[along + 2], second[along])
                        self.assertAlmostEqual(first[1 - along], second[1 - along], delta=1)
                        self.assertAlmostEqual(first[2] - first[0], second[2] - second[0], delta=1)
        logos = self.laid(*({"image": self.plate, "box": [x, .05, .15, .08]} for x in (.05, .8)))
        self.assertEqual([right - left for left, _, right, _ in map(self.pixels, logos)], [96, 96])

    def test_the_part_that_shows_of_a_transparent_picture(self):
        label = self.picture("label.png", (640, 360), (0, 0, 255, 255), (200, 300, 439, 329))
        [o] = self.laid({"image": label, "box": [0, 0, 1, 1]})
        left, top, right, bottom = self.pixels(o)
        self.assertEqual((right - left, bottom - top, left + right), (244, 34, 360))
        self.assertEqual([round(v * side) for v, side in zip(o["region"], (640, 360) * 2)], [198, 298, 244, 34])
        frames = self.media_dir / "frames"
        frames.mkdir()
        for k in range(12):
            self.picture(f"frames/{k:03d}.png", (640, 360), (0, 0, 255, 255), (100 + 5 * k, 300, 200 + 5 * k, 329))
        [o] = self.laid({"sequence": {"pattern": str(frames / "%03d.png"), "start_number": 0, "count": 12, "fps": "6"}, "box": [0, 0, 1, 1]})
        self.assertEqual([round(v * side) for v, side in zip(o["region"], (640, 360) * 2)], [98, 298, 160, 34])
        clip = self.media_dir / "label.mov"
        media.capture([media.ffmpeg(), "-v", "error", "-loop", "1", "-t", "1", "-i", label, "-c:v", "prores_ks", "-profile:v", "4444",
                       "-pix_fmt", "yuva444p10le", str(clip)], check=True)
        [o] = self.laid({"source": str(clip), "mute": True, "box": [0, 0, 1, 1]})
        left, _, right, _ = self.pixels(o)
        self.assertAlmostEqual(right - left, 244, delta=4)

    def cards(self):
        """A picture without a plain edge, one with a plain blue ground, and a clip of the first."""
        halves, slide = (Image.new("RGB", (640, 360), colour) for colour in ((200, 60, 20), (20, 40, 160)))
        halves.paste((240, 220, 60), (0, 0, 300, 200))
        slide.paste((255, 255, 255), (240, 100, 400, 260))
        for name, image in (("halves.png", halves), ("slide.png", slide)):
            image.save(self.media_dir / name)
        clip = self.media_dir / "halves.mp4"
        media.capture([media.ffmpeg(), "-v", "error", "-loop", "1", "-t", "2", "-i", str(self.media_dir / "halves.png"), "-r", "30",
                       "-pix_fmt", "yuv420p", str(clip)], check=True)
        return str(self.media_dir / "halves.png"), str(self.media_dir / "slide.png"), str(clip)

    def test_a_picture_over_the_whole_frame(self):
        halves, slide, clip = self.cards()
        full = lambda **o: {"box": [0, 0, 1, 1], "fade": 0, **o}
        fits = lambda *overlays, **options: [o.get("fit") for o in self.laid(*overlays, **options)]
        ramp = Image.new("RGBA", (640, 360))
        ramp.putalpha(Image.linear_gradient("L").resize((640, 360)))
        ramp.save(self.media_dir / "ramp.png")
        tints = [full(image=self.picture("white.png", (640, 360), (255, 255, 255, 255))), full(image=str(self.media_dir / "ramp.png")),
                 full(image=halves, blend="multiply"), full(image=halves, opacity=.3)]
        for fit in ("crop", "blur", "pad"):
            self.assertEqual(fits(*tints, fit=fit), ["cover"] * 4)
        # A cutaway gets a background of its own unless the shots have bars.
        self.assertEqual(fits(full(image=halves), full(image=slide, fit="cover")), ["auto"] * 2)
        self.assertEqual(fits(full(image=halves), fit="blur"), ["auto"])
        self.assertEqual(fits(full(image=halves), fit="pad"), ["contain"])
        # A clip is cropped around its subject, if the crop can stay where it is.
        cutaway = full(source=clip, mute=True)
        for faces, wanted in (([.7] * 8, {"fit": "cover", "focus": [.75, .5]}), ([.1] * 4 + [.8] * 4, {"fit": "auto"})):
            render._plan.cache_clear()
            with mock.patch("framx.follow.subjects", return_value=[{"faces": [[x, .1, .1, .2]]} for x in faces]):
                for given in ({}, {"fit": "cover"}, {"fit": "auto"}, {"fit": "cover", "focus": [.5, .3]}):
                    [o] = self.laid({**cutaway, **given})
                    self.assertEqual({key: o[key] for key in ("fit", "focus") if key in o}, wanted)
        self.assertEqual(self.laid({**cutaway, "fit": "auto"}, size="1280x720"), self.laid({**cutaway, "fit": "auto"}, size="640x360"))
        # One that a person placed for this size stays.
        self.assertEqual(fits(full(image=halves), layout={"overlays": {"0": {"box": [0, 0, 1, .5]}}}), [None])

    def test_a_graphic_across_the_picture_stays_with_it(self):
        ring = Image.new("RGBA", (640, 360))
        ImageDraw.Draw(ring).ellipse((40, 20, 600, 340), outline=(255, 255, 255, 255), width=3)
        ring.save(self.media_dir / "ring.png")
        layer = {"image": str(self.media_dir / "ring.png"), "box": [0, 0, 1, 1], "fit": "cover", "end": 1}
        shots = [{"source": self.shot, "in": 0, "out": 1, "focus": [.4, .5]}, {"source": self.shot, "in": 1, "out": 2, "focus": [.4, .5]}]
        for fit in ("auto", "blur"):
            tl = self.reshaped(layer, fit=fit, video=shots)
            n = timeline.normalize(tl)
            x, y, across, down = render.placed_region((640, 360), (360, 640), None)
            self.assertEqual((tl["overlays"][0]["fit"], n["video"][0]["fit"]), ("contain", "blur"))
            for value, edge in zip(tl["overlays"][0]["box"], (x, y, across, down)):
                self.assertAlmostEqual(value, edge, places=3)
        self.assertEqual(self.laid(layer)[0]["fit"], "cover")  # a crop asked for cuts both

    def test_a_cutaway_on_its_own_background(self):
        halves, slide, clip = self.cards()
        layer = lambda **o: {"start": .5, "end": 1.5, "box": [0, 0, 1, 1], "fade": 0, "fit": "auto", **o}
        base = {"size": "360x640", "fps": 30, "captions": False, "video": [{"source": self.shot, "focus": [.5, .5]}]}
        shot = lambda movie, at: np.asarray(Image.open(io.BytesIO(media.frames(Path(movie), [at], width=360)[0][1]))).astype(int)
        looks = {}
        for name, o in (("halves", layer(image=halves)), ("slide", layer(image=slide)), ("clip", layer(source=clip, mute=True)),
                        ("graded", layer(source=clip, mute=True, filters="hue=s=0")), ("quick", layer(source=clip, mute=True, speed=1.5, loop=True))):
            tl, movie, part = {**base, "overlays": [o]}, self.root / f"{name}.mp4", self.root / f"{name} part.mp4"
            render.render_timeline(tl, movie)
            render.render_preview(tl, part, [], [30, 31])
            looks[name] = shot(movie, 1)
            self.assertLess(np.abs(looks[name] - shot(part, 0)).mean(), 4, name)
            for outside in (.2, 1.8):
                self.assertGreater(np.abs(looks[name] - shot(movie, outside)).mean(), 20, name)
        self.assertLess(np.abs(looks["slide"][[20, 620]] - (20, 40, 160)).max(), 14)  # its ground goes on
        for name in ("halves", "clip", "quick"):
            top, bottom = looks[name][20].mean(axis=0), looks[name][620].mean(axis=0)
            self.assertGreater(top[0] - top[2], 25, name)  # a blur of its own warm colours
            self.assertGreater(bottom[0] - bottom[2], 25, name)
            self.assertLess(np.abs(looks[name][240, 20:140] - (240, 220, 60)).max(), 30, name)
        self.assertLess(np.ptp(looks["graded"], axis=2).max(), 12)
        # On a plain colour of its own, beside a waveform that reads the sound after all pictures.
        with mock.patch("framx.auto_frame.window", return_value="#204080"):
            tl = {**base, "overlays": [layer(source=clip, mute=True), {"waveform": True, "start": 0, "end": 2, "box": [0, .9, 1, .1]}]}
            render.render_timeline(tl, self.root / "plain.mp4")
        self.assertLess(np.abs(shot(self.root / "plain.mp4", 1)[20] - (32, 64, 128)).max(), 8)
        notes = " ".join(export.notes_for(timeline.normalize({**base, "overlays": [layer(image=halves), layer(source=clip, fit="cover", focus=[.75, .5])]}), None, []))
        self.assertIn("Overlay 1 has a background of its own", notes)
        self.assertNotIn("verlay 2", notes)  # it fills the frame there too
        for wrong, said in (({"fit": "blur"}, '"contain", "cover" or "auto"'), ({"fit": "cover", "focus": [2, .5]}, "focus")):
            with self.assertRaisesRegex(ValueError, said):
                timeline.normalize({**base, "overlays": [layer(image=halves, **wrong)]})

    def test_a_point_set_by_hand_and_black_bars_stay(self):
        *_, clip = self.cards()
        layer = {"source": clip, "box": [0, 0, 1, 1], "fit": "cover"}
        with mock.patch("framx.follow.subjects", return_value=[{"faces": [[.7, .1, .1, .2]]}] * 8):
            for frame, given, kept in (("640x360", [.2, .5], [.2, .5]), ("640x360", [.5, .5], [.75, .5]), ("640x360", None, [.75, .5]),
                                       ("640x640", [.2, .5], [.75, .5])):  # there framx may have chosen it
                [o] = self.laid({**layer, "focus": given}, frame=frame, fit="auto")
                self.assertEqual((o["fit"], o["focus"]), ("cover", kept), (frame, given))
            shots = [{"source": self.shot}, {"source": self.shot, "fit": "pad"}, {"source": self.shot, "fit": "pad", "background": "blur"}]
            for ground, expected in ((None, ["#000000", "blur"]), ("#204060", [None, "blur"])):
                tall = self.reshaped(video=[dict(c) for c in shots], fit=None, **({"background": ground} if ground else {}))
                self.assertEqual([c.get("background") for c in tall["video"][1:]], expected)
                self.assertEqual(tall["background"], ground or "blur")

    def test_b_roll_asked_for_in_chat(self):
        *_, clip = self.cards()
        with mock.patch("framx.follow.subjects", return_value=[{"faces": [[.7, .1, .1, .2]]}] * 8):
            tall, _ = self.edit("Tall.mp4", video=self.shot, size="360x640", overlays={"source": clip, "in": .5, "start": .5, "end": 1.5})
        [o] = review.record(tall["output"])["request"]["overlays"]
        self.assertEqual((o["box"], o["fit"], o["focus"]), ([0, 0, 1, 1], "cover", [.75, .5]))
        [shown] = review.state(tall["output"])["overlays"]  # Studio places its live picture with these
        self.assertEqual((shown["fit"], shown["focus"], shown["picture"]), ("cover", [.75, .5], [640, 360]))
        small, _ = self.edit("Small.mp4", video=self.shot, overlays=[{"source": clip, "start": 0, "end": 1, "box": [.6, .6, .3, .3]},
                                                                      {"image": self.plate, "start": 0, "end": 1}])
        self.assertEqual([o.get("fit") for o in review.record(small["output"])["request"]["overlays"]], [None, None])
        with mock.patch("framx.follow.subjects", side_effect=AssertionError("looked again")):
            again, _ = self.edit("Again.mp4", video=tall["output"], version=tall["version"], replace={"/overlays/0/end": 1.2})
        self.assertEqual(review.record(again["output"])["request"]["overlays"][0]["focus"], [.75, .5])

    def test_both_ends_of_a_moving_layer(self):
        [o] = self.laid({"image": self.plate, "box": {"from": [0, .6, .3125, 60/360], "to": [.05, .6, .3125, 60/360], "during": [0, .5]}})
        self.assertEqual(o["box"]["during"], [0, .5])
        ends = [self.pixels({"box": o["box"][end]}) for end in ("from", "to")]
        self.assertEqual([(end[0], end[2] - end[0]) for end in ends], [(0, 200), (18, 200)])
        self.assertEqual(ends[0][1::2], ends[1][1::2])
        [o] = self.laid({"image": self.plate, "box": {"from": [.05, 0, .3125, 60/360], "to": [.05, .1, .3125, 60/360], "during": [0, .5]}})
        first, last = (self.pixels({"box": o["box"][end]}) for end in ("from", "to"))
        self.assertTrue(first[1] == 0 and last[1] >= .08 * 640, (first, last))  # it comes from the edge and stops below the app's tabs

    def test_what_keeps_its_share_of_the_frame(self):
        halves = [{"source": self.shot, "mute": True, "box": [side, 0, .5, 1]} for side in (0, .5)]
        cards = [{"image": self.plate, "box": [.02 + .33 * k, .3, .3, .4]} for k in range(3)]
        band = {"image": self.plate, "box": [0, .85, 1, .15]}
        for group in (halves, cards, [band, {"text": "News", "position": [.1, .92], "size": .05}]):
            with self.subTest(group):
                self.assertEqual([{key: o[key] for key in given} for given, o in zip(group, self.laid(*group))], group)
        # Places given for the new shape stand, and removing a layer does not mix up the others.
        logo, plate = {"image": self.plate, "box": [.8, .05, .15, .08]}, {"image": self.plate, "box": [.05, .75, .3, .1]}
        own = {**plate, "start": 0, "end": 2, "box": [.1, .5, .3, .1]}
        self.assertEqual(self.laid(logo, plate, change={"overlays": [own]})[0]["box"], own["box"])
        self.assertEqual(self.laid(logo, plate, layout={"overlays": {"1": {"box": [.1, .5, .3, .1]}}})[1]["box"], own["box"])
        moved, title = self.laid(plate, {"text": "Field notes", "position": "top", "size": .06}, size="360x360",
                                 layout={"overlays": {"1": {"position": "bottom-left"}}})
        self.assertEqual(title["position"], "bottom-left")
        self.assertLess(self.pixels(moved, (360, 360))[3], .94 * 360 - .04 * 360)  # and the others make room
        kept = {**plate, "start": 0, "end": 2}
        self.assertEqual(self.laid(logo, plate, change={"overlays": [dict(kept)]})[0], self.laid(plate)[0])

    def test_long_titles_take_two_lines_and_leave_the_app_its_part(self):
        titles = lambda *texts, **options: [o["text"] for text in texts for o in self.laid({"position": "top-left", "size": .08, "text": text}, **options)]
        self.assertEqual(titles("When the water rises", "Short", "Unbreakableheadlineword"),
                         ["When the\nwater rises", "Short", "Unbreakableheadlineword"])
        self.assertEqual(titles("当河水漫过老城区的石桥"), ["当河水漫过\n老城区的石桥"])
        self.assertEqual(titles("When the water rises", size="1280x720"), ["When the water rises"])
        [o] = self.laid({"text": "Field notes", "position": "bottom-left", "size": .06})
        self.assertLess(o["position"][1], .74)
        self.assertAlmostEqual(self.letters(o)[0], .06 * 360, delta=3)
        for y in (.12, .88):  # one that needs another line here stays clear of the edge that it was near
            [o] = self.laid({"text": "The quiet road to the northern coast in winter", "position": [.5, y], "size": .1})
            _, top, _, bottom = self.letters(o)
            self.assertTrue(.07 * 640 < top < bottom < .75 * 640, (y, top, bottom))
        self.assertEqual(self.laid({"text": "Field notes", "position": "bottom-left"}, size="360x360")[0]["position"], "bottom-left")

    def letters(self, title):
        """[left, top, right, bottom] of a title at a point in the tall frame, in pixels."""
        now = timeline.normalize({"size": "360x640", "video": [{"source": self.shot}], "overlays": [title]})
        [bounds] = review_frames.titles_bounds(now, now["overlays"], None)
        return [edge + at for edge, at in zip(bounds, (title["position"][0] * 360, title["position"][1] * 640) * 2)]

    def red(self, movie):
        """The rectangle of the red plate in a rendered frame."""
        picture = np.asarray(Image.open(io.BytesIO(media.frames(Path(movie), [1], width=360)[0][1]))).astype(int)
        ys, xs = np.nonzero((picture[..., 0] > 200) & (picture[..., 1] < 60) & (picture[..., 2] < 60))
        return xs.min(), ys.min(), xs.max() + 1, ys.max() + 1

    def test_an_agent_gets_them_in_every_size(self):
        plate = {"image": self.plate, "start": 0, "end": 2, "box": [.05, .75, .3125, 60/360], "fade": 0}
        wide, _ = self.edit("Wide.mp4", timeline={"size": "640x360", "video": [{"source": self.shot}], "captions": False, "overlays": [plate]})
        for size, options in (("360x640", {}), ("360 x 640", {"fit": "auto"}), ("360X640", {"fit": "blur"})):
            tall, _ = self.edit(f"Tall {len(options)} {options.get('fit')}.mp4", video=wide["output"], size=size, **options)
            left, top, right, bottom = self.red(tall["output"])
            self.assertAlmostEqual(right - left, 200, delta=3)
            self.assertLess(bottom, .75 * 640)
            if options == {"fit": "blur"}:  # auto extends the plain edges of the shot instead
                self.assertLess(bottom, 640 / 2 + 202 / 2)
        self.assertIn("/overlays/0/box", [row["path"] for row in tall["edits"]])
        made = self.agent("deliver_versions", video=wide["output"], directory=str(self.root / "Cuts"), sizes=["1:1"], sidecars="none")
        self.assertEqual(review.record(self.root / "Cuts" / "Wide 1080x1080.mp4")["request"]["overlays"][0]["box"][0], .05)
        self.assertTrue(made)

    def test_a_format_picked_in_the_app_is_laid_out_as_in_chat(self):
        slide = self.picture("slide.png", (640, 360), (240, 240, 240, 255), (80, 60, 560, 300))
        title = {"text": "Low tide at the harbour", "position": "bottom-left", "start": 0, "end": 1}
        wide = self.edit("Wide.mp4", timeline={"size": "640x360", "captions": False, "overlays": [
            title, {"image": self.plate, "start": 0, "end": 2, "box": [.05, .1, .3125, 60/360]}], "video": [
                {"source": self.shot, "out": 1, "zoom": [1.25, 1.25], "focus": [.5, .5]}, {"image": slide, "duration": 1}]})[0]["output"]
        ask = lambda name, movie, **options: self.edit(name, video=movie, **options)[0]["output"]
        layout = lambda movie: {k: review.record(movie)["timeline"][k] for k in ("size", "video", "overlays")}
        tall, cropped = ask("Tall.mp4", wide, size="360x640"), ask("Cropped.mp4", wide, size="360x640", fit="crop")
        self.assertNotEqual(layout(tall), layout(cropped))
        mine = shutil.copy(wide, self.root / "Mine.mp4")
        self.app.clip_url(mine)

        saved = self.studio(wide, settings={"size": "360x640", "fit": None})
        self.assertEqual(layout(wide), layout(tall))
        self.assertEqual(saved["edits"], [{"path": "/size", "before": "640x360", "after": "360x640"}])  # all the user did
        self.studio(wide, settings={"size": "640x360", "fit": None})
        self.assertEqual(layout(wide), layout(ask("Back.mp4", tall, size="640x360")))

        # What the user chose, or placed in that shape, stays.
        placed = {"position": [.5, .3], "size": .05}
        saved = self.studio(mine, settings={"size": "360x640", "fit": "crop"}, overlays=[
            {**title, "i": 0, "layout": placed}, {"i": 1, "start": 0, "end": 2}])
        now, chat = layout(mine), layout(cropped)
        self.assertEqual((now["video"], now["overlays"][0]["position"], now["overlays"][0]["size"], now["overlays"][1]["box"][2:]),
                         (chat["video"], *placed.values(), chat["overlays"][1]["box"][2:]))
        self.assertEqual({row["path"] for row in saved["edits"]}, {"/size", "/overlays/0/position", "/overlays/0/size"})

    def test_the_app_shows_another_format_before_it_is_rendered(self):
        title = {"text": "Low tide at the old harbour", "position": "bottom-left", "size": .08, "start": 0, "end": 1}
        logo = {"image": self.plate, "start": 0, "end": 2, "box": [.05, .1, .3125, 60/360]}
        wide = self.edit("Wide.mp4", timeline={"size": "640x360", "captions": False, "overlays": [title, logo],
                                               "subtitles": [{"text": "报名在周五中午十二点截止", "start": 0, "end": 1}], "video": [
            {"source": self.shot, "out": 1}, {"source": self.shot, "out": 1, "camera": {"from": [.3, .5, 1], "to": [.7, .5, 1.2]}}]})[0]["output"]
        version = self.page(wide)["version"]
        moved = [{**title, "i": 0, "position": [.7, .2]}, {"i": 1, "start": 0, "end": 2}]  # before the format was picked
        body = {"version": version, "note": "", "fixes": [], "clips": [{"i": 0}, {"i": 1}], "overlays": moved,
                "settings": {"size": "360x640", "fit": None, "focus": "follow", "captions": False}}
        for change in ({}, {"layout": {"position": [.4, .6], "size": .06}}):  # then the user puts the title elsewhere
            body = {**body, "overlays": [{**moved[0], **change}, moved[1]]}
            live = self.page(wide, "/layout", body)
            movie = shutil.copy(wide, self.root / f"Saved {len(change)}.mp4")
            self.app.clip_url(movie)
            now = self.page(movie, "/save", {**body, "version": self.page(movie)["version"]})["state"]
            for key in ("text", "position", "anchor", "text_size"):
                self.assertEqual(live["overlays"][0][key], now["overlays"][0][key])
            self.assertEqual(live["caption_look"]["breaks"]["报名在周五中午十二点截止"].count("\n"), 1)
            self.assertEqual(live["overlays"][1]["box"], now["overlays"][1]["box"])
            self.assertEqual({**live["caption_look"], "places": []}, now["caption_look"])
            if change:
                self.assertEqual((live["overlays"][0]["position"], live["overlays"][0]["size"]), ([.4, .6], .06))
            rec = review.record(movie)["timeline"]
            part, place = layers.showing(rec["video"][0], rec, None)
            view, camera = live["clips"]
            np.testing.assert_allclose([view["part"][0] + view["part"][2], view["place"][3] * 640], [part[2], place[3] - place[1]], atol=1e-6)
            self.assertEqual((camera["camera"]["from"], camera["camera"]["to"]), ([.3, .5, 1], [.7, .5, 1.2]))  # the page moves that one

    def test_another_first_shot_leaves_the_frame_and_its_rate_alone(self):
        tall = str(make_video(self.media_dir / "Tall.mp4", 2, "360x640", fps=24))
        wide = self.edit("Wide.mp4", timeline={"captions": False, "video": [{"source": self.shot, "out": 1}, {"source": tall, "out": 1}],
                                               "overlays": [{"image": self.plate, "start": 0, "end": 1, "box": [.05, .1, .3125, 60/360]}]})[0]["output"]
        logo = lambda *order: self.page(wide, "/layout", {"clips": [{"i": i} for i in order], "overlays": [{"i": 0, "start": 0, "end": 1}],
                                                         "settings": {"size": "360x640"}})["overlays"][0]["box"]
        self.assertEqual(logo(1, 0), logo(0, 1))
        self.studio(wide, clips=[{"i": 1}], settings={"size": "640x360"})
        now = review.record(wide)["timeline"]
        self.assertEqual((now["size"], now["fps"]), ([640, 360], "30"))

    def test_the_app_knows_which_part_of_its_file_each_saved_shot_shows(self):
        gone, half = Path(shutil.copy(self.shot, self.media_dir / "Gone.mp4")), [.25, 0, .5, 1]
        part = {"source": self.shot, "out": .5, "region": [.2, .1, .5, .5], "zoom": [1, 1.5], "focus": [.3, .6]}
        movie = self.edit("Saved.mp4", timeline={"size": "640x360", "captions": False, "video": [
            part, {"source": self.shot, "out": .5, "region": half, "fit": "blur"}, {"source": self.shot, "out": .5, "filters": "hue=s=0"},
            {"source": str(gone), "out": .5}], "overlays": [{"image": self.plate, "region": half, "box": [.1, .1, .2, .1]}]})[0]["output"]
        gone.unlink()
        now, whole = self.page(movie), [0, 0, 1, 1]
        self.assertEqual([clip.get("view") for clip in now["clips"]], [
            {"part": whole, "place": whole, "within": part["region"], "zoom": part["zoom"], "about": part["focus"], "around": "#000000"},
            {"part": whole, "place": half, "within": half, "around": "blur"}, None, None])
        plate = now["overlays"][0]
        self.assertEqual((plate["region"], plate["picture"], plate.get("filtered")), (half, [200, 60], None))

    def test_the_app_draws_around_each_shot_what_the_movie_does(self):
        half = {"source": self.shot, "out": .5}
        wide = self.edit("Wide.mp4", timeline={"size": "640x360", "captions": False, "subtitles": [{"text": "At noon", "start": 0, "end": 1.5}],
                                               "video": [half, {**half, "focus": [[.3, .5], [.7, .5]]}, {**half, "caption_safe": True}]})[0]["output"]
        body = {"version": self.page(wide)["version"], "clips": [{"i": k} for k in range(3)], "settings": {"size": "360x640", "fit": "blur"}}
        plain, split, slide = self.page(wide, "/layout", body)["clips"]
        self.assertEqual((plain["around"], plain["outer"], split, slide["around"]), ("blur", "vertical", None, "#000000"))

    def test_the_app_shows_the_speech_captions_of_another_format(self):
        words = "Low tide uncovers the old harbour wall twice a day.".split()
        talk = make_video(self.media_dir / "Talk.mp4")
        make_index(talk, [{"w": w, "s": at, "e": at + .2, "on": at, "off": at + .2, "cut_after": at + .22, "cut_db": -60, "p": 1}
                          for w, at in zip(words, np.arange(.1, 3, .25).tolist())])
        wide = self.edit("Talk cut.mp4", timeline={"size": "640x360", "captions": True, "video": [{"source": str(talk)}]})[0]["output"]
        before = self.page(wide)
        body = {"version": before["version"], "note": "", "clips": [{"i": 0}], "overlays": [], "fixes": [{"source": str(talk), "k": 5, "text": "harbor"}],
                "settings": {"size": "360x640", "fit": None, "captions": True}}
        live, now = self.page(wide, "/layout", body)["cues"], self.page(wide, "/save", body)["state"]["cues"]
        self.assertEqual([line[:3] for line in live], now)
        self.assertNotEqual([line[2] for line in now], [line[2].replace("harbour", "harbor") for line in before["cues"]])
        self.assertEqual([word["w"] for line in live for word in line[3]], [w.replace("harbour", "harbor") for w in words])

    def test_a_newer_draft_ends_the_layout_of_the_one_before(self):
        wide = self.edit("Wide.mp4", timeline={"size": "640x360", "captions": False, "video": [{"source": self.shot}]})[0]["output"]
        body = {"version": self.page(wide)["version"], "clips": [{"i": 0}], "settings": {"size": "360x640"}}
        started, ends = threading.Event(), []

        def lay_out(output, body, ended):
            ends.append(ended)
            if len(ends) == 1:
                started.set()
                self.assertTrue(ended.wait(10))
                raise CancelledError
            return {"clips": [], "overlays": []}
        with mock.patch("framx.review.layout", lay_out), ThreadPoolExecutor() as pool:
            first = pool.submit(self.page, wide, "/layout", body)
            self.assertTrue(started.wait(10))
            self.assertEqual(self.page(wide, "/layout", {**body, "settings": {"size": "360x360"}})["clips"], [])
            with self.assertRaises(urllib.error.HTTPError):
                first.result()
        self.assertFalse(ends[1].is_set())

    def test_of_two_titles_in_one_place_the_second_goes_by_its_own_words(self):
        first, second = ({"text": text, "position": [.3, .2], "size": size} for text, size in (("The storm came in", .12), ("At sea", .05)))
        self.assertEqual(self.laid(first, second, change={"overlays": [{**second, "start": 0, "end": 2}]}), self.laid(second))

    def test_an_unreadable_picture_keeps_its_box(self):
        self.assertIsNone(layers._visible({"kind": "media", "alpha": True, "fit": "contain", "still": True, "path": "/none.png"}, {}, (640, 360)))
