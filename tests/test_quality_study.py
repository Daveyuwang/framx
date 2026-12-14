"""Small, offline tests for the blind comparisons. No model invocation."""
import copy
import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from eval.quality import ballot, isolation, lookup, retrieval, score, study, tally


def records():
    cases = {**study.BRIEFS, **study.OVERLAP}
    inputs = dict(cases={key: dict(brief=b, notes={a: a for a in study.ARMS}) for key, b in cases.items()},
                  author=study.AUTHOR, judge=study.RUBRIC)
    controls = dict(cal1="a", cal2="b", sensitivity="c")
    checks = {}
    art = {}
    for key, arm in study.order():
        name = f"{key}-{arm}"
        art[name] = dict(status="answered", model=study.CODEX, effort="high", seconds=10, answer={"svg": "<svg/>"},
                         prompt_sha256=study.digest(study.author_prompt(inputs, key, arm)))
        checks[name] = dict(fps=24, size=[960, 540], frames=144, duration=6, audio=False, failure="",
                            source_sha256=score.source_hash(art[name]))
    data = dict(art=art, checks=checks, inputs=inputs, controls=controls, judges={}, boards=[])
    for j, model in score.JUDGES.items():
        grades = []
        for i, (key, pos) in enumerate(study.positions()):
            grade = dict(zip(study.ARMS, [1, 1, 3, 4] if key in controls else [3, 2, 2, 1]))
            answer = {ch: dict(rank=grade[arm], evidence="Seen at 3s", violation="") for ch, arm in zip("ABCD", pos)}
            prompt = study.RUBRIC.format(brief=cases[key] if key in cases else controls[key])
            images = [study.digest(f"{i}-{a}") for a in pos]
            if len(data["boards"]) <= i:
                data["boards"].append(images.copy())
            grades.append(dict(status="answered", model=model, effort="high", tools=[], seconds=2, served=[model],
                               image_sha256=images, prompt_sha256=study.digest(prompt), answer=answer))
        data["judges"][j] = grades
    return data


def change_rank(data, case, judge, arm, rank):
    for i, (key, order) in enumerate(study.positions()):
        if key == case:
            data["judges"][judge][i]["answer"]["ABCD"[order.index(arm)]]["rank"] = rank
            return
    raise AssertionError("missing case")


def primary(data):
    return score.score(data)["primary"]["comparisons"]["full_base"]["joint"]


