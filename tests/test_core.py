"""Real-media tests for timeline normalization, rendering, audio mixing, and edit planning."""
import unittest

from vidx import edit, media, render, sound, timeline
from tests.helpers import IsolatedTestCase, make_index, make_music, make_video, sample_words


class TestCorePipeline(IsolatedTestCase):

    def test_timeline_render_exact_frames_overlays_and_audio(self):
        src = make_video(self.media_dir / "talk.mp4", duration=3.0, size="640x360", fps=30)
        make_index(src, sample_words())
        bed = make_music(self.media_dir / "bed.wav", duration=5.0, bpm=120)
        out = self.root / "out.mp4"

        tl = {
            "size": "640x360",
            "fps": 30,
            "captions": True,
            "loudness": -14,
            "video": [
                {"source": str(src), "in": 0.20, "out": 1.25},
                {"source": str(src), "in": 1.55, "out": 2.75, "transition": {"type": "fade", "duration": 0.3}},
                {"title": ["Ada Lovelace", "1843"], "duration": 1.0, "background": "blur"},
            ],
            "overlays": [
                {"text": "Opening note", "start": 0.1, "end": 1.0, "position": "top", "background": "#000000AA"},
            ],
            "audio": [
                {"source": str(bed), "in": 0.0, "under": 18, "duck": True, "fade_out": 0.5},
            ],
        }
        res = render.render_timeline(tl, out)
        self.assertTrue(out.is_file())
        self.assertTrue(out.with_suffix(".srt").is_file())
        info = media.probe(out)
        self.assertEqual((info["width"], info["height"]), (640, 360))
        # 1.05 + 1.20 - 0.30 (fade overlap) + 1.00 = 2.95 s
        self.assertAlmostEqual(info["duration"], 2.95, delta=0.08)
        self.assertGreater(res["captions"], 0)
        self.assertIsNotNone(res["sound"]["loudness"])
        self.assertLessEqual(res["sound"]["peak"], -0.9)

    def test_render_fit_blur_sets_dimensions_and_record(self):
        src = make_video(self.media_dir / "wide.mp4", duration=2.0, size="640x360", fps=30)
        out = self.root / "blur.mp4"
        res = render.render_timeline({
            "size": "360x640",
            "fps": 30,
            "fit": "blur",
            "captions": False,
            "video": [{"source": str(src), "in": 0.0, "out": 1.5}],
        }, out)
        info = media.probe(out)
        self.assertEqual((info["width"], info["height"]), (360, 640))
        self.assertAlmostEqual(res["duration"], 1.5, delta=0.08)

    def test_render_zoom_with_follow_focus(self):
        """Regression test for render.py:246 crashing when zoom is combined with focus='follow'."""
        src = make_video(self.media_dir / "wide.mp4", duration=2.0, size="640x360", fps=30)
        out = self.root / "zoom-follow.mp4"
        res = render.render_timeline({
            "size": "360x640",
            "fps": 30,
            "captions": False,
            "video": [{"source": str(src), "in": 0.0, "out": 1.2, "zoom": [1.0, 1.12]}],
        }, out)
        info = media.probe(out)
        self.assertEqual((info["width"], info["height"]), (360, 640))
        self.assertAlmostEqual(res["duration"], 1.2, delta=0.08)

    def test_timeline_snap_to_beats(self):
        src = make_video(self.media_dir / "broll.mp4", duration=4.0, size="640x360", fps=30, silent=True)
        bed = make_music(self.media_dir / "beat.wav", duration=6.0, bpm=120)
        m = sound.music(bed)
        self.assertIsNotNone(m["tempo"])
        self.assertAlmostEqual(m["tempo"], 120.0, delta=2.0)
        n = timeline.normalize({
            "size": "640x360",
            "fps": 30,
            "snap": "beats",
            "video": [
                {"source": str(src), "in": 0.0, "out": 1.12, "mute": True},
                {"source": str(src), "in": 1.5, "out": 2.65, "mute": True},
                {"source": str(src), "in": 2.8, "out": 3.8, "mute": True},
            ],
            "audio": [{"source": str(bed), "in": 0.0}],
        })
        self.assertIsNotNone(n["snap"])
        self.assertGreaterEqual(len(n["snap"]["moved"]), 1)
        spans = timeline.times(n)
        for _, cut_t in spans[:-1]:
            nearest_beat = min(m["beats"], key=lambda b: abs(b - cut_t))
            self.assertLessEqual(abs(cut_t - nearest_beat), 1 / 30 + 0.01)

    def test_edit_plan_and_cjk_captions(self):
        src = make_video(self.media_dir / "talk.mp4", duration=3.0, size="640x360", fps=30)
        idx = make_index(src, sample_words())
        # Rough cut ending right inside "world." (0.66..1.12) must snap outside word sound.
        p = edit.plan(idx, [[0.35, 0.90]], sentences=True)
        s, e = p["cuts"][0]
        self.assertLessEqual(s, 0.28)
        self.assertGreaterEqual(e, 1.12)
        self.assertEqual(p["problems"], [])

        # CJK captions break by character width and strip trailing Chinese punctuation.
        cjk = [{"w": ch, "s": i * 0.2, "e": (i + 1) * 0.2}
               for i, ch in enumerate("今天我们来聊聊如何把长视频剪得更好看，并且保持节奏。")]
        cues = edit.captions([(cjk, 0.0, 6.0, 0.0, 1.0)], max_chars=20)
        self.assertGreaterEqual(len(cues), 2)
        for _, _, text in cues:
            self.assertFalse(text.endswith(("，", "。")))
            self.assertLessEqual(edit.width(text), 24)

    def test_render_guards_symlink_overwrite_consecutive_titles_gif_and_stale_srt(self):
        import json
        import subprocess
        src = make_video(self.media_dir / "talk.mp4", duration=3.0, size="640x360", fps=30)
        make_index(src, sample_words())
        link = self.root / "alias.mp4"
        link.symlink_to(src)
        with self.assertRaisesRegex(ValueError, "overwrite"):
            render.render_timeline({"video": [{"source": str(link), "in": 0.0, "out": 1.0}], "captions": False}, src)

        # Consecutive blurred title cards and animated GIF clip + overlay render cleanly.
        gif = self.media_dir / "anim.gif"
        subprocess.run([media.ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=64x64:d=0.6:r=5", str(gif)],
                       check=True)
        out = self.root / "combo.mp4"
        res = render.render_timeline({
            "size": "640x360", "fps": 30, "captions": True,
            "video": [
                {"source": str(src), "in": 0.13, "out": 1.27},
                {"image": str(gif), "duration": 0.6},
                {"title": ["Part 1"], "duration": 0.6, "background": "blur"},
                {"title": ["Part 2"], "duration": 0.6, "background": "blur"},
            ],
            "overlays": [
                {"text": "Top header", "start": 0.0, "end": 1.0, "position": "top"},
                {"text": "Bottom note", "start": 0.2, "end": 0.8, "position": "bottom"},
                {"image": str(gif), "start": 0.1, "end": 0.6, "box": [0.7, 0.1, 0.2, 0.2]},
            ],
        }, out)
        self.assertTrue(out.is_file())
        self.assertTrue(out.with_suffix(".srt").is_file())
        rec = json.loads(render.record_path(out).read_text())
        # Top header is excluded from OCR-masking text_spans; bottom overlay + two title cards remain.
        self.assertNotIn([0.0, 1.0], rec["text_spans"])
        self.assertIn([0.2, 0.8], rec["text_spans"])
        self.assertGreater(res["captions"], 0)

        # Re-rendering the same output without captions removes the stale .srt sidecar.
        render.render_timeline({"size": "640x360", "fps": 30, "captions": False,
                                "video": [{"source": str(src), "in": 0.13, "out": 1.27}]}, out)
        self.assertFalse(out.with_suffix(".srt").exists())

    def test_timeline_one_frame_clamp_and_snap_transition_room(self):
        src = make_video(self.media_dir / "broll.mp4", duration=4.0, size="640x360", fps=30, silent=True)
        bed = make_music(self.media_dir / "beat.wav", duration=6.0, bpm=120)
        # Ultra-short clip clamped to 1 frame must not overlap the following clip.
        n = timeline.normalize({
            "size": "640x360", "fps": 30,
            "video": [
                {"source": str(src), "in": 0.0, "out": 0.02, "speed": 2},
                {"source": str(src), "in": 0.5, "out": 1.0},
            ],
        })
        self.assertGreaterEqual(n["video"][1]["start"], n["video"][0]["start"] + n["video"][0]["frames"])

        # Beat snapping with adjacent transitions keeps enough frames for both transitions.
        n2 = timeline.normalize({
            "size": "640x360", "fps": 30, "snap": "beats",
            "video": [
                {"source": str(src), "in": 0.0, "out": 0.9},
                {"source": str(src), "in": 1.0, "out": 1.85, "transition": {"type": "fade", "duration": 0.4}},
                {"source": str(src), "in": 2.0, "out": 3.0, "transition": {"type": "fade", "duration": 0.4}},
            ],
            "audio": [{"source": str(bed), "in": 0.0}],
        })
        self.assertEqual(len(n2["video"]), 3)

        # Schema guards reject degenerate dimensions, invalid fps, and non-list/non-dict shapes cleanly.
        for bad in (
            {"size": "10x10", "video": [{"color": "#000000", "duration": 1}]},
            {"size": "320x240", "fps": 0, "video": [{"color": "#000000", "duration": 1}]},
            {"size": "320x240", "video": [{"color": "#000000", "duration": 1, "focus": "bad"}]},
            {"size": "320x240", "video": [{"color": "#000000", "duration": 1, "zoom": "bad"}]},
            {"size": "320x240", "video": [{"color": "#000000", "duration": 1, "look": "bad"}]},
            {"size": "320x240", "video": [{"color": "#000000", "duration": 1}, {"color": "#111111", "duration": 1, "transition": 123}]},
        ):
            with self.assertRaises(ValueError):
                timeline.normalize(bad)
        ntsc = timeline.normalize({"size": "320x240", "fps": 29.97, "video": [{"color": "#000000", "duration": 1}]})
        self.assertEqual(ntsc["fps"], "30000/1001")

    def test_edit_fit_captions_clipped_edges_and_fix_ties(self):
        src = make_video(self.media_dir / "talk.mp4", duration=3.0, size="640x360", fps=30)
        tied = [
            {"w": "One", "s": 1.001, "e": 1.003, "on": 0.98, "off": 1.02, "cut_after": 1.03, "cut_db": -60.0, "p": 0.9},
            {"w": "two.", "s": 1.004, "e": 1.40, "on": 1.00, "off": 1.45, "cut_after": 1.50, "cut_db": -60.0, "p": 0.9},
            {"w": "End.", "s": 2.40, "e": 2.80, "on": 2.38, "off": 2.85, "cut_after": 2.95, "cut_db": -60.0, "p": 0.9},
        ]
        idx = make_index(src, tied)
        # Fixing two words with identical :.2f start times updates both independently and in memory.
        idx.fix(0, "First")
        idx.fix(1, "second.")
        self.assertEqual([w["w"] for w in idx.words[:2]], ["First", "second."])
        reloaded = edit.Index(src)
        self.assertEqual([w["w"] for w in reloaded.words[:2]], ["First", "second."])

        # fit() never expands the last cut past video duration.
        fitted = edit.fit(idx, [[2.30, 2.90]], target=5.0)
        self.assertLessEqual(fitted[0][1], idx.meta["duration"] + 1e-6)

        # clipped_edges catches an edge slicing a word even when no word midpoint lies inside the cut.
        self.assertTrue(edit.clipped_edges(idx, 1.30, 1.38))
        # check() flags reversed and out-of-bounds cuts.
        self.assertTrue(any("end must come after start" in p for p in edit.check(idx, [[2.0, 1.0]])))
        self.assertTrue(any("outside" in p for p in edit.check(idx, [[2.3, 4.5]])))

        # Dense captions never overlap and stay inside their segment stop.
        dense = [
            {"w": "Hi.", "s": 0.0, "e": 0.05},
            {"w": "Now.", "s": 0.12, "e": 0.18},
            {"w": "Late.", "s": 0.55, "e": 0.60, "on": 0.48, "off": 0.52},
        ]
        cues = edit.captions([(dense, 0.0, 0.5, 0.0, 1.0)])
        self.assertEqual(len(cues), 2)
        self.assertLess(cues[0][0], cues[0][1])
        self.assertLess(cues[0][1], cues[1][0])
        self.assertLessEqual(cues[-1][1], 0.5)

    def test_media_follow_sound_index_capcheck_lessons_edge_cases(self):
        import subprocess
        import numpy as np
        from vidx import capcheck, follow, index, lessons, voice

        # C1: capcheck.listen_tool compiles via compile_swift without NameError.
        exe = capcheck.listen_tool()
        self.assertTrue(exe.endswith("/listen"))

        # H13/M8: silent/no-audio video and title-only check_video succeed cleanly.
        no_audio = self.media_dir / "muted.mp4"
        subprocess.run([media.ffmpeg(), "-v", "error", "-y", "-f", "lavfi",
                        "-i", "color=c=0x112233:s=320x240:r=15:d=1.0",
                        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-an", str(no_audio)], check=True)
        self.assertEqual(capcheck.sound_problems(no_audio, None), [])
        self.assertEqual(capcheck.sound_report(no_audio, None), ["sound: the video has no sound"])
        title_out = self.root / "title-only.mp4"
        render.render_timeline({"size": "320x240", "fps": 15, "captions": False,
                                "video": [{"title": ["Hello"], "duration": 1.0, "background": "#101014"}]}, title_out)
        chk = capcheck.check_video(title_out)
        self.assertEqual(chk["findings"], [])

        # H14: capcheck.tokens preserves non-Latin scripts while keeping Latin normalization.
        self.assertEqual(capcheck.tokens("안녕하세요 세계"), ["안녕하세요", "세계"])
        self.assertEqual(capcheck.tokens("Привет, мир!"), ["привет", "мир"])
        self.assertEqual(capcheck.tokens("you re colour stigmatising café"), ["you", "are", "color", "stigmatizing", "cafe"])

        # M8: lessons.kind matches contractions and lessons.note excludes the current video.
        self.assertEqual(lessons.kind('the edge at 1.20 cuts into "don\'t", which sounds from 1.1 to 1.4'), "clipped_word")
        v1, v2 = self.root / "v1.mp4", self.root / "v2.mp4"
        lessons.log(v1, ["dead air: silent for 2.5 s"], "LinkedIn reel")
        lessons.log(v2, ["dead air: silent for 3.0 s"], "LinkedIn reel")
        self.assertIsNotNone(lessons.note(["dead air: silent for 2.5 s"], exclude=self.root / "v3.mp4"))
        self.assertIsNone(lessons.note(["dead air: silent for 2.5 s"], exclude=v2))

        # H17/H20: follow.expr avoids /0.000; duck_curve ducks at t=0; silent music cache has no NaN.
        expr = follow.expr([(0.0, 0.2), (0.0004, 0.8), (0.5, 0.5)])
        self.assertNotIn("/0.000", expr)
        speech = np.full((sound.RATE, 2), 0.25, dtype=np.float32)
        curve = sound.duck_curve(speech, 12.0, 0.15, 0.6)
        self.assertLess(float(curve[0]), 0.5)
        silent_wav = make_music(self.media_dir / "quiet.wav", duration=2.0, bpm=120)
        import wave
        with wave.open(str(silent_wav), "wb") as wf:
            wf.setnchannels(2)
            wf.setsampwidth(2)
            wf.setframerate(sound.RATE)
            wf.writeframes(np.zeros((sound.RATE * 2, 2), dtype=np.int16).tobytes())
        qm = sound.music(silent_wav)
        self.assertIsNone(qm["tempo"])

        # H19: index.vote preserves multi-token words; index.correct keeps exact targets.
        ws = [
            {"w": "The", "s": 0.0, "e": 0.2, "p": 0.9},
            {"w": "1.5", "s": 0.2, "e": 0.5, "p": 0.9},
            {"w": "co-founder", "s": 0.5, "e": 0.9, "p": 0.9},
        ]
        ws_b = [
            {"w": "The", "s": 0.0, "e": 0.2, "p": 0.9},
            {"w": "1.6", "s": 0.2, "e": 0.5, "p": 0.9},
            {"w": "co-founder", "s": 0.5, "e": 0.9, "p": 0.9},
        ]
        voted_a, _ = index.vote(ws, ws_b, lambda spans: ["The 1.5 co-founder"] * len(spans))
        self.assertEqual([w["w"] for w in voted_a], ["The", "1.5", "co-founder"])
        voted_b, _ = index.vote(ws, ws_b, lambda spans: ["The 1.6 co-founder"] * len(spans))
        self.assertEqual([w["w"] for w in voted_b], ["The", "1.6", "co-founder"])
        ws2 = [{"w": "OpenAL", "s": 0.0, "e": 0.3, "p": 0.8}]
        corrected, changes = index.correct(ws2, index.name_targets(["OpenAI", "OpenAL"], set()), set())
        self.assertEqual(changes, [])
        self.assertEqual(corrected[0]["w"], "OpenAL")

        # H21: voice.narrate accepts lines starting with '-'.
        wav_out = self.root / "dash.wav"
        nar = voice.narrate("- Hello there.", wav_out)
        self.assertTrue(wav_out.is_file())
        self.assertGreater(nar["duration"], 0.1)


if __name__ == "__main__":
    unittest.main()
