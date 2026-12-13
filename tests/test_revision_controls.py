"""Real encodes for the reference-based checks used in the revision pilot."""
import json
import subprocess
import unittest

from eval.agent_bench import judge_encode
from eval.revision_controls import matches, measure, replay
from framx.media import ffmpeg
from tests.helpers import IsolatedTestCase, make_video


class TestRevisionControls(IsolatedTestCase):
    def test_observations_and_localisation(self):
        original = make_video(self.root / "source.mp4", size="480x270", fps=25, duration=4)
        before = self.root / "before.mp4"
        after = self.root / "after.mp4"
        judge_encode(original, before)
        for kind, filters in [
            ("same", {"crf": 23}),
            ("mute-second-half", {"af": "volume=0:enable='gte(t,2)'"}),
            ("louder-8db", {"af": "volume=8dB:enable='gte(t,2)'"}),
            ("picture-late-0.25", {"vf": "tpad=start=6:start_mode=clone,trim=duration=4"}),
            ("black-0.5", {"vf": "drawbox=color=black:t=fill:enable='between(t,1.75,2.25)'"}),
            ("first-word-cut", {"start": 0.32}),
        ]:
            with self.subTest(kind=kind):
                judge_encode(original, after, **filters)
                observed = json.loads(json.dumps(measure(before, after), allow_nan=False))
                self.assertTrue(matches(observed, {"kind": kind, **filters}, 4), observed)
                if kind != "same":
                    self.assertFalse(matches(observed, {"kind": "same"}, 4))
        judge_encode(original, after, vf="drawbox=color=black:t=fill:enable='between(t,0.5,1)'")
        wrong_time = measure(before, after)
        self.assertEqual(wrong_time["detected"], "black")
        self.assertFalse(matches(wrong_time, {"kind": "black-0.5"}, 4))

    def test_reference_order_and_detail_control(self):
        folder = self.root / "judge"
        clips = folder / "clips"
        clips.mkdir(parents=True)
        source = self.root / "source.mp4"
        subprocess.run([ffmpeg(), "-v", "error", "-f", "lavfi", "-i",
                        "testsrc2=s=1280x720:r=24:d=1", "-f", "lavfi", "-i",
                        "sine=duration=1", "-c:v", "libx264", "-c:a", "aac", str(source)], check=True)
        judge_encode(source, clips / "base.mp4")
        judge_encode(source, clips / "blur.mp4", vf="scale=640:360,scale=1280:720")
        (folder / "controls.json").write_text(json.dumps({"p": {"files": ["blur.mp4", "base.mp4"]}}))
        (folder / "key.json").write_text(json.dumps({"base.mp4": {"role": "clean", "kind": "360p"},
                                                      "blur.mp4": {"role": "damaged", "kind": "360p"}}))
        results = json.loads(json.dumps(replay(self.root), allow_nan=False))
        self.assertEqual(results["matched_changes"], 1, results)
        diff = replay(self.root, "diff")
        self.assertEqual(diff["matched_changes"], 1, diff)
        self.assertGreater(diff["pairs"][0]["review_s"], 0)


if __name__ == "__main__":
    unittest.main()