class QualityStudy(TestCase):
    def test_production_changes_must_remove_only_unwanted_examples(self):
        cases = {"sample": [("product film", {"mono"}), ("no examples", set())]}
        with_examples = {"sample.1": "original", "sample.2": "original"}
        without = {"sample.1": "plain", "sample.2": "plain"}
        allowed = {"sample.1": "original", "sample.2": "plain"}

        def check(candidate):
            with patch.object(study, "_archived", side_effect=[(with_examples, without), candidate]):
                return isolation.compare_inputs("HEAD", cases)

        self.assertEqual(check(allowed)["removed_legacy_examples"], ["sample.2"])
        with self.assertRaisesRegex(ValueError, "sample.1"):
            check(without)
        with self.assertRaisesRegex(ValueError, "sample.2"):
            check({**allowed, "sample.2": "different instructions"})

    def test_equal_totals_do_not_hide_individual_search_regressions(self):
        cases = [("a", {"a"}), ("b", {"b"}), ("c", set()), ("d", set())]
        result = retrieval.compare(cases, dict(preview=[["a"], ["c"], [], ["d"]],
                                               candidate=[["b", "a"], ["b"], ["c"], []]))
        self.assertEqual(result["lost_vs_preview"], {"first": [1], "either": [], "skip": [3]})
        with self.assertRaises(ValueError):
            retrieval.outcomes(cases, [["a"]])

    def test_published_counts_survive_offline_replay(self):
        summary = score.replay(score.RESULTS)
        self.assertEqual(summary["eligible"], ["astra", "opus"])
        self.assertEqual(summary["failures"], {"02-base": "timeout"})
        comparisons = summary["primary"]["comparisons"]
        self.assertEqual(comparisons["full_base"]["joint"]["valid_counts"], {"W": 2, "L": 3, "T": 0, "?": 6})
        self.assertEqual(comparisons["match_base"]["joint"]["valid_counts"], {"W": 4, "L": 3, "T": 0, "?": 4})
        self.assertEqual(summary["selection"]["opus"]["counts"], {"WW": 2, "retained": 9, "incomplete": 1})

    def test_local_lookup_keeps_coverage_and_abstains(self):
        for name, sizes in (("lookup", (24, 16)), ("stress", (20, 20)), ("transfer", (20, 20))):
            data = lookup.evaluate(name)
            self.assertEqual((data["queries"], data["skip"]), sizes)
            for row in data["results"]:
                with self.subTest(brief=row["query"]):
                    if row["allowed"]:
                        self.assertIn(row["full"][0], row["allowed"])
                    else:
                        self.assertFalse(row["full"])

    def test_human_ballots_bind_movies_and_order_and_reject_duplicates(self):
        checks = {k: dict(failure="", sha256=study.digest(k)) for k in records()["checks"]}
        checks["02-base"]["failure"] = "timeout"
        arms = ["base", "full"]
        movies = ballot.shots(checks, arms, True)

        def page(seed, choice):
            keys = list(movies)
            sides = ballot.arrange(keys, seed)
            votes = []
            for key, swap in zip(keys, sides, strict=True):
                display = arms[::-1] if swap else arms
                votes.append(dict(case=key, display=display, choice=choice,
                                  preferred="tie" if choice == "tie" else display[0]))
            return dict(kind="human", version=2, seed=seed, votes=votes, arms=arms, overlap=True,
                        fingerprint=ballot.fingerprint(arms, movies))

        record = page(3, "A")
        result = tally.tally([record, page(4, "tie")], checks)
        self.assertEqual(result["ballots"], 2)
        self.assertNotIn("02", result["cases"]["primary"])
        self.assertEqual(len(result["cases"]["overlap"]), 3)
        self.assertEqual(result["cases"]["primary"]["01"]["tie"], 1)
        for alter in (lambda d: d.update(kind="model"), lambda d: d["votes"].pop(),
                      lambda d: d["votes"][0].update(preferred="tie"), lambda d: d["votes"][0]["display"].reverse()):
            changed = copy.deepcopy(record)
            alter(changed)
            with self.assertRaises(ValueError):
                tally.tally([changed], checks)
        with self.assertRaises(ValueError):
            tally.tally([record, record], checks)
        checks["01-full"]["sha256"] = "changed"
        with self.assertRaises(ValueError):
            tally.tally([record], checks)

    def test_reversal_and_separate_case_sets(self):
        positions = study.positions()
        self.assertEqual(len(study.order()), 60)
        self.assertEqual(len(positions), 36)
        for case in set(k for k, _ in positions):
            first, second = [p for k, p in positions if k == case]
            self.assertEqual(first, second[::-1])
        data = records()
        self.assertEqual(primary(data)["counts"]["W"], 12)
        self.assertEqual(score.score(data)["overlap"]["comparisons"]["full_base"]["joint"]["counts"]["W"], 3)

    def test_disagreement_and_order_sensitive_votes_do_not_count_as_wins(self):
        data = records()
        change_rank(data, "04", "opus", "base", 1)
        change_rank(data, "05", "astra", "full", 4)
        change_rank(data, "05", "astra", "timing", 1)
        joint = primary(data)
        self.assertEqual(joint["counts"], dict(W=10, T=0, L=0, X=0, **{"?": 2}))
        self.assertEqual(joint["order_sensitive"], ["04", "05"])
        self.assertEqual(joint["any_loss_vote"], ["05"])

    def test_failed_judges_disclosed_and_removed(self):
        data = records()
        change_rank(data, "cal1", "opus", "base", 2)
        result = score.score(data)
        self.assertEqual(result["eligible"], ["astra"])
        change_rank(data, "cal2", "astra", "match", 1)
        self.assertFalse(score.score(data)["eligible"])
        self.assertEqual(primary(data)["counts"]["?"], 12)
        self.assertIsNone(primary(data)["test"]["p"])

    def test_delivery_failures_are_visible_in_both_denominators(self):
        data = records()
        for name in ("01-full", "02-base", "03-base", "03-full"):
            data["checks"][name]["failure"] = "timeout"
        result = primary(data)
        self.assertEqual(result["counts"], dict(W=10, L=1, T=0, X=1, **{"?": 0}))
        self.assertEqual(result["valid_counts"], {"W": 9, "L": 0, "T": 0, "?": 0})
        self.assertEqual(result["valid_only"]["n"], 9)
        self.assertAlmostEqual(score.binomial(7, 0)["p"], .015625)
        self.assertEqual(score.binomial(0, 7)["interval"], [0.0, .40962])

    def test_selection_keeps_the_evaluating_judge_blind(self):
        data = records()
        change_rank(data, "01", "astra", "base", 1)
        change_rank(data, "02", "opus", "base", 1)
        d = score.score(data)["selection"]
        self.assertEqual(d["astra"]["cases"]["01"], "retained")
        self.assertIn(d["opus"]["cases"]["01"], ["WT", "TW"])
        self.assertEqual(d["opus"]["cases"]["02"], "retained")
        self.assertEqual(d["astra"]["counts"]["WW"], 10)
        change_rank(data, "cal1", "astra", "base", 2)
        self.assertEqual(score.score(data)["selection"], {})

    def test_changed_inputs_wrong_media_and_missing_arms_rejected(self):
        original = records()
        for alter in (lambda d: d["art"].pop("08-full"),
                      lambda d: d["inputs"]["cases"]["12"].update(brief="other"),
                      lambda d: d["checks"]["05-match"].update(frames=143),
                      lambda d: d["art"]["05-match"]["answer"].update(svg="other"),
                      lambda d: d["boards"].pop(),
                      lambda d: d["art"]["05-full"].update(image_sha256=["image"]),
                      lambda d: d["judges"]["astra"][2]["image_sha256"].reverse(),
                      lambda d: d["judges"]["opus"][1].update(served=["other"]),
                      lambda d: d["judges"]["astra"].pop()):
            data = copy.deepcopy(original)
            alter(data)
            with self.assertRaises(ValueError):
                score.score(data)

    def test_archive_round_trip_does_not_overwrite_a_trial(self):
        data = records()
        with tempfile.TemporaryDirectory() as tmp, patch.object(score, "verify_inputs") as verify:
            root = Path(tmp)
            study.save(root / "trial.json", data)
            study.save(root / "summary.json", score.score(data))
            out = root / "working"
            score.replay(root, out)
            verify.assert_called_once_with(data["inputs"])
            self.assertEqual(study.read(out / "art" / "03-base.json"), data["art"]["03-base"])
            self.assertEqual(study.read(out / "judges" / "opus" / "01.json"), data["judges"]["opus"][1])
            with self.assertRaises(FileExistsError):
                score.replay(root, out)
            study.save(root / "summary.json", {})
            with self.assertRaises(ValueError):
                score.replay(root)
