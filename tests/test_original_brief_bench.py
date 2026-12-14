"""Frozen decisions and exported movie IDs. No network, source footage or agent required."""
import copy
import unittest
from unittest.mock import patch

from eval.quality.ballot import arrange, fingerprint
from eval.quality.original_brief import archive, ballots, recheck, score, watch
from eval.quality.tally import tally
from eval.quality.original_brief.films import CANYON, HERE, SOURCES, assignment, read


class Evidence(unittest.TestCase):
    def setUp(self):
        self.dev = score.RESULTS / "dev"
        self.cases = read(HERE / "dev.json")
        self.data = read(self.dev / "records.json")
        self.delivery = read(self.dev / "delivery.json")

    def recount(self):
        return score.score(self.data, self.cases, self.delivery)

    def test_held_out_footage_and_balanced_first_cut_design(self):
        test = read(HERE / "test.json")
        self.assertEqual(len(test), 36)
        keys = [k for case in [*test.values(), *self.cases.values()] for k in case["sources"]]
        self.assertEqual(set(keys), set(SOURCES))
        self.assertEqual(len(set(SOURCES[k]["sha256"] for k in keys)), len(keys))
        for shape in ("540x960", "720x720", "960x540"):
            self.assertEqual(sum(c["size"] == shape for c in test.values()), 12)
        for kind in ("default", "pair", "solo"):
            group = [c for c in test.values() if c["kind"] == kind]
            self.assertEqual(len(group), 12)
            self.assertEqual(sum(not c["title"] for c in group), 0 if kind == "default" else 6)
        self.assertEqual(len({c["brief"] for c in test.values()}), len(test))

    def test_followup_uses_new_sources_and_lets_the_author_design_titles(self):
        cases = read(HERE / "canyon.json")
        self.assertEqual(len(cases), 36)
        files = [k for case in cases.values() for k in case["sources"]]
        self.assertEqual(len(files), 48)
        self.assertEqual(set(files), set(CANYON))
        self.assertEqual(len({r["sha256"] for r in [*SOURCES.values(), *CANYON.values()]}), len(SOURCES) + 48)
        for kind in ("default", "solo", "pair"):
            group = [c for c in cases.values() if c["kind"] == kind]
            self.assertEqual(len(group), 12)
            self.assertEqual(sum(any("\u4e00" <= char <= "\u9fff" for char in c["brief"]) for c in group), 6)
            self.assertEqual(sum(not c["title"] for c in group), 0 if kind == "default" else 6)
            for c in group:
                if c["title"] and kind != "default":
                    choices = assignment(c)[1]["properties"]["title"]["properties"]
                    self.assertEqual(set(choices), {"x", "y", "start", "end", "size", "backing", "fade"})

    def test_keeps_are_in_the_denominator_but_never_count_as_wins(self):
        with patch("subprocess.run", side_effect=AssertionError("Offline only")):
            result = self.recount()
        self.assertEqual(result, read(self.dev / "scores.json"))
        self.assertEqual(result["model_calls"], 92)
        for v in result["comparisons"].values():
            self.assertEqual(sum(v[k] for k in ("win", "loss", "kept", "same", "tie", "unresolved", "missing")), 12)
        primary = result["comparisons"]["brief_vs_original"]
        self.assertEqual((primary["win"], primary["kept"], primary["any_adverse"]), (3, 9, 0))
        self.assertEqual(result["costs"]["brief"]["active"]["n"], 8)
        self.assertFalse(result["decision"]["gain"])
        self.assertGreater(primary["loss_upper_95_changed"], primary["loss_upper_95"])

    def test_frozen_first_pass_and_archive(self):
        root = score.RESULTS
        with patch("subprocess.run", side_effect=AssertionError("Offline only")):
            result = score.recount(root)
            self.assertEqual(result, read(root / "scores.json"))
            self.assertEqual(result["model_calls"], 227)
            self.assertEqual(result["decision"], dict(gain=False, any_adverse=True, faster=True, cheaper=True))
            self.assertEqual(result["comparisons"]["brief_vs_original"]["cases"]["t09"], "loss")
            data = read(root / "archive.json")
            self.assertEqual(archive.recount(data), read(root / "archive-scores.json"))
            data["trials"]["departure-brief"]["movie"] = "changed"
            with self.assertRaisesRegex(ValueError, "Changed input"):
                archive.recount(data)

    def test_viewers_can_vote_only_on_exact_changed_pairs(self):
        versions = watch.movies()
        self.assertEqual(set(versions), {"t01", "t03", "t04", "t08", "t09", "t10"})
        keys = list(versions)
        arms = watch.ARMS
        row = dict(version=2, kind="human", arms=arms, overlap=False, seed=42,
                   fingerprint=fingerprint(arms, versions), votes=[])
        for case, swap in zip(keys, arrange(keys, row["seed"]), strict=True):
            order = arms[::-1] if swap else arms
            row["votes"].append(dict(case=case, display=order, choice="A", preferred=order[0]))
        self.assertEqual(tally([row])["ballots"], 1)
        with self.assertRaises(ValueError):
            tally([row, row])
        row["fingerprint"] = "changed"
        with self.assertRaises(ValueError):
            tally([row])

    def test_independent_followup_cannot_reuse_missing_masks_or_other_films(self):
        study = score.RESULTS / "canyon"
        with patch("subprocess.run", side_effect=AssertionError("Offline only")):
            result = score.recount(study)
        self.assertEqual(result, read(study / "scores.json"))
        self.assertEqual(result["costs"]["brief"]["all"]["n"], 36)
        self.assertEqual(result["costs"]["brief"]["active"]["n"], 14)
        self.assertLessEqual(result["model_calls"], 368)
        data = read(study / "records.json")
        movies = watch.movies(data)
        self.assertEqual(len(movies), result["delivery"]["brief"]["proposed"])
        self.assertTrue(set(movies).isdisjoint(watch.movies()))
        self.assertEqual(result["comparisons"]["brief_vs_local"]["same"], 35)
        missing = copy.deepcopy(data)
        del missing["trials"]["c01-brief"]["guard"]["title_context_min_ssim"]
        with self.assertRaisesRegex(ValueError, "Missing native title check"):
            score.validate(missing, read(HERE / "canyon.json"))
        with self.assertRaisesRegex(ValueError, "Unexpected sample"):
            score.validate(data, read(HERE / "test.json"))

    def test_post_study_replay_cannot_transfer_votes_to_new_movies(self):
        data = read(recheck.STUDY / "records.json")
        result = read(recheck.STUDY / "current.json")
        new = recheck.current(data, result)
        self.assertEqual(set(watch.movies(data)) - set(watch.movies(new)), {"c13"})
        self.assertEqual(result["scores"]["brief"]["kept"], 24)
        self.assertEqual(result["scores"]["brief"]["win"], 12)
        self.assertEqual(result["scores"]["brief"]["loss"], 0)
        result["rows"]["c08-brief"]["candidate"] = "different"
        with self.assertRaisesRegex(ValueError, "Changed proposal"):
            recheck.current(data, result)

    def test_no_ballot_substitution(self):
        for change in ("missing", "wrong_goal", "order", "image", "tamper"):
            with self.subTest(change=change):
                data = copy.deepcopy(self.data)
                name = next(iter(data["ballots"]))
                pair = data["ballots"][name]
                if change == "missing":
                    del data["ballots"][name]
                elif change == "order":
                    pair["reversed"].reverse()
                elif change == "wrong_goal":
                    pair["votes"][0]["prompt_sha256"] = "extra direction"
                elif change == "image":
                    pair["votes"][0]["image_sha256"].reverse()
                else:
                    pair["outcome"] = "tie" if pair["outcome"] != "tie" else "win"
                with self.assertRaises(ValueError):
                    ballots.outcomes(data, self.cases)

    def test_safety_and_evidence_must_hold_in_the_final_file(self):
        for change in ("clock", "call", "image", "candidate", "aggregate", "veto", "input", "trial", "cost"):
            with self.subTest(change=change):
                data, delivery = copy.deepcopy(self.data), copy.deepcopy(self.delivery)
                r = data["trials"]["d01-brief"]
                if change == "clock":
                    r["guard"]["clock_equal"] = False
                elif change == "call":
                    r["calls"] *= 2
                elif change == "image":
                    data["trials"]["d01-generic"]["calls"][0]["image"] = "other"
                elif change == "candidate":
                    delivery["d01-brief"]["candidate"] = "changed"
                elif change == "aggregate":
                    delivery["d01-brief"]["after"].append("dropout")
                elif change == "veto":
                    r["calls"][0]["answer"]["risk"] = True
                elif change == "input":
                    data["inputs"]["files"]["dev.json"] = "other"
                elif change == "trial":
                    del data["trials"]["d05-plain"]
                else:
                    r["seconds"] = 0
                with self.assertRaises(ValueError):
                    score.score(data, self.cases, delivery)

    def test_individual_objection_is_visible_even_without_an_agreed_loss(self):
        result = score.group({"first": ("unresolved", ["loss", "win"]), "second": ("loss", ["loss", "loss"])})
        self.assertEqual(result["any_adverse"], 2)
        self.assertEqual(result["adverse_votes"], 3)
        self.assertEqual(result["loss"], 1)
        self.assertNotIn("loss_upper_95", result)

    def test_zero_cost_abstention_does_not_hide_unknown_token_usage(self):
        costs = score.costs([([], .01), ([{"seconds": 30}], 30.5)])
        self.assertEqual(costs["unknown"]["total"], 1)
        self.assertEqual(costs["calls"]["mean"], .5)
        self.assertEqual(costs["seconds"]["p95"], 30.5)
