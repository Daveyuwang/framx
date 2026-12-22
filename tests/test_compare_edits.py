"""Boundary cases for the two independent ballots and the predeclared release criteria."""
import unittest

from eval.compare_edits import ARMS, compare, preference


def cohort(tag):
    def turn(arm):
        return dict(delivered=True, seconds=11 if arm != "skill" else 10, input=20, cached=14,
                    uncached=6, output=3, records=0, exports=1, original=0, used=False)
    return [dict(id=f"{tag}{k}", half="published" if k < 6 else "editor",
                 request_sha256=f"hash-{tag}-{k}", owner="framx",
                 votes={"skill": ["framx", "framx"], "alone": ["tie", "tie"]},
                 runs={a: [turn(a) for _ in range(3)] for a in ARMS})
            for k in range(12)]


class TestEditComparison(unittest.TestCase):
    def setUp(self):
        self.pairs = cohort("new")
        self.input = {"source":"owner", "baseline": cohort("old"), "candidate": self.pairs}

    def score(self):
        return compare(self.input)["candidate"]

    def test_first_run_counts_and_time_boundary(self):
        self.assertTrue(self.score()["eligible"])
        for item in self.pairs:
            item["runs"]["framx"][0]["seconds"] += .001
        self.assertFalse(self.score()["criteria"]["time"])

    def test_missing_votes_are_not_ties(self):
        self.pairs[0]["owner"] = None
        self.pairs[2]["votes"]["skill"][0] = None
        report = self.score()
        self.assertIsNone(report["criteria"]["owner"])
        self.assertIsNone(report["criteria"]["blind"])
        self.assertFalse(report["eligible"])
        self.assertEqual(report["all"]["blind"]["skill"]["unverified"], 1)

    def test_order_effect_and_user_override(self):
        p = self.pairs[0]
        p["votes"]["skill"] = ["skill", "framx"]
        self.assertEqual(preference(p, "skill"), "tie")
        p["owner"] = "skill"
        self.assertEqual(preference(p, "skill", owner=True), "skill")
        self.assertEqual(self.score()["published"]["after_picks"]["losses"], 1)

    def test_unheard_sound_cannot_win_from_measurements(self):
        item = self.pairs[0]
        item.update(stills=True, owner=None)
        self.assertIsNone(preference(item, "skill"))
        self.assertIsNone(preference(item, "alone"))
        self.assertIsNone(self.score()["criteria"]["human_coverage"])
        item.update(owner="skill")
        self.assertEqual(preference(item, "skill"), "skill")
        self.assertIsNone(preference(item, "alone"))

    def test_unjudged_turn_and_source_route(self):
        self.pairs[1]["extras"] = [dict(turn=1, owner=None)]
        self.assertFalse(self.score()["eligible"])
        self.pairs[1]["extras"][0]["owner"] = "tie"
        self.input["source"] = "unchecked"
        self.assertFalse(self.score()["eligible"])
        self.input["source"] = "independent-pattern-checked"
        self.assertTrue(self.score()["eligible"])

    def test_each_half_can_veto_overall_wins(self):
        for item in self.pairs[:4]:
            item["votes"]["skill"] = ["skill", "skill"]
        self.assertFalse(self.score()["criteria"]["blind"])
        self.pairs[3]["votes"]["skill"] = ["skill", "tie"]
        self.assertTrue(self.score()["criteria"]["blind"])
        for item in self.pairs[-3:]:
            item["votes"]["skill"] = ["tie", "tie"]
        self.assertFalse(self.score()["criteria"]["blind"])

    def test_delivery_is_comparison_to_both_controls(self):
        for arm in ("framx", "skill"):
            self.pairs[0]["runs"][arm][0].update(delivered=False, defect="Missing export")
        self.assertFalse(self.score()["criteria"]["delivery"])

    def test_reuse_and_bad_accounting(self):
        self.pairs[0]["request_sha256"] = self.input["baseline"][0]["request_sha256"]
        with self.assertRaisesRegex(ValueError, "reused"):
            self.score()
        self.pairs[0]["request_sha256"] = "another"
        self.pairs[0]["runs"]["alone"][1]["uncached"] = 12
        with self.assertRaisesRegex(ValueError, "accounting"):
            self.score()

    def test_original_arm_is_separate_and_also_validated(self):
        from copy import deepcopy
        for p in self.input["baseline"]:
            p["other_runs"] = {"handicapped": deepcopy(p["runs"]["skill"])}
            p["other_runs"]["handicapped"][0].update(delivered=False, defect="Missing file")
        arms = compare(self.input)["baseline"]["all"]["arms"]
        self.assertEqual(24, arms["handicapped"]["delivered"])
        self.assertEqual(36, arms["skill"]["delivered"])
        self.assertTrue(self.score()["eligible"])
        self.input["baseline"][0]["other_runs"]["handicapped"][0]["cached"] = 1
        with self.assertRaisesRegex(ValueError, "accounting"):
            self.score()

    def test_missing_original_arm_cannot_disappear(self):
        row = self.input["baseline"][3]
        row["other_runs"] = {"handicapped": row["runs"]["skill"]}
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            self.score()

    def test_tiny_overrun_is_not_lost_to_display_rounding(self):
        for p in self.pairs:
            p["runs"]["framx"][0]["seconds"] += .0001
            p["runs"]["alone"][0]["seconds"] += .0001
        self.assertFalse(self.score()["criteria"]["time"])
