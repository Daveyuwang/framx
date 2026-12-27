"""Inspect the encoded picture as well as the timed script and the next editable cut."""
import json
import subprocess
from fractions import Fraction
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from framx import capcheck, caption_presets, captioning, edit, headless, media, review, timeline
from tests.helpers import IsolatedTestCase, SessionTestCase, make_index, make_video, sample_words


class Presets(IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.out = self.root / "cut.mp4"
        self.source = self.root / "source.words.json"
        self.words = [{"w": "Monday", "s": .1, "e": .5}, {"w": "morning", "s": .5, "e": .95}]
        self.source.write_text(json.dumps({"words": self.words}))
        self.base = {"size": "480x270", "fps": 30, "video": [{"color": "#121212", "duration": 1.2}]}

    def frames(self, preset, words, **extra):
        path = self.root / (preset + words[0]["w"] + ".mp4")
        plan = {**self.base, "caption_style": {"preset": preset}, "caption_words": words, **extra}
        headless.edit_video(path, timeline=plan, check="media")
        data = subprocess.check_output([media.ffmpeg(), "-loglevel", "error", "-i", str(path), "-f", "rawvideo",
                                        "-pix_fmt", "rgb24", "-"])
        self.assertEqual(json.loads(path.with_suffix(".words.json").read_text())["words"], words)
        return np.frombuffer(data, np.uint8).reshape(-1, 270, 480, 3)

    def test_the_active_word_changes_on_the_first_frame_of_its_sound(self):
        for first, last in (("Monday", "morning"), ("雨后", "清晨")):
            with self.subTest(language=first):
                words = [{**self.words[0], "w": first}, {**self.words[1], "w": last}]
                rgb = self.frames("karaoke-highlight", words)
                yellow = (rgb[..., 0] > 195) & (rgb[..., 1] > 140) & (rgb[..., 2] < 90)
                self.assertFalse(yellow[2].any())
                for k in (3, 14, 15, 22):
                    xs = np.where(yellow[k])[1]
                    self.assertGreater(len(xs), 15, f"Frame {k} should have highlighted text")
                    self.assertLess(xs.mean(), 235) if k < 15 else self.assertGreater(xs.mean(), 245)
                rgb = self.frames("word-pop", words)
                lit = rgb[..., 0] > 145
                self.assertFalse(lit[2].any())
                for k in (3, 15):
                    start = np.where(lit[k])[1]
                    peak = np.where(lit[k+3])[1]
                    hold = np.where(lit[k+7])[1]
                    self.assertGreater(np.ptp(peak), np.ptp(start) * 1.15)
                    self.assertGreater(np.ptp(peak), np.ptp(hold))
                    self.assertAlmostEqual((peak.max()+peak.min())/2, 240, delta=5)
                self.assertFalse(lit[-1].any())

    def test_captions_never_blink_while_someone_speaks(self):
        said = [("and", .1, .22), ("to", .22, .36), ("actually.", .36, 1.14), ("Drive", 1.14, 1.45), ("the", 1.45, 1.61), ("boats.", 1.61, 1.9)]
        words = [{"w": w, "s": s, "e": e} for w, s, e in said]
        for preset in ("clean", "word-pop"):
            with self.subTest(preset=preset):
                rgb = self.frames(preset, words, video=[{"color": "#121212", "duration": 2.2}], size="480x270",
                                  caption_style={"preset": preset, "size": 2})
                cues = review.record(self.root / (preset + "and.mp4"))["cues"]
                self.assertEqual([c[:2] for c in cues][1:], [[1.14, 2.05]])  # frame 34 comes 7 ms before the second line
                lit = (rgb[..., 0] > 145).any(axis=(1, 2))
                self.assertEqual([k for k in range(3, 57) if not lit[k]], [])

    def test_a_word_on_its_own_is_large_and_the_srt_keeps_whole_lines(self):
        words = [{"w": w, "s": .2 + .4 * i, "e": .6 + .4 * i} for i, w in enumerate("Hum the tune while we drive the boats".split())]
        high, lines = {}, {}
        for preset in ("clean", "word-pop"):
            rgb = self.frames(preset, words, video=[{"color": "#121212", "duration": 3.6}], captions=True)
            ys = np.where((rgb[12, ..., 0] > 145).any(axis=1))[0]  # “Hum”, alone or at the start of its line
            high[preset], lines[preset] = ys, (self.root / f"{preset}Hum.srt").read_text()
            box = review.record(self.root / f"{preset}Hum.mp4")["caption_box"]
            self.assertTrue(box[0] * 270 <= ys.min() and ys.max() <= box[1] * 270)  # titles and the check use this box
        self.assertAlmostEqual(np.ptp(high["word-pop"]) / np.ptp(high["clean"]), 2, delta=.35)
        self.assertEqual(lines["word-pop"], lines["clean"])

    def test_a_style_beside_a_whole_timeline_goes_into_it(self):
        lines, look = [{"start": 0, "end": 1, "text": "Monday morning"}], {"preset": "bold-box", "size": 1.2}
        headless.edit_video(self.out, timeline=self.base, subtitles=lines, caption_style=look, check="media")
        self.assertEqual(review.record(self.out)["request"]["caption_style"], look)
        with self.assertRaisesRegex(ValueError, "different caption styles"):
            headless.edit_video(self.root / "two.mp4", timeline={**self.base, "caption_style": {"preset": "clean"}}, subtitles=lines, caption_style=look)
        self.assertFalse((self.root / "two.mp4").exists())

    def test_a_word_too_brief_to_read_joins_the_next(self):
        row = [(2.767, 2.833, "going"), (2.833, 2.9, "to"), (2.9, 2.967, "be"), (2.967, 3.367, "collecting"), (3.367, 4.3, "data")]
        shown = [" ".join(w[2] for w in words) for *_, words in caption_presets.pop_events([row], 4.3, Fraction(30))]
        self.assertEqual(shown, ["going to", "be collecting", "data"])
        self.assertEqual([len(words) for *_, words in caption_presets.pop_events([row], 4.3, Fraction(5))], [1, 3, 1])  # none is lost
        row = [(0., .2, "quite"), (.2, .25, "a"), (.25, .3, "lot")]  # the next caption starts at 0.3 s
        self.assertEqual([[w[2] for w in words] for *_, words in caption_presets.pop_events([row], .3, Fraction(30))],
                         [["quite"], ["a", "lot"]])
        self.assertEqual([[w[2] for w in words] for *_, words in caption_presets.pop_events([row[:2]], .26, Fraction(30))],
                         [["quite", "a"]])

    def test_import_once_change_a_word_retime_and_reopen_without_asr(self):
        video = make_video(self.root / "input.mp4", duration=1.2)
        with patch("framx.headless._indexed", side_effect=AssertionError("unexpected new transcription")):
            headless.edit_video(self.out, video=video, check="media",
                                caption_style={"preset": "word-pop", "words_file": str(self.source)})
            self.source.unlink()
            revised = self.root / "next.mp4"
            headless.edit_video(revised, video=self.out, check="media", replace_text=["Monday", "Sunday"],
                                caption_style={"preset": "karaoke-highlight"}, size="360x360")
            request = headless.prepare_edit(revised)["timeline"]
            self.assertEqual(request["caption_style"], {"preset": "karaoke-highlight"})
            self.assertEqual(request["caption_words"], [{**self.words[0], "w": "Sunday"}, self.words[1]])
            self.assertEqual(request["video"][0]["source"], str(video.resolve()))
            self.assertIn("Sunday", revised.with_suffix(".srt").read_text())
            shorter = self.root / "excerpt.mp4"
            headless.edit_video(shorter, video=revised, trim=[.5, .1], speed=1.5, check="media")
            self.assertEqual(headless.prepare_edit(shorter)["timeline"]["caption_words"],
                             [{"w": "morning", "s": 0, "e": .3}])

    def test_index_and_words_file_share_the_same_editorial_clock(self):
        video = make_video(self.root / "input.mp4")
        make_index(video, sample_words())
        headless.edit_video(self.out, video=video, caption_style={"preset": "word-pop"}, check="media")
        path = self.out.with_suffix(".words.json")
        other = self.root / "new.mp4"
        headless.edit_video(other, video=video, check="media", caption_style={"preset": "word-pop", "words_file": str(path)})
        self.assertEqual(json.loads(path.read_text())["cues"], json.loads(other.with_suffix(".words.json").read_text())["cues"])
        self.assertIn("Hello world", self.out.with_suffix(".srt").read_text())

    def test_independent_single_word_coverage(self):
        self.frames("word-pop", self.words)
        output = self.root / "word-popMonday.mp4"
        events = review.record(output)["word_events"]
        self.assertEqual(events, [[.1, .5, "Monday"], [.5, 1.1, "morning"]])
        self.assertEqual(capcheck.written_timing(events, self.words)["median"], 0)
        frames = [[] for _ in range(12)]
        frames[2] = [{"text": "Monday", "conf": .9, "y": .16}]
        frames[6] = [{"text": "mornings", "conf": .95, "y": .16}]
        self.assertEqual(capcheck.subtitle_readings(frames, events, 0, {"caption_box": [.72,.88]}), {"total":2,"unread":[.5]})
        frames[6][0]["text"] = "morning"
        self.assertFalse(capcheck.subtitle_readings(frames, events, 0, {"caption_box": [.72,.88]})["unread"])

    def test_bilingual_fixed_baselines_and_single_srt(self):
        spoken = [(.1, .5, "Good"), (.5, .95, "morning")]
        self.assertEqual(caption_presets.stacked_lines(spoken, [(0, .8, "早上好")]),
                         [(0, .1, "早上好"), (.1, .5, "Good\n早上好"), (.5, .8, "morning\n早上好"), (.8, .95, "morning")])
        sub = [{"start": .2, "end": .9, "text": "周一早晨"}]
        rgb = self.frames("bilingual-stack", self.words, subtitles=sub)
        before, both = [np.where(rgb[i, ..., 0] > 150)[0] for i in (4, 17)]
        self.assertEqual(before.min(), both.min())
        self.assertGreater(both.max(), before.max()+12)
        self.assertLess(both.max(), 244)
        self.assertIn("Monday morning\n周一早晨", (self.root / "bilingual-stackMonday.srt").read_text())
        n = timeline.normalize({**self.base, "captions": False, "caption_style": {"preset": "bilingual-stack"},
                                "subtitles": [{**sub[0], "text": "Monday morning\n周一早晨"}]})
        self.assertIn(r"Monday morning\N{\fs17\fnPingFang SC}周一早晨", captioning.script(n, []))

    def test_a_long_line_of_a_bilingual_subtitle_stays_inside_the_picture(self):
        line = "isn't contaminating our sample. I'm not touching much!"
        written = [line + "\n这样就不会污染样本。", "手套\n" + line]
        plan = {**self.base, "caption_style": {"preset": "bilingual-stack"}, "captions": False,
                "subtitles": [{"start": i * .6, "end": (i + 1) * .6, "text": text} for i, text in enumerate(written)]}
        headless.edit_video(self.out, timeline=plan, check="media", sidecars="srt")
        rgb = subprocess.check_output([media.ffmpeg(), "-v", "error", "-i", str(self.out),
                                       "-pix_fmt", "rgb24", "-f", "rawvideo", "-"])
        frames = np.frombuffer(rgb, np.uint8).reshape(-1, 270, 480, 3)
        for i, text in enumerate(written):
            self.assertIn(text, self.out.with_suffix(".srt").read_text())
            y, x = np.where(frames[9 + 18 * i, ..., 0] > 150)
            self.assertGreater(np.ptp(y), 14)
            self.assertGreater(np.ptp(x), 240)
            self.assertGreaterEqual(x.min(), 18)
            self.assertLess(x.max(), 462)

    def test_bad_timing_conflicts_and_overrides(self):
        for raw in ([], "wrong.txt", [{"s": 0, "e": .4}], [self.words[1], self.words[0]],
                    [{**self.words[0], "e": 2}], [{**self.words[0], "e": float("nan")}]):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                timeline.normalize({**self.base, "caption_words": raw})
        with self.assertRaisesRegex(ValueError, "preset"):
            timeline.caption_style({"preset": ["clean"]})
        with self.assertRaisesRegex(ValueError, "preserve|already exists"):
            headless.edit_video(self.root / "source.mp4", timeline={**self.base, "caption_words": str(self.source)}, check="media")
        self.assertTrue(self.source.is_file())
        n = timeline.normalize({**self.base, "caption_style": {"preset": "bold-box", "color": "#EEFFAA"}})
        self.assertTrue(captioning.caption_look(n)["box"])
        self.assertEqual(captioning.caption_look(n)["colour"], "#EEFFAA")
        self.assertFalse(captioning.caption_look({**n, "caption_style": {"preset": "clean"}})["highlight"])


class WrittenLines(SessionTestCase):
    """A word effect on lines the user wrote, such as an SRT they hand over."""

    LINES = [{"start": .2, "end": 1.3, "text": "Hello, brave world!"}, {"start": 1.6, "end": 2.9, "text": "Build\nquickly."}]

    def setUp(self):
        super().setUp()
        self.video = make_video(self.root / "talk.mp4")
        make_index(self.video, sample_words())

    def shown(self, name):
        return [text for *_, text in review.record(self.root / name)["written"]]

    def pictures(self, name):
        """Where a frame at each of these times has caption letters and highlighted ones, as spans of columns."""
        data = subprocess.check_output([media.ffmpeg(), "-loglevel", "error", "-i", str(self.root / name), "-vf", "crop=640:150:0:210",
                                        "-f", "rawvideo", "-pix_fmt", "rgb24", "-"])
        rgb = np.frombuffer(data, np.uint8).reshape(-1, 150, 640, 3).astype(int)
        letters = rgb[..., 0] > 200
        yellow = letters & (rgb[..., 1] > 140) & (rgb[..., 2] < 90)
        span = lambda mask: (int(np.where(mask)[1].min()), int(np.where(mask)[1].max())) if mask.any() else None
        return lambda t: (span(letters[round(t * 30)]), span(yellow[round(t * 30)]))

    def test_a_handed_over_script_plays_word_by_word_and_stays_the_users(self):
        result, _ = self.edit("pop.mp4", video=str(self.video), subtitles=self.LINES, caption_style={"preset": "word-pop"})
        self.assertEqual((result["status"], result["captions"], result["speech_captions"]), ("decoded", 2, 0))
        self.assertEqual(self.shown("pop.mp4"), ["Hello,", "brave", "world!", "Build", "quickly."])
        rec = review.record(self.root / "pop.mp4")
        self.assertEqual(rec["cues"], [])  # nothing for the speech check to correct
        self.assertEqual([w[0] for w in rec["written"]][2:], [.7, 1.6, 2.1])  # the first frame of each spoken word
        self.assertEqual((self.root / "pop.srt").read_text(), "1\n00:00:00,200 --> 00:00:01,300\nHello, brave world!\n\n"
                         "2\n00:00:01,600 --> 00:00:02,900\nBuild\nquickly.\n\n")
        at = self.pictures("pop.mp4")
        wide = lambda t: np.ptp(at(t)[0])
        self.assertLess(max(wide(.35), wide(1.1)), 200)  # one word, never the line behind it
        self.assertIsNone(at(1.45)[0])
        with patch.object(capcheck, "asr_words", return_value=[]):
            read = capcheck.run(self.root / "pop.mp4")
        self.assertEqual(read["supplied"], {"total": 5, "unread": [], "unit": "words, shown one at a time,"})

        # The person corrects a word and prefers the whole line. The agent then shortens the opening.
        page = self.page(self.root / "pop.mp4")
        self.assertEqual([w["w"] for w in page["subtitles"][1]["words"]], ["Build", "quickly."])
        self.assertFalse(page["settings"]["captions"])
        lines = [{**self.LINES[0], "text": "Hello, big world!"}, self.LINES[1]]
        self.studio(self.root / "pop.mp4", subtitles=lines, settings={"caption_style": {"preset": "karaoke-highlight"}})
        self.assertEqual(self.shown("pop.mp4"), ["Hello, big world!", "Build\nquickly."])
        at = self.pictures("pop.mp4")
        (left, right), first = at(.3)
        self.assertLess(first[1], (left + right) / 2)
        (left, right), last = at(1.)
        self.assertGreater(last[0], (left + right) / 2)

        result, _ = self.edit("short.mp4", video=str(self.root / "pop.mp4"), trim=[.5, 0])
        self.assertEqual(result["check"]["scope"], "subtitles")
        self.assertEqual(result["check"]["read"], 2)
        now = headless.prepare_edit(self.root / "short.mp4")["timeline"]
        self.assertEqual([(x["start"], x["end"], x["text"]) for x in now["subtitles"]],
                         [(0, .8, "Hello, big world!"), (1.1, 2.4, "Build\nquickly.")])
        self.assertEqual(now["caption_style"], {"preset": "karaoke-highlight"})
        saved = self.page(self.root / "short.mp4")["subtitles"]
        self.assertTrue(saved[0]["typed"])
        self.assertFalse(any(w.get("said") for w in saved[0]["words"]))
        self.assertTrue(saved[1]["words"][0]["said"])

    def test_lines_follow_a_talk_beside_its_own_picture_and_a_song(self):
        plan = {"size": "360x640", "video": [{"color": "#132D4D", "duration": 3}], "audio": [{"source": str(self.video)}],
                "overlays": [{"video": str(self.video), "box": [0, .4, 1, .6], "fit": "cover"}], "subtitles": self.LINES,
                "caption_style": {"preset": "word-pop"}}
        for name, layers in (("stacked.mp4", plan["overlays"]), ("song.mp4", [])):
            self.edit(name, timeline={**plan, "overlays": layers})
            self.assertEqual([w[0] for w in review.record(self.root / name)["written"]][2:], [.7, 1.6, 2.1], name)
        with patch("framx.headless._indexed", return_value=SimpleNamespace(words=[])) as listened:
            headless._index_dialogue(plan, lambda *_: None, None, any_track=True)
            headless._index_dialogue(plan, lambda *_: None, None)  # speech captions leave a music bed alone
        listened.assert_called_once()

    def test_lines_the_speech_does_not_say_share_their_time_by_length(self):
        n = timeline.normalize({"video": [{"source": str(self.video), "in": 0, "out": 3}], "caption_style": {"preset": "word-pop"},
                                "subtitles": [{"start": 1, "end": 2, "text": "你好，新世界"}, {"start": 0, "end": 1.5, "text": "Bonjour à tous"}]})
        self.assertIs(n["captions"], False)  # the effect is for these lines, not for the speech as well
        cues, _ = captioning.caption_cues(n, [])
        # 15 parts of the first second, which the next line ends early, and 17 of the second: a letter is one and a
        # Chinese character two, with one more for each word
        parts = [("Bonjour", 0), ("à", 8 / 15), ("tous", 10 / 15), ("你", 1), ("好，", 1 + 3 / 17), ("新", 1 + 8 / 17),
                 ("世", 1 + 11 / 17), ("界", 1 + 14 / 17)]
        self.assertEqual([(w[2], w[0]) for *_, rows in cues for row in rows for w in row], [(w, round(t, 3)) for w, t in parts])
        with self.assertRaisesRegex(ValueError, "both start at 0 s"):
            timeline.normalize({"video": [{"color": "#000000", "duration": 2}], "size": "480x270", "caption_style": {"preset": "word-pop"},
                                "subtitles": [{"start": 0, "end": 1, "text": "One"}, {"start": 0, "end": 2, "text": "Two"}]})

    def test_words_join_back_into_the_line_as_it_was_written(self):
        for text, words in (("So I'm a BM3,", ["So", "I'm", "a", "BM3,"]), ("- Yes.\n- No :(", ["- Yes.", "- No :("]),
                            ("word(s) – R & B", ["word(s) –", "R &", "B"]), ("♪ La la ♪", ["♪ La", "la ♪"]),
                            ("他说：“你好”，BM3 船员", ["他", "说：", "“你", "好”，", "BM3 ", "船", "员"]),
                            ("我是\n船员 OK", ["我", "是", " 船", "员", " OK"])):
            with self.subTest(text=text):
                got, rows = caption_presets.words_in(text)
                self.assertEqual(got, words)
                self.assertEqual(edit.join(got), text.replace("\n", " "))
                self.assertEqual(len(rows), text.count("\n"))

    def test_a_written_line_knows_which_of_its_words_are_said(self):
        heard = [(k, k + .8, w) for k, w in enumerate("we fly thirty five years ago my friends".split())]
        said = lambda text: [w and w[2] for w in caption_presets.said_in(text, 0, 8, heard)]
        self.assertEqual(said("We fly 35 years ago,\nmy friends."), ["we", "fly", None, "years", "ago", "my", "friends"])
        # A translation that shares a word, and a note, say nothing of the speech.
        self.assertEqual(said("We fly years ago\nVolamos hace años my"), ["we", "fly", "years", "ago", None, None, None, None])
        self.assertEqual(said("Filmed by friends in Lisbon"), [None] * 5)
        self.assertEqual(caption_presets.said_in("We fly", 20, 22, heard), [None, None])  # another time

    def test_a_repeated_word_belongs_to_its_own_cue(self):
        heard = [(.4, .8, "Yes."), (1.1, 1.4, "Yes!"), (1.5, 1.9, "Go.")]
        self.assertEqual(caption_presets.said_in("Yes", 1, 1.5, heard), [heard[1]])
        # A line can also lead its speech, or stay for a moment after it.
        self.assertEqual(caption_presets.said_in("Yes! Go.", .8, 1.42, heard), heard[1:])

    def test_a_cut_in_a_line_respects_rows_spelling_and_punctuation(self):
        left = caption_presets.after_cut
        self.assertEqual(left("Fly 35 years ago", [True, None, True, False]), "ago")
        self.assertEqual(left("Fly 35 years ago", [False, None, True, False]), "Fly 35 ago")
        self.assertEqual(left("Good day\nBuenos días", [True, True, None, None]), "Buenos días")
        self.assertEqual(left("Note: Good day", [None, True, False]), "Note: day")
        self.assertEqual(left("你好，世界！再见。", [False, False, True, True, False, False]), "你好，再见。")
        self.assertEqual(left("We fly.\n我 们飞。", [True, True, None, None, None]), "我 们飞。")

    def test_a_line_keeps_its_own_rows_where_they_fit(self):
        def drawn(text):
            timed = caption_presets.time_lines([(0, 9, text), (9, 10, "Next")], [])
            return captioning.plain(edit.caption_rows([(w, w[0]["s"], w[-1]["e"], w[0]["s"], 1) for w in timed], 20, rows=2, written=True))
        self.assertEqual(drawn("Yes. No.\nMaybe."), [(0, 9, "Yes. No.\nMaybe."), (9, 10, "Next")])  # nine seconds, yet whole
        *split, _ = drawn("a long first row of the user's\nand a second")
        self.assertEqual(" ".join(text for *_, text in split).split(), "a long first row of the user's and a second".split())
        self.assertLessEqual(max(len(row) for *_, text in split for row in text.splitlines()), 20)
        self.assertEqual([a[1] for a in split], [*(b[0] for b in split[1:]), 9])  # no gap between the parts
