"""Publish only the private files that passed comparison, even after an interrupted save."""

import json
import threading
from pathlib import Path
from unittest import mock

from framx import feedback, proposals, render, review, runs
from tests.helpers import IsolatedTestCase, make_index, make_video, sample_words


class TestProposalGuard(IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.source = make_video(self.media_dir / "talk.mp4").resolve()
        make_index(self.source, sample_words())
        self.out = (self.root / "cut.mp4").resolve()
        render.render_timeline(
            {
                "video": [{"source": str(self.source), "in": 0.1, "out": 2.7}],
                "captions": True,
                "size": "320x180",
                "fps": 10,
            },
            self.out,
        )
        self.body = {"version": str(review.record(self.out)["mtime"])}
        self.paths = [
            self.out,
            self.out.with_suffix(".srt"),
            self.out.with_suffix(".words.json"),
            render.record_path(self.out),
        ]
        self.original = self.snapshot()

    def snapshot(self):
        return [path.read_bytes() for path in self.paths]

    def proposal(self, track="mix"):
        p = proposals.Proposal(
            self.out,
            self.body,
            "Add title",
            "claude",
            None,
            saved=True,
            rules={"version": 1, "preserve": [{"track": track}]},
        )
        self.addCleanup(p.close)
        p.finish(json.dumps({"changes": {"overlays": [{"text": "Opening", "start": 0.1, "end": 1.1}]}}))
        p.run.set(status="done")
        return p

    def test_candidate_sidecars_rules_and_input_are_frozen(self):
        for part in ("movie", "srt", "words.json", "record", "rules", "input"):
            with self.subTest(part=part):
                p = self.proposal()
                self.assertEqual(p.comparison["verification"], "pass")
                if part == "rules":
                    p.rules["preserve"].clear()
                else:
                    path = {"input": self.source, "movie": p.movie, "record": p.record}.get(
                        part, p.movie.with_suffix("." + part)
                    )
                    path.write_bytes(path.read_bytes())
                with self.assertRaisesRegex(ValueError, "changed"):
                    p.accept()
                self.assertEqual(self.snapshot(), self.original)
                self.assertFalse(p.mark_discard())

    def test_another_tab_makes_a_comparison_stale(self):
        a, b = self.proposal(), self.proposal()
        a.accept()
        committed = self.snapshot()
        with self.assertRaises(ValueError):
            b.accept()
        self.assertEqual(self.snapshot(), committed)
        self.assertEqual(review.record(self.out)["comparison"]["base"], "saved")
        self.assertEqual(len(review.record(self.out)["history"]), 1)
        self.assertEqual(len(feedback.edits(self.out)), 1)
        self.body["version"] = str(review.record(self.out)["mtime"])
        pending = proposals.Proposal(self.out, self.body, "Change title", "claude", None, saved=True)
        self.addCleanup(pending.close)
        pending.finish(
            json.dumps({"changes": {"overlays": [{"text": "Different", "start": 1.5, "end": 2.0}]}})
        )
        pending.run.set(status="done")
        review.revert(str(self.out), review.record(self.out)["history"][0]["id"], threading.Lock())
        restored = self.snapshot()
        with self.assertRaisesRegex(ValueError, "newer render"):
            pending.accept()
        self.assertEqual(self.snapshot(), restored)

    def test_interrupted_words_publication_restores_all_four_files(self):
        p = self.proposal()
        original = Path.replace

        def fail_words(path, dest):
            if path.suffix == ".stage" and dest == self.paths[2]:
                raise OSError("injected failure")
            return original(path, dest)

        with mock.patch.object(Path, "replace", fail_words), self.assertRaisesRegex(OSError, "injected"):
            p.accept()
        self.assertEqual(self.snapshot(), self.original)
        self.assertEqual(str(review.state(str(self.out))["version"]), self.body["version"])
        for path in self.paths:
            self.assertFalse(list(path.parent.glob("*." + p.run.id + ".*")))
        self.assertFalse(feedback.edits(self.out))

    def test_persistent_restore_error_keeps_the_last_backup_and_finishes_rollback(self):
        p = self.proposal()
        original = Path.replace

        def fail(path, dest):
            if (path.suffix == ".stage" and dest == self.paths[2]) or (
                path.suffix == ".bak" and dest == self.paths[1]
            ):
                raise OSError("interrupted")
            return original(path, dest)

        with mock.patch.object(Path, "replace", fail), self.assertRaisesRegex(OSError, "Could not restore"):
            p.accept()
        (backup,) = self.out.parent.glob("*.srt.*.bak")
        self.assertEqual(backup.read_bytes(), self.original[1])
        for i in (0, 2, 3):
            self.assertEqual(self.paths[i].read_bytes(), self.original[i])

    def test_temporary_or_self_referential_sources_do_not_survive_publication(self):
        p = proposals.Proposal(self.out, self.body, "Use another source", "claude", None, saved=True)
        self.addCleanup(p.close)
        other = self.proposal()
        for source in (self.out, other.movie):
            with self.assertRaisesRegex(ValueError, "durable sources"):
                p.finish(json.dumps({"changes": {"video": [{"source": str(source), "out": 2}]}}))
        self.assertEqual(self.snapshot(), self.original)

    def test_private_session_does_not_resume_as_a_writer(self):
        p = self.proposal("music")
        with self.assertRaisesRegex(ValueError, "protections"):
            p.accept()
        self.assertTrue(p.comparison["queue"][0]["full"])
        self.assertEqual(self.snapshot(), self.original)
        p.run.set(session="offline")
        with self.assertRaisesRegex(ValueError, "private"):
            runs.ask(p.run, "write the saved movie")
        for agent in runs.NAMES:
            args = runs.command(agent, agent, "edit", None, self.root, proposal=True)
            self.assertTrue({"bypassPermissions", "danger-full-access", "--auto"}.isdisjoint(args))
