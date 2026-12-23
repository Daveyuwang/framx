"""A finished film without an edit, laid out in another shape: framed shot by shot, without its black bars, its text whole."""
from fractions import Fraction
import io
import subprocess
from unittest import mock

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from framx import auto_frame, film, follow, media, render, review, screen_text, timeline
from tests.helpers import SessionTestCase

TALL = "360x640"


def view(seed, size=(320, 180)):
    """Blobs of colour under grain that look like no other seed's."""
    rng = np.random.default_rng(seed)
    blobs = Image.fromarray(rng.integers(50, 190, (4, 7, 3)).astype(np.uint8)).resize(size, Image.Resampling.BICUBIC)
    return (np.asarray(blobs) + rng.normal(0, 12, (*size[::-1], 1))).clip(24, 215).astype(np.uint8)


def barred(picture, high=24):
    picture = picture.copy()
    picture[:high] = picture[-high:] = 0
    return picture


class FilmTests(SessionTestCase):

    def film(self, name, *shots, rate=30):
        """A film of (picture, frames) with a rising tone. Its light flickers a little, so no frame is a copy of the last."""
        path = self.media_dir / f"{name}.mp4"
        height, width = shots[0][0].shape[:2]
        with subprocess.Popen([media.ffmpeg(), "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{width}x{height}", "-r", str(rate),
                               "-i", "-", "-f", "lavfi", "-i", "aevalsrc='.3*sin(2*PI*(200+30*t)*t)':s=48000", "-shortest", "-preset", "ultrafast",
                               "-crf", "14", "-pix_fmt", "yuv420p", str(path)], stdin=subprocess.PIPE) as coder:
            for k, picture in enumerate(picture for picture, frames in shots for _ in range(frames)):
                coder.stdin.write((picture * (1 - k % 4 / 60)).astype(np.uint8).tobytes())
        return path

    def test_a_shot_starts_on_the_first_picture_after_a_cut(self):
        """Not at a flash, in a fast move or in black, which stays with the shot before it."""
        black, flash = np.zeros((180, 320, 3), np.uint8), (view(1) * .5 + 120).astype(np.uint8)
        fast = np.concatenate([view(4)] * 2, axis=1)
        path = self.film("cuts", (black, 9), (view(1), 40), (flash, 1), (view(1), 30), (view(2), 25), (black, 6), (view(3), 31),
                         *((fast[:, 6 * k:6 * k + 320], 1) for k in range(40)))
        cuts = [80, 111, 142]
        self.assertEqual([k for k, _ in film.shots(path, 0, 182 / 30, 30)], [0, *cuts])
        for rate in (25, Fraction(30000, 1001), 60):  # counted on the clock of the movie that shows it
            shown = media.shown(path, 0, np.arange(int(6 * rate)), rate)
            self.assertEqual([k for k, _ in film.shots(path, 0, 6, rate)], [0, *(int(np.argmax(shown >= cut)) for cut in cuts)])

    def test_black_bars_go_where_nothing_stands_in_them(self):
        subtitled = barred(view(3))
        subtitled[162:172, 100:220] = 255
        path = self.film("wide", (barred(view(1)), 30), (view(2), 20), (subtitled, 30), (barred(view(4)), 30), (barred(view(5)), 30))
        regions = [region for _, region in film.shots(path, 0, 140 / 30, 30)]
        self.assertEqual([bool(region) for region in regions], [True, False, False, True, True])
        np.testing.assert_allclose(regions[0], [0, 24 / 180, 1, 132 / 180], atol=.02)
        self.assertGreater(regions[0][1], 24 / 180 - 1e-5)  # no black row is left
        logo = np.zeros((180, 320, 3), np.uint8)
        logo[70:110, 130:190] = 255
        self.assertEqual(film.shots(self.film("logo", (logo, 30)), 0, 1, 30), [(0, None)])
        few = [(barred(view(k)) if k in (3, 9, 14) else view(k), 12) for k in range(20)]  # three shots of a long film
        self.assertEqual([k for k, (_, region) in enumerate(film.shots(self.film("few", *few), 0, 8, 30)) if region], [3, 9, 14])

    def test_each_shot_is_framed_on_its_own_and_its_title_stays_whole(self):
        """Apple Vision reads the title. The new movie has every frame and the sound of the film."""
        size = 640, 360
        titled = Image.fromarray(view(2, size))
        ImageDraw.Draw(titled).text((40, 150), "The long way home", fill="white", stroke_fill="black", stroke_width=2,
                                    font=ImageFont.load_default(48))
        path = self.film("film", *((barred(np.asarray(picture), 48), frames) for picture, frames in
                                   ((view(1, size), 40), (titled, 60), (view(3, size), 50))))

        def title(movie, at=2.3):
            """The width of the white letters over their height."""
            white = (np.asarray(Image.open(io.BytesIO(media.frames(movie, [at])[0][1]))) > 225).all(axis=2)
            return np.ptp(np.flatnonzero(white.any(axis=0))) / np.ptp(np.flatnonzero(white.any(axis=1)))
        made, _ = self.agent("deliver_versions", video=str(path), directory=str(self.root / "sizes"), sizes=[TALL], sidecars="none")
        row, = made["versions"]
        self.assertTrue(row["same_audio_packets"])
        self.assertIn(film.NOTE, made["notes"])
        rec = review.record(row["output"])
        clips = rec["timeline"]["video"]
        self.assertEqual(([c["start"] for c in clips], rec["timeline"]["frames"]), ([0, 40, 100], 150))
        for clip in rec["request"]["video"]:
            np.testing.assert_allclose(clip["region"], [0, 48 / 360, 1, 264 / 360], atol=.01)
        kept = [follow.known(rec["request"]["crop_paths"], c, (360, 640)) for c in clips]
        first, second, last = (crop["native"] / crop["window"] for crop in kept)
        self.assertEqual((first, last), (1, 1))  # the others fill the frame
        self.assertLess(second, .7)
        self.assertAlmostEqual(title(row["output"]), title(path), delta=.4)
        with mock.patch.object(screen_text, "_read", side_effect=AssertionError("read again")):
            made, _ = self.edit("four by five.mp4", base=row["output"], version=row["version"], size="480x600")
        self.assertTrue(made["same_audio_packets"])
        self.assertAlmostEqual(title(made["output"]), title(path), delta=.4)

    def framed(self, *clips, lines=(), look=None):
        """The crop that each clip keeps, where Vision reads these lines and finds this in every picture."""
        tl = {"size": TALL, "video": [dict(clip) for clip in clips]}
        with (mock.patch.object(follow, "subjects", lambda *a, **k: [{"faces": [], **(look or {})} for _ in range(16)]),
              mock.patch.object(screen_text, "seen", lambda asks, cancel=None: [([[*line, line[0], line[1]] for line in lines], [])] * len(asks))):
            auto_frame.fill(tl, TALL, finished=True)
            return render.keep_paths(tl, timeline.normalize(tl))["crop_paths"]

    def test_which_text_counts(self):
        """In a single shot, text that is there all the time is a logo in a corner, or belongs to the place."""
        sign, logo, title = (0, 4, (.4, .4, .6, .5)), (0, 4, (.9, .05, .98, .12)), (1, 3, (.3, .4, .7, .5))
        one = {"source": str(self.film("one", (view(1), 120)))}
        path, = self.framed(one, lines=(sign, logo, title))
        self.assertEqual([text[2:] for text in path["text"]], [[.9, .98], [.3, .7]])
        path, = self.framed({**one, "in": 1, "out": 2.5}, lines=(sign, logo, title))  # a piece of a longer take
        self.assertNotIn("text", path)
        for path in self.framed({"source": str(self.film("two", (view(1), 60), (view(2), 60)))}, lines=(sign,)):
            self.assertEqual([text[2:] for text in path["text"]], [[.4, .6]])

    def test_a_film_keeps_its_whole_picture_where_its_text_cannot_be_read(self):
        tl = {"size": TALL, "video": [{"source": str(self.film("two", (view(1), 60), (view(2), 60)))}]}
        with mock.patch.object(screen_text, "_find", side_effect=RuntimeError("no compiler")):
            auto_frame.fill(tl, TALL, finished=True)
        self.assertEqual((tl.get("fit"), [clip.get("fit") for clip in tl["video"]]), (None, [None, None]))

    def test_what_draws_the_eye_stays_in_view_beside_a_logo(self):
        one = {"source": str(self.film("one", (view(1), 120)))}
        path, = self.framed(one, lines=[(0, 4, (.9, .05, .98, .12))], look={"salient": [[.1, .3, .2, .4]]})
        centre, = {centre for _, centre in path["keys"]}
        self.assertLess(centre - path["window"] / 2, .2 - path["native"] / 4 + .01)
        self.assertGreater(centre + path["window"] / 2, .98)

    def test_many_shots_share_a_note(self):
        n = timeline.normalize({"size": TALL, "fit": "crop", "video": [{"source": str(self.film("one", (view(1), 90)))}] * 7})
        windows = iter((.5, .6, .7, .316, .8, .9, .316))
        with mock.patch.object(render, "planned", lambda c, size: ([], .316, next(windows), 0)):
            note, = render.widened(n)
        self.assertIn("Shots 1-3 and 5-6 stand on", note)
        self.assertIn("35% to 63%", note)
