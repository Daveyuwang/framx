"""Titles, logos, name plates and small pictures in another shape of the same edit."""
import io
import subprocess
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from framx import framing, layers, media, render, review, review_frames, timeline
from tests.helpers import SessionTestCase, make_video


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

    def laid(self, *overlays, size="360x640", fit="crop", layout=None, change=None, frame="640x360", **request):
        request = {"size": frame, "video": [{"source": self.shot, "focus": [.5, .5]}], "captions": False,
                   "overlays": [{"start": 0, "end": 2, **o} for o in overlays], **request}
        saved = {"request": request, "timeline": timeline.normalize(request), "cues": [], "caption_box": None}
        return framing.adapt({**request, **(change or {})}, size, fit, layout, saved=saved)["overlays"]

    def pixels(self, overlay, size=(360, 640)):
        """[left, top, right, bottom] of a box, in pixels of the frame."""
        x, y, w, h = overlay["box"]
        return [round(v) for v in (x * size[0], y * size[1], (x + w) * size[0], (y + h) * size[1])]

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
        written = [{"start": 0, "end": 2, "text": "Most of the day is spent getting ready."}]
        for size in ((360, 640), (360, 360), (360, 450)):
            name = "%dx%d" % size
            [o] = self.laid(plate, size=name, subtitles=written)
            now = timeline.normalize({"size": name, "video": [{"source": self.shot}], "captions": False, "subtitles": written})
            self.assertLess(self.pixels(o, size)[3], review_frames.captions_top(now, False, None) * size[1])
            for fit in ("pad", "blur"):
                [o] = self.laid({**plate, "box": [.05, .72, .3125, 60/360]}, size=name, fit=fit)
                top, bottom = (edge * size[1] for edge in render.placed_region((640, 360), size, None)[1::2])
                bottom += top
                self.assertFalse(self.pixels(o, size)[1] < bottom - 2 and self.pixels(o, size)[3] > bottom + 2, (size, fit, o))
        # what the captions are drawn on goes with them
        backing = {"image": self.plate, "box": [.15, .79, .7, .1]}
        [o] = self.laid(backing, subtitles=[{"start": 0, "end": 2, "text": "Ready."}])
        look = render.caption_look(now := timeline.normalize({"size": "360x640", "video": [{"source": self.shot}], "captions": False,
                                                              "subtitles": [{"start": 0, "end": 2, "text": "Ready."}]}))
        block = render.caption_box(now, look, 1)
        self.assertTrue(o["box"][1] < sum(block) / 2 < o["box"][1] + o["box"][3], (o, block))

    def test_a_label_beside_a_product_goes_above_or_below_it(self):
        product = self.media_dir / "Product.mp4"
        subprocess.run([media.ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "color=0x9a9a9a:s=640x360:r=30:d=2,"
                        "drawbox=x=320:y=130:w=220:h=100:color=0x3050c0:t=fill", "-pix_fmt", "yuv420p", str(product)], check=True)
        self.shot = str(product)
        beside, on = {"image": self.plate, "box": [.05, .4, .3125, 60/360]}, {"image": self.plate, "box": [.55, .45, .1, .1]}
        for size in ((360, 640), (360, 360)):
            now = timeline.normalize({"size": "%dx%d" % size, "fit": "auto", "video": [{"source": self.shot}]})
            seen = layers._on_frame((.5, 130 / 360, 540 / 640, 230 / 360), layers._shown(now["video"][0], now, None, None))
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
        # An opaque one over the whole frame is a cutaway.
        [o] = self.laid({"image": self.picture("whole.png", (640, 360), (0, 0, 255, 255)), "box": [0, 0, 1, 1]})
        self.assertEqual((o["box"], o.get("region")), ([0, 0, 1, 1], None))

    def test_both_ends_of_a_moving_layer(self):
        [o] = self.laid({"image": self.plate, "box": {"from": [0, .6, .3125, 60/360], "to": [.05, .6, .3125, 60/360], "during": [0, .5]}})
        self.assertEqual(o["box"]["during"], [0, .5])
        ends = [self.pixels({"box": o["box"][end]}) for end in ("from", "to")]
        self.assertEqual([(end[0], end[2] - end[0]) for end in ends], [(0, 200), (18, 200)])
        self.assertEqual(ends[0][1::2], ends[1][1::2])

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
        x, y = o["position"]
        self.assertLess(y, .74)
        [bounds] = review_frames.titles_bounds(now := timeline.normalize({"size": "360x640", "video": [{"source": self.shot}],
                                                                          "overlays": [o]}), now["overlays"], None)
        self.assertAlmostEqual(x * 360 + bounds[0], .06 * 360, delta=3)
        self.assertEqual(self.laid({"text": "Field notes", "position": "bottom-left"}, size="360x360")[0]["position"], "bottom-left")

    def red(self, movie):
        """The rectangle of the red plate in a rendered frame."""
        picture = np.asarray(Image.open(io.BytesIO(media.frames(Path(movie), [1], width=360)[0][1]))).astype(int)
        ys, xs = np.nonzero((picture[..., 0] > 200) & (picture[..., 1] < 60) & (picture[..., 2] < 60))
        return xs.min(), ys.min(), xs.max() + 1, ys.max() + 1

    def test_an_agent_gets_them_in_every_size(self):
        plate = {"image": self.plate, "start": 0, "end": 2, "box": [.05, .75, .3125, 60/360], "fade": 0}
        wide, _ = self.edit("Wide.mp4", timeline={"size": "640x360", "video": [{"source": self.shot}], "captions": False, "overlays": [plate]})
        for options in ({}, {"fit": "auto"}, {"fit": "blur"}):
            tall, _ = self.edit(f"Tall {len(options)} {options.get('fit')}.mp4", video=wide["output"], size="360x640", **options)
            left, top, right, bottom = self.red(tall["output"])
            self.assertAlmostEqual(right - left, 200, delta=3)
            self.assertLess(bottom, .75 * 640)
            if options != {"fit": "auto"}:  # the shot leaves bars: a slide stays whole in a crop as well
                self.assertLess(bottom, 640 / 2 + 202 / 2)
        self.assertIn("/overlays/0/box", [row["path"] for row in tall["edits"]])
        made = self.agent("deliver_versions", video=wide["output"], directory=str(self.root / "Cuts"), sizes=["1:1"], sidecars="none")
        self.assertEqual(review.record(self.root / "Cuts" / "Wide 1080x1080.mp4")["request"]["overlays"][0]["box"][0], .05)
        self.assertTrue(made)

    def test_an_unreadable_picture_keeps_its_box(self):
        self.assertIsNone(layers._visible({"kind": "media", "alpha": True, "fit": "contain", "still": True, "path": "/none.png"}, {}))
