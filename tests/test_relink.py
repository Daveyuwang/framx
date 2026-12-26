"""A folder move must not change an edit's picture, captions, transcript or older unrelated versions."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
from unittest.mock import patch

from PIL import Image

from framx import drafts, edit, headless, media, relink, render, review, storage
from tests.helpers import IsolatedTestCase, SessionTestCase, ass, make_index, make_music, make_video, sample_words


def cli(*args, ok=True):
    result = subprocess.run([sys.executable, "-m", "framx", "relink", *args, "--json"], text=True, capture_output=True)
    if (result.returncode == 0) != ok:
        raise AssertionError(f"{result.stdout} {result.stderr}")
    return json.loads(result.stdout)


class TestMovedProject(SessionTestCase):
    def test_reopen_and_keep_editing_in_studio_and_a_fresh_agent_session(self):
        src = make_video(self.media_dir / "Talk.mp4", size="320x180")
        idx = make_index(src, sample_words())
        idx.fix(0, "Howdy")
        music = make_music(self.media_dir / "Sound.wav")
        logo = self.media_dir / "Logo.png"
        Image.new("RGB", (96, 48), "purple").save(logo)
        edit_request = {"size": "320x180", "captions": True, "video": [{"source": str(src), "out": 3}],
                        "audio": [{"source": str(music), "role": "music", "gain": -15}],
                        "overlays": [{"image": str(logo), "box": [.05, .05, .25, .2], "start": 0, "end": 2},
                                     {"text": "Day one", "start": 0, "end": 1, "position": "top-center"}]}
        out = Path(self.edit("Talk cut.mp4", timeline=edit_request, check="media")[0]["output"])
        saved = storage.record_path(out)
        before = saved.read_bytes(), out.read_bytes(), out.stat().st_mtime_ns
        moved = self.root / "New drive" / "Recordings"
        moved.mkdir(parents=True)
        target = moved / "Renamed.mp4"
        for old, new in [(src, target), (logo, moved / logo.name), (music, moved / music.name)]:
            shutil.copyfile(old, new)
            old.unlink()
            self.assertGreater(new.stat().st_mtime_ns, before[2])
        with self.assertRaisesRegex(ValueError, "framx relink"):
            headless.edit_video(self.root / "No.mp4", video=out, replace_text=["Day one", "Day two"])
        preview = cli(out, moved.parent, "--dry-run")
        self.assertEqual(len(preview["relinked"]), 3)
        self.assertEqual(preview["relinked"][str(src.resolve())], str(target.resolve()))
        self.assertEqual(before[0], saved.read_bytes())
        self.assertFalse(edit.index_dir(target).exists())
        self.assertEqual(cli(out, moved.parent)["relinked"], preview["relinked"])
        self.assertEqual((out.read_bytes(), out.stat().st_mtime_ns), before[1:])
        self.assertEqual(edit.Index(target).source, str(target.resolve()))
        self.assertEqual(edit.Index(target).words[0]["w"], "Howdy")
        self.assertEqual(json.loads((idx.dir / "meta.json").read_text())["source"], str(src.resolve()))
        self.app.clip_url(out)
        state = self.page(out)
        self.assertEqual(state["clips"][0]["source"], str(target.resolve()))
        self.assertEqual(state["audio"][0]["source"], str((moved / music.name).resolve()))
        self.assertEqual(state["clips"][0]["words"][0]["w"], "Howdy")
        self.assertEqual(self.agent("prepare_edit", video=str(out), pictures=False)[0]["mode"], "timeline")
        with patch.object(relink, "_hash", wraps=relink._hash) as read:
            result, _ = self.edit("New cut.mp4", video=str(out), replace_text=["Day one", "Day two"], check="media")
            revised = Path(result["output"])
            self.assertEqual(read.call_count, 0)
        rec = review.record(revised)
        self.assertEqual(rec["request"]["overlays"][0]["image"], str((moved / logo.name).resolve()))
        self.assertEqual(rec["request"]["overlays"][1]["text"], "Day two")
        self.assertIn("Howdy", str(rec["cues"]))
        self.assertEqual(rec["source"], str(target.resolve()))
        self.assertEqual(cli(out, moved.parent)["relinked"], {})
        self.studio(out, note="Keep the new location")
        self.assertEqual(self.page(out)["clips"][0]["source"], str(target.resolve()))


class TestRelink(IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.src = make_video(self.media_dir / "Take.mp4", size="320x180").resolve()
        self.out = (self.root / "Cut.mp4").resolve()
        self.request = {"video": [{"source": str(self.src), "in": 0, "out": .7}],
                        "overlays": [{"text": "Initial", "start": 0, "end": .6}]}
        self.saved = render.record_path(self.out)
        self.folder = self.root / "New"
        self.folder.mkdir()
        self.dest = (self.folder / self.src.name).resolve()

    def test_exact_bytes_and_unique_match_only(self):
        render.render_timeline(self.request, self.out)
        original = self.saved.read_bytes()
        data, stamp = self.src.read_bytes(), self.src.stat()
        self.src.rename(self.dest)
        self.dest.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
        os.utime(self.dest, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        self.assertIn("No byte-for-byte match", cli(self.out, self.folder, ok=False)["error"])
        self.assertEqual(self.saved.read_bytes(), original)
        elsewhere = self.root / "elsewhere.mp4"
        elsewhere.write_bytes(data)
        (self.folder / "alias.mp4").symlink_to(elsewhere)
        with self.assertRaisesRegex(ValueError, "No byte-for-byte match"):
            relink.relink(self.out, self.folder)
        one, two = self.folder / "1.mp4", self.folder / "2.mp4"
        one.write_bytes(data)
        two.write_bytes(data)
        with self.assertRaisesRegex(ValueError, "More than one match"):
            relink.relink(self.out, self.folder)
        self.assertEqual(self.saved.read_bytes(), original)
        two.unlink()
        relink.relink(self.out, self.folder)
        self.assertEqual(review.record(self.out)["source"], str(one.resolve()))

    def test_move_the_movie_itself_with_a_graded_clip_audio_pin_background_and_caption_file(self):
        table, captions = self.media_dir / "Look.cube", self.media_dir / "Text.ass"
        table.write_text("LUT_1D_SIZE 2\n0 0 0\n1 1 1\n")
        captions.write_text(ass(320, 180, ["Dialogue: 0,0:00:00.10,0:00:00.60,Caption,,0,0,0,,Hello."]))
        still = self.media_dir / "Background.png"
        Image.new("RGB", (320, 180), "green").save(still)
        sound = make_music(self.media_dir / "Tone.wav")
        spec = {"size": "320x180", "caption_file": str(captions),
                "video": [{"source": str(self.src), "out": 1, "look": {"lut": str(table)}, "background": str(still)}],
                "audio": [{"source": str(sound), "pin": {"source": str(self.src), "at": .2}}]}
        render.render_timeline(spec, self.out)
        before = self.saved.read_bytes()
        movie = self.out.rename(self.folder / self.out.name)
        for file in (self.src, table, captions, still, sound):
            file.rename(self.folder / ("New " + file.name))
        self.assertEqual(len(cli(movie, self.folder)["relinked"]), 5)
        self.assertEqual(self.saved.read_bytes(), before)
        rec = review.reopen(movie)
        self.assertEqual(rec["settings"]["caption_file"], "New Text.ass")
        self.assertIn("New Take.mp4", rec["settings"]["clips"][0])
        self.assertEqual(rec["settings"]["sound"], ["New Tone.wav"])
        self.assertEqual(rec["request"]["audio"][0]["pin"]["source"], rec["source"])
        self.assertEqual(rec["timeline"]["video"][0]["look"]["lut"], str((self.folder / "New Look.cube").resolve()))
        headless.revision_guard(movie, rec)()
        render.render_timeline(rec["request"], self.root / "Again.mp4")

    def test_failed_write_keeps_the_original_index_draft_and_edit(self):
        make_index(self.src, sample_words())
        render.render_timeline(self.request, self.out)
        rec = review.record(self.out)
        drafts.keep(rec, drafts.timeline_id(rec), {"clips": [{"i": 0, "set": {"out": .5}}]})
        before = list(drafts._folder(rec).iterdir())
        self.src.rename(self.dest)
        write = storage.write_json

        def fail_record(path, data):
            if path == self.saved:
                raise OSError("simulated write failure")
            write(path, data)

        with patch.object(storage, "write_json", side_effect=fail_record), self.assertRaisesRegex(OSError, "simulated"):
            relink.relink(self.out, self.folder)
        self.assertFalse(edit.index_dir(self.dest).exists())
        self.assertEqual(review.record(self.out), rec)
        self.assertEqual(list(drafts._folder(rec).iterdir()), before)
        relink.relink(self.out, self.folder)
        self.assertEqual(edit.Index(self.dest).words[0]["w"], "Hello")

    def test_failed_fingerprint_publishes_neither_a_replacement_nor_a_new_movie(self):
        render.render_timeline({**self.request, "subtitles": [{"start": 0, "end": .6, "text": "Keep me"}]}, self.out)
        keep = (self.out, self.out.with_suffix(".srt"), self.out.with_suffix(".words.json"), self.saved)
        before = {p: p.read_bytes() for p in keep}
        new = self.root / "Other.mp4"
        shutil.copyfile(self.src, self.dest)
        request = {"video": [{"source": str(self.dest), "out": .5}]}
        with patch.object(relink, "_fingerprint", side_effect=ValueError("changed while reading")):
            for out in (new, self.out):
                with self.subTest(out=out):
                    with self.assertRaisesRegex(ValueError, "changed while reading"):
                        render.render_timeline(request, out)
                    self.assertFalse(new.exists() or new.with_suffix(".words.json").exists() or render.record_path(new).exists())
                    for p, contents in before.items():
                        self.assertEqual(p.read_bytes(), contents)

    def test_late_cancel_and_changes_to_a_cached_source_leave_no_output(self):
        render.render_timeline(self.request, self.out)
        other = self.root / "Next.mp4"
        cancel = threading.Event()
        for action, error in [(self.src.touch, ValueError), (cancel.set, media.CancelledError)]:
            def report(_, status):
                if status == "finalising output":
                    action()

            with self.assertRaises(error):
                render.render_timeline(self.request, other, report=report, cancel=cancel)
            self.assertFalse(other.exists() or other.with_suffix(".words.json").exists())
            self.assertFalse(list(self.root.glob(".framx-*")))

    def test_restoring_an_old_export_must_not_erase_the_newer_timeline(self):
        render.render_timeline(self.request, self.out)
        backup = self.out.read_bytes()
        render.render_timeline({**self.request, "overlays": []}, self.out)
        before = self.saved.read_bytes()
        self.out.write_bytes(backup)
        self.src.rename(self.dest)
        with self.assertRaisesRegex(ValueError, "Studio"):
            relink.relink(self.out, self.folder)
        self.assertEqual(self.saved.read_bytes(), before)
        review.reopen(self.out)
        relink.relink(self.out, self.folder)
        rec = review.record(self.out)
        self.assertEqual(rec["source"], str(self.dest))
        self.assertFalse(rec["history"][-1]["request"]["overlays"])

    def test_replacement_with_the_same_size_and_time_is_rehashed_and_a_cancel_never_caches_partial_bytes(self):
        data, stamp = self.src.read_bytes(), self.src.stat()
        render.render_timeline(self.request, self.out)
        self.src.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
        os.utime(self.src, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        rec = review.record(self.out)
        with self.assertRaisesRegex(ValueError, "changed or moved"):
            headless.revision_guard(self.out, rec)()
        with self.assertRaisesRegex(ValueError, "changed"):
            relink.relink(self.out, self.folder)
        cancel = threading.Event()
        cancel.set()
        with self.assertRaises(media.CancelledError), relink.recording(rec["timeline"], rec, cancel, False):
            pass
        with patch.object(relink, "_hash", wraps=relink._hash) as read:
            with relink.recording(rec["timeline"], rec, None, False) as files:
                pass
            self.assertEqual(read.call_count, 1)
            self.assertNotEqual(files[str(self.src)]["sha256"], rec["source_files"][str(self.src)]["sha256"])

    def test_repeated_source_uses_one_digest_and_preserves_the_right_history(self):
        with patch.object(relink, "_hash", wraps=relink._hash) as read:
            render.render_timeline(self.request, self.out, dry_run=True)
            render.render_timeline(self.request, self.root / "Draft.mp4", draft=True)
            self.assertEqual(read.call_count, 0)
            render.render_timeline({**self.request, "video": self.request["video"] * 2}, self.out)
            render.render_timeline(self.request, self.out)
            render.render_timeline(self.request, self.root / "Other.mp4")
            self.assertEqual(read.call_count, 1)
        self.src.unlink()
        make_video(self.src, size="320x180", tone_hz=880)
        render.render_timeline(self.request, self.out)
        render.render_timeline({**self.request, "overlays": [{"text": str(self.src), "start": 0, "end": .5}]}, self.out)
        rec = review.record(self.out)
        drafts.keep(rec, drafts.timeline_id(rec), {"clips": [{"i": 0, "set": {"out": .5}}]})
        self.src.rename(self.dest)
        relink.relink(self.out, self.folder)
        after = review.reopen(self.out)
        self.assertEqual(after["history"][:2], rec["history"][:2])
        self.assertEqual(after["history"][2]["request"]["video"][0]["source"], str(self.dest))
        self.assertEqual(after["request"]["overlays"][0]["text"], str(self.src))
        self.assertEqual(drafts.of(after)["changes"], drafts.of(rec)["changes"])
        self.assertTrue(drafts.of(after))
        review.revert(str(self.out), "v3", threading.Lock())
        self.assertEqual(review.record(self.out)["source"], str(self.dest))

    def test_a_missing_frame_sequence_blocks_changes_to_the_rest_of_the_edit(self):
        frame = self.media_dir / "frame-0.png"
        Image.new("RGB", (320, 180), "green").save(frame)
        seq = {"pattern": str(self.media_dir / "frame-%d.png"), "count": 1, "fps": 3}
        render.render_timeline({"video": [*self.request["video"], {"sequence": seq}]}, self.out)
        before = self.saved.read_bytes()
        self.src.rename(self.dest)
        frame.rename(self.folder / frame.name)
        with self.assertRaisesRegex(ValueError, "original numbered frames"):
            relink.relink(self.out, self.folder)
        self.assertEqual(self.saved.read_bytes(), before)

    def test_older_edit_needs_the_original_once(self):
        render.render_timeline(self.request, self.out)
        record = review.record(self.out)
        record.pop("source_files")
        storage.write_json(self.saved, record)
        self.src.rename(self.dest)
        with self.assertRaisesRegex(ValueError, "--remember"):
            relink.relink(self.out, self.folder)
        self.dest.rename(self.src)
        self.assertEqual(cli(self.out, "--remember")["files"], 1)
        self.src.rename(self.dest)
        relink.relink(self.out, self.folder)
        self.assertEqual(review.record(self.out)["source"], str(self.dest))
        self.assertFalse(review.record(self.out)["history"])

    def test_refuses_an_unrelated_movie_or_different_words_and_never_overwrites_them(self):
        make_index(self.src, sample_words())
        render.render_timeline(self.request, self.out)
        original = self.saved.read_bytes()
        self.src.rename(self.dest)
        other = make_index(self.dest, sample_words())
        other.fix(0, "Changed")
        with self.assertRaisesRegex(ValueError, "different index"):
            relink.relink(self.out, self.folder)
        self.assertEqual(edit.Index(self.dest).words[0]["w"], "Changed")
        old_time = self.out.stat()
        self.out.write_bytes(b"x" * old_time.st_size)
        os.utime(self.out, ns=(old_time.st_atime_ns, old_time.st_mtime_ns))
        with self.assertRaisesRegex(ValueError, "unchanged movie"):
            relink.relink(self.out, self.folder)
        self.assertEqual(self.saved.read_bytes(), original)

    def test_no_partial_relink_if_another_asset_or_the_record_changes(self):
        photo = self.media_dir / "photo.png"
        Image.new("RGB", (320, 180), "purple").save(photo)
        render.render_timeline({"video": [*self.request["video"], {"image": str(photo), "duration": .5}]}, self.out)
        original = self.saved.read_bytes()
        self.src.rename(self.dest)
        with self.assertRaisesRegex(ValueError, "changed"):
            Image.new("RGB", (320, 180), "red").save(photo)
            relink.relink(self.out, self.folder)
        self.assertEqual(self.saved.read_bytes(), original)
        photo.unlink()
        with self.assertRaisesRegex(ValueError, "No byte-for-byte match"):
            relink.relink(self.out, self.folder)
        self.assertEqual(self.saved.read_bytes(), original)
        Image.new("RGB", (320, 180), "purple").save(self.folder / photo.name)
        staged = relink._matches

        def race(*args):
            matches = staged(*args)
            self.dest.write_bytes(b"changed")
            return matches
        with patch.object(relink, "_matches", side_effect=race), self.assertRaisesRegex(ValueError, "changed during"):
            relink.relink(self.out, self.folder)
        self.assertEqual(self.saved.read_bytes(), original)
