"""Tests for the caption check: where it reads, two-line captions, captions it cannot read, and framing hints."""
import json
import subprocess
import unittest

from vidx import capcheck, checks, lessons, media, render
from vidx.capcheck import (FPS, band_top, caption_findings, cut_findings, find, ocr_events, ocr_lines, tokens,
                            unread, verdict)
from vidx.index import dictionary, name_targets
from tests.helpers import IsolatedTestCase, make_index, make_video, sample_words

line = lambda text, y: {"text": text, "conf": 0.9, "y": y}
spoken = lambda text, start, step=0.3: [{"w": w, "s": start + k * step, "e": start + k * step + 0.25, "p": 0.9}
                                        for k, w in enumerate(text.split())]


def checked(**r) -> dict:
    """What capcheck.run returns for a check that found nothing, with `r` in place."""
    return {"captions": 0, "words": 0, "cuts": [], "text": [], "carryover": [], "lag": None, "lags": 0, "clipped": [],
            "cloud_seconds": 0.0, "band": capcheck.BAND, "unread": [], "unheard": None, **r}


class TestCaptionCheck(IsolatedTestCase):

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
                        "-vf", f"subtitles=filename=cap.ass:fontsdir={render.FONTS}", "-c:v", "libx264", "-preset", "ultrafast",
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

    def test_framing_hint_offers_follow_first_and_a_blurred_fill_last(self):
        hits = [(1.0, "left"), (1.5, "left"), (2.0, "left"), (2.5, None)]
        fixed, = cut_findings(2, hits, 3.0, follows=False)
        detail = fixed["detail"]
        self.assertTrue(detail.startswith("video clip 2: the subject is cut by the frame's left edge at 1.0-2.5 s"))
        self.assertLess(detail.index('"focus": "follow"'), detail.index("split it where the subject moves"))
        self.assertLess(detail.index("split it"), detail.index('"fit": "blur"'))
        self.assertEqual(lessons.kind(detail), "subject_cut")
        following, = cut_findings(2, hits, 3.0, follows=True)
        self.assertNotIn('"focus": "follow"', following["detail"])
        self.assertLess(following["detail"].index("split it where the subject moves"), following["detail"].index('"fit": "blur"'))
        self.assertEqual(cut_findings(1, [(1.0, "right"), (1.5, None)], 2.0, follows=False), [])  # half a second is brief

    def test_framing_checks_the_rows_a_wider_crop_keeps_and_quick_cuts(self):
        # the rows of a 4:3 picture a 16:9 crop keeps, as graph crops and zooms it
        clip = lambda focus, zoom=None: {"focus": focus, "zoom": zoom, "frames": 30}
        rows = lambda c, k=0: tuple(round(v, 3) for v in render.crop_rows(c, (1280, 720), (960, 720), k))
        self.assertEqual(rows(clip([0.5, 0.5])), (0.125, 0.875))
        self.assertEqual(rows(clip("follow")), (0.125, 0.875))  # following moves the window only from side to side
        self.assertEqual(rows(clip([0.5, 1.0])), (0.25, 1.0))
        self.assertEqual(rows(clip([0.5, 1.0], [1.4, 1.4])), (0.464, 1.0))
        self.assertEqual(rows(clip([0.5, 0.0], [1.0, 2.0]), 29), (0.0, 0.375))  # the zoom's last frame
        top, = cut_findings(3, [(4.0, "top"), (4.5, "top"), (5.0, None)], 6.0, follows=True)
        self.assertEqual(top["title"], "Subject is cut off at the top")
        self.assertIn('"focus" [x, y] with y toward the top', top["detail"])
        self.assertNotIn('"follow"', top["detail"])  # following moves the window only from side to side
        self.assertEqual(lessons.kind(top["detail"]), "subject_cut")
        # a one-second clip looked at four times: two looks in a row are half the clip
        quick = [(10.0, "left"), (10.25, "left"), (10.5, None), (10.75, None)]
        self.assertEqual(len(cut_findings(1, quick, 11.0, follows=False, least=0.5)), 1)
        self.assertEqual(cut_findings(1, quick[1:], 11.0, follows=False, least=0.5), [])  # one look is not enough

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


if __name__ == "__main__":
    unittest.main()
