"""No live accounts. Exercise real local assets through intercepted HTTP and local binary boundaries."""

import base64
import json
import os
from pathlib import Path
import subprocess
from unittest.mock import patch

import httpx
from PIL import Image

from framx import app, generate as gen, records, sound, voice
from tests.helpers import IsolatedTestCase, make_music, make_video


class Providers(IsolatedTestCase):
    def setUp(self):
        super().setUp()
        env = patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        for key in list(os.environ):
            if key.startswith(("FRAMX_GEN_", "FRAMX_VOICE_", "FRAMX_PIPER_", "FRAMX_DISABLED_TOOLS")):
                os.environ.pop(key)
        os.environ.update(
            FRAMX_GEN_API_KEY="media-secret",
            FRAMX_VOICE_API_KEY="speech-secret",
            FRAMX_VOICE_ID="testVoice",
            FRAMX_GEN_PROVIDER="vertex",
            FRAMX_GEN_PROJECT="original-project",
        )
        self.folder = self.media_dir / "assets"
        self.parent = "projects/original-project/locations/us-central1/publishers/google/models/"
        self.model = "veo-3.1-generate-001"
        self.operation = self.parent + self.model + "/operations/op-01"
        self.image = self.media_dir / "shape.png"
        Image.new("RGB", (32, 32), "red").save(self.image)
        self.png = base64.b64encode(self.image.read_bytes()).decode()
        self.data = []
        self.http = patch("httpx.request", side_effect=self.send).start()
        self.voice_http = patch("httpx.post", side_effect=AssertionError("unexpected cloud speech")).start()
        patch("httpx.get", side_effect=AssertionError("unexpected download")).start()
        self.addCleanup(patch.stopall)

    def send(self, method, url, *, headers, json, timeout):
        self.assertEqual(headers["Authorization"], "Bearer media-secret")
        self.assertEqual(method, "POST")
        response = self.data.pop(0)
        if isinstance(response, Exception):
            raise response
        return httpx.Response(200, json=response)

    def test_explicit_adapters_and_shared_limits(self):
        os.environ["FRAMX_GEN_LIMIT"] = "images=2"
        cfg = gen.config()
        self.data = [{"predictions": [{"bytesBase64Encoded": self.png}]}]
        picture = gen.picture(cfg, self.folder, "A red square", "1:1")
        self.assertEqual(Path(picture["path"]).read_bytes(), self.image.read_bytes())
        self.assertTrue(self.http.call_args.args[1].endswith(self.parent + "imagen-4.0-generate-001:predict"))
        self.assertEqual(self.http.call_args.kwargs["json"]["parameters"], {"sampleCount": 1, "aspectRatio": "1:1"})
        os.environ["FRAMX_GEN_PROVIDER"] = "openai"
        cfg = gen.config()
        self.data = [{"data": [{"b64_json": self.png}], "usage": {"total_tokens": 118}}]
        picture = gen.picture(cfg, self.folder, "Yellow square", "1536x1024")
        self.assertEqual(self.http.call_args.args[1], "https://api.openai.com/v1/images/generations")
        self.assertNotIn("watermark", self.http.call_args.kwargs["json"])
        self.assertEqual(records.made(picture["path"])["usage"]["total_tokens"], 118)
        self.assertEqual(gen.usage(self.folder, cfg)["images"], 2)
        with self.assertRaisesRegex(ValueError, "limit"):
            gen.picture(cfg, self.folder, "Try again")
        with self.assertRaisesRegex(ValueError, "pictures"):
            gen.video(cfg, self.folder, "Try again")
        self.assertEqual(self.http.call_count, 2)
        self.assertNotIn("-secret", json.dumps(app.services()))
        self.assertNotIn("-secret", json.dumps(records.made(picture["path"])))

    def test_veo_poll_resume_and_save_once(self):
        cfg = gen.config()
        video = make_video(self.media_dir / "raw.mp4", duration=1, size="320x180")
        self.data = [
            {"name": self.operation},
            {"done": False},
            {
                "done": True,
                "response": {"videos": [{"bytesBase64Encoded": base64.b64encode(video.read_bytes()).decode()}]},
            },
        ]
        started = gen.video(cfg, self.folder, "red dot", image=str(self.image), wait=0, ratio="9:16")
        self.assertEqual(started["task"], self.operation)
        self.assertEqual(started["status"], "running")
        first, poll = self.http.call_args_list
        self.assertTrue(first.args[1].endswith(self.model + ":predictLongRunning"))
        self.assertEqual(first.kwargs["json"]["instances"][0]["image"]["bytesBase64Encoded"], self.png)
        self.assertEqual(
            first.kwargs["json"]["parameters"],
            {
                "durationSeconds": 4,
                "sampleCount": 1,
                "generateAudio": False,
                "aspectRatio": "9:16",
                "resolution": "720p",
            },
        )
        self.assertTrue(poll.args[1].endswith(self.model + ":fetchPredictOperation"))
        self.assertEqual(poll.kwargs["json"], {"operationName": self.operation})
        os.environ["FRAMX_GEN_PROJECT"] = "another-project"
        with self.assertRaisesRegex(ValueError, "different provider or project"):
            gen.fetch(gen.config(), self.folder, self.operation)
        finished = gen.fetch(cfg, self.folder, self.operation)
        self.assertEqual(Path(finished["path"]).read_bytes(), video.read_bytes())
        self.assertTrue(gen.fetch(cfg, self.folder, self.operation)["saved_before"])
        self.assertEqual(gen.usage(self.folder, cfg)["daily_video_seconds"], 4)
        rec = records.made(finished["path"])
        self.assertEqual(rec["inputs"], [{"role": "first_frame", "path": str(self.image.resolve())}])
        self.assertEqual(rec["model"], self.model)
        for path in (self.folder / gen.LEDGER, records.made_path(finished["path"])):
            self.assertNotIn(self.png, path.read_text())
            self.assertNotIn("media-secret", path.read_text())
        self.assertEqual(self.http.call_count, 3)

    def test_veo_no_reply_keeps_reservation_and_prevents_duplicate(self):
        cfg = gen.config()
        self.data = [
            httpx.ReadTimeout("transport"),
            {"done": False},
            {"done": True, "error": {"message": "rejected"}},
        ]
        with self.assertRaisesRegex(gen.GenError, "stay counted"):
            gen.video(cfg, self.folder, "red dot", seconds=6)
        with self.assertRaisesRegex(gen.GenError, "may already"):
            gen.video(cfg, self.folder, "red dot", seconds=6)
        with self.assertRaisesRegex(ValueError, "operation name"):
            gen.fetch(cfg, self.folder, "malformed")
        self.assertEqual(self.http.call_count, 1)
        self.assertEqual(gen.usage(self.folder, cfg)["video_seconds"], 6)
        with self.assertRaisesRegex(gen.GenError, "rejected"):
            gen.fetch(cfg, self.folder, self.operation)
        self.assertEqual(gen.usage(self.folder, cfg)["video_seconds"], 0)
        with self.assertRaisesRegex(gen.GenError, "failed"):
            gen.fetch(cfg, self.folder, self.operation)
        self.assertEqual(self.http.call_count, 3)

    def test_invalid_settings_and_requests_fail_before_booking(self):
        for key, value in (
            ("FRAMX_GEN_PROVIDER", "unrecognised"),
            ("FRAMX_GEN_PROJECT", "foo/.."),
            ("FRAMX_GEN_REGION", "test.example.org"),
            ("FRAMX_GEN_VIDEO_MODEL", "x?y=1"),
            ("FRAMX_GEN_BASE_URL", "https://old.example.net"),
            ("FRAMX_GEN_EXTRA", '{"image":{"n":40}}'),
            ("FRAMX_GEN_LIMIT", "images=nan"),
            ("FRAMX_GEN_LIMIT", "video_seconds=inf"),
        ):
            with self.subTest(key=key), patch.dict(os.environ, {key: value}), self.assertRaises(ValueError):
                gen.config()
        cfg = gen.config()
        for extra in (
            {"seconds": 5},
            {"seconds": 6, "resolution": "1080p"},
            {"draft": True},
            {"references": [str(self.image)]},
            {"ratio": "1:1"},
            {"from_draft": "unknown"},
        ):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                gen.video(cfg, self.folder, "One", **extra)
        self.assertFalse(self.folder.exists())
        self.folder.mkdir()
        (self.folder / gen.LEDGER).write_text("{")
        with self.assertRaisesRegex(ValueError, "usage record"):
            gen.picture(cfg, self.folder, "Test")
        self.assertFalse(self.http.called)

    def test_cloud_speech_requires_opt_in_and_honours_per_day_limits(self):
        os.environ.update(FRAMX_VOICE_PROVIDER="elevenlabs", FRAMX_GEN_LIMIT="voice_chars=12,daily_voice_chars=12")
        wav = make_music(self.media_dir / "pulse.wav", duration=1)
        self.voice_http.side_effect = lambda *a, **kw: httpx.Response(200, content=wav.read_bytes())
        result = voice.narrate("Hello. Bye.", self.folder / "spoken.wav", provider="elevenlabs")
        self.assertEqual(self.voice_http.call_count, 2)
        self.assertEqual(self.voice_http.call_args.kwargs["json"]["text"], "Bye.")
        self.assertEqual(self.voice_http.call_args.kwargs["headers"]["xi-api-key"], "speech-secret")
        rec = records.made(result["output"])
        self.assertEqual(rec["usage"]["voice_chars"], 10)
        self.assertTrue(rec["ai_generated"])
        self.assertEqual(rec["provider"], "elevenlabs")
        self.assertNotIn("speech-secret", json.dumps(rec))
        self.assertAlmostEqual(rec["duration"], len(sound.decode(result["output"])) / sound.RATE, places=3)
        self.assertGreater(rec["lines"][1]["s"], rec["lines"][0]["e"])
        with self.assertRaisesRegex(ValueError, "new WAV"):
            voice.narrate("More.", result["output"], provider="elevenlabs")
        with self.assertRaisesRegex(ValueError, "daily voice chars"):
            voice.narrate("More.", self.root / "new.wav", provider="elevenlabs")
        self.assertEqual(gen.usage(self.folder, gen.config())["voice_chars"], 10)
        with (
            patch.dict(os.environ, {"FRAMX_DISABLED_TOOLS": "generate"}),
            self.assertRaisesRegex(ValueError, "disabled"),
        ):
            voice.narrate("Hi.", self.root / "x.wav", provider="elevenlabs")
        self.assertEqual(self.voice_http.call_count, 2)

    def test_speech_refunds_only_known_unsent_characters(self):
        text = "First. Lost. Skip."
        os.environ["FRAMX_VOICE_PROVIDER"] = "elevenlabs"
        wav = make_music(self.media_dir / "tone.wav", duration=0.8)
        self.voice_http.side_effect = [
            httpx.Response(200, content=wav.read_bytes()),
            httpx.ReadTimeout("speech-secret"),
        ]
        with self.assertRaisesRegex(RuntimeError, "stays counted") as failure:
            voice.narrate(text, self.folder / "out.wav", provider="elevenlabs")
        self.assertNotIn("speech-secret", str(failure.exception))
        self.assertFalse((self.folder / "out.wav").exists())
        self.assertEqual(gen.usage(self.folder, gen.config())["daily_voice_chars"], 11)
        self.voice_http.side_effect = [httpx.Response(401)]
        with self.assertRaisesRegex(RuntimeError, "401"):
            voice.narrate(text, self.folder / "next.wav", provider="elevenlabs")
        self.assertEqual(gen.usage(self.folder, gen.config())["daily_voice_chars"], 11)

    def test_configured_cloud_never_replaces_default_local_speech(self):
        os.environ["FRAMX_VOICE_PROVIDER"] = "elevenlabs"
        out = voice.narrate("A small test.", self.root / "local.wav")
        self.assertEqual(out["provider"], "say")
        self.assertTrue(records.made(out["output"])["synthetic"])
        self.assertEqual(gen.usage(self.root, gen.config())["voice_chars"], 0)
        self.assertFalse(self.voice_http.called)

    def test_a_macos_voice_that_never_finishes_a_line_is_asked_once_more(self):
        wav, stuck, real_run = make_music(self.media_dir / "line.wav", duration=0.8), [1], subprocess.run

        def say(args, *rest, **kw):
            if args[0] != "say" or "-o" not in args:
                return real_run(args, *rest, **kw)
            if stuck and stuck.pop():
                raise subprocess.TimeoutExpired(args, kw["timeout"])
            Path(args[args.index("-o") + 1]).write_bytes(wav.read_bytes())
            return subprocess.CompletedProcess(args, 0)

        with patch("subprocess.run", side_effect=say):
            self.assertEqual(len(voice.narrate("One. Two.", self.root / "said.wav")["lines"]), 2)
            stuck[:] = [1, 1]
            with self.assertRaisesRegex(RuntimeError, "did not finish"):
                voice.narrate("One.", self.root / "never.wav")

    def test_piper_only_uses_local_paths_and_no_download(self):
        model = self.media_dir / "sample.onnx"
        os.environ.update(
            FRAMX_VOICE_PROVIDER="piper",
            FRAMX_VOICE_MODEL=str(model),
            FRAMX_PIPER_BIN="/bin/echo",
            FRAMX_VOICE_ID="1",
        )
        with self.assertRaisesRegex(ValueError, "local"):
            voice.narrate("Never download.", self.root / "bad.wav")
        model.touch()
        Path(str(model) + ".json").write_text("{}")
        wav = make_music(self.media_dir / "sample.wav", duration=0.8)
        real_run = subprocess.run
        calls = []

        def piper(args, *rest, **kw):
            if args[0] != "/bin/echo":
                return real_run(args, *rest, **kw)
            calls.append((args, kw["input"]))
            Path(args[args.index("-f") + 1]).write_bytes(wav.read_bytes())
            return subprocess.CompletedProcess(args, 0)

        with patch("subprocess.run", side_effect=piper):
            result = voice.narrate("- Listen. Again.", self.folder / "piper.wav", speed=1.1)
        self.assertEqual(result["model"], "sample.onnx")
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0][1], "- Listen.\n")
        self.assertIn(str(model.resolve()), calls[0][0])
        self.assertFalse(self.voice_http.called or self.http.called)
