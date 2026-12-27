"""Cut a finished movie that has music, narration, cards and moves. The result is still an edit, not a flat file."""
from collections import defaultdict
import subprocess

import numpy as np

from framx import captioning, headless, media, recut, review, sound, timeline
from tests.helpers import SessionTestCase, make_index, make_music, make_recording, make_video, sample_words


def pictures(movie):
    out = subprocess.run([media.ffmpeg(), "-v", "error", "-i", str(movie), "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(out, np.uint8).reshape(-1, 180, 320).astype(np.int16)


class TestRecutTracks(SessionTestCase):
    def setUp(self):
        super().setUp()
        self.talk = str(make_recording(self.media_dir / "talk.mp4"))
        self.photo, self.song = (str(self.media_dir / name) for name in ("photo.png", "song.wav"))
        for args in (["-f", "lavfi", "-i", "testsrc2=s=640x360:d=0.04,boxblur=4", "-frames:v", "1", self.photo],
                     ["-f", "lavfi", "-i", "aevalsrc='0.4*sin(2*PI*(3000+50*t)*t)':s=48000:d=40", self.song]):  # 3 kHz, rising 100 Hz a second
            subprocess.run([media.ffmpeg(), "-v", "error", *args], check=True)
        self.movie = self.root / "v1.mp4"

    def finished(self, **changes):
        self.edit(self.movie, check="media", timeline={"size": "320x180", "fps": 30, "captions": False, **changes})
        return review.record(self.movie)

    def song_at(self, movie, t):
        """Which second of the song plays at t."""
        x = sound.decode(movie, t - .1, .2)[:, 0]
        found = np.fft.rfftfreq(len(x), 1 / sound.RATE)[np.argmax(np.abs(np.fft.rfft(x * np.hanning(len(x)))) *
                                                                  (np.fft.rfftfreq(len(x), 1 / sound.RATE) > 2500))]
        return (found - 3000) / 100

    def test_a_cut_takes_the_words_out_of_the_picture_the_srt_and_the_saved_edit(self):
        make_index(self.media_dir / "talk.mp4", sample_words())
        line = {"start": 0, "end": 3, "text": "Hello world.\nBuild fast."}
        old = self.finished(video=[{"source": self.talk, "in": 0, "out": 3}], subtitles=[line])
        # The same gap by two routes, including a revision pinned to the first version.
        by_time = self.edit("Gap.mp4", video=str(self.movie), remove=[[.64, 2.04]], sidecars="srt", check="media")[0]
        by_version = self.edit("Kept.mp4", base=str(self.movie), version=str(old["mtime"]),
                               cuts=[[0, .64], [2.04, 3]], sidecars="srt", check="media")[0]
        for new in (by_time, by_version):
            path = self.root / new["output"]
            self.assertEqual(review.record(path)["request"]["subtitles"][0]["text"], "Hello\nfast.")
            self.assertEqual(path.with_suffix(".srt").read_text().strip().splitlines()[2:], ["Hello", "fast."])
            self.assertEqual(self.page(str(path))["subtitles"][0]["text"], "Hello\nfast.")
        self.assertEqual(review.record(self.movie)["request"]["subtitles"], [line])
        self.assertEqual(recut.apply(old, trim=[1.35, 0])[0]["subtitles"][0]["text"], "Build fast.")
        self.assertEqual(recut.apply(old, remove=[[.2, 2.7]])[0]["subtitles"], [])
        self.assertEqual(recut.apply(old, speed=1.5)[0]["subtitles"][0]["text"], line["text"])
        # Copying the old compressed picture would still show the previous line.
        with self.assertRaisesRegex(ValueError, "codec copy.*subtitle"):
            headless.edit_video(self.root / "Copy.mp4", video=self.movie, trim=[1.35, 0], codec="copy", dry_run=True)

    def test_a_recut_only_shortens_words_said_by_the_shot_that_was_cut(self):
        make_index(self.media_dir / "talk.mp4", sample_words())
        shots = [{"source": self.talk, "in": 0, "out": 3, "speed": 2}]*2
        text = "Hello world. Build fast.\nBonjour tout le monde"
        first = self.finished(video=shots, subtitles=[{"start": t, "end": t + 1.5, "text": text} for t in (0, 1.5)])
        kept = recut.apply(first, remove=[[.32, 1.02]])[0]["subtitles"]
        self.assertEqual([s["text"] for s in kept], ["Hello fast.\nBonjour tout le monde", text])
        self.assertEqual([s["text"] for s in recut.apply(first, order=[1, 0])[0]["subtitles"]], [text, text])
        # A translated line, a note, or a separate voice is never the shot's dialogue.
        voice = {"size": "320x180", "video": [{"color": "#333333", "duration": 3}], "audio": [{"role": "voice", "source": self.talk}],
                 "subtitles": [{"start": 0, "end": 3, "text": text}]}
        told = {"request": voice, "timeline": timeline.normalize(voice)}
        self.assertEqual(recut.apply(told, trim=[1.35, 0])[0]["subtitles"][0]["text"], text)

    def test_a_rewrite_follows_its_own_occurrence_of_a_repeated_line(self):
        make_index(self.media_dir / "talk.mp4", sample_words())
        line = {"start": 0, "end": 3, "text": "Hello world. Build fast."}
        again = {**line, "start": 3, "end": 6}
        self.finished(video=[{"source": self.talk, "in": 0, "out": 3}] * 2,
                      subtitles=[line, {**again, "text": "Hello again."}])
        state = self.page(str(self.movie))
        self.page(str(self.movie), "/save", {"version": state["version"], "settings": state["settings"],
                  "clips": [{"i": 0}, {"i": 1}], "subtitles": [line, again], "typed_subtitles": [1]})
        for k in (0, 1):
            kept = self.edit(f"Kept-{k}.mp4", video=str(self.movie), cuts=[[3*k, 3*k + 3]], check="media")[0]["output"]
            self.assertEqual(self.page(kept)["subtitles"][0].get("typed", False), bool(k))
            shorter = self.edit(f"Short-{k}.mp4", video=kept, remove=[[.64, 2.04]], check="media")[0]
            self.assertEqual(self.page(shorter["output"])["subtitles"][0]["text"], line["text"] if k else "Hello fast.")

    def test_studio_and_chat_put_a_following_subtitle_on_the_same_pictures(self):
        lines = [{"start": 10.355, "end": 13.805, "text": "The next sentence."},
                 {"start": 14, "end": 15, "text": "An aside."}]
        old = self.finished(video=[{"source": self.talk, "in": 0, "out": 16}], subtitles=lines, fps="24000/1001")
        expected = timeline.normalize(recut.apply(old, remove=[[7.16, 10]])[0])["subtitles"][0]
        # Studio has placed the first line on the file clock. A hand move overrides the second one's new time.
        moved = [{**lines[0], "start": 7.529, "end": 10.979}, {**lines[1], "start": 11.8, "end": 12.9}]
        self.studio(str(self.movie), clips=[{"i": 0, "in": 0, "out": 7.16}, {"i": 0, "in": 10, "out": 16}],
                    subtitles=moved, followed_subtitles=[0, None], typed_subtitles=[])
        self.assertEqual(review.record(self.movie)["timeline"]["subtitles"], [expected, [11.8, 12.9, "An aside."]])

    def test_moving_two_halves_of_a_cue_does_not_repeat_the_whole_line(self):
        make_index(self.media_dir / "talk.mp4", sample_words())
        old = self.finished(video=[{"source": self.talk, "in": 0, "out": 3}, {"title": "Pause", "duration": 1}],
                            subtitles=[{"start": 0, "end": 3, "text": "Hello world. Build fast."}])
        for gap in ([], [[3, 4]]):
            with self.subTest(gap=gap):
                kept = recut.apply(old, cuts=[[1.35, 3], *gap, [0, 1.35]])[0]["subtitles"]
                self.assertEqual([line["text"] for line in kept], ["Build fast.", "Hello world."])

    def test_a_sentence_leaves_a_talk_with_music_cards_and_a_title(self):
        first = self.finished(
            video=[{"title": "Field notes", "duration": 1.5},
                   {"source": self.talk, "in": 2, "out": 10, "zoom": [1, 1.2], "transition": {"type": "dissolve", "duration": .4}},
                   {"image": self.photo, "duration": 2, "camera": {"from": [.5, .5, 1], "to": [.4, .5, 1.5], "ease": "linear"}},
                   {"title": "Thank you", "duration": 1.5, "transition": {"type": "dissolve", "duration": .5}}],
            overlays=[{"text": "Anna Berg", "start": 4, "end": 8, "fade": .2, "position": "top-left"},
                      {"image": self.photo, "start": 3, "end": 11, "box": [.7, .1, .2, .2]}],
            subtitles=[{"start": 2, "end": 4, "text": "One"}, {"start": 4.5, "end": 7.5, "text": "Two"}, {"start": 8, "end": 9, "text": "Three"}],
            audio=[{"source": self.song, "fade_out": 1}], fade_out=.3)
        self.assertTrue(first["request"]["audio"])
        told, text = self.edit("v2.mp4", video=str(self.movie), remove=[[5, 7]], check="media")
        self.assertIn("resumed", told)
        self.assertNotIn("footage", text)
        changes = told["comparison"]["changes"]  # where only the song plays, it is at another point now
        self.assertEqual([(c["track"], c["kind"], c["before_s"]) for c in changes if c["track"] != "mix"], [("timeline", "delete", [5, 7])])
        self.assertTrue(all(c["before_s"][0] > 9 for c in changes if c["track"] == "mix"), changes)
        saved = review.record(self.root / "v2.mp4")["request"]
        self.assertEqual([(c.get("source"), c.get("in"), c.get("out"), c.get("duration")) for c in saved["video"]],
                         [(None, None, None, 1.5), (self.talk, 2, 5.9, None), (self.talk, 7.9, 10, None), (None, None, None, 2), (None, None, None, 1.5)])
        self.assertEqual([(o["start"], o["end"], o.get("fade")) for o in saved["overlays"]], [(4, 6, .2), (3, 9, None)])
        self.assertEqual([(s["start"], s["end"], s["text"]) for s in saved["subtitles"]], [(2, 4, "One"), (4.5, 5.5, "Two"), (6, 7, "Three")])
        self.assertEqual((saved["audio"], saved["fade_out"]), (first["request"]["audio"], .3))
        before, after = pictures(self.movie), pictures(self.root / "v2.mp4")
        self.assertEqual(len(after), len(before) - 60)
        moved = np.abs(after - np.concatenate([before[:150], before[210:]])).mean((1, 2))
        self.assertLess(moved.max(), 3)
        for t in (4.5, 5.5, 8):
            self.assertAlmostEqual(self.song_at(self.root / "v2.mp4", t), t, delta=.15)

        self.edit("v3.mp4", video=str(self.root / "v2.mp4"), trim=[1.5, 0], replace_text=["Berg", "Lund"], check="media")
        saved = review.record(self.root / "v3.mp4")["request"]
        self.assertEqual((len(saved["video"]), saved["overlays"][0]["text"], saved["audio"][0]["in"]), (4, "Anna Lund", 1.5))
        self.assertAlmostEqual(self.song_at(self.root / "v3.mp4", 4), 5.5, delta=.15)

    def test_narration_effects_and_a_talking_corner_lose_what_was_cut(self):
        short = str(make_music(self.media_dir / "tap.wav", .4))
        self.finished(loudness=False, video=[{"image": self.photo, "duration": 6}, {"source": self.talk, "in": 1, "out": 5, "mute": True}],
                      overlays=[{"source": self.talk, "in": 12, "start": 7, "end": 9.5, "mute": False, "box": [.7, .1, .2, .2]}],
                      audio=[{"source": self.talk, "role": "voice", "in": 3, "start": .5, "end": 6.5, "fade_in": .3},
                             {"source": short, "role": "effect", "start": 2.2}, {"source": short, "role": "effect", "start": 4.1},
                             *({"source": short, "pin": {"source": self.talk, "at": at}} for at in (2.5, 4.8))])
        record = review.record(self.movie)
        kept = [[0, 2], [3, 7.2], [8, 10]]
        request, _, _ = recut.apply(record, cuts=kept)
        self.assertEqual([(a["role"], a["start"], a["end"], a["in"]) for a in request["audio"] if "pin" not in a],
                         [("voice", .5, 2, 3), ("voice", 2, 5.5, 5.5), ("effect", 3.1, 3.5, 0)])
        self.assertEqual([a["pin"]["at"] for a in request["audio"] if "pin" in a], [4.8])
        old, new = (sound.mix(n)[0] for n in (record["timeline"], timeline.normalize(request)))
        at, edge = 0, sound.RATE // 50
        for a, b in kept:
            here, there = (x[round(s * sound.RATE) + edge:round(s * sound.RATE) + round((b - a) * sound.RATE) - edge] for x, s in ((new, at), (old, a)))
            self.assertLess(np.abs(here - there).max(), .02)
            at += b - a

    def test_what_is_drawn_stays_on_its_pictures_when_a_cut_falls_between_frames(self):
        spans = [(s, s + .913) for s in np.arange(.217, 16, 1.007).round(3).tolist()]
        plan = {"size": "320x180", "fps": 30, "captions": False,
                "video": [{"source": self.talk, "in": .513, "out": 9.01}, {"title": "Break", "duration": 1.27}, {"source": self.talk, "in": 11.2, "out": 19.487}],
                "overlays": [{"text": "A name", "start": .4, "end": 5.017}, {"text": "A place", "start": 11.213, "end": 15.81},
                             {"image": self.photo, "start": 4.4, "end": 12.345, "box": [.7, .1, .2, .2]}],
                "subtitles": [{"start": s, "end": e, "text": f"line {s}"} for s, e in spans]}
        words = {**plan, "subtitles": [], "captions": None, "caption_words": [{"w": f"word{s}", "s": s, "e": e} for s, e in spans]}

        def drawn(n):
            """What lies over each picture of the recording."""
            fps, over = timeline.rate(n), defaultdict(set)
            rows = [((captioning.text_frames if o["kind"] == "text" else recut._layer_frames)(o["start"], o["end"], fps), o.get("text")) for o in n["overlays"]]
            rows += [(captioning.subtitle_frames(s, e, fps), text) for s, e, text in n["subtitles"]]
            rows += [(recut._word_frames(w["s"], w["e"], fps), w["w"]) for w in n.get("caption_words") or []]
            for c in n["video"]:
                if c["kind"] == "clip":
                    for k, picture in enumerate(media.shown(c["source"], c["in"], np.arange(c["frames"]), fps).tolist(), c["start"]):
                        over[picture] = {text for (a, b), text in rows if a <= k < b}
            return over
        for request in (plan, words):
            n = timeline.normalize(request)
            before = drawn(n)
            for k in range(12):
                cuts = [[round(2 + k * .009, 3), round(3.005 + k * .02, 3)], [12.06, round(13.1 + k * .007, 3)]]
                with self.subTest(cuts=cuts):
                    after = drawn(timeline.normalize(recut.apply({"timeline": n, "request": request}, remove=cuts)[0]))
                    both = before.keys() & after.keys()  # rounding can add a picture at the end of a shot
                    self.assertGreater(len(both), 410)
                    self.assertEqual({k: before[k] for k in both}, {k: after[k] for k in both})

    def test_words_choose_the_cut_in_a_narrated_film_with_music(self):
        voice = make_video(self.media_dir / "voice.mp4")
        make_index(voice, sample_words())
        self.finished(video=[{"image": self.photo, "duration": 4}],
                      audio=[{"source": str(voice), "role": "voice", "start": 1}, {"source": self.song}])
        self.edit("v2.mp4", video=str(self.movie), quotes=["Build fast."], check="media")
        saved = review.record(self.root / "v2.mp4")
        said, song = saved["timeline"]["audio"]
        self.assertTrue(1.5 < said["in"] <= 1.7 and 2.5 <= said["in"] + said["end"] < 2.9, said)
        self.assertAlmostEqual(song["in"], said["in"] + 1, places=2)
        self.edit("v3.mp4", video=str(self.movie), max_pause=.2, check="media")
        self.assertEqual(len(review.record(self.root / "v3.mp4")["request"]["audio"]), 3)

    def test_cards_change_places_over_music(self):
        first = self.finished(video=[{"title": "One", "duration": 1}, {"source": self.talk, "in": 2, "out": 4, "mute": True}],
                              audio=[{"source": self.song}])
        self.assertTrue(recut.can_order(first["timeline"], first["request"]))
        self.assertIn("order", self.agent("prepare_edit", video=str(self.movie))[1])
        self.edit("v2.mp4", video=str(self.movie), order=[1, 0], check="media")
        saved = review.record(self.root / "v2.mp4")["request"]
        self.assertEqual([c.get("title") for c in saved["video"]], [None, "One"])
        self.assertAlmostEqual(self.song_at(self.root / "v2.mp4", 2.5), 2.5, delta=.15)

    def test_what_cannot_follow_a_cut_is_named(self):
        shots = [{"source": self.talk, "in": 1, "out": 4}, {"source": self.talk, "in": 8, "out": 11, "j_cut": .5}]
        record = self.finished(video=shots)
        for remove, kept in (([[1, 2]], True), ([[4, 5]], True), ([[2.8, 3.4]], False), ([[2.8, 6]], False)):
            with self.subTest(remove=remove):
                if kept:
                    request, _, _ = recut.apply(record, remove=remove)
                    self.assertEqual([c.get("j_cut") for c in request["video"]], [None, None, .5] if remove[0][0] < 3 else [None, .5, None])
                else:
                    with self.assertRaisesRegex(recut.ComplexEdit, "sound of one shot plays over another"):
                        recut.apply(record, remove=remove)
        told, text = self.edit("flat.mp4", video=str(self.movie), remove=[[2.8, 3.4]], check="media")
        self.assertNotIn("resumed", told)
        self.assertIn("Using the delivered file as footage. The cut falls where the sound of one shot plays over another.", text)
        for change, why in (({"caption_file": "/lines.srt"}, "caption file has fixed times"), ({"filters": "fade=t=out:st=5:d=1"}, "filters count time")):
            with self.subTest(change=change), self.assertRaisesRegex(recut.ComplexEdit, why):
                recut.apply({**record, "request": {**record["request"], **change}}, trim=[1, 0])
        moving = {**record["request"], "video": [{**shots[0], "filters": "crop=iw/2:ih:x='t*10':y=0"}, shots[1]]}
        self.assertEqual(recut.apply({**record, "request": moving}, remove=[[4, 5]])[0]["video"][0], moving["video"][0])
        with self.assertRaisesRegex(recut.ComplexEdit, "counts time from the start of that shot"):
            recut.apply({**record, "request": moving}, trim=[1, 0])

    def test_copying_a_trim_never_promises_a_fade_the_streams_do_not_have(self):
        self.finished(video=[{"source": self.talk, "in": 1, "out": 5}], fade_out=.5)
        told = headless.edit_video(self.root / "short.mp4", video=self.movie, trim=[0, 1], codec="copy", check="media", sidecars="none")
        self.assertNotIn("resumed", told)
        self.assertIn("Copying keeps the delivered streams", " ".join(told["notes"]))
