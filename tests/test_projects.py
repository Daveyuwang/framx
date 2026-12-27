"""The backup is the only thing that crosses into an empty library."""
from concurrent.futures import CancelledError
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
from unittest.mock import patch

from PIL import Image

from framx import drafts, edit, headless, project_format, projects, render, review, storage
from tests.helpers import IsolatedTestCase, SessionTestCase, ass, make_index, make_music, make_video, sample_words


def cli(*args, ok=True):
    result = subprocess.run([sys.executable, "-m", "framx", *args, "--json"], text=True, capture_output=True, timeout=90)
    if (result.returncode == 0) != ok:
        raise AssertionError(f"{result.stdout} {result.stderr}")
    return json.loads(result.stdout)


class TestProjects(IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.src = make_video(self.media_dir / "原片.mp4", size="320x180").resolve()
        self.out = (self.root / "First edit.mp4").resolve()
        self.bundle = self.root / "Backup"
        self.target = self.root / "Restored"
        self.request = {"video": [{"source": str(self.src), "out": 1}],
                        "overlays": [{"text": "New day", "start": 0, "end": .8, "position": "top"}]}

    def fresh(self):
        os.environ.update(FRAMX_DATA=str(self.root / "New data"), FRAMX_CACHE=str(self.root / "New cache"))
        self.cache_dir.rename(self.root / "Disconnected")
        self.media_dir.rename(self.root / "Off drive")
        self.out.unlink()

    def test_a_subtitle_rewritten_by_hand_survives_restore_and_another_cut(self):
        make_index(self.src, sample_words())
        lines = [{"start": 0, "end": 1.3, "text": "Hello world."}, {"start": 1.5, "end": 3, "text": "Build fast."}]
        render.render_timeline({"video": [{"source": str(self.src), "out": 3}], "subtitles": lines}, self.out)
        state = review.state(str(self.out))
        lines[0]["text"] = "Hello, dear world."
        body = {"clips": [{"i": 0}], "settings": state["settings"], "subtitles": lines}
        review.save(str(self.out), {**body, "version": state["version"]}, threading.Lock())
        self.assertEqual(review.record(self.out)["typed_subtitles"], [0])
        render.render_timeline(review.record(self.out)["request"], self.out)
        projects.backup(self.out, self.bundle)
        self.fresh()
        projects.restore(self.bundle, self.target)
        restored = self.target / self.out.name
        rec = review.record(restored)
        self.assertEqual(rec["history"][-1]["typed_subtitles"], [0])
        new = self.root / "Short.mp4"
        headless.edit_video(new, video=restored, remove=[[.64, 2.04]], check="media")
        self.assertEqual([line["text"] for line in review.record(new)["request"]["subtitles"]], ["Hello, dear world.", "fast."])

    def test_transfer_across_processes_carries_only_the_project_and_its_transcript(self):
        idx = make_index(self.src, sample_words())
        idx.fix(0, "Howdy")
        storage.write_json(idx.dir / "meta.json", {**idx.meta, "names": ["No share"], "glossary": ["No share"],
            "private": "No share", "cloud": {"used": True, "host": "No share", "error": "No share"}})
        (idx.dir / "private.json").write_text("No share")
        (idx.dir / "vectors.npy").write_bytes(b"No share")
        (self.media_dir / "Unused.txt").write_text("No share")
        (self.data_dir / "notes.txt").write_text("No share")
        music = make_music(self.media_dir / "Bed.wav")
        logo = self.media_dir / "Logo.png"
        Image.new("RGB", (56, 36), "orange").save(logo)
        self.request["video"][0]["out"] = 3
        self.request["overlays"].append({"image": str(logo), "box": [.05, .05, .25, .2], "start": 0, "end": 2})
        self.request.update(captions=True, audio=[{"source": str(music), "role": "music", "gain": -15, "fade_out": .6}])
        render.render_timeline(self.request, self.out)
        before = self.out.read_bytes(), storage.record_path(self.out).read_bytes()
        plan = cli("backup", self.out, self.bundle, "--dry-run")
        self.assertFalse(self.bundle.exists())
        result = cli("backup", self.out, self.bundle)
        self.assertEqual(result, {**plan, "dry_run": False})
        self.assertEqual(result["transcripts"], 1)
        self.assertEqual(len(result["media"]), 3)
        self.assertEqual((self.out.read_bytes(), storage.record_path(self.out).read_bytes()), before)
        self.assertEqual({p.name for p in self.bundle.rglob("*") if p.is_file()},
                         {"framx.json", self.out.name, music.name, self.src.name, logo.name})
        raw = Path(result["manifest"]).read_text()
        self.assertNotIn("No share", raw)
        self.assertNotIn(str(self.root.resolve()), raw)
        self.fresh()
        bundle = self.bundle.rename(self.root / "New disk")
        preview = cli("restore", bundle, self.target, "--dry-run")
        self.assertFalse(self.target.exists() or storage.cache_dir().exists())
        done = cli("restore", bundle, self.target)
        self.assertEqual(done, {**preview, "dry_run": False})
        bundle.rename(self.root / "Offline")
        restored = Path(done["movie"])
        self.assertEqual(restored.read_bytes(), before[0])
        rec = review.record(restored)
        for path in rec["source_files"]:
            self.assertTrue(Path(path).is_relative_to(self.target.resolve()))
        self.assertEqual(edit.Index(rec["source"]).words[0]["w"], "Howdy")
        self.assertEqual(edit.Index(rec["source"]).source, rec["source"])
        self.assertEqual(edit.Index(rec["source"]).meta["cloud"], {"used": True, "restored": True})
        self.assertIn("Howdy", str(rec["cues"]))
        self.assertEqual(cli("prepare-edit", restored, "--mode", "timeline")["editable"]["text_fields"], 1)
        revised = self.root / "Changed.mp4"
        result = cli("edit-video", revised, "--video", restored, "--replace-text", "day", "title",
                     "--sidecars", "none", "--check", "media")
        self.assertTrue(result["same_audio_packets"])
        self.assertIn("Howdy", str(review.record(revised)["cues"]))
        self.assertEqual(restored.read_bytes(), before[0])
        self.assertEqual(review.record(restored.rename(self.root / "Moved.mp4"))["source"], rec["source"])

    def test_reference_backup_matches_by_content_in_a_chosen_tree_only(self):
        render.render_timeline(self.request, self.out)
        source = self.src.read_bytes()
        self.src.unlink()
        result = projects.backup(self.out, self.bundle, no_media=True)
        self.assertFalse((self.bundle / "media").exists())
        self.assertFalse(result["include_media"])
        with self.assertRaisesRegex(ValueError, "--media"):
            projects.restore(self.bundle, self.target)
        (self.bundle / "Extras").mkdir()
        (self.bundle / "Extras" / self.src.name).write_bytes(source)
        with self.assertRaisesRegex(ValueError, "outside the backup"):
            projects.restore(self.bundle, self.target, media=self.bundle / "Extras")
        with self.assertRaisesRegex(ValueError, "No byte-for-byte match"):
            projects.restore(self.bundle, self.target, media=self.root)
        chosen = self.root / "Sources"
        sub = chosen / "One"
        sub.mkdir(parents=True)
        (chosen / self.src.name).write_bytes(source[:-1] + bytes([source[-1] ^ 1]))
        copy = self.root / "Outside.mp4"
        copy.write_bytes(source)
        (chosen / "Link.mp4").symlink_to(copy)
        with self.assertRaisesRegex(ValueError, "No byte-for-byte match"):
            projects.restore(self.bundle, self.target, media=chosen)
        match = sub / "New name.mp4"
        match.write_bytes(source)
        (chosen / "Two.mp4").write_bytes(source)
        with self.assertRaisesRegex(ValueError, "More than one match"):
            projects.restore(self.bundle, self.target, media=chosen)
        self.assertFalse(self.target.exists())
        plan = cli("restore", self.bundle, self.target, "--media", sub, "--dry-run")
        self.assertEqual(list(plan["relinked"].values()), [str(match.resolve())])
        movie = Path(cli("restore", self.bundle, self.target, "--media", sub)["movie"])
        self.assertFalse((self.target / "media").exists())
        self.assertEqual(review.record(movie)["source"], str(match.resolve()))
        headless.revision_guard(movie, review.record(movie))()
        self.assertEqual(match.read_bytes(), source)

    def test_preserves_lut_caption_file_pins_and_subtitles_bound_to_an_image(self):
        table, captions = self.media_dir / "Look.cube", self.media_dir / "Text.ass"
        table.write_text("LUT_1D_SIZE 2\n0 0 0\n1 1 1\n")
        captions.write_text(ass(320, 180, ["Dialogue: 0,0:00:00.10,0:00:00.60,Caption,,0,0,0,,Hello."]))
        still = self.media_dir / "Still.png"
        Image.new("RGB", (320, 180), "green").save(still)
        tone = make_music(self.media_dir / "Tone.wav")
        spec = {"size": "320x180", "caption_file": str(captions),
                "video": [{"source": str(self.src), "out": 1, "look": {"lut": str(table)}, "background": str(still)},
                          {"image": str(still), "duration": 1}],
                "audio": [{"source": str(tone), "pin": {"source": str(self.src), "at": .2}}],
                "subtitle_tracks": [{"language": "en", "lines": [[1.1, 1.6, "Still"]]}]}
        render.render_timeline(spec, self.out)
        projects.backup(self.out, self.bundle)
        self.fresh()
        movie = Path(projects.restore(self.bundle, self.target)["movie"])
        rec = review.record(movie)
        self.assertEqual(len(rec["source_files"]), 5)
        self.assertEqual(rec["request"]["audio"][0]["pin"]["source"], rec["source"])
        self.assertNotIn(str(self.media_dir.resolve()), json.dumps(rec, ensure_ascii=False))
        headless.revision_guard(movie, rec)()
        render.render_timeline(rec["request"], self.root / "Again.mp4")

    def test_reframed_shots_and_picture_layers_restore_only_their_generated_crop(self):
        self.request["video"][0].update(region=[.08, 0, .56, 1], fit="blur")
        self.request["overlays"].append({"source": str(self.src), "start": 0, "end": .8, "mute": True,
                                         "box": [.2, .1, .5, .5], "region": [.1, .1, .8, .8]})
        render.render_timeline(self.request, self.out)
        projects.backup(self.out, self.bundle)
        self.fresh()
        original = (self.bundle / "framx.json").read_bytes()
        for track, index in (("video", 0), ("overlays", 1)):
            for suffix in (",drawtext=textfile=/outside", "1"):
                project = project_format.decode(original)
                layer = project["movies"][self.out.name]["edit"]["timeline"][track][index]
                layer["filters"] += suffix
                with self.assertRaisesRegex(ValueError, "crop|custom filters"):
                    project_format.encode(project)
        projects.restore(self.bundle, self.target)
        rec = review.record(self.target / self.out.name)
        for track, index in (("video", 0), ("overlays", 1)):
            self.assertEqual(rec["request"][track][index]["region"], self.request[track][index]["region"])
            self.assertTrue(rec["timeline"][track][index]["filters"].startswith("crop=iw*"))
        render.render_timeline(rec["request"], self.root / "Reframed.mp4")

    def test_preflight_rejects_links_outside_paths_broken_and_unrelated_entries(self):
        render.render_timeline(self.request, self.out)
        projects.backup(self.out, self.bundle)
        self.fresh()
        manifest = self.bundle / "framx.json"
        original = manifest.read_bytes()
        for change in (
            lambda data: data["selected"].append("../outside.mp4"),
            lambda data: data.update(version=200),
            lambda data: data["movies"][self.out.name]["edit"]["request"]["video"][0].update(source="/outside.mov"),
            lambda data: data["movies"][self.out.name]["edit"]["timeline"]["video"][0].update(source="../outside.mov"),
            lambda data: data["movies"][self.out.name]["edit"]["timeline"].update(frames=5),
            lambda data: data["movies"][self.out.name]["edit"]["request"].update(caption_words="/outside.words.json"),
            lambda data: data["movies"][self.out.name]["edit"]["request"].update(subtitles="../outside.srt"),
            lambda data: data["movies"][self.out.name]["edit"].update(typed_subtitles=[0]),
            lambda data: data["movies"][self.out.name]["edit"].update(first_version="/outside.mp4"),
            lambda data: data["movies"][self.out.name]["edit"]["request"].update(filters="movie=outside"),
            lambda data: data["movies"][self.out.name]["edit"].update(history=[{}]),
            lambda data: data["movies"][self.out.name]["edit"].pop("settings"),
            lambda data: data["media"].update({"media/2/more.wav": {"bytes": 15, "sha256": "a" * 64}}),
            lambda data: data["media"].update({"media/2/../../file": {}}),
        ):
            data = json.loads(original)["project"]
            change(data)
            manifest.write_text(json.dumps({"project": data, "sha256": project_format._checksum(data)}))
            with self.subTest(change=change), self.assertRaises(ValueError):
                projects.restore(self.bundle, self.target)
        manifest.write_bytes(original.replace(b"New day", b"Old day"))
        with self.assertRaisesRegex(ValueError, "checksum"):
            projects.restore(self.bundle, self.target)
        manifest.write_bytes(original)
        source = next((self.bundle / "media").rglob("*.mp4"))
        elsewhere = source.parent.rename(self.root / "Outside")
        source.parent.symlink_to(elsewhere)
        with self.assertRaisesRegex(ValueError, "link"):
            projects.restore(self.bundle, self.target)
        source.parent.unlink()
        elsewhere.rename(source.parent)
        source.unlink()
        (self.bundle / self.out.name).write_bytes(b"wrong movie")
        error = cli("restore", self.bundle, self.target, ok=False)
        self.assertIn("Missing file", error["error"])
        self.assertIn("SHA-256", error["error"])
        self.assertFalse(self.target.exists() or storage.cache_dir().exists())

    def test_preserves_existing_files_records_and_drafts(self):
        render.render_timeline(self.request, self.out)
        rec = review.record(self.out)
        drafts.keep(rec, drafts.timeline_id(rec), {"changed": True})
        with self.assertRaisesRegex(ValueError, "unsaved draft"):
            projects.backup(self.out, self.bundle)
        self.assertFalse(self.bundle.exists())
        drafts.keep(rec, drafts.timeline_id(rec), None)
        projects.backup(self.out, self.bundle)
        with self.assertRaisesRegex(ValueError, "already exists"):
            projects.backup(self.out, self.bundle)
        self.target.mkdir()
        with self.assertRaisesRegex(ValueError, "already exists"):
            projects.restore(self.bundle, self.target)
        self.target.rmdir()
        occupied = storage.record_path(self.target / self.out.name)
        occupied.write_bytes(b"another edit")
        with self.assertRaisesRegex(ValueError, "already belongs"):
            projects.restore(self.bundle, self.target)
        self.assertEqual(occupied.read_bytes(), b"another edit")
        self.assertFalse(self.target.exists())
        occupied.unlink()
        self.target.symlink_to(self.root / "absent")
        with self.assertRaisesRegex(ValueError, "already exists"):
            projects.restore(self.bundle, self.target)
        self.assertTrue(self.target.is_symlink())
        with self.assertRaisesRegex(ValueError, "outside the backup"):
            projects.restore(self.bundle, self.bundle / "test")
        self.assertEqual(review.record(self.out), rec)

    def test_failed_copy_or_record_publish_rolls_back_the_project_and_indexes(self):
        make_index(self.src, sample_words())
        headless.edit_video(self.out, timeline=self.request, sidecars="none")
        tall = self.root / "Tall.mp4"
        headless.edit_video(tall, video=self.out, size="180x320", sidecars="none")
        stop = threading.Event()
        new_dir = projects._new_dir

        def interrupt(path, undo):
            new_dir(path, undo)
            stop.set()

        with patch.object(projects, "_new_dir", side_effect=interrupt), self.assertRaises(CancelledError):
            projects.backup(tall, self.bundle, cancel=stop)
        self.assertFalse(self.bundle.exists())
        projects.backup(tall, self.bundle)
        self.fresh()
        link = storage.link

        def fail_second(file, path):
            if path != storage.record_path(self.target / tall.name):
                raise OSError("disk full")
            link(file, path)

        with patch.object(storage, "link", side_effect=fail_second), self.assertRaisesRegex(OSError, "disk full"):
            projects.restore(self.bundle, self.target)
        self.assertFalse(self.target.exists())
        self.assertFalse(list((storage.cache_dir() / "renders").glob("*.json")))
        self.assertFalse(list((storage.cache_dir() / "index").glob("*")))
        self.assertFalse((storage.cache_dir() / "movies").exists())
        self.assertEqual(projects.restore(self.bundle, self.target)["earlier"], 1)

    def test_restore_in_same_library_leaves_the_renamed_movie_lookup_alone(self):
        render.render_timeline(self.request, self.out)
        record = storage.record_path(self.out)
        originals = {f: f.read_bytes() for f in [self.src, self.out, record, *render._movies().glob("*.json")]}
        projects.backup(self.out, self.bundle)
        recovered = Path(projects.restore(self.bundle, self.target)["movie"])
        self.assertEqual({f: f.read_bytes() for f in originals}, originals)
        self.assertNotEqual(review.record(recovered)["source"], str(self.src))
        self.assertEqual(review.record(self.out.rename(self.root / "Renamed.mp4"))["source"], str(self.src))

    def test_a_draft_or_changed_manifest_during_copy_rolls_back_before_publication(self):
        render.render_timeline(self.request, self.out)
        rec = review.record(self.out)
        copy = projects._copy

        def change_during_backup(*args):
            copy(*args)
            drafts.keep(rec, drafts.timeline_id(rec), {"note": "Continue this edit"})

        with patch.object(projects, "_copy", side_effect=change_during_backup), self.assertRaisesRegex(ValueError, "draft"):
            projects.backup(self.out, self.bundle)
        self.assertFalse(self.bundle.exists())
        self.assertEqual(drafts.of(rec)["changes"]["note"], "Continue this edit")
        drafts.keep(rec, drafts.timeline_id(rec), None)
        projects.backup(self.out, self.bundle)
        self.fresh()

        def change_during_restore(*args):
            copy(*args)
            with (self.bundle / "framx.json").open("ab") as f:
                f.write(b"\n")

        with patch.object(projects, "_copy", side_effect=change_during_restore), self.assertRaisesRegex(ValueError, "changed"):
            projects.restore(self.bundle, self.target)
        self.assertFalse(self.target.exists() or storage.cache_dir().exists())

    def test_equal_basenames_keep_two_tracks_and_a_path_in_a_title_says_what_it_said(self):
        other = make_video(self.root / self.src.name, size="320x180", tone_hz=460)
        literal = str(self.src)
        self.request["audio"] = [{"source": str(other), "role": "voice", "end": .7}]
        self.request["overlays"][0]["text"] = literal
        render.render_timeline(self.request, self.out)
        projects.backup(self.out, self.bundle)
        movie = Path(projects.restore(self.bundle, self.target)["movie"])
        rec = review.record(movie)
        sources = rec["request"]["video"][0]["source"], rec["request"]["audio"][0]["source"]
        self.assertNotEqual(*sources)
        self.assertEqual(rec["request"]["overlays"][0]["text"], literal)
        for copy, original in zip(sources, (self.src, other), strict=True):
            self.assertEqual(Path(copy).name, self.src.name)
            self.assertEqual(Path(copy).read_bytes(), original.read_bytes())

    def test_title_only_movie_needs_no_media_directory(self):
        render.render_timeline({"size": "320x180", "video": [{"title": ["No files"], "duration": 1}]}, self.out)
        made = projects.backup(self.out, self.bundle, no_media=True)
        self.assertEqual(made["media"], [])
        self.fresh()
        movie = projects.restore(self.bundle, self.target)["movie"]
        self.assertEqual(review.record(movie)["request"]["video"][0]["title"], ["No files"])

    def test_a_copied_revision_keeps_the_comparison_without_its_original_paths(self):
        background = self.media_dir / "Sky.png"
        Image.new("RGB", (64, 72), "blue").save(background)
        start = headless.edit_video(self.out, timeline=self.request, sidecars="none")
        self.request["video"][0].update(background=str(background), fit="pad")
        changed = self.root / "Changed.mp4"
        headless.edit_video(changed, base=self.out, version=start["version"], timeline=self.request, sidecars="none")
        copied = self.root / "My copy.mp4"
        shutil.copyfile(changed, copied)
        os.utime(copied, (1111111111, 1111111111))
        projects.backup(copied, self.bundle)
        self.assertNotIn(str(self.root.resolve()), (self.bundle / "framx.json").read_text())
        self.fresh()
        opened = cli("prepare-edit", projects.restore(self.bundle, self.target)["movie"], "--mode", "timeline")
        self.assertTrue(opened["revision"]["available"])
        self.assertTrue(any("Sky.png" in str(row) for row in opened["revision"]["edits"]))

    def test_unavailable_base_and_replaced_version_are_never_silently_substituted(self):
        headless.edit_video(self.out, timeline=self.request, sidecars="none")
        tall = self.root / "Tall.mp4"
        headless.edit_video(tall, video=self.out, size="180x320", sidecars="none")
        self.out.rename(self.root / "Elsewhere.mp4")
        with self.assertRaisesRegex(LookupError, "no such file"):
            projects.backup(tall, self.bundle)
        headless.edit_video(self.out, video=self.src, cuts=[[.25, .75]], sidecars="none")
        with self.assertRaisesRegex(ValueError, "earlier version"):
            projects.backup(tall, self.bundle)
        self.assertFalse(self.bundle.exists())

    def test_links_sequences_and_external_filters_are_refused_before_copying(self):
        render.render_timeline(self.request, self.out)
        rec = review.record(self.out)
        for field, value in (("link", {"id": "face"}), ("sequence", {"pattern": "/outside/%03d.png"}),
                             ("filters", "drawtext=textfile=/outside")):
            with self.subTest(field=field):
                layer = {**rec["timeline"]["video"][0], field: value}
                storage.write_json(storage.record_path(self.out), {**rec, "timeline": {**rec["timeline"], "video": [layer]}})
                with self.assertRaisesRegex(ValueError, "linked shots|numbered sequences|custom filters"):
                    projects.backup(self.out, self.bundle)
                self.assertFalse(self.bundle.exists())

    def test_a_conflicting_transcript_on_an_external_copy_survives(self):
        make_index(self.src, sample_words()).fix(0, "Hi")
        render.render_timeline(self.request, self.out)
        projects.backup(self.out, self.bundle, no_media=True)
        folder = self.root / "Recordings"
        folder.mkdir()
        recording = Path(shutil.copyfile(self.src, folder / "Other.mp4"))
        make_index(recording, sample_words()).fix(0, "Hello there")
        with self.assertRaisesRegex(ValueError, "different transcript"):
            projects.restore(self.bundle, self.target, media=folder)
        self.assertFalse(self.target.exists())
        self.assertEqual(edit.Index(recording).words[0]["w"], "Hello there")

    def test_stale_and_unverifiable_sources_stop_before_copying(self):
        render.render_timeline(self.request, self.out)
        saved = storage.record_path(self.out)
        rec = review.record(self.out)
        storage.write_json(saved, {k: v for k, v in rec.items() if k != "source_files"})
        with self.assertRaisesRegex(ValueError, "remember"):
            projects.backup(self.out, self.bundle)
        cli("relink", self.out, "--remember")
        self.assertEqual(projects.backup(self.out, self.bundle, dry_run=True)["media"], ["media/1/原片.mp4"])
        self.src.write_bytes(b"wrong")
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            projects.backup(self.out, self.bundle)
        self.assertFalse(self.bundle.exists())


class TestHandoff(SessionTestCase):
    def test_chat_can_restore_and_resume_without_the_old_library(self):
        src = make_video(self.media_dir / "Talk.mp4", size="320x180")
        movie = self.edit("Trip.mp4", video=str(src), cuts=[[0, 1]], add_text={"text": "Port"}, check="media")[0]["output"]
        backup = self.root / "Backups"
        body = {"movie": movie, "directory": str(backup)}
        plan, _ = self.agent("backup", dry_run=True, **body)
        self.assertFalse(backup.exists())
        result, _ = self.agent("backup", **body)
        self.assertEqual(plan, {**result, "dry_run": True})
        os.environ.update(FRAMX_DATA=str(self.root / "New data"), FRAMX_CACHE=str(self.root / "New cache"))
        src.unlink()
        restored, _ = self.agent("restore", backup=str(backup), directory=str(self.root / "Library"))
        opened = self.agent("prepare_edit", video=restored["movie"], pictures=False)[0]
        self.assertEqual(opened["mode"], "timeline")
        self.assertEqual(self.page(restored["movie"])["overlays"][0]["text"], "Port")
        self.assertEqual(opened["timeline"]["video"][0]["source"], self.page(restored["movie"])["clips"][0]["source"])

    def test_studio_save_reword_resize_transfer_and_sync(self):
        src = str(make_video(self.media_dir / "Ferry.mp4", size="320x180"))
        title = {"text": "Port walk", "start": .1, "end": .8, "position": "top"}
        plan = {"size": "320x180", "video": [{"source": src, "in": i, "out": i + 1} for i in range(3)],
                "overlays": [title]}
        start = self.edit("First.mp4", timeline=plan, check="media", sidecars="none")[0]["output"]
        self.studio(start, clips=[{"i": 0}, {"i": 2}], overlays=[{**title, "i": 0, "position": [.49, .74]}])
        by_hand = cli("prepare-edit", start, "--mode", "timeline")["hand_edits"]
        self.assertTrue(any(row.get("action") == "removed" for row in by_hand["edits"]))
        wide, tall = self.root / "Wide.mp4", self.root / "Phone.mp4"
        flags = "--check", "media", "--sidecars", "none"

        def check(movie, word, position):
            opened = cli("prepare-edit", movie, "--mode", "timeline")
            request = opened["timeline"]
            self.assertEqual([(c["in"], c["out"]) for c in request["video"]], [(0, 1), (2, 3)])
            self.assertEqual(request["overlays"][0]["position"], position)
            self.assertEqual(request["overlays"][0]["text"], word)
            self.assertEqual(opened["earlier_studio_edits"]["edits"], by_hand["edits"])
            return opened

        revised = cli("edit-video", wide, "--video", start, "--replace-text", "Port", "River", *flags)
        self.assertTrue(revised["same_audio_packets"])
        check(wide, "River walk", [.49, .74])
        cli("edit-video", tall, "--video", wide, "--size", "180x320", "--fit", "pad", "--layout",
            json.dumps({"overlays": {"0": {"position": [.54, .61]}}}), *flags)
        check(tall, "River walk", [.54, .61])
        bundle = self.root / "Travel"
        made = cli("backup", wide, bundle, "--also", tall)
        self.assertEqual((len(made["media"]), made["saves"], made["earlier"]), (1, 1, 1))
        before = [x.read_bytes() for x in (wide, tall)]
        os.environ.update(FRAMX_DATA=str(self.root / "New data"), FRAMX_CACHE=str(self.root / "New cache"))
        self.media_dir.rename(self.root / "Unplugged")
        self.cache_dir.rename(self.root / "Old library")
        for path in (Path(start), wide, tall):
            path.unlink()
        restored = cli("restore", bundle, self.root / "Another Mac")
        bundle.rename(self.root / "Offline")
        wide, tall = map(Path, restored["movies"])
        opened = check(wide, "River walk", [.49, .74])
        check(tall, "River walk", [.54, .61])
        self.assertTrue(Path(opened["earlier_studio_edits"]["video"]).is_relative_to(wide.parent))
        self.assertEqual(self.page(tall)["overlays"][0]["position"], [.54, .61])
        spec = {"old": "River", "new": "Lake", "versions": {"180x320": str(tall)}}
        target = self.root / "Ready"

        def sync(ok):
            return cli("deliver-versions", wide, target, "--size", "320x180", "--size", "180x320",
                       "--sync-text", json.dumps(spec), *flags, ok=ok)

        changed = self.root / "Different.mp4"
        cli("edit-video", changed, "--video", tall, "--replace-text", "walk", "trip", *flags)
        spec["versions"]["180x320"] = str(changed)
        self.assertIn("different wording", sync(False)["error"])
        self.assertFalse(target.exists())
        spec["versions"]["180x320"] = str(tall)
        draft = {"start": drafts.timeline_id(review.record(tall)), "changes": {"overlays": [{"i": 0, "set": {"text": "Keep"}}]}}
        self.page(tall, "/draft", draft)
        self.assertIn("unsaved", sync(False)["error"])
        self.assertFalse(target.exists())
        self.assertEqual(drafts.of(review.record(tall))["changes"], draft["changes"])
        self.page(tall, "/draft", {**draft, "changes": None})
        # Even a draft that Studio offers to carry forward from the earlier cut must not be skipped.
        first = Path(opened["earlier_studio_edits"]["video"])
        earlier = {**draft, "start": self.page(first)["timeline_id"]}
        self.page(first, "/draft", earlier)
        self.assertIn(f"{first.name} has unsaved", sync(False)["error"])
        self.assertFalse(target.exists())
        self.page(first, "/draft", {**earlier, "changes": None})
        final = sync(True)["versions"]
        for row, base, position in zip(final, (wide, tall), ([.49, .74], [.54, .61]), strict=True):
            self.assertTrue(row["same_audio_packets"])
            check(row["output"], "Lake walk", position)
            original = review.record(base)["request"]
            self.assertEqual(review.record(row["output"])["request"],
                             {**original, "size": "%dx%d" % tuple(row["size"]),
                              "overlays": [{**original["overlays"][0], "text": "Lake walk"}]})
            old = review.record(base)["timeline"]
            self.assertEqual(review.record(row["output"])["timeline"],
                             {**old, "overlays": [{**old["overlays"][0], "text": "Lake walk"}]})
        self.assertEqual([x.read_bytes() for x in (wide, tall)], before)
