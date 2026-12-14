"""Recount recorded reviews offline and fail on broken pairings or missing evidence."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from eval.quality.self_review import score


class VisualReviewEvidence(unittest.TestCase):
    def setUp(self):
        self.data = score.read(score.RESULTS / "records.json")

    def test_offline_tallies_do_not_count_keeps_as_ties_or_wins(self):
        with patch("subprocess.run", side_effect=AssertionError("must not invoke a model")):
            results = score.recount()
        first, replay = results["original"], results["replay"]
        self.assertEqual([first["brief"]["checked"][k] for k in ("win", "loss", "kept", "tie", "unresolved")],
                         [0, 0, 11, 0, 1])
        self.assertEqual(first["note"]["checked"]["win"], 9)
        self.assertEqual(first["note"]["versus_plain"]["same"], 8)
        self.assertEqual(first["note"]["versus_plain"]["loss"], 1)
        self.assertEqual(first["brief"]["plain_local"]["loss"], 1)
        self.assertEqual(first["cost"]["all"]["checked"]["calls"]["total"], 35)
        self.assertEqual(replay["note"]["checked"]["win"], 12)
        self.assertEqual(replay["new_calls"]["calls"]["total"], 4)
        self.assertNotIn("cost", replay)
        self.assertEqual(results["portrait"]["brief"]["checked"]["kept"], 10)
        self.assertEqual(results["portrait"]["brief"]["plain_raw"]["loss"], 3)
        self.assertEqual(results["titles"]["brief"]["checked"]["win"], 4)
        self.assertEqual(results["titles"]["brief"]["focused_raw"]["any_adverse"], 1)
        self.assertEqual(results["titles"]["brief"]["checked"]["any_adverse"], 0)

    def test_a_missing_ballot_or_wrong_side_does_not_become_a_keep(self):
        name, pair = self.data["ballots"].popitem()
        with self.assertRaisesRegex(ValueError, "Unscored"):
            score.score(self.data)
        self.data["ballots"][name] = pair
        pair["reversed"].reverse()
        with self.assertRaises(ValueError):
            score.score(self.data)

    def test_an_incorrect_promotion_or_mismatched_evidence_is_rejected(self):
        trial = self.data["trials"]["return-note-focused"]
        trial["calls"][1]["answer"]["risk"] = True
        with self.assertRaisesRegex(ValueError, "recommendation"):
            score.score(self.data)
        trial["calls"][1]["answer"]["risk"] = False
        trial["calls"][0]["image"] = "different"
        with self.assertRaisesRegex(ValueError, "evidence"):
            score.score(self.data)

    def test_the_mix_and_clock_must_match(self):
        guard = self.data["trials"]["reach-note-focused"]["guard"]
        for field in ("mix_equal", "clock_equal"):
            guard[field] = False
            with self.assertRaises(ValueError):
                score.score(self.data)
            guard[field] = True

    def test_cached_input_and_reasoning_are_not_double_counted(self):
        codex = dict(input_tokens=7000, cached_input_tokens=4000, output_tokens=260, reasoning_output_tokens=220)
        claude = dict(input_tokens=500, cache_creation_input_tokens=900, cache_read_input_tokens=1400, output_tokens=50)
        self.assertEqual(score.usage(dict(usage=codex))["tokens"], 7260)
        self.assertEqual(score.usage(dict(usage=claude))["tokens"], 2850)

    def test_final_delivery_covers_all_reviews_and_published_candidates(self):
        data = score.read(score.RESULTS / "delivery.json")
        changes = score.read(score.RESULTS / "replay.json")["changes"]
        self.assertEqual(sum(map(len, data.values())), 40)
        approved = []
        for key, cases in data.items():
            group = self.data if key == "study" else score.read(score.RESULTS / f"{key}.json")
            self.assertEqual(set(cases), {name for name in group["trials"] if name.endswith("focused")})
            for name, result in cases.items():
                trace = group["trials"][name]
                if key == "study":
                    trace = dict(trace, **changes.get(name, {}))
                self.assertEqual(result["decision"], trace["status"])
                if result["decision"] != "proposed":
                    self.assertNotIn("after", result)
                    continue
                approved.append(name)
                self.assertEqual(result["added"], [])
                self.assertEqual(result["before"], result["after"])
                self.assertTrue(result["audio_packets_equal"])
                for k, v in trace["guard"].items():
                    self.assertEqual(result["guard"][k], v)
        self.assertEqual(len(approved), 18)

    def test_local_viewer_uses_exact_recommendations_and_keeps_goals_separate(self):
        from eval.quality import ballot, tally
        from eval.quality.self_review.watch import ARMS, movies
        pairs = movies()
        ids = list(pairs)
        sides = ballot.arrange(ids, 10)
        votes = [dict(case=k, display=ARMS[::-1] if s else ARMS, choice="tie", preferred="tie")
                 for k, s in zip(ids, sides)]
        stub = dict(version=2, arms=ARMS, seed=10, votes=votes, kind="human", overlap=False,
                    fingerprint=ballot.fingerprint(ARMS, pairs))
        groups = tally.tally([stub])["cases"]
        self.assertEqual({k: len(v) for k, v in groups.items()}, dict(brief=1, note=12, titles=5))
        votes[0]["display"] = votes[0]["display"][::-1]
        with self.assertRaises(ValueError):
            tally.tally([stub])

    def test_reconstructed_movies_cannot_be_scored_as_the_archived_exports(self):
        from eval.quality.self_review import watch
        with tempfile.TemporaryDirectory() as tmp, patch.object(watch, "write_page") as write:
            root = Path(tmp)
            for group, name, key, *_ in watch.entries():
                for folder, label in (("cuts", key), ("candidates", name)):
                    path = root / group / folder / f"{label}.mp4"
                    path.parent.mkdir(exist_ok=True, parents=True)
                    path.write_bytes(b"rerender")
            with self.assertRaisesRegex(ValueError, "empty"):
                watch.rebuild(root, preview=True)
            with self.assertRaisesRegex(ValueError, "Export mismatch"):
                watch.build(root, root / "blind.html")
            write.assert_not_called()
            watch.build(root, root / "preview.html", preview=True)
            page = write.call_args.args[1]
            self.assertTrue(page["preview"])
            self.assertFalse(page["verified"])
            self.assertFalse(any(page["reversed"]))
            self.assertEqual(len(page["rows"]), 18)
            self.assertNotIn("seed", page)
            self.assertNotIn("fingerprint", page)
