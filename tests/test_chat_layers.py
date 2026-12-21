"""Cross-client edit requests with one persistent, independently revisable timeline."""
import asyncio
from copy import deepcopy
import json
import subprocess
import sys
from unittest import mock

from mcp import Client
import numpy as np
from PIL import Image

from framx import headless, media, render, review, server, timeline
from tests.helpers import IsolatedTestCase, make_music, make_video


class TestChatLayers(IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.clip = str(make_video(self.media_dir / "ref.mp4", size="320x180").resolve())
        self.out = self.root / "result.mp4"

    def test_overview_has_the_same_frames_and_more_room_for_titles(self):
        from io import BytesIO
        plain = headless.edit_video(self.out, video=self.clip, check="media")
        marked = headless.edit_video(self.root / "marked.mp4", video=self.out,
                                     add_text={"text":"Start", "end":.5}, check="media")
        plain["frame_times"] = marked["frame_times"]
        with Image.open(BytesIO(headless.sheet(plain))) as overview, Image.open(BytesIO(headless.sheet(marked))) as detail:
            self.assertGreater(detail.width, overview.width)
            self.assertGreater(detail.height, overview.height)

    def test_shared_clock_and_pointers(self):
        request = {"video": [{"file": self.clip, "start": .2, "end": 2.4}],
                   "overlays": [{"video": self.clip, "in": .9, "start": .1, "end": .7, "box": [.4, .1, .45, .45]}],
                   "audio": [{"source": self.clip, "start": .1, "in": .3, "out": 1.8, "speed": 1.5}],
                   "subtitles": [{"text": "Sound", "start": .5, "end": 1.2}],
                   "caption_style": {"position": [.35, .68]}, "captions": False}
        initial = deepcopy(request)
        result = headless.edit_video(self.out, video=self.clip, timeline=request, check="media")
        self.assertEqual(request, initial)
        saved = review.record(self.out)["request"]
        self.assertEqual(saved["video"], [{"source": self.clip, "in": .2, "out": 2.4}])
        self.assertEqual(saved["overlays"][0]["source"], self.clip)
        self.assertEqual(saved["caption_style"], {"position": .68, "area": [0, .7]})
        self.assertAlmostEqual(saved["audio"][0]["end"], 1.1)
        self.assertNotIn("out", saved["audio"][0])
        change = self.root / "again.mp4"
        headless.edit_video(change, video=self.out, version=result["version"], check="media",
                            replace={"/video/0/start": .3, "/video/0/end": 2.3})
        self.assertEqual(review.record(change)["request"]["video"][0]["in"], .3)
        self.assertEqual(review.record(change)["timeline"]["frames"], 60)
        self.assertEqual(timeline.caption_style({"position": [.5, .68]}), {"position": .68})

    def test_append_fades_and_snapshot_without_losing_first_edit(self):
        logo = self.root / "badge.png"
        Image.new("RGBA", (64, 36), (244, 40, 0, 255)).save(logo)
        args = {"image": str(logo), "box": [.6, .1, .2, .2], "fade": [.6, 0]}
        first = headless.edit_video(self.out, video=self.clip, overlays=args, sidecars="none", check="media")
        self.assertTrue(first["same_audio_packets"])
        pixels = media.capture([media.ffmpeg(), "-v", "error", "-i", str(self.out), "-vf", "crop=2:2:224:36",
                                "-pix_fmt", "rgb24", "-f", "rawvideo", "-"], check=True).stdout
        red = np.frombuffer(pixels, dtype=np.uint8).reshape(-1, 12)[:, 0]
        self.assertLess(red[0], 60)
        self.assertTrue(95 < red[9] < 182)
        self.assertGreater(red[-1], 210)
        labelled = self.root / "labelled.mp4"
        spec = {"text": "Notes", "position": "bottom", "fade": [0, .2]}
        title = headless.edit_video(labelled, video=self.out, add_text=spec, sidecars="none", check="media")
        self.assertTrue(title["same_audio_packets"])
        saved = review.record(labelled)
        self.assertEqual(saved["request"]["overlays"][0], args)
        self.assertIn(r"\fad(0,200)", render.script(saved["timeline"], [], render.caption_look(saved["timeline"])))
        copy = self.root / "copy.mp4"
        with mock.patch.object(render, "_encode", side_effect=AssertionError("a copy must not re-encode")):
            result = headless.edit_video(copy, video=labelled, sidecars="none", check="media")
        self.assertEqual(result["reused"], "movie")
        self.assertEqual(labelled.read_bytes(), copy.read_bytes())
        self.assertEqual(headless.prepare_edit(copy)["timeline"]["overlays"], saved["request"]["overlays"])
        trimmed = self.root / "part.mp4"
        headless.edit_video(trimmed, video=copy, trim=[.7, 0], speed=2, check="media", sidecars="none")
        record = review.record(trimmed)
        self.assertEqual(record["request"]["video"][0]["source"], self.clip)
        self.assertEqual([o["fade"] for o in record["timeline"]["overlays"]], [0, [0, .1]])

    def test_append_music_without_changing_picture(self):
        music = make_music(self.root / "lo.wav")
        headless.edit_video(self.out, video=self.clip, add_text={"text": "Hold"}, sidecars="none")
        track = {"source": str(music), "in": 2, "out": 5, "gain": -10, "fade_out": .3}
        dest = self.root / "new.mp4"
        r = headless.edit_video(dest, video=self.out, audio=track, check="media")
        self.assertEqual(r["reused"], "picture")
        saved = review.record(dest)["request"]
        self.assertEqual(saved["audio"][0]["end"], 3)
        self.assertEqual(saved["overlays"][0]["text"], "Hold")
        self.assertEqual(saved["video"][0]["source"], self.clip)

    def test_replace_only_the_mix_then_caption_only_the_new_voice(self):
        from framx import sound
        from tests.helpers import make_index, sample_words
        bed = make_music(self.root / "bed.wav")
        voice = make_video(self.media_dir / "guide.mp4", tone_hz=715)
        audio = {"source": str(voice), "role": "voice", "replace": True}
        headless.edit_video(self.out, video=self.clip, audio={"source":str(bed)},
                            add_text={"text":"Page one", "end":1.1}, check="media")
        changed = self.root / "new voice.mp4"
        result = headless.edit_video(changed, video=self.out, audio=audio, codec="copy", check="media")
        self.assertTrue(result["same_video_packets"])
        self.assertFalse(result.get("same_audio_packets"))
        saved = review.record(changed)["request"]
        self.assertTrue(saved["video"][0]["mute"])
        self.assertEqual(saved["audio"], [{"source":str(voice), "role":"voice"}])
        self.assertEqual(saved["overlays"][0]["text"], "Page one")
        self.assertEqual(review.record(self.out)["request"]["audio"][0]["source"], str(bed))
        decoded = [sound.decode(p, .4, .5)[:,0] for p in (changed, voice, self.clip)]
        self.assertGreater(np.corrcoef(decoded[0], decoded[1])[0,1], .99)
        self.assertLess(abs(np.corrcoef(decoded[0], decoded[2])[0,1]), .02)
        self.assertTrue(audio["replace"])
        called = []

        def index_voice(path, **kwargs):
            called.append(str(path))
            return make_index(voice, sample_words())

        with mock.patch("framx.headless.index.build", side_effect=index_voice):
            output = self.root / "captioned.mp4"
            headless.edit_video(output, video=self.out, audio=audio, captions=True, check="media")
            self.assertEqual(called, [str(voice.resolve())])
            self.assertIn("Hello", output.with_suffix(".srt").read_text())
            with self.assertRaisesRegex(ValueError, "captions"):
                headless.edit_video(self.root / "another.mp4", video=output, audio=audio, dry_run=True)

    def test_ambiguous_unsafe_or_conflicting_fields_stop_before_encoding(self):
        for args, reason in [
                ({"timeline": {"video": [{"file": self.clip, "source": self.clip}]}}, "source alone"),
                ({"timeline": {"video": [{"source": self.clip, "start": 0, "in": .2}]}}, "in alone"),
                ({"audio": {"source": self.clip, "out": 1, "end": 2}}, "Remove out"),
                ({"audio": {"source": self.clip, "out": 1, "loop": True}}, "Remove out"),
                ({"audio": {"source": self.clip}, "mute": True}, "mute"),
                ({"audio": {"source": self.clip, "replace": 1}}, "audio.replace"),
                ({"audio": {"source": self.clip, "replace": True}, "music_bed": "start"}, "music_bed"),
                ({"overlays": {"video": self.clip, "text": "No"}}, "one source"),
                ({"overlays": {"text": "No", "fade": [.2]}}, "fade"),
                ({"overlays": {"text": "No", "fade": [0, -1]}}, "fade"),
                ({"timeline": {"video": [{"file": self.clip}]}, "cuts": [[.1, .5]]}, "selections"),
                ({"replace": {"/video/0/in": 1}}, "prepare_edit")]:
            with self.subTest(args=args), self.assertRaisesRegex(ValueError, reason):
                headless.edit_video(self.out, video=self.clip, dry_run=True, **args)
        with self.assertRaisesRegex(ValueError, "only once"):
            headless._patched({"video": [{"source": self.clip, "in": 1}]}, {"/video/0/in": 2, "/video/0/start": 0})
        self.assertFalse(self.out.exists())

    def test_audio_only_edits_preserve_original_h264_at_every_timestamp(self):
        args = {"video": self.clip, "sidecars": "none", "check": "media"}
        for i, change in enumerate(({"mute": True, "codec": "copy"}, {"loudness": -17}, {"audio": {"source": self.clip, "role": "effect"}})):
            output = self.root / f"sound{i}.mp4"
            with self.subTest(change=change), mock.patch.object(render, "graph", side_effect=AssertionError("rebuilt picture")):
                r = headless.edit_video(output, **args, **change)
                self.assertTrue(r["same_video_packets"])
                self.assertEqual(r["media"]["audio"], not change.get("mute"))
                self.assertIn("Video packets", headless.summary(r))
                self.assertEqual(review.record(output)["request"]["video"][0]["source"], self.clip)
        for i, change in enumerate(({"trim": [.2, .2]}, {"add_text": {"text": "Hello"}}, {"size": "320x240"},
                                    {"region": [.1, .1, .8, .8]}, {"fps": "24"})):
            output = self.root / f"changed{i}.mp4"
            with self.subTest(change=change):
                r = headless.edit_video(output, mute=True, **args, **change)
                self.assertNotIn("same_video_packets", r)
        with mock.patch("framx.smart_copy.packets", side_effect=[["old"], ["new"]]), self.assertRaisesRegex(ValueError, "timing"):
            headless.edit_video(self.out, mute=True, codec="copy", **args)
        self.assertFalse(self.out.exists())

    def test_hevc_is_an_editable_delivery_choice_and_copy_never_reencodes(self):
        args = {"video": self.clip, "sidecars": "none", "check": "media"}
        for dry in (True, False):
            with self.assertRaisesRegex(ValueError, "complete"):
                headless.edit_video(self.out, trim=[.2, .5], codec="copy", dry_run=dry, **args)
        first = headless.edit_video(self.out, codec="h265", add_text={"text": "One"}, **args)
        self.assertTrue(first["media"]["format"].startswith("hevc"))
        self.assertTrue(first["same_audio_packets"])
        second = self.root / "second.mp4"
        again = headless.edit_video(second, video=self.out, replace_text=["One", "Two"], check="media")
        self.assertTrue(again["media"]["format"].startswith("hevc"))
        silent = self.root / "quiet.mp4"
        with mock.patch.object(render, "graph", side_effect=AssertionError("re-encoded")):
            copy = headless.edit_video(silent, video=second, codec="copy", mute=True, check="media")
        self.assertTrue(copy["same_video_packets"])
        self.assertFalse(copy["media"]["audio"])
        self.assertEqual(review.record(silent)["request"]["codec"], "hevc")
        with self.assertRaisesRegex(ValueError, "unchanged picture"):
            headless.edit_video(self.root / "fail.mp4", video=second, codec="copy", replace_text=["Two", "Three"])
        last = self.root / "last.mp4"
        converted = headless.edit_video(last, video=second, codec="h264", check="media")
        self.assertTrue(converted["media"]["format"].startswith("h264"))
        self.assertTrue(converted["same_audio_packets"])
        self.assertEqual(review.record(last)["request"]["overlays"][0]["text"], "Two")

    def test_a_middle_title_preserves_both_ends(self):
        headless.edit_video(self.out, video=self.clip, cuts=[[0, 3]], check="media")
        title = self.root / "title.mp4"
        r = headless.edit_video(title, video=self.out, add_text={"text": "Hello", "start": 1, "end": 2}, check="media")
        self.assertEqual(r["copied_ranges"], [[0, 30], [60, 90]])
        self.assertTrue(r["same_audio_packets"])
        self.assertIn("60 through 89", headless.summary(r))

    def test_corrections_in_mcp_and_cli(self):
        async def main():
            async with Client(server.mcp) as client:
                for bad, hint in [({"fit": "covr"}, "Did you mean cover?"), ({"captons": True}, "Did you mean captions?"),
                                  ({"overwrite": True}, "fresh output"), ({"video": "undefined/foo"}, "absolute path for video")]:
                    r = await client.call_tool("edit_video", {"output": str(self.out), **bad})
                    self.assertTrue(r.is_error)
                    self.assertIn(hint, r.content[0].text)
                reply = await client.call_tool("edit_video", {"video": self.clip, "output": str(self.out),
                                                            "overlays": {"text": "Lunch"}, "pictures": False})
                self.assertFalse(reply.is_error, reply.content[0])
        asyncio.run(main())
        cmd = [sys.executable, "-m", "framx", "prepare-edit", "--video", str(self.out), "--json"]
        result = json.loads(subprocess.check_output(cmd))
        self.assertEqual(result["timeline"]["overlays"][0]["text"], "Lunch")
        self.assertNotEqual(subprocess.run([*cmd, str(self.out)], capture_output=True).returncode, 0)
