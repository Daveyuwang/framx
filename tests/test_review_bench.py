"""Offline checks for the paired tool-use benchmark."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from eval import review_bench as bench


class ReviewBenchmark(unittest.TestCase):
    def setUp(self):
        self.trial = bench.read(bench.PUBLISHED)
        self.truth = self.trial["truth"]
        self.runs = self.trial["runs"]

    def test_reproduce_all_decisions_without_calls(self):
        with patch("subprocess.run", side_effect=AssertionError("unexpected external process")):
            result = bench.replay()
        self.assertEqual(set(result), {"base", "framx", "report", "checks"})
        for arm in result.values():
            self.assertEqual((arm["correct"], arm["located"]), (12, 6))
        self.assertEqual(result["base"]["seconds"], 100.22)
        self.assertEqual(result["report"]["seconds"], 103.94)
        self.assertEqual(result["report"]["input_tokens"], 234183)

    def test_missing_and_wrong_decisions_cost_points(self):
        answers = self.runs["A-base"]["answers"] | self.runs["B-base"]["answers"]
        answers["A1"]["decision"] = "accept"
        answers["A0"]["decision"] = "reject"
        answers["A2"]["decision"] = "unsure"
        answers.pop("B0")
        answers["A4"]["onset"] += 1
        answers["B5"]["track"] = "mix"
        self.assertEqual(
            bench.score(self.truth, answers),
            dict(correct=8, located=1, unsafe=1, false_alarm=1, unsure=1, missing=1),
        )

    def test_partial_run_keeps_denominator(self):
        records = {
            ("A", "base"): self.runs["A-base"],
            ("B", "base"): dict(batch="B", arm="base", status="timeout", seconds=120),
        }
        row = bench.summarize(self.truth, records)["base"]
        self.assertEqual((row["correct"], row["missing"]), (6, 6))
        self.assertNotIn("input_tokens", row)
        with self.assertRaises(ValueError):
            bench.summarize(self.truth, {("A", "base"): self.runs["B-base"]})
        with self.assertRaises(ValueError):
            bench.score({}, {})

    def test_modified_reports_or_labels_are_rejected(self):
        with patch.object(bench, "read", return_value=self.trial):
            self.runs["A-report"]["checks"].pop("A0")
            with self.assertRaisesRegex(ValueError, "Prompt"):
                bench.replay()
            self.truth["A1"]["fault"] = None
            with self.assertRaisesRegex(ValueError, "answer key"):
                bench.replay()

    def test_new_local_trial_and_input_isolation(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            bench.prepare(root)
            bench.validate(root)
            self.assertEqual(bench.read(root / "truth.json"), self.truth)
            self.assertEqual(set(bench.reports(root / "A")), {f"A{i}" for i in range(6)})
            (root / "A" / "extra.json").write_text(json.dumps(self.truth))
            with self.assertRaisesRegex(ValueError, "Unexpected"):
                bench.validate(root)
            with self.assertRaises(ValueError):
                bench.prepare(root)
