"""Subtitle files, and tracks a viewer switches on, through the chat, the app and later cuts."""
import re
import subprocess
from pathlib import Path
from unittest import mock

from framx import export, headless, media, render, review, smart_copy, subtitle_tracks, timeline, versions
from tests.helpers import IsolatedTestCase, SessionTestCase, make_index, make_recording, make_video


def packets(movie, stream):
    """The encoded packets of the picture or sound, with their times."""
    return media.capture([media.ffmpeg(), "-v", "error", "-i", str(movie), "-map", f"0:{stream}:0", "-c", "copy", "-f", "framehash", "-"],
                         check=True, text=True).stdout


def track(movie, k=0):
    """A subtitle track as ffmpeg reads it from the file."""
    raw = media.capture([media.ffmpeg(), "-v", "error", "-i", str(movie), "-map", f"0:s:{k}", "-f", "srt", "-"], check=True, text=True).stdout
    seconds = lambda clock: round(sum(float(part) * 60 ** k for k, part in enumerate(clock.replace(",", ".").split(":")[::-1])), 3)
    cues = re.findall(r"^\d+\n(\S+) --> (\S+)\n(.*?)\n\n", raw + "\n", re.M | re.S)
    return [(seconds(start), seconds(end), text.replace(subtitle_tracks.JOINER, "")) for start, end, text in cues]


def streams(movie):
    said = media.capture([media.ffmpeg(), "-hide_banner", "-i", str(movie)], text=True).stderr
    return re.findall(r"Stream #0:\d+\S*?\((\w+)\): Subtitle:.*?(\(default\))?$", said, re.M)


def script(*lines):
    """An .ass script. Each line is (start, end, style, text) in seconds."""
    return ("[Script Info]\nPlayResX: 640\nPlayResY: 360\n\n[V4+ Styles]\nFormat: Name, Fontname, Fontsize, Bold, Italic\n"
            "Style: Default,Arial,20,0,0\nStyle: Thought,Arial,20,0,-1\n\n"
            "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
            + "".join(f"Dialogue: 0,0:00:{a:05.2f},0:00:{b:05.2f},{style},,0,0,0,,{text}\n" for a, b, style, text in lines))


class TestReading(IsolatedTestCase):
    def read(self, name, content):
        path = self.root / name
        path.write_bytes(content if isinstance(content, bytes) else content.encode())
        return subtitle_tracks.read(path)

    def test_common_files(self):
        rows = [[1, 2.5, "Hello"], [3, 4, "two\nrows <i>here</i>"]]
        srt = "\ufeff1\r\n00:00:01,000 --> 00:00:02,500\r\n<font color=\"#fff\">Hello</font>\r\n\r\n2\r\n00:00:03,000 --> 00:00:04,000\r\n{\\an8}two\r\nrows <i>here</i>\r\n"
        self.assertEqual(self.read("a.srt", srt), rows)
        self.assertEqual(self.read("wide.srt", srt[1:].encode("utf-16")), rows)
        self.assertEqual(self.read("a.vtt", "WEBVTT\n\nNOTE by hand\n\nintro\n00:01.000 --> 00:02.500 align:start\n<v Ann>Hello\n\n"
                                            "00:03.000 --> 00:04.000\ntwo\nrows <i>here</i>\n"), rows)
        # The next cue's number, where blank rows are missing, is not text. A number that is the text stays.
        self.assertEqual(self.read("tight.srt", "1\n00:00:01,000 --> 00:00:02,000\nOne\n2\n00:00:03,000 --> 00:00:04,000\n1984\n"),
                         [[1, 2, "One"], [3, 4, "1984"]])
        self.assertEqual(self.read("a.vtt", "WEBVTT\n\n00:01.000 --> 00:02.500\n<i.loud>Hello</i>\n"), [[1, 2.5, "<i>Hello</i>"]])

    def test_scripts_with_layers_drawings_and_styles(self):
        self.assertEqual(self.read("wide.ass", script((1, 2.5, "Default", "Hello")).encode("utf-16")), [[1, 2.5, "Hello"]])
        self.assertEqual(self.read("a.ass", script(
            (1, 2.5, "Default", r"{\b1}Hello{\b0}, you"), (3, 4, "Default", r"{\blur6}Glow"), (3, 4, "Default", "Glow"),
            (3, 4, "Default", r"{\p1}m 0 0 l 100 0 100 20 0 20{\p0}"), (5, 6, "Thought", r"Why\hme?{\i0} Me!{\r}\NOh"),
            (7, 7.04, "Default", r"{\pos(10,10)}Exit"), (7.04, 7.08, "Default", r"{\pos(12,10)}Exit"), (8, 9, "Default", "Exit"))),
            [[1, 2.5, "<b>Hello</b>, you"], [3, 4, "Glow"], [5, 6, "<i>Why me?</i> Me!\n<i>Oh</i>"], [7, 7.08, "Exit"], [8, 9, "Exit"]])

    def test_a_file_that_cannot_be_read_says_what_to_do(self):
        for name, content, message in (("latin.srt", "1\n00:00:01,000 --> 00:00:02,000\nCaf\xe9\n".encode("latin-1"), "Save it as UTF-8"),
                                       ("notes.srt", "no times here", "No timed lines"), ("empty.srt", "", "No timed lines")):
            with self.subTest(name), self.assertRaisesRegex(ValueError, message):
                self.read(name, content)
        with self.assertRaisesRegex(ValueError, "Give the full path"):
            subtitle_tracks.read("talk.srt")

    def test_languages(self):
        self.assertEqual([subtitle_tracks.code(tag) for tag in ("en", "jpn", "zh-Hans", "pt_BR", "fil")], ["eng", "jpn", "zho", "por", "fil"])
        for wrong in ("english", "", None, "xx", "en-../a"):
            with self.subTest(wrong), self.assertRaisesRegex(ValueError, "a language such as"):
                subtitle_tracks.code(wrong)


