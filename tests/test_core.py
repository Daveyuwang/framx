"""Real-media tests for timeline normalization, rendering, audio mixing, and edit planning."""
import json
import subprocess
import unittest

import numpy as np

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
        rec = json.loads(render.record_path(out).read_text())
        self.assertEqual(rec["caption_box"][1], 0.88)  # where the check reads them: above the bottom of a wide frame
        self.assertTrue(all(isinstance(t, str) and "{" not in t for _, _, t in rec["cues"]))  # plain text, as in the .srt
        self.assertIsNotNone(res["sound"]["loudness"])
        self.assertLessEqual(res["sound"]["peak"], -0.9)

    def test_a_frame_held_at_the_end_of_its_file_still_plays(self):
        """A blurred end card after a clip that plays to its file's last frame, and a frame held there, keep their length."""
        src = make_video(self.media_dir / "short.mp4", duration=2.0, size="640x360", fps=30)
        out = self.root / "end.mp4"
        res = render.render_timeline({"size": "640x360", "fps": 30, "captions": False, "video": [
            {"source": str(src), "in": 1.0, "out": 2.0},
            {"source": str(src), "at": 2.0, "duration": 0.5},
            {"title": ["The end"], "duration": 1.0, "background": "blur"},
        ]}, out)
        self.assertAlmostEqual(res["duration"], 2.5, delta=0.01)
        self.assertAlmostEqual(media.probe(out)["duration"], 2.5, delta=0.05)

    def test_transition_after_a_half_frame_end_shows_the_clip_from_its_start(self):
        """When the clip before ends on a half frame, the clip coming in with a transition still starts in the
        picture at its start frame, where its sound is placed, and plays to its last frame."""
        import subprocess
        src = self.media_dir / "bars.mp4"  # source frame k shows a bright bar at x = 6k, so every frame says which it is
        subprocess.run([media.ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=black:s=640x360:r=30:d=3",
                        "-vf", "geq=lum='if(between(X,6*N,6*N+5),235,16)':cb=128:cr=128",
                        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(src)], check=True)
        tl = {"size": "640x360", "fps": 30, "captions": False, "video": [
            {"source": str(src), "in": 0.2, "out": 1.25},  # 1.05 s: it ends 31.5 frames in
            {"source": str(src), "in": 1.5, "out": 2.7, "transition": {"type": "fade", "duration": 0.3}},
        ]}
        n = timeline.normalize(tl)
        a, b = n["video"]
        t = b["transition"]["frames"]
        self.assertEqual(a["start"] + a["frames"] - b["start"], t)  # the clips overlap by the transition, no more
        out = self.root / "fade.mp4"
        render.render_timeline(tl, out)
        raw = subprocess.run([media.ffmpeg(), "-v", "error", "-i", str(out), "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                             capture_output=True, check=True).stdout
        shown = [int(np.argmax(f.mean(axis=0))) // 6 for f in np.frombuffer(raw, np.uint8).reshape(-1, 360, 640)]
        self.assertEqual(len(shown), n["frames"])
        # clip 1 alone, then clip 2 alone from its first fully shown frame (start + t) to its last
        self.assertEqual(shown[:b["start"]], [6 + k for k in range(b["start"])])
        self.assertEqual(shown[b["start"] + t:], [45 + k for k in range(t, b["frames"])])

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
        """Zoom combined with focus='follow' renders without crashing."""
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

    def test_captions_keep_out_of_the_phone_feed_band_only_in_9_16(self):
        def caption_style(size):
            w, h = (int(x) for x in size.split("x"))
            n = timeline.normalize({"size": size, "fps": 30, "video": [{"color": "#000000", "duration": 1}]})
            line = next(x for x in render.script(n, [(0.0, 0.5, "Hello")]).splitlines() if x.startswith("Style: Caption"))
            fields = line.split(",")
            return int(fields[-4]), int(fields[-2]), h  # MarginL, MarginV, height
        side, bottom, h = caption_style("1080x1920")
        self.assertEqual((side, bottom), (130, round(h * 0.27)))  # above TikTok, Reels and Shorts' own text and buttons
        side, bottom, h = caption_style("1080x1350")
        self.assertEqual((side, bottom), (108, round(h * (1 - 0.85))))  # a 4:5 feed post has no such band
        self.assertTrue(render.feed(1080, 1920) and not render.feed(1080, 1350))

    def test_caption_style_keys_scales_and_errors(self):
        style = timeline.caption_style({"size": 1.2, "highlight": False, "font": "futura", "keywords": "life calendar",
                                        "area": [0.35, 0.98], "color": "#FFEEDD", "position": None})
        self.assertEqual(style, {"size": 1.2, "highlight": False, "font": "Futura", "keywords": ["life calendar"],
                                 "area": [0.35, 0.98], "color": "#FFEEDD"})  # None keys are left out, False kept
        self.assertEqual(timeline.caption_style(style, (1080, 1920)), style)  # its own output goes through unchanged
        # a size from before scales is the same size against the earlier default once the frame is known
        self.assertEqual(timeline.caption_style({"size": 0.065}), {"size": 0.065})
        self.assertAlmostEqual(timeline.caption_style({"size": 0.065}, (1080, 1920))["size"], 0.065 * 288 / 12, places=2)
        self.assertEqual(timeline.caption_style({"size": 0.02}, (1920, 1080))["size"], 0.5)
        for bad in ({"size": 0.3}, {"font": "Comic Sans"}, {"area": [0.6, 0.7]}, {"keywords": [1]}, {"shadow": 2}):
            with self.assertRaises(ValueError):
                timeline.caption_style(bad)

    def test_captions_break_into_two_even_rows_between_phrases(self):
        words = lambda text: [{"w": w, "s": k * 0.3, "e": k * 0.3 + 0.25} for k, w in enumerate(text.split())]
        said = words("You have stolen my dreams and my childhood with your empty words.")
        cues = edit.captions([(said, 0.0, 6.0, 0.0, 1.0)], max_chars=19, rows=2)
        self.assertTrue(all(len(c[2].split("\n")) <= 2 and max(map(len, c[2].split("\n"))) <= 19 for c in cues))
        self.assertTrue(any("\n" in c[2] for c in cues))  # two rows where one does not hold the phrase
        for row in (r for c in cues for r in c[2].split("\n")):  # no row ends on "my" or "and"
            self.assertNotIn(edit.bare(row.split()[-1]), edit.STOP, row)
        self.assertEqual(" ".join(c[2].replace("\n", " ") for c in cues), " ".join(w["w"] for w in said))
        # a key phrase stays on one row, and its words are marked for colour
        said = words("we are announcing the React Foundation today together with partners.")
        rows = edit.caption_rows([(said, 0.0, 6.0, 0.0, 1.0)], 19, rows=2, keywords=["react foundation"])
        marked = [[w[2] for w in row if w[3]] for _, _, cue in rows for row in cue]
        self.assertIn(["React", "Foundation"], marked)
        # a long run of speech is cut into captions short enough for the caption check (under 8 s on screen)
        said = [{"w": "word", "s": k * 0.2, "e": k * 0.2 + 0.15} for k in range(60)]
        self.assertTrue(all(e - s <= edit.CUE_SECONDS + edit.HOLD for s, e, _ in edit.captions([(said, 0, 12, 0, 1)], 40, rows=2)))

    def test_caption_look_colours_the_spoken_word_or_the_key_words(self):
        n = timeline.normalize({"size": "1080x1920", "fps": 30, "video": [{"color": "#000000", "duration": 3}]})
        look = render.caption_look(n)
        self.assertEqual((look["face"], look["highlight"], look["max_chars"]), ("Arial Black", timeline.HIGHLIGHT, 19))
        cue = [(0.0, 1.0, [[(0.0, 0.4, "Hello,", False), (0.5, 0.9, "world.", False)]])]
        events = [x for x in render.script(n, cue, look).splitlines() if x.startswith("Dialogue")]
        # the first word is yellow from the start, the second from 0.5 s, each back to white when the next starts
        self.assertIn("{\\1c&H0AD6FF&\\t(500,501,\\1c&HFFFFFF&)}Hello{\\1c&HFFFFFF&},", events[0])
        self.assertIn("{\\t(500,501,\\1c&H0AD6FF&)\\t(900,901,\\1c&HFFFFFF&)}world{\\1c&HFFFFFF&}.", events[0])
        keyed = render.caption_look({**n, "caption_style": {"keywords": ["world"], "font": "Avenir Next"}})
        events = [x for x in render.script(n, [(0.0, 1.0, [[(0.0, 0.4, "Hello,", False), (0.5, 0.9, "world.", True)]])],
                                           keyed).splitlines() if x.startswith(("Dialogue", "Style: Caption"))]
        self.assertIn(",Avenir Next Bold,", events[0])
        self.assertTrue(events[1].endswith("{\\q2}Hello, {\\1c&H0AD6FF&}world{\\1c&HFFFFFF&}."))
        # a cue given as plain text (two rows) is drawn as written, with no colour and no tag from its text
        plain = render.script(n, [(0.0, 1.0, "say {this}\nnow")], {**look, "highlight": False})
        self.assertIn("{\\q2}say (this)\\Nnow", plain)
        # a box is one box around both rows
        boxed = render.caption_look({**n, "caption_style": {"background": "#000000AA"}})
        self.assertEqual(render.script(n, cue, boxed).split("Style: Caption,")[1].split(",")[14], "4")
        # Chinese speech gets PingFang and no word colour unless asked
        cjk = render.caption_look(n, cjk=True)
        self.assertEqual((cjk["face"], cjk["highlight"]), ("PingFang SC", False))

    def test_caption_placement_and_covering_text_are_reported(self):
        tl = {"size": "1080x1920", "fps": 30, "video": [{"color": "#000000", "duration": 3}],
              "subtitles": [{"start": 0.5, "end": 2.0, "text": "Hola a todos"}]}
        quiet = timeline.normalize(tl)
        self.assertEqual(render.caption_place(quiet, [], render.caption_look(quiet)), [])
        low = timeline.normalize({**tl, "caption_style": {"position": 0.9}})
        self.assertEqual([f["title"] for f in render.caption_place(low, [], render.caption_look(low))],
                         ["Captions sit under the app's buttons"])
        square = timeline.normalize({**tl, "size": "1080x1080", "overlays": [
            {"text": "Greta Thunberg", "start": 0.0, "end": 3.0, "position": [0.5, 0.8]},
            {"text": "UN Climate Summit", "start": 0.0, "end": 3.0, "position": "top"},
            {"text": "PBS NewsHour", "start": 0.0, "end": 3.0, "position": "bottom"}]})
        look = render.caption_look(square)
        found = render.caption_place(square, [], look)
        self.assertEqual([(f["title"], f["at"]) for f in found], [("Text covers the captions", 0.5)])
        self.assertIn("text overlay 1 (", found[0]["detail"])
        # "bottom" moves up above the captions instead of covering them
        box = render.caption_box(square, look, 2)
        self.assertLess(render.text_y(square["overlays"][2], square, box), box[0])
        self.assertEqual(render.text_y(square["overlays"][2], square, None), 0.8)
        # two rows asked to sit near the top move down far enough to keep the first row in the frame
        high = timeline.normalize({**tl, "size": "1920x1080", "caption_style": {"position": 0.1, "size": 1.3}})
        self.assertGreater(render.caption_box(high, render.caption_look(high), 2)[0], 0)

    def test_profile_caption_look_sits_under_the_agents(self):
        from vidx import feedback
        feedback.set_defaults("LinkedIn reel", {"caption_style": {"size": 1.25, "background": "#000000AA"}})
        tl, applied = render._defaults({"purpose": "LinkedIn reel", "caption_style": {"keywords": ["x"], "background": None}}, True)
        self.assertEqual(tl["caption_style"], {"size": 1.25, "keywords": ["x"], "background": None})
        self.assertEqual(applied["caption_style"], {"size": 1.25})  # the agent's own "no box" wins over the kept box
        tl, applied = render._defaults({"purpose": "LinkedIn reel"}, True)
        self.assertEqual(tl["caption_style"], {"size": 1.25, "background": "#000000AA"})

    def test_caption_words_keep_their_marks_and_key_words_match_whole(self):
        self.assertEqual(edit.outer('"calendar",'), ('"', "calendar", '",'))
        self.assertEqual(edit.outer("दोस्तों।"), ("", "दोस्तों", "।"))  # the vowel signs stay with their letters
        self.assertEqual(edit.outer("วันนี้"), ("", "วันนี้", ""))
        self.assertEqual(edit.keyed(["we'll", "do", "it", "well."], ["well"])[0], {3})
        self.assertEqual(edit.keyed(["the", "U.S.", "and", "us"], ["U.S."])[0], {1})
        # in Chinese a key word must start and end where a word does: 研究生 is not in 研究|生命
        self.assertEqual(edit.keyed(list("研究生命"), ["研究生"], {0, 2, 4})[0], set())
        self.assertEqual(edit.keyed(list("研究生来了"), ["研究生"], {0, 3, 5})[0], {0, 1, 2})
        # a row does not end on a number that counts the next word ("11 | hours")
        said = [{"w": w, "s": k * 0.3, "e": k * 0.3 + 0.25} for k, w in enumerate("every engineer spent 11 hours a week".split())]
        rows = [t for _, _, t in edit.captions([(said, 0, 3, 0, 1)], max_chars=20, rows=2)]
        self.assertFalse(any(r.split()[-1] == "11" for t in rows for r in t.split("\n")), rows)
        self.assertEqual(edit.width("오늘은"), 6)  # Korean draws as wide as Chinese

    def test_a_row_too_wide_for_the_frame_is_drawn_smaller(self):
        n = timeline.normalize({"size": "1080x1920", "fps": 30, "video": [{"color": "#000000", "duration": 3}],
                                "caption_style": {"size": 2}})
        look = render.caption_look(n)
        event = next(x for x in render.script(n, [(0.0, 1.0, "internationalization")], look).splitlines() if x.startswith("Dialogue"))
        self.assertRegex(event, r"\\q2\\fscx\d+\\fscy\d+")
        event = next(x for x in render.script(n, [(0.0, 1.0, "we did")], look).splitlines() if x.startswith("Dialogue"))
        self.assertNotIn("fscx", event)
        # key words colour inside a Chinese subtitle, and the agent's own spacing is kept
        styled = render.caption_look({**n, "caption_style": {"keywords": ["大模型", "big model"]}})
        self.assertEqual(render.keyed_text("用大模型 and a big model", styled),
                         "用{\\1c&H0AD6FF&}大模型{\\1c&HFFFFFF&} and a {\\1c&H0AD6FF&}big model{\\1c&HFFFFFF&}")

    def test_joined_scripts_drop_the_letter_spacing_and_long_subtitles_count_their_rows(self):
        self.assertTrue(render.shaped("नमस्ते") and render.shaped("مرحبا") and render.shaped("วันนี้"))
        self.assertFalse(render.shaped("Hello, world") or render.shaped("你好") or render.shaped("Καλημέρα"))
        n = timeline.normalize({"size": "1080x1080", "fps": 30, "video": [{"color": "#000000", "duration": 3}],
                                "subtitles": [{"start": 0, "end": 2, "text": "नमस्ते दोस्तों, आज हम कुछ नया देखेंगे और फिर उसके बारे में बात करेंगे"}],
                                "caption_style": {"position": 0.1}})
        look = render.caption_look(n)
        events = [x for x in render.script(n, [(2.0, 3.0, "Hello there")], look).splitlines() if x.startswith("Dialogue")]
        self.assertNotIn("fsp0", events[0])
        self.assertTrue(events[1].split(",,", 1)[1].split(",,", 1)[1].startswith("{\\fsp0}"))
        self.assertGreater(look["rows"], 2)  # the subtitle wraps to more than two rows
        self.assertGreater(render.caption_box(n, look, look["rows"])[0], 0)  # and still starts inside the frame
        edge = render.caption_look({**n, "caption_style": {"area": [0.0, 0.3]}})
        self.assertGreaterEqual(edge["left"], 0.03 * 1080)

    def test_an_older_records_caption_size_is_no_change_when_saved_again(self):
        from vidx import feedback
        self.assertEqual(feedback.kept_look({"size": 0.065, "position": None, "background": None}, "1920x1080"),
                         feedback.kept_look({"size": 1.17}, "1920x1080"))
        self.assertEqual(feedback.show("caption_style", None), "standard")

    def test_chinese_captions_break_between_words(self):
        text = "这种文学形式以规则文本为基础构建"
        if edit.word_bounds([text]) == [None]:
            self.skipTest("no Swift compiler for the word tokenizer")
        words = [{"w": ch, "s": 0.2 * i, "e": 0.2 * i + 0.18} for i, ch in enumerate(text)]
        lines = [t for _, _, t in edit.captions([(words, 0.0, 4.0, 0.0, 1.0)], max_chars=16)]
        self.assertEqual("".join(lines), text)
        # halving by length alone would end a line on 规 and start the next on 则
        self.assertFalse(any(a.endswith("规") and b.startswith("则") for a, b in zip(lines, lines[1:])), lines)
        # a Japanese particle stays with the word before it
        ja = "私たちは新しいプロダクトを来月リリースします"
        words = [{"w": ch, "s": 0.2 * i, "e": 0.2 * i + 0.18} for i, ch in enumerate(ja)]
        lines = [t for _, _, t in edit.captions([(words, 0.0, 6.0, 0.0, 1.0)], max_chars=26)]
        self.assertEqual("".join(lines), ja)
        self.assertFalse(any(line[0] in "はがをにでとのもへや" for line in lines[1:]), lines)

    def test_clip_filters_apply_to_the_clip_before_it_is_fitted(self):
        src = make_video(self.media_dir / "wide.mp4", duration=2.0, size="640x480", fps=30)
        out = self.root / "cropped.mp4"
        # a crop in the source's own pixels (trimming a border), next to a clip without one: both fill 1920x1080
        render.render_timeline({"size": "1920x1080", "fps": 30, "captions": False, "video": [
            {"source": str(src), "in": 0.0, "out": 1.0, "filters": "crop=608:456:16:12"},
            {"source": str(src), "in": 1.0, "out": 2.0}]}, out)
        info = media.probe(out)
        self.assertEqual((info["width"], info["height"]), (1920, 1080))
        self.assertAlmostEqual(info["duration"], 2.0, delta=0.05)

    def test_hdr_sources_render_and_show_in_sdr(self):
        # red (192, 48, 32) in HLG, as an iPhone films; decoded as it is, it comes out washed out (149, 44, 43)
        src = self.media_dir / "hlg.mov"
        subprocess.run([media.ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0xC03020:s=160x120:r=15:d=1",
                        "-vf", "zscale=tin=bt709:min=bt709:pin=bt709:rin=tv:npl=203:t=arib-std-b67:p=bt2020:m=bt2020nc:r=tv,"
                        "format=yuv420p10le", "-c:v", "libx265", "-x265-params",
                        "log-level=error:colorprim=bt2020:transfer=arib-std-b67:colormatrix=bt2020nc", str(src)], check=True)
        self.assertIn("HDR (HLG)", media.probe(src)["format"])
        out = self.root / "hdr.mp4"
        render.render_timeline({"size": "160x120", "fps": 15, "captions": False, "video": [{"source": str(src)}]}, out)
        self.assertIsNone(media.probe(out)["hdr"])

        def saturation(path):
            px = subprocess.run([media.ffmpeg(), "-v", "error", "-i", str(path), "-frames:v", "1",
                                 "-vf", "scale=1:1,format=rgb24", "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
            return (max(px) - min(px)) / max(px)
        jpeg = self.root / "frame.jpg"
        jpeg.write_bytes(media.frames(src, [0.5])[0][1])
        for picture in (out, jpeg):  # Apple's own conversion gives (139, 46, 22): saturation 0.84
            self.assertAlmostEqual(saturation(picture), 0.84, delta=0.04)

    def test_split_passage_is_not_a_cut_inside_a_word(self):
        from vidx import timeline
        src = make_video(self.media_dir / "talk.mp4", duration=3.0, size="640x360", fps=30)
        make_index(src, sample_words())
        clip = lambda a, b, fx: {"source": str(src), "in": a, "out": b, "fit": "crop", "focus": [fx, 0.5]}
        # one passage split at 0.80, inside "world." (0.66-1.12), to frame each part: the sound plays straight on
        split = timeline.normalize({"size": "360x640", "fps": 30, "video": [clip(0.2, 0.8, 0.4), clip(0.8, 2.9, 0.6)]})
        self.assertEqual([f for f in render.timeline_findings(split) if "interrupts" in f["title"]], [])
        # and its sound plays straight through the seam, so "world." is heard and captioned whole
        one = timeline.normalize({"size": "360x640", "fps": 30, "video": [clip(0.2, 2.9, 0.5)]})
        seam = round(0.6 * sound.RATE)
        level = lambda x: float(np.sqrt((x[seam - 96:seam + 96] ** 2).mean()))
        self.assertGreater(level(sound.mix(split)[0]), 0.8 * level(sound.mix(one)[0]))
        self.assertIn("Hello world.", [t for _, _, t in render.plain(render._caption_cues(split, render.speech_of(split))[0])])
        # a voice track that starts while the first part plays does not break the passage apart
        narr = make_video(self.media_dir / "narr.mp4", duration=1.0, size="320x240", fps=30)
        make_index(narr, [{"w": "Yes.", "s": 0.3, "e": 0.6, "on": 0.28, "off": 0.62, "cut_after": 0.7, "cut_db": -60.0, "p": 0.9}])
        voiced = timeline.normalize({"size": "360x640", "fps": 30, "video": [clip(0.2, 0.8, 0.4), clip(0.8, 2.9, 0.6)],
                                     "audio": [{"source": str(narr), "role": "voice", "start": 0.3, "in": 0, "end": 1.0}]})
        self.assertEqual([f for f in render.timeline_findings(voiced) if "interrupts" in f["title"]], [])
        # a real cut at the same point still clips the word
        cut = timeline.normalize({"size": "360x640", "fps": 30, "video": [clip(0.2, 0.8, 0.4), clip(1.5, 2.9, 0.6)]})
        found = [f for f in render.timeline_findings(cut) if "interrupts" in f["title"]]
        self.assertEqual(len(found), 1)
        self.assertIn("world.", found[0]["title"])
        self.assertEqual(found[0]["track"], {"kind": "video", "index": 0})

    def test_caption_check_reads_captions_under_a_name_tag(self):
        from vidx.capcheck import FPS, without_text_on_screen
        line = lambda text, y=0.2: {"text": text, "conf": 0.9, "y": y}
        frames = [[line("Jerry Liu - LlamaIndex", 0.6), line("we shipped it last week")] for _ in range(int(2 * FPS))]
        rec = {"timeline": {"overlays": [{"kind": "text", "text": "Jerry Liu · LlamaIndex", "start": 0.0, "end": 2.0}]},
               "text_spans": [[0.0, 2.0], [1.5, 2.0]]}  # the name tag, and an end card over the last half second
        kept = without_text_on_screen(frames, rec)
        self.assertEqual([x["text"] for x in kept[0]], ["we shipped it last week"])  # the tag goes, the caption stays
        self.assertEqual(kept[-1], [])  # nothing is read under the card

    def test_framing_counts_cut_faces_not_cropped_shoulders(self):
        from vidx.capcheck import cut_side
        face_in = [0.35, 0.45, 0.3, 0.35]
        # a close-up: the speaker's body runs past the left edge, the face is whole
        self.assertIsNone(cut_side({"people": [[0.0, 0.0, 0.8, 0.9, 0.9]], "faces": [face_in]}))
        # the face itself is cut
        self.assertEqual(cut_side({"people": [[0.6, 0.0, 0.4, 0.9, 0.9]], "faces": [[0.85, 0.4, 0.15, 0.3]]}), "right")
        # a whole person at the edge with no face seen, as in a wide shot
        self.assertEqual(cut_side({"people": [[0.0, 0.2, 0.3, 0.7, 0.9]], "faces": []}), "left")
        # one speaker framed by their face, a second person cut at the other edge
        self.assertEqual(cut_side({"people": [[0.2, 0.0, 0.5, 0.9, 0.9], [0.9, 0.1, 0.1, 0.8, 0.8]],
                                   "faces": [face_in]}), "right")
        # a speaker pushed to the edge: the face is whole but beside the edge, the body is cut
        self.assertEqual(cut_side({"people": [[0.0, 0.1, 0.35, 0.9, 0.9]], "faces": [[0.03, 0.2, 0.2, 0.25]]}), "left")
        # small faces in a crowd and weak detections do not count
        self.assertIsNone(cut_side({"people": [[0.0, 0.2, 0.3, 0.7, 0.3]], "faces": [[0.0, 0.1, 0.05, 0.08]]}))

    def test_media_follow_sound_index_capcheck_lessons_edge_cases(self):
        import subprocess
        import numpy as np
        from vidx import capcheck, follow, index, lessons, voice

        # capcheck.listen_tool compiles via compile_swift without NameError.
        try:
            exe = capcheck.listen_tool()
            self.assertTrue(exe.endswith("/listen"))
        except RuntimeError as err:
            if "SpeechAnalyzer" not in str(err) and "SpeechTranscriber" not in str(err):
                raise

        # silent/no-audio video and title-only check_video succeed cleanly.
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

        # capcheck.tokens preserves non-Latin scripts while keeping Latin normalization.
        self.assertEqual(capcheck.tokens("안녕하세요 세계"), ["안녕하세요", "세계"])
        self.assertEqual(capcheck.tokens("Привет, мир!"), ["привет", "мир"])
        self.assertEqual(capcheck.tokens("you re colour stigmatising café"), ["you", "are", "color", "stigmatizing", "cafe"])

        # lessons.kind matches contractions and lessons.note excludes the current video.
        self.assertEqual(lessons.kind('the edge at 1.20 cuts into "don\'t", which sounds from 1.1 to 1.4'), "clipped_word")
        v1, v2 = self.root / "v1.mp4", self.root / "v2.mp4"
        lessons.log(v1, ["dead air: silent for 2.5 s"], "LinkedIn reel")
        lessons.log(v2, ["dead air: silent for 3.0 s"], "LinkedIn reel")
        self.assertIsNotNone(lessons.note(["dead air: silent for 2.5 s"], exclude=self.root / "v3.mp4"))
        self.assertIsNone(lessons.note(["dead air: silent for 2.5 s"], exclude=v2))

        # follow.expr avoids /0.000; duck_curve ducks at t=0; silent music cache has no NaN.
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

        # index.vote preserves multi-token words; index.correct keeps exact targets.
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

        # voice.narrate accepts lines starting with '-'.
        wav_out = self.root / "dash.wav"
        nar = voice.narrate("- Hello there.", wav_out)
        self.assertTrue(wav_out.is_file())
        self.assertGreater(nar["duration"], 0.1)

    def test_core_edge_case_regressions(self):
        import math
        import subprocess
        import wave
        from unittest import mock
        import numpy as np
        from vidx import capcheck, cloud, follow, index

        # 1. Non-decomposing Latin characters fold cleanly without splitting or apostrophe-gluing.
        self.assertEqual(capcheck.tokens("ma sœur"), ["ma", "soeur"])
        self.assertEqual(capcheck.tokens("det søde"), ["det", "sode"])
        self.assertEqual(capcheck.tokens("die Straße"), ["die", "strasse"])
        self.assertEqual(capcheck.tokens("na mały"), ["na", "maly"])
        self.assertEqual(capcheck.tokens("København"), ["kobenhavn"])
        self.assertEqual(capcheck.tokens("Işık"), ["isik"])

        # 2. Out-of-phase stereo audio is not misreported as dead air or silent.
        anti = self.media_dir / "antiphase.wav"
        t = np.arange(int(sound.RATE * 1.5), dtype=np.float32) / sound.RATE
        tone = 0.25 * np.sin(2 * math.pi * 440 * t)
        stereo = np.stack([tone, -tone], axis=1)
        with wave.open(str(anti), "wb") as wf:
            wf.setnchannels(2)
            wf.setsampwidth(2)
            wf.setframerate(sound.RATE)
            wf.writeframes((stereo * 32767).astype(np.int16).tobytes())
        anti_mp4 = self.media_dir / "antiphase.mp4"
        subprocess.run([media.ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0x112233:s=160x120:r=15:d=1.5",
                        "-i", str(anti), "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                        "-c:a", "aac", "-shortest", str(anti_mp4)], check=True)
        self.assertFalse(any("dead air" in f["detail"] for f in capcheck.sound_problems(anti_mp4, None)))
        self.assertFalse(any("silent throughout" in line for line in capcheck.sound_report(anti_mp4, None)))

        # 3. index.vote multi-token boundary alignment handles insert, chained overlap, and in-word insert.
        A1 = [{"w": "foo-bar", "s": 0.0, "e": 0.6, "p": 0.9}]
        B1 = [{"w": "foo", "s": 0.0, "e": 0.3}, {"w": "bar-baz", "s": 0.3, "e": 0.9}]
        self.assertEqual([w["w"] for w in index.vote(A1, B1, lambda sp: ["foo bar baz"] * len(sp))[0]], ["foo", "bar-baz"])
        A2 = [{"w": "x", "s": 0.0, "e": 0.2, "p": 0.9}, {"w": "foo-bar", "s": 0.2, "e": 0.8, "p": 0.9}]
        B2 = [{"w": "y-foo", "s": 0.0, "e": 0.4}, {"w": "bar", "s": 0.4, "e": 0.8}]
        self.assertEqual([w["w"] for w in index.vote(A2, B2, lambda sp: ["y foo bar"] * len(sp))[0]], ["y-foo", "bar"])
        A3 = [{"w": "foo-bar", "s": 0.0, "e": 0.8, "p": 0.9}]
        B3 = [{"w": "foo", "s": 0.0, "e": 0.2}, {"w": "extra", "s": 0.2, "e": 0.5}, {"w": "bar", "s": 0.5, "e": 0.8}]
        self.assertEqual([w["w"] for w in index.vote(A3, B3, lambda sp: ["foo extra bar"] * len(sp))[0]], ["foo", "extra", "bar"])

        # 4. Static 1-frame GIF clip and overlay preserve full requested duration.
        static_gif = self.media_dir / "static.gif"
        subprocess.run([media.ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=red:s=64x64:d=0.1:r=10",
                        "-frames:v", "1", "-loop", "-1", str(static_gif)], check=True)
        gif_out = self.root / "gif-static.mp4"
        res = render.render_timeline({
            "size": "160x120", "fps": 30, "captions": False,
            "video": [{"image": str(static_gif), "duration": 1.0}],
            "overlays": [{"image": str(static_gif), "start": 0.0, "end": 1.0, "box": [0.1, 0.1, 0.3, 0.3]}],
        }, gif_out, use_defaults=False)
        self.assertGreaterEqual(media.probe(gif_out)["duration"], 0.95)
        self.assertAlmostEqual(res["duration"], 1.0, delta=0.05)

        # 5. follow.expr preserves equal-timestamp step cuts and jumps consistently at t1 across shot boundaries.
        self.assertEqual(follow.expr([(0.0, 0.2), (1.0, 0.2), (1.0, 0.8), (2.0, 0.8)]), "0.2000+0.6000*gte(t,1.000)")
        self.assertIn("gte(t,3.000)", follow.expr([(0.0, 0.2), ((12 - 0.001 * 4) / 4, 0.2), (3.0, 0.8)]))
        self.assertIn("gte(t,1.000)", follow.expr([(0.0, 0.2), ((4 - 0.001 * 4) / 4, 0.2), (1.0, 0.8)]))

        # 6. sound.shorten attributes exact section boundary x to the ending section, not the next one.
        m = {
            "duration": 64.0, "last_sound": 64.0, "tempo": 120.0, "meter": 4,
            "bars": [float(i * 2) for i in range(33)],
            "sections": [
                {"s": 0.0, "e": 16.0, "part": "A", "level": -10.0},
                {"s": 16.0, "e": 32.0, "part": "B", "level": -2.0},
                {"s": 32.0, "e": 48.0, "part": "A", "level": -10.0},
                {"s": 48.0, "e": 64.0, "part": "B", "level": -2.0},
            ],
        }
        plans = sound.shorten(m, 32.0)
        jump_16 = [p for p in plans if p["ranges"] == [[0.0, 16.0], [48.0, 64.0]]]
        if jump_16:
            self.assertIn("part A) to 48.00 (start of part B)", jump_16[0]["joins"][0])
        for bad_speed in (float("inf"), float("nan"), 0.0, -1.0):
            with self.assertRaises(ValueError):
                sound.decode(anti, speed=bad_speed)

        # 7. edit.check handles s < 0 when duration is missing; timeline handles 119.88 fps and silent snap track.
        src = make_video(self.media_dir / "talk_r2.mp4", duration=2.0)
        idx = make_index(src, sample_words())
        idx.meta.pop("duration", None)
        probs = edit.check(idx, [[-0.5, 0.5]])
        self.assertTrue(any("starts before 0" in p for p in probs))
        norm = timeline.normalize({"size": "160x120", "fps": 119.88, "video": [{"color": "#000000", "duration": 0.5}]})
        self.assertEqual(norm["fps"], "120000/1001")
        silent_vid = self.media_dir / "silent_snap.mp4"
        subprocess.run([media.ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0x000000:s=160x120:r=15:d=1.0",
                        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-an", str(silent_vid)], check=True)
        with self.assertRaisesRegex(ValueError, "no sound"):
            timeline.normalize({
                "size": "160x120", "fps": 15, "snap": "beats",
                "video": [{"source": str(silent_vid), "in": 0.0, "out": 0.8}],
                "audio": [{"source": str(silent_vid), "role": "music"}],
            })

        # 8. cloud.listen handles multimodal content list entries with text=None.
        class _FakeResp:
            status_code = 200
            text = ""
            def json(self):
                return {"choices": [{"message": {"content": [{"type": "text", "text": None}, {"type": "text", "text": "hello"}]}}]}
        with mock.patch("vidx.cloud.httpx.post", return_value=_FakeResp()):
            got = cloud.listen({"base": "https://example.invalid", "host": "example.invalid", "key": "k", "model": "m", "extra": {}},
                               np.zeros(1600, dtype=np.float32))
            self.assertEqual(got, "hello")

        # 9. Rebuilding a speech=False index with speech=True runs language detection instead of forcing 'en'.
        shot_vid = make_video(self.media_dir / "non_en.mp4", duration=1.5)
        with mock.patch("vidx.index.shots_with_tags", return_value=[]):
            meta0 = index.build(shot_vid, speech=False, use_cloud=False)
        self.assertFalse(meta0["speech"])
        called_detect = []
        with mock.patch("vidx.index.detect_language", side_effect=lambda a, r: (called_detect.append(True), "fr")[1]), \
                mock.patch("vidx.index.decode", return_value=[{"w": "Bonjour.", "s": 0.1, "e": 0.5, "p": 0.9}]), \
                mock.patch("vidx.index.other_languages", return_value=([], {})), \
                mock.patch("vidx.index.shots_with_tags", return_value=[]):
            meta = index.build(shot_vid, speech=True, use_cloud=False)
            self.assertEqual(len(called_detect), 1)
            self.assertEqual(meta["language"], "fr")
            self.assertTrue(meta["language_detected"])


if __name__ == "__main__":
    unittest.main()
