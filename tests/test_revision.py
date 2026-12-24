"""Compare independently encoded deliveries. No index, agent, cloud model or render record."""
import json
import re
import subprocess
import sys
import threading
from concurrent.futures import CancelledError

from unittest.mock import patch

import numpy as np

from framx import media, revision, sound, verify
from tests.helpers import IsolatedTestCase


class TestRevision(IsolatedTestCase):
    def movie(self, name, picture="testsrc2", video_filter="null", audio_filter="anull", fps="10"):
        out = self.root / (name + ".mov")
        cmd = [media.ffmpeg(), "-v", "error", "-f", "lavfi", "-i", f"{picture}=size=192x108:rate={fps}:duration=6",
               "-f", "lavfi", "-i", "aevalsrc=0.3*sin(2*PI*370*t)|0.15*sin(2*PI*220*t):s=48000:d=6",
               "-vf", video_filter, "-c:v", "libx264", "-crf", "0", "-fps_mode", "passthrough"]
        cmd += ["-af", audio_filter, "-c:a", "pcm_s16le"] if audio_filter else ["-an"]
        subprocess.run([*cmd, str(out)], check=True)
        return out

    def test_one_frame_and_an_unexpected_gain_change(self):
        before = self.movie("original")
        after = self.movie("flash", video_filter="drawbox=color=red:t=fill:enable='eq(n,15)+eq(n,44)'",
                           audio_filter="volume=3dB:enable='between(t,1.5,1.9)'")
        r = revision.compare(before, after, {"version": 1, "preserve": [{"track": "mix"}]})
        self.assertEqual(r["verification"], "fail")
        frames = [c["before_frames"] for c in r["changes"] if c["track"] == "picture"]
        self.assertEqual(frames, [[15, 16], [44, 45]])
        mix, = [c for c in r["changes"] if c["track"] == "mix"]
        self.assertAlmostEqual(mix["gain_db"], 3, delta=0.2)
        self.assertAlmostEqual(mix["before_s"][0], 1.5, delta=0.03)
        self.assertEqual(len(r["review"]["after_s"]), 2)
        self.assertIn(mix["id"], r["rules"][0]["changes"])

    def test_head_trim_and_untouched_tail(self):
        before = self.movie("original")
        cut = self.movie("trim", video_filter="trim=start=3,setpts=PTS-STARTPTS",
                         audio_filter="atrim=start=3,asetpts=PTS-STARTPTS")
        rules = {"version": 1, "require": [{"op": "trim_head", "seconds": 3}],
                 "preserve": [{"track": "mix", "scope": "retained"}]}
        r = revision.compare(before, cut, rules)
        self.assertEqual(r["verification"], "pass", r)
        self.assertEqual(r["alignment"][0]["before_s"], [3, 6])
        self.assertEqual(r["changes"][0]["before_s"], [0, 3])
        self.assertIsNone(r["changes"][0]["after_s"])
        self.assertEqual(r["first_review"]["side"], "before")
        self.assertIn("on the original", revision.summary(dict(r, changes=[], total_changes=1, offset=1)))
        self.assertEqual(len(r["changes"]), 1)
        self.assertEqual(revision.compare(before, before, rules)["verification"], "fail")
        # A new opening in its place is no trim.
        r["alignment"][0]["after_s"] = [2, 5]
        verify.evaluate(verify.parse(rules), r)
        self.assertEqual([rule["state"] for rule in r["rules"]], ["pass", "fail"])

    def test_repeated_still_and_different_rates_need_review(self):
        base = self.movie("still", "color")
        cut = self.movie("trimmed", "color", "trim=duration=3", "atrim=duration=3")
        r = revision.compare(base, cut, {"version": 1, "require": [{"op": "trim_head", "seconds": 3}]})
        self.assertEqual(r["verification"], "unknown")
        self.assertEqual(r["review"]["before_s"], [[0, 6]])
        other = self.movie("other", fps="30000/1001")
        result = revision.compare(base, other)
        self.assertFalse(result["alignment"])
        self.assertEqual(result["candidate"]["fps"], "30000/1001")

    def test_a_header_from_another_thread_can_run_into_the_log(self):
        source = self.movie("silent", "color", audio_filter=None)
        capture, info = media.capture, revision.inspect(source)
        original = revision._decode(dict(info), self.root / "expected", None)
        for name, found, written, reads in (("clock", rb"\[showinfo@detail @ [^]]+\] config in", rb"  Stream #1:0: Video: rawvideo, 30 fps, config in", 1),
                                            ("row", rb" duration:", rb" encoder : Lavf\n duration:", 2)):
            def mixed(args, **kwargs):
                result = capture(args, **kwargs)
                if "-y" not in args:
                    result.stderr = re.sub(found, written, result.stderr, count=1)
                return result

            with self.subTest(name), patch.object(media, "capture", side_effect=mixed) as read:
                again = revision._decode(dict(info), self.root / name, None)
                self.assertEqual(read.call_count, reads)
                np.testing.assert_array_equal(original.times, again.times)

    def test_interleaved_audio_header_requires_an_independent_complete_picture_clock(self):
        source = self.movie("still", "color")
        capture = media.capture
        info = revision.inspect(source)
        original = revision._decode(dict(info), self.root / "expected", None)

        def interleaved(args, **kwargs):
            result = capture(args, **kwargs)
            if "0:a:0" in args or also_break_second_read:
                result.stderr = result.stderr.replace(b" duration:", b" encoder : Lavf\n duration:", 1)
            return result

        also_break_second_read = False
        with patch.object(media, "capture", side_effect=interleaved) as read:
            recovered = revision._decode(dict(info), self.root / "recovered", None)
            self.assertEqual(read.call_count, 2)
            self.assertNotIn("0:a:0", read.call_args.args[0])
            for field in ("times", "detail", "picture", "audio", "checksums"):
                np.testing.assert_array_equal(getattr(original, field), getattr(recovered, field))
            also_break_second_read = True
            with self.assertRaisesRegex(ValueError, "complete picture timeline"):
                revision._decode(dict(info), self.root / "broken", None)
            self.assertEqual(read.call_count, 4)

    def test_fractional_frame_trim_uses_the_measured_frame_duration(self):
        rate = "30000/1001"
        base = self.movie("original", audio_filter=None, fps=rate)
        cut = self.movie("trimmed", video_filter="trim=start_frame=90,setpts=PTS-STARTPTS", audio_filter=None, fps=rate)
        rules = {"version": 1, "require": [{"op": "trim_head", "seconds": 3}]}
        r = revision.compare(base, cut, rules)
        self.assertEqual(r["verification"], "pass")
        self.assertAlmostEqual(r["alignment"][0]["before_s"][0], 3.003)
        self.assertEqual(r["changes"][0]["before_frames"], [0, 90])

    def test_changed_during_decode_is_never_verified(self):
        base = self.movie("original")
        other = self.movie("revision")

        def replace(frac, _):
            if frac >= 0.75:
                other.write_bytes(b"replaced after decoding")

        with self.assertRaisesRegex(ValueError, "changed during comparison"):
            revision.compare(base, other, {"version": 1, "preserve": [{"track": "mix"}]}, report=replace)

    def test_missing_sound_and_inconclusive_stems(self):
        original, silent = self.movie("original"), self.movie("silent", audio_filter=None)
        r = revision.compare(original, silent, {"version": 1, "preserve": [{"track": "music"}, {"track": "mix"}]})
        self.assertEqual([rule["state"] for rule in r["rules"]], ["unknown", "fail"])
        self.assertEqual(r["verification"], "fail")
        self.assertEqual(r["changes"][0]["kind"], "delete")
        self.assertEqual(r["changes"][0]["track"], "mix")

    def test_delayed_picture_and_detail_loss_at_original_size(self):
        base = self.movie("original")
        delayed = self.movie("late", video_filter="tpad=start=4:start_mode=clone,trim=duration=6")
        result = revision.compare(base, delayed)
        shift, = [row for row in result["changes"] if row["kind"] == "shift"]
        self.assertAlmostEqual(shift["offset_s"], 0.4)
        self.assertEqual({c["track"] for c in result["changes"]}, {"picture"})
        blurred = self.movie("soft", video_filter="scale=48:26,scale=192:108")
        result = revision.compare(base, blurred)
        self.assertIn("detail_loss", [c["kind"] for c in result["changes"]])

    def test_zero_gain_and_channel_change_are_audible_edits(self):
        base = self.movie("original")
        muted = self.movie("silent-tail", audio_filter="volume=0:enable='gte(t,3)'")
        changed, = revision.compare(base, muted)["changes"]
        self.assertEqual(changed["kind"], "mute")
        self.assertAlmostEqual(changed["after_s"][0], 3, delta=0.03)
        swapped = self.movie("swapped", audio_filter="pan=stereo|c0=c1|c1=c0")
        report = revision.compare(base, swapped, {"version": 1, "preserve": [{"track": "mix"}]})
        self.assertEqual(report["verification"], "fail")

    def test_aac_rechecks_isolated_residuals_on_the_same_clock(self):
        # A weak, uncorrelated residual on a single block has no support around it.
        # A coherent gain, a gap and sustained change across a chunk boundary must survive.
        block = revision.BLOCK
        x = np.full((300, block, 2), .1, dtype=np.float32)
        y = x.copy()
        y[1, ::2, 0] += .047
        y[1, 1::2, 0] -= .047
        y[18, :, 1] *= 1.22
        y[40] = 0
        y[249:251, ::2, 1] += .047
        y[249:251, 1::2, 1] -= .047

        def ranges(aac):
            before, after = x.reshape(-1, 2), y.reshape(-1, 2)
            return [c["after_s"] for c in revision._mix(before, after, 0, 0, len(before), None, aac=aac)]

        real = [[.36, .38], [.8, .82], [4.98, 5.02]]
        self.assertEqual(ranges(False), [[.02, .04], *real])
        self.assertEqual(ranges(True), real)

    def test_a_new_level_with_held_peaks_is_one_change(self):
        t = np.arange(6 * revision.RATE) / revision.RATE
        loud = (t % 1.5) < .3
        x = np.tile((np.where(loud, .8, .2) * np.sin(2 * np.pi * 440 * t))[:, None], 2).astype("<f4")
        y = x * np.where(loud, 1, .7)[:, None].astype("<f4")
        y[4*revision.RATE:5*revision.RATE] *= 0  # one second went missing
        y[round(5.3*revision.RATE):round(5.5*revision.RATE)] /= .7  # and a quiet word kept its old level
        self.assertAlmostEqual(revision._level(x, y, [(0, 0, len(x), (False, False))]), -3.1, delta=.05)
        rows = revision._mix(x, y, 0, 0, len(x), None, level=-3.1)
        self.assertEqual([(row["kind"], row["after_s"], row["gain_db"]) for row in rows], [("mute", [4, 5], None), ("replace", [5.3, 5.5], 0)])

    def test_trimmed_aac_detects_lag_and_gain_without_reporting_codec_noise(self):
        def encode(name, start, gain):
            output = self.root / f"{name}.mp4"
            subprocess.run([media.ffmpeg(), "-v", "error", "-f", "lavfi", "-i",
                            "testsrc2=size=192x108:rate=10:duration=9", "-f", "lavfi", "-i",
                            "anoisesrc=color=brown:r=48000:d=9:seed=354",
                            "-vf", "trim=start=3,setpts=PTS-STARTPTS" if start else "null",
                            "-af", f"atrim=start={start}:duration=6,asetpts=PTS-STARTPTS,volume={gain}" if start else "anull",
                            "-c:v", "libx264", "-crf", "0", "-c:a", "aac", "-b:a", "192k", str(output)], check=True)
            return output

        base = encode("original", 0, 1)
        rules = {"version": 1, "preserve": [{"track": "mix", "scope": "retained"}]}
        clean = revision.compare(base, encode("clean", 3, 1), rules)
        self.assertEqual(clean["verification"], "pass", clean["changes"][:3])
        self.assertEqual(revision.compare(base, encode("louder", 3, 1.4), rules)["verification"], "fail")
        slip = revision.compare(base, encode("late", 2.75, 1), rules)
        self.assertEqual(slip["verification"], "fail")
        mix, = [c for c in slip["changes"] if c["track"] == "mix"]
        self.assertAlmostEqual(mix["offset_s"], .25)
        first, removed = revision.review_queue(slip)
        self.assertEqual(first["ids"], [mix["id"]])
        self.assertEqual(removed["before_s"], [0, 4])

    def test_the_same_sound_from_another_encoder_is_no_change(self):
        if not sound._apples_encoder():
            self.skipTest("Apple's encoder does not start here")
        rng, t = np.random.default_rng(4), np.arange(12 * revision.RATE) / revision.RATE
        hits = np.exp(-(t % .5) * 40) * rng.normal(0, .3, len(t)) + .01 * np.sin(2 * np.pi * 90 * t)
        x = hits.astype("<f4").repeat(2).reshape(-1, 2)

        def movie(name, codec, samples):
            out = self.root / f"{name}.mp4"
            subprocess.run([media.ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=192x108:rate=10:duration=12",
                            "-f", "f32le", "-ar", "48000", "-ac", "2", "-i", "-", "-c:v", "libx264", *codec, str(out)],
                           input=samples.tobytes(), check=True)
            return out

        before = movie("before", ["-c:a", "aac", "-b:a", "160k"], x)
        self.assertEqual(revision.compare(before, movie("same", sound.aac(len(x)), x))["changes"], [])
        y = x.copy()
        y[6 * revision.RATE:7 * revision.RATE] *= .5
        change, = revision.compare(before, movie("softer", sound.aac(len(x)), y))["changes"]
        self.assertAlmostEqual(change["gain_db"], -6, delta=.5)
        np.testing.assert_allclose(change["after_s"], [6, 7], atol=.05)

    def test_sustained_violation_precedes_a_brief_transient_and_ordinary_edits(self):
        items = [dict(id=rid, before_s=times, after_s=times) for rid, times in
                 (("title", [1, 2]), ("click", [5, 5.02]), ("gain", [10, 11]))]
        result = dict(base={"duration_s": 14}, candidate={"duration_s": 14}, alignment=[{}], changes=items,
                      rules=[dict(state="fail", changes=["click", "gain"])])
        self.assertEqual([x["ids"] for x in revision.review_queue(result)], [["gain"], ["click"], ["title"]])

    def test_require_change_within_a_single_window_and_prioritise_leaks(self):
        original = self.movie("base")
        rule = dict(op="change_within", track="picture", window_s=[1.5, 1.6])
        rules = dict(version=1, require=[rule], preserve=[dict(track="mix")])
        def compare(name, frames):
            candidate = self.movie(name, video_filter=f"drawbox=color=red:t=fill:enable='{frames}'")
            return revision.compare(original, candidate, rules)

        good = compare("title", "eq(n,15)")
        self.assertEqual(good["verification"], "pass")
        late = compare("flash", "eq(n,15)+eq(n,49)")
        self.assertEqual(late["verification"], "fail")
        self.assertEqual(late["rules"][1]["changes"], ["d2"])
        self.assertEqual(late["first_review"]["ids"], ["d2"])
        self.assertAlmostEqual(late["first_review"]["after_s"][0], 3.9)
        self.assertIn("Review first", revision.summary(late))
        self.assertEqual(compare("crosses", "between(n,15,16)")["verification"], "fail")
        missing = revision.compare(original, original, rules)
        self.assertEqual(missing["verification"], "fail")
        self.assertTrue(missing["first_review"]["full"])
        self.assertEqual(missing["review"]["after_s"], [[0, 6]])
        with self.assertRaisesRegex(ValueError, "cannot both preserve"):
            revision.compare(original, original, dict(rules, preserve=[dict(track="picture")]))
        trimmed = self.movie("short", video_filter="trim=start=1,setpts=PTS-STARTPTS",
                             audio_filter="atrim=start=1,asetpts=PTS-STARTPTS")
        self.assertEqual(revision.compare(original, trimmed, dict(version=1, require=[rule]))["verification"], "unknown")

    def test_change_window_checks_mix_and_rejects_malformed_rules(self):
        from framx import verify
        base = self.movie("base")
        changed = self.movie("accent", audio_filter="volume=3dB:enable='between(t,2,2.7)'")
        row = dict(op="change_within", track="mix", window_s=[1.9, 2.8])
        self.assertEqual(revision.compare(base, changed, dict(version=1, require=[row]))["verification"], "pass")
        for values in ({"track": "music"}, {"track": []}, {"seconds": 1}, {"window_s": [1, 1]},
                       {"window_s": [-1, 1]}, {"window_s": [True, 3]}, {"window_s": [0, float("inf")]},
                       {"window_s": "1,2"}, {"window_s": [0, 2, 3]}, {"window_s": [0, 10**400]}):
            with self.subTest(values=values), self.assertRaises(verify.InvalidRules):
                verify.parse(dict(version=1, require=[row | values]))
        with self.assertRaises(verify.InvalidRules):
            verify.parse(dict(version=1, require=[row, row]))

    def test_duplicate_fields_and_empty_documents_fail_closed(self):
        from framx import verify
        path = self.root / "rules.yaml"
        for text in ("", "version: 1\nversion: 1", "!!python/object:os {}"):
            path.write_text(text)
            with self.assertRaises(verify.InvalidRules):
                verify.load(path)

    def test_inline_and_saved_rules_preserve_json_numbers_and_reject_nested_duplicates(self):
        from framx import verify
        rules = {"version": 1, "require": [{"op": "move_region", "frame": 0, "region": [0, 0, .3, .2], "by": [1e-7, .2]}]}
        path = self.root / "rules.json"
        path.write_text(json.dumps(rules))
        self.assertEqual(verify.load(json.dumps(rules)), rules)
        self.assertEqual(verify.load(path), rules)
        bad = '{"version":1,"preserve":[{"track":"mix","track":"music"}]}'
        path.write_text(bad)
        for source in (path, bad):
            with self.assertRaisesRegex(verify.InvalidRules, "duplicate rule field"):
                verify.load(source)
        path.write_text("{version: 1, preserve: [{track: mix}]}")
        self.assertEqual(verify.load(path)["preserve"], [{"track": "mix"}])

    def test_same_delivery_cli_and_cancellation(self):
        original = self.movie("original")
        cmd = [sys.executable, "-m", "framx", "diff", str(original), str(original), "--json"]
        result = json.loads(subprocess.check_output(cmd, stderr=subprocess.PIPE))
        self.assertEqual(result["verification"], "not_requested")
        self.assertFalse(result["changes"])
        self.assertFalse(result["review"]["after_s"])
        rules = self.root / "request.yaml"
        for fields, code in (("require: [{op: duration_under, seconds: 6}]", 3), ("preserve: [{track: narration}]", 4),
                             ("require: [{op: invent}]", 2), ("preserve: [{track: music, id: x}, {track: mix, id: x}]", 2)):
            rules.write_text("version: 1\n" + fields)
            p = subprocess.run([*cmd, "--rules", str(rules)], capture_output=True)
            self.assertEqual(p.returncode, code, p.stderr)
        cancel = threading.Event()
        cancel.set()
        with self.assertRaises(CancelledError):
            revision.compare(original, original, cancel=cancel)
