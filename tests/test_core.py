"""Real-media tests for timeline normalization, rendering, audio mixing, and edit planning."""
import json
import re
import subprocess
import sys
import threading
import unittest
from concurrent.futures import CancelledError
from pathlib import Path
from unittest import mock

import numpy as np

from framx import captioning, edit, media, render, sound, spoken_words, timeline, timeline_checks
from tests.helpers import NO_PINGFANG, PINGFANG, IsolatedTestCase, ass, make_index, make_music, make_video, rework, sample_words


class TestCorePipeline(IsolatedTestCase):

    def test_cancellable_capture_finishes_slow_pipe_writes_and_reaps_blocked_helpers(self):
        payload = b"voice" * 400000
        reader = [sys.executable, "-c", "import time, sys; time.sleep(0.35); sys.stdout.buffer.write(sys.stdin.buffer.read())"]
        done = threading.Event()
        result = media.capture(reader, input=memoryview(payload), cancel=done, timeout=5, check=True)
        self.assertEqual(result.stdout, payload)
        sleeper = [sys.executable, "-c", "import time; time.sleep(30)"]
        with self.assertRaises(subprocess.TimeoutExpired):
            media.capture(sleeper, input=payload, cancel=done, timeout=0.1)
        timer = threading.Timer(0.1, done.set)
        timer.start()
        try:
            with self.assertRaises(CancelledError):
                media.capture(sleeper, input=payload, cancel=done, timeout=5)
        finally:
            timer.cancel()

    def test_a_helper_stays_open_for_the_next_series(self):
        script = """import os, sys, time
for line in sys.stdin:
    if line == "\\n":
        k = 0
        continue
    k += 1
    if line == "stop\\n":
        sys.exit("no picture")
    time.sleep(30 if line == "wait\\n" else 0)
    print(os.getpid(), k, flush=True)
"""
        helper = [sys.executable, "-c", script]
        rows = [row.split() for row in media.ask(helper, ["a", "b"]) + media.ask(helper, ["c"])]
        self.assertEqual([k for _, k in rows], ["1", "2", "1"])
        self.assertEqual(len({pid for pid, _ in rows}), 1)
        with self.assertRaisesRegex(RuntimeError, "helper stopped with exit code 1: no picture"):
            media.ask(helper, ["stop"])
        done = threading.Event()
        threading.Timer(.1, done.set).start()
        with self.assertRaises(CancelledError):
            media.ask(helper, ["wait"], done)
        with mock.patch.object(media._Helper, "STAY", .05):
            self.assertNotIn(media.ask(helper, ["d"])[0].split()[0], {pid for pid, _ in rows})  # after an error, a new one
            [last] = [open_ for open_ in media._Helper.idle if open_.args == helper]
            last.timer.join(5)
        self.assertIsNotNone(last.process.returncode)

    def test_search_takes_a_folder_on_the_command_line(self):
        for name in ("a.mp4", "b.mp4"):
            make_index(make_video(self.media_dir / name), sample_words())
        (self.media_dir / "c.mp4").write_bytes((self.media_dir / "a.mp4").read_bytes())  # not indexed
        run = subprocess.run([sys.executable, "-m", "framx", "search", str(self.media_dir), "build fast"],
                             capture_output=True, text=True, check=True)
        self.assertTrue(run.stdout.startswith("a.mp4:\n[1.70-2.50] Build fast.\n\nb.mp4:\n[1.70-2.50] Build fast.\n"))
        self.assertTrue(run.stdout.endswith("\n\nnot indexed, so not searched: c.mp4\n"))

    def test_source_timed_audio_rejects_delayed_words_and_beats(self):
        from framx import review
        src = make_video(self.media_dir / "talk.mp4")
        bed = make_music(self.media_dir / "music.wav")
        tl = {"size": "160x120", "fps": 15, "video": [{"color": "#000000", "duration": 2}]}
        voice = {"source": str(src), "role": "voice", "start": 0.5, "speed": 2}
        earlier = self.root / "before-index.mp4"
        render.render_timeline({**tl, "audio": [{**voice, "filters": "adelay=500:all=1"}]}, earlier)
        make_index(src, sample_words())
        self.assertTrue(review.state(str(earlier))["audio"])
        out = self.root / "filtered.mp4"
        for captions in (True, False):
            for filters in ("volume=0.5,adelay=500:all=1", "atempo=2", "highpass=f=80:b=8192"):
                with self.subTest(captions=captions, filters=filters), self.assertRaisesRegex(ValueError, "audio 1.*word times"):
                    render.render_timeline({**tl, "captions": captions, "audio": [{**voice, "filters": filters}]}, out, dry_run=True)
        self.assertFalse(out.with_suffix(".words.json").exists())
        delayed = {"source": str(bed), "filters": "adelay=500:all=1"}
        with self.assertRaisesRegex(ValueError, "snap.*beat times"):
            timeline.normalize({**tl, "snap": "beats", "audio": [delayed]})
        radio = "highpass=f=450,lowpass=f=3000,acompressor=threshold=-24dB:ratio=3,volume='if(lt(t,1),1,0.5)':eval=frame"
        result = render.render_timeline({**tl, "snap": "beats", "audio": [{**voice, "filters": radio},
                                         {"source": str(bed), "filters": "volume=0.5"}, delayed]}, out)
        self.assertEqual(json.loads(out.with_suffix(".words.json").read_text())["words"][0]["s"], 0.65)
        self.assertIsNotNone(result["timeline"]["snap"])
        tracks = review.state(str(out))["audio"]
        self.assertTrue(tracks[1]["beats"])
        self.assertEqual(tracks[2]["beats"], [])

    def test_hdr_overlay_covers_its_whole_box(self):
        """Also where it scales to an odd width, and where the box is high enough for FFmpeg to convert the picture in parts."""
        src = self.media_dir / "hlg.mp4"
        subprocess.run([media.ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "color=red:s=160x90:r=8:d=1",
                        "-c:v", "libx265", "-pix_fmt", "yuv420p10le", "-x265-params",
                        "log-level=error:colorprim=bt2020:transfer=arib-std-b67:colormatrix=bt2020nc", str(src)], check=True)
        self.assertTrue(media.probe(src)["hdr"])
        for k in (1, 2):
            with self.subTest(k):
                out = self.root / f"covered{k}.mp4"
                render.render_timeline({"size": f"{160 * k}x{120 * k}", "fps": 8, "video": [{"color": "#0000ff", "duration": 1}],
                                        "overlays": [{"source": str(src), "fit": "cover", "box": [0.1, 0.1, 0.8, 0.7]}]}, out)
                frame = frame_rgb(out, 4, 160 * k, 120 * k)[::k, ::k]
                # The 128x84 box begins at (16, 12) and ends just before (144, 96).
                np.testing.assert_allclose(frame[[8, 100, 50, 50], [80, 80, 12, 148]], [[0, 0, 255]] * 4, atol=12)
                for r, g, b in frame[[14, 92], [20, 140]].tolist():
                    self.assertGreater(r, max(g, b) + 50)

    def test_track_filters_run_across_loops_and_keep_their_slot_at_extreme_speeds(self):
        tone = self.media_dir / "tone.wav"
        subprocess.run([media.ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "sine=f=440:d=1:r=48000", str(tone)], check=True)
        out = self.root / "mix.mp4"
        tl = {"size": "96x64", "fps": 16, "captions": False, "loudness": False,
              "video": [{"color": "#000000", "duration": 2}],
              "audio": [{"source": str(tone), "speed": 4, "loop": True, "end": 1,
                         "filters": "volume=0.2,afade=t=in:d=0.8,apad"},
                        {"source": str(tone), "speed": 0.25, "start": 1.25, "end": 2}]}
        render.render_timeline(tl, out)
        samples = sound.decode(out)[:, 0]
        def rms(at):
            window = samples[round(at * sound.RATE):round((at + 0.06) * sound.RATE)]
            return np.sqrt(np.mean(window ** 2))
        self.assertGreater(rms(0.85), rms(0.1) * 4)  # fade continues across the four repeats
        self.assertLess(rms(1.1), 0.001)  # apad cannot extend the slot
        self.assertAlmostEqual(rms(0.85) / rms(1.6), 0.2, delta=0.025)
        bed = make_music(self.media_dir / "beat.wav", duration=6)
        for speed in (0.25, 4):
            n = timeline.normalize({**tl, "snap": "beats", "audio": [{"source": str(bed), "speed": speed}]})
            self.assertEqual(n["audio"][0]["speed"], speed)

    def test_keyed_overlay_contains_or_covers_its_box(self):
        src = self.media_dir / "key.png"
        subprocess.run([media.ffmpeg(), "-v", "error", "-f", "lavfi", "-i",
                        "color=c=lime:s=128x64,drawbox=x=64:y=0:w=64:h=64:c=red:t=fill",
                        "-frames:v", "1", str(src)], check=True)
        overlay = {"image": str(src), "box": [0.25, 0.25, 0.5, 0.5], "filters": "colorkey=0x00ff00:0.1:0"}
        tl = {"size": "128x128", "fps": 8, "captions": False, "video": [{"color": "#0000ff", "duration": 2}],
              "overlays": [{**overlay, "start": 0, "end": 1}, {**overlay, "fit": "cover", "start": 1, "end": 2}]}
        out = self.root / "keyed.mp4"
        render.render_timeline(tl, out)
        blue, red = [0, 0, 255], [255, 0, 0]
        for k, top_right in [(4, blue), (12, red)]:
            frame = frame_rgb(out, k, 128, 128)
            np.testing.assert_allclose(frame[[36, 64, 64, 64], [80, 48, 80, 100]], [top_right, blue, red, blue], atol=12)
        for field, value in [("fit", "stretch"), ("filters", ["hflip"])]:
            with self.assertRaisesRegex(ValueError, f"overlay 1: {field}"):
                timeline.normalize({**tl, "overlays": [{**overlay, field: value}]})

    def test_video_alpha_in_overlays_clips_and_held_frames(self):
        # The RGB is red even where alpha is zero. The blue timeline must show through.
        pixels = np.zeros((8, 64, 96, 4), np.uint8)
        pixels[..., 0] = 255
        pixels[:, :, 32:64, 3] = 128
        pixels[:, :, 64:, 3] = 255
        for codec, hdr in [("libvpx", False), ("libvpx-vp9", False), ("libvpx-vp9", True), ("hevc_videotoolbox", False)]:
            with self.subTest(codec=codec, hdr=hdr):
                apple = codec == "hevc_videotoolbox"  # Keynote and Final Cut mix the colours with black
                src = self.media_dir / f"{codec}-{hdr}.{'mov' if apple else 'webm'}"
                tags = ["-vf", "format=yuva420p,setparams=range=tv:color_primaries=bt2020:colorspace=bt2020nc:color_trc=arib-std-b67",
                        "-color_range", "tv", "-color_trc", "arib-std-b67", "-color_primaries", "bt2020",
                        "-colorspace", "bt2020nc"] if hdr else []
                coding = ["-vf", "scale=384:-2:flags=neighbor,format=gbrap,premultiply=inplace=1:planes=7," + media.bt709("ayuv"),
                          "-allow_sw", "1", "-alpha_quality", "1", "-tag:v", "hvc1"] if apple else ["-auto-alt-ref", "0", "-pix_fmt", "yuva420p", *tags]
                subprocess.run([media.ffmpeg(), "-v", "error", "-f", "rawvideo", "-pixel_format", "rgba",
                                "-video_size", "96x64", "-framerate", "8", "-i", "-", "-c:v", codec, *coding, str(src)],
                               input=pixels.tobytes(), check=True)
                self.assertEqual(bool(media.probe(src)["hdr"]), hdr)
                out = self.root / f"{codec}-{hdr}.mp4"
                clip = {"source": str(src), "fit": "pad", "background": "#0000ff"}
                render.render_timeline({"size": "96x64", "fps": 8, "captions": False,
                                        "video": [{"color": "#0000ff", "duration": 1}, clip,
                                                  {**clip, "at": 0.5, "duration": 1}],
                                        "overlays": [{"source": str(src), "box": [0, 0, 1, 1], "start": 0, "end": 1}]}, out)
                for k in (4, 12, 20):
                    frame = frame_rgb(out, k, 96, 64)
                    blue = np.array([0, 0, 255])
                    foreground = frame[32, 80] if hdr else np.array([255, 0, 0])
                    self.assertGreater(foreground[0], 150)
                    np.testing.assert_allclose(frame[32, [16, 48, 80]], [blue, (blue + foreground) / 2, foreground], atol=12)
                if hdr:
                    # The opaque swatch in the normal overlay measures the tone-mapped source colour.
                    sdr_ink = frame_rgb(out, 4, 96, 64)[32, 80].astype(float)
                    screened = 255 - (255 - blue) * (1 - sdr_ink / 255)
                    render.render_timeline({"size": "96x64", "fps": 8, "video": [{"color": "#0000ff", "duration": 1}],
                                            "overlays": [{"source": str(src), "box": [0, 0, 1, 1], "blend": "screen"}]}, out)
                    np.testing.assert_allclose(frame_rgb(out, 4, 96, 64)[32, [16, 48, 80]],
                                               [blue, (blue + screened) / 2, screened], atol=12)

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

    def test_overlay_box_units_and_pixel_suggestions(self):
        tl = {"size": "1080x1920", "video": [{"color": "#111111", "duration": 1}]}
        def overlay(box):
            return timeline.normalize({**tl, "overlays": [{"waveform": "mix", "box": box}]})["overlays"][0]["box"]

        example = [0.1, 0.52, 0.8, 0.14]
        self.assertEqual(overlay(example), example)
        for box in ([0, 0, 1080, 1920], [90, 760, 900, 340], [108, 998.4, 864, 268.8]):
            with self.subTest(box=box), self.assertRaises(ValueError) as ctx:
                overlay(box)
            message = str(ctx.exception)
            self.assertIn("1080x1920", message)
            suggested = json.loads(message.split('use "box": ')[1])
            self.assertEqual(overlay(suggested), suggested)
            np.testing.assert_allclose(np.array(suggested) * [1080, 1920, 1080, 1920], box, atol=0.002)
        for invalid in ([-1, 20, 80, 40], [0, 0, 0, 20], [0.1, 0.2, 1.2, 0.4], [0, 0, 2000, 4000]):
            with self.subTest(box=invalid), self.assertRaises(ValueError) as ctx:
                overlay(invalid)
            self.assertNotIn('use "box"', str(ctx.exception))
        with self.assertRaisesRegex(ValueError, "too small"):
            overlay([0, 0, 0.0001, 0.5])

    def test_a_waveform_of_the_voices_moves_where_the_voice_does_and_the_picture_is_not_still(self):
        """A voice over one plain card, with music under it: the waveform of the voices moves in its box while the voice
        speaks and lies flat where only the music plays, and the still check, which flags the card alone, passes it."""
        from framx import picture_checks
        rate = sound.RATE
        t = np.arange(12 * rate) / rate
        speech = (0.3 * np.sin(2 * np.pi * 180 * t) * (0.6 + 0.4 * np.sin(2 * np.pi * 1.5 * t)) * (t < 9)).astype(np.float32)
        talk = self.media_dir / "voice.wav"
        import wave
        with wave.open(str(talk), "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(rate), w.writeframes((speech * 32767).astype(np.int16).tobytes())
        bed = make_music(self.media_dir / "bed.wav", duration=12.0, bpm=120)
        tl = {"size": "320x568", "fps": 30, "captions": False, "video": [{"color": "#203040", "duration": 12}],
              "audio": [{"source": str(talk), "role": "voice"}, {"source": str(bed), "under": 10}]}
        card, drawn = self.root / "card.mp4", self.root / "wave.mp4"
        render.render_timeline(tl, card)
        res = render.render_timeline({**tl, "overlays": [{"waveform": "voices", "box": [0.1, 0.4, 0.8, 0.2], "color": "#7FD1FF"}]}, drawn)
        self.assertIn("waveform of the voices in box [0.1, 0.4, 0.8, 0.2]", res["described"])

        raw = subprocess.run([media.ffmpeg(), "-v", "error", "-i", str(drawn), "-vf", "fps=4,format=gray", "-f", "rawvideo", "-"],
                             capture_output=True, check=True).stdout
        frames = np.frombuffer(raw, np.uint8).reshape(-1, 568, 320).astype(np.int16)
        moves = np.abs(np.diff(frames[:, 227:341, 32:288], axis=0)).mean(axis=(1, 2))  # inside the box
        outside = np.abs(np.diff(frames[:, :200], axis=0)).mean(axis=(1, 2))
        self.assertGreater(np.mean(moves[:32] > 1), 0.8)  # the voice speaks for 9 s
        self.assertLess(moves[40:].max(), 0.5)  # music alone: the voices' waveform lies flat
        self.assertLess(outside.max(), 0.5)

        rec = json.loads(render.record_path(drawn).read_text())
        self.assertEqual(picture_checks.still_picture(drawn, rec, {})[0], [])
        still = picture_checks.still_picture(card, json.loads(render.record_path(card).read_text()), {})[0]
        self.assertEqual([p["title"] for p in still], ["Picture stands still"])

        with self.assertRaisesRegex(ValueError, 'no voice to draw; give "mix"'):
            timeline.normalize({**tl, "audio": tl["audio"][1:], "overlays": [{"waveform": "voices"}]})
        with self.assertRaisesRegex(ValueError, 'waveform: give "voices"'):
            timeline.normalize({**tl, "overlays": [{"waveform": "speech"}]})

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

    def test_plan_reports_an_opening_that_points_back(self):
        def said(sentences: list[str], chinese=False) -> tuple[list[dict], list[list[float]]]:
            """Words 0.35 s apart with a 1.2 s pause after each sentence, and a rough cut around each sentence."""
            words, cuts, t = [], [], 0.3
            for sentence in sentences:
                parts = [*sentence[:-2], sentence[-2:]] if chinese else sentence.split()
                first = len(words)
                for j, part in enumerate(parts):
                    last = j + 1 == len(parts)
                    words.append({"w": part, "s": round(t, 2), "e": round(t + 0.25, 2), "on": round(t - 0.02, 2),
                                  "off": round(t + 0.28, 2), "cut_after": round(t + (0.7 if last else 0.31), 2),
                                  "cut_db": -60.0, "p": 0.95})
                    t += 1.2 if last else 0.35
                cuts.append([round(words[first]["s"] - 0.1, 2), round(words[-1]["e"] + 0.1, 2)])
            return words, cuts

        def points_back(name: str, words: list[dict], language: str):
            src = make_video(self.media_dir / name, duration=words[-1]["e"] + 1.0, size="320x180", fps=30)
            idx = make_index(src, words, language=language)
            return lambda cuts: [p for p in edit.plan(idx, cuts)["problems"] if "points back" in p]

        words, cuts = said(["What these things have in common is that kids will take a chance.",
                            "What we do know is this.", "And by then they had stopped.",
                            "These days kids take chances.", "Which of you has tried this?"])
        back = points_back("talk.mp4", words, "en")
        self.assertEqual(back([cuts[0]]), [
            "cut 1: opens on 'What these things have in common', and 'these' points back to something said before the "
            "clip; open on a sentence that makes sense without what came before it, or start early enough to include "
            "what it points to"])
        self.assertEqual(back([cuts[1], cuts[2]]), [])  # only the clip's opening is judged
        self.assertIn("'and' points back", back([cuts[2]])[0])
        self.assertEqual(back([cuts[3]]), [])  # "These days" points nowhere
        self.assertEqual(back([cuts[4]]), [])  # a question that starts on "Which" asks

        words, cuts = said(["这些内容不同于传统小说。", "规则怪谈是一种网络文学。", "其他人也这样认为。"], chinese=True)
        back = points_back("zh.mp4", words, "zh")
        self.assertIn("'这些' points back", back([cuts[0]])[0])
        self.assertEqual(back([cuts[1]]), [])
        self.assertEqual(back([cuts[2]]), [])  # 其他 is "other", not 他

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
        # A flash of a single frame in a movie of 60 a second.
        flash = {"size": "320x180", "fps": 60, "video": [{"source": str(src), "in": 1, "out": 1.0167}, {"source": str(src), "in": 2, "out": 3}]}
        self.assertEqual([c["frames"] for c in timeline.normalize(flash)["video"]], [1, 60])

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
        self.assertLessEqual(cues[0][1], cues[1][0])
        self.assertLessEqual(cues[-1][1], 0.5)

    def test_captions_keep_out_of_the_phone_feed_band_only_in_9_16(self):
        def caption_style(size):
            w, h = (int(x) for x in size.split("x"))
            n = timeline.normalize({"size": size, "fps": 30, "video": [{"color": "#000000", "duration": 1}]})
            line = next(x for x in captioning.script(n, [(0.0, 0.5, "Hello")]).splitlines() if x.startswith("Style: Caption"))
            fields = line.split(",")
            return int(fields[-4]), int(fields[-2]), h  # MarginL, MarginV, height
        side, bottom, h = caption_style("1080x1920")
        self.assertEqual((side, bottom), (130, round(h * 0.27)))  # above TikTok, Reels and Shorts' own text and buttons
        side, bottom, h = caption_style("1080x1350")
        self.assertEqual((side, bottom), (108, round(h * (1 - 0.85))))  # a 4:5 feed post has no such band
        self.assertTrue(captioning.feed(1080, 1920) and not captioning.feed(1080, 1350))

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
        for bad in ({"size": 0.3}, {"font": " "}, {"font": "Arial, Bold"}, {"area": [0.6, 0.7]}, {"keywords": [1]}, {"shadow": 2}):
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
        look = captioning.caption_look(n)
        self.assertEqual((look["face"], look["highlight"], look["max_chars"]), ("Arial Black", timeline.HIGHLIGHT, 19))
        cue = [(0.0, 1.0, [[(0.0, 0.4, "Hello,", False), (0.5, 0.9, "world.", False)]])]
        events = [x for x in captioning.script(n, cue, look).splitlines() if x.startswith("Dialogue")]
        # the first word is yellow from the start, the second from 0.5 s, each back to white when the next starts
        self.assertIn("{\\1c&H0AD6FF&\\t(499,500,\\1c&HFFFFFF&)}Hello{\\1c&HFFFFFF&},", events[0])
        self.assertIn("{\\t(499,500,\\1c&H0AD6FF&)\\t(899,900,\\1c&HFFFFFF&)}world{\\1c&HFFFFFF&}.", events[0])
        keyed = captioning.caption_look({**n, "caption_style": {"keywords": ["world"], "font": "Avenir Next"}})
        events = [x for x in captioning.script(n, [(0.0, 1.0, [[(0.0, 0.4, "Hello,", False), (0.5, 0.9, "world.", True)]])],
                                           keyed).splitlines() if x.startswith(("Dialogue", "Style: Caption"))]
        self.assertIn(",Avenir Next Bold,", events[0])
        self.assertTrue(events[1].endswith("{\\q2}Hello, {\\1c&H0AD6FF&}world{\\1c&HFFFFFF&}."))
        # a cue given as plain text (two rows) is drawn as written, with no colour and no tag from its text
        plain = captioning.script(n, [(0.0, 1.0, "say {this}\nnow")], {**look, "highlight": False})
        self.assertIn(r"{\q2}say \{this\}\Nnow", plain)
        # a box is one box around both rows
        boxed = captioning.caption_look({**n, "caption_style": {"background": "#000000AA"}})
        self.assertEqual(captioning.script(n, cue, boxed).split("Style: Caption,")[1].split(",")[14], "4")
        # Chinese speech gets PingFang and no word colour unless asked
        cjk = captioning.caption_look(n, cjk=True)
        self.assertEqual((cjk["face"], cjk["highlight"]), ("PingFang SC", False))

    def test_caption_placement_and_covering_text_are_reported(self):
        tl = {"size": "1080x1920", "fps": 30, "video": [{"color": "#000000", "duration": 3}],
              "subtitles": [{"start": 0.5, "end": 2.0, "text": "Hola a todos"}]}
        quiet = timeline.normalize(tl)
        self.assertEqual(timeline_checks.caption_place(quiet, [], captioning.caption_look(quiet)), [])
        low = timeline.normalize({**tl, "caption_style": {"position": 0.9}})
        self.assertEqual([f["title"] for f in timeline_checks.caption_place(low, [], captioning.caption_look(low))],
                         ["Captions sit under the app's buttons"])
        square = timeline.normalize({**tl, "size": "1080x1080", "overlays": [
            {"text": "Greta Thunberg", "start": 0.0, "end": 3.0, "position": [0.5, 0.8]},
            {"text": "UN Climate Summit", "start": 0.0, "end": 3.0, "position": "top"},
            {"text": "PBS NewsHour", "start": 0.0, "end": 3.0, "position": "bottom"}]})
        look = captioning.caption_look(square)
        found = timeline_checks.caption_place(square, [], look)
        self.assertEqual([(f["title"], f["at"], f["facts"]) for f in found], [("Text covers the captions", 0.5, {"by": "text"})])
        self.assertIn("text overlay 1 (", found[0]["detail"])
        # "bottom" moves up above the captions instead of covering them
        box = captioning.caption_box(square, look, 2)
        self.assertLess(captioning.text_y(square["overlays"][2], square, box), box[0])
        self.assertEqual(captioning.text_y(square["overlays"][2], square, None), 0.8)
        # two rows asked to sit near the top move down far enough to keep the first row in the frame
        high = timeline.normalize({**tl, "size": "1920x1080", "caption_style": {"position": 0.1, "size": 1.3}})
        self.assertGreater(captioning.caption_box(high, captioning.caption_look(high), 2)[0], 0)

    def test_profile_caption_look_sits_under_the_agents(self):
        from framx import memory
        memory.set_defaults("LinkedIn reel", {"caption_style": {"size": 1.25, "background": "#000000AA"}})
        tl, applied = render.with_defaults({"purpose": "LinkedIn reel", "caption_style": {"keywords": ["x"], "background": None}}, memory.defaults("LinkedIn reel"))
        self.assertEqual(tl["caption_style"], {"size": 1.25, "keywords": ["x"], "background": None})
        self.assertEqual(applied["caption_style"], {"size": 1.25})  # the agent's own "no box" wins over the kept box
        tl, applied = render.with_defaults({"purpose": "LinkedIn reel"}, memory.defaults("LinkedIn reel"))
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
        look = captioning.caption_look(n)
        event = next(x for x in captioning.script(n, [(0.0, 1.0, "internationalization")], look).splitlines() if x.startswith("Dialogue"))
        self.assertRegex(event, r"\\q2\\fscx\d+\\fscy\d+")
        event = next(x for x in captioning.script(n, [(0.0, 1.0, "we did")], look).splitlines() if x.startswith("Dialogue"))
        self.assertNotIn("fscx", event)
        # key words colour inside a Chinese subtitle, and the agent's own spacing is kept
        styled = captioning.caption_look({**n, "caption_style": {"keywords": ["大模型", "big model"]}})
        self.assertEqual(captioning.keyed_text("用大模型 and a big model", styled),
                         "用{\\1c&H0AD6FF&}大模型{\\1c&HFFFFFF&} and a {\\1c&H0AD6FF&}big model{\\1c&HFFFFFF&}")

    def test_spoken_words_keep_the_spaces_beside_a_dash(self):
        look = {"colour": "#FFFFFF", "highlight": "#FFD60A", "keywords": []}
        row = [(0, .5, "wait -", False), (.5, 1, "- {really}?", False)]
        self.assertEqual(re.sub(r"\{\\[^}]*\}", "", captioning.marked([row], 0, look)), r"wait - - \{really\}?")

    def test_joined_scripts_drop_the_letter_spacing_and_long_subtitles_count_their_rows(self):
        self.assertTrue(captioning.shaped("नमस्ते") and captioning.shaped("مرحبا") and captioning.shaped("วันนี้"))
        self.assertFalse(captioning.shaped("Hello, world") or captioning.shaped("你好") or captioning.shaped("Καλημέρα"))
        n = timeline.normalize({"size": "1080x1080", "fps": 30, "video": [{"color": "#000000", "duration": 3}],
                                "subtitles": [{"start": 0, "end": 2, "text": "नमस्ते दोस्तों, आज हम कुछ नया देखेंगे और फिर उसके बारे में बात करेंगे"}],
                                "caption_style": {"position": 0.1}})
        look = captioning.caption_look(n)
        events = [x for x in captioning.script(n, [(2.0, 3.0, "Hello there")], look).splitlines() if x.startswith("Dialogue")]
        self.assertNotIn("fsp0", events[0])
        self.assertTrue(events[1].split(",,", 1)[1].split(",,", 1)[1].startswith("{\\fsp0}"))
        self.assertGreater(look["rows"], 2)  # the subtitle wraps to more than two rows
        self.assertGreater(captioning.caption_box(n, look, look["rows"])[0], 0)  # and still starts inside the frame
        edge = captioning.caption_look({**n, "caption_style": {"area": [0.0, 0.3]}})
        self.assertGreaterEqual(edge["left"], 0.03 * 1080)

    def test_an_older_records_caption_size_is_no_change_when_saved_again(self):
        from framx import taste
        self.assertEqual(taste.kept_look({"size": 0.065, "position": None, "background": None}, "1920x1080"),
                         taste.kept_look({"size": 1.17}, "1920x1080"))
        self.assertEqual(taste.show("caption_style", None), "standard")

    def test_chinese_captions_break_between_words(self):
        text = "这种文学形式以规则文本为基础构建"
        if edit.word_bounds([text]) == [None]:
            self.skipTest("no Swift compiler for the word tokenizer")
        words = [{"w": ch, "s": 0.2 * i, "e": 0.2 * i + 0.18} for i, ch in enumerate(text)]
        words[text.index("则")]["caption_pause"] = True  # a quiet consonant inside the token 规则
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

    def test_long_written_lines_break_between_words(self):
        if edit.word_bounds(["兔子不会发出笑声"]) == [None]:
            self.skipTest("no Swift compiler for the word tokenizer")
        for limit, *rows in ((29, "海边散步改到周日早上", "七点在南门集合出发"), (14, "报名在周五", "中午十二点截止"), (18, "把旋钮慢慢转到", "最右边，再听一遍"),
                             (23, "活动时间是12月20日晚上", "7点半，地点在西湖边"), (14, "这周的海边散步，", "改到周日早上"),  # a comma may stand in the margin
                             (14, "行かなかった", "理由を", "聞いてみた")):
            self.assertEqual(edit.written_lines("".join(rows), limit), rows)
        self.assertEqual(edit.written_lines("周末去海边散步 早上七点南门集合出发", 23), ["周末去海边散步", "早上七点南门集合出发"])
        self.assertEqual(edit.written_lines("请打开 www.example.com/very/long/path 页面", 14), ["请打开", "www.example.com/very/long/path", "页面"])

    def test_mandarin_benchmark_caption_breaks(self):
        import wave
        from pathlib import Path

        if edit.word_bounds(["兔子不会发出笑声"]) == [None]:
            self.skipTest("no Swift compiler for the word tokenizer")
        fixture = json.loads((Path(__file__).parent / "fixtures/mandarin-reading.json").read_text())
        expected = [
            ["兔子不会发出笑声", "如果您在参观兔子园区时", "听见明显不来自游客方向的笑声",
             "离开园区前", "请把地图上的虚线撕下来握住", "在彻底离开动物园时", "不要离手"],
            ["与此同时", "作者并没有给出明确的真相", "从而给读者留下了巨大的想象空间"],
        ]
        for passage, wanted in zip(fixture["passages"], expected, strict=True):
            # Recreate the recording's measured level envelope without including the spoken audio.
            words = [{"w": t, "s": s - passage["start"], "e": e - passage["start"]} for t, s, e in passage["words"]]
            step = media.SR * fixture["level_step_ms"] // 1000
            rms = np.repeat(10 ** (np.asarray(passage["rms_db"]) / 20), step)
            tone = np.sin(2 * np.pi * 200 * np.arange(len(rms)) / media.SR)
            audio = self.media_dir / f"reading-{passage['start']}.wav"
            with wave.open(str(audio), "wb") as f:
                f.setparams((1, 2, media.SR, 0, "NONE", ""))
                f.writeframes((rms * tone * 32767).astype("<i2").tobytes())
            make_index(audio, words, language="zh")
            duration = passage["end"] - passage["start"]
            n = timeline.normalize({"size": "1080x1920", "video": [{"color": "#111111", "duration": duration}],
                                    "audio": [{"role": "voice", "source": str(audio), "end": duration}],
                                    "caption_style": {"keywords": ["笑声", "虚线", "矛盾", "真相", "想象空间"], "position": 0.7}})
            cues, look = captioning.caption_cues(n, spoken_words.speech_of(n))
            self.assertEqual((look["max_chars"], look["rows"]), (23, 2))
            lines = [text for _, _, text in captioning.plain(cues)]
            self.assertEqual([t.replace("\n", "") for t in lines], wanted)
            self.assertTrue(all(edit.width(row) <= 23 for t in lines for row in t.splitlines()))
            self.assertNotIn("并\n没有", "".join(lines))
            self.assertNotIn("给\n出", "".join(lines))
            # Identical word timings over a sustained tone carry no acoustic pause.
            with wave.open(str(audio), "wb") as f:
                f.setparams((1, 2, media.SR, 0, "NONE", ""))
                f.writeframes((tone * 8000).astype("<i2").tobytes())
            make_index(audio, words, language="zh")
            steady, _ = captioning.caption_cues(n, spoken_words.speech_of(n))
            self.assertEqual(captioning.plain(steady), edit.captions([(words, 0, duration, 0, 1)], 23, rows=2,
                                                                keywords=look["keywords"]))
        # rows break between whole words: not inside 怪谈, nor before a closing mark or a Japanese verb ending
        split_lines = lambda text, max_c: [t for _, _, t in edit.captions(
            [([{"w": c, "s": 0.2 * i, "e": 0.2 * i + 0.18} for i, c in enumerate(text)], 0.0, 9.0, 0.0, 1.0)], max_c, rows=2)]
        self.assertEqual(split_lines("中文世界规则怪谈的大规模流行", 23), ["中文世界规则\n怪谈的大规模流行"])
        self.assertEqual(split_lines("多数以《规则怪谈》为名的长篇小说", 23), ["多数以《规则怪谈》\n为名的长篇小说"])
        self.assertEqual(split_lines("東京に行きましたが雨が降っていました", 16), ["東京に\n行きましたが", "雨が\n降っていました"])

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

        # the agent's background keeps its colour around an HDR picture, and around a graded one
        def corner(path):
            return list(subprocess.run([media.ffmpeg(), "-v", "error", "-i", str(path), "-frames:v", "1", "-vf",
                                        "crop=8:8:0:0,scale=1:1,format=rgb24", "-f", "rawvideo", "-"],
                                       capture_output=True, check=True).stdout)
        sdr = make_video(self.media_dir / "sdr.mp4", duration=1.0, size="160x120", fps=15)
        for name, clip in (("hdr-pad.mp4", {"source": str(src)}), ("graded-pad.mp4", {"source": str(sdr), "look": {"brightness": 0.1, "saturation": 1.4}})):
            render.render_timeline({"size": "120x160", "fps": 15, "captions": False, "video": [
                {**clip, "fit": "pad", "background": "#2060C0"}]}, self.root / name)
            for got, want in zip(corner(self.root / name), (32, 96, 192)):
                self.assertLess(abs(got - want), 8, (name, corner(self.root / name)))
        # and through the transparent part of a picture, such as a logo's margin
        logo = self.media_dir / "logo.png"
        subprocess.run([media.ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=red:s=40x40,format=rgba,geq=r='255':g='0':"
                        "b='0':a='if(between(X,10,30)*between(Y,10,30),255,0)'", "-frames:v", "1", str(logo)], check=True)
        render.render_timeline({"size": "120x160", "fps": 15, "captions": False, "video": [
            {"image": str(logo), "duration": 1, "fit": "pad", "background": "#2060C0"}]}, self.root / "logo.mp4")
        margin = list(subprocess.run([media.ffmpeg(), "-v", "error", "-i", str(self.root / "logo.mp4"), "-frames:v", "1", "-vf",
                                      "crop=4:4:58:24,scale=1:1,format=rgb24", "-f", "rawvideo", "-"], capture_output=True, check=True).stdout)
        for got, want in zip(margin, (32, 96, 192)):
            self.assertLess(abs(got - want), 8, margin)

    def test_hdr_keeps_its_shades_on_a_blurred_copy_of_itself(self):
        src = self.media_dir / "ramp.mov"
        subprocess.run([media.ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=gray:s=1280x720:r=15:d=0.4,format=yuv420p10le,"
                        "geq=lum='80+720*X/W':cb=540:cr=520,setparams=colorspace=bt2020nc:color_primaries=bt2020:"
                        "color_trc=arib-std-b67:range=tv", "-c:v", "libx264", "-qp", "0", "-pix_fmt", "yuv420p10le", str(src)], check=True)
        shown = {}
        for fit, size in (("crop", "1280x720"), ("blur", "1280x1600")):
            out = self.root / f"{fit}.mp4"
            render.render_timeline({"size": size, "fps": 15, "captions": False, "fit": fit, "video": [{"source": str(src)}]}, out)
            shown[fit] = subprocess.run([media.ffmpeg(), "-v", "error", "-i", str(out), "-frames:v", "1", "-vf", "format=gray,crop=1280:720",
                                         "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
        crop, blur = (np.median(np.frombuffer(shown[fit], np.uint8).reshape(720, 1280), axis=0) for fit in ("crop", "blur"))
        self.assertLess(np.abs(crop - blur).mean(), .1)

    def test_split_passage_is_not_a_cut_inside_a_word(self):
        from framx import timeline
        src = make_video(self.media_dir / "talk.mp4", duration=3.0, size="640x360", fps=30)
        make_index(src, sample_words())
        clip = lambda a, b, fx: {"source": str(src), "in": a, "out": b, "fit": "crop", "focus": [fx, 0.5]}
        # one passage split at 0.80, inside "world." (0.66-1.12), to frame each part: the sound plays straight on
        split = timeline.normalize({"size": "360x640", "fps": 30, "video": [clip(0.2, 0.8, 0.4), clip(0.8, 2.9, 0.6)]})
        self.assertEqual([f for f in timeline_checks.timeline_findings(split) if "interrupts" in f["title"]], [])
        # and its sound plays straight through the seam, so "world." is heard and captioned whole
        one = timeline.normalize({"size": "360x640", "fps": 30, "video": [clip(0.2, 2.9, 0.5)]})
        seam = round(0.6 * sound.RATE)
        level = lambda x: float(np.sqrt((x[seam - 96:seam + 96] ** 2).mean()))
        self.assertGreater(level(sound.mix(split)[0]), 0.8 * level(sound.mix(one)[0]))
        self.assertIn("Hello world.", [t for _, _, t in captioning.plain(captioning.caption_cues(split, spoken_words.speech_of(split))[0])])
        # a voice track that starts while the first part plays does not break the passage apart
        narr = make_video(self.media_dir / "narr.mp4", duration=1.0, size="320x240", fps=30)
        make_index(narr, [{"w": "Yes.", "s": 0.3, "e": 0.6, "on": 0.28, "off": 0.62, "cut_after": 0.7, "cut_db": -60.0, "p": 0.9}])
        voiced = timeline.normalize({"size": "360x640", "fps": 30, "video": [clip(0.2, 0.8, 0.4), clip(0.8, 2.9, 0.6)],
                                     "audio": [{"source": str(narr), "role": "voice", "start": 0.3, "in": 0, "end": 1.0}]})
        self.assertEqual([f for f in timeline_checks.timeline_findings(voiced) if "interrupts" in f["title"]], [])
        # a real cut at the same point still clips the word
        cut = timeline.normalize({"size": "360x640", "fps": 30, "video": [clip(0.2, 0.8, 0.4), clip(1.5, 2.9, 0.6)]})
        found = [f for f in timeline_checks.timeline_findings(cut) if "interrupts" in f["title"]]
        self.assertEqual(len(found), 1)
        self.assertEqual((found[0]["title"], found[0]["facts"]), ("Cut interrupts “world.”", {"word": "world."}))
        self.assertEqual(found[0]["track"], {"kind": "video", "index": 0})

    def test_a_clip_sounds_to_the_end_of_its_frames(self):
        from fractions import Fraction
        src = make_video(self.media_dir / "tone.mp4", duration=3.0, size="320x240", fps=30)
        # the first clip, 0.585 s cut inside a tone, shows 18 frames: 0.6 s of the file
        n = timeline.normalize({"size": "320x240", "fps": 30, "captions": False, "video": [
            {"source": str(src), "in": 0.3, "out": 0.885}, {"source": str(src), "in": 1.8, "out": 2.4}]})
        x = np.abs(sound.mix(n)[0][:, 0])
        slot = round(n["video"][1]["start"] / Fraction(n["fps"]) * sound.RATE)
        end = int(np.flatnonzero(x[:slot])[-1]) + 1
        self.assertLess(slot - end, sound.RATE // 1000)  # no silence before the cut
        before, last = x[slot - 480:slot - 240].mean(), x[slot - 24:slot].mean()
        self.assertGreater(before, 0.05)
        self.assertLess(last, 0.2 * before)  # faded out, not stopped while loud

    def test_a_sound_that_ends_before_its_frames_fades_out(self):
        src = self.media_dir / "short-sound.mov"  # 2 s of picture, 1 s of sound
        subprocess.run([media.ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "color=c=0x203040:s=160x90:r=30:d=2",
                        "-f", "lavfi", "-i", "sine=f=440:d=1:r=48000", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                        "-c:a", "pcm_s16le", str(src)], check=True)
        n = timeline.normalize({"size": "160x90", "fps": 30, "captions": False,
                                "video": [{"source": str(src), "in": 0.5, "out": 1.5}]})
        x = np.abs(sound.mix(n)[0][:, 0])
        end = int(np.flatnonzero(x)[-1]) + 1
        self.assertAlmostEqual(end / sound.RATE, 0.5, delta=0.01)  # where the file's sound ends
        before, last = x[end - 480:end - 240].mean(), x[end - 24:end].mean()
        self.assertGreater(before, 0.02)
        self.assertLess(last, 0.2 * before)

    def test_a_slowed_clip_sounds_to_the_end_of_its_frames(self):
        from fractions import Fraction
        src = make_video(self.media_dir / "tone.mp4", duration=3.0, size="320x240", fps=30)
        for speed in (0.5, 0.75, 1.5):  # slowed down, ffmpeg's sound comes back a little shorter than it should
            with self.subTest(speed=speed):
                n = timeline.normalize({"size": "320x240", "fps": 30, "captions": False, "video": [
                    {"source": str(src), "in": 0.3, "out": 0.6, "speed": speed}, {"source": str(src), "in": 1.8, "out": 2.4}]})
                x = np.abs(sound.mix(n)[0][:, 0])
                slot = round(n["video"][1]["start"] / Fraction(n["fps"]) * sound.RATE)
                self.assertLess(slot - int(np.flatnonzero(x[:slot])[-1]) - 1, sound.RATE // 1000)

    def test_a_reversed_clip_sounds_back_through_its_frames(self):
        def source(name, sound_filter):
            path = self.media_dir / name
            subprocess.run([media.ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "color=c=0x203040:s=160x90:r=30:d=2",
                            "-f", "lavfi", "-i", sound_filter, "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "pcm_s16le",
                            str(path)], check=True)
            return str(path)
        reversed_mix = lambda src, a, b: np.abs(sound.mix(timeline.normalize({"size": "160x90", "fps": 30, "captions": False,
            "video": [{"source": src, "in": a, "out": b, "reverse": True}]}))[0][:, 0])
        # a click at 1.2 s; the 0.485 s from 0.9 get 15 frames, which show the file from 1.4 back to 0.9
        x = reversed_mix(source("click.mov", "aevalsrc='0.8*between(t,1.2,1.2005)':s=48000:d=2"), 0.9, 1.385)
        self.assertAlmostEqual(int(np.argmax(x)) / sound.RATE, 0.2, delta=0.001)
        # a file whose sound ends at 1.0 s: from 1.5 back to 0.5, the frames show 0.5 s with no sound, then the tone
        x = reversed_mix(source("short-sound.mov", "sine=f=440:d=1:r=48000"), 0.5, 1.5)
        start = int(np.flatnonzero(x)[0])
        self.assertAlmostEqual(start / sound.RATE, 0.5, delta=0.002)
        self.assertLess(x[start:start + 24].mean(), 0.2 * x[start + 480:start + 720].mean())  # faded in
        self.assertGreater(x[-480:-240].mean(), 0.02)

    def test_a_clip_sound_stops_at_its_out_point_before_a_word(self):
        from fractions import Fraction
        src = self.media_dir / "words.mov"  # tones for the words A, B and C; B starts 6 ms after the second clip's out point
        expr = ("0.3*sin(2*PI*300*t)*lt(t,0.48)+0.3*sin(2*PI*440*t)*between(t,1.2,2.03)"
                "+0.3*sin(2*PI*880*t)*between(t,2.04,2.6)+0.3*sin(2*PI*600*t)*between(t,2.7,2.95)")
        subprocess.run([media.ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "color=c=0x203040:s=160x90:r=30:d=3",
                        "-f", "lavfi", "-i", f"aevalsrc='{expr}':s=48000:d=3", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                        "-c:a", "pcm_s16le", "-shortest", str(src)], check=True)
        word = lambda w, on, off: {"w": w, "s": on, "e": off, "on": on, "off": off, "cut_after": off + 0.05, "cut_db": -60.0, "p": 0.9}
        n = timeline.normalize({"size": "160x90", "fps": 30, "captions": False, "video": [
            {"source": str(src), "in": 0.0, "out": 0.483}, {"source": str(src), "in": 1.0, "out": 2.034},
            {"source": str(src), "in": 2.7, "out": 2.95}]})
        second, third = n["video"][1], n["video"][2]
        self.assertGreater(1.0 + second["frames"] / 30, 2.06)  # its frames show the file 27 ms into B
        at = lambda f: round(f / Fraction(n["fps"]) * sound.RATE)
        out, end = at(second["start"]) + round(1.034 * sound.RATE), at(third["start"])  # the out point, the join
        make_index(src, [word("A.", 1.2, 2.03), word("B", 2.04, 2.6), word("C.", 2.7, 2.95)])
        x = np.abs(sound.mix(n)[0])
        self.assertEqual(float(x[out:end].max()), 0.0)  # nothing after the out point
        self.assertGreater(float(x[out - 480:out - 240].mean()), 0.05)  # A plays up to it
        make_index(src, [word("A.", 1.2, 2.03), word("C.", 2.7, 2.95)])  # an index without B: the sound fills the frames
        self.assertGreater(float(np.abs(sound.mix(n)[0][out + 288:end - 240]).mean()), 0.05)
        # a range preview's cached mix changes with the index too, though the source file does not
        filled, _, made = sound.preview_pcm(n, self.root)
        make_index(src, [word("A.", 1.2, 2.03), word("B", 2.04, 2.6), word("C.", 2.7, 2.95)])
        guarded, _, remade = sound.preview_pcm(n, self.root)
        self.assertEqual((made, remade), ("full mix", "full mix"))
        self.assertNotEqual(filled.read_bytes(), guarded.read_bytes())

    def test_the_word_guard_in_a_split_passage_at_speed_and_at_its_edges(self):
        from fractions import Fraction
        src = self.media_dir / "steady.mov"  # a steady tone, so the mix shows exactly where a clip's sound stops
        subprocess.run([media.ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "color=c=0x203040:s=160x90:r=30:d=4",
                        "-f", "lavfi", "-i", "sine=f=440:d=4:r=48000", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                        "-c:a", "pcm_s16le", str(src)], check=True)
        word = lambda w, on: {"w": w, "s": on, "e": on + 0.3, "on": on, "off": on + 0.3, "cut_after": on + 0.35, "cut_db": -60.0, "p": 0.9}
        # A passage from 1.0 to 2.034 between two other clips, its speed, and where a word B near its end starts: inside
        # the guard's window (20 ms before the out point to 20 ms after the frames end), then 10 ms outside it
        cases = {"split": ([1.0, 1.1, 2.034], 1.0, 2.04, 2.0967),  # one run of two clips; its window is 2.014 to 2.0867
                 "faster": ([1.0, 2.034], 1.5, 2.04, 2.08),        # 1.5x: 21 frames show the file to 2.05, the window ends at 2.07
                 "late": ([1.0, 2.034], 1.0, 2.0767, 2.0967),      # either side of the window's end, 2.0867
                 "early": ([1.0, 2.034], 1.0, 2.024, 2.004)}       # either side of its start, 2.014
        for name, (cuts, speed, inside, outside) in cases.items():
            with self.subTest(name):
                parts = [{"source": str(src), "in": a, "out": b, "speed": speed} for a, b in zip(cuts, cuts[1:])]
                n = timeline.normalize({"size": "160x90", "fps": 30, "captions": False, "video": [
                    {"source": str(src), "in": 0.0, "out": 0.483}, *parts, {"source": str(src), "in": 3.0, "out": 3.5}]})
                self.assertEqual(len(timeline.sound_runs(n)), 3)
                at = lambda f: round(f / Fraction(n["fps"]) * sound.RATE)
                start, end = at(n["video"][1]["start"]), at(n["video"][-1]["start"])
                out = start + round((cuts[-1] - cuts[0]) / speed * sound.RATE)
                self.assertGreater(end - out, 240)  # the frames show more than 5 ms past the out point
                make_index(src, [word("A", 1.2), word("B", inside)])  # A starts well inside the passage (in "split", past its first part)
                x = np.abs(sound.mix(n)[0][:, 0])
                self.assertEqual(float(x[out:end].max()), 0.0)  # the sound ends at the out point
                before = x[out - 480:out - 240].mean()
                self.assertGreater(before, 0.05)
                self.assertLess(x[out - 24:out].mean(), 0.2 * before)  # faded out, not stopped while loud
                make_index(src, [word("A", 1.2), word("B", outside)])  # B outside the window: the sound fills the frames
                self.assertGreater(float(np.abs(sound.mix(n)[0][out:end - 240]).mean()), 0.05)

    def test_a_voice_carried_across_a_cutaway_takes_over_from_the_clip(self):
        src = self.media_dir / "steady.mov"  # a steady tone: two copies of the same sound would show as a louder stretch
        subprocess.run([media.ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "color=c=0x203040:s=160x90:r=30:d=3",
                        "-f", "lavfi", "-i", "sine=f=440:d=3:r=48000", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                        "-c:a", "pcm_s16le", str(src)], check=True)

        def cutaway(start, cut):  # the clip shows 18 frames (to 0.9 of the file), then a card while its voice goes on
            return timeline.normalize({"size": "160x90", "fps": 30, "captions": False, "loudness": None, "video": [
                {"source": str(src), "in": 0.3, "out": 0.885}, {"color": "#101014", "duration": 1}],
                "audio": [{"source": str(src), "role": "voice", "start": start, "in": cut, "end": start + 0.8}]})
        out, frames, click = round(0.585 * sound.RATE), round(0.6 * sound.RATE), sound.RATE // 200
        n = cutaway(0.585, 0.885)  # at the out point's running time: the clip fades out as the track fades in
        self.assertEqual(sound.plays(n), {0: out + click})
        x = sound.mix(n)[0][:, 0]
        peak = lambda t: float(np.abs(x[round(t * sound.RATE):round(t * sound.RATE) + 48]).max())  # over 1 ms
        steady = peak(0.4)
        levels = [peak(t / 1000) / steady for t in range(570, 620)]
        self.assertLess(max(levels), 10 ** (2 / 20))  # never doubled (+6 dB)
        self.assertGreater(min(levels), 10 ** (-1 / 20))  # and no dip where they cross
        self.assertEqual(sound.plays(cutaway(0.6, 0.885)), {0: out + click})  # at the frames' end: 0.89-0.9 not heard twice
        self.assertEqual(sound.plays(cutaway(0.6, 0.9)), {0: frames})  # picking up where the frames end: no gap
        self.assertEqual(sound.plays(cutaway(0.585, 0.895)), {0: out + click})  # "in" off from the start: the start wins
        self.assertEqual(sound.plays(cutaway(0.575, 0.875)), {0: out})  # a track that starts early: the clip stops at its out point

    def test_a_word_the_index_gains_past_an_out_point_changes_every_frame(self):
        src = make_video(self.media_dir / "tone.mp4", duration=2.0, size="160x90", fps=30)
        n = timeline.normalize({"size": "160x90", "fps": 30, "captions": False,
                                "video": [{"source": str(src), "in": 0.0, "out": 1.02}]})  # 31 frames show the file to 1.033

        def layout():
            return render.frame_layout(n, captioning.caption_cues(n, spoken_words.speech_of(n, require_word_times=True)))
        make_index(src, [])
        before = layout()
        word = {"w": "B", "s": 1.03, "e": 1.3, "on": 1.03, "off": 1.3, "cut_after": 1.35, "cut_db": -60.0, "p": 0.9}
        make_index(src, [word])  # indexed again: a word starts past the out point, so the sound now stops there
        self.assertEqual(render.changed_ranges({"layout": before}, layout(), n["frames"]), [[0, n["frames"]]])

    def test_a_clip_edge_a_few_frames_from_a_shot_change_flashes(self):
        from framx import capcheck, shot_changes
        src = self.media_dir / "two-shots.mp4"  # a hard cut at 2.0 s, from dark blue to orange, found as the index finds shots
        subprocess.run([media.ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0x1f2b40:s=160x90:r=30:d=2",
                        "-f", "lavfi", "-i", "color=c=0xc08030:s=160x90:r=30:d=2", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
                        "-filter_complex", "[0][1]concat=n=2:v=1:a=0,drawbox=x='mod(t*60,120)':y=30:w=30:h=30:color=white:t=fill[v]",
                        "-map", "[v]", "-map", "2", "-t", "4", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                        "-c:a", "aac", str(src)], check=True)
        self.assertEqual([sh["s"] for sh in shot_changes.shots(src, media.probe(src))], [0.0, 2.0])
        # and a shot change at 1.0 s where the picture does not cut, as the index can find in fast movement
        make_index(src, [], shots=[{"i": 0, "s": 0.0, "e": 1.0}, {"i": 1, "s": 1.0, "e": 2.0}, {"i": 2, "s": 2.0, "e": 4.0}])
        spec = lambda *clips: {"size": "160x90", "fps": 30, "captions": False,
                               "video": [{"source": str(src), "in": a, "out": b, **(x[0] if x else {})} for a, b, *x in clips]}
        flash = lambda *clips: [f for f in timeline_checks.timeline_findings(timeline.normalize(spec(*clips))) if "flash" in f["title"]]
        # orange, then a clip that starts 0.1 s before the cut: three frames of blue between two orange shots
        found = flash((2.5, 3.3), (1.9, 3.5))
        self.assertEqual(len(found), 1)
        self.assertIn('"in" 1.90 s is 0.10 s before two-shots.mp4 cuts to another shot at 2.00 s, so 3 frames', found[0]["detail"])
        self.assertIn('set "in" to 2.00', found[0]["detail"])
        self.assertEqual(found[0]["track"], {"kind": "video", "index": 1})
        self.assertEqual((round(found[0]["at"], 2), round(found[0]["end"], 2)), (0.8, 0.9))
        # as rendered, the picture changes at the join and again three frames later, where the check says
        out = self.root / "flash.mp4"
        render.render_timeline(spec((2.5, 3.3), (1.9, 3.5)), out)
        self.assertEqual(capcheck.scene_cuts(out), [0.8, 0.9])
        # the same at a clip's end, and where a reversed clip plays that end first
        found = flash((0.5, 2.1))
        self.assertIn('"out" 2.10 s is 0.10 s after', found[0]["detail"])
        self.assertEqual(round(found[0]["at"], 2), 1.5)
        self.assertEqual(round(flash((0.5, 2.1, {"reverse": True}))[0]["at"], 2), 0.0)
        # on the cut, half a second before it, near a shot change that is no cut, quick cuts between clips, a picture
        # that plays straight on and a crossfade
        self.assertEqual(flash((2.5, 3.3), (2.0, 3.5)), [])
        self.assertEqual(flash((2.5, 3.3), (0.9, 1.8)), [])
        self.assertEqual(flash((2.5, 3.3), (1.5, 3.5)), [])
        self.assertEqual(flash((0.2, 0.45), (2.3, 2.55), (0.6, 0.85), (2.9, 3.15), (1.0, 1.25), (3.3, 3.55)), [])
        self.assertEqual(flash((0.5, 1.9), (1.9, 3.0)), [])
        self.assertEqual(flash((2.5, 3.3), (1.9, 3.5, {"transition": "fade"})), [])

    def test_caption_check_reads_captions_under_a_name_tag(self):
        from framx.capcheck import without_text_on_screen
        from framx.ocr import FPS
        line = lambda text, y=0.2: {"text": text, "conf": 0.9, "y": y}
        frames = [[line("Jerry Liu - LlamaIndex", 0.6), line("we shipped it last week")] for _ in range(int(2 * FPS))]
        rec = {"timeline": {"overlays": [{"kind": "text", "text": "Jerry Liu · LlamaIndex", "start": 0.0, "end": 2.0}]},
               "text_spans": [[0.0, 2.0], [1.5, 2.0]]}  # the name tag, and an end card over the last half second
        kept = without_text_on_screen(frames, rec)
        self.assertEqual([x["text"] for x in kept[0]], ["we shipped it last week"])  # the tag goes, the caption stays
        self.assertEqual(kept[-1], [])  # nothing is read under the card

    def test_caption_fonts_outside_the_table_are_measured_and_missing_ones_refused(self):
        from framx import memory
        self.assertEqual(timeline.caption_style({"font": "Menlo"}), {"font": "Menlo"})  # kept as given
        self.assertEqual(timeline.caption_style({"font": "arial black"}), {"font": "Arial Black"})
        # the probe measures the table's fonts as the table has them, so other fonts break into rows the same way.
        # The table's fonts without Chinese of their own draw it in PingFang SC, except Georgia (in Songti).
        for name, (face, latin, han) in timeline.CAPTION_FONTS.items():
            with self.subTest(font=name):
                if not PINGFANG and name == "PingFang SC":
                    self.skipTest(NO_PINGFANG)
                got = media.font(face)
                self.assertLess(abs(got[0] - latin) / latin, 0.05, (name, got))
                if not PINGFANG and name not in ("Georgia", "Hiragino Sans GB"):
                    self.skipTest(f"{NO_PINGFANG}, so libass draws {name}'s Chinese as empty boxes")
                self.assertLess(abs(got[1] - han) / han, 0.05, (name, got))
        for missing in ("Comic Sans", "Helvetica Rounded", "NoSuchFontXYZ", "Helvetica Light", "Menlo Bold", "微软雅黑"):
            self.assertIsNone(media.font(missing), missing)  # libass draws a fallback face for each
        for face in ("Helvetica", "Helvetica Neue Bold", "Helvetica Bold", "Helvetica Neue Light", "Menlo", "Monaco", "苹方-简"):
            with self.subTest(font=face):
                if not PINGFANG and face == "苹方-简":
                    self.skipTest(NO_PINGFANG)
                self.assertIsNotNone(media.font(face), face)  # libass draws each as itself
        n = timeline.normalize({"size": "1080x1920", "fps": 30, "video": [{"color": "#000000", "duration": 3}]})
        look = lambda font: captioning.caption_look({**n, "caption_style": {"font": font}})
        self.assertEqual(look("Impact")["face"], "Impact")
        self.assertGreater(look("Impact")["max_chars"], look("Arial Black")["max_chars"])  # narrow type fits more
        # a font that left the Mac after a render: its record still reads, as wide as Arial Black
        self.assertEqual(look("Comic Sans")["max_chars"], look("Arial Black")["max_chars"])
        tl = {"size": "1080x1920", "fps": 30, "video": [{"color": "#000000", "duration": 3}]}
        with self.assertRaises(ValueError) as e:
            render.render_timeline({**tl, "caption_style": {"font": "Comic Sans"}}, self.root / "x.mp4", dry_run=True)
        self.assertIn("not a font libass finds on this Mac", str(e.exception))
        self.assertIn("~/Library/Fonts", str(e.exception))
        self.assertIn('"font": null', str(e.exception))
        with self.assertRaises(ValueError):
            memory.set_defaults("reel", {"caption_style": {"font": "Comic Sans"}})
        memory.set_defaults("reel", {"caption_style": {"font": "Impact"}})

    def test_captions_in_a_measured_font_stay_inside_their_area(self):
        """Menlo draws wider than Arial Black: rows broken by its measured width stay inside the caption area of a
        9:16 frame. With Arial Black's width, "Every extraordinary" would be one row 960 px wide."""
        src = make_video(self.media_dir / "talk.mp4", duration=3.0, size="640x360", fps=30)
        said = ["Every", "extraordinary", "deed", "starts", "small."]
        make_index(src, [{"w": w, "s": 0.2 + 0.4 * k, "e": 0.55 + 0.4 * k, "on": 0.2 + 0.4 * k, "off": 0.55 + 0.4 * k}
                         for k, w in enumerate(said)])
        out = self.root / "menlo.mp4"
        render.render_timeline({"size": "1080x1920", "fps": 30, "fit": "pad", "caption_style": {"font": "Menlo"},
                                "video": [{"source": str(src)}]}, out, draft=True)
        cues = json.loads(render.record_path(out).read_text())["cues"]
        self.assertTrue(cues)
        self.assertEqual([t for _, _, t in cues], ["Every\nextraordinary", "deed starts\nsmall."])
        for s, e, text in cues:
            raw = subprocess.run([media.ffmpeg(), "-v", "error", "-ss", f"{(s + e) / 2:.2f}", "-i", str(out), "-frames:v", "1",
                                  "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, check=True).stdout
            band = np.frombuffer(raw, np.uint8).reshape(1920, 1080)[int(0.56 * 1920):int(0.76 * 1920)]  # below the picture
            lit = np.flatnonzero(band.max(axis=0) > 200)
            self.assertTrue(len(lit), text)
            self.assertGreaterEqual(lit[0], 0.1 * 1080, text)  # the area is 0.12 to 0.88 of the width
            self.assertLessEqual(lit[-1], 0.9 * 1080, text)

    def test_a_caption_file_is_read_as_libass_draws_it(self):
        own = self.root / "own.ass"
        own.write_text(ass(640, 360, [
            "Dialogue: 0,0:00:00.30,0:00:00.68,Caption,,0,0,0,,{\\c&H00FFFF&}Hello{\\c&HFFFFFF&} world.",  # karaoke,
            "Dialogue: 0,0:00:00.68,0:00:01.10,Caption,,0,0,0,,Hello {\\c&H00FFFF&\\fnImpact}world.",       # word by word
            "Dialogue: 1,0:00:00.30,0:00:01.10,Glow,,0,0,0,,{\\blur4}Hello world.",  # a layer under the caption
            "Dialogue: 0,0:00:00.30,0:00:01.10,Translation,,0,0,0,,Bonjour\\hle\\Nmonde.",
            "Dialogue: 0,0:00:01.20,0:00:01.50,Caption,,0,0,0,,{\\p1}m 0 0 l 100 0 100 100{\\p0}",  # a drawing, no text
            "Comment: 0,0:00:01.70,0:00:02.60,Caption,,0,0,0,,not drawn",
            "Dialogue: 0,0:00:01.70,0:00:09.00,Caption,,0,0,0,,Build fast.",
            "Dialogue: 0,0:00:05.00,0:00:06.00,Caption,,0,0,0,,after the end"]))
        got = timeline.caption_file(str(own), (640, 360), 3.0)
        self.assertEqual(got, {"path": str(own.resolve()), "captions": [[0.3, 1.1, "Hello world."], [1.7, 3.0, "Build fast."]],
                               "other": [[0.3, 1.1, "Bonjour le\nmonde."]]})
        self.assertEqual(timeline.caption_file_fonts(str(own)),
                         [('style "Caption"', "Arial"), ('style "Glow"', "Arial"), ('style "Translation"', "Georgia"),
                          ("line 15 (\\fn)", "Impact")])
        for v, says in ((None, None), ("own.ass", "give an absolute path"), (str(self.root / "own.srt"), "give an .ass script"),
                        (str(self.root / "gone.ass"), "no such file")):
            if says is None:
                self.assertIsNone(timeline.caption_file(v, (640, 360), 3.0))
                continue
            with self.assertRaises(ValueError) as e:
                timeline.caption_file(v, (640, 360), 3.0)
            self.assertIn(says, str(e.exception))
        for lines, size, says in (([], (640, 360), "no Dialogue lines"),
                                  (["Dialogue: 0,0:00:00.30,Caption,,0,0,0,,Hello"], (640, 360), "line 14: give Dialogue"),
                                  (["Dialogue: 0,0:00:00.30,0:00:01.00,Caption,,0,0,0,,Hello"], (1080, 1920),
                                   "PlayResX x PlayResY is 640x360, the output is 1080x1920")):
            own.write_text(ass(640, 360, lines))
            with self.assertRaises(ValueError) as e:
                timeline.caption_file(str(own), size, 3.0)
            self.assertIn(says, str(e.exception))

    def test_a_caption_file_is_burned_in_recorded_and_checked(self):
        from framx import memory
        src = make_video(self.media_dir / "talk.mp4", duration=3.0, size="640x360", fps=30)
        make_index(src, sample_words())
        memory.set_defaults("reel", {"captions": True, "caption_style": {"size": 1.25}})
        own = self.root / "own.ass"
        lines = ["Dialogue: 0,0:00:00.30,0:00:01.10,Caption,,0,0,0,,Hello world.",
                 "Dialogue: 0,0:00:00.30,0:00:01.10,Translation,,0,0,0,,Bonjour le monde.",
                 "Dialogue: 0,0:00:01.70,0:00:02.60,Caption,,0,0,0,,Build fast."]
        own.write_text(ass(640, 360, lines))
        tl = {"size": "640x360", "fps": 30, "purpose": "reel", "video": [{"source": str(src)}]}
        out, bare = self.root / "own.mp4", self.root / "bare.mp4"
        r = render.render_timeline({**tl, "caption_file": str(own)}, out, draft=True)
        render.render_timeline({**tl, "captions": False}, bare, draft=True)
        self.assertIn("own.ass: Caption lines 2, compared with the speech; lines in other styles 1, drawn only", r["described"])
        self.assertNotIn("captions", r["applied"])  # the profile's captions and look give way to the agent's file
        self.assertNotIn("caption_style", r["applied"])
        self.assertEqual(r["clipped"], [])
        rec = json.loads(render.record_path(out).read_text())
        self.assertEqual(rec["cues"], [[0.3, 1.1, "Hello world."], [1.7, 2.6, "Build fast."]])
        self.assertEqual(out.with_suffix(".srt").read_text(), edit.srt(rec["cues"]))
        self.assertEqual(rec["caption_box"], [0.0, 1.0])  # the check reads the whole frame
        self.assertEqual(rec["timeline"]["caption_file"]["other"], [[0.3, 1.1, "Bonjour le monde."]])
        self.assertEqual((rec["settings"]["captions"], rec["settings"]["caption_file"]), (False, "own.ass"))
        frame = lambda video: np.frombuffer(subprocess.run(
            [media.ffmpeg(), "-v", "error", "-ss", "0.7", "-i", str(video), "-frames:v", "1", "-f", "rawvideo", "-pix_fmt",
             "gray", "-"], capture_output=True, check=True).stdout, np.uint8).reshape(360, 640).astype(int)
        self.assertGreater(np.abs(frame(out) - frame(bare))[260:].max(), 100)  # the lines are drawn low in the frame
        # a line written for other words is found without watching the video
        own.write_text(ass(640, 360, [lines[0], "Dialogue: 0,0:00:01.70,0:00:02.60,Caption,,0,0,0,,Goodbye moon."]))
        found = render.render_timeline({**tl, "caption_file": str(own)}, out, dry_run=True)["clipped"]
        self.assertEqual(len(found), 1, found)
        self.assertIn('wrong caption words: own.ass has the Caption line "Goodbye moon." at 1.70-2.60 s', found[0])
        self.assertIn(".words.json", found[0])
        # over a clip without a transcript there is nothing to judge a line by here; check_video listens instead
        other = make_video(self.media_dir / "other.mp4", duration=2.0, size="640x360", fps=30)
        own.write_text(ass(640, 360, [lines[0], "Dialogue: 0,0:00:03.30,0:00:04.10,Caption,,0,0,0,,Second speaker here."]))
        found = render.render_timeline({**tl, "caption_file": str(own), "video": [{"source": str(src)}, {"source": str(other)}]},
                                       out, dry_run=True)["clipped"]
        self.assertEqual([x for x in found if "Second speaker" in x], [])
        make_index(other, [])  # b-roll indexed without speech: its sound plays, but nothing is known to be said there
        found = render.render_timeline({**tl, "caption_file": str(own), "video": [{"source": str(src)}, {"source": str(other)}]},
                                       out, dry_run=True)["clipped"]
        self.assertEqual([x for x in found if "Second speaker" in x], [])
        # framx's own captions as well: refused where both caption the same speech, drawn where the file only translates
        with self.assertRaises(ValueError) as e:
            render.render_timeline({**tl, "caption_file": str(own), "captions": True}, out, dry_run=True)
        self.assertIn("captions is true and caption_file has Caption lines at 0.30-1.10 s", str(e.exception))
        own.write_text(ass(640, 360, [lines[1]]))
        r = render.render_timeline({**tl, "caption_file": str(own), "captions": True}, out, draft=True)
        rec = json.loads(render.record_path(out).read_text())
        self.assertEqual([t for _, _, t in rec["cues"]], ["Hello world.", "Build fast."])  # framx's, as before
        self.assertEqual(rec["timeline"]["caption_file"]["captions"], [])
        self.assertTrue(rec["settings"]["captions"])
        # a file with no Caption lines over speech gets a note: nothing in it is compared with the speech
        r = render.render_timeline({**tl, "caption_file": str(own)}, out, dry_run=True)
        self.assertIn("none of its lines use the style Caption", render.report(r))
        # fonts libass would replace with Helvetica are refused before anything is drawn
        for style, line, says in (("Comic Sans", lines[0], 'style "Caption" asks for the font "Comic Sans"'),
                                  ("Arial", lines[0].replace("Hello", "{\\fnNoSuchFontXYZ}Hello"),
                                   'line 14 (\\fn) asks for the font "NoSuchFontXYZ"')):
            own.write_text(ass(640, 360, [line], font=style))
            with self.assertRaises(ValueError) as e:
                render.render_timeline({**tl, "caption_file": str(own)}, out, dry_run=True)
            self.assertIn(says, str(e.exception))
            self.assertIn("~/Library/Fonts", str(e.exception))
        # a record from before caption_file still checks
        n = rec["timeline"]
        n.pop("caption_file")
        self.assertEqual(timeline_checks.timeline_findings(n), [])

    def test_the_words_file_says_when_each_word_plays(self):
        src = make_video(self.media_dir / "talk.mp4", duration=3.0, size="640x360", fps=30)
        words = sample_words()
        words[2] = {**words[2], "lang": "fr"}  # "Build", in another language: in the words, in no caption
        make_index(src, words)
        out = (self.root / "fast.mp4").resolve()
        tl = {"size": "640x360", "fps": 30, "video": [
            {"title": ["Fast"], "duration": 1.0},
            {"source": str(src), "in": 0.2, "out": 2.8, "speed": 2, "transition": {"type": "fade", "duration": 0.3}}]}
        r = render.render_timeline(tl, out, dry_run=True)
        path = out.with_name("fast.words.json")
        self.assertEqual(r["words"], {"path": str(path), "words": 4, "captions": 2})
        self.assertIn(f"words as they play, in output seconds: {path} (4 words", render.report(r))
        got = json.loads(path.read_text())
        self.assertEqual((got["output"], got["size"], got["sources"]), (str(out), [640, 360], [str(src.resolve())]))
        start = render.timeline.times(r["timeline"])[1][0]  # the clip starts in the fade, 0.7 s in
        for w in got["words"]:
            self.assertAlmostEqual(w["s"], start + (w["at"] - 0.2) / 2, delta=0.002)
        self.assertEqual([w.get("lang") for w in got["words"]], [None, None, "fr", None])
        timed = {(w["w"], w["s"], w["e"]) for w in got["words"]}
        rows = [x for c in got["cues"] for row in c["rows"] for x in row]
        self.assertEqual([x["w"] for x in rows], ["Hello", "world.", "fast."])
        self.assertTrue(all((x["w"], x["s"], x["e"]) in timed for x in rows))
        # with framx's captions off the grouping is the same; a real render writes it too
        render.render_timeline({**tl, "captions": False}, out, draft=True)
        self.assertEqual(json.loads(path.read_text())["cues"], got["cues"])
        # with nothing indexed playing, the file says so rather than keeping the words of an earlier timeline
        render.render_timeline({**tl, "video": tl["video"][:1]}, out, dry_run=True)
        self.assertEqual({k: json.loads(path.read_text())[k] for k in ("words", "cues", "sources")},
                         {"words": [], "cues": [], "sources": []})

    def test_a_render_changed_in_place_is_adopted_and_a_new_render_says_it_left_the_change_out(self):
        from framx import review
        src = make_video(self.media_dir / "talk.mp4", duration=3.0, size="640x360", fps=30)
        out = (self.root / "clip.mp4").resolve()
        tl = {"size": "640x360", "fps": 30, "captions": False, "video": [{"source": str(src), "in": 0.0, "out": 2.0}]}
        render.render_timeline(tl, out)
        rework(out)  # a grey grade written over the render
        self.assertEqual(render.changed_after(out)["output"], str(out))
        with self.assertRaisesRegex(ValueError, "changed after framx rendered it.*call adopt"):
            render.render_timeline(tl, out)
        with self.assertRaisesRegex(ValueError, "say what you changed"):
            review.adopt(out, "  ")
        self.assertIn(f"adopted {out}: grey grade.", review.adopt(out, " grey\n grade "))
        rec = json.loads(render.record_path(out).read_text())
        self.assertTrue(render.rendered_here(out))
        self.assertEqual((rec["outside"], rec["history"]), (["grey grade"], []))  # not a new version
        self.assertIsNone(render.changed_after(out))
        with self.assertRaisesRegex(ValueError, "nothing to adopt"):
            review.adopt(out, "grey grade")
        r = render.render_timeline(tl, out)
        self.assertIn("this replaced a version with changes made outside framx (grey grade), which are not in this render",
                      render.report(r))
        rec = json.loads(render.record_path(out).read_text())
        self.assertNotIn("outside", rec)
        self.assertEqual([h["outside"] for h in rec["history"]], [["grey grade"]])

    def test_adopt_refuses_a_file_that_is_no_longer_the_edit(self):
        from framx import review
        src = make_video(self.media_dir / "talk.mp4", duration=3.0, size="640x360", fps=30)
        out = (self.root / "clip.mp4").resolve()
        tl = {"size": "640x360", "fps": 30, "captions": False, "video": [{"source": str(src), "in": 0.0, "out": 2.0}]}
        for args, refusal in ((("-t", "1.5", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "copy"), "moved the timing"),
                              (("-vf", "scale=320:180", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "copy"), "another size")):
            out.unlink(missing_ok=True)
            render.render_timeline(tl, out)
            rework(out, *args)
            with self.assertRaisesRegex(ValueError, refusal):
                review.adopt(out, "my cut")
            self.assertIsNone(render.changed_after(out))  # treated as a file framx did not render
            with self.assertRaisesRegex(ValueError, "already exists and framx did not render it"):
                render.render_timeline(tl, out)
        # sound a tenth of a second longer, as ffmpeg's loudnorm can leave it, is still the edit
        out.unlink()
        render.render_timeline(tl, out)
        rework(out, "-c:v", "copy", "-af", "apad=pad_dur=0.12", "-c:a", "aac")
        self.assertAlmostEqual(media.probe(out)["duration"], 2.12, delta=0.02)
        self.assertIn("adopted", review.adopt(out, "loudness evened out"))
        with self.assertRaisesRegex(LookupError, "not rendered by framx"):
            review.adopt(src, "a grade")

    def test_framing_counts_cut_faces_not_cropped_shoulders(self):
        from framx.crop_checks import cut_side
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

    def test_versions_that_share_a_cache_keep_their_own_helpers(self):
        """An older framx can build its helper after a newer one was installed, and the two do not speak alike."""
        (media.cache_dir() / "bin").unlink()  # the tests share their helpers there
        old = media.cache_dir() / "bin" / "look"
        old.parent.mkdir(parents=True)
        old.write_text("old")

        def build(args, **_):
            Path(args[-1]).write_text("new")
            return subprocess.CompletedProcess(args, 0)
        with mock.patch.object(media, "capture", side_effect=build) as compiled:
            for _ in range(2):
                self.assertEqual(Path(media.compile_swift("look.swift", "look", "follow")).read_text(), "new")
        self.assertEqual(compiled.call_count, 1)

    def test_media_follow_sound_index_capcheck_lessons_edge_cases(self):
        import subprocess
        import numpy as np
        from framx import capcheck, follow, index, lessons, ocr, sound_checks, voice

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
        self.assertEqual(sound_checks.sound_problems(no_audio, None), [])
        self.assertEqual(sound_checks.sound_report(no_audio, None), ["sound: the video has no sound"])
        title_out = self.root / "title-only.mp4"
        render.render_timeline({"size": "320x240", "fps": 15, "captions": False,
                                "video": [{"title": ["Hello"], "duration": 1.0, "background": "#101014"}]}, title_out)
        chk = capcheck.check_video(title_out)
        self.assertEqual(chk["findings"], [])

        # ocr.tokens preserves non-Latin scripts while keeping Latin normalization.
        self.assertEqual(ocr.tokens("안녕하세요 세계"), ["안녕하세요", "세계"])
        self.assertEqual(ocr.tokens("Привет, мир!"), ["привет", "мир"])
        self.assertEqual(ocr.tokens("you re colour stigmatising café"), ["you", "are", "color", "stigmatizing", "cafe"])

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
        import numpy as np
        from framx import cloud, follow, index, ocr, sound_checks

        # 1. Non-decomposing Latin characters fold cleanly without splitting or apostrophe-gluing.
        self.assertEqual(ocr.tokens("ma sœur"), ["ma", "soeur"])
        self.assertEqual(ocr.tokens("det søde"), ["det", "sode"])
        self.assertEqual(ocr.tokens("die Straße"), ["die", "strasse"])
        self.assertEqual(ocr.tokens("na mały"), ["na", "maly"])
        self.assertEqual(ocr.tokens("København"), ["kobenhavn"])
        self.assertEqual(ocr.tokens("Işık"), ["isik"])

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
        self.assertFalse(any("dead air" in f["detail"] for f in sound_checks.sound_problems(anti_mp4, None)))
        self.assertFalse(any("silent throughout" in line for line in sound_checks.sound_report(anti_mp4, None)))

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
        with mock.patch("framx.cloud.httpx.post", return_value=_FakeResp()):
            got = cloud.listen({"base": "https://example.invalid", "host": "example.invalid", "key": "k", "model": "m", "extra": {}},
                               np.zeros(1600, dtype=np.float32))
            self.assertEqual(got, "hello")

        # 9. Rebuilding a speech=False index with speech=True runs language detection instead of forcing 'en'.
        shot_vid = make_video(self.media_dir / "non_en.mp4", duration=1.5)
        with mock.patch("framx.index.shots_with_tags", return_value=[]):
            meta0 = index.build(shot_vid, speech=False, use_cloud=False)
        self.assertFalse(meta0["speech"])
        called_detect = []
        with mock.patch("framx.index.detect_language", side_effect=lambda a, r: (called_detect.append(True), "fr")[1]), \
                mock.patch("framx.index.decode", return_value=[{"w": "Bonjour.", "s": 0.1, "e": 0.5, "p": 0.9}]), \
                mock.patch("framx.index.other_languages", return_value=([], {})), \
                mock.patch("framx.index.shots_with_tags", return_value=[]):
            meta = index.build(shot_vid, speech=True, use_cloud=False)
            self.assertEqual(len(called_detect), 1)
            self.assertEqual(meta["language"], "fr")
            self.assertTrue(meta["language_detected"])

    def test_layout_fields_are_checked_and_described(self):
        src = make_video(self.media_dir / "wide.mp4", duration=2.0)
        card = picture(self.media_dir / "card.png", 400, 800, "0x204060")
        clip = lambda **k: {"source": str(src), "in": 0.0, "out": 1.0, **k}
        norm = lambda video, **tl: timeline.normalize({"size": "360x640", "fps": 30, "video": video, **tl})
        n = norm([clip(fit="pad"), clip(background="blur"), clip(background=str(card)), {"title": ["End"], "duration": 1}],
                 background="#112233")
        self.assertEqual([c.get("background") for c in n["video"]], ["#112233", "blur", str(card.resolve()), "blur"])
        self.assertIn("the whole picture on #112233", timeline.describe(n))
        self.assertEqual(norm([clip()])["video"][0]["background"], "#000000")
        for bad, says in (({"background": "navy"}, 'video clip 1 background: give a colour as "#RRGGBB", "blur", or the '
                                                   "absolute path of a picture, not 'navy'"),
                          ({"background": str(src)}, "absolute path of a picture"),  # a video is no background
                          ({"background": "#12345"}, 'give a colour as "#RRGGBB"'),
                          ({"focus": ["follow", [0.5, 0.5]]}, r"two points \[\[x, y\], \[x, y\]\] to show two crops"),
                          ({"focus": [[0.3, 0.4], [0.7, 1.4]]}, "each from 0 to 1")):
            with self.assertRaisesRegex(ValueError, says):
                norm([clip(**bad)])
        with self.assertRaisesRegex(ValueError, "two points split one clip into two crops; give them on that clip"):
            norm([clip()], focus=[[0.3, 0.4], [0.7, 0.4]])
        two = norm([clip(focus=[[0.3, 0.4], [0.72, 0.4]])])
        self.assertTrue(timeline.split(two["video"][0]))
        self.assertIn("split: top around [0.30, 0.40], bottom around [0.72, 0.40]", timeline.describe(two))
        wide = timeline.normalize({"size": "640x360", "video": [clip(focus=[[0.3, 0.4], [0.72, 0.4]])]})
        self.assertIn("split: left around [0.30, 0.40], right around [0.72, 0.40]", timeline.describe(wide))
        # the same picture on another background is a cut the eye sees
        seen = norm([clip(fit="pad"), {**clip(fit="pad", background="#FFFFFF"), "in": 1.0, "out": 2.0}])
        self.assertEqual(timeline.seamless(seen), set())

    def test_a_picture_that_leaves_room_moves_clear_of_the_captions(self):
        """Real renders in 9:16, 4:5, 1:1 and 16:9 frames of pictures from 1:1 to 2.39:1 shown whole on a colour: a
        picture whose centred bottom edge would fall in the caption block moves up above it when 0.06 of the frame
        stays above, otherwise down so the captions sit on it; no picture's edge crosses the captions."""
        pics = [picture(self.media_dir / f"p{k}.png", pw, ph, "white") for k, (pw, ph) in
                enumerate([(400, 400), (400, 300), (640, 360), (478, 200)])]
        for size in ("180x320", "192x240", "200x200", "320x180"):
            out = self.root / f"pad-{size}.mp4"
            video = [{"image": str(p), "duration": 0.2, "fit": "pad", "background": "#204060"} for p in pics]
            render.render_timeline({"size": size, "fps": 30, "video": video,
                                    "subtitles": [{"start": 0, "end": 0.8, "text": "."}]}, out)
            w, h = map(int, size.split("x"))
            top, bottom = json.loads(render.record_path(out).read_text())["caption_box"]
            for k, (pw, ph) in enumerate([(400, 400), (400, 300), (640, 360), (478, 200)]):
                rows = np.flatnonzero(frame_rgb(out, 6 * k + 3, w, h)[:, int(0.6 * w)].min(axis=1) > 240)
                got = (rows[0] / h, (rows[-1] + 1) / h)
                tall = min(1.0, (w / h) / (pw / ph))
                low = 0.5 + tall / 2  # its bottom edge, centred
                if top - 0.02 <= low <= bottom + 0.02:
                    low = top - 0.02 if top - 0.02 - tall >= 0.06 else min(1.0, bottom + 0.02)
                self.assertAlmostEqual(got[1], low, delta=2.5 / h, msg=f"{pw}x{ph} picture in {size}")
                self.assertAlmostEqual(got[0], low - tall, delta=2.5 / h, msg=f"{pw}x{ph} picture in {size}")
                self.assertFalse(top + 1 / h < got[1] < bottom - 1 / h, f"{pw}x{ph} picture in {size} crosses the captions")
                if got[0] > 2 / h:
                    self.assertTrue(np.allclose(frame_rgb(out, 6 * k + 3, w, h)[1, 1], (32, 64, 96), atol=12))  # the colour
        # 4:3 into 9:16, the TED case: the picture goes from 0.17 to 0.59 of the height, the captions below it
        rows = np.flatnonzero(frame_rgb(self.root / "pad-180x320.mp4", 9, 180, 320)[:, 108].min(axis=1) > 240)
        self.assertEqual((round(rows[0] / 320, 2), round((rows[-1] + 1) / 320, 2)), (0.17, 0.59))
        # a blurred copy and a picture of the agent's behind it place it the same way; with no captions it is centred
        for name, extra in (("blur", {"fit": "blur"}), ("card", {"fit": "pad", "background": str(pics[2])}), ("none", None)):
            out = self.root / f"{name}.mp4"
            render.render_timeline({"size": "180x320", "fps": 30, "video": [{"image": str(pics[1]), "duration": 0.2,
                                                                             **(extra or {"fit": "pad"})}],
                                    "subtitles": [{"start": 0, "end": 0.2, "text": "."}] if extra else []}, out)
            col = frame_rgb(out, 3, 180, 320)[:, 108]
            if name == "card":  # white all over: the card fills the frame around the picture
                self.assertTrue((col.min(axis=1) > 240).all())
                continue
            rows = np.flatnonzero(col.min(axis=1) > 240)  # the blurred copy is darkened
            self.assertEqual((round(rows[0] / 320, 2), round((rows[-1] + 1) / 320, 2)), (0.17, 0.59) if extra else (0.29, 0.71))

    def test_a_split_shows_two_crops_with_captions_on_the_seam(self):
        two = picture(self.media_dir / "two.png", 640, 360, "red", "drawbox=x=320:y=0:w=320:h=360:color=blue:t=fill")
        for size, zoom in (("360x640", None), ("640x360", None), ("360x640", [1.5, 1.5])):
            out = self.root / f"split-{size}-{bool(zoom)}.mp4"
            render.render_timeline({"size": size, "fps": 30, "video": [{"image": str(two), "duration": 0.3, "zoom": zoom,
                                                                        "focus": [[0.1, 0.5], [0.9, 0.5]]}]}, out)
            w, h = map(int, size.split("x"))
            self.assertEqual((media.probe(out)["width"], media.probe(out)["height"]), (w, h))
            f = frame_rgb(out, 4, w, h)
            first, second = (f[h // 4, w // 2], f[3 * h // 4, w // 2]) if h > w else (f[h // 2, w // 4], f[h // 2, 3 * w // 4])
            self.assertGreater(first[0], 180)  # the first point's crop, from the red left of the picture, first
            self.assertGreater(second[2], 180)  # the second, from the blue right
        src = make_video(self.media_dir / "talk.mp4", duration=3.0)
        make_index(src, sample_words())
        out = self.root / "split-talk.mp4"
        res = render.render_timeline({"size": "360x640", "fps": 30, "video": [
            {"source": str(src), "in": 0.2, "out": 2.8, "focus": [[0.3, 0.4], [0.7, 0.4]]}]}, out)
        top, bottom = json.loads(render.record_path(out).read_text())["caption_box"]
        self.assertLess(top, 0.5)  # on the seam: two rows centred on it, one row just under it
        self.assertEqual(bottom, 0.559)
        self.assertEqual(res["notes"], [])
        # with a clip that fills the frame, the captions keep their place and the render says how to move them
        res = render.render_timeline({"size": "360x640", "fps": 30, "video": [
            {"source": str(src), "in": 0.2, "out": 1.3, "focus": [[0.3, 0.4], [0.7, 0.4]]},
            {"source": str(src), "in": 1.6, "out": 2.8}]}, self.root / "split-and-one.mp4")
        self.assertEqual(json.loads(render.record_path(self.root / "split-and-one.mp4").read_text())["caption_box"][1], 0.73)
        self.assertIn('video clip 1 stacks two crops and other clips show one picture, so the captions keep their usual place, '
                      'over the lower crop: give caption_style "position": 0.559', res["notes"][0])


def picture(path, w: int, h: int, colour: str, draw: str = ""):
    """A still of one colour, with ffmpeg drawing on it."""
    subprocess.run([media.ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c={colour}:s={w}x{h}" + (f",{draw}" if draw else ""),
                    "-frames:v", "1", str(path)], check=True)
    return path


def frame_rgb(video, k: int, w: int, h: int) -> np.ndarray:
    """Frame k of a video, as rows of RGB pixels."""
    raw = subprocess.run([media.ffmpeg(), "-v", "error", "-i", str(video), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, h, w, 3)[k]


if __name__ == "__main__":
    unittest.main()
