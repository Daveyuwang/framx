"""A long-lived app or MCP server gives the speech model's memory back after listening."""
import sys
import time
from unittest import mock

import mlx_whisper  # noqa: F401  (loads mlx_whisper.transcribe)
import numpy as np
from mlx_whisper import whisper

from framx import capcheck, delivery, index, runs
from framx.app_jobs import TranscriptJobs
from framx.jobs import TERMINAL
from tests.helpers import IsolatedTestCase, make_video


class TestSpeechMemory(IsolatedTestCase):
    """The model is a stand-in. Loading, holding and freeing it go through framx's own code."""

    def setUp(self):
        super().setUp()
        self.holder = sys.modules["mlx_whisper.transcribe"].ModelHolder
        self.loads = []

        def load(report=None):
            self.loads.append(1)
            self.holder.model, self.holder.model_path = object(), "stand-in"
            index.reuse_encoding()
            whisper.AudioEncoder._framx_last[1] = "the last window's encoding"
            return "stand-in"

        for patch in (mock.patch.object(index, "asr_lock", return_value=self.root / "asr.lock"),
                      mock.patch.object(index, "asr_model", side_effect=load),
                      mock.patch.object(index, "detect_language", return_value="en"),
                      mock.patch.object(index, "language_probs", return_value={"en": 1.0})):
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(index.release_model)

    def hear(self, *args, **options):
        self.assertIsNotNone(self.holder.model)  # still there while it listens
        return {"segments": []}

    def assert_freed(self, clear):
        self.assertTrue(self.loads)
        self.assertIsNone(self.holder.model)
        self.assertIsNone(self.holder.model_path)
        self.assertFalse(whisper.AudioEncoder._framx_last)
        clear.assert_called()

    def test_a_transcript_in_the_app_frees_the_model(self):
        clip = make_video(self.media_dir / "Talk.mp4", duration=2)
        jobs = TranscriptJobs()
        with mock.patch("mlx_whisper.transcribe", side_effect=self.hear), mock.patch("mlx.core.clear_cache") as clear:
            jobs.start(clip, delivery.version(clip))
            end = time.monotonic() + 30
            while (job := jobs.state(runs.uid(clip))["job"])["status"] not in TERMINAL and time.monotonic() < end:
                time.sleep(.05)
        self.assertEqual(job["status"], "completed", job)
        self.assert_freed(clear)

    def test_a_failed_listen_frees_the_model(self):
        with mock.patch("mlx_whisper.transcribe", side_effect=RuntimeError("no GPU")), \
                mock.patch("mlx.core.clear_cache") as clear, self.assertRaisesRegex(RuntimeError, "no GPU"):
            capcheck.asr_words(np.zeros(index.SR, np.float32), lambda *a: None)
        self.assert_freed(clear)

    def test_the_model_is_freed_before_another_run_may_start(self):
        with index.asr():
            index.asr_model()
            self.assertIsNotNone(self.holder.model)
        self.assertIsNone(self.holder.model)
        with index.lock(index.asr_lock()):  # the slot is free again
            pass
