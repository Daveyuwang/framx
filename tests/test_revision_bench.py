"""Checks for the local decision pilot. No hosted agent or trial media needed."""

import unittest
from tempfile import TemporaryDirectory
from pathlib import Path

import numpy as np

from eval import decision_pilot, revision_bench as bench


class TestRevisionBench(unittest.TestCase):
    def test_frame_stride_is_the_only_posthoc_difference(self):
        frames = np.zeros((48, 20), dtype=np.uint8)
        audio = np.full((96000, 2), 0.1)
        original = (frames, audio)
        other = frames.copy()
        other[12:36] = 255
        other[40] = 255
        edited = (other, audio)
        self.assertEqual(bench.sampled(original, edited, False)["verdict"], "pass")
        every = bench.sampled(original, edited, False, all_frames=True)
        self.assertTrue(bench.hit(every, dict(track="picture", onset=40 / 24)))
        self.assertFalse(bench.hit(every, dict(track="mix", onset=40 / 24)))
        self.assertFalse(bench.hit(every, dict(track="picture", onset=0.75)))

    def test_a_full_watch_is_not_a_localisation(self):
        truth = dict(track="mix", onset=1.5)
        row = dict(verdict="fail", bad=[["mix", 1.4, 7.2]], queue=[[0, 1], [4, 5]])
        self.assertFalse(bench.hit(row, truth))
        self.assertEqual(bench.arrival(row, 1.5, 8), 8)
        self.assertEqual(bench.arrival(row, 4.5, 8), 1.5)
        self.assertFalse(bench.hit(dict(row, verdict="unknown", bad=[["mix", 1.4, 2]]), truth))

    def test_arms_share_the_same_questions_without_access_to_the_answer_key(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            bench.save(
                root / "tasks.json",
                {
                    "a": dict(before="b1.mp4", rules=bench.TRIM),
                    "b": dict(before="b4.mp4", rules=bench.OVERLAY),
                },
            )
            bench.save(
                root / "observations.json",
                {"a": dict(arms=dict(sampled=dict(events=[]), framx=dict(events=[], verdict="pass")))},
            )
            prompts = []
            for arm in decision_pilot.ARMS:
                keys, text = decision_pilot.instruction(root, arm)
                self.assertEqual(keys, ["a"])
                self.assertNotIn("b1.mp4", text)
                self.assertNotIn(folder, text)
                prompts.append(text)
            self.assertNotIn("framx verification", prompts[0])
            self.assertIn("framx verification", prompts[1])
            self.assertNotIn("Optional production example", prompts[1])
            self.assertEqual(prompts[2].count("Optional production example"), 3)

    def test_inputs_are_frozen(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            p = root / "tasks.json"
            bench.save(p, {"a": 1})
            bench.save(root / "manifest.json", {p.name: bench.digest(p)})
            bench.validate(root)
            bench.save(p, {"a": 2})
            with self.assertRaisesRegex(ValueError, "input changed"):
                bench.validate(root)
