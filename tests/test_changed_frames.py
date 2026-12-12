"""Which frames a render changes since the last render to its output, against decoded frames."""
import json
import subprocess

import numpy as np
from PIL import Image

from framx import media, render, timeline
from tests.helpers import IsolatedTestCase, make_music


class TestChangedFrames(IsolatedTestCase):
    def test_distant_titles_keep_the_gap_out_of_the_review(self):
        tl = {"size": "96x54", "fps": 10, "video": [{"color": "#203040", "duration": 60}],
              "overlays": [{"text": "old", "start": t, "end": t + 1} for t in (1, 58)]}
        out = self.root / "titles.mp4"
        render.render_timeline(tl, out)
        self.assertEqual(render.render_timeline(tl, out, dry_run=True)["changed"]["ranges"], [])
        for title in tl["overlays"]:
            title["text"] = "new"
        dry = render.render_timeline(tl, out, dry_run=True)
        self.assertEqual(dry["changed"]["frames"], [10, 590])
        self.assertEqual(dry["changed"]["ranges"], [[10, 20], [580, 590]])
        self.assertIn("[10, 20), [580, 590)", render.report(dry))
        self.assertEqual(render.render_timeline(tl, out)["changed"], dry["changed"])

    def test_duplicate_and_adjacent_parts(self):
        part = [4, 8, "same"]
        rec = {"layout": {"whole": "a", "parts": [part, part]}}
        new = {"whole": "a", "parts": [part, [8, 10, "b"], [15, 20, "c"]]}
        self.assertEqual(render.changed_ranges(rec, new, 18), [[4, 10], [15, 18]])
        self.assertEqual(render.changed_frames(rec, new, 18), [4, 18])
        self.assertEqual(render.changed_ranges({**rec, "outside": True}, new, 18), [[0, 18]])

    def frames(self, tl, name):
        """Every output frame of a timeline, from a lossless render of all its frames. A delivery MP4 is not compared:
        H.264 carries quantisation noise from a changed frame into the frames predicted from it."""
        n = timeline.normalize(tl)
        path = self.root / f"{name}.mov"
        render.render_timeline(tl, path, preview_frames=[0, n["frames"]])
        raw = subprocess.check_output([media.ffmpeg(), "-v", "error", "-i", str(path), "-an", "-f", "rawvideo",
                                       "-pix_fmt", "yuv420p", "-"])
        return np.frombuffer(raw, np.uint8).reshape(n["frames"], -1)

    def assert_covers(self, old, new, changed, name):
        """The frames that differ between the two timelines' renders, all inside `changed`."""
        differ = np.flatnonzero((old != self.frames(new, name)).any(axis=1))
        self.assertTrue(len(differ), name)
        a, b = changed
        self.assertTrue(a <= differ.min() and differ.max() < b, f"{name}: frames {differ.min()}-{differ.max()} outside [{a}, {b})")
        return differ

    def test_a_text_change_near_the_end_of_ten_minutes(self):
        tl = {"size": "64x36", "fps": 30, "video": [{"color": "#1d2b3a", "duration": 600}],
              "overlays": [{"text": "First draft", "start": 598.5, "end": 599.5, "size": 0.3}]}
        revised = {**tl, "overlays": [{**tl["overlays"][0], "text": "Revised ending"}]}
        out = self.root / "final.mp4"
        first = "a full render encodes all 18000 frames: to look at a part you changed before rendering them all, render " \
                "preview_frames: [start, end] in output frames (30 per second) to a new output path"
        self.assertIn(first, render.report(render.render_timeline(tl, out, dry_run=True)))  # framx has not rendered it yet
        self.assertIsNone(render.render_timeline(tl, out)["changed"])
        dry = render.render_timeline(revised, out, dry_run=True)
        self.assertNotIn(first, render.report(dry))  # the changed frames instead
        a, b = dry["changed"]["frames"]
        self.assertEqual(render.render_timeline(revised, out)["changed"]["frames"], [a, b])
        differ = self.assert_covers(self.frames(tl, "first"), revised, [a, b], "revised")
        self.assertTrue(17955 <= a and b <= 17985, [a, b])  # inside the overlay's frames, 598.5 to 599.5 s
        self.assertEqual([differ.min(), differ.max() + 1], [a, b])
        self.assertIn(f"frames [{a}, {b}) of 18000 (598.50-599.50 s) changed since the last render", render.report(dry))

    def test_whole_edit_changes_and_when_a_preview_is_suggested(self):
        tl = {"size": "64x48", "fps": 10, "video": [{"color": "#203040", "duration": 2}, {"color": "#402030", "duration": 2}],
              "overlays": [{"text": "Hello", "start": 2.5, "end": 3}]}
        local = {**tl, "overlays": [{**tl["overlays"][0], "text": "Hi"}]}
        out = self.root / "edit.mp4"
        self.assertNotIn("a full render encodes", render.report(render.render_timeline(tl, out, dry_run=True)))  # 4 s
        render.render_timeline(tl, out)
        rec = render.record_path(out)
        self.assertLess(json.loads(rec.read_text())["took"], render.SLOW)
        r = render.render_timeline(local, out, dry_run=True)
        self.assertEqual(r["changed"]["frames"], [25, 30])
        self.assertIn("frames [25, 30) of 40 (2.50-3.00 s) changed since the last render to this path\n", render.report(r))
        self.assertNotIn("preview_frames", render.report(r))  # the last render was quick: the range alone
        rec.write_text(json.dumps({**json.loads(rec.read_text()), "took": 60.0}))  # as if it had taken a minute
        r = render.render_timeline(local, out, dry_run=True)
        self.assertIn("which took 60 s: to look at them before rendering the whole edit, render preview_frames: [25, 30] "
                      "to a new output path", render.report(r))
        for change in ({"size": "96x48"}, {"caption_style": {"size": 1.2}}):
            with self.subTest(change=change):
                r = render.render_timeline({**local, **change}, out, dry_run=True)
                self.assertEqual(r["changed"]["frames"], [0, 40])
                self.assertNotIn("preview_frames", render.report(r))
        r = render.render_timeline(tl, out, dry_run=True)
        self.assertIsNone(r["changed"]["frames"])
        self.assertIn("no frame changed since the last render to this path", render.report(r))

    def test_ranges_cover_every_changed_frame(self):
        card = self.media_dir / "card.png"
        Image.new("RGB", (32, 32), (200, 40, 40)).save(card)
        music = make_music(self.media_dir / "music.wav", duration=6)
        tl = {"size": "64x48", "fps": 10, "video": [
            {"color": "#203040", "duration": 2}, {"color": "#507090", "duration": 2, "transition": {"duration": 0.5}},
            {"title": ["End"], "duration": 1.5, "background": "blur"}],
            "subtitles": [{"start": 0.5, "end": 1.5, "text": "one"}, {"start": 3, "end": 3.6, "text": "two"}],
            "overlays": [{"image": str(card), "start": 1, "end": 2.5, "box": [0.1, 0.1, 0.4, 0.4]}],
            "audio": [{"source": str(music)}]}
        total = timeline.normalize(tl)["frames"]
        out = self.root / "edit.mp4"
        render.render_timeline(tl, out)
        before = self.frames(tl, "before")
        edits = {"colour": lambda t: t["video"][1].update(color="#905070"),  # the blurred title holds its last frame
                 "transition": lambda t: t["video"][1]["transition"].update(type="wipeleft"),
                 "subtitle": lambda t: t["subtitles"][1].update(text="too"),
                 "overlay": lambda t: t["overlays"][0].update(end=3.2)}
        for name, edit in edits.items():
            with self.subTest(name):
                new = json.loads(json.dumps(tl))
                edit(new)
                changed = render.render_timeline(new, out, dry_run=True)["changed"]["frames"]
                self.assertLess(changed[1] - changed[0], total)
                self.assert_covers(before, new, changed, name)
        Image.new("RGB", (32, 32), (40, 200, 40)).save(card)  # the same file, a new picture
        self.assertEqual(render.render_timeline(tl, out, dry_run=True)["changed"]["frames"], [10, 25])
        louder = {**tl, "audio": [{"source": str(music), "gain": 3}]}
        self.assertEqual(render.render_timeline(louder, out, dry_run=True)["changed"]["frames"], [0, total])
