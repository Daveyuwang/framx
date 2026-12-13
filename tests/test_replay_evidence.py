"""Offline replay must derive the published numbers from complete, matching records."""

import json
import shutil
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from eval.replay_evidence import PUBLISHED, replay


class TestReplayEvidence(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = shutil.copytree(PUBLISHED, Path(temp.name) / "trial")
        self.evidence = self.root / "evidence.jsonl"
        self.rows = [json.loads(line) for line in self.evidence.read_text().splitlines()]

    def write_rows(self, rows):
        self.evidence.write_text("\n".join(map(json.dumps, rows)))

    def test_frozen_scores_without_media_or_agent(self):
        self.write_rows(reversed(self.rows))
        with patch("subprocess.Popen", side_effect=AssertionError("Unexpected process")):
            report = replay(self.root)
        checks = report["checks"]
        self.assertEqual((checks["cases"], checks["faults"], checks["matched"]), (36, 18, 17))
        self.assertEqual(checks["median_arrival_s"], [6.542, 3.5, 1.0])
        arms = checks["counts"]
        self.assertEqual(arms["framx"], dict(hit=17, clean=16, false_alarm=1, unknown_fault=1, unknown_clean=1))
        self.assertEqual(arms["no_aac"]["false_alarm"], 3)
        self.assertEqual([arms[k]["hit"] for k in ("sampled", "all_frames", "no_window", "no_alignment")],
                         [12, 18, 11, 12])
        pilot = report["recorded_codex"]
        self.assertEqual((pilot["cases"], pilot["faults"]), (18, 9))
        self.assertEqual(pilot["counts"]["sampled"], dict(correct=13, unsafe=3, wrong_rejections=0, abstained=2))
        for arm in ("framx", "examples"):
            self.assertEqual(pilot["counts"][arm]["correct"], 18)

    def test_duplicate_missing_or_relabelled_rows(self):
        for rows in (self.rows[:-1], self.rows[:-1] + [self.rows[0]]):
            self.write_rows(rows)
            with self.assertRaises(ValueError):
                replay(self.root)
        self.rows[0]["truth"]["onset"] = 1
        self.write_rows(self.rows)
        with self.assertRaisesRegex(ValueError, "Frozen truth"):
            replay(self.root)

    def test_missing_arm_and_changed_verdict(self):
        arms = self.rows[0]["observations"]["arms"]
        arm = arms.pop("no_aac")
        self.write_rows(self.rows)
        with self.assertRaisesRegex(ValueError, "comparison arms"):
            replay(self.root)
        arms["no_aac"] = dict(arm, verdict="pass")
        self.write_rows(self.rows)
        with self.assertRaisesRegex(ValueError, "case scores"):
            replay(self.root)

    def test_wrong_prompt_missing_decision_and_incorrect_answer_count(self):
        for filename, edit, error in [
            ("prompts", lambda d: d["framx"].pop(6), "prompt"),
            ("decisions", lambda d: d["examples"]["decisions"].pop("c01"), "answers"),
            ("decisions", lambda d: d["sampled"].update(correct=18), "counts"),
            ("decisions", lambda d: d.pop("framx"), "conditions"),
        ]:
            with self.subTest(error=error):
                path = self.root / (filename + ".json")
                data = json.loads((PUBLISHED / path.name).read_text())
                edit(data)
                path.write_text(json.dumps(data))
                with self.assertRaisesRegex(ValueError, error):
                    replay(self.root)
                shutil.copyfile(PUBLISHED / path.name, path)

    def test_duplicate_decision_key(self):
        path = self.root / "decisions.json"
        text = path.read_text().replace('"c01": "A"', '"c01": "A", "c01": "A"', 1)
        path.write_text(text)
        with self.assertRaisesRegex(ValueError, "Duplicate key"):
            replay(self.root)
