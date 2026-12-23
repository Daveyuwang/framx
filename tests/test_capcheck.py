"""Tests for the caption check: where it reads, two-line captions, other text on screen, captions it cannot read,
captions the agent drew itself, and framing hints; and for sound that a cut stops while it is still loud."""
import json
import os
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from framx import capcheck, captioning, checks, lessons, media, render, sound, voice
from framx.capcheck import (FPS, band_top, caption_findings, cut_findings, find, ocr_events, ocr_lines, tokens,
                            unread, verdict)
from framx.index import dictionary, name_targets
from tests.helpers import EMPTY_BOX, IsolatedTestCase, ass, make_index, make_video, rework, sample_words

line = lambda text, y: {"text": text, "conf": 0.9, "y": y}
spoken = lambda text, start, step=0.3: [{"w": w, "s": start + k * step, "e": start + k * step + 0.25, "p": 0.9}
                                        for k, w in enumerate(text.split())]


def on_screen(*lines) -> list[list[dict]]:
    """OCR frames reading each (text, t0, t1, box) line from t0 to t1, with its box as ocr_lines gives it: [x, y, w, h]
    shares of the part read, y up from its bottom."""
    end = max(t1 for _, _, t1, _ in lines)
    return [[{"text": text, "conf": 0.9, "y": box[1], "box": box} for text, t0, t1, box in lines if t0 <= k / FPS < t1]
            for k in range(int(round(end * FPS)) + 1)]


def checked(**r) -> dict:
    """What capcheck.run returns for a check that found nothing, with `r` in place."""
    return {"captions": 0, "words": 0, "cuts": [], "text": [], "carryover": [], "lag": None, "lags": 0, "clipped": [],
            "cloud_seconds": 0.0, "band": capcheck.BAND, "unread": [], "unheard": None, "subtitles": False, **r}


