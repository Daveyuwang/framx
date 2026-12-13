"""Rehearse the archived editing comparisons without private footage, transcription or model calls."""
import copy
from unittest import TestCase

from eval.quality import archive, editorial, repairs
from eval.quality.models import digest
from eval.quality.score import JUDGES


def example():
    cases = archive.inputs()
    data = dict(runs_sha256=digest(archive.RUNS.read_bytes()), prompt=archive.PROMPT, media={},
                prompts=[], judges={j: [] for j in JUDGES}, briefs={})
    for case in cases.values():
        data["briefs"][case["task"]] = archive.TASKS[case["task"]]["brief"]
        for source in case["arms"].values():
            data["media"][source] = dict(times=[1.,2.], boards={k:digest(source+k) for k in ("A1","A2","B1","B2")})
    for i, (case, sides) in enumerate(archive.positions()):
        marks = [data["media"][cases[case]["arms"][s]]["boards"][a+n] for s, a in zip(sides,"AB") for n in "12"]
        preferred = "tie" if case.endswith("-same") else "AB"[sides.index("intact" if case.endswith("-fault") else "framx")]
        data["prompts"].append(digest(str(i)))
        for j, model in JUDGES.items():
            answer = dict(A="1.00s legible", B="2.00s legible", violations="", pick=preferred)
            data["judges"][j].append(dict(answer=answer, status="answered", tools=[], model=model,
                                           effort="high", served=[model], seconds=1, image_sha256=marks.copy(),
                                           prompt_sha256=digest(str(i))))
    return data


def change(data, case, judge, **fields):
    for i, (name, _) in enumerate(archive.positions()):
        if case == name:
            data["judges"][judge][i]["answer"].update(fields)
            return
    raise AssertionError(case)


class ArchivedEdits(TestCase):
    def test_published_votes_and_preserved_frames(self):
        self.assertEqual(editorial.replay()["joint"]["pairs"], {"W":4, "L":2, "T":0, "?":12})
        data = repairs.read(repairs.STORED)
        self.assertEqual(repairs.score(data), data["results"])
        for tamper in (lambda r: r["checks"]["1"].update(first=12),
                       lambda r: r["checks"]["3"]["audio"].update(decoded="changed"),
                       lambda r: r["comparisons"][0]["sides"].reverse()):
            invalid = copy.deepcopy(data)
            tamper(invalid)
            with self.assertRaises(ValueError):
                repairs.score(invalid)

    def test_tests_run_on_briefs_and_cannot_count_repeat_votes_twice(self):
        data = example()
        stats = editorial.recount(data)
        self.assertEqual(stats["joint"]["pairs"]["W"], 18)
        self.assertEqual(stats["joint"]["faster_with_fewer_inputs"]["W"], 15)
        self.assertEqual(stats["joint"]["test"]["n"], 8)
        self.assertEqual(stats["joint"]["test"]["p"], .0078125)
        change(data, "ted-linkedin-1", "astra", pick="tie")
        stats = editorial.recount(data)["joint"]
        self.assertEqual(stats["pairs"]["W"], 17)
        self.assertEqual(stats["briefs"]["W"], 8)
        self.assertEqual(stats["order_sensitive"], ["ted-linkedin-1"])
        change(data, "ted-linkedin-2", "opus", A="Missing time")
        self.assertEqual(editorial.recount(data)["joint"]["briefs"]["W"], 7)

    def test_every_control_must_pass_both_ways(self):
        data = example()
        change(data, "kinetic-data-same", "opus", pick="B")
        self.assertEqual(editorial.recount(data)["eligible"], ["astra"])
        change(data, "hybrid-dance-fault", "astra", pick="tie")
        stats = editorial.recount(data)
        self.assertFalse(stats["eligible"])
        self.assertEqual(stats["joint"]["pairs"]["?"], 18)
        self.assertIsNone(stats["joint"]["test"]["p"])

    def test_archive_rejects_missing_trials_or_changed_evidence(self):
        fixture = example()
        for alter in (lambda d:d["judges"]["astra"].pop(),
                      lambda d:d["judges"]["opus"][1]["image_sha256"].reverse(),
                      lambda d:d["prompts"].reverse(),
                      lambda d:d.update(prompt="other")):
            data = copy.deepcopy(fixture)
            alter(data)
            with self.assertRaises(ValueError):
                editorial.recount(data)
