"""An agent can pick exact speech, deliver a checked movie and revise it without opening the app."""
import json
import math
import os
from threading import Barrier
from unittest import mock

from framx import edit, headless, render, review
from tests.helpers import IsolatedTestCase, make_index, make_video, sample_words


class TestHeadless(IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.video = make_video(self.media_dir / "Teams talk.mp4")
        self.out = self.root / "first cut.mp4"

    def test_named_text_layers_are_checked_and_saved_as_revisable_overlays(self):
        label = {"text": "NIGHT", "position": "top-right", "start": 1, "end": 2}
        request = {"fps": 30, "size": "640x360",
                   "video": [{"source": str(self.video), "in": 0, "out": 2}], "text": [label]}
        first = headless.edit_video(self.out, timeline=request, sidecars="none")
        self.assertEqual(request["text"], [label])
        saved = review.record(self.out)["request"]
        self.assertNotIn("text", saved)
        self.assertEqual(saved["overlays"], [label])
        later = self.root / "Later.mp4"
        result = headless.edit_video(later, video=self.out, replace_text=["NIGHT", "DAY"], sidecars="none")
        self.assertEqual(result["resumed"]["version"], first["version"])
        self.assertEqual(review.record(later)["request"]["overlays"][0]["text"], "DAY")
        for bad in ({"overlays": [label]}, {"text": []}, {"text": [{"source": str(self.video)}]},
                    {"text": [{**label, "postion": "right"}]}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                headless.edit_video(self.root / "Bad.mp4", timeline={**request, **bad}, dry_run=True)

    def test_a_subtitle_file_follows_the_recording_but_new_text_describes_the_result(self):
        make_index(self.video, sample_words())
        script = self.root / "Before.srt"
        script.write_text("1\n00:00:00,000 --> 00:00:03,000\nHello world. Build fast.\n")
        args = dict(video=self.video, remove=[[.64, 2.04]], check="media", sidecars="srt")
        headless.edit_video(self.out, subtitles=str(script), **args)
        self.assertEqual(review.record(self.out)["request"]["subtitles"][0]["text"], "Hello fast.")
        self.assertTrue(self.out.with_suffix(".srt").read_text().strip().endswith("Hello fast."))
        self.assertTrue(script.read_text().endswith("Hello world. Build fast.\n"))
        swapped = self.root / "Swapped.mp4"
        headless.edit_video(swapped, video=self.video, subtitles=str(script), cuts=[[1.35, 3], [0, 1.35]], check="media")
        self.assertEqual([s["text"] for s in review.record(swapped)["request"]["subtitles"]], ["Build fast.", "Hello world."])
        after = self.root / "After.mp4"
        given = [{"start": 0, "end": 1.5, "text": "Hello world. Build fast."}]
        headless.edit_video(after, subtitles=given, **args)
        self.assertEqual(review.record(after)["request"]["subtitles"], given)

    def test_a_keep_instead_of_a_deletion_cannot_publish_a_partial_script(self):
        captions = [{"start":.05,"end":.55,"text":"First"}, {"start":1.1,"end":1.85,"text":"Last"}]
        args = dict(video=self.video, subtitles=captions, check="media", sidecars="srt")
        for dry in (False, True):
            with self.assertRaisesRegex(ValueError, "1 of 2 subtitles.*cuts.*remove"):
                headless.edit_video(self.out, cuts=[[.5,1.5]], dry_run=dry, **args)
            for path in (self.out,self.out.with_suffix(".srt"),render.record_path(self.out)):
                self.assertFalse(path.exists())
        with self.assertRaisesRegex(ValueError, "1 of 1 subtitles.*no visible frame"):
            headless.edit_video(self.out, video=self.video, subtitles=[{"start":.011, "end":.018, "text":"Brief"}])
        self.assertFalse(self.out.exists())
        long = headless.edit_video(self.out, video=self.video, dry_run=True, cuts=[[0,1.5]], subtitles=captions)
        self.assertIn("extends past", headless.summary(long))
        req = {"video":[{"source":str(self.video),"in":0,"out":1}],"subtitles":captions}
        planned = headless.edit_video(self.out, timeline=req, dry_run=True)
        self.assertIn("1 of 2 subtitles", headless.summary(planned))
        result = headless.edit_video(self.out, remove=[[.5,1.5]], **args)
        self.assertEqual(result["captions"], 2)
        shortened = headless.edit_video(self.root / "Short.mp4", video=self.out,
                                        cuts=[[0,1]], check="media", sidecars="srt")
        self.assertIn("resumed", shortened)
        self.assertEqual(shortened["captions"], 1)

    def test_start_or_subpacket_seek_does_not_lose_an_aac_frame(self):
        import numpy as np
        from framx import media, sound
        decoded = media.capture([media.ffmpeg(), "-v", "error", "-i", str(self.video), "-map", "0:a:0",
                                 "-ac", "2", "-ar", "48000", "-f", "f32le", "-"], check=True)
        samples = np.frombuffer(decoded.stdout, dtype=np.float32).reshape(-1, 2)
        for start in [0, .001, .02, .03, .2, .25]:
            with self.subTest(start=start):
                i = round(start*48000)
                excerpt = sound.decode(self.video, start, .5)
                np.testing.assert_allclose(excerpt, samples[i:i+24000], atol=1e-6)

    def test_plan_reports_reflowed_caption_area_and_safe_phone_placement(self):
        def plan(size, height, **style):
            return headless.edit_video(self.out, video=self.video, size=size, fit="pad", dry_run=True,
                subtitles=[{"start":0, "end":1.2, "text":"First line\nSecond line"}],
                caption_style={"position":height, "size":.95, **style})
        phone = plan("720x1280", .73)
        area = phone["caption_layout"]
        self.assertTrue(area["phone"])
        self.assertEqual((area["rows"], area["bottom"], area["font_px"]), (2, .73, 60))
        self.assertLess(area["top"], .70)
        word = plan("720x1280", .73, preset="word-pop")["caption_layout"]
        self.assertEqual((word["rows"], word["top"], word["font_px"]), (1, area["top"], 120))
        text = headless.summary(phone)
        self.assertIn("73% line", text)
        self.assertNotIn("bottom quarter", text)
        self.assertIn("bottom quarter", headless.summary(plan("720x1280", .755)))
        square = plan("720x720", .85)
        self.assertFalse(square["caption_layout"]["phone"])
        self.assertNotIn("73% line", headless.summary(square))
        self.assertFalse(self.out.exists())

    def test_single_recording_keeps_input_level_and_copies_whole_aac(self):
        import numpy as np
        from framx import sound
        cut = headless.edit_video(self.out, video=self.video, cuts=[[.2, 1.4]], sidecars="none")
        self.assertIsNone(cut["audio"]["target"])
        self.assertEqual(cut["audio"]["change"], 0)
        self.assertIn("No gain adjustment", headless.summary(cut))
        self.assertNotIn("same_audio_packets", cut)
        original = sound.decode(self.video, .2, 1.2)
        recorded = sound.decode(self.out)
        ref = np.sqrt(np.mean(original[4000:42000]**2))
        delivered = np.sqrt(np.mean(recorded[4000:42000]**2))
        self.assertAlmostEqual(float(delivered/ref), 1, delta=.025)
        self.assertFalse(headless.prepare_edit(self.out)["timeline"]["loudness"])
        whole = self.root / "title.mp4"
        labeled = headless.edit_video(whole, video=self.video, add_text={"text":"Sound on", "end":.8})
        self.assertTrue(labeled["same_audio_packets"])
        self.assertIn("byte for byte", headless.summary(labeled))
        self.assertNotIn("re-encoded", headless.summary(labeled))
        self.assertEqual(sound.decode(whole).tobytes(), sound.decode(self.video).tobytes())
        mixed = headless.edit_video(self.root / "mixed.mp4", timeline={"video":[
            {"source":str(self.video),"in":0,"out":3}],"loudness":-16})
        self.assertEqual(mixed["audio"]["target"], -16)
        self.assertNotIn("same_audio_packets", mixed)

    def test_reposition_written_captions_and_keep_them_with_padded_picture(self):
        cues = [{"start": .2, "end": 1.2, "text": "Rain"}]
        with self.assertRaisesRegex(ValueError, "single bottom edge"):
            headless.edit_video(self.out, video=self.video, subtitles=cues, caption_style={"position":[.5, .8, .3]})
        with self.assertRaisesRegex(ValueError, "track"):
            headless.edit_video(self.out, video=self.video, caption_style={"position":.75})
        headless.edit_video(self.out, video=self.video, size="640x360", subtitles=cues,
                            caption_style={"position":.78, "color":"#EEEEEE"}, check="media")
        lower = self.root / "Moved.mp4"
        result = headless.edit_video(lower, video=self.out, caption_style={"position":.75}, check="media")
        self.assertTrue(result["resumed"])
        post = self.root / "Post.mp4"
        result = headless.edit_video(post, video=lower, size="480x480", fit="pad", check="media")
        self.assertTrue(result["resumed"])
        style = headless.prepare_edit(post, mode="timeline")["timeline"]["caption_style"]
        self.assertEqual(style["color"], "#EEEEEE")
        self.assertAlmostEqual(style["position"], .640625, places=4)
        self.assertAlmostEqual(style["size"], .5625, delta=.00051)
        self.assertEqual(headless.prepare_edit(lower, mode="timeline")["timeline"]["caption_style"]["position"], .75)

    def test_written_cues_and_sound_are_checked_together_and_both_count(self):
        together = Barrier(2, timeout=10)

        def check_sound(*_):
            together.wait()
            return [{"kind": "clipped_sound", "title": "Audio is distorted", "detail": "Clipping", "at": 0}]

        def read(*_):
            together.wait()
            return [[{"text": "Rain", "conf": .95, "y": .35}]]

        with mock.patch("framx.capcheck.sound_problems", check_sound), mock.patch("framx.ocr.recognize", read):
            made = headless.edit_video(self.out, video=self.video, subtitles=[{"start": .2, "end": 1.2, "text": "Rain"}])
        self.assertEqual(made["check"]["read"], 1)
        self.assertEqual(made["check"]["findings"][0]["kind"], "clipped_sound")
        self.assertEqual(made["status"], "needs_review")

    def test_written_cues_are_checked_on_screen_and_a_miss_names_its_frame(self):
        cues = [{"start": .2, "end": 1.2, "text": "Rain"}, {"start": 1.5, "end": 2.5, "text": "Sun"}]
        checked = {"scope":"full", "findings":[{"detail":"mistake"}]}
        with mock.patch("framx.delivery._full_check", return_value=checked) as full, \
                mock.patch("framx.ocr.recognize") as read:
            read.return_value = [[{"text":cue["text"], "conf":.95, "y":.35}] for cue in cues]
            result = headless.edit_video(self.out, video=self.video, subtitles=cues)
            self.assertEqual(result["status"], "decoded")
            self.assertEqual(result["check"]["scope"], "subtitles")
            self.assertEqual(result["check"]["read"], 2)
            self.assertIn("matched all 2 written cues", headless.summary(result))
            self.assertEqual(len(read.call_args.args[0]), 2)
            full.assert_not_called()
            # A single OCR substitution gets a second look at the same pixels.
            good = read.return_value
            read.side_effect = [[good[0], [{"text":"Sum", "conf":.95, "y":.35}]], [good[1]]]
            second = headless.edit_video(self.root / "Zoom.mp4", video=self.video, subtitles=cues)
            self.assertEqual(second["check"]["read"], 2)
            self.assertEqual(len(read.call_args.args[0]), 1)
            self.assertEqual(read.call_args.args[0][0].name, "f00002.large.png")
            full.assert_not_called()
            # What moves behind a line can spoil it on one frame. Two others count as well.
            lines = iter([[good[0], []], [[]], [[], good[1]]])
            read.side_effect = lambda paths, *_: next(lines) if paths else []
            crowd = headless.edit_video(self.root / "Crowd.mp4", video=self.video, subtitles=cues)
            self.assertEqual((crowd["status"], crowd["check"]["read"]), ("decoded", 2))
            read.side_effect = None
            read.return_value = [[], []]
            hidden = headless.edit_video(self.root / "Hidden.mp4", video=self.video, subtitles=cues)
            self.assertEqual((hidden["status"], hidden["check"]["scope"], hidden["check"]["read"]), ("needs_review", "subtitles", 0))
            self.assertEqual([(x["at"], x["end"]) for x in hidden["check"]["findings"]], [(.2, 1.2), (1.5, 2.5)])
            self.assertIn("could not read the written line at 0.2–1.2 s. Look at the frame at 0.67 s", headless.summary(hidden))
            self.assertIn("matched 0 of 2 written cues", headless.summary(hidden))
            # A reader that fails is named. It never starts the full check either.
            read.side_effect = RuntimeError("Apple Vision could not start.")
            failed = headless.edit_video(self.root / "Failed.mp4", video=self.video, subtitles=cues)
            self.assertEqual((failed["status"], failed["check"]["scope"]), ("decoded", "media"))
            self.assertIn("Apple Vision could not start.", headless.summary(failed))
            full.assert_not_called()
            read.reset_mock()
            asked = headless.edit_video(self.root / "Full.mp4", video=self.video, subtitles=cues, check="full")
            self.assertEqual(asked["check"], checked)
            full.assert_called_once()
            read.assert_not_called()

    def test_a_long_shot_can_follow_every_move_and_have_all_its_lines_read(self):
        """FFmpeg refuses a hundred terms in a row, and each move and each line is one."""
        talk = make_video(self.media_dir / "long.mp4", duration=40, size="320x180")
        walk = [{"faces": [[.45 + .2 * math.sin(k / 3), .3, .1, .15]], "people": []} for k in range(160)]
        cues = [{"start": .3 * k, "end": .3 * k + .25, "text": f"line {k}"} for k in range(130)]

        def read(paths, *_):
            return [[{"text": f"line {int(p.stem[1:]) - 1}", "conf": .95, "y": .7}] for p in paths]
        shot = {"source": str(talk), "in": 0, "out": 40, "focus": "follow"}
        with mock.patch("framx.follow.subjects", return_value=walk), mock.patch("framx.ocr.recognize", read):
            made = headless.edit_video(self.out, timeline={"size": "90x160", "video": [shot], "subtitles": cues})
        self.assertEqual((made["check"]["scope"], made["check"]["read"]), ("subtitles", 130))

    def test_the_default_check_stays_light_for_speech_mixes_and_camera_moves(self):
        make_index(self.video, sample_words())
        music = make_video(self.media_dir / "music.mp4", tone_hz=880)
        face = [{"faces": [[.35, .3, .1, .15]], "people": []}]
        move = {"source": str(self.video), "in": 0, "out": 2, "camera": {"from": [.4, .6, 1.2], "to": [.65, .4, 2], "land": 1.6}}
        edits = {"quote": dict(quotes=["Hello world"]), "captions": dict(cuts=[[0, 1]], captions=True), "pauses": dict(max_pause=.3),
                 "music": dict(audio={"source": str(music), "gain": -20}), "camera": dict(timeline={"video": [move]})}
        with mock.patch("framx.delivery._full_check", side_effect=AssertionError("The full check started by itself.")), \
                mock.patch("framx.follow.subjects", return_value=face):
            for name, args in edits.items():
                with self.subTest(name):
                    r = headless.edit_video(self.root / f"{name}.mp4", **({} if "timeline" in args else {"video": self.video}), **args)
                    self.assertEqual(r["check"]["scope"], "sound")
                    self.assertIn("Speech, text and composition unchecked", headless.summary(r))
        self.assertEqual(r["status"], "needs_review")
        self.assertEqual({x["kind"] for x in r["check"]["findings"]}, {"subject_cut"})
        self.assertIn("the subject is cut by the frame's left edge where it lands", headless.summary(r))

    def test_cut_out_times_unions_overlaps_and_reports_the_actual_join_without_transcription(self):
        with mock.patch("framx.index.build", side_effect=AssertionError):
            r = headless.edit_video(self.out, video=self.video, remove=[[1, 2], [0.51, 1.2], [2.5, 3]])
        self.assertEqual(r["status"], "decoded")
        self.assertEqual(r["cuts"], [[0, .51], [2, 2.5]])
        self.assertEqual(r["removed"], [{"source": [.51, 2], "at": .5}, {"source": [2.5, 3], "at": 1}])
        self.assertIn("Check 0.5 s", headless.summary(r))
        self.assertEqual(headless.prepare_edit(self.out)["timeline"]["video"][1]["in"], 2)
        for bad in ([[0, 3]], [[1, 3.2]], [[1, 1.2], [1.21, 2]], [], [[0, float('nan')]]):
            with self.assertRaises(ValueError):
                headless.edit_video(self.root / "bad.mp4", video=self.video, remove=bad)
        with self.assertRaisesRegex(ValueError, "Choose one"):
            headless.edit_video(self.root / "bad.mp4", video=self.video, cuts=[[0, 2]], remove=[[0, 1]])

    def test_cli_can_search_validate_and_replay_with_inline_rules(self):
        import subprocess
        import sys

        def cli(*args, code=0):
            p = subprocess.run([sys.executable, "-m", "framx", *args, "--json"], capture_output=True, text=True)
            self.assertEqual(p.returncode, code, p.stderr)
            return json.loads(p.stdout)

        a = headless.edit_video(self.out, video=self.video, cuts=[[0, 1.5]])
        row, = cli("app", "--inspect", "--query", "first cut")["items"]
        self.assertEqual(row["version"], a["version"])
        dst = self.root / "second cut.mp4"
        command = ("edit-video", dst, "--base", row["output"], "--version", row["version"], "--check", "media")
        for bad in ('{"version":1,"version":1}', "", '{"version":1,"require":['):
            with self.subTest(bad=bad):
                self.assertIn("error", cli(*command, "--rules", bad, code=1))
                self.assertFalse(dst.exists())
        rules = json.dumps({"version": 1, "preserve": [{"track": "mix"}]})
        made = cli(*command, "--rules", rules)
        self.assertEqual(made["comparison"]["verification"], "pass")
        self.assertEqual(cli("diff", self.out, dst, "--rules", rules)["verification"], "pass")
        self.assertIn("error", cli("app", "--inspect", "--query", "...", code=1))

    def test_cli_takes_chat_spellings_and_leaves_every_other_argument_untouched(self):
        import subprocess
        import sys

        for name in ("edit_video", "prepare_edit", "deliver_versions"):
            help_result = subprocess.run([sys.executable, "-m", "framx", name, "--help"],
                                         capture_output=True, check=True, text=True)
            self.assertIn(name.replace("_", "-"), help_result.stdout)
        path = self.root / "edit_video.mp4"
        result = subprocess.run([sys.executable, "-m", "framx", "edit_video", str(path),
                                 "--video", str(self.video), "--json", "--add-text",
                                 '{"text":"prepare_edit", "start":0, "end":1}'],
                                capture_output=True, check=True, text=True)
        self.assertEqual(json.loads(result.stdout)["output"], str(path.resolve()))
        self.assertTrue(path.with_suffix(".words.json").is_file())
        self.assertEqual(review.record(path)["request"]["overlays"][0]["text"], "prepare_edit")

    def test_empty_cli_arguments_never_become_a_whole_video_edit(self):
        import subprocess
        import sys
        for field, value in (("--remove", "null"), ("--selection", "null"), ("--cuts", "")):
            with self.subTest(field=field):
                r = subprocess.run([sys.executable, "-m", "framx", "edit-video", str(self.out),
                                    "--video", str(self.video), field, value, "--json"], capture_output=True, text=True)
                self.assertNotEqual(r.returncode, 0)
                self.assertIn("error", json.loads(r.stdout))
                self.assertFalse(self.out.exists())

    def test_omit_one_repeated_word_with_source_protection(self):
        words = sample_words()
        words[0]["w"] = words[2]["w"] = "Wait"
        make_index(self.video, words)
        data = headless.prepare_edit(self.video, words=True, offset=1, limit=1)
        self.assertEqual(data["passages"][0]["words"][0]["number"], 3)
        self.assertIn("#3 Wait", headless.summary(data))
        request = {"transcript":data["transcript"], "words":[3, 3]}
        r = headless.edit_video(self.out, video=self.video, remove=request, captions=True, check="media")
        self.assertEqual(r["removed"][0]["source"], edit.span(words, 2, 2))
        self.assertEqual(self.out.with_suffix(".srt").read_text().count("Wait"), 1)
        self.assertTrue(self.out.with_suffix(".srt").read_text().rstrip().endswith("fast."))
        new = self.root / "other.mp4"
        for bad in ({"words": [False]}, {"words": [5]}, {"words": []}, {"sentences": [0]}, {"foo": []}):
            with self.assertRaises(ValueError):
                headless.edit_video(new, video=self.video, remove={"transcript": data["transcript"], **bad}, dry_run=True)
        words[2]["w"] = "Was"
        make_index(self.video, words)
        with self.assertRaisesRegex(ValueError, "transcript changed"):
            headless.edit_video(new, video=self.video, remove=request)
        self.assertFalse(new.exists())

    def test_omit_sentences_and_words_through_an_mcp_client(self):
        import asyncio
        from mcp import Client
        from framx import server
        make_index(self.video, sample_words())

        async def main():
            async with Client(server.mcp) as client:
                source = {"video": str(self.video), "pictures": False}
                read = (await client.call_tool("prepare_edit", {**source, "words":True})).structured_content
                self.assertEqual(read["passages"][0]["words"][1]["number"], 2)
                result = await client.call_tool("edit_video", {**source, "output":str(self.out), "dry_run":True,
                    "remove": {"transcript":read["transcript"], "sentences":[1], "words":[3,1]}})
                self.assertFalse(result.is_error)
                self.assertEqual(result.structured_content["cuts"], [[0, .13],[2.04,3]])
                self.assertFalse(self.out.exists())
        asyncio.run(main())

    def test_timed_cut_decodes_without_a_model_or_browser(self):
        with mock.patch("framx.index.build", side_effect=AssertionError), \
                mock.patch("framx.capcheck.run", side_effect=AssertionError), \
                mock.patch("webbrowser.open", side_effect=AssertionError):
            r = headless.edit_video(self.out, video=self.video, cuts=[[1.5, 2.5], [0, 0.5]])
        self.assertEqual(r["status"], "decoded")
        self.assertEqual(r["check"]["scope"], "media")
        self.assertTrue(r["media"]["audio"])
        self.assertAlmostEqual(r["media"]["duration"], 1.5, delta=0.1)
        self.assertEqual(r["media"]["frames"], 45)
        self.assertEqual(review.record(self.out)["cuts"], [[1.5, 2.5], [0, 0.5]])
        self.assertEqual(json.loads(self.out.with_suffix(".words.json").read_text())["output"], str(self.out.resolve()))
        self.assertEqual(r["version"], str(self.out.stat().st_mtime_ns))
        self.assertTrue(headless.sheet(r).startswith(b"\xff\xd8"))
        self.assertIn("framx review", r["open"])

    def test_review_command_carries_only_custom_library_paths(self):
        import shlex
        from framx import delivery
        paths = {"FRAMX_CACHE": str(self.root / "editor's cache"), "FRAMX_DATA": str(self.root / "剪辑 数据")}
        with mock.patch.dict(os.environ, {**paths, "FRAMX_TEST_KEY": "never-copy-this"}):
            r = headless.edit_video(self.out, video=self.video, cuts=[[0, 1]])
            parts = shlex.split(r["open"])
            self.assertEqual(dict(p.split("=", 1) for p in parts[:-3]), paths)
            self.assertEqual(parts[-3:], ["framx", "review", str(self.out.resolve())])
        with mock.patch.dict(os.environ, {"FRAMX_CACHE": "", "FRAMX_DATA": ""}):
            self.assertEqual(delivery._command("review", self.out), f"framx review {shlex.quote(str(self.out))}")

    def test_time_limit_preserves_speed_and_rejects_a_single_frame_over(self):
        result = headless.edit_video(self.out, video=self.video, cuts=[[0, 1], [2, 3]], max_duration=2.5)
        self.assertEqual((result["speed"], result["frames"]), (1, 60))
        self.assertEqual(result["spans"], [[0, 1], [1, 2]])
        self.assertIn("Within the 2.5 s limit", headless.summary(result))
        out = self.root / "long.mp4"
        for plan in [False, True]:
            with self.assertRaisesRegex(ValueError, r"2\.033 s, over"):
                headless.edit_video(out, video=self.video, cuts=[[0, 2.033]], max_duration=2, dry_run=plan)
            self.assertFalse(out.exists())
            self.assertFalse(out.with_suffix(".words.json").exists())
        with mock.patch("framx.delivery._decode", return_value={"duration": 2.01}):
            with self.assertRaisesRegex(ValueError, "streams run"):
                headless.edit_video(out, video=self.video, cuts=[[0, 2]], max_duration=2)
        self.assertFalse(out.exists())

    def test_retime_requires_an_explicit_request_and_survives_reopen(self):
        args = dict(video=self.video, cuts=[[0, 0.75], [1, 1.75]])
        r = headless.edit_video(self.out, **args, retime_to=2, max_duration=2)
        self.assertEqual(r["frames"], 60)
        self.assertEqual(r["speed"], .75)
        self.assertEqual([v["speed"] for v in headless.prepare_edit(self.out)["timeline"]["video"]], [.75, .75])
        out = self.root / "fast.mp4"
        self.assertEqual(headless.edit_video(out, **args, speed=1.5, dry_run=True)["duration"], 1)
        for bad in [dict(speed=0), dict(speed=101), dict(retime_to=2, speed=2), dict(retime_to=0),
                    dict(max_duration=-1), dict(max_duration=float("nan")), dict(retime_to=.001)]:
            with self.assertRaises(ValueError):
                headless.edit_video(out, **args, **bad)
        self.assertFalse(out.exists())

    def test_common_guesses_about_timeline_fields_get_a_working_example(self):
        for bad in [{"clips": [{}]}, {"video": [{"path": str(self.video)}]},
                    {"video": [{"source": str(self.video), "start_time": 0, "end_time": 1}]}]:
            with self.assertRaisesRegex(ValueError, r'cuts=\[\[2,5\]\].+"in":2,"out":5'):
                headless.edit_video(self.out, timeline=bad)
        with self.assertRaisesRegex(ValueError, "Moving clip"):
            headless.edit_video(self.out, timeline={"video": [{"source": str(self.video), "duration": 1}]})
        self.assertFalse(self.out.exists())

    def test_misspelled_or_misplaced_fields_fail_instead_of_claiming_a_revision(self):
        valid = {"video": [{"source": str(self.video), "in": 0, "out": 2}], "captions": False,
                 "overlays": [{"text": "Hello", "position": "top"}]}
        for key, partial in (("subtitels", {"subtitels": []}),
                             ("speeed", {"video": [{**valid["video"][0], "speeed": 2}]}),
                             ("box", {"overlays": [{"text":"Hello", "box":[0,0,.5,.5]}]}),
                             ("position", {"overlays": [{"source":str(self.video), "position":"left"}]}),
                             ("duration", {"audio":[{"source": str(self.video), "duration":.2}]})):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, key):
                headless.edit_video(self.out, timeline={**valid, **partial}, dry_run=True)
        first = headless.edit_video(self.out, timeline=valid, check="media")
        dest = self.root / "v2.mp4"
        with self.assertRaisesRegex(ValueError, "Did you mean position"):
            headless.edit_video(dest, base=self.out, version=first["version"],
                                replace={"/overlays/0": {"text":"Hello", "postion":"bottom"}})
        self.assertFalse(dest.exists())

    def test_speech_context_quote_order_and_burned_captions(self):
        w = sample_words()
        w[2].update(w="Build.", p=0.1)
        make_index(self.video, w)
        info = headless.prepare_edit(self.video, query="world")
        self.assertEqual(info["mode"], "speech")
        self.assertTrue(info["passages"][0]["match"])
        self.assertEqual(info["passages"][1]["text"], "Build.")
        self.assertTrue(info["passages"][1]["uncertain"])
        with mock.patch("framx.capcheck.check_video", return_value={
                "version": "checked", "notice": "No second listen", "accepted": [], "measurements": [],
                "findings": [{"kind": "wrong", "title": "Check this", "detail": "Read this", "at": 0.1, "end": 0.2}]}) as check:
            r = headless.edit_video(self.out, video=self.video, quotes=["BUILD", "Hello, world!"], version=info["version"], check="full")
        self.assertFalse(check.call_args.kwargs["use_cloud"])
        self.assertEqual(check.call_args.kwargs["expected_version"], r["version"])
        self.assertEqual(r["status"], "needs_review")
        self.assertEqual(r["check"]["findings"][0]["at"], 0.1)
        self.assertEqual(r["check"]["notice"], "No second listen")
        self.assertEqual(review.record(self.out)["cuts"], [edit.span(w, 2, 2), edit.span(w, 0, 1)])
        self.assertIn("Build", self.out.with_suffix(".srt").read_text())
        self.assertIn("Hello world", self.out.with_suffix(".srt").read_text())

    def test_selection_is_whole_words_case_insensitive_punctuation_tolerant_and_unambiguous(self):
        w = sample_words()
        w[0]["w"], w[2]["w"] = "Hi", "HI"
        idx = make_index(self.video, w)
        with self.assertRaisesRegex(ValueError, "more than once.*0.13.*1.53"):
            headless.edit_video(self.out, video=self.video, quotes=["hi"])
        with self.assertRaisesRegex(ValueError, "exact"):
            headless.edit_video(self.out, video=self.video, quotes=["wor"])
        self.assertFalse(self.out.exists())
        self.assertEqual(headless.quote_ranges(idx, ["HI. Fast!"]), [edit.span(w, 2, 3)])
        for row, word in zip(w, ["你", "好。", "剪", "片！"]):
            row["w"] = word
        idx = make_index(self.video, w, language="zh")
        self.assertEqual(headless.quote_ranges(idx, ["剪片", "你 好"]), [edit.span(w, 2, 3), edit.span(w, 0, 1)])

    def test_inclusive_quote_and_one_sided_bounds_must_identify_one_cut(self):
        words = sample_words()
        idx = make_index(self.video, words)
        self.assertEqual(headless.quote_ranges(idx, {"from":"Hello", "through":"fast"}),
                         [edit.span(words, 0, 3)])
        self.assertEqual(headless.quote_ranges(idx, {"through":"WORLD"}),
                         [[0, edit.span(words, 0, 1)[1]]])
        self.assertEqual(headless.quote_ranges(idx, {"from":"Build fast."}),
                         [[edit.span(words, 2, 3)[0], 3.]])
        for bad in ({"from":"here"}, {"from":"..."}, {"through":1}, {}, {"to":"world"},
                    {"from":"fast", "through":"Hello"}, {"from":"Hello", "through":"fas"}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                headless.quote_ranges(idx, bad)
        for w, text in zip(words, ["今天", "好。", "再", "好！"]):
            w["w"] = text
        idx = make_index(self.video, words, language="zh")
        self.assertEqual(headless.quote_ranges(idx, {"from":"再", "through":"好"}),
                         [edit.span(words, 2, 3)])
        with self.assertRaisesRegex(ValueError, "more than once.*1.27.*2.75"):
            headless.quote_ranges(idx, {"from":"今天", "through":"好"})
        with self.assertRaisesRegex(ValueError, "whole-word"):
            headless.quote_ranges(idx, {"from":"天"})

    def test_invalid_quote_does_not_start_transcription(self):
        with mock.patch.object(headless, "_indexed", side_effect=AssertionError):
            for quotes in ([], {}, ["!"], {"first":"yes"}, {"through":None}):
                with self.subTest(quotes=quotes), self.assertRaisesRegex(ValueError, "quotes needs"):
                    headless.edit_video(self.out, video=self.video, quotes=quotes)

    def test_quote_range_in_shell_and_a_second_cut_by_mcp_keep_the_original_tracks(self):
        import asyncio
        import subprocess
        import sys
        from mcp import Client
        from framx import server

        make_index(self.video, sample_words())
        cli = subprocess.run([sys.executable, "-m", "framx", "edit-video", str(self.out), "--video", str(self.video),
                              "--quote-range", "Hello", "Fast", "--json", "--check", "media", "--sidecars", "srt"],
                             capture_output=True, text=True, timeout=60)
        self.assertEqual(cli.returncode, 0, cli.stderr)
        self.assertEqual(json.loads(cli.stdout)["cuts"], [[.13, 2.75]])
        self.assertIn("world", self.out.with_suffix(".srt").read_text())

        new = self.root / "First sentence.mp4"
        async def run():
            async with Client(server.mcp) as client:
                result = await client.call_tool("edit_video", {"video":str(self.out.resolve()),
                    "output":str(new.resolve()), "quotes":{"through":"world."},
                    "sidecars":"srt", "pictures":False, "check":"media"})
                self.assertFalse(result.is_error, result.content[0])
                self.assertEqual(result.structured_content["cuts"], [[.13,1.27]])
                self.assertEqual(result.structured_content["resumed"]["base"], str(self.out.resolve()))
        with mock.patch("framx.index.build", side_effect=AssertionError("should use the source words")):
            asyncio.run(run())
        self.assertEqual(review.record(new)["timeline"]["video"][0]["source"], str(self.video.resolve()))
        self.assertIn("Hello", new.with_suffix(".srt").read_text())
        self.assertNotIn("Build", new.with_suffix(".srt").read_text())

    def test_later_chat_adds_speech_on_original_cuts_then_compiles_a_quote_list(self):
        make_index(self.video, sample_words())
        first = headless.edit_video(self.out, video=self.video, cuts=[[0,1.4],[1.5,3]],
                                    add_text={"text":"Archive", "shot":0}, captions=False, sidecars="none", check="media")
        subtitles = self.root / "Subtitled.mp4"
        with mock.patch("framx.headless.index.build", side_effect=AssertionError("transcribed a flattened movie")):
            result = headless.edit_video(subtitles, video=self.out, captions=True, caption_style={"position":.8},
                                         check="media")
            self.assertEqual(result["resumed"]["version"], first["version"])
            self.assertTrue(result["same_audio_packets"])
            track = review.record(subtitles)["request"]
            self.assertTrue(track["captions"])
            self.assertEqual(track["caption_style"]["position"], .8)
            self.assertEqual([c["source"] for c in track["video"]], [str(self.video.resolve())]*2)
            self.assertEqual(track["overlays"][0]["text"], "Archive")
            self.assertIn("Hello", subtitles.with_suffix(".srt").read_text())
            second = self.root / "Quotes.mp4"
            picked = headless.edit_video(second, video=subtitles, quotes=["Build fast", "Hello world"], check="media")
            self.assertGreater(picked["cuts"][0][0], picked["cuts"][-1][0])
            self.assertEqual(picked["resumed"]["version"], result["version"])
            edit = review.record(second)["request"]
            self.assertEqual(edit["video"][0]["source"], str(self.video.resolve()))
            self.assertEqual(edit["overlays"][0]["text"], "Archive")
            self.assertGreater(edit["overlays"][0]["start"], 0)

    def test_speech_revisions_keep_layers_and_use_the_correct_transcript(self):
        words = sample_words()
        make_index(self.video, words)
        first = headless.edit_video(self.out, video=self.video, captions=True, check="media", sidecars="none",
                                    add_text={"text":"Guide", "start":1.8, "end":2.4})
        destination = self.root / "tight.mp4"
        with mock.patch("framx.headless.index.build", side_effect=AssertionError("transcribed rendered mix")):
            tight = headless.edit_video(destination, video=self.out, max_pause=.2, check="media")
        self.assertEqual(tight["cuts"], [[0, 1.22], [1.58, 3]])
        self.assertEqual(tight["resumed"]["version"], first["version"])
        saved = review.record(destination)["request"]
        self.assertEqual([c["source"] for c in saved["video"]], [str(self.video.resolve())]*2)
        self.assertEqual(saved["overlays"][0]["start"], 1.44)
        self.assertTrue(saved["captions"])

        make_index(self.out, words)
        data = headless.prepare_edit(self.out, mode="speech", words=True)
        pick = {"transcript": data["transcript"], "sentences": [2]}
        second = self.root / "line.mp4"
        result = headless.edit_video(second, video=self.out, selection=pick, check="media")
        self.assertEqual(result["cuts"], [edit.span(words, 2, 3)])
        self.assertEqual(review.record(second)["request"]["overlays"][0]["text"], "Guide")
        self.assertNotIn("Hello", second.with_suffix(".srt").read_text())
        third = self.root / "skip.mp4"
        removal = {"transcript": data["transcript"], "words": [3]}
        drop = headless.edit_video(third, video=self.out, remove=removal, check="media")
        self.assertEqual(drop["removed"][0]["source"], edit.span(words, 2, 2))
        self.assertEqual(review.record(third)["request"]["video"][0]["source"], str(self.video.resolve()))
        self.assertNotIn("Build", third.with_suffix(".srt").read_text())
        words[1].update(w="again.")
        make_index(self.out, words)
        with self.assertRaisesRegex(ValueError, "transcript changed"):
            headless.edit_video(self.root / "stale.mp4", video=self.out, selection=pick, check="media")

    def test_tightening_does_not_delete_a_silent_cutaway_between_lines(self):
        make_index(self.video, sample_words())
        path = str(self.video.resolve())
        clips = [{"source":path, "out":1.5}, {"source":path, "mute":True, "out":2},
                 {"source":path, "in":1.5, "out":3}]
        headless.edit_video(self.out, timeline={"video":clips, "captions":True}, check="media")
        result = headless.edit_video(self.root / "short.mp4", video=self.out, max_pause=.1, check="media")
        self.assertEqual(result["frames"], 150)
        self.assertEqual(result["cuts"], [[0, 1.5], [0, 2], [1.5, 3]])

    def test_quote_range_uses_playback_order_and_skips_unheard_words(self):
        make_index(self.video, sample_words())
        headless.edit_video(self.out, video=self.video, cuts=[[1.5, 2.8], [.1, 1.3]],
                            add_text={"text":"End", "last":.6}, check="media", sidecars="none")
        last = self.root / "Last.mp4"
        call = dict(output=last, video=self.out, check="media", sidecars="none")
        with self.assertRaisesRegex(ValueError, "precede"):
            headless.edit_video(**call, quotes={"from":"Hello", "through":"fast"})
        self.assertFalse(last.exists())
        cut = headless.edit_video(**call, quotes={"from":"Fast", "through":"WORLD"})
        self.assertEqual(cut["cuts"], [[2.04, 2.8], [.1, 1.27]])
        self.assertEqual(cut["titles"][0]["text"], "End")
        with self.assertRaisesRegex(ValueError, "whole-word"):
            headless.edit_video(self.root / "no.mp4", video=last, quotes={"through":"Build"}, dry_run=True)

    def test_final_syllable_at_eof_cannot_round_the_selection_past_the_movie(self):
        from framx import passages
        words = sample_words()
        words[-1].update(e=2.6667, off=2.6667, cut_after=2.6667)
        idx = make_index(self.video, words)
        idx.meta["duration"] = 2.6667
        expected = [[1.53, 2.6667]]
        self.assertEqual(passages.resolve(idx, {"transcript": passages.identity(idx), "sentences": [2]}), expected)
        self.assertEqual(headless.quote_ranges(idx, ["Build fast"]), expected)
        with self.assertRaisesRegex(ValueError, "within the video"):
            headless.edit_video(self.out, video=self.video, cuts=[[1.53, 3.01]], dry_run=True)

    def test_queries_bridge_short_gaps_and_page_without_duplicating_sentences(self):
        w = sample_words()
        for row, word in zip(w, ["Teams.", "Decide.", "Teams.", "Ship."]):
            row["w"] = word
        make_index(self.video, w)
        page = headless.prepare_edit(self.video, query="teams", limit=2)
        other = headless.prepare_edit(self.video, query="teams", offset=page["next_offset"], limit=2)
        self.assertEqual([s["text"] for s in page["passages"] + other["passages"]],
                         ["Teams.", "Decide.", "Teams.", "Ship."])
        self.assertIsNone(other["next_offset"])

    def test_sentence_numbers_survive_search_repetition_and_changes_to_the_page(self):
        w = sample_words()
        for row, word in zip(w, ["Hello.", "One.", "Hello.", "Two."]):
            row["w"] = word
        make_index(self.video, w)
        first = headless.prepare_edit(self.video, query="Hello", limit=2)
        second = headless.prepare_edit(self.video, offset=2)
        self.assertEqual(first["transcript"], second["transcript"])
        self.assertEqual([p["number"] for p in second["passages"]], [3,4])
        self.assertIn("#3 [", headless.summary(second))
        selection = {"transcript": first["transcript"], "sentences": [3, 4, 1]}
        result = headless.edit_video(self.out, video=self.video, selection=selection, check="media")
        self.assertEqual(result["cuts"], [edit.span(w, 2, 3), edit.span(w, 0, 0)])
        self.assertEqual(review.record(self.out)["cuts"], result["cuts"])
        self.assertIn("Two.", self.out.with_suffix(".srt").read_text())
        self.assertNotIn("One.", self.out.with_suffix(".srt").read_text())
        self.assertEqual(result["speed"], 1)
        for invalid in [[], [True], [-1], [0], [1, 5], ["1"]]:
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, "sentence numbers"):
                headless.edit_video(self.root / "bad.mp4", video=self.video,
                                     selection={**selection, "sentences": invalid})
        w[3].update(w="Different.")
        make_index(self.video, w)
        with self.assertRaisesRegex(ValueError, "transcript changed"):
            headless.edit_video(self.root / "bad.mp4", video=self.video, selection=selection)
        self.assertFalse((self.root / "bad.mp4").exists())

    def test_long_talk_has_bounded_outline_with_real_lines_and_working_offsets(self):
        w = [dict(sample_words()[0], w=f"Topic{i}.", s=i/100, e=(i+1)/100) for i in range(174)]
        idx = make_index(self.video, w)
        long_page = headless.prepare_edit(self.video, limit=150)
        self.assertEqual(len(long_page["passages"]), 80)
        self.assertEqual(long_page["next_offset"], 80)
        self.assertIn("Continue at offset 80", headless.summary(long_page))
        data = headless.prepare_edit(self.video, limit=12)
        self.assertLessEqual(len(data["outline"]), 12)
        self.assertEqual(data["outline"][-1]["through"], len(w))
        for row in data["outline"]:
            self.assertEqual(row["text"], idx.sentences[row["sample"]-1]["text"])
            p = headless.prepare_edit(self.video, offset=row["offset"], limit=1)
            self.assertEqual(p["passages"][0]["number"], row["offset"]+1)
            self.assertEqual(p["transcript"], data["transcript"])
        self.assertNotIn("outline", headless.prepare_edit(self.video, query="topic6"))
        self.assertNotIn("outline", headless.prepare_edit(self.video, offset=48))

    def test_dry_run_leaves_no_file_even_when_words_exist(self):
        make_index(self.video, sample_words())
        out = self.root / "new" / "preview.mp4"
        r = headless.edit_video(out, video=self.video, quotes=["Hello world"], dry_run=True)
        self.assertEqual(r["status"], "planned")
        self.assertTrue(r["captions"])
        self.assertFalse(out.parent.exists())
        self.assertFalse(render.record_path(out).exists())

    def test_app_folder_alias_and_earlier_record_open_in_another_chat(self):
        from framx import local_cut
        link = self.root / "linked"
        link.symlink_to(self.media_dir, target_is_directory=True)
        out = local_cut.new_title(link, {"title": ["One more"], "duration": 1, "size": "1080x1080",
                                         "motion": {"style": "wave"}})
        via_link = link / out.relative_to(self.media_dir.resolve())
        self.assertEqual(out, out.resolve())
        self.assertEqual(review.record(out)["output"], str(out))
        self.assertEqual(headless.prepare_edit(via_link)["mode"], "timeline")
        record = render.record_path(out)
        old = {**review.record(out), "output": str(via_link)}
        record.write_text(json.dumps(old))
        self.assertEqual(headless.prepare_edit(out)["timeline"], old["request"])
        record.write_text(json.dumps({**old, "output": str(self.out)}))
        with self.assertRaisesRegex(ValueError, "changed"):
            headless.prepare_edit(out)

    def test_never_overwrite_a_movie_sidecar_or_dangling_link(self):
        for item in (self.out, self.out.with_suffix(".srt"), self.out.with_suffix(".words.json")):
            item.write_text("keep")
            with self.assertRaisesRegex(ValueError, "exists"):
                headless.edit_video(self.out, video=self.video)
            self.assertEqual(item.read_text(), "keep")
            item.unlink()
        self.out.symlink_to(self.root / "missing.mp4")
        with self.assertRaisesRegex(ValueError, "exists"):
            headless.edit_video(self.out, video=self.video)
        self.assertFalse((self.root / "missing.mp4").exists())

    def test_reopen_actual_request_and_change_one_title_preserving_sound(self):
        tl = {"video": [{"source": str(self.video), "in": 0, "out": 2.5}],
              "overlays": [{"text": "Teams", "start": 0, "end": 2.0, "position": "top"}]}
        first = headless.edit_video(self.out, timeline=tl, check="media")
        old = self.out.read_bytes()
        edit_info = headless.prepare_edit(self.out)
        self.assertEqual(edit_info["mode"], "timeline")
        self.assertEqual(edit_info["timeline"], tl)
        self.assertEqual(edit_info["version"], first["version"])
        revised = self.root / "second.mp4"
        change = {"base": self.out, "version": first["version"], "replace": {"/overlays/0/text": "Ship together"}}
        plan = headless.edit_video(revised, **change, dry_run=True)
        r = headless.edit_video(revised, **change, check="media", rules={"version": 1, "preserve": [{"track": "mix"}]})
        self.assertEqual(plan["edits"], r["edits"])
        self.assertIn('/overlays/0 text Teams → "Ship together"', headless.summary(plan))
        self.assertEqual(r["comparison"]["verification"], "pass")
        self.assertTrue(any(c["track"] == "picture" for c in r["comparison"]["changes"]))
        self.assertEqual(r["reused"], "mix")
        reopened = headless.prepare_edit(revised)
        self.assertEqual(reopened["timeline"]["overlays"][0]["text"], "Ship together")
        change = reopened["revision"]
        self.assertTrue(change["available"])
        self.assertEqual(change["base"], str(self.out.resolve()))
        self.assertEqual(change["version"], first["version"])
        self.assertEqual(change["verification"], "pass")
        self.assertEqual(change["first_review"], r["comparison"]["first_review"])
        self.assertEqual(change["edits"], [{"path": "/overlays/0/text", "before": "Teams", "after": "Ship together"}])
        self.assertNotIn(".framx-", json.dumps(change))
        self.assertIn("Ship together", headless.summary(reopened))
        text = headless.summary(reopened, mcp=True)
        self.assertIn("replace_text=", text)
        self.assertIn('"verification":"pass"', text)
        self.assertNotIn('"tolerances":', text)
        self.assertIn("tolerances", change)
        self.assertEqual(self.out.read_bytes(), old)
        self.assertEqual(headless.prepare_edit(self.out)["timeline"], tl)

    def test_identical_mtime_cannot_reuse_a_moved_or_replaced_pair_verdict(self):
        first = headless.edit_video(self.out, video=self.video)
        revised = self.root / "second.mp4"
        headless.edit_video(revised, base=self.out, version=first["version"], size="320x320", check="media",
                            rules={"version": 1, "preserve": [{"track": "picture"}]})
        self.assertEqual(headless.prepare_edit(revised)["revision"]["verification"], "fail")
        for path in (revised, self.out):
            original, stat = path.read_bytes(), path.stat()
            path.write_bytes(original + b"extra")
            os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
            stale = headless.prepare_edit(revised)["revision"]
            self.assertFalse(stale["available"])
            self.assertNotIn("verification", stale)
            self.assertIn("changed", stale["reason"])
            path.write_bytes(original)
            os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        self.out.unlink()
        after = headless.prepare_edit(revised)
        self.assertFalse(after["revision"]["available"])
        self.assertNotIn("rules", after["revision"])
        self.assertIn("timeline", after)

    def test_unknown_or_failed_preservation_not_success(self):
        first = headless.edit_video(self.out, video=self.video)
        r = headless.edit_video(self.root / "crop.mp4", base=self.out, version=first["version"],
                                size="320x320", check="media",
                                rules={"version": 1, "preserve": [{"track": "picture"}]})
        self.assertEqual(r["status"], "needs_review")
        self.assertEqual(r["comparison"]["verification"], "fail")

    def test_guard_old_revision_wrong_pointer_and_external_changes(self):
        headless.edit_video(self.out, video=self.video)
        new = self.root / "new.mp4"
        with self.assertRaisesRegex(ValueError, "version"):
            headless.edit_video(new, base=self.out, version="200", replace={"/video/0/in": 1})
        v = headless.prepare_edit(self.out)["version"]
        for p, why in {"/video/0/into": "'into' at video.0.*Did you mean in", "/fade_outt": "Did you mean fade_out", "/video/-1/in": "path",
                       "video/1": "path", "/video/": "path", "/videos/3": "path", "/video/0/transition/type": "path"}.items():
            with self.subTest(pointer=p), self.assertRaisesRegex(ValueError, why):
                headless.edit_video(new, base=self.out, version=v, replace={p: 1.2})
        for p, value, why in (("/video/0", None, "remove="), ("/video", None, "remove="), ("/audio", 5, "audio")):
            with self.subTest(pointer=p, value=value), self.assertRaisesRegex(ValueError, why):
                headless.edit_video(new, base=self.out, version=v, replace={p: value})
        os.utime(self.out, (500, 500))  # the same movie with another date, as from a backup
        self.assertEqual(headless.prepare_edit(self.out)["version"], str(500 * 10**9))
        with self.out.open("ab") as f:
            f.write(b"\0")
        with self.assertRaisesRegex(ValueError, "changed"):
            headless.prepare_edit(self.out)
        self.assertFalse(new.exists())

    def test_shot_sheet_uses_the_source_and_preserves_speech_index(self):
        make_index(self.video, sample_words(), [{"i": i, "s": i, "e": i+1} for i in range(3)])
        with mock.patch("framx.index.build", side_effect=AssertionError):
            prep = headless.prepare_edit(self.video, mode="shots")
        self.assertEqual([s["cut"] for s in prep["shots"]], [[0, 1], [1, 2], [2, 3]])
        self.assertTrue(headless.sheet(prep).startswith(b"\xff\xd8"))
        self.assertEqual(len(edit.Index(self.video).words), 4)

    def test_changed_source_blocks_revision_even_if_output_has_not_changed(self):
        v = headless.edit_video(self.out, video=self.video)["version"]
        os.utime(self.video, (self.out.stat().st_mtime + 10,)*2)
        new = self.root / "next.mp4"
        with self.assertRaisesRegex(ValueError, "Teams talk.mp4 changed"):
            headless.edit_video(new, base=self.out, version=v, size="320x320", check="media")
        self.assertFalse(new.exists())

    def test_tightening_preserves_clip_boundaries_and_short_pauses(self):
        make_index(self.video, sample_words())
        r = headless.edit_video(self.out, video=self.video, max_pause=0.2, check="media")
        self.assertEqual(r["cuts"], [[0, 1.22], [1.58, 3]])
        with self.assertRaisesRegex(ValueError, "max_pause"):
            headless.edit_video(self.root / "test.mp4", video=self.video, max_pause=-2)

    def test_failed_encode_cannot_publish_any_new_files(self):
        with mock.patch("framx.delivery._decode", side_effect=RuntimeError("bad stream")):
            with self.assertRaisesRegex(RuntimeError, "bad stream"):
                headless.edit_video(self.out, video=self.video)
        self.assertFalse(render.record_path(self.out).exists())
        self.assertFalse(list(self.root.glob("first cut*")))

    def test_collision_during_publish_preserves_other_writers_file(self):
        from framx import storage
        real = storage.link

        def write(src, dst):
            if dst.name == self.out.name:
                dst.write_text("mine")
            return real(src, dst)

        with mock.patch.object(storage, "link", side_effect=write):
            with self.assertRaises(FileExistsError):
                headless.edit_video(self.out, video=self.video)
        self.assertEqual(self.out.read_text(), "mine")
        self.assertFalse(self.out.with_suffix(".words.json").exists())
        self.assertFalse(render.record_path(self.out).exists())

    def test_shell_edit_in_current_directory_then_another_process(self):
        import subprocess
        import sys

        def run(output, source, *flags):
            return subprocess.run([sys.executable, "-m", "framx", "edit-video", output, "--video", source,
                                   "--sidecars", "none", *flags], cwd=self.media_dir, capture_output=True,
                                  text=True, check=True)

        first = run("Clip.mp4", self.video.name, "--cuts", "[[0.5,2.5]]")
        self.assertNotIn("% ", first.stderr)
        self.assertIn("Decoded", first.stdout)
        self.assertIn("bytes", first.stdout)
        self.assertIn("Clip.mp4", first.stdout)
        second = run("Sped up.mp4", "Clip.mp4", "--trim", "0.2", "0.4", "--speed", "2", "--progress", "--json")
        self.assertIn("% ", second.stderr)
        data = json.loads(second.stdout)
        self.assertEqual(data["trim"], [.2, .4])
        self.assertEqual(data["input_media"]["duration"], 2)
        self.assertAlmostEqual(data["duration"], .7)
        self.assertEqual(data["cuts"], [[.7, 2.1]])
        record = review.record(self.media_dir / "Sped up.mp4")
        self.assertEqual(record["request"]["video"][0]["source"], str(self.video.resolve()))
        self.assertEqual(len(list(self.media_dir.iterdir())), 3)

    def test_repeated_shell_previews_have_private_paths_outside_the_delivery(self):
        from pathlib import Path
        import subprocess
        import sys

        scratch = self.root / "scratch"
        scratch.mkdir()
        paths = set()
        for i in range(2):
            args = [sys.executable, "-m", "framx", "edit-video", str(self.media_dir / f"Cut{i}.mp4"),
                    "--video", str(self.video), "--sidecars", "none", "--sheet", "auto", "--listen", "auto", "--json"]
            proc = subprocess.run(args, check=True, capture_output=True, text=True, env={**os.environ, "TMPDIR": str(scratch)})
            row = json.loads(proc.stdout)
            for key, prefix in ((row["sheet"], b"\xff\xd8"), (row["audio_excerpt"]["path"], b"RIFF")):
                path = Path(key)
                self.assertTrue(path.is_relative_to(scratch.resolve()))
                self.assertTrue(path.read_bytes().startswith(prefix))
                self.assertEqual(path.parent.stat().st_mode & 0o077, 0)
                paths.add(path)
        self.assertEqual(len(paths), 4)
        self.assertEqual(len(list(self.media_dir.iterdir())), 3)

    def test_single_preview_uses_the_proposed_frames_and_leaves_the_export_path_free(self):
        import cv2
        import numpy as np

        # A selected frame on either side of a hard cut. The frame at the
        # cut must come from the next shot even for a fractional clock.
        request = {"size": "320x180", "fps": "30000/1001",
                   "video": [{"color": "#bb1717", "duration": 1.001}, {"color": "#143fc1", "duration": 1.001}]}
        args = dict(output=self.out, timeline=request, preview_times=[.995, 1.001], sidecars="none")
        samples = []
        for dry in [True, False]:
            result = headless.edit_video(**args, preview=samples.append, dry_run=dry)
            self.assertEqual(result["preview_frames"], [29, 30])
            self.assertEqual(result["preview_times"], [.995, 1.001])
            self.assertNotIn("sheet", result)
            self.assertEqual(self.out.exists(), not dry)
            self.assertEqual(len(samples), 1 if dry else 2)
            pixels = cv2.imdecode(np.frombuffer(samples[-1], np.uint8), cv2.IMREAD_COLOR)
            h, w = pixels.shape[:2]
            self.assertGreater(int(pixels[h//2, w//4, 2]), 155)
            self.assertLess(int(pixels[h//2, w//4, 0]), 60)
            self.assertGreater(int(pixels[h//2, 3*w//4, 0]), 155)
            self.assertLess(int(pixels[h//2, 3*w//4, 2]), 60)
        self.assertEqual(review.record(self.out)["request"]["video"], request["video"])

    def test_single_preview_rejects_invalid_times_before_rendering_or_publishing(self):
        with mock.patch.object(render, "_encode", side_effect=AssertionError("encoded an invalid preview")):
            for dry in (True, False):
                for times in ([], [0]*7, [-.1], [.1, 2.0], [True], ["1"], [float("inf")], [float("nan")], 0):
                    with self.subTest(dry=dry, times=times), self.assertRaisesRegex(ValueError, "preview"):
                        headless.edit_video(self.out, video=self.video, cuts=[[0, 2]], fps=30, dry_run=dry,
                                            preview_times=times, preview=lambda _: self.fail("image leaked"))
        self.assertFalse(self.out.exists())

    def test_agent_can_ask_for_a_preview_before_a_mobile_revision(self):
        import asyncio
        from mcp import Client
        from framx import server

        headless.edit_video(self.out, video=self.video, captions=False, sidecars="none")
        original = self.out.read_bytes()
        output = self.root / "Social" / "Phone.mp4"

        async def run():
            async with Client(server.mcp) as client:
                args = {"video": str(self.out), "output": str(output), "size": "180x320", "fit": "contain",
                        "preview_times": [0, 1.6], "dry_run": True, "sidecars": "none",
                        "add_text": {"position": "top-left", "end": 1, "text": "Start"}}
                draft = await client.call_tool("edit_video", args)
                self.assertFalse(draft.is_error, draft.content[0].text)
                self.assertEqual([item.type for item in draft.content], ["text", "image"])
                self.assertIn("Draft frames", draft.content[0].text)
                self.assertFalse(output.parent.exists())
                movie = await client.call_tool("edit_video", {**args, "dry_run": False, "fit": "cover"})
                self.assertFalse(movie.is_error, movie.content[0].text)
                self.assertEqual([item.type for item in movie.content], ["text", "image"])
                self.assertIn("Export frames", movie.content[0].text)
        asyncio.run(run())
        self.assertEqual(self.out.read_bytes(), original)
        self.assertEqual(tuple(output.parent.iterdir()), (output,))
        self.assertEqual(review.record(output)["timeline"]["video"][0]["fit"], "crop")

    def test_cli_single_edit_supports_selected_draft_frames(self):
        import subprocess
        import sys
        image = self.root / "proposal.jpg"
        command = [sys.executable, "-m", "framx", "edit_video", str(self.out), "--video", str(self.video),
                   "--dry-run", "--at", ".2", "--at", "2", "--sheet", str(image), "--size", "180x320",
                   "--fit", "contain", "--json"]
        proof = json.loads(subprocess.check_output(command, text=True))
        self.assertFalse(self.out.exists())
        self.assertEqual(proof["sheet"], str(image.resolve()))
        self.assertEqual(proof["preview_times"], [.2, 2])
        self.assertTrue(image.read_bytes().startswith(b"\xff\xd8"))
        self.assertNotEqual(subprocess.run(command, capture_output=True).returncode, 0)

    def test_chat_links_are_local_reusable_and_only_follow_a_delivery(self):
        from urllib.parse import unquote
        from framx import versions

        out = self.root / "讨论 50% [A] (2) #1?.mp4"
        request = {"video": str(self.video), "output": out, "subtitles": [{"start": 0, "end": 1, "text": "Ready"}]}
        plan = headless.edit_video(**request, dry_run=True)
        self.assertNotIn("](", headless.summary(plan, mcp=True))
        complete = headless.edit_video(**request)
        text = headless.summary(complete, mcp=True)
        plain = headless.summary(complete)
        for label, path in [("MP4", out), ("SRT", out.with_suffix(".srt"))]:
            path = str(path.resolve())
            target = text.split(f"[{label}](", 1)[1].split(")", 1)[0]
            self.assertEqual(unquote(target), path)
            self.assertTrue(target.startswith("/"))
            self.assertFalse(set(target) & set("#[]()? "))
            self.assertIn(path, plain)
        result = versions.deliver_versions(out, self.root / "Team exports", ["180x320"], sidecars="none", fit="contain")
        self.assertEqual(result["fit"], "pad")
        self.assertIn("Team%20exports/", versions.summary(result, mcp=True))
        self.assertNotIn("](", versions.summary(result))

    def test_a_movie_of_very_fast_or_slow_footage_gets_an_ordinary_rate(self):
        for rate, movie in ((240, 60), ("1/4", 30)):
            with self.subTest(rate=rate):
                video = make_video(self.media_dir / f"{movie}.mp4", duration=4, size="64x48", fps=rate)
                result = headless.edit_video(self.root / f"{movie}.mp4", video=video, cuts=[[0, .5]], check="media", sidecars="none")
                self.assertEqual((result["fps"], result["media"]["frames"]), (str(movie), movie / 2))
                asked = headless.edit_video(self.root / "asked.mp4", video=video, cuts=[[0, .5]], fps=24, dry_run=True)
                self.assertEqual(asked["fps"], "24")

    def test_loudness_target_or_original_and_path_link_roundtrip(self):
        from framx import delivery, runs
        for value in (False, -16):
            out = self.root / f"Save 50% ({value}) 片.mp4"
            result = headless.edit_video(output=out, video=self.video, loudness=value, sidecars="none")
            self.assertEqual(review.record(out)["request"]["loudness"], value)
            self.assertEqual(runs.outcome("edit_video", headless.summary(result, mcp=True))[1][0][1]["output"],
                             result["output"])
            self.assertIn("%25", delivery.chat_link(out))
        for value in (True, -4, -41, "false", float("nan")):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "LUFS"):
                headless.edit_video(self.out, video=self.video, loudness=value)
        with self.assertRaisesRegex(ValueError, "mute"):
            headless.edit_video(self.out, video=self.video, mute=True, loudness=-16)

    def test_loudness_false_keeps_the_level_of_a_saved_edit(self):
        quiet = dict(sidecars="none", check="media")
        cue = {"subtitles": [{"start": 0, "end": 1, "text": "Hallo"}], "loudness": False}
        whole = {"video": [{"source": str(self.video), "in": 0, "out": 2.5}], "size": "320x180"}
        for name, make, target in (("explicit", {"video": self.video, "cuts": [[0, 2.5]], "loudness": -23}, -23),
                                   ("default", {"timeline": whole}, -14)):
            with self.subTest(name):
                base = self.root / f"{name}.mp4"
                headless.edit_video(base, **make, **quiet)
                r = headless.edit_video(self.root / f"{name} subtitled.mp4", video=base, **cue, **quiet)
                self.assertEqual(r["audio"]["target"], target)
                self.assertTrue(r["same_audio_packets"])
                self.assertIn(f"Kept the saved {target} LUFS target", headless.summary(r))
        saved = headless.prepare_edit(base)
        self.assertNotIn("loudness", saved["timeline"])  # still the default, not a target written down for it
        # The routes that do ask for the recorded level.
        recorded = headless.edit_video(self.root / "recorded.mp4", base=base, version=saved["version"],
                                       timeline={**saved["timeline"], "loudness": False}, **quiet)
        patched = headless.edit_video(self.root / "patched.mp4", base=self.root / "explicit.mp4", replace={"/loudness": False},
                                      version=headless.prepare_edit(self.root / "explicit.mp4")["version"], **quiet)
        dubbed = headless.edit_video(self.root / "dubbed.mp4", video=base, loudness=False, **quiet,
                                     audio={"source": str(self.video), "role": "voice", "replace": True})
        for r in (recorded, patched, dubbed):
            self.assertIsNone(r["audio"]["target"])
            self.assertNotIn("Kept the saved", headless.summary(r))
        silent = headless.edit_video(self.root / "silent.mp4", video=base, mute=True, loudness=False, **quiet)
        self.assertNotIn("Kept the saved", headless.summary(silent))
        # Cleaning the voice aims for -16 by itself. false holds it to the saved level.
        cleaned = headless.edit_video(self.root / "cleaned.mp4", video=base, voice_clean=True, loudness=False, **quiet)
        self.assertEqual(cleaned["audio"]["target"], -14)

    def test_common_fit_names_translate_only_shot_framing(self):
        from framx import framing, timeline
        clip = {"source": str(self.video), "in": 0, "out": 1}
        inset = {**clip, "box": [.4, .4, .5, .5], "start": 0, "end": 1, "fit": "cover", "mute": True}
        params = {"size": "180x320", "fit": "contain", "video": [clip], "overlays": [inset]}
        n = timeline.normalize(params)
        self.assertEqual(n["video"][0]["fit"], "pad")
        self.assertEqual(n["overlays"][0]["fit"], "cover")
        layout = {"video": {"0": {"fit": "cover", "focus": [.6, .5]}}}
        job = framing.adapt(params, "180x320", "contain", layout)
        self.assertEqual(job["fit"], "pad")
        self.assertEqual(job["video"][0]["fit"], "crop")
        self.assertEqual(layout["video"]["0"]["fit"], "cover")
        with self.assertRaisesRegex(ValueError, "fit"):
            timeline.normalize({**params, "fit": "stretch"})

    def test_cli_audio_preview_and_dry_run(self):
        import subprocess
        import sys
        import wave
        out, wav = self.root / "cli.mp4", self.root / "listen.wav"
        args = [sys.executable, "-m", "framx", "edit-video", str(out), "--video", str(self.video), "--json"]
        plan = subprocess.run([*args, "--dry-run"], capture_output=True, check=True, text=True)
        self.assertEqual(json.loads(plan.stdout)["status"], "planned")
        self.assertFalse(out.exists())
        actual = subprocess.run([*args, "--listen", str(wav), "--listen-from", "1.5"], capture_output=True, check=True, text=True)
        r = json.loads(actual.stdout)
        self.assertIn("decoded", r["status"])
        self.assertEqual(str(wav.resolve()), r["audio_excerpt"]["path"])
        with wave.open(str(wav)) as w:
            self.assertEqual(w.getframerate(), 16000)
            self.assertAlmostEqual(w.getnframes()/16000, 1.5, delta=0.06)

    def test_chat_hides_word_metadata_by_default_but_keeps_requested_captions_and_edit_records(self):
        import asyncio
        from mcp import Client
        from framx import server

        async def run():
            async with Client(server.mcp) as client:
                for name, options in [
                    ("clean", {}), ("requested", {"sidecars": "all"}),
                    ("captioned", {"subtitles": [{"text": "A line", "start": 0, "end": 1}]}),
                ]:
                    out = self.root / f"{name}.mp4"
                    made = await client.call_tool("edit_video", {"video": str(self.video), "output": str(out),
                        "pictures": False, **options})
                    self.assertFalse(made.is_error, made.content[0].text)
                    self.assertEqual(review.record(out)["request"]["video"][0]["source"], str(self.video.resolve()))
                    self.assertEqual(out.with_suffix(".words.json").is_file(), name == "requested")
                    self.assertEqual(out.with_suffix(".srt").is_file(), name == "captioned")
        asyncio.run(run())

    def test_mcp_client_can_resume_the_movie_and_app_receives_the_edit(self):
        import asyncio
        from mcp import Client
        from framx import app, runs, server

        async def main():
            async with Client(server.mcp) as client:
                args = {"output": str(self.out), "video": str(self.video), "cuts": [[0.2, 2.2]], "listen_from": 0.5,
                        "max_duration": 3, "max_bytes": 1_000_000}
                step = list(runs.started("demo", "edit_video", args))
                self.assertEqual(step[-1], ("cuts", {"cuts": args["cuts"], "target": 3, "stage": "planned"}))
                made = await client.call_tool("edit_video", args)
                self.assertFalse(made.is_error, made.content[0].text)
                self.assertEqual([b.type for b in made.content], ["text", "image", "audio"])
                self.assertEqual(made.content[-1].mime_type, "audio/wav")
                self.assertIn("edit_video", made.content[0].text)
                self.assertNotIn("--video", made.content[0].text)
                self.assertIn("cuts, remove or trim", made.content[0].text)
                self.assertIn("add_text=", made.content[0].text)
                row = made.structured_content
                self.assertEqual(row["status"], "decoded")
                self.assertEqual(row["speed"], 1)
                self.assertEqual(row["file_limit"]["max_bytes"], 1_000_000)
                self.assertEqual(row["media"]["bytes"], self.out.stat().st_size)
                _, events = runs.outcome("edit_video", made.content[0].text)
                self.assertEqual(events, [("clip", {"id": app.clips()[0]["id"], "output": row["output"], "cuts": [[0.2, 2.2]]})])
                saved = await client.call_tool("prepare_edit", {"video": row["output"], "pictures": False})
                self.assertFalse(saved.is_error, saved.content[0].text)
                self.assertEqual([b.type for b in saved.content], ["text"])
                self.assertEqual(saved.structured_content["version"], row["version"])
                self.assertEqual(saved.structured_content["timeline"]["video"][0]["in"], 0.2)
                self.assertEqual(app.clip_state(events[0][1]["id"])["version"], row["version"])
        asyncio.run(main())