class TestCaptionCheck(IsolatedTestCase):
    def test_author_timing_needs_every_word_in_order_and_keeps_a_real_lag(self):
        heard = [{"w":word,"s":t} for word,t in [("The",.25), ("song",.55), ("is",1.00), ("here",1.3)]]
        script = [[.20,1,"The song"], [1.1,2,"is here."]]
        match = capcheck.written_timing(script, heard)
        self.assertAlmostEqual(match["median"], .025)
        self.assertAlmostEqual(match["worst"], .1)
        for drift in (-1,1):
            late = [[a+drift,b+drift,t] for a,b,t in script]
            self.assertAlmostEqual(capcheck.written_timing(late, heard)["median"], drift + .025)
        drift = capcheck.written_timing([script[0], [1.89,2,"is here"]], heard)
        notes, _ = capcheck.caption_findings(checked(written_timing=drift))
        self.assertEqual([(n["kind"], n["at"]) for n in notes], [("caption_timing", 1.89)])
        for wrong in ([*script[:1],[1,2,"is there."]], script[:1], list(reversed(script))):
            self.assertIsNone(capcheck.written_timing(wrong, heard))
        self.assertIsNone(capcheck.written_timing(script, heard[:-1]))

    def test_numbers_compare_by_value_in_either_direction(self):
        for shown, heard in (("七", "7"), ("兩", "２"), ("二〇二四", "2024"), ("十", "10"),
                             ("十 二", "12"), ("三十", "30"), ("二十六", "26")):
            self.assertTrue(capcheck.variant(tokens(shown), tokens(heard)))
            self.assertTrue(capcheck.variant(tokens(heard), tokens(shown)))
        for shown, heard in (("七", "8"), ("十一", "10"), ("一", "十一"), ("十二", "二十"), ("三十", "三")):
            self.assertFalse(capcheck.variant(tokens(shown), tokens(heard)))


    def test_picture_index_does_not_dictate_spoken_language(self):
        video = make_video(self.media_dir / "language.mp4")
        idx = make_index(video, [])
        (idx.dir / "meta.json").write_text(json.dumps({**idx.meta, "speech": False, "language": "en"}))
        with patch.object(capcheck.index, "detect_language", return_value="zh") as detect, \
                patch.object(capcheck, "ocr_lines", return_value=[]) as read, \
                patch.object(capcheck, "asr_words", return_value=[]) as listen:
            result = capcheck.run(video, source=video, use_cloud=False)
        detect.assert_called_once()
        self.assertEqual(result["lang"], "zh")
        self.assertEqual(read.call_args.args[1], "zh")
        self.assertEqual(listen.call_args.args[2], "zh")

    def test_spoken_source_follows_the_voice_instead_of_the_muted_video(self):
        clip = {"kind": "clip", "source": "opening.mp4", "mute": True}
        narrate = {"role": "voice", "source": "narration.wav"}
        timeline = {"video": [clip], "audio": [narrate, {"role": "music", "source": "score.wav"}]}
        saved = {"source": clip["source"], "timeline": timeline}
        self.assertEqual(capcheck._spoken_source(saved), "narration.wav")
        clip["mute"] = False
        self.assertIsNone(capcheck._spoken_source(saved))
        narrate["lost"] = True
        self.assertEqual(capcheck._spoken_source(saved), "opening.mp4")
        timeline["overlays"] = [{"path": "host.mp4", "mute": False}]
        self.assertIsNone(capcheck._spoken_source(saved))

    def test_a_translation_cannot_hide_a_wrong_word_in_the_speech_captions(self):
        for subtitle in ["我们花了一整个夏天", "We spent the summer"]:
            with self.subTest(subtitle=subtitle):
                rec = {"timeline": {"subtitles": [[0, 1.5, subtitle]]}, "text_spans": [[0, 1.5]]}
                frames = [[line(subtitle, .1), line("We spent the winter", .8)] for _ in range(15)]
                events = ocr_events(capcheck.without_text_on_screen(frames, rec))
                error, = find(events, spoken("we spent the summer", 0), [])["text"]
                self.assertEqual((error["shown"], error["said"]), ("winter", "summer"))
                self.assertEqual(len(frames[0]), 2)
                self.assertEqual(capcheck.hidden_spans(rec), [])
                rec["text_spans"].append([0, 1.5])  # full title card over the same time
                self.assertEqual(capcheck.hidden_spans(rec), [[0, 1.5]])

    def test_reading_every_third_frame_first_finds_the_same_captions(self):
        box = [.2, .1, .6, .1]
        frames = on_screen(("Good evening everyone", .4, 1.9, box), ("and welcome", 1.9, 2.2, box),
                           ("to the show", 2.5, 4.1, box))
        video, read = make_video(self.media_dir / "talk.mp4", duration=len(frames) / FPS), []

        def recognize(paths, *args):
            read.extend(paths)
            return [frames[int(p.stem[1:]) - 1] for p in paths]
        with patch.object(capcheck, "_recognize", recognize):
            every = ocr_lines(video)
            total = len(read)
            stepped = ocr_lines(video, step=capcheck.STEP)
        self.assertEqual((len(every), stepped), (total, every))
        self.assertEqual([(e["t0"], e["t1"]) for e in ocr_events(stepped)], [(.4, 1.9), (1.9, 2.2), (2.5, 4.1)])
        self.assertLess(len(read) - total, .7 * total)

    def test_a_written_line_counts_as_unread_only_after_every_frame_was_read(self):
        out = self.root / "clip.mp4"
        src = make_video(self.media_dir / "talk.mp4")
        render.render_timeline({"captions": False, "video": [{"source": str(src), "in": 0, "out": 2}],
                                "subtitles": [{"start": .2, "end": 1.8, "text": "Good morning"}]}, out)
        shown = {"text": "Good morning", "conf": 1, "y": .33, "box": [.3, .33, .4, .1]}
        for clear, unread_at in (("f00005", []), ("none", [.2])):  # one clear frame, between two of those read first
            with self.subTest(clear=clear), \
                    patch.object(capcheck, "_recognize", lambda paths, *args: [[shown] if p.stem == clear else [] for p in paths]), \
                    patch.object(capcheck, "asr_words", return_value=[]), \
                    patch.object(capcheck.index, "detect_language", return_value="en"):
                self.assertEqual(capcheck.run(out, use_cloud=False)["supplied"], {"total": 1, "unread": unread_at})

    def test_an_unrelated_corner_mark_may_sort_between_real_subtitle_rows(self):
        frames = on_screen(("The evening", 0, 1, [.22,.29,.56,.12]), ("TV", 0, 1, [.02,.14,.07,.08]),
                           ("edition", 0, 1, [.31,.12,.38,.12]))
        target = "theeveningedition"
        self.assertEqual(capcheck._written_rows(frames[0], target), {0,2})
        frames[0][1]["box"][0] = .43
        self.assertFalse(capcheck._written_rows(frames[0], target))

    def test_sampled_subtitles_need_complete_rows_in_the_right_place_and_time(self):
        frames = on_screen(("A whole", 0, .8, [.1, .18, .8, .1]), ("summer!", 0, .8, [.1, .05, .8, .1]),
                           ("Start", 1, 2, [.1, .05, .8, .1]), ("Later", 2, 3, [.1, .8, .8, .1]))
        lines = [[0, 1, "A WHOLE summer."], [1, 2, "art"], [2, 3, "Later"], [3, 4, "Start"]]
        read = capcheck.subtitle_readings(frames, lines, .5, {"caption_box": [.85, .99]})
        self.assertEqual(read, {"total": 4, "unread": [1, 2, 3]})
        problems, details = caption_findings(checked(supplied=read, subtitles=True))
        self.assertFalse(problems)
        self.assertIn("1 of 4 supplied lines", details[-1])
        self.assertIn("1 s, 2 s, 3 s", details[-1])
        for text, lang in [("Hello", "en"), ("夏天", "zh"), ("夏です", "ja"), ("여름", "ko")]:
            self.assertEqual(capcheck.subtitle_language([[0, 1, text]]), lang)

    def test_only_explicit_music_without_captions_or_live_source_audio_skips_speech(self):
        tl = {"video": [{"kind": "clip", "mute": True}, {"kind": "title"}],
              "audio": [{"role": "music"}], "captions": False}
        request = {"audio": [{"source": "song.wav", "role": "music"}], "captions": False}
        saved = {"timeline": tl, "request": request}
        self.assertTrue(capcheck._no_dialogue(saved))
        for change in [{"video": [{"kind": "clip", "mute": False}]}, {"overlays": [{"mute": False}]},
                       {"captions": True}, {"subtitles": [1]}, {"caption_file": {"path": "words.srt"}},
                       {"audio": [{"role": "voice"}]}, {"audio": [{"role": "effect"}]}]:
            with self.subTest(change=change):
                self.assertFalse(capcheck._no_dialogue({**saved, "timeline": {**tl, **change}}))
        for rec in [None, {}, {**saved, "outside": ["added audio"]}, {**saved, "cues": ["words"]},
                    {**saved, "request": {**request, "audio": [{"source": "voice.wav"}]}}]:
            self.assertFalse(capcheck._no_dialogue(rec))

    def test_ocr_starts_above_the_captions_a_render_drew(self):
        self.assertEqual(band_top(None), 0.55)
        self.assertEqual(band_top({"cues": []}), 0.55)  # a record from before caption_box
        self.assertEqual(band_top({"caption_box": None}), 0.55)  # a render without captions
        self.assertAlmostEqual(band_top({"caption_box": [0.40, 0.73]}), 0.37)  # raised or larger captions
        self.assertEqual(band_top({"caption_box": [0.85, 0.95]}), 0.55)  # low captions: never less than the lower 45%
        self.assertEqual(band_top({"caption_box": [0.01, 0.20]}), 0.0)

    def test_ocr_reads_a_two_line_caption_drawn_high_in_the_frame(self):
        """Apple Vision on a real frame: a caption whose block sits at 0.34-0.45 of the height is missed by the lower
        45% and read from the record's caption_box, its two lines joined top to bottom."""
        ass = self.root / "cap.ass"
        ass.write_text("\n".join([
            "[Script Info]", "ScriptType: v4.00+", "PlayResX: 360", "PlayResY: 640", "WrapStyle: 0", "",
            "[V4+ Styles]",
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
            "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, "
            "MarginV, Encoding",
            "Style: Caption,Arial,32,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,2,0,2,20,20,352,1", "",
            "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
            "Dialogue: 0,0:00:00.00,0:00:01.50,Caption,,0,0,0,,that is why\\Nwe built it", ""]))
        video = self.media_dir / "high.mp4"
        subprocess.run([media.ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0x1f2b40:s=360x640:r=30:d=1.5",
                        "-vf", f"subtitles=filename=cap.ass:fontsdir={captioning.FONTS}", "-c:v", "libx264", "-preset", "ultrafast",
                        "-pix_fmt", "yuv420p", str(video)], check=True, cwd=self.root)
        self.assertEqual(ocr_events(ocr_lines(video)), [])
        events = ocr_events(ocr_lines(video, top=band_top({"caption_box": [0.33, 0.45]})))
        self.assertEqual([tokens(e["text"]) for e in events], [["that", "is", "why", "we", "built", "it"]])

    def test_ocr_reads_raised_captions_from_where_the_render_record_says(self):
        src = make_video(self.media_dir / "talk.mp4", duration=3.0, size="640x360")
        make_index(src, sample_words())
        out = self.root / "raised.mp4"
        render.render_timeline({"size": "360x640", "captions": True, "caption_style": {"position": 0.3, "size": 1.5},
                                "video": [{"source": str(src), "focus": [0.5, 0.5]}]}, out)
        rec = json.loads(render.record_path(out).read_text())
        read = lambda top: {t for e in ocr_events(ocr_lines(out, top=top)) for t in tokens(e["text"])}
        said = {"hello", "world", "build", "fast"}
        self.assertFalse(read(capcheck.BAND) & said)
        self.assertLessEqual(said, read(band_top(rec)))

    def test_two_line_cues_read_as_one_line(self):
        self.assertEqual(tokens("that is why\nwe built it"), tokens("that is why we built it"))
        self.assertEqual(tokens("我们的\n世界"), ["我", "们", "的", "世", "界"])
        # OCR returns each line on its own, in any order: the event reads them top (higher y) to bottom
        frames = [[line("we built it", 0.1), line("that is why", 0.4)] for _ in range(int(1.5 * FPS))]
        events = ocr_events(frames)
        self.assertEqual([e["text"] for e in events], ["that is why we built it"])
        r = find(events, spoken("that is why we built it", 0.05), [])
        self.assertEqual((r["captions"], r["text"], r["lag"]), (1, [], None))
        # the cue as the render stored it, with its line break, counts as read
        cues = [[0.0, 1.5, "that is why\nwe built it"], [1.5, 3.0, "and it\nworks"], [3.0, 4.5, "every single\nday"]]
        self.assertEqual(unread(events, cues), [])

    def test_other_text_on_screen_is_not_checked_as_a_caption(self):
        # the narration's second line sits 0.8 of a line's height below its first, the talk's caption 1.0 above it
        caption, second, above = [0.2, 0.2, 0.6, 0.05], [0.25, 0.11, 0.5, 0.05], [0.3, 0.3, 0.4, 0.05]
        # a step title stays up while more is said than it shows
        title = on_screen(("Remove a passage", 0.0, 3.0, [0.05, 0.8, 0.3, 0.05]))
        r = find(ocr_events(title), spoken("now we remove the passage that was said twice", 0.0), [])
        self.assertEqual((r["captions"], r["text"]), (0, []))
        # a recorded talk's own caption, a line height above the narration's and changing with it, is not joined to it
        talk = on_screen(("so I want to talk about education", 1.0, 3.0, above),
                         ("your draft plays right", 1.0, 3.0, caption), ("in the app", 1.0, 3.0, second))
        events = ocr_events(talk)
        self.assertEqual(sorted(e["text"] for e in events), ["so I want to talk about education", "your draft plays right in the app"])
        r = find(events, spoken("save them your draft plays right in the app", 0.4), [])
        self.assertEqual((r["captions"], r["text"]), (1, []))
        # a button OCR reads into the caption's line is not compared with the next caption's words
        button = on_screen(("pick a larger caption look Check again", 0.0, 1.8, caption),
                           ("the preview shows your changes", 1.8, 3.3, caption))
        r = find(ocr_events(button), spoken("pick a larger caption look the preview shows your changes", 0.0), [])
        self.assertEqual((r["captions"], r["text"]), (2, []))
        # a headline that echoes the narration is up while words no caption shows are said
        headline = on_screen(("Every 12 min is now every", 0.0, 2.5, caption))
        r = find(ocr_events(headline), spoken("the bus used to come every 12 minutes now it comes every 4", 0.0), [])
        self.assertEqual((r["captions"], r["text"]), (0, []))
        # a title that repeats some of the caption's words, in other words of its own, is not compared with the speech
        title = on_screen(("the gap is 20 more years of compounding", 0.0, 2.6, caption),
                          ("20 extra years of growth", 0.4, 2.6, [0.1, 0.85, 0.3, 0.04]))
        r = find(ocr_events(title), spoken("the gap is 20 more years of compounding", 0.0), [])
        self.assertEqual(r["text"], [])
        # a name tag just under the captions stays up over two of them: it is not their second line
        words = spoken("hi I am Omar and I head growth at Northwind so today we look at the numbers", 0.0)
        line, tag = [0.15, 0.30, 0.70, 0.06], [0.30, 0.23, 0.40, 0.04]
        tagged = ocr_events(on_screen(("hi I am Omar and I head", 0.0, 2.1, line), ("gross at Northwind so today", 2.1, 3.6, line),
                                      ("we look at the numbers", 3.6, 5.1, line), ("Omar Haddad Head of Growth", 0.0, 3.6, tag)))
        r = find(tagged, words, [3.0])
        self.assertEqual((r["captions"], [x["shown"] for x in r["text"]], r["carryover"]), (3, ["gross"], []))

    def test_text_on_screen_with_a_caption_does_not_hide_its_wrong_words(self):
        caption, above, popup, tooltip = [0.15, 0.25, 0.7, 0.07], [0.25, 0.42, 0.5, 0.06], [0.3, 0.65, 0.4, 0.12], [0.7, 0.5, 0.18, 0.04]
        # the footage's own subtitles, right and split elsewhere, over the edit's captions
        frames = on_screen(("so I want to talk", 0.0, 1.5, caption), ("about vacation today", 1.5, 2.4, caption),
                           ("because it matters", 2.4, 3.4, caption), ("so I want to talk about", 0.0, 1.8, above),
                           ("education today because", 1.8, 2.7, above), ("it matters", 2.7, 3.4, above))
        r = find(ocr_events(frames), spoken("so I want to talk about education today because it matters", 0.0), [])
        self.assertEqual([(x["shown"], x["said"]) for x in r["text"]], [("vacation", "education")])
        # a word that pops up as it is said, and a tooltip on the button the narration names
        frames = on_screen(("we went", 0.0, 0.6, caption), ("down to the shore and", 0.6, 2.1, caption),
                           ("bought bread", 2.1, 2.8, caption), ("THE STORE", 1.15, 1.85, popup))
        r = find(ocr_events(frames), spoken("we went down to the store and bought bread", 0.0), [])
        self.assertEqual([(x["shown"], x["said"]) for x in r["text"]], [("shore", "store")])
        frames = on_screen(("now click import to save it", 0.0, 1.8, caption), ("as a video file", 1.8, 3.0, caption),
                           ("Export video", 0.4, 1.1, tooltip))
        r = find(ocr_events(frames), spoken("now click export to save it as a video file", 0.0), [])
        self.assertEqual([(x["shown"], x["said"]) for x in r["text"]], [("import", "export")])

    def test_a_wrong_word_is_found_whatever_word_its_line_starts_with(self):
        box = [0.2, 0.2, 0.6, 0.05]
        # the line's first word was also said two seconds before it, on time and shown half a second late
        words = spoken("the cat sat on the mat and the dog barked loudly at night", 0.0)
        for late in (0.0, 0.5):
            frames = on_screen(("the cat sat on the mat and", late, 2.1 + late, box),
                               ("the dag barked loudly", 2.1 + late, 3.3 + late, box), ("at night", 3.3 + late, 4.0 + late, box))
            r = find(ocr_events(frames), words, [])
            self.assertEqual([(x["shown"], x["said"]) for x in r["text"]], [("dag", "dog")])
        # a two-word line with one wrong word, shown a little before its words
        frames = on_screen(("so we saw", 0.0, 0.7, box), ("teh cat", 0.7, 1.3, box), ("on the roof today", 1.3, 2.6, box))
        r = find(ocr_events(frames), spoken("so we saw the cat on the roof today", 0.0), [])
        self.assertEqual([x["shown"] for x in r["text"]], ["teh"])

    def test_captions_shown_late_are_still_captions(self):
        box = [0.2, 0.2, 0.6, 0.05]
        frames = on_screen(("small teams ship faster", 1.2, 2.4, box), ("than big ones", 2.4, 3.3, box),
                           ("because they decide fast", 3.3, 4.5, box))
        r = find(ocr_events(frames), spoken("small teams ship faster than big ones because they decide fast", 0.0), [])
        self.assertEqual((r["captions"], r["lags"], r["lag"], r["text"]), (3, 3, 1.2, []))
        # half a second late, with the next caption not read: still compared with its own words
        frames = on_screen(("we moved the office uptown", 0.5, 2.0, box), ("and hired twelve new people", 2.6, 4.1, box))
        r = find(ocr_events(frames), spoken("we moved the office downtown last spring and hired twelve new people", 0.0), [])
        self.assertEqual([x["shown"] for x in r["text"]], ["uptown"])

    def test_a_caption_held_past_a_cut_is_reported(self):
        # the next clip talks under it, whether or not the next caption is read
        box = [0.2, 0.2, 0.6, 0.05]
        words = spoken("we built it", 0.0) + spoken("and it works every single day", 1.0)
        for frames in (on_screen(("we built it", 0.0, 2.1, box), ("and it works every single day", 2.1, 3.0, box)),
                       on_screen(("we built it", 0.0, 2.1, box))):
            r = find(ocr_events(frames), words, [0.9])
            self.assertEqual([(x["text"], x["cut"], x["overhang"]) for x in r["carryover"]], [("we built it", 0.9, 1.2)])

    def test_a_caption_ocr_reads_in_pieces_is_still_checked(self):
        # OCR loses the second line before the first leaves: the lines are read apart, and each keeps pace with the
        # speech together with the other
        top, second = [0.3, 0.2, 0.4, 0.05], [0.2, 0.13, 0.6, 0.05]
        words = spoken("and the girl said you can do it if you try", 0.0)
        frames = on_screen(("and the boy said", 0.0, 3.0, top), ("you can do it if you try", 0.0, 2.5, second))
        events = ocr_events(frames)
        self.assertEqual(len(events), 2)
        r = find(events, words, [])
        self.assertEqual(r["captions"], 2)
        self.assertEqual([(x["shown"], x["said"]) for x in r["text"]], [("boy", "girl")])
        # the second line's words start as the first line's end, but it was shown with the first: the caption is on time
        self.assertIsNone(r["lag"])
        # or reads the second line in short runs, one of them in part
        frames = on_screen(("and the boy said", 0.0, 3.0, top), ("you can do it if you try", 0.0, 0.8, second),
                           ("you can do it if", 0.8, 1.2, second), ("you can do it if you try", 1.2, 2.0, second))
        r = find(ocr_events(frames), words, [])
        self.assertEqual([(x["shown"], x["said"]) for x in r["text"]], [("boy", "girl")])
        # a caption 1.2 s late, read in pieces, is 1.2 s late
        frames = on_screen(("and the boy said", 1.2, 4.2, top), ("you can do it if you try", 1.2, 3.7, second))
        self.assertEqual(find(ocr_events(frames), words, [])["lag"], 1.2)

    def test_a_caption_of_three_rows_is_one_line_in_any_order_ocr_reads_them(self):
        # the bottom row is lost a frame before the others leave; the top and bottom rows are not stacked with each other
        rows = [("so this is the", 0.0, 3.0, [0.25, 0.30, 0.5, 0.05]), ("story of how we", 0.0, 3.0, [0.25, 0.23, 0.5, 0.05]),
                ("bilt.", 0.0, 2.9, [0.4, 0.16, 0.2, 0.05])]
        for order in (rows, rows[::-1], rows[1:] + rows[:1]):
            events = ocr_events(on_screen(*order))
            self.assertEqual([e["text"] for e in events], ["so this is the story of how we bilt."])
            r = find(events, spoken("so this is the story of how we built", 0.0), [])
            self.assertEqual([(x["shown"], x["said"]) for x in r["text"]], [("bilt", "built")])

    def test_a_row_read_small_as_it_appears_is_still_stacked_with_the_row_above(self):
        # the caption pops in: OCR reads its second row at 0.6 of its size in its first frame, misses it in the next, and
        # reads it whole from then on
        top, second, small = [0.2, 0.30, 0.6, 0.06], [0.3, 0.215, 0.4, 0.06], [0.38, 0.227, 0.24, 0.036]
        frames = on_screen(("nobody believed in", 2.1, 3.9, top), ("it at worst", 2.1, 2.2, small),
                           ("it at worst", 2.3, 3.9, second))
        events = ocr_events(frames)
        self.assertEqual([e["text"] for e in events], ["nobody believed in it at worst"])
        r = find(events, spoken("nobody believed in it at first but we kept going", 2.1), [])
        self.assertEqual([x["shown"] for x in r["text"]], ["worst"])

    def test_captions_it_cannot_read_make_the_video_not_ready(self):
        cues = [[0.0, 1.2, "Hello world."], [1.2, 2.6, "we built it\ntogether"], [2.6, 4.0, "and it works"],
                [4.0, 4.3, "short one"], [4.3, 5.5, "word"]]  # the last two are too short to count
        sign = [{"t0": 0.0, "t1": 5.5, "text": "EXIT ONLY"}]  # other text on screen is not a caption
        spans = unread(sign, cues)
        self.assertEqual(spans, [[0.0, 1.2], [1.2, 2.6], [2.6, 4.0]])
        problems, details = caption_findings(checked(unread=spans, band=0.37))
        self.assertEqual([p["title"] for p in problems], ["Captions could not be read"])
        self.assertIn("none of the 3 captions", problems[0]["detail"])
        self.assertIn("from 37% of its height down", problems[0]["detail"])
        self.assertEqual((problems[0]["at"], problems[0]["end"]), (0.0, 1.2))
        self.assertEqual(lessons.kind(problems[0]["detail"]), "caption_unread")
        self.assertIn("checked 0 caption lines", details[0])

    def test_captions_read_in_part_raise_nothing_new(self):
        cues = [[0.0, 1.2, "Hello world."], [1.2, 2.6, "we built it\nall together"], [2.6, 4.0, "and it works"]]
        # only the bottom line of one caption was read
        self.assertEqual(unread([{"t0": 1.2, "t1": 2.6, "text": "all together"}], cues), [])
        self.assertEqual(unread([{"t0": 2.7, "t1": 3.9, "text": "and it works"}], cues), [])
        # two captions are too few to judge by
        self.assertEqual(unread([], cues[:2]), [])
        self.assertEqual(caption_findings(checked(captions=2))[0], [])

    def test_a_check_that_read_no_captions_says_so_without_a_problem(self):
        problems, details = caption_findings(checked(words=12, band=0.37))
        self.assertEqual(problems, [])
        self.assertIn("no text on screen read as captions of the speech; the check reads the frame from 37% of its height down",
                      details)
        for r in (checked(), checked(captions=3, words=12), checked(words=12, unread=[[0.0, 1.0]]),
                  checked(words=12, subtitles=True)):  # no speech, captions read, unread found, subtitles blanked on purpose
            self.assertFalse(any("no text on screen" in d for d in caption_findings(r)[1]))

    def test_a_wrong_line_framx_did_not_draw_is_not_sent_to_fix_words(self):
        flag = {"t0": 1.0, "t1": 2.5, "text": "we spent the winter", "shown": "winter", "said": "summer", "p": [0.9],
                "verdict": "caption wrong"}
        for x, fix in ((flag, "correct them with fix_words"),
                       ({**flag, "where": "in own.ass"}, "correct it in own.ass and render again, or tell the user if it "
                                                         "is part of the source footage"),
                       ({**flag, "verdict": "not checked", "where": "in your own captions"},
                        "listen with a second check; if it is wrong, correct it in your own captions and render again")):
            problem, = caption_findings(checked(captions=1, words=4, text=[x]))[0]
            self.assertIn(fix, problem["detail"])
            self.assertEqual(lessons.kind(problem["detail"]), "caption_words")
            self.assertEqual("fix_words" in problem["detail"], "where" not in x)

    def test_captions_the_agent_burned_in_itself_are_checked(self):
        """A render with framx's captions off, the agent's own lines burned in through "filters": a wrong word is found
        and sent back to the agent's captions, not to fix_words. Without lines drawn, the same render is READY."""
        if not voice.voices("en"):
            self.skipTest("no English voice installed on this Mac")
        lines = voice.narrate("We spent the whole summer building this tool. It reads every caption on the screen. "
                              "Then it listens to the speech once more.", self.media_dir / "talk.wav")["lines"]
        talk = self.media_dir / "talk.mp4"
        # a box moves across the card: a slower voice makes the clip longer than 10 s, and a picture that stands still
        # that long is a problem of its own
        subprocess.run([media.ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0x22313f:s=640x360:r=30",
                        "-f", "lavfi", "-i", "color=c=0xd0a040:s=80x80:r=30", "-i", str(self.media_dir / "talk.wav"),
                        "-filter_complex", "[0][1]overlay=x='mod(t*60,560)':y=40[v]", "-map", "[v]", "-map", "2:a",
                        "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(talk)], check=True)
        ts = lambda t: f"{int(t // 3600)}:{int(t // 60 % 60):02d}:{t % 60:05.2f}"
        own = self.root / "own.ass"
        own.write_text("\n".join([
            "[Script Info]", "ScriptType: v4.00+", "PlayResX: 640", "PlayResY: 360", "",
            "[V4+ Styles]",
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
            "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, "
            "MarginV, Encoding",
            "Style: Caption,Arial,24,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,2,0,2,20,20,24,1", "",
            "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
            *[f"Dialogue: 0,{ts(x['s'])},{ts(x['e'])},Caption,,0,0,0,,{x['text'].replace('summer', 'winter')}" for x in lines],
            ""]))
        tl = {"size": "640x360", "captions": False, "video": [{"source": str(talk)}]}
        drawn, bare = self.root / "drawn.mp4", self.root / "bare.mp4"
        render.render_timeline({**tl, "filters": f"subtitles=filename={own}"}, drawn)
        render.render_timeline(tl, bare)

        r = capcheck.check_video(drawn, use_cloud=False)
        words = [p for p in r["findings"] if lessons.kind(p["detail"]) == "caption_words"]
        self.assertEqual(len(words), 1, r["findings"])
        self.assertIn('shows "winter"', words[0]["detail"])
        self.assertIn("correct it in your own captions", words[0]["detail"])
        self.assertFalse(any("fix_words" in p["detail"] for p in r["findings"]))
        self.assertGreaterEqual(int(r["measurements"][0].split()[1]), 2, r["measurements"])  # "checked N caption lines"

        r = capcheck.check_video(bare, use_cloud=False)
        self.assertEqual(r["findings"], [])
        self.assertIn("no text on screen read as captions of the speech", " ".join(r["measurements"]))

    def _caption_file(self):
        if not voice.voices("en"):
            self.skipTest("no English voice installed on this Mac")
        lines = voice.narrate("We spent the whole summer building this tool. It reads every caption on the screen. "
                              "Then it listens to the speech once more.", self.media_dir / "talk.wav")["lines"]
        talk = self.media_dir / "talk.mp4"
        subprocess.run([media.ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0x22313f:s=640x360:r=30",
                        "-i", str(self.media_dir / "talk.wav"), "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                        "-c:a", "aac", str(talk)], check=True)
        ts = lambda t: f"{int(t // 3600)}:{int(t // 60 % 60):02d}:{t % 60:05.2f}"
        own = self.root / "own.ass"
        own.write_text("\n".join([
            "[Script Info]", "ScriptType: v4.00+", "PlayResX: 640", "PlayResY: 360", "",
            "[V4+ Styles]",
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
            "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, "
            "MarginV, Encoding",
            "Style: Caption,Impact,30,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,2,0,8,20,20,30,1",
            "Style: Translation,Georgia,20,&H0000FFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,1,0,2,20,20,24,1",
            "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
            *[f"Dialogue: 0,{ts(x['s'])},{ts(x['e'])},Caption,,0,0,0,,{x['text']}" for x in lines],
            ""]))
        return talk, lines, own

    def test_a_caption_file_is_checked_and_its_fixes_name_the_file(self):
        """An ASS file can contain speech and a translation with a separate style."""
        talk, lines, own = self._caption_file()
        first = lines[0]
        own.write_text(own.read_text().replace("summer", "winter") +
                       f"Dialogue: 0,{captioning.ass_time(first['s'])},{captioning.ass_time(first['e'])},Translation,,0,0,0,,"
                       "Nous avons passé l'été à construire\n")
        out = self.root / "own.mp4"
        render.render_timeline({"size": "640x360", "video": [{"source": str(talk)}], "caption_file": str(own)}, out)
        r = capcheck.check_video(out, use_cloud=False)
        words = [p for p in r["findings"] if lessons.kind(p["detail"]) == "caption_words"]
        self.assertEqual(len(words), 1, r["findings"])
        self.assertIn('shows "winter"', words[0]["detail"])
        self.assertIn("correct it in own.ass", words[0]["detail"])
        self.assertFalse(any("fix_words" in p["detail"] for p in r["findings"]))
        self.assertEqual(int(r["measurements"][0].split()[1]), 3, r["measurements"])  # "checked 3 caption lines", at the top

    def test_supplied_translation_and_spoken_captions_in_the_finished_movie(self):
        """The two movies differ by one English word. Both show the same three written Chinese lines."""
        talk, lines, own = self._caption_file()
        original = own.read_text()
        translation = ["我们花了一整个夏天制作这个工具。", "它会读取屏幕上的每条字幕。", "然后再听一遍原声。"]
        timeline = {"size": "640x360", "video": [{"source": str(talk)}],
                    "subtitles": [{"start": x["s"], "end": x["e"], "text": text}
                                  for x, text in zip(lines, translation, strict=True)]}
        for season in ("winter", "summer"):
            with self.subTest(season=season):
                script = self.root / f"{season}.ass"
                script.write_text(original.replace("summer", season))
                movie = self.root / f"{season}.mp4"
                render.render_timeline({**timeline, "caption_file": str(script)}, movie)
                result = capcheck.check_video(movie, use_cloud=False)
                self.assertIn("checked 3 caption lines", result["measurements"][0])
                self.assertIn("3 of 3 supplied lines", result["measurements"][1])
                issues = [p for p in result["findings"] if p["kind"] == "caption_words"]
                self.assertEqual(len(issues), int(season == "winter"), result["findings"])
                if issues:
                    self.assertIn('shows "winter"', issues[0]["detail"])
                    self.assertIn('in winter.ass', issues[0]["detail"])

    def test_lines_of_a_caption_file_in_other_styles_are_not_read_as_captions(self):
        line = lambda text, y=0.2: {"text": text, "conf": 0.9, "y": y}
        frames = [[line("Nous avons passé l'été ici", 0.1), line("we spent the summer here")] for _ in range(int(2 * FPS))]
        rec = {"timeline": {"caption_file": {"path": "/x/own.ass", "captions": [[0.0, 2.0, "we spent the summer here"]],
                                             "other": [[0.0, 2.0, "Nous avons passé l’été ici"]]}}}
        kept = capcheck.without_text_on_screen(frames, rec)
        self.assertEqual([x["text"] for x in kept[0]], ["we spent the summer here"])  # the translation goes, the caption stays
        self.assertEqual(capcheck.without_text_on_screen(frames, {"timeline": {}}), frames)  # a record from before

    def test_framing_hint_offers_follow_first_and_the_whole_picture_last(self):
        hits = [(1.0, "left"), (1.5, "left"), (2.0, "left"), (2.5, None)]
        fixed, = cut_findings(2, hits, 3.0, follows=False)
        detail = fixed["detail"]
        self.assertTrue(detail.startswith("video clip 2: the subject is cut by the frame's left edge at 1.0-2.5 s"))
        self.assertLess(detail.index('"focus": "follow"'), detail.index("split it where the subject moves"))
        self.assertLess(detail.index("split it"), detail.index('the whole picture on the clip\'s "background" ("fit": "pad")'))
        self.assertEqual(lessons.kind(detail), "subject_cut")
        following, = cut_findings(2, hits, 3.0, follows=True)
        self.assertNotIn('"focus": "follow"', following["detail"])
        self.assertLess(following["detail"].index("split it where the subject moves"), following["detail"].index('"fit": "pad"'))
        self.assertEqual(cut_findings(1, [(1.0, "right"), (1.5, None)], 2.0, follows=False), [])  # half a second is brief
        # each crop of a split is a picture of its own: the fix names its point, and the seam between side-by-side crops
        bottom, = cut_findings(3, hits, 3.0, follows=False, half="bottom")
        self.assertIn("video clip 3: the subject in the bottom half is cut by the frame's left edge at 1.0-2.5 s: move the "
                      "second focus point toward the left", bottom["detail"])
        seam, = cut_findings(3, [(t, "right" if s else None) for t, s in hits], 3.0, follows=False, half="left")
        self.assertEqual((seam["title"], seam["facts"]), ("Subject is cut off on the right of the left half", {"side": "right", "half": "left"}))
        self.assertIn("in the left half is cut by the frame's seam at 1.0-2.5 s: move the first focus point toward the right",
                      seam["detail"])
        self.assertEqual([lessons.kind(x["detail"]) for x in (bottom, seam)], ["subject_cut", "subject_cut"])

    def test_each_crop_of_a_split_is_checked_where_it_trims_the_source(self):
        from framx.capcheck import half_window
        shown = lambda c, point, size: tuple(round(v, 3) for v in half_window(c, point, size, (1920, 1080)))
        # a square frame's 2:1 crop of 16:9 footage keeps the whole width and trims rows: checked at the top and bottom
        self.assertEqual(shown({"zoom": None}, [0.5, 0.5], (1080, 540)), (0.0, 0.056, 1.0, 0.944))
        # zoomed, as a panel split is: a window around the point, trimming both ways
        left, top, right, bottom = shown({"zoom": [2.5, 2.5]}, [0.11, 0.42], (1080, 960))
        self.assertEqual(left, 0.0)  # kept inside the picture
        self.assertLess(right - left, 0.9)
        self.assertLess(bottom - top, 0.9)
        # a push in starts on the whole crop and tightens toward the point frame by frame, as render's zoompan does
        push = {"zoom": [1.0, 1.6], "frames": 60}
        first, last, tightest = (tuple(round(v, 3) for v in half_window(push, [0.25, 0.4], (360, 320), (1280, 720), k))
                                 for k in (0, 59, None))
        self.assertEqual((first[1], first[3]), (0.0, 1.0))  # every row at the start
        self.assertEqual((last[1], last[3]), (0.15, 0.775))
        self.assertEqual(tightest, last)  # what decides whether the crop is checked at all
        # a crop's edge against the other crop is the seam, stacked or side by side
        seam, = cut_findings(2, [(1.0, "bottom"), (1.5, "bottom"), (2.0, None)], 3.0, follows=False, half="top")
        self.assertIn("in the top half is cut by the frame's seam at 1.0-2.0 s: move the first focus point toward the bottom",
                      seam["detail"])

    def test_vision_looks_at_one_crop_of_a_split_on_its_own(self):
        from framx import follow
        src = make_video(self.media_dir / "wide.mp4", duration=1.5)
        whole = follow.subjects(src, 0.0, 1.0, every=0.5)
        top = follow.subjects(src, 0.0, 1.0, every=0.5, region=(0, 0, 1, 0.5))
        self.assertEqual(len(top), len(whole))
        self.assertEqual(len(list((self.cache_dir / "follow").glob("*.json"))), 2)  # kept apart from the whole frame

    def test_framing_checks_the_rows_a_wider_crop_keeps_and_quick_cuts(self):
        # the rows of a 4:3 picture a 16:9 crop keeps, as graph crops and zooms it
        clip = lambda focus, zoom=None: {"focus": focus, "zoom": zoom, "frames": 30}
        rows = lambda c, k=0: tuple(round(v, 3) for v in render.crop_window(c, (1280, 720), (960, 720), k, 30.0)[1::2])
        self.assertEqual(rows(clip([0.5, 0.5])), (0.125, 0.875))
        self.assertEqual(rows(clip("follow")), (0.125, 0.875))  # following moves the window only from side to side
        self.assertEqual(rows(clip([0.5, 1.0])), (0.25, 1.0))
        self.assertEqual(rows(clip([0.5, 1.0], [1.4, 1.4])), (0.464, 1.0))
        self.assertEqual(rows(clip([0.5, 0.0], [1.0, 2.0]), 29), (0.0, 0.375))  # the zoom's last frame
        top, = cut_findings(3, [(4.0, "top"), (4.5, "top"), (5.0, None)], 6.0, follows=True)
        self.assertEqual((top["title"], top["facts"]), ("Subject is cut off at the top", {"side": "top", "half": None}))
        self.assertIn('"focus" [x, y] with y toward the top', top["detail"])
        self.assertNotIn('"follow"', top["detail"])  # following moves the window only from side to side
        self.assertEqual(lessons.kind(top["detail"]), "subject_cut")
        # a one-second clip looked at four times: two looks in a row are half the clip
        quick = [(10.0, "left"), (10.25, "left"), (10.5, None), (10.75, None)]
        self.assertEqual(len(cut_findings(1, quick, 11.0, follows=False, least=0.5)), 1)
        self.assertEqual(cut_findings(1, quick[1:], 11.0, follows=False, least=0.5), [])  # one look is not enough

    def test_a_zoomed_tall_crop_is_checked_at_the_top_within_its_columns(self):
        # a 9:16 crop of a 4:3 talk keeps every row: only its sides can cut the speaker
        clip = lambda focus, zoom=None: {"focus": focus, "zoom": zoom, "frames": 60}
        view = lambda c, k=0: tuple(round(v, 3) for v in render.crop_window(c, (1080, 1920), (960, 720), k, 30.0))
        self.assertEqual(view(clip([0.5, 0.5])), (0.289, 0.0, 0.711, 1.0))
        # a zoom trims rows and columns toward the focus, as render's zoompan does
        self.assertEqual(view(clip([0.5, 0.3], [1.5, 1.5])), (0.359, 0.1, 0.641, 0.767))
        self.assertEqual(view(clip([0.5, 0.5], [1.0, 2.0])), (0.289, 0.0, 0.711, 1.0))  # a push in starts whole
        self.assertEqual(view(clip([0.5, 0.5], [1.0, 2.0]), 59), (0.395, 0.25, 0.605, 0.75))
        # the speaker's face in the source, whole there, as Apple Vision boxes it: from about the brows down
        face = [0.42, 0.12, 0.16, 0.24]
        side = lambda focus, zoom, k=0: capcheck.rows_side([face], render.crop_window(clip(focus, zoom), (1080, 1920),
                                                                                     (960, 720), k, 30.0))
        self.assertIsNone(side([0.5, 0.5], None))
        self.assertEqual(side([0.5, 0.7], [1.5, 1.5]), "top")  # the zoom toward a low point cuts off half the face
        self.assertIsNone(side([0.5, 0.5], [1.5, 1.5]))  # a close-up that trims the brows, under a fifth of the face
        self.assertIsNone(side([0.5, 0.2], [1.5, 1.5]))  # the same zoom toward a high point keeps the face
        self.assertEqual(side([0.5, 0.5], [1.0, 2.0], 59), "top")  # the push in's last frame
        # a face beside the crop is not in the frame, whatever the rows
        low = render.crop_window(clip([0.5, 0.7], [1.5, 1.5]), (1080, 1920), (960, 720), 0, 30.0)
        self.assertIsNone(capcheck.rows_side([[0.05, 0.0, 0.15, 0.24]], low))
        # a cut caused by the zoom may also be fixed by zooming less
        zoomed, = cut_findings(2, [(1.0, "top"), (1.5, "top"), (2.0, None)], 3.0, follows=False, zooms=True)
        self.assertIn('"focus" [x, y] with y toward the top (y = 0 is the top) or a smaller "zoom", or split', zoomed["detail"])
        self.assertEqual(lessons.kind(zoomed["detail"]), "subject_cut")

    def test_a_crop_in_a_clips_own_filters_is_what_framx_frames_and_checks(self):
        # a 4:3 talk the agent cropped to 9:16 itself, panning, in the clip's "filters", with no focus
        from framx import timeline
        src = make_video(self.media_dir / "talk.mp4", duration=2.0, size="960x720")
        tall = lambda **c: {"size": "360x640", "fps": 30, "captions": False,
                            "video": [{"source": str(src), "in": 0.0, "out": 1.5, **c}]}
        self.assertEqual(timeline.normalize(tall())["video"][0]["focus"], "follow")  # the whole 4:3 picture is followed
        out = self.root / "cropped.mp4"
        res = render.render_timeline(tall(filters="crop=w=405:h=720:x='100+40*t':y=0"), out)
        self.assertEqual(res["widened"], [])  # nothing is left to follow, so no view widens on black
        rec = json.loads(render.record_path(out).read_text())
        c = rec["timeline"]["video"][0]
        self.assertEqual(c["focus"], [0.5, 0.5])
        # the agent's crop is a crop too: Vision looks at the sides of the rendered clip
        self.assertEqual(capcheck.framing(out, rec), [])  # no faces in this picture
        self.assertEqual(len(list((self.cache_dir / "follow").glob("*.json"))), 1)
        # asked to follow, it follows in the picture the filters make, which already has the frame's shape
        self.assertEqual(render.follow_plan({**c, "focus": "follow"}, (360, 640))[1], 1.0)
        cut, = cut_findings(1, [(1.0, "left"), (1.5, "left"), (2.0, None)], 3.0, follows=False, cropped=True)
        self.assertIn('that clip\'s own "filters" crop its picture: move their crop toward the left, or take the crop out '
                      'of "filters" and give the clip "focus": "follow"', cut["detail"])
        self.assertEqual(lessons.kind(cut["detail"]), "subject_cut")

    def test_a_name_is_listened_to_not_taken_as_written(self):
        flag = {"t0": 1.0, "t1": 2.0, "text": "the build is sabre now", "shown": "sabre", "said": "stable", "p": [0.9]}
        # the check's Whisper heard "stable" where the caption shows "sabre": a name does not hide the flag
        r = find([{"t0": 1.0, "t1": 2.4, "text": flag["text"]}], spoken("the build is stable now", 1.0), [])
        self.assertEqual([(x["shown"], x["said"]) for x in r["text"]], [("sabre", "stable")])
        # only names that look like names count, so a misheard word passed as one does not
        names = set(name_targets(["streams", "LlamaIndex"], dictionary()))
        self.assertEqual(names, {"llamaindex"})
        # the second listen decides: a wrong word that sounds close is still wrong
        streams = {**flag, "text": "you have stolen my streams", "shown": "streams", "said": "dreams"}
        self.assertEqual(verdict(streams, "you have stolen my dreams", {"streams"}, names), "caption wrong")
        # a word outside the dictionary passes as a name, and is still wrong when the second listen hears another word
        self.assertEqual(verdict(flag, "the build is stable now", {"sabre"}, names | {"sabre"}), "caption wrong")
        name = {**flag, "text": "LlamaIndex makes it easy", "shown": "llamaindex", "said": "a lot my index"}
        self.assertEqual(verdict(name, "llama index makes it easy", {"llamaindex"}), "caption wrong")  # first word: not a capital
        self.assertEqual(verdict(name, "llama index makes it easy", {"llamaindex"}, names), "name")

    def test_flags_without_a_second_listen_say_why(self):
        self.assertIn("needs macOS 26, and this Mac runs macOS 15.5", capcheck.apple_unavailable("en", "15.5"))
        self.assertIsNone(capcheck.apple_unavailable("en", "26.1"))
        with self.assertRaisesRegex(RuntimeError, "not used for this language"):
            capcheck.apple_listen(capcheck.np.zeros(16000, dtype="float32"), [(0.0, 1.0)], "hi")
        flag = {"t0": 1.0, "t1": 2.0, "text": "the build is sabre now", "shown": "sabre", "said": "stable", "p": [0.9],
                "verdict": "not checked"}
        r = checked(text=[flag], unheard="Apple's speech model needs macOS 26, and this Mac runs macOS 15.5")
        notice = capcheck.unheard_notice(r)
        self.assertIn("No second listen: Apple's speech model needs macOS 26", notice)
        self.assertIn("1 caption line that Whisper heard differently stays flagged", notice)
        self.assertIsNone(capcheck.unheard_notice({**r, "unheard": None}))
        self.assertIsNone(capcheck.unheard_notice({**r, "text": [{**flag, "verdict": "caption ok"}]}))
        problems, details = caption_findings(r)
        text = checks.as_text({"findings": problems, "note": None, "notice": notice, "measurements": details})
        self.assertTrue(text.startswith("NOT READY: 1 problem"))
        self.assertIn("\n\n" + notice + "\n\nmeasurements:", text)

    def test_the_unread_guard_holds_back_where_ocr_cannot_help(self):
        cues = [[0.0, 1.0, "we spent the summer"], [1.0, 2.0, "building a better way"], [2.0, 3.0, "and it worked"]]
        self.assertTrue(capcheck.ocr_reads(cues, "en"))
        self.assertTrue(capcheck.ocr_reads([[0, 1, "我们一起做"]], "zh"))
        self.assertFalse(capcheck.ocr_reads([[0, 1, "नमस्ते दोस्तों"]], "hi"))  # Apple Vision reads no Devanagari
        self.assertFalse(capcheck.ocr_reads([[0, 1, "Καλημέρα σας"]], "el"))
        # captions under a title card are left out by the check itself, so they are not counted as unread
        rec = {"text_spans": [[0.0, 2.5], [2.5, 3.0]], "timeline": {"overlays": [
            {"kind": "text", "text": "a name", "start": 2.5, "end": 3.0}]}}
        self.assertEqual(capcheck.hidden_spans(rec), [[0.0, 2.5]])
        self.assertEqual(unread([], cues, capcheck.hidden_spans(rec)), [])
        self.assertEqual(len(unread([], cues, [])), 3)

    def test_a_render_changed_in_place_is_not_ready_until_adopted(self):
        """A grade written over a render: the check says so and keeps nothing for the app; the app's own check asks for
        the agent. Once adopted, the check uses the timeline again, says what changed and keeps its result."""
        from framx import checks, review
        src = make_video(self.media_dir / "talk.mp4", duration=3.0)
        out = (self.root / "clip.mp4").resolve()
        render.render_timeline({"size": "640x360", "fps": 30, "captions": False,
                                "video": [{"source": str(src), "in": 0.0, "out": 2.0}]}, out)
        rendered = review.record(out)["mtime"]
        rework(out)
        r = capcheck.check_video(out, use_cloud=False)
        self.assertEqual(r["findings"][0]["title"], "Changed after framx rendered it")
        self.assertIn("call adopt with what you changed and check again; otherwise remove the file and render it again",
                      checks.as_text(r))
        self.assertIsNone(checks.latest(render.record_path(out), r["version"]))
        with self.assertRaisesRegex(ValueError, "changed outside framx after it was rendered. Ask the agent"):
            capcheck.check_video(out, use_cloud=False, expected_version=str(rendered))

        review.adopt(out, "grey grade")
        r = capcheck.check_video(out, use_cloud=False)
        self.assertEqual(r["findings"], [])
        self.assertIn("changed outside framx after the render: grey grade. Cut edges, sound timing and caption placement "
                      "are checked from the render's timeline", " ".join(r["measurements"]))
        self.assertEqual(checks.latest(render.record_path(out), str(out.stat().st_mtime_ns)), r)  # the app shows it

        # a file at that path that is no longer the edit is checked as one framx did not render
        rework(out, "-t", "1.0", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "copy")
        r = capcheck.check_video(out, use_cloud=False)
        self.assertFalse(any(p["title"] == "Changed after framx rendered it" for p in r["findings"]))



class TestStillPicture(IsolatedTestCase):
    """The check that the picture moves: a voice over one card with only the captions changing is NOT READY; footage,
    a small inset that moves, a waveform and slides that change are not."""

    def picture(self, name: str, seconds: float, vf: str = "null", color: str = "0x1f2b40", captions: bool = True,
                inset: bool = False) -> Path:
        """A 640x360 picture with a line of captions low in the frame that changes every 1.5 s, drawn with `vf`; with
        `inset`, a 12-pixel square moves inside a small box in the lower left, as a speaker's inset on a slide."""
        path = self.media_dir / name
        script = self.root / f"{name}.ass"
        ts = lambda t: f"0:{int(t // 60):02d}:{t % 60:05.2f}"
        words = ["the first part", "and then the next", "what we found", "why it matters", "where it goes"]
        script.write_text(ass(640, 360, [f"Dialogue: 0,{ts(1.5 * k)},{ts(1.5 * k + 1.4)},Caption,,0,0,0,,{words[k % 5]}"
                                         for k in range(int(seconds / 1.5))] if captions else []))
        moving = ("[0:v]drawbox=x=20:y=250:w=60:h=60:color=0x8899aa:t=fill[p];"
                  "[p][1:v]overlay=x='24+20*abs(sin(t*3))':y='260+10*abs(cos(t*2))'[q];[q]") if inset else "[0:v]"
        subprocess.run([media.ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c={color}:s=640x360:r=30:d={seconds}",
                        "-f", "lavfi", "-i", f"color=c=white:s=12x12:r=30:d={seconds}", "-filter_complex",
                        f"{moving}{vf},subtitles=filename={script.name}:fontsdir={captioning.FONTS}[v]", "-map", "[v]",
                        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(path)], check=True, cwd=self.root)
        return path

    def check(self, video: Path, rec=None) -> tuple[list, list]:
        """still_picture as check_video runs it, with the caption lines OCR reads in the lower part of the frame."""
        top = band_top(rec)
        return capcheck.still_picture(video, rec, {"caption_boxes": capcheck.caption_boxes(ocr_events(ocr_lines(video, top=top)), top)})

    def test_one_card_under_changing_captions_stands_still(self):
        problems, details = self.check(self.picture("card.mp4", 12))
        self.assertEqual([p["title"] for p in problems], ["Picture stands still"])
        self.assertIn("waveform", problems[0]["detail"])
        self.assertNotIn("zoom", problems[0]["detail"])
        self.assertEqual(lessons.kind(problems[0]["detail"]), "still_picture")
        self.assertGreaterEqual(problems[0]["end"] - problems[0]["at"], 11)
        self.assertIn("picture still", details[0])
        # the agent's own caption_file is read over the whole frame (caption_box [0, 1]): measured from what OCR reads
        problems, _ = self.check(self.picture("own.mp4", 12), {"caption_box": [0.0, 1.0]})
        self.assertEqual([p["title"] for p in problems], ["Picture stands still"])
        # framx's own caption band, from its record, is left out the same way
        problems, _ = capcheck.still_picture(self.picture("band.mp4", 12), {"caption_box": [0.8, 0.95]}, {})
        self.assertEqual([p["title"] for p in problems], ["Picture stands still"])

    def test_footage_a_small_inset_and_changing_slides_do_not(self):
        self.assertEqual(self.check(make_video(self.media_dir / "moving.mp4", duration=12.0)), ([], []))
        self.assertEqual(self.check(self.picture("inset.mp4", 12, inset=True)), ([], []))
        # three slides of 12 s, each a new picture: still stretches are measured, none is a problem
        slides = [self.picture(f"slide{k}.mp4", 12, f"drawbox=x={40 + 180 * k}:y=40:w=200:h=150:color=white:t=fill", c, captions=False)
                  for k, c in enumerate(("0x1f2b40", "0x402b1f", "0x1f4030"))]
        talk = self.media_dir / "slides.mp4"
        subprocess.run([media.ffmpeg(), "-v", "error", "-y", *sum((["-i", str(v)] for v in slides), []), "-filter_complex",
                        "concat=n=3:v=1:a=0", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(talk)], check=True)
        problems, details = capcheck.still_picture(talk, None, {})
        self.assertEqual(problems, [])
        self.assertIn("at 0.0-11.5, 12.0-23.5, 24.0-35.5 s, the longest 11.5 s of 36.0 s", details[0])

    def test_still_stretches_break_at_a_new_picture_or_movement_not_at_a_swapped_label(self):
        still, label, cut = (0.0, 0.0), (5.0, 0.01), (40.0, 0.6)
        pairs = [still] * 20 + [label] * 3 + [still] * 20 + [cut] + [still] * 6 + [label] * 4 + [still] * 5
        change, area = zip(*pairs)
        self.assertEqual(capcheck.still_spans(change, area), [(0.0, 21.5), (22.0, 25.0), (27.0, 29.5)])
        self.assertEqual(capcheck.still_spans([0.4] * 6, [0.0] * 6), [(0.0, 3.0)])  # under MOVES: noise, not movement
        self.assertEqual(capcheck.still_spans([], []), [])

    def test_a_filtered_crop_that_cuts_both_sides_needs_widening(self):
        issue, = cut_findings(1, [(0, "left"), (0.5, "right")], 1, False, cropped=True, fit="pad")
        self.assertIn("left and right edges", issue["detail"])
        self.assertIn("widen the crop", issue["detail"])
        self.assertEqual((issue["at"], issue["end"]), (0, 1))

    def test_filtered_pad_and_blur_check_the_foreground_edges(self):
        from unittest.mock import patch

        src = make_video(self.media_dir / "src.mp4", duration=1)
        for fit, filters, captions in (("pad", "crop=240:180", False), ("pad", "crop=240:180", True),
                                       ("blur", "crop=240:180", True), ("pad", "", False),
                                       ("pad", "scale=240:180", False)):
            with self.subTest(fit=fit, filters=filters, captions=captions):
                clip = {"source": str(src), "fit": fit}
                if filters:
                    clip["filters"] = filters
                video = self.root / f"{fit}-{filters[:4]}-{captions}.mp4"
                render.render_timeline({"size": "180x320", "video": [clip], "captions": False,
                                        "subtitles": [{"start": 0, "end": 1, "text": "Caption"}] if captions else []}, video)
                rec = json.loads(render.record_path(video).read_text())
                with patch("framx.follow.subjects", return_value=[{"faces": [[0, 0.3, 0.2, 0.3]]}] * 2 + [{}, {}]) as subjects:
                    findings = capcheck.framing(video, rec)
                if not filters.startswith("crop"):
                    subjects.assert_not_called()
                    self.assertEqual(findings, [])
                    continue
                issue, = findings
                self.assertEqual((issue["at"], issue["end"]), (0, 0.5))
                self.assertIn('"filters"', issue["detail"])
                self.assertIn('"fit": "crop" with "focus": "follow"', issue["detail"])
                x, y, w, h = subjects.call_args.kwargs["region"]
                self.assertEqual((x, w), (0, 1))
                self.assertAlmostEqual(h * 320, 135, delta=1)
                if captions:
                    self.assertLess(y * 320, 85)
                if fit == "pad":
                    raw = subprocess.check_output([media.ffmpeg(), "-v", "error", "-i", str(video), "-frames:v", "1",
                                                   "-pix_fmt", "gray", "-f", "rawvideo", "-"])
                    frame = np.frombuffer(raw, np.uint8).reshape(320, 180)
                    rows = np.flatnonzero(frame[:, 4] > 15)
                    self.assertAlmostEqual(rows[0], y * 320, delta=2)
                    self.assertAlmostEqual(rows[-1] + 1, (y + h) * 320, delta=2)

    def test_subprocess_stderr_and_vertical_face_cuts_on_filtered_crops(self):
        from unittest import mock

        # 1. Subprocess failures surface stderr instead of bare exit codes
        bad_helper = self.root / "fail-ocr"
        bad_helper.write_text("#!/bin/sh\necho 'Vision framework boom' >&2\nexit 2\n")
        bad_helper.chmod(0o755)
        src = make_video(self.media_dir / "tiny.mp4", duration=0.6)
        with mock.patch("framx.capcheck.ocr_tool", return_value=str(bad_helper)):
            with self.assertRaisesRegex(RuntimeError, "Apple Vision OCR helper failed.*Vision framework boom"):
                capcheck.ocr_lines(src)

        # 2. cut_side detects top/bottom face cuts when check_vertical=True (e.g., custom crop filters)
        row_top_cut = {"faces": [[0.35, 0.0, 0.25, 0.22]], "people": []}
        row_bottom_cut = {"faces": [[0.35, 0.80, 0.25, 0.20]], "people": []}
        self.assertIsNone(capcheck.cut_side(row_top_cut))
        self.assertEqual(capcheck.cut_side(row_top_cut, check_vertical=True), "top")
        self.assertEqual(capcheck.cut_side(row_bottom_cut, check_vertical=True), "bottom")

        # 3. framing checks vertical face cuts on narrow crops with custom filters
        out = self.root / "narrow.mp4"
        render.render_timeline({
            "size": "360x640",
            "fps": 30,
            "captions": False,
            "video": [{"source": str(src), "filters": "crop=iw:ih:0:0"}],
        }, out)
        rec = json.loads(render.record_path(out).read_text())
        fake_rows = [row_top_cut] * 4
        with mock.patch("framx.follow.subjects", return_value=fake_rows):
            found = capcheck.framing(out, rec)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["title"], "Subject is cut off at the top")


class TestPictureChecks(IsolatedTestCase):
    """Frames a change after the render dropped and an overlay's transparent ground drawn opaque by one are problems;
    a single colour, flicker, low text contrast and an opaque overlay on a flat ground are measured, with where."""

    def footage(self, name="footage.mp4", seconds=3, vf="null") -> Path:
        path = self.media_dir / name
        subprocess.run([media.ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=s=640x360:r=30:d={seconds}",
                        "-vf", vf, "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(path)], check=True)
        return path

    def picture_checks(self, out: Path) -> tuple[list, list]:
        rec = capcheck._load_record(render.record_path(out), out.stat().st_mtime_ns)
        return capcheck.picture_checks(out, rec, {"caption_boxes": []})

    def test_frames_a_change_dropped_make_the_render_not_ready(self):
        from framx import review
        tl = {"size": "640x360", "fps": 30, "captions": False, "video": [{"source": str(self.footage()), "in": 0, "out": 2}]}
        out = self.root / "clip.mp4"
        render.render_timeline(tl, out)
        self.assertEqual(self.picture_checks(out)[0], [])
        rework(out, "-c:v", "libx264", "-preset", "ultrafast", "-crf", "30", "-c:a", "copy")  # every frame kept
        review.adopt(out, "made it smaller")
        self.assertEqual(self.picture_checks(out)[0], [])
        rework(out, "-t", "1.9", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "copy")  # within the length adopt allows
        review.adopt(out, "trimmed the end")
        problems, _ = self.picture_checks(out)
        self.assertEqual([p["title"] for p in problems], ["Frames missing"])
        self.assertIn("the file has 57 of the 60 frames framx rendered, missing at 1.90-2.00 s", problems[0]["detail"])
        self.assertEqual(lessons.kind(problems[0]["detail"]), "frames_missing")

    def test_an_overlays_transparent_ground_drawn_opaque_is_not_ready_and_a_grade_is_not(self):
        from PIL import Image, ImageDraw

        from framx import review
        badge = self.media_dir / "badge.png"
        im = Image.new("RGBA", (200, 200), (0, 0, 0, 0))
        ImageDraw.Draw(im).ellipse((50, 50, 150, 150), fill=(240, 60, 50, 255))
        im.save(badge)
        flat = Image.new("RGB", im.size, (0, 0, 0))
        flat.paste(im, mask=im.split()[3])
        flat.save(self.media_dir / "flat.png")
        footage = self.footage()
        tl = lambda image: {"size": "640x360", "fps": 30, "captions": False,
                            "video": [{"source": str(footage), "in": 0, "out": 2}],
                            "overlays": [{"image": str(image), "box": [0.5, 0.1, 0.45, 0.8], "start": 0.2, "end": 1.8}]}
        graded, out, side = self.root / "graded.mp4", self.root / "clip.mp4", self.root / "side.mp4"
        render.render_timeline(tl(badge), graded)
        rework(graded, "-vf", "eq=contrast=1.2:saturation=0.5", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "copy")
        review.adopt(graded, "a grade")
        problems, lines = self.picture_checks(graded)
        self.assertEqual(problems, [])
        self.assertTrue(any(x.startswith("transparency: overlay 1 (badge.png) compared with the render in 3 frames") for x in lines))
        render.render_timeline(tl(badge), out)
        render.render_timeline(tl(self.media_dir / "flat.png"), side)
        out.write_bytes(side.read_bytes() + EMPTY_BOX)  # the badge composited again without its transparency
        review.adopt(out, "composited the badge again")
        problems, _ = self.picture_checks(out)
        self.assertEqual([p["title"] for p in problems], ["Transparent region drawn opaque"])
        self.assertIn("overlay 1 (badge.png) is drawn opaque where its picture is transparent", problems[0]["detail"])
        self.assertIn("the file shows black there", problems[0]["detail"])
        self.assertEqual((problems[0]["at"], problems[0]["end"]), (0.2, 1.8))
        self.assertEqual(lessons.kind(problems[0]["detail"]), "transparency_lost")

    def test_a_prores_4444_overlay_is_compared_too(self):
        # ProRes 4444 decodes with 12-bit alpha; its transparent ground must still be found
        from PIL import Image, ImageDraw

        from framx import review
        im = Image.new("RGBA", (200, 200), (0, 0, 0, 0))
        ImageDraw.Draw(im).ellipse((50, 50, 150, 150), fill=(240, 60, 50, 255))
        im.save(self.media_dir / "badge.png")
        clips = {}
        for name, codec in (("badge.mov", ("4444", "yuva444p10le")), ("flat.mov", ("3", "yuv422p10le"))):  # flat: black ground
            clips[name] = self.media_dir / name
            subprocess.run([media.ffmpeg(), "-v", "error", "-y", "-loop", "1", "-framerate", "30", "-i",
                            str(self.media_dir / "badge.png"), "-t", "2", "-c:v", "prores_ks", "-profile:v", codec[0],
                            "-pix_fmt", codec[1], str(clips[name])], check=True)
        footage = self.footage()
        tl = lambda source: {"size": "640x360", "fps": 30, "captions": False,
                             "video": [{"source": str(footage), "in": 0, "out": 2}],
                             "overlays": [{"source": str(source), "box": [0.5, 0.1, 0.45, 0.8], "start": 0.2, "end": 1.8}]}
        out, side = self.root / "clip.mp4", self.root / "side.mp4"
        render.render_timeline(tl(clips["badge.mov"]), out)
        render.render_timeline(tl(clips["flat.mov"]), side)
        out.write_bytes(side.read_bytes() + EMPTY_BOX)
        review.adopt(out, "composited the badge again")
        problems, _ = self.picture_checks(out)
        self.assertEqual([lessons.kind(p["detail"]) for p in problems], ["transparency_lost"])

    def test_a_sequence_changed_after_the_render_is_named_by_its_pattern(self):
        # a numbered sequence has no file of its own: it counts as changed when one of its frames is newer or gone
        from PIL import Image

        from framx import review

        def frames(name, mode):
            seq = {"pattern": str(self.media_dir / name), "start_number": 1, "count": 6, "fps": 12}
            for i in range(1, 7):
                Image.new(mode, (64, 48), (40 * i, 120, 60, 160)[:len(mode)]).save(seq["pattern"] % i)
            return seq

        clip, badge = frames("frame-%04d.png", "RGB"), frames("badge-%02d.png", "RGBA")
        out = self.root / "clip.mp4"
        render.render_timeline({"size": "64x48", "fps": 12, "captions": False, "video": [{"sequence": clip}],
                                "overlays": [{"sequence": badge, "box": [0.5, 0.5, 0.4, 0.4]}]}, out)
        rec = review.record(out)
        changed = lambda: capcheck.changed_since(rec["timeline"], rec["rendered_at"])
        self.assertIsNone(changed())
        for seq, k in ((clip, 3), (badge, 6)):
            path, name = Path(seq["pattern"] % k), Path(seq["pattern"]).name
            data, st = path.read_bytes(), path.stat()
            os.utime(path, (rec["rendered_at"] + 1, rec["rendered_at"] + 1))  # rewritten after the render
            self.assertEqual(changed(), name)
            path.unlink()
            self.assertEqual(changed(), name)
            path.write_bytes(data)
            os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
            self.assertIsNone(changed())

    def test_measurements_say_where(self):
        video = self.footage("bad.mp4", 4, "drawbox=c=black:t=fill:enable='gte(t,1)*lt(t,2)',"
                                           "eq=brightness=0.08:enable='between(t,2.5,3.5)*mod(n,2)'")
        s = capcheck.scan(video, (160, 92), capcheck.np.ones((92, 160), bool))
        self.assertEqual(len(s["times"]), 120)
        self.assertEqual(capcheck.blank_spans(s, None), ["black for 1.0 s at 1.00-2.00 s"])
        # from the frame before the first brightened one to the frame after the last
        self.assertEqual(capcheck.flicker_spans(s), ["2.47-3.57 s (32 changes of 17 levels on average)"])

        from PIL import Image
        logo = self.media_dir / "logo.png"
        im = Image.new("RGB", (200, 100), (255, 255, 255))  # a logo saved on a white ground, without transparency
        im.paste((30, 80, 200), (40, 30, 160, 70))
        im.save(logo)
        out = self.root / "clip.mp4"
        render.render_timeline({"size": "640x360", "fps": 30, "captions": False,
                                "video": [{"source": str(self.footage("bright.mp4", 3, "eq=brightness=0.45:contrast=0.5")),
                                           "in": 0, "out": 3}],
                                "overlays": [{"text": "Summer sale", "start": 0.5, "end": 2.5, "size": 0.1},
                                             {"text": "Last days", "position": [0.5, 0.8], "opacity": 0.5, "start": 0.5,
                                              "end": 2.5, "size": 0.1},
                                             {"image": str(logo), "box": [0.7, 0.05, 0.25, 0.25], "start": 1, "end": 2}]}, out)
        problems, lines = self.picture_checks(out)
        self.assertEqual(problems, [])
        contrast = next(x for x in lines if x.startswith("text contrast"))
        # white letters on a light picture stay readable inside framx's black outline; at half opacity both fade
        self.assertRegex(contrast, r"'Summer sale' \d+\.\d:1 at 0\.50-2\.50 s; ")
        self.assertRegex(contrast, r"'Last days' [12]\.\d:1 at 0\.50-2\.50 s, too low")
        ground = next(x for x in lines if x.startswith("opaque overlay with a flat border"))
        self.assertIn("overlay 3 (logo.png) at 1.00-2.00 s sits on a flat white ground", ground)


class TestSoundStops(IsolatedTestCase):
    """Sound that a cut stops while it is still loud, in a file framx did not render. The sound is PCM, so each stop
    stays as abrupt as the cut made it."""

    def file(self, y: np.ndarray, name: str) -> Path:
        out = self.media_dir / f"{name}.mov"
        subprocess.run([media.ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0x22313f:s=320x180:r=30",
                        "-f", "f32le", "-ar", str(sound.RATE), "-ac", "1", "-i", "-", "-shortest", "-c:v", "libx264",
                        "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "pcm_s16le", str(out)],
                       input=y.astype(np.float32).tobytes(), check=True)
        return out

    @staticmethod
    def tone(*parts) -> np.ndarray:
        """A 1 kHz tone in parts of (seconds, dBFS) or (seconds, dBFS at the start, dBFS at the end), None for digital
        silence. Every 5 ms holds whole cycles, so each 5 ms the check measures has the level asked for."""
        out = []
        for seconds, a, *b in parts:
            n = round(seconds * sound.RATE)
            level = 10 ** (np.linspace(a, b[0] if b else a, n) / 20) if a is not None else np.zeros(n)
            out.append(np.sqrt(2) * level * np.sin(2 * np.pi * 1000 * np.arange(n) / sound.RATE))
        return np.concatenate(out)

    def test_a_cut_on_a_fading_tail_passes_and_one_that_stops_loud_sound_is_flagged(self):
        """A narrated line in a room with a 0.8 s reverb tail, cut once and joined to the next line after 15 ms of
        digital silence, as a render joins two clips. Cut on the room's tail in the pause after "tool.", where the
        sound is still loud enough that 0.4.0 took the stop for a word cut off, the stop is found and passes as a faded
        tail. Cut just after the loudest 5 ms of the line past its first 0.2 s, inside a word, it is flagged. The voice
        is fixed: each voice speaks the line with its own timing and loudness."""
        if "Samantha" not in voice.voices("en"):
            self.skipTest("the Samantha voice is not installed on this Mac")
        lines = voice.narrate("We spent the whole summer building this tool. It reads every caption on the screen.",
                              self.media_dir / "talk.wav", voice="Samantha")["lines"]
        dry = sound.decode(str(self.media_dir / "talk.wav"))[:, 0].astype(np.float64)
        rate, hop = sound.RATE, int(0.005 * sound.RATE)
        rng = np.random.default_rng(1)
        ir = rng.standard_normal(int(0.96 * rate)) * np.exp(-6.9 * np.arange(int(0.96 * rate)) / rate / 0.8)
        y = np.r_[dry, np.zeros(int(0.3 * rate))]
        n = len(y) + len(ir)
        y += 0.6 * np.fft.irfft(np.fft.rfft(dry, n) * np.fft.rfft(ir / np.sqrt(np.sum(ir ** 2)), n), n)[:len(y)]
        y += 1e-3 * rng.standard_normal(len(y))
        y *= 0.5 / np.abs(y).max()
        env = 20 * np.log10(np.sqrt((y[:len(y) // hop * hop].reshape(-1, hop) ** 2).mean(axis=1)) + 1e-9)
        level = np.median(env[env > -45])  # the check's voice level: 0.4.0 flagged abrupt stops within 12 dB of it
        end, after = round(lines[0]["e"] / 0.005), round(lines[1]["s"] / 0.005)
        tail = max(k for k in range(end - 20, after) if env[k - 1] > level - 12)  # the latest such stop in the pause
        loud = 40 + int(np.argmax(env[40:end])) + 1  # the check leaves out the first 0.1 s
        cut = lambda k, name: self.file(np.r_[y[:k * hop], np.zeros(int(0.015 * rate)), y[(after - 20) * hop:]], name)

        tailed = cut(tail, "tail")
        self.assertEqual(capcheck.sound_problems(tailed, None), [])
        stop, = [s for s in capcheck.stops(capcheck.envelope(sound.decode(str(tailed)))) if abs(s[0] - tail * 0.005) <= 0.011]
        self.assertGreaterEqual(stop[1], capcheck.FADED)  # judged: it falls far enough from its peak
        self.assertLessEqual(stop[2], capcheck.RISEN)  # and nothing starts again just before it
        found = capcheck.sound_problems(cut(loud, "loud"), None)
        self.assertEqual(len(found), 1, found)
        self.assertAlmostEqual(found[0]["at"], loud * 0.005, delta=0.011)
        self.assertIn("stops abruptly", found[0]["detail"])
        self.assertIn("while it is still loud", found[0]["detail"])
        self.assertEqual(lessons.kind(found[0]["detail"]), "clipped_word")

    def test_a_loud_stop_soon_after_one_that_passes_is_judged_on_its_own(self):
        """A word fades from -10 to -30 dBFS and is cut at 1.35 s; after 15 ms of digital silence, a 0.15 s piece of the
        next word is cut while still at -14 dBFS. The first stop ends a faded tail and passes. The second, 0.165 s
        later, stops loud sound just after the join's silence and is reported."""
        y = self.tone((0.3, None), (0.7, -21), (0.35, -10, -30), (0.015, None), (0.15, -14), (0.5, None))
        found = capcheck.sound_problems(self.file(y, "pieces"), None)
        self.assertEqual([round(p["at"], 2) for p in found], [1.51], found)
        self.assertIn("still loud, after digital silence in the 0.2 s before", found[0]["detail"])

    def test_a_loud_stop_is_described_past_the_level_that_passes(self):
        """A stop 11.7 dB below its peak fails the 12 dB that passes, and one 6.2 dB above the quietest moment before it
        fails the 6 dB that passes: the message gives 11 and 7, not the 12 and 6 that pass."""
        fell = self.tone((0.3, None), (0.7, -16), (0.1, -10), (0.1, -10, -21.7), (0.2, -21.7), (0.6, None))
        rose = self.tone((0.3, None), (0.7, -16), (0.2, -30), (0.05, -23.8), (0.55, None))
        found = [capcheck.sound_problems(self.file(y, name), None) for y, name in ((fell, "fell"), (rose, "rose"))]
        self.assertEqual([len(f) for f in found], [1, 1], found)
        self.assertIn("still loud, 11 dB below its peak in the half second before", found[0][0]["detail"])
        self.assertIn("still loud, 7 dB above a quieter moment in the 0.2 s before", found[1][0]["detail"])


if __name__ == "__main__":
    unittest.main()
