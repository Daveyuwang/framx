"""Pictures, black borders and fractional frame clocks in a headless conversation."""
import io
import json
from unittest import mock

import numpy as np
from PIL import Image

from framx import drafts, edit, headless, index, media, render, review, shot_sheet, timeline_diff
from tests.helpers import IsolatedTestCase, make_video, make_index, sample_words


class TestShots(IsolatedTestCase):
    def test_a_dissolve_suggests_handles(self):
        source = self.media_dir / "Dissolve.mp4"
        media.capture([media.ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "smptebars=s=320x180:r=30:d=3", "-f", "lavfi", "-i", "testsrc=s=320x180:r=30:d=5",
                       "-filter_complex", "[0][1]xfade=transition=fade:duration=1:offset=2,format=yuv420p", "-c:v", "libx264", str(source)], check=True)
        page = headless.prepare_edit(source)
        self.assertEqual([shot.get("approximate") for shot in page["shots"]], [True, True])
        self.assertAlmostEqual(page["shots"][1]["cut"][0], 2.5, delta=.1)
        self.assertRegex(headless.summary(page), r"~ marks a shot that starts or ends in a dissolve[\s\S]*\n  ~\[0, 2\.")

    def test_extra_pictures_in_long_takes_and_stable_margin_thresholds(self):
        times = shot_sheet.moments([[0., 2.], [2., 152.], [152., 155.]])
        self.assertEqual((times[0], times[-1]), (1., 153.5))
        self.assertGreater(len(times), 12)
        self.assertLessEqual(len(times), 20)
        self.assertLess(max(np.diff(times)), 11)
        self.assertLessEqual(len(shot_sheet.moments([[n,n+1] for n in range(24)])), 20)
        a = np.zeros((180,320), np.uint8)
        self.assertIsNone(shot_sheet.active_area([a]*7))
        a[20:-20] = 127
        self.assertIsNone(shot_sheet.active_area([a]*2))
        full = np.full_like(a, 172)
        self.assertIsNone(shot_sheet.active_area([a, a, full, full]))
        self.assertIsNone(shot_sheet.active_area([full]*6))

    def test_auto_silent_container_needs_no_transcription(self):
        source = make_video(self.media_dir / "Muted.mp4", silent=True)
        with mock.patch("framx.index.build", side_effect=AssertionError):
            page = headless.prepare_edit(source)
        self.assertEqual(page["mode"], "shots")
        self.assertTrue(page["media"]["audio"])
        self.assertTrue(page["media"]["silent_track"])
        self.assertIn("silent audio track", headless.summary(page))
        self.assertTrue(page["frame_times"])
        normal = make_video(self.media_dir / "Sound.mp4")
        active = headless.prepare_edit(normal, mode="shots")
        self.assertNotIn("silent_track", active["media"])

    def listen(self, video, *lines, **options):
        """prepare_edit with a stand-in for Whisper, which writes these lines and how sure it is of each word."""
        segments = [{"text": " ".join(word for word, _ in line), "words": [
            {"word": " " + word, "start": n + k * .2, "end": n + k * .2 + .15, "probability": sure}
            for k, (word, sure) in enumerate(line)]} for n, line in enumerate(lines)]
        with mock.patch.multiple(index, asr_lock=lambda: self.root / "asr.lock", asr_model=lambda *a: "stand-in",
                                 detect_language=lambda *a: "en", language_probs=lambda *a: {"en": 1.}), \
                mock.patch("mlx_whisper.transcribe", return_value={"segments": segments}):
            return headless.prepare_edit(video, **options)

    def test_auto_shows_the_shots_when_whisper_only_guesses(self):
        for n, line in enumerate(([("Thank", .09), ("you.", .99)], [("Music", .04)],
                                  [("Субтитры", .8), ("создавал", .8), ("DimaTorzok", 1)])):
            source = make_video(self.media_dir / f"Music {n}.mp4")
            page = self.listen(source, line)
            self.assertEqual((page["mode"], len(page["shots"])), ("shots", 1), line)
            self.assertIn("No speech found", headless.summary(page))
        self.assertEqual(self.listen(source, words=True)["passages"], [])
        sound = self.media_dir / "Music.wav"
        media.capture([media.ffmpeg(), "-v", "error", "-i", str(source), "-vn", str(sound)], check=True)
        self.assertNotIn("shots", self.listen(sound, line)["hint"])  # it has no pictures

    def test_words_that_name_a_sound_stay_in_speech(self):
        source = make_video(self.media_dir / "Host.mp4")
        page = self.listen(source, [(word, .9) for word in "A round of applause.".split()], [("[Music]", .9)],
                           [("Thank", .2), ("you.", .99)])
        self.assertEqual([row["text"] for row in page["passages"]], ["A round of applause.", "Thank you."])

    def _from_before(self, idx):
        """Leave a transcript as framx 0.9 did."""
        (idx.dir / "meta.json").write_text(json.dumps({k: v for k, v in idx.meta.items() if k != "sounds"}))

    def test_an_earlier_transcript_gets_its_words_back_without_listening_again(self):
        source = make_video(self.media_dir / "Before.mp4", duration=4)
        heard = [{"w": w, "s": .2 + .4 * k, "e": .55 + .4 * k, "p": .9} for k, w in enumerate("A round of applause.".split())]
        guess = [{"w": "Thank", "s": 3., "e": 3.2, "p": .1}, {"w": "you.", "s": 3.2, "e": 3.4, "p": .99}]
        last = [{"w": w, "s": s, "e": 3.8, "p": .9} for w, s in (("Take", 3.5), ("a", 3.6), ("bow.", 3.6))]  # Whisper gives two one start
        kept = [{**w, "on": w["s"], "off": w["e"], "cut_after": w["e"], "cut_db": -60.} for w in (*heard[:3], *guess, *last)]
        old = make_index(source, kept)
        old.fix(1, "loud")
        (old.dir / "pass_a.json").write_text(json.dumps({"bounds": [0, 2, 4], "lang": "en", "chunks": [heard, guess, last]}))
        self._from_before(old)
        with mock.patch.object(index, "load_audio", side_effect=RuntimeError):
            self.assertEqual(edit.Index(source).words[-4]["w"], "you.")  # it opens as it is
        with mock.patch.object(index, "build", side_effect=AssertionError), mock.patch.object(index, "load_audio", wraps=media.load_audio) as read:
            for _ in range(2):
                page = headless.prepare_edit(source, words=True)
        self.assertEqual([row["text"] for row in page["passages"]], ["A loud of applause.", "Take a bow."])
        self.assertEqual((read.call_count, edit.Index(source).meta["n_words"], edit.Index(source).words[-2:]), (1, 7, kept[-2:]))

    def test_words_that_come_back_into_captions_are_listed_as_changes(self):
        source = make_video(self.media_dir / "Song.mp4", duration=5)
        heard = [{"w": w, "s": .3 + .4 * k, "e": .65 + .4 * k, "p": .9} for k, w in enumerate("I love this music.".split())]
        guess = [{"w": "Thank", "s": 3.4, "e": 3.6, "p": .1}, {"w": "you.", "s": 3.6, "e": 3.9, "p": .99}]
        old = make_index(source, [{**w, "on": w["s"], "off": w["e"], "cut_after": w["e"], "cut_db": -60.} for w in (*heard[:3], *guess)])
        first, second, third = (str(self.media_dir / f"Song {k}.mp4") for k in (1, 2, 3))
        headless.edit_video(first, timeline={"size": "320x180", "captions": True, "video": [{"source": str(source), "in": 0, "out": 4.5}]})
        (old.dir / "pass_a.json").write_text(json.dumps({"bounds": [0, 5], "lang": "en", "chunks": [heard, guess]}))
        self._from_before(old)
        words = lambda: [w["w"] for w in edit.Index(source).words]
        rec = review.record(first)
        drafts.keep(rec, drafts.timeline_id(rec), {}, {"clips": [{"i": 0, "first": 1, "last": 3}]})
        self.assertEqual(words(), ["I", "love", "this", "Thank", "you."])  # an unsaved cut in Studio counts these words
        drafts.keep(rec, drafts.timeline_id(rec), None)
        self._from_before(old)
        shown = [(w["k"], w["w"]) for w in review.state(first)["clips"][0]["words"]]
        headless.prepare_edit(source, words=True)
        self.assertEqual((shown, words()), (list(enumerate(words())), ["I", "love", "this", "music."]))  # Studio and the agent count alike
        texts = lambda out: [text for _, _, text in json.loads(render.record_path(out).read_text())["cues"]]
        self.assertEqual(texts(first), ["I love this", "Thank you."])
        changed = headless.edit_video(second, video=first, add_text={"text": "Hi", "start": 0, "end": 1})
        self.assertEqual(texts(second), ["I love this music."])
        self.assertEqual([(row["path"], row["item"], row["action"]) for row in changed["edits"]],
                         [("/overlays/0", '"Hi"', "added"), ("/captions", "“music.”", "added"), ("/captions", "“Thank you.”", "removed")])
        self.assertIn("/captions “music.” added", "\n".join(timeline_diff.as_text(changed["edits"])))
        again = headless.edit_video(third, video=second, add_text={"text": "Ho", "start": 1, "end": 2})
        self.assertEqual([row["path"] for row in again["edits"]], ["/overlays/1"])

    def test_spoken_passage_also_reports_the_matte_and_preserves_long_timecodes(self):
        source = make_video(self.media_dir / "Lecture.mp4")
        padded = self.media_dir / "Interview.mp4"
        media.capture([media.ffmpeg(), "-v", "error", "-i", str(source),
                       "-vf", "pad=640:432:0:36:black", "-c:a", "copy", str(padded)], check=True)
        make_index(padded, sample_words())
        with mock.patch.object(shot_sheet, "shots", side_effect=AssertionError):
            page = headless.prepare_edit(padded)
        self.assertEqual(page["mode"], "speech")
        self.assertAlmostEqual(page["active_region"][1], 36/432, delta=.01)
        self.assertIn("region=", headless.summary(page))
        page["passages"][0]["cut"] = [3613.733333, 3617.033333]
        self.assertIn("[3613.733333, 3617.033333]", headless.summary(page))

    def test_real_bordered_movie_to_clean_full_frame_without_indexing(self):
        source = self.media_dir / "Padding.mp4"
        media.capture([media.ffmpeg(), "-v", "error", "-f", "lavfi", "-i",
                       "color=red:s=320x240:r=24:d=3,drawbox=x=0:y=0:w=320:h=28:c=black:t=fill,"
                       "drawbox=x=0:y=212:w=320:h=28:c=black:t=fill",
                       "-c:v", "libx264", "-pix_fmt", "yuv420p", str(source)], check=True)
        with mock.patch("framx.index.build", side_effect=AssertionError):
            result = headless.prepare_edit(source, mode="shots")
        self.assertIn("active_region", result)
        self.assertIn("region=", headless.summary(result))
        self.assertTrue(headless.sheet(result).startswith(b"\xff\xd8"))
        path = self.root / "Wide.mp4"
        headless.edit_video(path, video=source, region=result["active_region"], cuts=[[.1,2.5]],
                            fit="crop", size="640x360", sidecars="none")
        data = media.frames(path, [.3], width=320)[0][1]
        rgb = np.asarray(Image.open(io.BytesIO(data)).convert("RGB"))
        self.assertGreater(rgb[:, :, 0].min(), 210)
        reread = headless.prepare_edit(path, mode="shots")
        self.assertNotIn("active_region", reread)
        self.assertEqual(reread["timeline"]["video"][0]["region"], result["active_region"])

    def test_auto_matte_avoids_thin_blurred_strips_only_for_a_near_fit(self):
        source = self.media_dir / "Border.mp4"
        media.capture([media.ffmpeg(), "-v", "error", "-f", "lavfi", "-i",
                       "color=black:s=320x240:r=24:d=2,drawbox=x=4:y=30:w=312:h=180:c=yellow:t=fill",
                       "-pix_fmt", "yuv420p", str(source)], check=True)
        output = self.root / "Fit.mp4"
        result = headless.edit_video(output, video=source, region="active", size="640x360", fit="auto", check="media")
        self.assertTrue(result.get("matte_fill"), result.get("active_region"))
        self.assertIn("1% per edge", headless.summary(result))
        self.assertEqual(headless.prepare_edit(output)["timeline"]["fit"], "crop")
        for size, fit, region in (("640x360","blur","active"), ("640x360","pad","active"),
                                  ("360x640","auto","active"), ("640x360","auto",result["active_region"])):
            with self.subTest(size=size, fit=fit, region=region):
                call = headless.edit_video(self.root / "Preview.mp4", video=source, region=region,
                                           size=size, fit=fit, dry_run=True)
                self.assertNotIn("matte_fill", call)

    def test_variable_content_in_the_margins_needs_review(self):
        a = np.zeros((200, 400), np.uint8)
        a[25:-25, 50:-50] = 160
        region = shot_sheet.active_area([a]*4)
        self.assertEqual(shot_sheet._margin_detail([a]*4, region), {})
        b = a.copy()
        b[8:15, 10:31] = 130
        self.assertIn("margin_mark", shot_sheet._margin_detail([b]*4, region))
        self.assertIn("margin_warning", shot_sheet._margin_detail([a, b, b], region))
        b[-17:-9, -52:-22] = 120
        self.assertIn("margin_warning", shot_sheet._margin_detail([b]*4, region))

    def test_active_crop_follows_the_selection_and_a_credit_survives_trim_and_reframe(self):
        source = self.media_dir / "Archive.mp4"
        media.capture([media.ffmpeg(), "-v", "error", "-f", "lavfi", "-i",
                       "color=black:s=640x360:r=30:d=3,drawbox=x=80:y=45:w=480:h=270:c=blue:t=fill,"
                       "drawbox=x=10:y=330:w=38:h=12:c=white:t=fill", "-c:v", "libx264", str(source)], check=True)
        finding = headless.prepare_edit(source, mode="shots")
        self.assertIn("margin_mark", finding)
        self.assertIn("credit", headless.summary(finding))
        path = self.root / "First.mp4"
        result = headless.edit_video(path, video=source, region="active", cuts=[[.3,2.8]], size="640x360",
                                     fit="crop", sidecars="none", check="media")
        self.assertEqual(result["margin_mark"], finding["margin_mark"])
        self.assertIn("upper right", headless.summary(result))
        out = self.root / "Square.mp4"
        later = headless.edit_video(out, video=path, trim=[.5,.5], size="480x480",
                                    add_text={"text":"Hi", "position":"top-left"}, check="media")
        self.assertIn("resumed", later)
        layer, label = headless.prepare_edit(out, mode="timeline")["timeline"]["overlays"]
        self.assertEqual(layer["source"], str(source.resolve()))
        self.assertTrue(layer["mute"])
        self.assertEqual([layer["in"], layer["start"], layer["end"]], [.8, 0, 1.5])
        self.assertEqual(label["text"], "Hi")
        for movie in (path, out):
            frame = media.frames(movie, [.8], width=480)[0][1]
            rgb = np.asarray(Image.open(io.BytesIO(frame)).convert("RGB"))
            self.assertGreater((rgb[:60, 380:, 0] > 210).sum(), 75)
            self.assertGreater(rgb[rgb.shape[0]//2, 8, 2], 205)
        with self.assertRaisesRegex(ValueError, "black bars"):
            headless.edit_video(self.root / "Twice.mp4", video=path, region="active", dry_run=True)

    def test_manual_matte_retains_credit_without_changing_custom_reframing(self):
        source = self.media_dir / "Black canvas.mp4"
        media.capture([media.ffmpeg(), "-v", "error", "-f", "lavfi", "-i",
                       "color=black:s=640x360:r=30:d=3,drawbox=x=80:y=45:w=480:h=270:c=blue:t=fill,"
                       "drawbox=x=10:y=330:w=38:h=12:c=white:t=fill", "-c:v", "libx264", str(source)], check=True)
        out = self.root / "Manual.mp4"
        roi = [.125,.125,.75,.75]
        result = headless.edit_video(out, video=source, region=roi, check="media", sidecars="none")
        self.assertIn("margin_mark", result)
        project = headless.prepare_edit(out)["timeline"]
        self.assertEqual(project["video"][0]["region"], roi)
        self.assertEqual(project["overlays"][0]["region"], result["margin_mark"])
        frame = np.asarray(Image.open(io.BytesIO(media.frames(out,[1],width=480)[0][1])).convert("RGB"))
        self.assertGreater((frame[:60,380:,0] > 210).sum(), 40)
        titled = self.root / "Corner.mp4"
        revised = headless.edit_video(titled, video=out, check="media", sidecars="none",
                                      add_text={"text":"Label","position":"top-right","end":2})
        self.assertEqual(revised["margin_corner"], "upper left")
        mark, label = headless.prepare_edit(titled)["timeline"]["overlays"]
        self.assertEqual(mark["box"][0], .03)
        self.assertEqual(label["position"], "top-right")
        frame = np.asarray(Image.open(io.BytesIO(media.frames(titled,[1],width=480)[0][1])).convert("RGB"))
        self.assertGreater((frame[:60,:100,0] > 210).sum(), 40)
        self.assertGreater((frame[:60,380:,0] > 210).sum(), 20)
        zoom = headless.edit_video(self.root / "Detail.mp4", video=source, region=[.24,.2,.52,.6], dry_run=True)
        self.assertNotIn("margin_mark", zoom)
        self.assertNotIn("inserts", zoom)

    def test_exact_fractional_frame_end_survives_a_centisecond_header(self):
        source = make_video(self.media_dir / "Slow.mp4", duration=1.001, fps="30000/1001")
        path = self.root / "Clip.mp4"
        result = headless.edit_video(path, video=source, cuts=[[0,1.001]], sidecars="none")
        self.assertEqual(result["frames"], 30)
        self.assertIn("Decoded 30 frames", headless.summary(result))
        with self.assertRaises(ValueError):
            headless.edit_video(self.root / "Long.mp4", video=source, cuts=[[0, 1.03]])
