"""How a crop fills a narrower frame: what it keeps in view, when it widens, when it moves and what the check says about it."""
import json
import subprocess
import unittest
from unittest import mock

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from framx import crop_checks, film, follow, headless, media, render, screen_text, timeline
from tests.helpers import IsolatedTestCase, make_recording

FILLS = .316  # the share of a 16:9 picture's width that fills a 9:16 frame


def face(x, w=.08):
    return [x - w / 2, .3, w, .2]


def body(x, w, h):
    return [x - w / 2, .95 - h, w, h, .7]


def plan(*looks, cuts=()):
    """Where the window's centre goes for a clip Vision looked at, how wide it is and how often it cuts someone."""
    keys, window, lost = follow.plan(list(looks), FILLS, cuts)
    at = np.interp(np.arange(len(looks)) / follow.FPS, *zip(*keys))
    return np.clip(at, window / 2, 1 - window / 2), window, lost


class TestFilling(unittest.TestCase):

    def assert_shows(self, looks, spans):
        at, window, _ = plan(*looks)
        for x, (left, right) in zip(at, spans):
            self.assertLessEqual(x - window / 2, left)
            self.assertGreaterEqual(x + window / 2, right)
        return window

    def test_a_speaker_fills_the_frame_with_the_face_in_the_middle(self):
        close = {"people": [body(.55, .6, .9)], "faces": [face(.4)]}  # shoulders wider than the window, to one side
        at, window, lost = plan(*[close] * 12)
        self.assertEqual((window, lost), (FILLS, 0))
        self.assertTrue(np.allclose(at, .4))
        away = {"people": [body(.6, .36, .9)]}  # no face to see: the arms may touch the edges
        self.assertEqual(plan(*[away] * 12)[1], FILLS)

    def test_two_people_stay_in_view_and_a_crowd_does_not_shrink(self):
        two = lambda *faces: [{"faces": [face(x) for x in faces]}] * 12
        self.assertEqual(self.assert_shows(two(.45, .6), [(.41, .64)] * 12), FILLS)
        self.assertLess(self.assert_shows(two(.2, .7), [(.16, .74)] * 12), .8)
        self.assertLess(self.assert_shows([{"people": [body(.2, .2, .6), body(.7, .2, .6)]}] * 12, [(.14, .76)] * 12), .7)
        at, window, _ = plan(*two(.1, .3, .6, .9))
        self.assertEqual(window, FILLS)
        self.assertTrue(np.allclose(at, .45))
        self.assertEqual(plan(*[{"faces": [face(.5, .1), face(.9, .04)]}] * 12)[1], FILLS)  # someone far behind

    def test_passers_by_and_a_wrong_look_do_not_shrink_the_picture(self):
        street = {"people": [body(.1, .06, .3), body(.9, .06, .3)], "salient": [[.2, .1, .7, .8]]}
        at, window, _ = plan(*[street] * 12)
        self.assertEqual(window, FILLS)
        self.assertTrue(np.allclose(at, .55))
        at, window, _ = plan(*[{"faces": [face(.4)]}] * 6, {"faces": [face(.4), face(.95)]}, *[{"faces": [face(.4)]}] * 6)
        self.assertEqual(window, FILLS)
        self.assertTrue(np.allclose(at, .4))

    def test_slides_and_captions_in_the_picture_stay_whole(self):
        speaker = {"faces": [face(.64)]}
        self.assertEqual(plan(*[{**speaker, "screen": True}] * 12)[1], 1)
        self.assertLess(self.assert_shows([{**speaker, "text": [.25, .75]}] * 12, [(.25, .75)] * 12), .7)
        short = [{**speaker, "text": [.4, .6]}] * 12
        self.assertEqual(self.assert_shows(short, [(.4, .68)] * 12), FILLS)

    def test_a_title_in_a_long_shot_is_never_cut(self):
        speaker, title = {"faces": [face(.5)]}, {"faces": [face(.5)], "text": [.2, .8]}
        shown = [speaker] * 40 + [title] * 8 + [speaker] * 40  # two of 22 seconds
        self.assert_shows(shown, [(.46, .54)] * 40 + [(.2, .8)] * 8 + [(.46, .54)] * 40)
        self.assertEqual(plan(*[speaker] * 40, *[title] * 4, *[speaker] * 40)[1], FILLS)  # read once, so probably not one

    def test_a_view_is_held_still_and_a_runner_is_followed(self):
        drifting = [{"salient": [[.1 + .1 * np.sin(k), .1, .7, .8]]} for k in range(20)]
        self.assertEqual(np.ptp(plan(*drifting)[0]), 0)
        way = np.linspace(.15, .85, 20)
        at, window, lost = plan(*({"faces": [face(x)]} for x in way))
        self.assertEqual((window, lost), (FILLS, 0))
        self.assertGreater(np.ptp(at), .4)
        self.assertLessEqual(np.abs(np.diff(at)).max(), follow.SPEED * FILLS / follow.FPS + 1e-9)
        sides = [{"faces": [face(.2)]}] * 8 + [{"faces": [face(.8)]}] * 8
        at, window, lost = plan(*sides, cuts=[2])
        self.assertEqual((window, lost), (FILLS, 0))
        self.assertTrue(np.allclose(at, [.2] * 8 + [.8] * 8, atol=.01))
        self.assertGreater(plan(*sides * 3)[1], FILLS)  # without cuts, too fast to follow

    def test_the_name_on_a_product_stays_whole(self):
        def turning(left, right, sides=(.15, .8), height=.1, **more):
            """A product with a name on it that goes across the picture, read twice a second beside smaller print."""
            thing = {"salient": [[sides[0], .1, sides[1] - sides[0], .85]] if sides else [], **more}
            return [{**thing, **({"names": [[x, .7, .14, height], [.2, .82, .05, .04]]} if k % 2 == 0 else {})}
                    for k, x in enumerate(np.linspace(left, right, 13))]

        for left, right, more in ((.46, .6, {}), (.62, .66, {}), (.46, .6, {"height": .05}), (.55, .58, {"sides": None})):  # nothing else there
            self.assertEqual(self.assert_shows(turning(left, right, **more), [(left, right + .14)] * 13), FILLS)
        self.assertEqual(np.ptp(plan(*turning(.46, .6))[0]), 0)  # one place for the whole shot
        for why, centre, looks in (("whole already", .475, turning(.4, .45)), ("goes too far", .475, turning(.35, .6)),
                                   ("beside the product", .3, turning(.44, .45, (.1, .5))), ("at the cost of the product", .3, turning(.41, .42, (.1, .5))),
                                   ("a sign in a view", .5, turning(.55, .6, (.02, .97))),
                                   ("behind someone", .3, turning(.46, .6, faces=[face(.3)]))):
            with self.subTest(why):
                self.assertTrue(np.allclose(plan(*looks)[0], centre), plan(*looks)[0])
        sign = [{**look, "names": look.get("names", [])[:k < 2]} for k, look in enumerate(turning(.46, .6))]
        self.assertTrue(np.allclose(plan(*sign)[0], .475))  # seen for a moment


