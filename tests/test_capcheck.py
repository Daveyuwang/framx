"""Tests for the caption check: where it reads, two-line captions, other text on screen, captions it cannot read and
captions the agent drew itself."""
import json
import subprocess
import unittest
from unittest.mock import patch

from framx import capcheck, captioning, checks, lessons, media, ocr, render, voice
from framx.capcheck import caption_findings, find, unread, verdict
from framx.index import dictionary, name_targets
from framx.ocr import FPS, band_top, ocr_events, ocr_lines, tokens
from tests.helpers import IsolatedTestCase, make_index, make_video, rework, sample_words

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
            "cloud_seconds": 0.0, "band": ocr.BAND, "unread": [], "unheard": None, "subtitles": False, **r}


class TestCaptionCheck(IsolatedTestCase):
    def test_music_has_no_words_to_compare(self):
        words = [{"word": " Thank", "start": 0, "end": .5, "probability": .1}, {"word": " you.", "start": .5, "end": 1, "probability": .99}]
        with patch.object(capcheck.index, "asr_lock", return_value=self.root / "asr.lock"), \
                patch.object(capcheck.index, "asr_model", return_value="stand-in"), \
                patch("mlx_whisper.transcribe", return_value={"segments": [{"text": " Thank you.", "words": words}]}):
            self.assertEqual(capcheck.asr_words(None, lambda *a: None), [])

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
            self.assertTrue(ocr.variant(tokens(shown), tokens(heard)))
            self.assertTrue(ocr.variant(tokens(heard), tokens(shown)))
        for shown, heard in (("七", "8"), ("十一", "10"), ("一", "十一"), ("十二", "二十"), ("三十", "三")):
            self.assertFalse(ocr.variant(tokens(shown), tokens(heard)))

    def test_money_is_one_amount_even_when_whisper_splits_the_thousands(self):
        def check(text, speech):
            event = {"text": text, "t0": 0, "t1": 1.8}
            return find([event], spoken(speech, 0), [])

        for money in ("$92K", "$92,000", "$92000"):
            for amount in ("92 ,000", "92 000", "92,000", "92000"):
                result = check(f"The pot hits {money}", f"The pot hits {amount} at 65")
                self.assertEqual((result["captions"], result["text"]), (1, []), (money, amount))
        # A chart's price alone is not enough to identify it as the spoken line.
        self.assertEqual(check("$96,000 each", "Same 96 ,000 paid in at")["captions"], 0)
        for bad in ("$91K", "$92,001", "$92", "$920K"):
            result = check(f"The pot hits {bad} today", "The pot hits 92 ,000 today")
            self.assertEqual(len(result["text"]), 1, bad)
            for second in ("92000", "92 000", "92,000"):
                self.assertEqual(verdict(result["text"][0], f"The pot hits {second} today", None), "caption wrong", bad)
        shifted = {"text": "The pot hits $92K today", "shown": "$92K today", "said": "93 000 tomorrow"}
        self.assertEqual(verdict(shifted, "The pot hits 92 000 tomorrow", None), "caption wrong")
        self.assertEqual(verdict(shifted, "The pot hits 92 000 today", None), "caption ok")
        self.assertEqual([i["shown"] for i in check(shifted["text"], "The pot hits 92 ,000 tomorrow")["text"]], ["today"])
        self.assertTrue(check("We shoot in 4K resolution", "We shoot in 4000 resolution")["text"])

    def test_a_price_split_across_two_words_does_not_cross_a_pause(self):
        cues = [[0, .9, "It costs $92K"], [.9, 1.3, "now"]]
        heard = spoken("It costs 92 ,000 now", 0)
        self.assertEqual(capcheck.written_timing(cues, heard)["count"], 2)
        self.assertIsNone(capcheck.written_timing(cues, heard[:3] + spoken(",000 now", 2)))
        self.assertIsNone(capcheck.written_timing(cues, spoken("It costs 92 ,001 now", 0)))

    def test_numbered_labels_in_a_row_are_not_speech_captions(self):
        frames = on_screen(("1 So I want", 0, 1, [.03, .30, .10, .03]),
                           ("2 They are not", 0, 1, [.16, .30, .12, .03]),
                           ("3 And", 0, 1, [.32, .30, .02, .03]),
                           ("4 tickets left", 0, 1, [.3, .08, .4, .09]))
        events = ocr_events(capcheck.without_text_on_screen(frames, None))
        self.assertEqual([e["text"] for e in events], ["4 tickets left"])
        r = find(events, spoken("three tickets left", 0), [])
        self.assertEqual([(e["shown"], e["said"]) for e in r["text"]], [("4", "3")])
        # With no numbered neighbours, the short line may itself be a caption.
        alone = [[row[2]] for row in frames if row]
        self.assertEqual(capcheck.without_text_on_screen(alone, None), alone)

    def test_picture_index_does_not_dictate_spoken_language(self):
        video = make_video(self.media_dir / "language.mp4")
        idx = make_index(video, [])
        (idx.dir / "meta.json").write_text(json.dumps({**idx.meta, "speech": False, "language": "en"}))
        with patch.object(capcheck.index, "detect_language", return_value="zh") as detect, \
                patch.object(ocr, "ocr_lines", return_value=[]) as read, \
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
        with patch.object(ocr, "recognize", recognize):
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
                    patch.object(ocr, "recognize", lambda paths, *args: [[shown] if p.stem == clear else [] for p in paths]), \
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
        self.assertFalse(read(ocr.BAND) & said)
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
                    "caption_style": {"font": "Hiragino Sans GB"},  # GitHub's macOS runner image has no PingFang SC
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
                issues = [p for p in result["findings"] if lessons.kind(p["detail"]) == "caption_words"]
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

    def test_a_reader_that_fails_says_why(self):
        bad_helper = self.root / "fail-ocr"
        bad_helper.write_text("#!/bin/sh\necho 'Vision framework boom' >&2\nexit 2\n")
        bad_helper.chmod(0o755)
        src = make_video(self.media_dir / "tiny.mp4", duration=0.6)
        with patch("framx.ocr.ocr_tool", return_value=str(bad_helper)):
            with self.assertRaisesRegex(RuntimeError, "Apple Vision OCR helper failed.*Vision framework boom"):
                ocr.ocr_lines(src)


if __name__ == "__main__":
    unittest.main()
