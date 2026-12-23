"""Taking the um and uh sounds out of speech. The voice is synthetic, and an ear that knows what was said stands in for Whisper."""
from pathlib import Path
import re
import subprocess
import types
from unittest import mock
import wave

import numpy as np

from framx import audio_edit, edit, fillers, headless, media, review
from framx.media import SR
from tests.helpers import SessionTestCase, make_index, make_music

VOWEL = (620, 1200)
GLIDE = ((300, 900), (800, 2200))


def voice(at, seconds, start=VOWEL, end=None, level=.3):
    """A vowel at 120 Hz whose two formants move from start to end. Two of them in a row join without a seam."""
    t = round(at * SR) / SR + np.arange(round(seconds * SR)) / SR
    end = end or start
    f1, f2 = (np.linspace(a, b, len(t)) for a, b in zip(start, end))
    x = sum(np.sin(2 * np.pi * h * t) * (np.exp(-((h - f1) / 160) ** 2) + .6 * np.exp(-((h - f2) / 260) ** 2) + .02) for h in range(120, 4000, 120))
    return level * x / 2


def speak(*items):
    """(sound, what was said) for a list of pauses in seconds, ("um", seconds) and (word, seconds, how it starts)."""
    parts, said, at = [], [], 0.
    for item in items:
        if isinstance(item, (int, float)):
            parts.append(np.zeros(round(item * SR)))
        else:
            text, seconds, *steady = item
            if text in ("um", "uh"):
                shapes = [(seconds, VOWEL)] + [(.1, (240, 300), None, .12)] * (text == "um")
            else:
                held = steady[0] if steady else 0
                shapes = [(held, VOWEL)] * bool(held) + [(seconds - held, *(GLIDE if len(said) % 2 or held else GLIDE[::-1]))]
            start = at
            for length, *shape in shapes:
                parts.append(voice(at, length, *shape))
                at += len(parts[-1]) / SR
            said.append((text, start, at))
            continue
        at += len(parts[-1]) / SR
    sound = np.concatenate(parts)
    on = np.convolve(np.pad(np.abs(sound) > 0, 80, mode="edge"), np.ones(161) / 161, "valid")  # sounds fade in and out of a pause
    return (sound * on + np.random.default_rng(1).normal(0, 2e-4, len(sound))).astype(np.float32), said


class Ear:
    """Hears a word when nearly all of it plays and a filler when a good part of it does. Its times for a filler start early."""

    def __init__(self, said, deaf=(), late=(), shy=()):
        self.said, self.deaf, self.late, self.shy, self.heard = said, deaf, late, shy, []

    def __call__(self, audio, pieces, language, report, cancel):
        self.heard.append(pieces)
        words = []
        for text, a, b in self.said:
            share = sum(max(0, min(b, y) - max(a, x)) for x, y in pieces) / (b - a)
            filler = text in ("um", "uh")
            if share > (.35 if filler else .8) and not (text in self.deaf and len(self.heard) > 1) and not (
                    text in self.shy and len(self.heard) == 1):
                words.append({"w": f"{text}," if filler else text, "s": a - .12 if filler else a + .15 * (text in self.late), "e": b})
        return words


def stretched(said):
    """What Whisper writes: no fillers, and the next word starts where the filler does."""
    words, start = [], None
    for text, a, b in said:
        if text in ("um", "uh"):
            start = a if start is None else start
        else:
            words.append({"w": text, "s": round(a if start is None else start, 3), "e": round(b, 3), "p": .9})
            start = None
    return words