class TestFilledMovies(IsolatedTestCase):

    def still(self, name, picture):
        """A two-second video of one picture."""
        path = self.media_dir / name
        picture.save(path.with_suffix(".png"))
        subprocess.run([media.ffmpeg(), "-v", "error", "-loop", "1", "-i", str(path.with_suffix(".png")), "-t", "2", "-r", "30",
                        "-pix_fmt", "yuv420p", str(path)], check=True)
        return str(path)

    def test_slides_and_titles_are_told_from_footage(self):
        slide = Image.new("RGB", (1280, 720), "white")
        pen, large, small = ImageDraw.Draw(slide), ImageFont.load_default(64), ImageFont.load_default(40)
        pen.text((80, 70), "Weather report for the harbor", fill="black", font=large)
        for k in range(5):
            pen.text((110, 210 + 85 * k), "- The tide rises before the storm arrives", fill="black", font=small)
        rng = np.random.default_rng(3)
        ground = np.linspace((40, 60, 90), (150, 120, 80), 720)[:, None] + rng.normal(0, 14, (720, 1280, 3))
        view = Image.fromarray(ground.clip(0, 255).astype(np.uint8))
        titled = view.copy()
        ImageDraw.Draw(titled).text((640, 360), "The long way home", fill="white", font=ImageFont.load_default(90), anchor="mm")
        shots = [self.still(name, picture) for name, picture in (("slide.mp4", slide), ("view.mp4", view), ("titled.mp4", titled))]
        made = headless.edit_video(self.root / "tall.mp4", timeline={"size": "270x480", "captions": False, "video": [
            {"source": shot} for shot in shots]})
        n = json.loads(render.record_path(made["output"]).read_text())["timeline"]
        windows = [render.follow_plan(c, n["size"])[2] for c in n["video"]]
        self.assertEqual((windows[0], round(windows[1], 3)), (1, FILLS))
        self.assertTrue(ImageDraw.Draw(titled).textlength("The long way home", ImageFont.load_default(90)) / 1280 < windows[2] < 1)
        told = [x for x in made["notes"] if "of the frame's height" in x]
        self.assertEqual([x[:x.index(" at ")] for x in told],
                         ["Shot 1 shows the whole picture", f"Shot 3 shows {windows[2]:.0%} of the picture's width"])
        card, sign, page, font = Image.new("RGB", (1280, 720)), view.copy(), view.copy(), ImageFont.load_default(80)
        ImageDraw.Draw(card).ellipse((480, 200, 800, 520), fill=(230, 225, 200))  # the moon at night
        for x, y in rng.integers(0, (1280, 720), (160, 2)).tolist():
            ImageDraw.Draw(card).ellipse((x - 2, y - 2, x + 2, y + 2), fill="white")
        for picture in (card, sign):  # two lines that are more than half as wide as the picture, one to the left and one to the right
            ImageDraw.Draw(picture).text((50, 110), "The long way home", fill="white", font=font)
            ImageDraw.Draw(picture).text((1230, 460), "Seven days by the sea", fill="white", font=font, anchor="ra")
        for k in range(10):
            ImageDraw.Draw(page).text((90, 60 + 60 * k), f"{k + 11} Harbor street", fill="white", font=small)
        [title], [other], [lines] = (follow.subjects(self.still(f"{name}.mp4", picture), 0, .3)[:1] for name, picture in
                                     (("card", card), ("sign", sign), ("page", page)))
        self.assertEqual([look["screen"] for look in (title, other, lines)], [False, False, True])
        np.testing.assert_allclose(title["text"], [50 / 1280 - .01, 1230 / 1280 + .01], atol=.015)
        self.assertEqual(other["text"], [])

    def test_a_name_plate_in_a_shot_stays_whole(self):
        rng = np.random.default_rng(3)
        ground = Image.fromarray((np.linspace((40, 60, 90), (150, 120, 80), 720)[:, None] + rng.normal(0, 14, (720, 1280, 3))).clip(0, 255).astype(np.uint8))

        def crop(name, top, left=150, sides=(0, 0, 1, 1)):
            """The crop to 9:16 around a face in the middle, with a name at this height, and where the name is, in shares of the picture."""
            picture, large, small = ground.copy(), ImageFont.load_default(46), ImageFont.load_default(30)
            pen = ImageDraw.Draw(picture)
            pen.rectangle((left - 24, top - 14, left + 420, top + 108), fill=(20, 110, 70))
            pen.text((left, top), "Marina Oduya", fill="white", font=large)
            pen.text((left, top + 58), "Harbor pilot, Port of Rotterdam", fill="white", font=small)
            clip = {"source": self.still(f"{name}.mp4", picture), **({"region": list(sides)} if sides != (0, 0, 1, 1) else {})}
            with mock.patch.object(follow, "subjects", return_value=[{"faces": [face(.5)]}] * 8):
                [c] = timeline.normalize({"size": "270x480", "video": [clip]})["video"]
                keys, native, window = render.follow_plan(c, (270, 480))
            ends = [left / 1280, (left + pen.textlength("Harbor pilot, Port of Rotterdam", small)) / 1280]
            at, spot = np.interp(1, *zip(*keys)), [(x - sides[0]) / sides[2] for x in ends]
            return at - window / 2 <= spot[0] and at + window / 2 >= spot[1], window > native + .01

        self.assertEqual(crop("plate", 540), (True, True))
        self.assertEqual(crop("part of the picture", 540, 250, (.1, 0, .8, 1)), (True, True))
        for why, top, left in (("a sign or a score", 60, 150), ("beside the crop", 540, 860)):
            with self.subTest(why):
                self.assertEqual(crop(why, top, left), (False, False))

    def test_a_long_clip_is_read_only_where_its_picture_is_cropped(self):
        talk = self.still("talk.mp4", Image.new("RGB", (1280, 720)))
        for look, cropped in (({"screen": True}, False), ({"faces": [face(.5)]}, True)):
            render._plan.cache_clear()
            with (mock.patch.object(follow, "subjects", return_value=[look] * 160), mock.patch.object(film, "cuts", return_value=[]),
                  mock.patch.object(screen_text, "plates", return_value=[]) as plates):
                self.assertEqual(render._plan(talk, 0, 40, (270, 480), 0, kept=(0, 0, 1, 1))[2] < 1, cropped)
            self.assertEqual(plates.called, cropped)

    def test_the_name_on_a_product_is_read_without_the_lamp_beside_it(self):
        rng = np.random.default_rng(3)
        colours = lambda *ends: Image.fromarray((np.linspace(*ends, 720)[:, None] + rng.normal(0, 12, (720, 1280, 3))).clip(0, 255).astype(np.uint8))
        radio, body, font = colours((40, 60, 90), (150, 120, 80)), Image.new("L", (1280, 720)), ImageFont.load_default(90)
        ImageDraw.Draw(body).rounded_rectangle((180, 90, 1120, 660), 60, fill=255)
        radio.paste(colours((236, 120, 60), (180, 60, 20)), mask=body)
        pen = ImageDraw.Draw(radio)
        pen.text((700, 480), "mono", fill="white", font=font)
        end = 700 + pen.textlength("mono", font)
        pen.ellipse((end + 34, 508, end + 84, 558), outline="white", width=10)  # Vision reads it as an o
        looks = follow.subjects(self.still("radio.mp4", radio), 0, 2)
        [[left, _, across, _]] = looks[0]["names"]
        np.testing.assert_allclose([left, left + across], [700 / 1280, end / 1280], atol=.015)
        self.assertEqual(["names" in look for look in looks], [True, False] * 4)

    def test_the_check_names_a_subject_that_a_followed_crop_loses(self):
        talk = make_recording(self.media_dir / "talk.mp4")
        looks = [{"faces": [face(.95 if 40 <= k < 48 else .3)]} for k in range(80)]
        tall = {"size": "90x160", "captions": False, "video": [{"source": str(talk), "in": 0, "out": 20}]}
        with mock.patch("framx.follow.subjects", return_value=looks):
            render.render_timeline(tall, self.root / "runs.mp4")
            rec = json.loads(render.record_path(self.root / "runs.mp4").read_text())
            found = crop_checks.framing(self.root / "runs.mp4", rec)
        self.assertEqual([x["facts"]["side"] for x in found], ["right", "left"])  # on the way there, and on the way back
        self.assertTrue(all(10 <= x["at"] < x["end"] < 14 for x in found), found)
        crowd = [{"faces": [face(x) for x in (.05, .3, .5, .7, .95)]}] * 80
        with mock.patch("framx.follow.subjects", return_value=crowd):
            render.render_timeline(tall, self.root / "crowd.mp4")
            rec = json.loads(render.record_path(self.root / "crowd.mp4").read_text())
            self.assertEqual(crop_checks.framing(self.root / "crowd.mp4", rec), [])
