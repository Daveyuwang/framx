"""Unindexed sound, independent decoded checks and sample-accurate voice processing."""
import json
import os
import subprocess
import sys
import tracemalloc
from unittest.mock import patch

import numpy as np

from framx import audio_edit, edit, headless, media, sound, timeline, timeline_checks
from tests.helpers import IsolatedTestCase, make_index


class AcousticEdits(IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.original = self.root / "recording.wav"
        self.video = self.root / "interview.mp4"
        self.out = self.root / "edited.mp4"

    def source(self, *, phase=1, video=True):
        # Quiet initial/final consonants bracket the loud centres. Two short breaks stay intact.
        r = sound.RATE
        t = np.arange(6*r) / r
        x = np.zeros(len(t), np.float32)
        for i,(a,b) in enumerate(((.8,1.5),(1.85,2.28),(3.35,4.2),(4.47,5.15))):
            tone = np.sin(2*np.pi*(390+i*80)*t)
            x += (tone * ((t>=a)&(t<b)) * np.where((t<a+.09)|(t>b-.11),.035,.23)).astype("f")
        data = np.stack((x,x*phase),axis=1).astype("f")
        subprocess.run([media.ffmpeg(), "-v", "error", "-f", "f32le", "-ar", str(r), "-ac", "2", "-i", "-",
                        "-c:a","pcm_s24le",str(self.original)], input=data.tobytes(), check=True)
        if video:
            subprocess.run([media.ffmpeg(), "-v", "error", "-i", str(self.original), "-f", "lavfi", "-i",
                            "testsrc2=size=320x180:rate=30:duration=6", "-c:v", "libx264", "-c:a", "aac",
                            "-b:a", "192k", str(self.video)], check=True)
        return data

    def test_a_cut_in_a_pause_does_not_interrupt_the_word_stretched_over_it(self):
        self.source()
        # Whisper starts "three" and "four" in the pauses before them.
        make_index(self.video, [{"w": w, "s": a, "e": b, "on": a, "off": b, "cut_after": b, "cut_db": -60., "p": .9} for w, a, b in (
            ("one", .8, 1.5), ("two", 1.85, 2.28), ("three", 2.3, 4.2), ("four.", 4.2, 5.15))])
        cut = headless.edit_video(self.out, video=self.video, remove_silence=True)
        self.assertTrue(any(2.3 < t < 4.2 for span in cut["cuts"] for t in span))
        self.assertEqual((cut["status"], cut["notes"]), ("decoded", []))
        for n, cuts in enumerate(([[0, 2.32], [3.6, 6]], [[0, 3.9]])):
            cut = headless.edit_video(self.root / f"word{n}.mp4", video=self.video, cuts=cuts)
            self.assertEqual(cut["status"], "needs_review")
            self.assertIn("cuts into 'three'", " ".join(cut["notes"]))
        with patch("framx.sound.decode", side_effect=RuntimeError):  # without a measurement the times decide
            self.assertEqual(timeline_checks._heard(str(self.video), [(2.3, 3.6)]), {(2.3, 3.6)})

    def test_keep_every_audible_edge_without_transcription(self):
        self.source()
        with patch("framx.headless._indexed", side_effect=AssertionError("unexpected index")), \
             patch("framx.index.build", side_effect=AssertionError("unexpected ASR")):
            plan = headless.edit_video(self.out, video=self.video, remove_silence=True, dry_run=True)
            self.assertFalse(self.out.exists())
            cut = headless.edit_video(self.out, video=self.video, remove_silence=True)
        self.assertFalse(edit.index_dir(self.video).exists())
        self.assertEqual(plan["removed"], cut["removed"])
        self.assertEqual(len(cut["removed"]), 3)
        self.assertEqual(cut["status"], "decoded")
        self.assertEqual(cut["check"]["scope"], "media")
        self.assertGreater(cut["remove_silence"]["removed_seconds"], 1.9)
        request = headless.prepare_edit(self.out)["timeline"]
        self.assertEqual(len(request["video"]), 2)
        source = sound.decode(self.video)
        actual = sound.decode(self.out)
        for clip, (s,e), (first,last) in zip(request["video"], cut["spans"], [(.8,2.28),(3.35,5.15)], strict=True):
            self.assertLessEqual(clip["in"], first-.11)
            self.assertGreaterEqual(clip["out"], last+.11)
            self.assertAlmostEqual(e-s,clip["out"]-clip["in"],places=4)
            for at in (first, last-.075):
                pos = round((s+at-clip["in"])*sound.RATE)
                start = round(at*sound.RATE)
                part = actual[pos:pos+3000,0]
                self.assertGreater(np.corrcoef(source[start:start+3000,0],part)[0,1], .94)
        join = round(cut["spans"][1][0]*sound.RATE)
        self.assertLess(abs(actual[join-100:join+100]).max(), .003)
        # A later title reuses the shortened tracks.
        second = self.root/"titled.mp4"
        headless.edit_video(second, video=self.out, add_text={"text":"Take two"}, check="media")
        self.assertEqual(headless.prepare_edit(second)["timeline"]["video"], request["video"])

    def test_exact_voice_clock_and_untouched_music(self):
        x = np.zeros((48123,2), np.float32)
        at = [500,5020,42000,48053]
        x[at,0], x[at,1] = .65, -.65
        y = sound.clean_voice(x)
        self.assertEqual(y.shape, x.shape)
        self.assertEqual(np.flatnonzero(abs(y[:,0])>.15).tolist(), at)
        np.testing.assert_allclose(y[:,0], -y[:,1], atol=1e-5)
        self.source(video=False)
        n = timeline.normalize({"voice_clean":True, "size":"320x180", "loudness":False,
                                "video":[{"duration":3,"color":"#182838"}],
                                "audio":[{"source":str(self.original),"role":"voice"},
                                         {"source":str(self.original),"role":"music","gain":-15}]})
        mixed, stats, voice = sound.mix(n, voices=True)
        self.assertEqual(stats["change"],0)
        bed, _ = sound.mix({**n,"voice_clean":False,"audio":[n["audio"][1]]})
        np.testing.assert_allclose(mixed-voice, bed, atol=1e-6)
        stems = {}
        sound.mix(n, write_stem=lambda role, start, x: stems.update({role: x}))
        np.testing.assert_allclose(stems["Clean voice"], voice, atol=1e-6)
        np.testing.assert_allclose(stems["Music"], bed[:len(stems["Music"])], atol=1e-6)

    def test_a_loud_effect_lowers_only_the_moment_it_plays(self):
        seconds = np.arange(6 * sound.RATE) / sound.RATE
        voice = (.3 * np.sin(2 * np.pi * 220 * seconds)).astype("f").repeat(2).reshape(-1, 2)
        for loudest, change, limited in ((1., 0, 3.3), (2.5, -4, 6)):
            thump = np.zeros_like(voice)
            thump[3 * sound.RATE:][:4800] = loudest
            mixed = voice + thump
            stats = {}
            out = sound.master(mixed.copy(), None, stats)
            self.assertAlmostEqual(stats["change"], change, delta=.6)
            self.assertAlmostEqual(stats["limited"], limited, delta=.3)
            self.assertLessEqual(stats["peak"], sound.CEILING)
            np.testing.assert_allclose(out[:2 * sound.RATE], voice[:2 * sound.RATE] * sound.gain(stats["change"]), atol=1e-4)

    def test_audio_opposite_channels_are_audible_and_edits_are_non_destructive(self):
        self.source(phase=-1, video=False)
        original = self.original.read_bytes()
        for ext in (".wav",".flac",".m4a",".mp3"):
            with self.subTest(ext=ext):
                out = self.out.with_suffix(ext)
                r = headless.edit_video(out, video=self.original, voice_clean=True, remove_silence={"threshold_db":-40})
                self.assertEqual(len(r["cuts"]),2)
                self.assertLess(r["duration"],4.1)
                self.assertTrue(r["media"]["audio"])
                self.assertAlmostEqual(r["audio"]["loudness"],-16,delta=.9)
                self.assertIn("Voice cleanup on",headless.summary(r))
                before = out.read_bytes()
                with self.assertRaisesRegex(ValueError, "new output"):
                    headless.edit_video(out, video=self.original, voice_clean=True)
                self.assertEqual(out.read_bytes(),before)
        self.assertEqual(self.original.read_bytes(),original)

    def test_cli_and_new_edit_keep_picture_packets_and_revive_original_audio(self):
        self.source()
        args=[sys.executable, "-m", "framx", "edit-video", str(self.out), "--video", str(self.video),
              "--voice-clean","--codec","copy","--loudness","-21","--json"]
        result = json.loads(subprocess.check_output(args, env={**os.environ, "PYTHONUTF8":"1"}))
        self.assertTrue(result["same_video_packets"])
        self.assertAlmostEqual(result["audio"]["loudness"], -21, delta=.5)
        self.assertTrue(headless.prepare_edit(self.out)["timeline"]["voice_clean"])
        dry = json.loads(subprocess.check_output([*args[:4],str(self.root/"test.mp4"),"--video",str(self.video),
                            "--trim-silence","--silence-db","-41","--min-silence","0.6","--silence-padding",".1",
                            "--dry-run","--json"]))
        self.assertEqual(dry["remove_silence"]["padding"],.1)
        revised = self.root/"raw.mp4"
        undo = headless.edit_video(revised, video=self.out, voice_clean=False, loudness=False, check="media")
        self.assertFalse(headless.prepare_edit(revised)["timeline"].get("voice_clean"))
        self.assertFalse(undo.get("same_audio_packets"))
        self.assertGreater(abs(undo["audio"]["loudness"]-result["audio"]["loudness"]),1)

    def test_nearby_cuts_share_one_decode_remain_at_sample_offsets(self):
        self.source()
        order = [(3.2,4.4),(.6,1.6),(4.4,5.4),(1.65,2.45)]
        n = timeline.normalize({"video":[{"source":str(self.video),"in":a,"out":b} for a,b in order],
                                "fps":30,"loudness":False})
        original = sound.decode(self.video)
        with patch("framx.sound.decode", wraps=sound.decode) as read:
            mixed, _ = sound.mix(n)
            self.assertEqual(read.call_count, 1)
        start = 0
        for a,b in order:
            i,j = int(a*sound.RATE),int(b*sound.RATE)
            np.testing.assert_allclose(mixed[start+500:start+j-i-500],original[i+500:j-500],atol=1e-6)
            start += j-i

    def test_a_long_mix_fits_beside_what_it_reads(self):
        # Every copy of an hour of sound takes 1.4 GB.
        subprocess.run([media.ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "anoisesrc=color=brown:r=48000:d=360:seed=8", "-ac", "2",
                        "-sample_fmt", "s16", str(self.original.with_suffix(".flac"))], check=True)
        voice = {"source": str(self.original.with_suffix(".flac")), "role": "voice", "start": 0}
        n = timeline.normalize({"size": "320x180", "fps": 30, "video": [{"color": "#000000", "duration": 360}], "audio": [voice]})
        tracemalloc.start()
        self.addCleanup(tracemalloc.stop)
        mixed, stats = sound.mix(n)
        self.assertNotEqual(stats["change"], 0)
        self.assertLess(tracemalloc.get_traced_memory()[1], 3 * mixed.nbytes)

    def test_encoded_sound_ends_with_its_last_sample(self):
        for apple in {sound._apples_encoder(), False}:
            for count in (800, 48000, 144151):
                x = (.4 * np.sin(2*np.pi*440*np.arange(count)/sound.RATE)).astype("f").repeat(2).reshape(-1, 2)
                with self.subTest(apple=apple, count=count), patch("framx.sound._apples_encoder", return_value=apple):
                    subprocess.run([media.ffmpeg(), "-v", "error", "-y", "-f", "f32le", "-ar", "48000", "-ac", "2", "-i", "-",
                                    *sound.aac(count), str(self.out)], input=x.tobytes(), check=True)
                    heard = sound.decode(self.out)
                    self.assertEqual(len(heard), count)
                    self.assertLess(np.abs(heard - x)[200:-200].max(), .1)

    def test_reject_contradictions_and_all_silence(self):
        for raw in ([], 1, {"threshold_db":3}, {"ms":300}, {"padding":False}, {"min_silence":0}):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                audio_edit.silence_settings(raw)
        subprocess.run([media.ffmpeg(), "-v","error","-f","lavfi","-i","anullsrc=r=48000:d=3",
                        str(self.original)],check=True)
        for kwargs in ({"remove_silence":True},{"remove_silence":True,"max_pause":.2},{"voice_clean":"yes"}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                headless.edit_video(self.out.with_suffix(".wav"),video=self.original,**kwargs)
        self.assertFalse(self.out.with_suffix(".wav").exists())