class TestFillers(SessionTestCase):

    def recording(self, name, *items, **ear):
        """A video in which a voice says these things, with its transcript. Whisper is replaced by an ear for them."""
        sound, said = speak(*items)
        path, wav = self.media_dir / name, self.media_dir / (name + ".wav")
        with wave.open(str(wav), "wb") as f:
            f.setparams((1, 2, SR, 0, "NONE", ""))
            f.writeframes((sound * 32767).astype(np.int16).tobytes())
        subprocess.run([media.ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=size=320x180:rate=30:duration={len(sound) / SR}",
                        "-i", wav, "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", path], check=True)
        words = stretched(said)
        db = fillers.index.energy_db(sound)
        make_index(path, fillers.index.add_cut_points(words, db, len(sound) / SR))
        self.ear = Ear(said, **ear)
        patched = mock.patch.object(fillers, "_hear", self.ear)
        patched.start()
        self.addCleanup(patched.stop)
        return path, said

    def test_each_filler_goes_with_its_pauses_and_every_word_stays(self):
        path, said = self.recording("talk.mp4", .2, ("We", .4), .5, ("um", .4), .4, ("build", .4), ("fast.", .4), 1., ("uh", .35), ("Today", .5), .3,
                                    ("it", .3), ("works.", .4), .3)
        rows = fillers.find(path)
        self.assertEqual([(r["text"], r["before"], r["after"]) for r in rows], [("um", "We", "build"), ("uh", "fast.", "Today")])
        for row, (_, a, b) in zip(rows, [s for s in said if s[0] in ("um", "uh")]):
            self.assertAlmostEqual(row["start"], a, delta=.03)
            self.assertAlmostEqual(row["end"], b, delta=.06)
        first, second = (r["cut"] for r in rows)
        self.assertAlmostEqual(first[1] - first[0], .5 + .5 + .4 - fillers.PAUSE, delta=.07)  # one natural pause is left
        self.assertAlmostEqual(second[0], said[3][2] + fillers.FULL_STOP, delta=.05)
        for row in rows:
            for text, a, b in said:
                if text not in ("um", "uh"):
                    self.assertFalse(row["cut"][0] < b - .05 and row["cut"][1] > a + .05, (text, row))
        fillers.find(path)
        self.assertEqual(len(self.ear.heard), 2)  # once through, once for the cuts, then kept with the index

    def test_a_filler_the_first_hearing_leaves_out_is_looked_for_in_long_words(self):
        path, said = self.recording("talk.mp4", .2, ("We", .4), .5, ("um", .4), .6, ("build", .4), .3, ("uh", .3), .3, ("it.", .4), .3, shy=["um"])
        self.assertEqual([(r["text"], r["after"]) for r in fillers.find(path)], [("um", "build"), ("uh", "it.")])
        self.assertEqual(len(self.ear.heard), 3)

    def test_a_cut_backs_off_from_a_word_it_damages(self):
        # "under" begins with the vowel of the uh and is heard late, so nothing tells where the word starts.
        path, said = self.recording("talk.mp4", .2, ("We", .4), .3, ("uh", .3), ("under", .5, .2), .3, ("test.", .4), .3, late=["under"])
        row, = fillers.find(path)
        self.assertGreater(len(self.ear.heard), 2)
        self.assertGreater(row["end"], said[2][1] + .1)
        self.assertLess(row["cut"][1], said[2][1] + .2 * .5)
        self.assertGreater(row["cut"][1], said[1][1] + .15)

    def test_a_filler_that_cannot_go_without_a_word_stays(self):
        path, said = self.recording("talk.mp4", .2, ("We", .4), .3, ("uh", .3), ("test", .4), .5, ("um", .4), .5, ("it.", .4), .3, deaf=["test"])
        rows = fillers.find(path)
        self.assertEqual(["cut" in row for row in rows], [False, True])
        result, text = self.edit("cut.mp4", video=str(path), remove="fillers")
        self.assertIn("Took out 1 um and uh sounds", text)
        self.assertRegex(text, r"Not taken out uh 0\.\d\d \(We \| test\)")
        self.assertEqual(len(result["cuts"]), 2)

    def test_a_word_of_the_transcript_is_no_filler(self):
        path, said = self.recording("talk.mp4", .2, ("We", .4), .3, ("uh", .3), .2, ("test.", .4), .3)
        words = edit.Index(path).words
        a = {**words[1], "w": "a", "s": said[1][1], "e": said[1][2]}
        make_index(path, [words[0], a, {**words[1], "s": said[2][1]}])
        self.assertEqual(fillers.find(path), [])

    def test_the_edit_says_what_it_took_and_captions_keep_every_word(self):
        path, said = self.recording("talk.mp4", .2, ("We", .4), .5, ("um", .4), .4, ("build", .4), ("fast.", .4), .6, ("uh", .35), ("Today", .5), .3)
        plan, text = self.edit("plan.mp4", video=str(path), remove="fillers", dry_run=True)
        self.assertEqual(plan["status"], "planned")
        self.assertIn("Takes out 2 um and uh sounds", text)
        self.assertIn("(We | build)", text)
        cut, text = self.edit("cut.mp4", video=str(path), remove="fillers", captions=True)
        self.assertEqual((cut["status"], len(cut["cuts"])), ("decoded", 3))
        taken = sum(r["cut"][1] - r["cut"][0] for r in cut["fillers"])
        self.assertAlmostEqual(cut["duration"], media.probe(path)["duration"] - taken, delta=.1)
        lines = re.sub(r"\d+\n[\d:,]+ --> [\d:,]+\n", "", Path(cut["output"]).with_suffix(".srt").read_text())
        self.assertEqual(lines.split(), ["We", "build", "fast.", "Today"])

        # The saved movie, with music under it, gives the same cuts, through its sources and not its mix.
        song = make_music(self.media_dir / "song.wav", 6)
        whole, _ = self.edit("whole.mp4", video=str(path), captions=True, audio={"source": str(song), "role": "music", "volume": .2})
        later, text = self.edit("later.mp4", video=whole["output"], remove="fillers")
        self.assertEqual(later["cuts"], cut["cuts"])
        self.assertEqual(len(review.record(Path(later["output"]))["request"]["audio"]), 1)
        self.assertEqual(Path(later["output"]).with_suffix(".srt").read_text(), Path(cut["output"]).with_suffix(".srt").read_text())

    def test_dead_air_ranges_and_fillers_go_in_one_edit(self):
        path, said = self.recording("talk.mp4", .2, ("We", .4), .9, ("um", .4), .9, ("build", .4), .3, ("fast.", .4), 1.5, ("Today", .5), .3)
        both, text = self.edit("both.mp4", video=str(path), remove="fillers", remove_silence=True)
        self.assertEqual(len(both["cuts"]), 3)  # the um goes together with the pauses beside it
        self.assertAlmostEqual(both["cuts"][0][1], said[0][2] + .12, delta=.05)
        self.assertAlmostEqual(both["cuts"][1][0], said[2][1] - .12, delta=.05)
        um = sum(r["cut"][1] - r["cut"][0] for r in both["fillers"])
        self.assertAlmostEqual(both["remove_silence"]["removed_seconds"] + um + both["duration"], media.probe(path)["duration"], delta=.02)
        again, text = self.edit("again.mp4", video=both["output"], remove="fillers", dry_run=True)
        self.assertEqual(again["fillers"], [])
        self.assertIn("No um or uh found.", text)
        # With max_pause, what is left on both sides of an um counts as one pause.
        short, _ = self.edit("short.mp4", video=str(path), remove="fillers", max_pause=.2)
        (_, a), (b, c), (d, _) = short["cuts"]
        self.assertAlmostEqual(a - said[0][2] + said[2][1] - b, .2, delta=.05)
        self.assertAlmostEqual(c - said[3][2] + said[4][1] - d, .2, delta=.05)
        some, _ = self.edit("some.mp4", video=str(path), remove=["fillers", [said[4][1] - .1, said[4][2] + .1]])
        self.assertAlmostEqual(some["cuts"][-1][0], said[4][2] + .1, delta=.01)
        voice, text = self.edit("voice.wav", video=str(path), remove="fillers")
        self.assertEqual((voice["status"], len(voice["cuts"])), ("ready", 2))
        self.assertIn("Took out 1 um and uh sounds", text)
        self.assertNotIn("silent intervals", text)
        _, text = self.edit("quiet.wav", video=str(path), remove=["fillers"], remove_silence=True, dry_run=True)
        self.assertIn("Removed 2 silent intervals.", text)

    def test_a_pause_limit_alone_leaves_a_known_um_whole(self):
        path, said = self.recording("talk.mp4", .2, ("We", .4), .9, ("um", .5), .8, ("build", .4), ("fast.", .4), .3)
        whole, _ = self.edit("whole.mp4", video=str(path), captions=True)
        fillers.find(path)
        for name, video in (("raw.mp4", str(path)), ("saved.mp4", whole["output"])):
            cut, _ = self.edit(name, video=video, max_pause=.4)
            self.assertEqual(len(cut["cuts"]), 3)
            a, b = cut["cuts"][1]
            self.assertAlmostEqual(a, said[1][1] - .2, delta=.05)
            self.assertAlmostEqual(b, said[1][2] + .2, delta=.05)

    def test_a_search_for_um_finds_what_the_transcript_leaves_out(self):
        path, said = self.recording("talk.mp4", .2, ("We", .4), .5, ("um", .4), .4, ("build", .4), ("fast.", .4), .3)
        found, text = self.agent("prepare_edit", video=str(path), query="um uh like", pictures=False)
        self.assertEqual([r["text"] for r in found["fillers"]], ["um"])
        self.assertIn('edit_video with remove="fillers"', text)
        self.assertNotIn("No matching passages", text)
        # A line that follows an um no longer starts with it, and an ID from before stays good.
        quote, _ = self.edit("quote.mp4", video=str(path), quotes=["build fast"])
        self.assertGreaterEqual(quote["cuts"][0][0], said[1][2] - .02)
        chosen, _ = self.edit("chosen.mp4", video=str(path), selection={"transcript": found["transcript"], "sentences": [1]})
        self.assertEqual(len(chosen["cuts"]), 1)

    def test_what_cannot_be_done_is_said_before_any_work(self):
        path, _ = self.recording("talk.mp4", .2, ("We", .4), .3, ("build", .4), .3)
        with self.assertRaisesRegex(ValueError, "prepare_edit with words=true"):
            headless.edit_video(self.root / "a.mp4", video=path, remove=["um", "like"])
        with self.assertRaisesRegex(ValueError, "as the only selection"):
            headless.edit_video(self.root / "a.mp4", video=path, remove="fillers", cuts=[[0, 1]])
        none = headless.edit_video(self.root / "a.mp4", video=path, remove="fillers", dry_run=True)
        self.assertIn("No um or uh found.", headless.summary(none))
        make_index(path, edit.Index(path).words, language="de")
        (edit.Index(path).dir / "fillers.json").unlink()
        with self.assertRaisesRegex(ValueError, "in English speech so far, and this is de"):
            headless.edit_video(self.root / "a.mp4", video=path, remove="fillers")
        self.assertNotIn("fillers", headless.prepare_edit(path, query="um"))


