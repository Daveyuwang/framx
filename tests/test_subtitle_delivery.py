"""What the viewer can read, what ships with the movie and what counts as recorded speech."""
from pathlib import Path
import subprocess
import threading

from framx import captioning, export, headless, library_search, media, render, review, timeline
from tests.helpers import IsolatedTestCase, make_index, make_video, sample_words


class SubtitleDelivery(IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.out = self.root / "cut.mp4"
        self.srt = self.out.with_suffix(".srt")
        self.plan = {"size": "320x180", "fps": "30000/1001", "captions": False,
                     "video": [{"color": "#203040", "duration": 1.04}],
                     "subtitles": [{"start": 0, "end": .45, "text": "手写字幕"},
                                   {"start": .5, "end": 2, "text": "A second line."}]}

    def test_supplied_subtitles_ship_with_the_movie_and_project(self):
        planned = headless.edit_video(self.out, timeline=self.plan, dry_run=True)
        self.assertEqual(planned["captions"], 2)
        self.assertFalse(self.srt.exists())
        result = headless.edit_video(self.out, timeline=self.plan, check="media")
        self.assertEqual(result["captions"], 2)
        self.assertEqual(result["speech_captions"], 0)
        self.assertEqual(Path(result["srt"]), self.srt.resolve())
        self.assertEqual(self.srt.read_text(), "1\n00:00:00,000 --> 00:00:00,450\n手写字幕\n\n"
                                             "2\n00:00:00,500 --> 00:00:01,034\nA second line.\n\n")
        self.assertEqual(Path(export.export(self.out)["srt"]).read_bytes(), self.srt.read_bytes())
        self.assertEqual(review.record(self.out)["cues"], [])
        self.assertEqual(result["words"]["words"], 0)
        self.assertEqual(result["frames"], 31)

    def test_long_written_cues_adapt_to_portrait_without_overriding_authored_type(self):
        n = timeline.normalize({**self.plan, "size": "360x640"})
        original = captioning.caption_look(n)["size"]
        n["subtitles"][0][2] = "A long caption that filled four rows of the portrait version before."
        look = captioning.caption_look(n)
        self.assertLess(look["size"], original)
        self.assertEqual(look["rows"], 3)
        n["caption_style"] = {"size": 1}
        self.assertAlmostEqual(captioning.caption_look(n)["size"], original)
        n.pop("caption_style")
        n["subtitles"][0][2] = "Line one\nLine two\nLine three\nLine four"
        self.assertAlmostEqual(captioning.caption_look(n)["size"], original)

    def test_square_delivery_makes_room_for_both_written_lines(self):
        n = timeline.normalize({**self.plan, "size": "1080x1080"})
        n["video"] = [{"kind":"clip", "fit":"blur"}]
        n["subtitles"] = [[0, 1, "On the other hand, we know\nwhat happened next."]]
        look = captioning.caption_look(n)
        self.assertEqual(look["rows"], 2)
        self.assertGreaterEqual(look["max_chars"], 26)
        self.assertGreater(look["bottom"], .9)
        n["caption_style"] = {"size": 1, "position": .8}
        self.assertEqual(captioning.caption_look(n)["bottom"], .8)
        self.assertAlmostEqual(captioning.caption_look(n)["size"], .08*1080)

    def test_written_line_breaks_survive_highlights_delivery_and_revision(self):
        cue = {"start": 0, "end": 1, "text": "  First   line\r\n \nKey word \n 你好  "}
        plan = {**self.plan, "subtitles": [cue], "caption_style": {"keywords": ["Key"]}}
        headless.edit_video(self.out, timeline=plan, check="media")
        self.assertEqual(self.srt.read_text(), "1\n00:00:00,000 --> 00:00:01,000\nFirst line\nKey word\n你好\n\n")
        reopened = headless.prepare_edit(self.out)["timeline"]
        n = timeline.normalize(reopened)
        self.assertEqual(n["subtitles"][0][2], "First line\nKey word\n你好")
        self.assertEqual(captioning.caption_look(n)["rows"], 3)
        dialogue = [s for s in captioning.script(n, []).splitlines() if s.startswith("Dialogue:")]
        self.assertEqual(len(dialogue), 1)
        self.assertRegex(dialogue[0], r"First line\\N\{\\1c[^}]+\}Key\{[^}]+\} word\\N你好$")
        n["subtitles"][0][2] = "One line"
        self.assertEqual(captioning.caption_look(n)["rows"], 1)
        n["captions"] = True
        self.assertEqual(captioning.caption_look(n)["rows"], 2)

    def test_square_cjk_display_breaks_leave_the_editable_cue_and_srt_intact(self):
        from framx import edit

        line = "黄昏时分出发，沿路记得打开车灯。"
        square = {**self.plan, "size":"600x600", "subtitles":[{"text":line,"start":0,"end":1}]}
        n = timeline.normalize(square)
        look = captioning.caption_look(n)
        self.assertEqual(look["rows"], 2)
        self.assertIn(r"黄昏时分出发，\N沿路记得打开车灯。", captioning.script(n, []))
        self.assertIn(line, captioning.script(timeline.normalize({**square, "size":"960x540"}), []))
        self.assertEqual(edit.written_lines("首次使用 MK2025 测试\n第二行", 14),
                         ["首次使用", "MK2025 测试", "第二行"])
        rows = edit.written_lines("请大家不要错过最后一班地铁。", 14, ["错过最后"])
        self.assertTrue(any("错过最后" in row for row in rows))
        self.assertEqual("".join(rows), "请大家不要错过最后一班地铁。")
        headless.edit_video(self.out, timeline=square, check="media")
        self.assertIn(line, self.srt.read_text())
        self.assertEqual(headless.prepare_edit(self.out)["timeline"]["subtitles"][0]["text"], line)

    def test_mixed_cues_are_in_time_order_without_treating_translations_as_speech(self):
        source = make_video(self.media_dir / "speech.mp4")
        make_index(source, sample_words())
        request = {"size": "640x360", "video": [{"source": str(source)}], "captions": True,
                   "subtitles": [{"start": 1.3, "end": 1.5, "text": "换个角度。"}]}
        result = headless.edit_video(self.out, timeline=request, check="media")
        spoken = review.record(self.out)["cues"]
        self.assertTrue(spoken)
        self.assertEqual(result["captions"], len(spoken)+1)
        self.assertEqual(result["speech_captions"], len(spoken))
        self.assertNotIn("换个角度。", str(spoken))
        text = self.srt.read_text()
        self.assertLess(text.index("Hello"), text.index("换个角度。"))
        self.assertLess(text.index("换个角度。"), text.index("fast."))
        self.assertEqual(text.count("换个角度。"), 1)
        self.assertEqual(Path(export.export(self.out)["srt"]).read_text(), text)

    def test_manual_text_cannot_satisfy_an_explicit_speech_request(self):
        with self.assertRaisesRegex(ValueError, "No captions"):
            headless.edit_video(self.out, timeline={**self.plan, "captions": True}, dry_run=True)
        self.assertFalse(self.out.exists())

    def test_one_frame_correction_matches_the_search_hit_and_actual_burn_in(self):
        plan = {**self.plan, "fps": 10, "subtitles": [{"start": .402, "end": .49, "text": "Hello"}]}
        render.render_timeline(plan, self.out)
        st = review.state(str(self.out))
        self.assertEqual(st["subtitles"][0]["frame"], 4)  # ASS rounds to hundredths of a second

        def visible():
            raw = subprocess.check_output([media.ffmpeg(), "-v", "error", "-i", str(self.out),
                                           "-f", "rawvideo", "-pix_fmt", "gray", "-"])
            size = 320 * 180
            return [i for i in range(len(raw)//size) if max(raw[i*size:(i+1)*size]) >= 180]

        self.assertEqual(visible(), [4])
        body = {"version": str(st["version"]), "clips": [{"i": 0}], "settings": st["settings"],
                "subtitles": [{"start": .602, "end": .69, "text": "字幕"}]}
        after = review.save(str(self.out), body, threading.Lock())["state"]
        self.assertEqual(after["subtitles"][0]["frame"], 6)
        hits = library_search.moments(review.record(self.out), "字幕")
        self.assertEqual([hit["frame"] for hit in hits], [6])
        self.assertEqual(visible(), [6])
        self.assertEqual(headless.prepare_edit(self.out)["timeline"]["subtitles"], body["subtitles"])

    def test_saving_a_revision_removes_only_the_generated_subtitles(self):
        render.render_timeline(self.plan, self.out)
        self.assertTrue(self.srt.exists())
        render.render_timeline({**self.plan, "subtitles": []}, self.out)
        self.assertFalse(self.srt.exists())
        self.srt.write_text("My separate translation")
        original = self.out.read_bytes()
        with self.assertRaisesRegex(ValueError, "srt"):
            render.render_timeline(self.plan, self.out)
        self.assertEqual(self.out.read_bytes(), original)
        self.assertEqual(self.srt.read_text(), "My separate translation")

    def test_an_edited_srt_is_kept_when_the_movie_is_revised(self):
        render.render_timeline(self.plan, self.out)
        self.srt.write_text("A correction made outside framx")
        original = self.out.read_bytes()
        with self.assertRaisesRegex(ValueError, "srt"):
            render.render_timeline({**self.plan, "subtitles": []}, self.out)
        self.assertEqual(self.srt.read_text(), "A correction made outside framx")
        self.assertEqual(self.out.read_bytes(), original)