class TestPlacement(IsolatedTestCase):
    """Lines in cuts worked out by hand. Nothing is rendered."""

    def placed(self, before, after, lines):
        old, new = (self.normal(cut) for cut in (before, after))
        request = subtitle_tracks.anchored({"subtitle_tracks": [{"language": "en", "lines": lines}]}, old)
        return [tuple(line) for line in subtitle_tracks.placed(request["subtitle_tracks"], new)[0]["lines"]]

    def normal(self, cut):
        cut = {"video": cut} if isinstance(cut, list) else cut
        return timeline.normalize({"size": "320x180", "fps": 30, "captions": False, **cut})

    def setUp(self):
        super().setUp()
        a, b = self.media_dir / "a.mp4", self.media_dir / "b.mp4"
        make_recording(a)
        make_video(b, 12, "320x180")
        self.shot = lambda start, end, file=a, **more: {"source": str(file), "in": start, "out": end, **more}
        self.b = b

    def test_lines_go_with_their_shots(self):
        shot, whole = self.shot, [self.shot(0, 20)]
        lines = [[1, 2, "one"], [4, 6, "four"], [9, 10, "nine"], [15, 16, "late"]]
        self.assertEqual(self.placed(whole, whole, lines), [tuple(line) for line in lines])
        self.assertEqual(self.placed(whole, [shot(4, 6), shot(9, 10)], lines), [(0, 2, "four"), (2, 3, "nine")])
        # A cut inside a line shortens it. What is left of the first line, 0.2 s, is too short to read.
        self.assertEqual(self.placed(whole, [shot(1.8, 4.5), shot(5, 12)], lines), [(2.2, 3.7, "four"), (6.7, 7.7, "nine")])
        self.assertEqual(self.placed(whole, [shot(8, 12), shot(3, 7)], lines), [(1, 2, "nine"), (5, 7, "four")])
        self.assertEqual(self.placed(whole, [shot(0, 20, speed=2)], lines),
                         [(.5, 1, "one"), (2, 3, "four"), (4.5, 5, "nine"), (7.5, 8, "late")])
        # Both plays of a repeated shot say it.
        self.assertEqual(self.placed(whole, [shot(9, 10), shot(0, 3), shot(9, 10)], lines),
                         [(0, 1, "nine"), (2, 3, "one"), (4, 5, "nine")])

    def test_lines_follow_the_narration_rather_than_the_pictures(self):
        voice = {"source": str(self.b), "role": "voice", "start": 2, "in": 0, "end": 8}
        pictures = [self.shot(0, 5, mute=True), self.shot(10, 15, mute=True)]
        lines = [[2.5, 4, "said over the first shot"], [6, 7.5, "said over the second"]]
        self.assertEqual(self.placed({"video": pictures, "audio": [voice]}, {"video": pictures[::-1], "audio": [voice]}, lines),
                         [tuple(line) for line in lines])
        moved = {**voice, "start": 1, "end": 7}
        self.assertEqual(self.placed({"video": pictures, "audio": [voice]}, {"video": pictures, "audio": [moved]}, lines),
                         [(1.5, 3, "said over the first shot"), (5, 6.5, "said over the second")])

    def test_a_muted_shot_keeps_its_lines_unless_its_sound_plays_elsewhere(self):
        first, second = self.shot(0, 5), self.shot(8, 12)
        lines = [[1, 2, "one"], [6, 7, "nine"]]
        self.assertEqual(self.placed([first, second], [{**first, "mute": True}, second], lines), [tuple(line) for line in lines])
        voice = {"source": first["source"], "role": "voice", "start": 5, "in": 0, "end": 9}
        moved = {"video": [{**first, "mute": True}, {**second, "mute": True}], "audio": [voice]}
        self.assertEqual(self.placed([first, second], moved, lines), [(6, 7, "one"), (6, 7, "nine")])

    def test_a_line_that_runs_on_over_a_card_keeps_its_time_there(self):
        card = {"title": ["The end"], "duration": 3}
        lines = [[3, 6, "over the card"], [6.2, 7, "on the card"]]
        self.assertEqual(self.placed([self.shot(0, 5), card], [self.shot(2, 5), card], lines), [(1, 4, "over the card"), (4.2, 5, "on the card")])


