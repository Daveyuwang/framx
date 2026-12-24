"""A finished film without an edit, laid out in another shape: framed shot by shot, without its black bars, its text whole."""
from fractions import Fraction
import io
import json
import shutil
import subprocess
from unittest import mock

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from framx import (auto_frame, briefing, film, follow, framing, habits, headless, media, memory, reference_cuts, render, review, screen_text,
                   shot_changes, stabilize, timeline)
from tests.helpers import SessionTestCase, make_music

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

    def film(self, name, *shots, rate=30, music=None):
        """A film of (picture, frames) with music or a rising tone. Its light flickers a little, so no frame is a copy of the last."""
        path = self.media_dir / f"{name}.mp4"
        height, width = shots[0][0].shape[:2]
        tone = ["-i", str(music)] if music else ["-f", "lavfi", "-i", "aevalsrc='.3*sin(2*PI*(200+30*t)*t)':s=48000"]
        with subprocess.Popen([media.ffmpeg(), "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{width}x{height}", "-r", str(rate),
                               "-i", "-", *tone, "-shortest", "-preset", "ultrafast", "-crf", "14", "-pix_fmt", "yuv420p", str(path)],
                              stdin=subprocess.PIPE) as coder:
            for k, picture in enumerate(picture for picture, frames in shots for _ in range(frames)):
                coder.stdin.write((picture * (1 - k % 4 / 60)).astype(np.uint8).tobytes())
        return path

    def test_a_shot_starts_on_the_first_picture_after_a_cut(self):
        """Not at a flash, at a jolt, in a fast move or in black, which stays with the shot before it."""
        black, flash = np.zeros((180, 320, 3), np.uint8), (view(1) * .5 + 120).astype(np.uint8)
        gun, recoil = ((view(5) * .1 + 40).astype(np.uint8) for _ in range(2))
        gun[60:150, 100:180] = recoil[60:150, 180:260] = 230
        fast = np.concatenate([view(4)] * 2, axis=1)
        path = self.film("cuts", (black, 9), (view(1), 40), (flash, 1), (view(1), 30), (view(2), 25), (black, 6), (view(3), 31),
                         *((fast[:, 6 * k:6 * k + 320], 1) for k in range(40)), (gun, 20), (recoil, 3), (gun, 20))
        cuts = [80, 111, 142, 182]
        self.assertEqual([round(30 * t, 3) for t, _ in film.shots(path, 0, 225 / 30)], [0, *cuts])
        found = shot_changes.shots(path, media.probe(path))  # where someone picks footage, black stands on its own
        self.assertEqual([(row["i"], round(30 * row["s"], 1), "approximate" in row) for row in found],
                         [(k, cut, False) for k, cut in enumerate([0, 9, 80, 105, 111, 142, 182])])
        for rate in ("25", "30000/1001", "60"):  # each clip starts with the frame of the movie that first shows its shot
            tl = {"size": TALL, "fps": rate, "video": [{"source": str(path)}]}
            film.split(tl)
            shown = media.shown(path, 0, np.arange(7 * int(Fraction(rate))), Fraction(rate))
            self.assertEqual([c["start"] for c in timeline.normalize(tl)["video"]], [0, *(int(np.argmax(shown >= cut)) for cut in cuts)])

    def test_a_dissolve_and_a_fade_begin_a_shot(self):
        """In the middle of the dissolve, and where black ends. A title that fades in does not, nor does a camera that moves."""
        def mix(a, b, frames):
            return [(a + (b - a.astype(float)) * k / frames, 1) for k in range(frames)]
        black, titled, wide = np.zeros((180, 320, 3)), view(3).copy(), np.concatenate([view(4), view(5)], axis=1)
        titled[70:110, 100:220] = 235
        path = self.film("mixed", (view(1), 40), *mix(view(1), view(2), 20), (view(2), 40), *mix(view(2), black, 10), (black, 9),
                         *mix(black, view(3), 10), (view(3), 30), *mix(view(3), titled, 10), (titled, 30),
                         *((wide[:, 4 * k:4 * k + 320], 1) for k in range(80)))
        np.testing.assert_allclose([30 * t for t, _ in film.shots(path, 0, 279 / 30)], [0, 50, 121, 199], atol=2)
        rows = shot_changes.shots(path, media.probe(path))
        self.assertEqual([row.get("approximate", False) for row in rows], [True, True, True, False])
        hdr = self.media_dir / "hdr.mp4"
        media.capture([media.ffmpeg(), "-v", "error", "-i", str(path), "-vf", "zscale=tin=bt709:min=bt709:pin=bt709:rin=tv:npl=203:t=arib-std-b67:"
                       "p=bt2020:m=bt2020nc:r=tv,format=yuv420p10le", "-c:v", "libx265", "-preset", "ultrafast", "-crf", "14", "-x265-params",
                       "log-level=error:colorprim=bt2020:transfer=arib-std-b67:colormatrix=bt2020nc", "-an", str(hdr)], check=True)
        self.assertTrue(media.probe(hdr)["hdr"])
        np.testing.assert_allclose([row["s"] for row in shot_changes.shots(hdr, media.probe(hdr))], [row["s"] for row in rows], atol=.07)

    def test_how_a_film_is_cut_to_its_music(self):
        """An agent reads the length of each shot in beats and cuts to a slower song in the same way. A reference keeps the rhythm. Cuts
        that miss the beats say nothing."""
        beats = [4, 2, 2, 8, 4, 4]
        path = self.film("beats", *((view(k), 15 * n) for k, n in enumerate(beats)), music=make_music(self.media_dir / "song.wav", duration=12))
        page = headless.prepare_edit(path, mode="shots")
        self.assertEqual(page["rhythm"], {"tempo": 120, "bar": 4, "cuts": 5, "on_beat": 5, "on_bar": 4, "shot_beats": beats})
        said = "Cut to music at 120 BPM. All 5 cuts fall on a beat, 4 at the start of a bar of 4. Shots last 4 2 2 8 4 4 beats."
        self.assertIn(said, headless.summary(page))
        reference_cuts.add_reference(path, purpose="Travel reel", speech=False)
        self.assertIn(said, briefing.profile_text("Travel reel"))
        self.assertIsNone(film.rhythm(path, [.9, 2.7, 4.4, 6.8, 9.3], 12))
        song, out = make_music(self.media_dir / "slower.wav", duration=15, bpm=100), self.root / "Alike.mp4"
        headless.edit_video(out, check="media", timeline={
            "size": "160x90", "snap": "beats", "audio": [{"source": str(song), "role": "music"}],
            "video": [{"source": str(path), "in": k, "out": k + n * 60 / 100, "mute": True} for k, n in enumerate(beats)]})
        ticked = [x for x in habits.proposals(None, [], None, [], "", after=review.record(out), output=str(out)) if x["kind"] == "examples"]
        for kept in (*reference_cuts.keep(ticked), reference_cuts.add_reference(out)):
            rhythm = kept["digest"]["rhythm"]
            self.assertEqual((rhythm["tempo"], rhythm["on_beat"], rhythm["shot_beats"]), (100, 5, beats))
        self.assertIn("All 5 cuts fall on a beat. Shots last 4 2", film.rhythm_text({**rhythm, "on_bar": 1}))

    def test_a_crop_jumps_with_the_cut(self):
        """In every frame, at any rate, speed and direction, the bar that its shot is about stands in the middle."""
        shots = [(.2, 40), (.8, 37), (.2, 29), (.8, 44)]
        ends, pictures = np.cumsum([frames for _, frames in shots]), []
        for k, (at, frames) in enumerate(shots):
            pictures.append((view(k), frames))
            pictures[-1][0][:, round(320 * (at - .03)):round(320 * (at + .03))] = 255
        path = self.film("bars", *pictures)

        def looks(_, start, end, **__):
            shown = media.shown(path, start, np.arange((end - start) * follow.FPS), Fraction(follow.FPS))
            return [{"faces": [[shots[k][0] - .04, .3, .08, .2]]} for k in np.searchsorted(ends, shown, "right")]
        with mock.patch.object(follow, "subjects", looks):
            for rate, options in (("30", {}), ("25", {"in": .11}), ("30", {"speed": 1.7}), ("60000/1001", {"speed": .7, "reverse": True})):
                with self.subTest(rate=rate, **options):
                    out = self.root / f"{rate[:2]} {options.get('speed')}.mp4"
                    render.render_timeline({"size": "90x160", "fps": rate, "captions": False, "video": [
                        {"source": str(path), "in": 0, "out": 4.9, "mute": True, **options}]}, out)
                    raw = media.capture([media.ffmpeg(), "-v", "error", "-i", str(out), "-f", "rawvideo", "-pix_fmt", "gray", "-"], check=True).stdout
                    self.assertGreater(np.frombuffer(raw, np.uint8).reshape(-1, 160, 90)[:, :, 41:49].mean(axis=(1, 2)).min(), 220)
        with mock.patch.object(film, "shots", side_effect=AssertionError("looked again")):  # a part of what was searched
            self.assertEqual([round(30 * t) for t in film.cuts(path, 1, 3)], [40, 77])

    def test_black_bars_go_where_nothing_stands_in_them(self):
        subtitled = barred(view(3))
        subtitled[162:172, 100:220] = 255
        path = self.film("wide", (barred(view(1)), 30), (view(2), 20), (subtitled, 30), (barred(view(4)), 30), (barred(view(5)), 30))
        regions = [region for _, region in film.shots(path, 0, 140 / 30)]
        self.assertEqual([bool(region) for region in regions], [True, False, False, True, True])
        np.testing.assert_allclose(regions[0], [0, 24 / 180, 1, 132 / 180], atol=.02)
        self.assertGreater(regions[0][1], 24 / 180 - 1e-5)  # no black row is left
        logo = np.zeros((180, 320, 3), np.uint8)
        logo[70:110, 130:190] = 255
        self.assertEqual(film.shots(self.film("logo", (logo, 30)), 0, 1), [(0, None)])
        few = [(barred(view(k)) if k in (3, 9, 14) else view(k), 12) for k in range(20)]  # three shots of a long film
        few = self.film("few", *few)
        self.assertEqual([k for k, (_, region) in enumerate(film.shots(few, 0, 8)) if region], [3, 9, 14])
        with mock.patch.object(shot_changes, "read", side_effect=AssertionError("searched again")):  # after a trim
            self.assertEqual([(round(t, 3), bool(region)) for t, region in film.shots(few, 1.3, 2.2)], [(1.3, True), (1.6, False), (2, False)])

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
        self.assertIn(film.NOTES["auto"], made["notes"])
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

    def test_a_plain_file_in_another_shape(self):
        """Its shots are framed one by one, unless the request or a setting that the user keeps says how."""
        path = self.film("two", (view(1), 45), (view(2), 45))

        def made(**options):
            made.count += 1
            answer, _ = self.edit(f"{made.count}.mp4", video=str(path), **{"size": "90x160", **options})
            request = review.record(answer["output"])["request"]
            return len(request["video"]), request.get("fit"), [fit for fit, note in film.NOTES.items() if note in answer["notes"]]
        made.count = 0
        with (mock.patch.object(follow, "subjects", lambda *a, **k: [{"faces": [[.4, .3, .1, .2]]} for _ in range(12)]),
              mock.patch.object(screen_text, "seen", lambda asks, cancel=None: [([], [])] * len(asks))):
            for change in ({}, {"stabilize": True}, {"speed": .5, "smooth": True}):
                self.assertEqual(made(**change), (2, "crop", ["auto"]), change)
            back = {"size": "90x160", "video": [{"source": str(path), "reverse": True, "transition": None, "l_cut": None}]}
            film.split(back)
            self.assertEqual([(c.get("in"), c.get("out")) for c in back["video"]], [(1.5, 3.0), (0, 1.5)])
            self.assertEqual(made(fit="cover"), (2, "crop", ["crop"]))
            self.assertEqual(made(fit="pad"), (1, "pad", []))
            self.assertEqual(made(size="160x90"), (1, None, []))
            self.assertEqual(made(layout={"video": {"0": {"focus": [.2, .5]}}}), (1, "auto", []))
            with mock.patch.object(memory, "defaults", return_value={"fit": "blur"}):
                self.assertEqual(made(), (1, "blur", []))

    def test_the_way_to_a_shape_makes_no_difference(self):
        """The crop that framx chose for one shape does not cut the next one, in chat and in the app. One that the user chose does."""
        path = self.film("square", (view(1, (180, 180)), 45), (view(2, (180, 180)), 45))
        shown = lambda movie: {tuple(map(str, map(c.get, ("fit", "focus", "background")))) for c in review.record(movie)["timeline"]["video"]}
        with (mock.patch.object(follow, "subjects", lambda *a, **k: [{"faces": [[.4, .3, .1, .2]]} for _ in range(12)]),
              mock.patch.object(screen_text, "seen", lambda asks, cancel=None: [([], [])] * len(asks))):
            straight = shown(self.edit("straight.mp4", video=str(path), size="320x180")[0]["output"])
            tall = self.edit("tall.mp4", video=str(path), size="144x180")[0]["output"]
            self.assertEqual({fit for fit, *_ in shown(tall)}, {"crop"})
            self.assertNotIn("framed", str(self.agent("prepare_edit", video=tall, mode="timeline")))
            self.assertEqual(shown(self.edit("on.mp4", video=tall, size="320x180")[0]["output"]), straight)
            earlier = self.edit("earlier.mp4", video=str(path), size="144x180")[0]["output"]
            kept = render.record_path(earlier)
            saved = json.loads(kept.read_text())
            del saved["request"]["framed"]  # framx 0.10.0 left no note
            kept.write_text(json.dumps(saved))
            self.assertEqual(shown(self.edit("later.mp4", video=earlier, size="320x180")[0]["output"]), straight)
            self.assertEqual(shown(self.edit("bars.mp4", video=tall, fit="pad")[0]["output"]), {("pad", "[0.5, 0.5]", "#000000")})
            self.assertEqual(shown(self.edit("same.mp4", video=tall, fit="auto")[0]["output"]), shown(tall))
            own = self.edit("own.mp4", video=tall, fit="crop")[0]["output"]
            self.assertEqual({background for *_, background in shown(own)}, {"blur"})  # where a crop widens
            self.assertEqual({fit for fit, *_ in shown(self.edit("cut.mp4", video=own, size="320x180")[0]["output"])}, {"crop"})
            self.studio(tall, settings={"size": "320x180", "fit": None})
            self.assertEqual(shown(tall), straight)

    def test_a_small_change_before_makes_no_difference(self):
        """A film that got louder or a card at its end is framed as the file itself, from a wide version of a tall one and in the app too."""
        path = self.film("titled", (view(1), 45), (view(2), 45))
        faces = lambda *a, **k: [{"faces": [[.4, .3, .1, .2]]} for _ in range(12)]
        lines = lambda asks, cancel=None: [([[2, 2.8, (.2, .8, .8, .9), 2, 2.8, True]], [])] * len(asks)

        def shots(movie):
            return [(c["in"], c["out"], round(c["crop_path"]["window"], 2)) for c in review.record(movie)["timeline"]["video"]
                    if c["kind"] == "clip"]
        with mock.patch.object(follow, "subjects", faces), mock.patch.object(screen_text, "seen", lines):
            expected = shots(self.edit("at once.mp4", video=str(path), size="90x160")[0]["output"])
            self.assertEqual([window > .6 for *_, window in expected], [False, True])
            for name, change in (("louder", {"loudness": -14}), ("card", {"timeline": {"captions": False, "video": [
                    {"source": str(path)}, {"title": ["The end"], "duration": 1, "transition": "fade"}]}})):
                with self.subTest(name):
                    first, _ = self.edit(f"{name}.mp4", **({} if "timeline" in change else {"video": str(path)}), **change)
                    tall, _ = self.edit(f"{name}, tall.mp4", video=first["output"], size="90x160")
                    self.assertEqual(shots(tall["output"]), expected)
                    self.assertIn(film.NOTES["auto"], tall["notes"])
                    mine = shutil.copy(first["output"], self.root / f"{name}, mine.mp4")
                    self.app.clip_url(mine)
                    clips, settings = [{"i": i} for i, _ in enumerate(self.page(mine)["clips"])], {"size": "90x160", "fit": None}
                    live = self.page(mine, "/layout", {"clips": clips, "overlays": [], "settings": settings})["clips"]
                    saved = self.studio(mine, settings=settings)
                    self.assertEqual(shots(mine), expected)
                    self.assertEqual([row["path"] for row in saved["edits"]], ["/size"])  # all the user did
                    self.assertEqual(len(live), len(clips))
                    self.assertEqual(live[0]["parts"], [[start, clip["view"]] for (start, *_), clip in zip(expected, self.page(mine)["clips"])])
            wide, _ = self.edit("wide.mp4", video=tall["output"], size="160x90")
            again, _ = self.edit("again.mp4", video=wide["output"], size="90x160")
            self.assertEqual(shots(again["output"]), expected)
            made, _ = self.agent("deliver_versions", video=first["output"], directory=str(self.root / "sizes"), sizes=["90x160"], sidecars="none")
            self.assertEqual(shots(made["versions"][0]["output"]), expected)
            self.assertIn(film.NOTES["auto"], made["notes"])
            image, placed = framing.preview(first["output"], "9:16", "auto", first["version"], None, 2)
        small = lambda data: np.asarray(Image.open(io.BytesIO(data)).convert("L").resize((45, 80)), float)
        self.assertLess(np.abs(small(image) - small(media.frames(again["output"], [2])[0][1])).mean(), 6)
        self.assertEqual(placed, {"video": {}, "overlays": {}})

    def test_new_cuts_leave_room_for_what_goes_over_the_others(self):
        """A shot shorter than the dissolve or the sound beside it stays with the next one. The edit keeps its length."""
        path = str(self.film("two", (view(1), 60), (view(2), 60)))
        first, second = {"source": path, "in": 0, "out": 3}, {"source": path, "in": 1, "out": 4}
        for one, other, seconds in (({}, {}, [2, 1, 1, 2]), ({}, {"transition": {"type": "fade", "duration": .5}}, [2, 1, 1, 2]),
                                    ({}, {"transition": {"type": "fade", "duration": 1.2}}, [3, 3]), ({}, {"j_cut": .5}, [2, 1, 1, 2]),
                                    ({"l_cut": .5}, {}, [2, 1, 1, 2]), ({"l_cut": 1}, {}, [3, 3])):
            with self.subTest(**one, **other):
                tl = {"size": TALL, "video": [{**first, **one}, {**second, **other}]}
                length = timeline.normalize(tl)["frames"]
                film.split(tl)
                self.assertEqual([round(c["out"] - c["in"], 3) for c in tl["video"]], seconds)
                self.assertEqual(timeline.normalize(tl)["frames"], length)
        song = {"source": str(make_music(self.media_dir / "song.wav", duration=8))}
        film.split(tl := {"size": TALL, "snap": "beats", "audio": [song], "video": [first, second]})
        self.assertEqual(len(tl["video"]), 2)  # a new cut would move to the beat

    def test_known_text_is_kept_once(self):
        """However often a wide version is saved, also where two of its clips play the same passage."""
        clip = {"source": str(self.film("teaser", (view(1), 90))), "in": 0, "out": 2}
        tl, line = {"size": "320x180", "video": [clip, {**clip, "in": 1, "out": 3}]}, [1, 2, .2, .8]
        footage = follow.seen_in(timeline.normalize(tl)["video"][0], ())["footage"]
        tl["crop_paths"] = [{"footage": footage, "in": 0, "out": 3, "text": [line]}]
        for _ in range(3):
            tl = render.keep_paths(tl, timeline.normalize(tl))
        self.assertEqual([path["text"] for path in tl["crop_paths"]], [[line], [line]])

    def test_a_recorded_presentation_stays_one_clip(self):
        """Its slides keep one place and size, also when one of them is a photo. A film with a slide in it is framed by shot."""
        path = str(self.film("slides", *((view(k), 30) for k in range(4))))
        for screens, clips in ((3, 1), (1, 4)):
            with mock.patch.object(follow, "subjects", lambda _, start, *a, screens=screens, **k: [{"screen": start < screens}] * 4):
                counts = film.split(tl := {"size": TALL, "video": [{"source": path}]})
                self.assertEqual((len(tl["video"]), bool(counts[0])), (clips, clips > 1))

    def framed(self, *clips, lines=(), look=None):
        """The crop that each clip keeps, where Vision reads these lines and finds this in every picture."""
        render._plan.cache_clear()
        tl = {"size": TALL, "video": [dict(clip) for clip in clips]}
        with (mock.patch.object(follow, "subjects", lambda *a, **k: [{"faces": [], **(look or {})} for _ in range(16)]),
              mock.patch.object(screen_text, "seen", lambda asks, cancel=None: [([[*line, line[0], line[1], True] for line in lines], [])] * len(asks))):
            auto_frame.fill(tl, TALL, finished=True)
            return render.keep_paths(tl, timeline.normalize(tl))["crop_paths"]

    def test_which_text_counts(self):
        """In a single shot, text that is there all the time is a logo in a corner, or belongs to the place. A crop cuts no name plate."""
        sign, logo, title = (0, 4, (.4, .4, .6, .5)), (0, 4, (.9, .05, .98, .12)), (1, 3, (.3, .4, .7, .5))
        one = {"source": str(self.film("one", (view(1), 120)))}
        path, = self.framed(one, lines=(sign, logo, title))
        self.assertEqual([text[2:] for text in path["text"]], [[.9, .98], [.3, .7]])
        for left, right, wider in ((.1, .5, True), (.02, .2, False)):  # across the edge of the crop, and beside it
            path, = self.framed(one, lines=((0, 4, (left, .7, right, .76)),))
            self.assertEqual((path["text"], path["window"] > path["native"]), ([], wider))
            self.assertEqual(path["keys"][0][1] - path["window"] / 2 <= left, wider)
        for piece in ({"in": 1, "out": 2.5}, {"stabilize": True}):  # of a longer take, or held by hand
            path, = self.framed({**one, **piece}, lines=(sign, logo, title))
            self.assertNotIn("text", path)
        for path in self.framed(one, {"source": str(self.film("other", (view(3), 120)))}, lines=(title,)):  # a take among others
            self.assertNotIn("text", path)
        two = {"source": str(self.film("two", (view(1), 60), (view(2), 60))), "stabilize": True}
        for path in self.framed(two, lines=(sign,)):  # nothing to steady
            self.assertEqual([text[2:] for text in path["text"]], [[.4, .6]])
        with (mock.patch.object(stabilize, "course", return_value="a tenth to the left"),
              mock.patch.object(stabilize, "carried", lambda course, box, start, end: [box[0] - .1, *box[1:]]),
              mock.patch.object(screen_text, "seen", return_value=[([[*sign, 0, 4, True]], [])])):
            path, = film.texts([(timeline.normalize({"video": [two]})["video"][0], 2)])
        self.assertEqual([text[2:] for text in path["text"]], [[.3, .6]])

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
