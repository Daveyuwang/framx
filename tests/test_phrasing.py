"""Editing a long, unpunctuated answer by the pauses in its recording."""
import asyncio
from concurrent.futures import CancelledError
from copy import deepcopy
import json
import subprocess
import sys
import threading
from unittest import mock
import wave

import numpy as np

from framx import captioning, edit, headless, index, media, passages, spoken_words, timeline
from tests.helpers import IsolatedTestCase, make_index, make_video, sample_words


def spoken():
    # The recognizer included each breath in the next token. At 5 seconds it
    # ends the preceding syllable early, during a vowel that is still audible.
    text = "甲乙丙丁戊己庚辛壬癸子丑寅卯辰巳"
    words = [dict(sample_words()[0], w=ch, s=float(i), e=i+1., on=float(i), off=i+1., cut_after=i+1.)
             for i, ch in enumerate(text)]
    db = np.full(1600, -16.)
    db[185:211] = -68  # too close to the start
    db[510:542] = -65
    db[700:709] = -80  # short consonant
    db[1003:1056] = -80
    db[1480:1510] = -68  # leave the tail together
    return words, db


class TestPhrasing(IsolatedTestCase):
    def test_word_boundaries_keep_room_tone_but_release_silent_padding(self):
        voice = np.zeros(index.SR, dtype=np.float32)
        voice[round(index.SR*.32):round(index.SR*.59)] = .16
        word = {"w":"好，", "s":.20, "e":.71}
        actual, = index.add_cut_points([word.copy()], index.energy_db(voice), 1.)
        self.assertFalse(edit.clips(actual, .242))
        self.assertFalse(edit.clips(actual, .665))
        self.assertTrue(edit.clips(actual, .34))
        self.assertTrue(edit.clips(actual, .56))
        self.assertLessEqual(actual["on"], .30)
        self.assertGreaterEqual(actual["off"], .61)
        self.assertEqual((actual["s"], actual["e"]), (.2, .71))

        # Neither speech over ambient sound nor a gap inside the word is permission to cut it.
        for db in [np.full(100, -85.), np.full(100, -55.), np.full(100, -28.)]:
            db[30:45] = -120
            self.assertEqual(index._trim_silent_edges(db, .2, .71), (.2, .71))
        levels = np.full(100, -120.)
        levels[34:55] = -50
        self.assertEqual(index._trim_silent_edges(levels, .2, .71), (.2, .71))
        self.assertEqual(index._trim_silent_edges(levels, .3, .32), (.3, .32))

    def test_hidden_pauses_separate_speech_without_changing_recognized_words(self):
        words, db = spoken()
        raw = deepcopy(words)
        rows, stats = index._phrases(words, index.build_sentences(words), db)
        self.assertEqual(stats, {"n_sentences": 3, "pause_breaks": 2})
        self.assertEqual([r["text"] for r in rows], ["甲乙丙丁戊", "己庚辛壬癸", "子丑寅卯辰巳"])
        self.assertEqual([(w["w"], w["s"], w["e"]) for w in words], [(w["w"], w["s"], w["e"]) for w in raw])
        for n, row in enumerate(rows):
            first, last = row["w0"], row["w1"]
            a, b = edit.span(words, first, last)
            self.assertEqual(edit.edges(words, a, b), (first, last))
            self.assertFalse(any(edit.clips(w, t) for t in (a,b) for w in words))
            if n:
                self.assertLess(db[round(a*100)], -45)
            if b < 16:
                self.assertLess(db[round(b*100)], -45)
        self.assertGreater(words[4]["off"], 5)
        self.assertLess(words[4]["cut_db"], -50)
        with mock.patch.object(edit, "word_bounds", return_value=[None]):
            cues = edit.captions([(words,0,16,0,1)], 60, 2)
        self.assertEqual([t for _, _, t in cues], [s["text"] for s in rows])
        self.assertGreater(cues[1][0], 5.1)

    def test_no_splits_for_noise_uncertain_boundaries_or_short_answers(self):
        words, db = spoken()
        for data in [np.full_like(db,-28), db.clip(-33), db[:100], np.full_like(db,-80)]:
            untouched = deepcopy(words)
            self.assertEqual(index._phrases(untouched, index.build_sentences(untouched), data)[1]["pause_breaks"], 0)
            self.assertEqual(untouched, words)
        words[7]["w"] += "。"
        self.assertEqual(index._phrases(words, index.build_sentences(words), db)[1]["pause_breaks"], 0)
        words, db = spoken()
        for i in (5, 10):
            words[i]["e"] = words[i]["s"]
        self.assertEqual(index._phrases(words, index.build_sentences(words), db)[1]["pause_breaks"], 0)

    def test_acoustic_breaks_cannot_move_punctuation_or_language_boundaries(self):
        words, db = spoken()
        words[11]["w"] += "，"
        words[13]["w"] += "，"
        words[-1]["lang"] = "ja"
        before = index.build_sentences(words)
        after, stats = index._phrases(words, before, db)
        self.assertEqual([s["w1"] for s in before], [11,14,15])
        self.assertEqual([s["w1"] for s in after], [4,11,14,15])
        self.assertEqual(index.build_sentences(words), after)
        self.assertEqual(stats["n_sentences"], len(before) + stats["pause_breaks"])
        self.assertEqual(after[-1]["lang"], "ja")

    def test_legacy_upgrade_reads_local_audio_once_and_preserves_corrections(self):
        words, db = spoken()
        path = self.root / "old.wav"
        with wave.open(str(path), "wb") as f:
            f.setparams((1, 2, media.SR, 0, "NONE", ""))
            sound = np.repeat(10 ** (db/20), media.SR//100)
            tone = np.sin(2*np.pi*220*np.arange(len(sound))/media.SR)
            f.writeframes((sound*tone*32760).astype("<i2").tobytes())
        old = make_index(path, words, language="zh")
        old.fix(5, "保留")
        stale = {"transcript": passages.identity(old), "sentences": [1]}
        event = threading.Event()
        event.set()
        with self.assertRaises(CancelledError):
            headless.prepare_edit(path, cancel=event)
        self.assertEqual(passages.identity(edit.Index(path)), stale["transcript"])
        with mock.patch.object(index, "build", side_effect=AssertionError), \
                mock.patch.object(index, "load_audio", wraps=media.load_audio) as read:
            current = headless.prepare_edit(path, query="保留")
            again = headless.prepare_edit(path)
        self.assertEqual(read.call_count, 1)
        self.assertEqual(current["transcript"], again["transcript"])
        idx = edit.Index(path)
        self.assertEqual(idx.meta["pause_breaks"], 2)
        self.assertEqual(idx.sentences[1]["text"], "保留庚辛壬癸")
        self.assertEqual(idx.fixes(), old.fixes())
        self.assertEqual(current["best_match"], 2)
        with self.assertRaisesRegex(ValueError, "transcript changed"):
            passages.resolve(idx, stale)
        spans = passages.resolve(idx, {"transcript": current["transcript"], "sentences": [2,3]})
        self.assertEqual(len(spans), 1)
        self.assertEqual(edit.edges(idx.words, *spans[0]), (5,15))

    def test_srt_cannot_outlast_last_frame_and_keeps_source_word_positions(self):
        video = make_video(self.media_dir / "later.mp4", duration=3, fps=24)
        words = sample_words()
        words[-1].update(e=2.64, off=2.64, cut_after=2.68)
        make_index(video, words)
        n = timeline.normalize({"video": [{"source":str(video), "in":1.4, "out":2.7}], "fps":24, "captions":True})
        speech = spoken_words.speech_of(n)
        cues, _ = captioning.caption_cues(n, speech)
        data = captioning.words_of(self.root/"v.mp4", n, spoken_words.played_words(n, speech), cues)
        self.assertEqual(n["frames"], 31)
        self.assertEqual(data["cues"][-1]["e"], 1.291)
        self.assertLessEqual(cues[-1][1], n["duration"])
        self.assertEqual(data["words"][-1]["at"], words[-1]["s"])

    def test_phrase_over_keywords_on_late_pages_and_query_bound_audio(self):
        video = make_video(self.media_dir / "教学.mp4", duration=9, size="240x144")
        words = [dict(sample_words()[0], w="调整音箱的位置。", s=i/5, e=i/5+.14, on=i/5, off=i/5+.14, cut_after=i/5+.17)
                 for i in range(42)]
        words[36]["w"] = "第二天把音箱的两个底角对准标记。"
        make_index(video, words, language="zh")
        query = "第二天，把音箱的两个底角"
        page = headless.prepare_edit(video, query=query, limit=1)
        self.assertEqual((page["best_match"], page["match_type"], page["total"]), (37, "phrase", 5))
        self.assertTrue(page["passages"][0]["match"])
        self.assertIn("Best match #37", headless.summary(page))
        more = headless.prepare_edit(video, query=query, offset=1)
        self.assertEqual([s["number"] for s in more["passages"]], [35,36,38,39])
        self.assertFalse(any(s["match"] for s in more["passages"]))
        with self.assertRaisesRegex(ValueError, "No speech match"):
            headless.listen(more, "match")
        start = round(page["passages"][0]["cut"][0]-1, 3)
        fallback = headless.prepare_edit(video, query="调整底角标记", limit=1)
        self.assertEqual((fallback["match_type"], fallback["best_match"]), ("keywords", 37))

        async def mcp():
            from mcp import Client
            from framx import server
            async with Client(server.mcp) as c:
                result = await c.call_tool("prepare_edit", dict(video=str(video), query=query, pictures=False,
                                                              listen_from="match"))
                self.assertFalse(result.is_error)
                self.assertEqual(result.structured_content["audio_excerpt"]["start"], start)
                self.assertEqual(result.structured_content["transcript"], page["transcript"])
                self.assertIn("audio", [item.type for item in result.content])
        asyncio.run(mcp())
        args = [sys.executable, "-m", "framx", "prepare-edit", str(video), "--query", query, "--json", "--listen"]
        for i, flag in enumerate([[], ["--listen-from", "0"]]):
            audio = self.root / f"heard{i}.wav"
            r = subprocess.run([*args, str(audio), *flag], capture_output=True, text=True, check=True)
            self.assertEqual(json.loads(r.stdout)["audio_excerpt"]["start"], start if not flag else 0)
            with wave.open(str(audio)) as f:
                self.assertEqual(f.getframerate(), 16000)
                self.assertAlmostEqual(f.getnframes()/16000, 9 - (0 if flag else start), delta=.05)