class TestTracks(SessionTestCase):
    def setUp(self):
        super().setUp()
        self.raw = self.media_dir / "talk.mp4"
        make_recording(self.raw)
        self.en = self.srt("English.srt", [(k, k + .9, f"Line {k}") for k in range(20)])
        self.ja = self.srt("Japanese.srt", [(k + .1, k + 1.8, f"{k}行目") for k in range(0, 20, 2)])
        self.both = [{"source": self.en, "language": "en"}, {"source": self.ja, "language": "ja", "title": "日本語"}]

    def srt(self, name, rows):
        path = self.root / name
        clock = lambda t: f"00:{int(t // 60):02d}:{int(t % 60):02d},{round(t % 1 * 1000):03d}"
        path.write_text("".join(f"{k}\n{clock(a)} --> {clock(b)}\n{text}\n\n" for k, (a, b, text) in enumerate(rows, 1)))
        return str(path)

    def said(self, movie, k=0):
        return [text for *_, text in track(movie, k)]

    def test_two_languages_beside_the_original_picture_and_sound(self):
        planned, _ = self.edit("planned.mp4", video=str(self.raw), subtitle_tracks=self.both, dry_run=True)
        self.assertFalse((self.root / "planned.mp4").exists())
        self.assertEqual([row["lines"] for row in planned["subtitle_tracks"]], [20, 10])
        result, text = self.edit("both.mp4", video=str(self.raw), subtitle_tracks=self.both)
        movie = result["output"]
        self.assertEqual(track(movie)[7], (7, 7.9, "Line 7"))
        self.assertEqual(track(movie, 1)[1], (2.1, 3.8, "2行目"))
        for stream in "va":
            self.assertEqual(packets(movie, stream), packets(self.raw, stream))
        self.assertEqual(streams(movie), [("eng", ""), ("jpn", "")])  # off until the viewer picks one
        self.assertIn("en 20 lines 0–19.9 s; ja 10 lines 0.1–19.8 s", text)

        # One more language and a new wording for another. Nothing is encoded again.
        self.srt("Japanese.srt", [(1, 3, "新しい訳")])
        more, text = self.edit("more.mp4", video=movie, subtitle_tracks=[
            {"source": self.ja, "language": "ja", "default": True}, {"language": "de", "lines": [{"start": 0, "end": 2, "text": "Hallo"}]}])
        self.assertEqual(more["reused"], "streams")
        self.assertEqual(streams(more["output"]), [("eng", ""), ("jpn", "(default)"), ("deu", "")])
        self.assertEqual([self.said(more["output"], k) for k in (1, 2)], [["新しい訳"], ["Hallo"]])
        self.assertIn('/subtitle_tracks/2 none → "de, 1 line"', text)
        for stream in "va":
            self.assertEqual(packets(more["output"], stream), packets(self.raw, stream))
        none, _ = self.edit("none.mp4", video=more["output"], subtitle_tracks=[])
        self.assertEqual(streams(none["output"]), [])
        self.assertNotIn("subtitle_tracks", none)

    def test_lines_follow_an_edit_through_the_chat_and_the_app(self):
        first, _ = self.edit("first.mp4", video=str(self.raw), subtitle_tracks=self.both[:1])
        cut, text = self.edit("cut.mp4", video=first["output"], cuts=[[2, 5.5], [10, 15]])
        numbers = lambda movie: [int(text.split()[1]) for text in self.said(movie)]
        self.assertEqual(numbers(cut["output"]), [2, 3, 4, 5, 10, 11, 12, 13, 14])
        self.assertEqual(track(cut["output"])[4][:2], (3.5, 4.4))
        self.assertIn("11 of 20 en subtitle lines are outside this cut.", text)

        # A person trims a shot in Studio. The line that left comes back when the save is undone.
        page = self.page(cut["output"])
        self.assertEqual(page["subtitle_tracks"], [{"language": "en", "lines": 9, "start": 0, "end": 8.4}])
        self.studio(cut["output"], clips=[{"i": 0, "in": 3, "out": 5.5}, {"i": 1}])
        self.assertEqual(numbers(cut["output"]), [3, 4, 5, 10, 11, 12, 13, 14])
        now = self.page(cut["output"])
        self.page(cut["output"], "/revert", {"version": now["version"], "id": now["history"][0]["id"]})
        self.assertEqual(numbers(cut["output"]), [2, 3, 4, 5, 10, 11, 12, 13, 14])

        # The agent reads how many lines a track has, sends the shots back in another order and lengthens one.
        saved = self.agent("prepare_edit", video=cut["output"])[0]
        self.assertEqual(saved["timeline"]["subtitle_tracks"], [{"language": "en", "lines": 20}])
        a, b = saved["timeline"]["video"]
        again, _ = self.edit("again.mp4", base=cut["output"], version=saved["version"],
                             timeline={**saved["timeline"], "video": [{**b, "out": 16}, a]})
        self.assertEqual(numbers(again["output"]), [10, 11, 12, 13, 14, 15, 2, 3, 4, 5])

        fixed, text = self.edit("fixed.mp4", video=again["output"], replace_text=["Line 12", "Line 12, corrected"])
        self.assertIn("Line 12, corrected", self.said(fixed["output"]))
        self.assertIn('/subtitle_tracks/0 "en, 10 lines" → "1 other line"', text)
        self.assertEqual(fixed["reused"], "streams")

    def test_a_movie_keeps_the_tracks_it_came_with(self):
        other = self.media_dir / "other.mp4"
        subprocess.run([media.ffmpeg(), "-v", "error", "-i", str(self.raw), "-i", self.en, "-i", self.ja, "-map", "0", "-map", "1", "-map", "2",
                        "-c", "copy", "-c:s", "mov_text", "-metadata:s:s:0", "language=eng", "-metadata:s:s:1", "language=jpn",
                        "-metadata:s:s:1", "handler_name=日本語", str(other)], check=True)
        cut, _ = self.edit("cut.mp4", video=str(other), cuts=[[5, 12]])
        self.assertEqual(self.said(cut["output"]), [f"Line {k}" for k in range(5, 12)])
        self.assertEqual(cut["subtitle_tracks"], [{"language": "eng", "default": True, "lines": 7, "start": 0, "end": 6.9},
                                                  {"language": "jpn", "title": "日本語", "lines": 4, "start": 0, "end": 6.8}])
        # "ja" is the same language as the file's jpn.
        swapped, _ = self.edit("swapped.mp4", video=cut["output"], subtitle_tracks=[{"source": self.ja, "language": "ja"}])
        self.assertEqual([row["language"] for row in swapped["subtitle_tracks"]], ["eng", "ja"])
        # So do two movies in one timeline, each with the lines of its own shots. An empty list leaves them out.
        both = {"video": [{"source": str(self.raw), "out": 2}, {"source": str(other), "in": 5, "out": 7}, {"source": cut["output"], "in": 1, "out": 3}]}
        joined, _ = self.edit("joined.mp4", timeline=both)
        self.assertEqual([(round(start), text) for start, _, text in track(joined["output"])],
                         [(2, "Line 5"), (3, "Line 6"), (4, "Line 6"), (5, "Line 7")])
        self.assertEqual([row["lines"] for row in joined["subtitle_tracks"]], [4, 3])
        self.assertEqual(streams(self.edit("plain.mp4", timeline=both, subtitle_tracks=[])[0]["output"]), [])
        shapes = versions.deliver_versions(other, self.root / "shapes", ["1:1"])
        self.assertEqual([len(track(shapes["versions"][0]["output"], k)) for k in (0, 1)], [20, 10])

    def test_subtitles_from_a_file_are_drawn_where_the_cut_plays_them(self):
        result, _ = self.edit("burned.mp4", video=str(self.raw), cuts=[[4, 7]], subtitles=self.en)
        self.assertEqual([tuple(line) for line in review.record(result["output"])["timeline"]["subtitles"]],
                         [(0, .9, "Line 4"), (1, 1.9, "Line 5"), (2, 2.9, "Line 6")])
        self.assertEqual(streams(result["output"]), [])

    def test_speech_becomes_a_track_without_drawing_it(self):
        make_index(self.raw, [{"w": w, "s": s, "e": s + .4, "on": s, "off": s + .4, "end": w.endswith(".")}
                              for w, s in (("Every", 1), ("cut", 1.5), ("counts.", 2), ("Go", 6), ("on.", 6.5))])
        result, _ = self.edit("said.mp4", video=str(self.raw), subtitle_tracks=[{"source": "speech", "language": "en"}])
        self.assertEqual(self.said(result["output"]), ["Every cut counts.", "Go on."])
        self.assertEqual(packets(result["output"], "v"), packets(self.raw, "v"))
        cut, _ = self.edit("later.mp4", video=result["output"], cuts=[[5, 9]])
        self.assertEqual(self.said(cut["output"]), ["Go on."])

    def test_signs_and_overlapping_lines_survive(self):
        lines = [(0, 2, "a < b & c > d"), (2, 3, "C:\\new\\hall <keep> it"), (4, 7, "Ann: wait"), (5, 6, "<i>Ben:</i> no"), (8, 9, "100% {sure}")]
        result, _ = self.edit("signs.mp4", video=str(self.raw), subtitle_tracks=[{"source": self.srt("odd.srt", lines), "language": "en"}])
        self.assertEqual(track(result["output"]), [
            (0, 2, "a < b & c > d"), (2, 3, "C:\\new\\hall <keep> it"), (4, 5, "Ann: wait"), (5, 6, "Ann: wait\n<i>Ben:</i> no"),
            (6, 7, "Ann: wait"), (8, 9, "100% {sure}")])

    def test_nested_and_unclosed_styles_survive(self):
        lines = [(0, 1, "<b>Hello <i>there</i></b>"), (2, 3, "<u><i>all</i></u> of <I>it"), (4, 5, "<i>Two\nrows</i>"), (6, 7, "a\u2060b")]
        shown = [(0, 1, "<b>Hello </b><b><i>there</i></b>"), (2, 3, "<i><u>all</u></i> of <i>it</i>"), (4, 5, "<i>Two</i>\n<i>rows</i>"), (6, 7, "ab")]
        result, _ = self.edit("styles.mp4", video=str(self.raw), subtitle_tracks=[{"source": self.srt("nested.srt", lines), "language": "en"}])
        self.assertEqual(track(result["output"]), shown)
        # A plain cut of a recording that came with an .ass track.
        ass, other = self.root / "layers.ass", self.media_dir / "other.mkv"
        ass.write_text(script((1, 2, "Default", r"{\blur6}Glow"), (1, 2, "Default", "Glow"), (3, 4, "Default", r"{\p1}m 0 0 l 100 0 100 20{\p0}"),
                              (5, 6, "Thought", r"Why {\b1}me?")))
        subprocess.run([media.ffmpeg(), "-v", "error", "-i", str(self.raw), "-i", str(ass), "-map", "0", "-map", "1", "-c", "copy", str(other)], check=True)
        cut, _ = self.edit("cut.mp4", video=str(other), cuts=[[1, 8]])
        self.assertEqual(track(cut["output"]), [(0, 1, "Glow"), (4, 5, "<i>Why </i><b><i>me?</i></b>")])

    def test_a_movie_stays_until_its_next_version_has_its_tracks(self):
        movie = self.root / "same.mp4"
        cut = lambda end: {"video": [{"source": str(self.raw), "in": 0, "out": end}], "captions": False, "subtitle_tracks": self.both}
        render.render_timeline(cut(3), movie)
        before, files = movie.read_bytes(), sorted(self.root.iterdir())
        with mock.patch.object(subtitle_tracks, "_switch", side_effect=RuntimeError("disk full")), self.assertRaisesRegex(RuntimeError, "disk full"):
            render.render_timeline(cut(5), movie)
        self.assertEqual((movie.read_bytes(), sorted(self.root.iterdir())), (before, files))
        self.assertEqual(review.record(movie)["timeline"]["frames"], 90)

    def test_the_size_limit_leaves_room_for_the_tracks(self):
        result, _ = self.edit("small.mp4", video=str(self.raw), subtitle_tracks=self.both, max_bytes=400_000)
        self.assertLessEqual(Path(result["output"]).stat().st_size, 400_000)
        self.assertEqual(len(track(result["output"], 1)), 10)

    def test_a_project_export_brings_each_track_as_a_file(self):
        result, _ = self.edit("both.mp4", video=str(self.raw), cuts=[[4, 7]], subtitle_tracks=self.both)
        project = export.export(result["output"])
        self.assertEqual([Path(path).name for path in project["subtitle_tracks"]], ["both.en.srt", "both.ja.srt"])
        self.assertEqual(subtitle_tracks.read(project["subtitle_tracks"][0]), [[0, .9, "Line 4"], [1, 1.9, "Line 5"], [2, 2.9, "Line 6"]])
        self.assertIn("both.en.srt, both.ja.srt", "\n".join(project["notes"]))

    def test_mistakes_stop_before_any_work(self):
        out = self.root / "wrong.mp4"
        for wrong, message in (({"subtitle_tracks": [{"source": self.en}]}, "a language such as"),
                               ({"subtitle_tracks": [{"source": "/nowhere.srt", "language": "en"}]}, "No subtitle file"),
                               ({"subtitle_tracks": {"source": self.en, "language": "en"}}, "Give subtitle_tracks as a list"),
                               ({"subtitle_tracks": [{"language": "en", "lines": 20}]}, "give source"),
                               ({"subtitles": "/nowhere.srt"}, "No subtitle file")):
            with self.subTest(wrong), self.assertRaisesRegex(ValueError, message):
                headless.edit_video(out, video=str(self.raw), **wrong)
        self.assertFalse(out.exists())
        same = self.srt("same.srt", [(0, 1, "Again"), (2, 3, "Again")])
        result, _ = self.edit("twice.mp4", video=str(self.raw), subtitle_tracks=[{"source": same, "language": "en"}])
        with self.assertRaisesRegex(ValueError, "/subtitle_tracks/0/lines/0/2, /subtitle_tracks/0/lines/1/2"):
            headless.edit_video(out, video=result["output"], replace_text=["Again", "Once more"])


class TestLongRecordings(IsolatedTestCase):
    def test_the_picture_of_a_long_recording_can_stay_as_it_is(self):
        raw = self.media_dir / "long.mp4"
        subprocess.run([media.ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=64x64:r=5:d=605", "-f", "lavfi", "-i", "sine=300:d=605",
                        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(raw)], check=True)
        n = timeline.normalize({"video": [{"source": str(raw)}], "captions": False, "loudness": -16})
        self.assertEqual(smart_copy.original_picture(n, None)[0], raw.resolve())