class TestHearing(SessionTestCase):

    def hear(self, replies, seconds=5., pieces=None):
        calls = []

        def transcribe(audio, **options):
            calls.append((len(audio) / SR, options["initial_prompt"]))
            return {"segments": [replies[min(len(calls), len(replies)) - 1]]}
        with mock.patch.dict("sys.modules", mlx_whisper=types.SimpleNamespace(transcribe=transcribe)), \
                mock.patch.object(fillers.index, "asr_model", return_value="model"):
            words = fillers._hear(np.zeros(round(seconds * SR), np.float32), pieces or [[0, seconds]], "en", lambda f: None, None)
        return words, calls

    def test_a_loop_is_heard_again_with_another_prompt(self):
        said = lambda ratio, *words: {"compression_ratio": ratio, "words": [
            {"word": w, "start": .5 * k, "end": .5 * k + .4} for k, w in enumerate(words)]}
        words, calls = self.hear([said(9, " uh,", " you", " uh,", " you"), said(1, " Uh", "-huh,", " we", " build")])
        self.assertEqual([w["w"] for w in words], ["Uh-huh,", "we", "build"])  # a word cut in two is one word
        self.assertEqual([prompt for _, prompt in calls], list(fillers.PROMPTS["en"]))

    def test_every_call_is_short_enough_for_its_prompt_and_times_are_those_of_the_recording(self):
        reply = {"compression_ratio": 1, "words": [{"word": " we", "start": 0, "end": .4}, {"word": " build", "start": 6.1, "end": 6.5}]}
        words, calls = self.hear([reply], 80., [[2, 7], [30, 35], [40, 79]])
        self.assertLessEqual(max(length for length, _ in calls), fillers.WINDOW)
        self.assertEqual([w["s"] for w in words[:2]], [2, 31.1])

    def test_names_and_other_words_are_not_fillers(self):
        self.assertIn(fillers._plain("Um,"), fillers.SOUNDS["en"])
        self.assertNotIn(fillers._plain("UM"), fillers.SOUNDS["en"])
        self.assertNotIn(fillers._plain("Uh-huh."), fillers.SOUNDS["en"])

    def test_silence_beside_a_muted_range_is_one_gap(self):
        sound, said = speak(.2, ("We", .4), .5, ("um", .4), .5, ("build", .4), .3)
        wav = self.media_dir / "a.wav"
        with wave.open(str(wav), "wb") as f:
            f.setparams((1, 2, SR, 0, "NONE", ""))
            f.writeframes((sound * 32767).astype(np.int16).tobytes())
        settings = audio_edit.silence_settings(True)
        self.assertEqual(audio_edit.trim(wav, media.probe(wav), settings), [])
        gap, = audio_edit.trim(wav, media.probe(wav), settings, without=[said[1][1:]])
        self.assertAlmostEqual(gap[0], said[0][2] + .12, delta=.05)
        self.assertAlmostEqual(gap[1], said[2][1] - .12, delta=.05)
