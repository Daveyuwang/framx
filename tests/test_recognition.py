"""The verifier may share recognizer outputs, never the decision about them."""
import json
from pathlib import Path
import subprocess
from unittest.mock import patch

import numpy as np

from framx import capcheck, headless, recognition, review
from tests.helpers import IsolatedTestCase, make_video


class TestReadings(IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.source = make_video(self.media_dir / "Talk.mp4", duration=1)
        self.movie = self.root / "Checked.mp4"
        headless.edit_video(self.movie, video=self.source)
        self.old = review.record(self.movie)

    def test_real_png_sampling_expands_duplicates_and_rechecks_changes(self):
        """Count Vision inputs, leaving extraction, the cache and sample positions real."""
        fake = self.root / "vision"
        fake.write_text("version one")
        read = []

        def capture(args, **options):
            if args[0] != str(fake):
                return real(args, **options)
            paths = options["input"].splitlines()
            read.extend(paths)
            rows = [json.dumps({"file": p, "lines": [{"text":"OK", "conf":1, "box":[.2,.6,.3,.1]}]}) for p in paths]
            return subprocess.CompletedProcess(args, 0, stdout="\n".join(rows), stderr="")

        real = capcheck.capture
        first = recognition.Readings(self.movie, self.old)
        with patch.object(capcheck, "ocr_tool", return_value=str(fake)), patch.object(capcheck, "capture", capture):
            frames = capcheck.ocr_lines(self.movie, readings=first)
            first.save()
            self.assertEqual(len(frames), 10)
            first_read = len(read)
            self.assertGreater(first_read, 0)
            self.assertLessEqual(first_read, 10)
            new = self.root / "Same content.mp4"
            new.write_bytes(self.movie.read_bytes())
            second = recognition.Readings(new, {"revision":{"base":{"output":str(self.movie)}}})
            self.assertEqual(capcheck.ocr_lines(new, readings=second), frames)
            self.assertEqual(len(read), first_read)
            capcheck.ocr_lines(new, lang="zh", readings=second)
            self.assertEqual(len(read), 2 * first_read)
            fake.write_text("new program")
            capcheck.ocr_lines(new, readings=second)
            self.assertEqual(len(read), 3 * first_read)
            changed = headless.edit_video(self.root / "Changed.mp4", video=self.source,
                                          add_text={"text":"New", "position":"bottom", "last":.4})
            capcheck.ocr_lines(Path(changed["output"]), readings=second)
            self.assertGreater(len(read), 3 * first_read)

    def test_only_matching_pcm_language_model_and_configuration_can_share_words(self):
        audio = np.zeros(2400, np.float32)
        with patch("huggingface_hub.try_to_load_from_cache", return_value="/models/v1/config.json") as model, \
                patch("importlib.metadata.version", return_value="1.0"):
            key = recognition.speech_key(audio, "zh")
            self.assertIsNotNone(key)
            self.assertEqual(key, recognition.speech_key(audio.copy(), "zh"))
            self.assertNotEqual(key, recognition.speech_key(audio, "en"))
            with patch.object(capcheck.index, "ASR_BITS", 4):
                self.assertNotEqual(key, recognition.speech_key(audio, "zh"))
            model.return_value = "/models/v2/config.json"
            self.assertNotEqual(key, recognition.speech_key(audio, "zh"))
            model.return_value = "/models/v1/config.json"
            audio[100] = .001
            self.assertNotEqual(key, recognition.speech_key(audio, "zh"))
            model.return_value = None
            self.assertIsNone(recognition.speech_key(audio, "zh"))

    def test_malformed_or_incomplete_cache_is_a_miss(self):
        cache = recognition.Readings(self.movie, self.old)
        cache.current["key"] = [{"text":"One"}]
        cache.save()
        self.assertEqual(recognition.Readings(self.movie, self.old).get("key"), [{"text":"One"}])
        self.assertEqual(cache.path.stat().st_mode & 0o077, 0)
        cache.path.write_text(cache.path.read_text().replace("One", "Two"))
        self.assertIsNone(recognition.Readings(self.movie, self.old).get("key"))
        cache.path.write_text("truncated")
        self.assertIsNone(recognition.Readings(self.movie, self.old).get("key"))
        self.assertIsNone(recognition.Readings(self.source, {}).get("key"))

    def test_missing_and_failed_frames_are_not_cached_or_passed(self):
        binary = self.root / "helper"
        for line in ("", 'echo \'{"file":"unknown", "lines": [{"error":"unavailable"}]}\''):
            binary.write_text("#!/bin/sh\n" + line + "\n")
            binary.chmod(0o755)
            readings = recognition.Readings(self.movie, self.old)
            with patch.object(capcheck, "ocr_tool", return_value=str(binary)), self.assertRaises(RuntimeError):
                capcheck.ocr_lines(self.movie, readings=readings, rate=1)
            self.assertEqual(readings.current, {})
