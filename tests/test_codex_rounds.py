"""The chat benchmark must measure deltas and actual edits, including regressions."""
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest

from eval.codex_rounds import actions, evidence, lineage, run, score, turns


class TestChatRounds(unittest.TestCase):
    def test_retain_source_checksums_for_sound_and_validate_legacy_size_records(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "Movies"
            root.mkdir()
            sound = root / "Tone.wav"
            sound.write_bytes(b"test")
            digest = evidence.sha(sound)
            files = run.snapshot(root, base / "out", {sound.name: digest})
            self.assertEqual(files[sound.name]["hash"], digest)
            self.assertFalse((base / "out" / sound.name).exists())
            start = sound.stat().st_ctime + 1
            self.assertTrue(evidence.source_matches(base, sound.name, {"bytes": 4}, digest, start))
            self.assertFalse(evidence.source_matches(base, sound.name, {"bytes": 4}, digest, start - 2))
            self.assertFalse(evidence.source_matches(base, sound.name, {"bytes": 5}, digest, start))
            sound.write_bytes(b"else")
            self.assertFalse(evidence.source_matches(base, sound.name, {"bytes": 4}, digest, start))

    def test_action_indicators_count_a_turn_once_and_ignore_command_output(self):
        def command(cmd):
            return {"type": "item.completed", "item": {"type": "command_execution", "command": cmd,
                    "aggregated_output": "ffprobe framx edit-video --help", "exit_code": 0}}

        help_request = command("/bin/zsh -c 'framx edit-video --help; framx --help'")
        probe = command("which ffprobe && /usr/local/bin/ffprobe -v quiet Clip.mp4")
        call = command("framx edit-video Out.mp4 --video Clip.mp4 --check full")
        mcp = {"type": "item.completed", "item": {"type": "mcp_tool_call", "server": "framx",
               "tool": "edit_video", "arguments": {"check": "full"}}}
        self.assertEqual(actions.flags([command("pwd")]), [])
        self.assertEqual(actions.flags([help_request]), ["help"])
        self.assertEqual(actions.flags([probe, probe, call, mcp]), ["cli", "ffprobe", "full", "mcp"])
        self.assertEqual(actions.flags([mcp]), ["full", "mcp"])

    def test_actual_reopen_requires_a_completed_render_of_the_requested_input(self):
        def observed(extra=None, **changes):
            data = {"status":"decoded", "resumed":{"base":"/Old.mp4", "version":"17"}, **(extra or {})}
            event = {"type":"item.completed","item":{
                "type":"mcp_tool_call","server":"framx","tool":"edit_video","status":"completed",
                "arguments":{"video":"/Old.mp4"},"result":{"structured_content":data}, **changes}}
            return actions.flags([event, event])

        self.assertEqual(observed(), ["mcp", "mcp_resumed"])
        self.assertEqual(observed({"renamed":True}), ["mcp", "mcp_renamed", "mcp_resumed"])
        for data in ({"status":"planned"}, {"resumed":None}, {"resumed":{"base":"/Else.mp4", "version":"17"}}):
            self.assertEqual(observed({**data, "renamed":True}), ["mcp"])
        self.assertNotIn("mcp_resumed", observed(status="failed"))
        self.assertNotIn("mcp_resumed", observed(tool="prepare_edit"))
        self.assertNotIn("mcp_resumed", observed(error="failed"))

    def test_guide_headers_in_returned_text_are_counted_separately_from_editing(self):
        def shell(output):
            return {"type": "item.completed", "item": {"type": "command_execution",
                    "command": "cat *.md", "aggregated_output": output, "exit_code": 0}}

        app = "---\nname: framx\ndescription: Open the editor\n---\n"
        edit = "---\nname: create-and-edit-video-with-framx\ndescription: Cut a movie\n---\n"
        self.assertEqual(actions.flags([shell(app + edit), shell(app)]), ["app_guide", "edit_guide"])
        self.assertEqual(actions.flags([shell("name: framx\n"), shell(edit)]), ["edit_guide"])

    def test_handoff_links_must_match_snapshot_names_and_requested_sidecars(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder/"path").write_text("/case")
            (folder/"2").mkdir()
            (folder/"2/summary.json").write_text('{"files":{"clip/A B.mp4":{"hash":"film"},"clip/A B.srt":{}}}')
            row = dict(turn=2, requested_files=True, movies=[{"file":"A B.mp4","sha256":"film"}])
            def linked(*messages):
                events = [{"type":"item.completed", "item":{"type":"agent_message", "text":t}} for t in messages]
                return actions.reply_links("field", row, events, folder)
            video = "[Video](<file:///case/Movies/clip/A B.mp4>)"
            captions = "[SRT](./clip/A%20B.srt)"
            self.assertTrue(linked(video+" "+captions))
            self.assertFalse(linked(video, captions))
            self.assertFalse(linked("[Other](https://example.org/clip/A%20B.mp4) "+captions))
            self.assertFalse(linked("[Old](../clip/A%20B.mp4) "+captions))
            self.assertFalse(linked(video))
            row["movies"][0]["sha256"] = "old"
            self.assertFalse(linked(video+" "+captions))

    def test_blind_briefs_and_counterbalanced_order(self):
        self.assertEqual(set(evidence.ALL_BRIEFS), set(evidence.FILES))
        self.assertFalse(evidence.BRIEFS.keys() & evidence.HOLDOUT.keys())
        self.assertFalse(evidence.ADDITIONAL.keys() & (evidence.BRIEFS.keys() | evidence.HOLDOUT.keys()))
        self.assertFalse(evidence.MIXED.keys() & (evidence.BRIEFS | evidence.HOLDOUT | evidence.ADDITIONAL).keys())
        seen = evidence.BRIEFS | evidence.HOLDOUT | evidence.ADDITIONAL | evidence.MIXED
        self.assertTrue(evidence.CASUAL.keys().isdisjoint(seen))
        for case, casual in evidence.CASUAL.items():
            self.assertEqual(evidence.FILES[case], (None, None, None))
            self.assertNotRegex(" ".join(casual["steps"]), r"(?i)\.(?:mp4|wav|mov|m4v)")
        for brief in evidence.ALL_BRIEFS.values():
            self.assertEqual(len(brief["steps"]), 3)
            self.assertNotIn("framx", " ".join(brief["steps"]).casefold())
        self.assertEqual([arm for _, arm in list(run.schedule(evidence.BRIEFS))[:4]],
                         ["alone", "framx", "framx", "alone"])
        self.assertEqual([arm for _, arm in list(run.schedule(evidence.HOLDOUT, True))[:4]],
                         ["framx", "alone", "alone", "framx"])
        for first, second in [("primary","reverse"), ("mixed","remixed"), ("additional","follow"), ("checked","recheck"),
                              ("casual","casual-recheck")]:
            with self.subTest(first=first, second=second):
                original, flipped = (list(run.schedule(*run.SCHEDULES[k])) for k in (first, second))
                self.assertEqual(flipped, [original[i ^ 1] for i in range(len(original))])
        self.assertNotIn("resume", run.command("codex"))
        self.assertEqual(run.command("codex", "abc")[-3:], ["resume", "abc", "-"])

    def test_unnamed_outputs_and_delivery_gates(self):
        names = ["Ride.mp4", "昨日.mp4", ".work/render.mp4", "work.mov", "输出/新版.MP4"]
        self.assertEqual(evidence.outputs("meetup", 2, names, {"昨日.mp4"}, {"Ride.mp4"}), [names[-1]])
        meta = dict(size=[720, 1280], seconds=7, decoded_frames=210, bytes=1_999_999, fps=30,
                    audio="aac", channels=2, motion={"frames_with_motion": 52})
        movie = dict(media=meta, bytes=meta["bytes"])
        row = dict(completed=True, prior_intact=True, sources_intact=True, requested_files=True, movies=[movie])
        self.assertTrue(score.required("lobby", 3, row))
        self.assertFalse(score.required("lobby", 2, row))
        self.assertFalse(score.required("meetup", 3, row))
        meta.update(size=[720, 720])
        self.assertTrue(score.required("meetup", 3, row))
        meta.update(seconds=8, audio=None, channels=0)
        self.assertFalse(score.required("loop", 3, row))
        meta["same_size"] = True
        self.assertTrue(score.required("loop", 3, row))
        meta["bytes"] = movie["bytes"] = 2_000_000
        self.assertFalse(score.required("loop", 3, row))

    def test_new_cases_have_delivery_gates_of_their_own(self):
        meta = dict(size=[960, 540], seconds=5, decoded_frames=150, bytes=899999, fps=30, audio="aac")
        video = dict(media=meta, bytes=meta["bytes"], srt=False)
        row = dict(completed=True, prior_intact=True, sources_intact=True, requested_files=True, movies=[video])
        self.assertTrue(score.required("trim", 3, row))
        for case, size, duration in (("duet", [1920, 540], 6), ("bed", [1280, 720], 5), ("reminder", [720, 1280], 5)):
            self.assertFalse(score.required(case, 3, row))
            example = deepcopy(row)
            sample = example["movies"][0]["media"]
            sample.update(size=size, seconds=duration, decoded_frames=duration*30)
            self.assertTrue(score.required(case, 3, example))
            sample["audio"] = None
            self.assertFalse(score.required(case, 3, example))
        meta["bytes"] = video["bytes"] = 900000
        self.assertFalse(score.required("trim", 3, row))
        self.assertFalse(score.required("survey", 2, row))
        meta.update(audio=None, size=[1080, 1350])
        self.assertTrue(score.required("travel", 3, row))
        meta.update(size=[1080, 1920], seconds=4, motion={"frames_with_motion":50})
        self.assertTrue(score.required("invite", 3, row))
        meta["peak"] = .5
        self.assertFalse(score.required("invite", 3, row))

    def test_transfer_requires_audio_and_preserves_size_and_duration(self):
        media = dict(size=[1280, 720], seconds=6, decoded_frames=180, bytes=420, fps=30, audio="aac")
        video = dict(media=media, bytes=media["bytes"], srt=False)
        row = dict(completed=True, prior_intact=True, sources_intact=True, requested_files=True, movies=[video])
        self.assertTrue(score.required("cutaway", 3, row))
        self.assertFalse(score.required("cutaway", 2, row))
        self.assertFalse(score.required("playlist", 3, row))
        self.assertFalse(score.required("playlist", 2, row))
        media.update(size=[1080, 1080], seconds=7, motion={"frames_with_motion": 100})
        self.assertTrue(score.required("radio", 2, row))
        self.assertFalse(score.required("radio", 3, row))
        self.assertTrue(score.required("playlist", 3, row))
        media["audio"] = None
        self.assertFalse(score.required("radio", 2, row))
        self.assertFalse(score.required("playlist", 3, row))

    def test_one_frame_shift_is_visible_in_cutaway_evidence(self):
        import numpy as np
        from eval.codex_rounds.measure import match_insert
        day = np.full((12, 8), 180, dtype=np.float32)
        night = np.full_like(day, 20)
        sample = np.vstack([day[:4], night[:3], day[:5]])
        spans = match_insert(sample, day, night)
        self.assertEqual([s["source"] for s in spans], ["Day", "Night", "Day"])
        self.assertEqual([s["frames"] for s in spans], [[0, 4], [4, 7], [7, 12]])

    def test_dialogue_uses_only_matching_text_boundaries_with_a_clear_sound_match(self):
        from eval.codex_rounds import dialogue
        selected = [0, 1, 4, 5, 6, 7]
        signals = [[i*4, 1] for i in range(len(dialogue.LINES))]
        cues = [[i*4 + .02, i*4 + dialogue.LENGTHS[i] - .02, dialogue.LINES[i]] for i in selected]
        media = {"lines": signals, "captions": cues}
        result = dialogue.alignment(media, 2)
        self.assertEqual((result["edits"], result["compared"], result["median_absolute_ms"]), (0, 12, 20))
        cues[:2] = [[cues[0][0], cues[1][1], cues[0][2] + cues[1][2]]]
        signals[4][1] = .3
        self.assertEqual(dialogue.alignment(media, 2)["compared"], 8)
        cues[1][2] = cues[1][2].replace("周五", "周四")
        result = dialogue.alignment(media, 2)
        self.assertEqual((result["edits"], result["compared"]), (1, 0))

    def test_parallel_tool_windows_count_once_in_wall_time(self):
        from eval.codex_rounds import audit

        self.assertEqual(audit.covered_seconds([]), 0)
        self.assertEqual(audit.covered_seconds([(10, 12), (3, 7), (4, 5), (1, 5), (12, 13)]), 9)
        with self.assertRaises(ValueError):
            audit.covered_seconds([(11, 9)])

    def test_usage_subtracts_only_a_resumed_thread(self):
        prior = {}
        def count(thread, n):
            return evidence.usage_delta({"thread_id":thread, "usage":{
                "input_tokens":100*n, "cached_input_tokens":60*n, "output_tokens":10*n,
                "reasoning_output_tokens":9*n}}, prior)
        first = count("a", 1)
        self.assertEqual(first, {"input":100, "cached":60, "uncached":40, "output":10})
        self.assertEqual(count("a", 2), first)
        self.assertEqual(count("b", 1), first)
        with self.assertRaises(ValueError):
            count("a", 1)

    def test_help_and_skill_discovery_are_not_edits(self):
        def event(**kw):
            return dict(type="item.completed", item=kw)
        events = [
            event(type="command_execution", command="cat .agents/skills/framx/SKILL.md"),
            event(type="command_execution", command="framx edit-video --help"),
            event(type="command_execution", command="framx edit_video --help"),
            event(type="mcp_tool_call", server="other", tool="edit_video"),
        ]
        early = evidence.calls(events)
        self.assertEqual(early["skill_reads"], 1)
        self.assertEqual(early["tools"], [])
        events.append(event(type="command_execution", command="framx prepare-edit a.mp4"))
        events.append(event(type="mcp_tool_call", server="framx", tool="edit_video", result={"isError":True}))
        actual = evidence.calls(events)
        self.assertEqual(actual["tools"], ["cli.prepare_edit", "mcp.edit_video"])
        self.assertEqual(actual["successful_calls"], ["cli.prepare_edit"])
        for spelling in ("edit_video", "prepare_edit", "deliver_versions"):
            invoked = evidence.calls([event(type="command_execution", command=f"framx {spelling} a.mp4")])
            self.assertEqual(invoked["successful_calls"], [f"cli.{spelling}"])
        self.assertEqual(actual["nonzero"], 1)

    def test_unchanged_sound_requires_every_size_and_ignores_an_intended_sound_change(self):
        check = lambda c, *items: turns.same_audio(c, dict(turn=3, movies=[{"media": m} for m in items]))
        same = {"same_audio": True}
        self.assertTrue(check("field", same, same))
        self.assertFalse(check("field", same, {"same_audio": False}))
        self.assertIsNone(check("field", same))
        self.assertIsNone(check("field", same, {}))
        self.assertIsNone(check("wild", same))
        self.assertTrue(check("ride", same))

    def test_note_windows_and_credit_check_are_independent_of_the_arm(self):
        from unittest.mock import patch

        import numpy as np

        from eval.codex_rounds import measure

        def motion(shift):
            frames = np.zeros((210, 90, 160), dtype=np.uint8)
            frames[15 + shift:181 + shift:15, 16:24, 30:60] = 240
            return frames.tobytes()

        credit = np.zeros((60, 18, 46), dtype=np.uint8)
        credit[:, 6:12, 10:32] = 225
        hidden = credit.copy()
        hidden[40] = 0
        with patch.object(measure, "execute", side_effect=[motion(0), motion(-4), bytes(0),
                          credit.tobytes(), hidden.tobytes()]):
            self.assertEqual(measure.note_response("a")["larger_after"], 12)
            self.assertEqual(measure.note_response("b")["larger_after"], 0)
            self.assertIn("skipped", measure.note_response("short"))
            mark = measure.source_credit("movie", "source")
        self.assertEqual(mark["median_mae"], 0)
        self.assertGreater(mark["max_mae"], 30)
        self.assertEqual(mark["worst_s"], 1.333)

    def test_nearly_silent_intro_cannot_win_a_spoken_match(self):
        from unittest.mock import patch

        import numpy as np

        from eval.codex_rounds import measure

        rng = np.random.default_rng(67)
        sample = rng.normal(0, .04, 1600).astype(np.float32)
        recording = rng.normal(0, 1e-7, 32768).astype(np.float32)
        # Reproduce the false maximum even on OpenCV builds without this roundoff.
        scores = np.zeros((1, len(recording) - len(sample) + 1), np.float32)
        scores[0, 10] = 1
        with patch.object(measure.cv2, "matchTemplate", return_value=scores):
            self.assertEqual(measure.match(sample, recording), (None, None))
            for start in (0, 12000, len(recording)-len(sample)):
                test = recording.copy()
                test[start:start+len(sample)] += .8 * sample
                self.assertEqual(measure.match(sample, test), (start / measure.RATE, 1.))

    def test_two_clocks_and_a_swapped_stereo_mix_are_measured_separately(self):
        from unittest.mock import patch

        import numpy as np

        from eval.codex_rounds import measure

        rng = np.random.default_rng(2026)
        day, night = rng.random((2, 140, 320), dtype=np.float32)
        frames = np.vstack((day[10:55], night[60:108]))
        with patch.object(measure, "insert_reference", side_effect=[frames, day, night]) as sample:
            spans = measure.source_clocks(Path("screen"), Path("inputs"), 1)
            self.assertEqual(sample.call_args_list[0].args, (Path("screen"), 19, 1))
        self.assertEqual([(s["source"], s["frames"], s["source_start"], s["within_one_frame"]) for s in spans],
                         [("Day", [0, 45], .3333, 45), ("Night", [45, 93], 2., 48)])
        source = rng.standard_normal((48000, 2), dtype=np.float32)
        for result, same in [(source[24000:], True), (source[24000:, ::-1], False)]:
            with patch.object(measure, "execute", side_effect=[source.tobytes(), result.tobytes()]):
                proof = measure.stereo_match("out", "in", 1, 1)
            self.assertEqual(min(proof["correlation"]) > .99, same)

    def test_visible_title_interval_ignores_a_permanent_logo(self):
        import numpy as np
        from eval.codex_rounds import lettering

        contrast = np.zeros((80, 8, 28), np.float32)
        contrast[:, 1:4, -6:] = 85.
        self.assertIsNone(lettering.intervals(contrast, 20, 1.5, 3.2))
        contrast[22:48, 2:6, 1:12] = 55
        contrast[63:65, 2:6, 1:12] = 44
        result = lettering.intervals(contrast, 20, 1.5, 3.2)
        self.assertEqual(result["frame_spans"], [[22, 48], [63, 65]])
        self.assertEqual(result["seconds"], [[1.1, 2.4], [3.15, 3.25]])
        pts = np.arange(81) / 20
        pts[2:] += .1
        delayed = lettering.intervals(contrast, 20, 1.5, 3.2, pts)
        self.assertEqual(delayed["seconds"], [[1.2, 2.5], [3.25, 3.35]])

    def test_title_check_uses_the_brief_and_ignores_untitled_turns(self):
        from eval.codex_rounds import lettering

        def doc(case, times):
            arm = {"turns":[{"turn":n, "movies":[{"media":{"seconds":9}, "sha256":digest}]}
                            for n, digest in enumerate(times, 1)]}
            return {"pairs":[{"case":case, "alone":arm, "framx":arm}]}
        docs = [doc("mix", ["a", "b", "b"]), doc("ride", ["c", "d", "e"])]
        self.assertEqual(lettering.targets(docs), {"b": ("mix", 2), "e": ("ride", 3)})
        with self.assertRaises(ValueError):
            lettering.targets(docs + [doc("wild", ["a", "b", "c"])])
        self.assertIsNone(lettering.window("field", 2, .4))

    def test_public_reports_replay_and_fail_on_a_changed_counter(self):
        reports = sorted((evidence.HERE / "results").glob("*.json"))
        self.assertTrue(reports)
        for path in reports:
            data = evidence.read(path)
            self.assertEqual(score.summarize(data["pairs"], confirm=data["kind"]=="suite"), data["summary"])
            rows = list(turns.records(data))
            self.assertEqual(len(rows), len(data["pairs"]) * 6)
            self.assertEqual(sum(row["started_first"] for row in rows), 3 * len(data["pairs"]))
            for arm in score.ARMS:
                self.assertEqual(sum(row["output"] for row in rows if row["arm"] == arm), data["summary"][arm]["output"])
        pair = deepcopy(data["pairs"][0])
        pair["alone"]["turns"][1]["input"] -= 1
        with self.assertRaises(ValueError):
            score.summarize([pair])

    def test_reversed_order_gate_requires_the_same_build_and_both_complete_schedules(self):
        first, second = [evidence.read(evidence.HERE/"results"/f"{tag}.json") for tag in ("round-8", "confirm")]
        check = score.reversed_orders(first, second)
        self.assertFalse(check["both_pass"])
        self.assertEqual(check["passes"], {"round-8":True,"confirm":False})
        self.assertEqual(len(check["complete_both"]), 6)
        self.assertEqual(len(check["lower_both"]["changes"]["seconds"]), 4)
        self.assertEqual(score.reversed_orders(second, first), check)
        for field, value in (("tag", first["tag"]), ("wheel", "different"), ("kind", "repeat")):
            with self.subTest(field=field), self.assertRaises(ValueError):
                score.reversed_orders(first, {**second, field:value})
        second["pairs"][1]["first"] = first["pairs"][1]["first"]
        with self.assertRaisesRegex(ValueError, "alternating"):
            score.reversed_orders(first, second)

    def test_offline_viewer_replays_every_report_and_rejects_wrong_media(self):
        from eval.codex_rounds import viewer

        docs = list(map(evidence.read, (evidence.HERE / "results").glob("*.json")))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "metrics"
            index = viewer.build(folder, docs)
            self.assertTrue(index.exists())
            self.assertFalse((folder / "media").exists())
            self.assertIn('"metricsOnly":true', (folder / "data.js").read_text())
            self.assertEqual(len((folder / "turns.csv").read_text().splitlines()), 1 + 6 * sum(
                len(d["pairs"]) for d in docs))
            with self.assertRaises(FileExistsError):
                viewer.build(folder, docs)
            _, movie = next(viewer.movies(docs))
            source = root / "source"
            films = source / movie["sha256"][:18]
            films.mkdir(parents=True)
            (films / "movie.mp4").write_bytes(b"wrong film")
            with self.assertRaisesRegex(ValueError, "Wrong movie"):
                viewer.build(root / "with-films", docs, source)
            self.assertFalse((root / "with-films").exists())

    def test_latency_rows_reconstruct_the_measured_wait(self):
        for tag, data in evidence.read(evidence.HERE / "latency.json").items():
            doc = evidence.read(evidence.HERE/"results"/(tag+".json"))
            self.assertEqual(len(data), len(doc["pairs"]))
            for pair in doc["pairs"]:
                for arm in score.ARMS:
                    counts = data[f"{pair['run']}/{pair['case']}"][arm]
                    for rec, row in zip(counts, pair[arm]["turns"], strict=True):
                        self.assertAlmostEqual(rec["tool_seconds"]+rec["other_seconds"], row["seconds"], places=3)
                        self.assertLessEqual(rec["tool_seconds"], row["tool_s"])
                        self.assertGreater(rec["usage_events"], 0)
                        for key in ("input", "uncached"):
                            self.assertLessEqual(rec["first_"+key], row[key])

    def test_a_lookup_and_a_flattened_delivery_are_not_continued_edits(self):
        stages = [
            {"turn":1, "trigger":True, "tools":["mcp.edit_video"], "movies":[{"saved":True,"sha256":"1"}]},
            {"turn":2, "trigger":True, "tools":["cli.prepare_edit"], "movies":[{"saved":False,"sha256":"2"}]},
            {"turn":3, "trigger":True, "tools":["cli.deliver_versions"], "movies":[
                {"saved":True,"sha256":"3"}, {"saved":True,"sha256":"4"}]},
        ]
        for r in stages:
            r.update(requested_files=True, delivered=True)
        data = {"pairs":[{"run":"demo","case":"film","framx":{"turns":stages}}]}
        origins = {"movies":{"demo/film/1/1":"original","demo/film/3/3":"original","demo/film/3/4":"derived"}}
        counters = turns.handoff(data, origins)
        self.assertEqual(counters["initial"]["direct_delivery"], 1)
        self.assertEqual(counters["resumed"], {"invoked":1, "export_call":0, "records":0, "direct_delivery":0})
        self.assertEqual(counters["fresh"]["records"], 1)
        self.assertEqual(counters["fresh"]["direct_delivery"], 0)
        self.assertEqual(counters["direct_all_three"], 0)

    def test_native_record_can_still_depend_on_a_flat_export(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            def source(*shots):
                return lineage.origin({"video":list(shots)}, root, {"A.mp4"}, {"First.mp4"})
            original = {"source":str(root/"A.mp4")}
            exported = {"source":str(root/"First.mp4")}
            title = {"title":["Late show"], "motion":{"style":"marquee"}}
            self.assertEqual(source(original, title), "original")
            self.assertEqual(source(title), "motion")
            self.assertEqual(source(original, exported), "derived")
            self.assertEqual(source({"source":str(root/"other"/"A.mp4")}), "other")

    def test_supplemental_lineage_describes_only_saved_records(self):
        supplemental = evidence.read(evidence.HERE / "lineage.json")
        for tag, data in supplemental.items():
            doc = evidence.read(evidence.HERE/"results"/(tag+".json"))
            keys = {f"{p['run']}/{p['case']}/{r['turn']}/{m['sha256']}" for p in doc["pairs"]
                    for r in p["framx"]["turns"] for m in r["movies"] if m["saved"]}
            self.assertEqual(set(data["movies"]), keys)
            self.assertEqual(sum(data["counts"].values()), doc["summary"]["framx"]["saved"])
            for kind, total in data["counts"].items():
                self.assertEqual(total, list(data["movies"].values()).count(kind))

    def test_median_ratio_is_distinct_from_ratio_of_totals(self):
        def arm(t):
            return dict.fromkeys(evidence.METER, t)
        change = evidence.compare([(arm(10), arm(7)), (arm(10), arm(8)), (arm(1000), arm(1100))])
        self.assertEqual(change["seconds"]["median_pct"], 20)
        self.assertEqual(change["input"]["wins"], 2)
