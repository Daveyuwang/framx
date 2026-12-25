"""An edit encodes the frames it changes. The others are the earlier movie's own, also after a cut has moved them."""
import copy
import json
import os
from fractions import Fraction
from pathlib import Path
import subprocess
import tempfile
import time
from unittest import mock

import numpy as np

from framx import captioning, media, ocr, partial, recut, render, review, revision, timeline
from tests.helpers import SessionTestCase, make_index, make_music, make_video, sample_words


class PartialEncodeTests(SessionTestCase):

    def setUp(self):
        super().setUp()
        self.clip = self.media_dir / "clip.mp4"  # no two frames are alike, and every cut below gets a keyframe
        subprocess.run([media.ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i",
                        "testsrc2=s=320x180:r=30:d=20,negate=enable='mod(floor(t/5),2)'", "-f", "lavfi", "-i",
                        "sine=330:d=20", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac",
                        str(self.clip)], check=True)
        self.movie = self.root / "movie.mp4"
        shot = lambda a, b, **more: {"source": str(self.clip), "in": a, "out": b, **more}
        self.cut = {
            "size": "320x180", "captions": False, "fade_out": .5,
            "video": [shot(0, 3), shot(5, 8), {"title": "Part two", "duration": 1}, shot(10, 13), shot(15, 18)],
            "overlays": [{"text": "First", "start": .5, "end": 1.5},
                         {"source": str(self.clip), "in": 2, "start": 7.5, "end": 9.5, "box": [.6, .1, .3, .3], "fade": .3, "mute": True}],
            "subtitles": [{"start": s, "end": s + .8, "text": f"line {s}"} for s in (3.2, 4.4, 10.3)]}

    def pictures(self, path):
        raw = subprocess.run([media.ffmpeg(), "-v", "error", "-i", str(path), "-an", "-vf", "scale=160:90:flags=area", "-f", "rawvideo",
                              "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
        return np.frombuffer(raw, np.uint8).reshape(-1, 90 * 160 * 3).astype(np.int16)

    def check(self, edit, most, cut=None):
        """Render the cut, then the edit over it. It shows what a fresh render of the edit shows, for at most `most` new frames."""
        cut = cut or self.cut
        render.render_timeline(cut, self.movie)
        edited = copy.deepcopy(cut)
        edit(edited)
        result = render.render_timeline(edited, self.movie)
        self.assertIsNotNone(result.get("encoded"), "the whole movie was encoded")
        self.assertLessEqual(result["encoded"], most)
        whole = Path(tempfile.mkdtemp(dir=self.root)) / "whole.mp4"
        self.assertIsNone(render.render_timeline(edited, whole).get("encoded"))
        ours, fresh = self.pictures(self.movie), self.pictures(whole)
        self.assertEqual((len(ours), len(fresh)), (result["timeline"]["frames"],) * 2)
        off = lambda a, b: np.abs(a - b).mean(axis=1)
        self.assertLess(off(ours, fresh).max(), 2.5)
        moving = off(fresh[1:], fresh[:-1]) > 1
        self.assertTrue((off(ours[1:], fresh[1:]) < off(ours[1:], fresh[:-1]))[moving].all(), "a frame shows its neighbour")
        self.assertAlmostEqual(media.probe(self.movie)["duration"], media.probe(whole)["duration"], delta=.05)
        return result

    def test_new_words_leave_the_other_shots_as_they_were(self):
        r = self.check(lambda t: t["overlays"][0].update(text="Second"), 90)
        self.assertEqual(r["copied_ranges"], [[90, r["timeline"]["frames"]]])
        self.assertIn("Encoded 90 of 390 frames", render.report(r))

    def test_a_cut_moves_the_frames_after_it(self):
        def shorter(t):
            t["video"][1]["out"] = 7
            for row in (*t["overlays"][1:], *t["subtitles"][1:]):
                row["start"], row["end"] = row["start"] - 1, row["end"] - 1
            t["subtitles"][1]["start"] += .2
        self.check(shorter, 90)

        def reordered(t):
            t["video"][0], t["video"][1] = t["video"][1], t["video"][0]
            t["video"][3]["look"] = {"saturation": 0}
        plain = {**self.cut, "overlays": self.cut["overlays"][1:], "subtitles": self.cut["subtitles"][2:]}
        self.check(reordered, 120, plain)

    def test_a_cut_in_the_middle_of_a_take_leaves_the_rest_of_it_alone(self):
        """A cut rarely falls on a frame. The pictures after it move by whole frames, and their captions, titles and lines with them."""
        make_index(self.clip, [{"w": f" word{k}" + "." * (k % 5 == 4), "s": s, "e": s + .21, "on": s, "off": s + .21}
                               for k, s in enumerate(np.arange(.3, 19.5, .273).round(3).tolist())])
        take = {"size": "320x180", "video": [{"source": str(self.clip), "in": .517, "out": 19.5, "zoom": [1.2, 1.2], "filters": "hue=s=.6"}],
                "overlays": [{"text": "Two titles", "start": 1.213, "end": 4.021}, {"text": "in one take", "start": 12.347, "end": 16.129}]}
        lines = [{"start": s, "end": s + .871, "text": f"line {s}"} for s in np.arange(.217, 18, 1.013).round(3).tolist()]

        def shorter(t):
            cut = recut.apply({"timeline": timeline.normalize(t), "request": t}, remove=[[6.117, 7.003]])[0]
            t.clear()
            t.update(cut)
        for text in ({"captions": True, "caption_style": {"preset": "karaoke-highlight"}}, {"captions": False, "subtitles": lines}):
            with self.subTest(captions=text["captions"]):  # from the last keyframe before the cut to the next one after it
                self.check(shorter, 130, {**take, **text})

    def test_framx_knows_which_picture_each_frame_shows(self):
        """Also in a phone recording, whose pictures come at uneven times."""
        phone = self.media_dir / "phone.mkv"
        subprocess.run([media.ffmpeg(), "-v", "error", "-i", str(self.clip), "-vf", "setpts='round(N*33.4+4*sin(N)+700*gte(N,40))/1000/TB'",
                        "-fps_mode", "passthrough", "-frames:v", "150", "-an", str(phone)], check=True)

        def pictures(args, chain):
            raw = subprocess.run([media.ffmpeg(), "-v", "error", *args, "-vf", chain, "-fps_mode", "passthrough", "-f", "rawvideo",
                                  "-pix_fmt", "gray", "-"], capture_output=True, check=True).stdout
            return [hash(raw[k:k + 320 * 180]) for k in range(0, len(raw), 320 * 180)]
        for path in (self.clip, phone):
            number = {picture: k for k, picture in enumerate(pictures(["-i", str(path)], "null"))}
            for at, rate in ((0, 30), (1.017, 30), (1.234, Fraction(30000, 1001)), (2.4, 24)):
                with self.subTest(path=path.name, at=at, rate=rate):
                    seen = [number[x] for x in pictures(*media.sampled_pictures(path, at, 2, rate))]
                    self.assertEqual(seen, media.shown(path, at, np.arange(len(seen)), Fraction(rate)).tolist())

    def test_a_movie_can_end_on_the_first_frames_of_the_one_before(self):
        """A short opening shot moves to the end, or the movie ends as it begins so that it loops."""
        shot = lambda a, b: {"source": str(self.clip), "in": a, "out": b}
        cut, shots = {"size": "320x180", "captions": False}, [shot(5, 7), shot(10, 12), shot(15, 17)]
        self.check(lambda t: t["video"].append(t["video"].pop(0)), 130, {
            **cut, "video": [shot(0, .2), *shots], "overlays": [{"text": "Go", "start": .1, "end": 1}]})
        self.check(lambda t: t["video"].append(shot(5, 5.2)), 70, {**cut, "video": shots[:2]})
        self.assertEqual(render.render_timeline({**cut, "video": [shot(5, 5.2)]}, self.movie)["timeline"]["frames"], 6)

    def test_transitions_fades_and_fractional_rates(self):
        self.cut["fps"] = "30000/1001"
        self.cut["video"][1]["transition"] = {"duration": .5, "type": "fade"}
        self.check(lambda t: t["video"][4].update(transition={"duration": .4, "type": "wipeleft"}), 180)
        self.check(lambda t: t.update(fade_out=1), 90)

    def test_footage_coded_in_other_ways_keeps_its_colours(self):
        """A range is drawn without the shots around it. FFmpeg used to pick one coding for all the shots it was given."""
        def footage(name, matrix, said, size="320x180"):
            path = self.media_dir / f"{name}.mp4"
            subprocess.run([media.ffmpeg(), "-v", "error", "-f", "lavfi", "-i", f"testsrc2=s={size}:r=30:d=6", "-vf",
                            f"format=gbrp,scale=out_color_matrix={matrix},format=yuv420p,setparams=colorspace={said}", "-preset", "ultrafast",
                            str(path)], check=True)
            return {"source": str(path), "in": 0, "out": 3}
        old, plain, hd = footage("old", "smpte170m", "smpte170m"), footage("plain", "bt709", "unknown", "1280x720"), footage("hd", "bt709", "bt709")
        fade = {"transition": {"duration": .4, "type": "fade"}}
        self.check(lambda t: t["video"][3].update({"in": 1, "out": 2}), 60, {
            "size": "320x180", "captions": False, "video": [old, {**plain, **fade}, {**hd, "in": 3, "out": 6}, {**plain, "in": 3, "out": 6}, hd]})

    def test_the_sound_is_mixed_again_or_copied(self):
        from framx import sound
        r = self.check(lambda t: (t["overlays"][0].update(text="Second"), t["video"][3].update(gain=-20)), 90)
        self.assertIsNone(r["reused"])
        loud, quiet = (float(np.abs(sound.decode(self.movie, a, 1)).mean()) for a in (4, 8))
        self.assertGreater(loud, 4 * quiet)
        self.assertEqual(self.check(lambda t: t["overlays"][0].update(text="Second"), 90)["reused"], "mix")

    def test_what_cannot_be_copied_is_encoded_whole(self):
        render.render_timeline(self.cut, self.movie)
        packets = partial._packets
        with mock.patch.object(partial, "_packets", side_effect=lambda path, *a: (packets(path, *a)[0], [])):
            self.assertIsNone(render.render_timeline({**self.cut, "fade_out": 0}, self.movie).get("encoded"))
        self.assertEqual(media.probe(self.movie)["duration"], 13)
        self.assertIsNone(render.render_timeline({**self.cut, "size": "160x90"}, self.movie).get("encoded"))
        small = render.render_timeline(self.cut, self.movie, file_limit={"max_bytes": 10**7})
        self.assertIsNone(small.get("encoded"))
        self.assertIsNone(render.render_timeline({**self.cut, "fade_out": 0}, self.movie).get("encoded"))
        self.assertFalse(list(self.root.glob(".*")))

    def test_an_edit_of_many_shots_is_encoded_in_parts(self):
        """In one go, FFmpeg holds pictures of every shot from the start, and a hundred shots do not fit in memory."""
        shots = [{"source": str(self.clip), "in": round(k * .7 + .2, 1), "out": round(k * .7 + .8, 1)} for k in range(26)]
        shots[8]["transition"] = {"duration": .2, "type": "fade"}  # not where a part can end
        cut = {**self.cut, "video": shots, "subtitles": [{"start": s, "end": s + .8, "text": f"line {s}"} for s in (3.2, 5.1, 10.3)]}
        starts = [c["start"] for c in timeline.normalize(cut)["video"]]
        sent = []
        encode = render._encode

        def watched(*args, **more):
            sent.append(more.get("preview_frames"))
            return encode(*args, **more)
        with mock.patch.object(render, "_encode", watched), mock.patch.object(partial, "PIXELS", 8 * 320 * 180):
            made = render.render_timeline(cut, self.movie)
            self.assertEqual(sent, [(0, starts[9]), (starts[9], starts[17]), (starts[17], made["timeline"]["frames"]), None])
            self.assertIsNone(made.get("encoded"))
            sent.clear()
            cut["overlays"].append({"text": "Later", "start": 6.5, "end": 11})
            again = render.render_timeline(cut, self.movie)
            self.assertLess(again["encoded"], again["timeline"]["frames"] - 150)
            self.assertEqual(len(sent), 3, sent)  # two parts of what changed, and the sound
        whole = self.root / "whole.mp4"
        render.render_timeline(cut, whole)
        ours, fresh = self.pictures(self.movie), self.pictures(whole)
        self.assertEqual(len(ours), len(fresh))
        self.assertLess(np.abs(ours - fresh).mean(axis=1).max(), 2.5)

    def test_a_copy_has_to_save_more_than_starting_again_after_it(self):
        """A zoom is drawn from the start of its shot, so an encode in the middle of one has the frames before it to draw."""
        rows = [(k, k % 10 == 0) for k in range(300)]
        runs = [[0, 100, 0], [130, 200, 0], [230, 300, 0]]
        shot = {"source": str(self.clip), "in": 0, "out": 10}
        for more, kept in (({}, runs), ({"zoom": [1, 1.2]}, [runs[0], runs[2]])):
            n = timeline.normalize({"size": "320x180", "video": [{**shot, **more}]})
            self.assertEqual([list(x) for x in partial._copies(n, runs, rows)], kept)
        n = timeline.normalize({"size": "320x180", "video": [{**shot, "in": .2, "out": 1.2}]})
        self.assertEqual(list(partial._copies(n, [[0, 30, 6]], rows[:1] + [(k, False) for k in range(1, 60)])), [])  # short, one keyframe

    def test_a_comparison_decodes_only_what_the_edit_changed(self):
        """It says what one that decodes both movies whole says, also after a cut."""
        compare, decode, reports, decoded = revision.compare, revision._decode, [], []

        def both(*args, same, **kwargs):
            reports.append([compare(*args, same=x, **kwargs) for x in (same, None)])
            return reports[-1][0]

        def watched(info, folder, cancel, seen=None):
            found = decode(info, folder, cancel, seen)
            decoded.append(int(found.seen.sum()))
            return found
        whole = self.edit("whole.mp4", timeline=self.cut)[0]
        base = {"base": whole["output"], "version": whole["version"]}
        with mock.patch.object(revision, "compare", both), mock.patch.object(revision, "_decode", watched):
            self.edit("words.mp4", **base, replace={"/overlays/0/text": "Second"}, rules={"version": 1, "preserve": [{"track": "mix"}]})
            self.edit("cut.mp4", video=whole["output"], remove=[[1, 2]])
            self.edit("quiet.mp4", **base, replace={"/video/4": {**self.cut["video"][4], "gain": -20}})
            self.edit("between.mp4", video=whole["output"], remove=[[1.017, 2.003]])  # a cut that falls between two frames
        for (quick, full), frames in zip(reports, zip(*[iter(decoded)] * 4)):
            self.assertEqual({**quick, "coverage": 0}, {**full, "coverage": 0})
            self.assertEqual([x["state"] for x in quick["coverage"]], [x["state"] for x in full["coverage"]])
            self.assertLess(max(frames[:2]), .6 * min(frames[2:]))
        words, cut, quiet, between = (x for x, _ in reports)
        self.assertEqual((words["verification"], [c["track"] for c in words["changes"]]), ("pass", ["picture"]))
        self.assertEqual([(c["kind"], c["before_frames"]) for c in cut["changes"] if c["track"] == "timeline"], [("delete", [30, 60])])
        self.assertEqual(({c["track"] for c in quiet["changes"]}, quiet["coverage"][0]["state"]), ({"mix"}, "checked"))
        self.assertEqual({c["track"] for c in between["changes"]} - {"timeline"}, {c["track"] for c in cut["changes"]} - {"timeline"})

    def test_a_line_that_was_found_is_read_again_only_where_the_picture_changed(self):
        looked, seen = [], []

        def read(paths, *_):
            looked.append(len(paths))
            return [[{"text": text, "conf": .95, "y": .35}] for text in seen]

        def edit(name, texts, **args):
            seen[:] = texts
            made = self.edit(name, **args)[0]
            self.assertIn("written cues", made["check"]["notice"])
            return made["output"], made["check"]["read"]
        with mock.patch.object(ocr, "recognize", read):
            whole, found = edit("whole.mp4", ["line 3.2", "line 4.4", "?"], timeline=self.cut)
            self.assertEqual(found, 2)
            looked.clear()  # the new words, and the line that was missed
            words, found = edit("words.mp4", ["other", "line 10.3"], video=whole, replace_text=["line 4.4", "other"])
            self.assertEqual((found, looked), (3, [2]))
            looked.clear()
            cut, found = edit("cut.mp4", [], video=words, remove=[[7, 8]])
            self.assertEqual((found, looked), (3, []))
            self.assertEqual(edit("again.mp4", ["again"], video=cut, replace_text=["other", "again"])[1], 3)
            self.assertEqual(looked, [1])

    def test_only_whole_groups_that_match_are_left_out(self):
        rows = [(k, k % 5 == 0, 1, 100, f"0x{k}") for k in range(30)]
        moved = [(k, k % 5 == 0, 1, 100, f"0x{k + 10 * (k > 9)}") for k in range(20)]
        n = {"fps": 30}

        def same(old, new, spans, form="h264"):
            with mock.patch.object(partial, "_packets", side_effect=[("h264", old), (form, new)]):
                return partial.unchanged("old", "new", n, spans)[0]
        self.assertEqual(same(rows, rows, []), [(k, k + 5, 0) for k in range(0, 25, 5)])  # the last group shows the clock
        self.assertEqual(same(rows, moved, [(0, 10, 0), (10, 20, 10)]), [(0, 5, 0), (5, 10, 0), (10, 15, 10)])
        self.assertEqual(same(rows, moved, [(0, 8, 0), (8, 20, 10)]), [(0, 5, 0), (10, 15, 10)])  # a group across a cut
        self.assertEqual(same(rows, moved, []), [])
        self.assertEqual(same(rows, moved, [(0, 10, 0), (10, 20, 11)]), [])  # the older file has fewer frames than its timeline
        changed = [row if k != 7 else (*row[:4], "0xffff") for k, row in enumerate(rows)]
        self.assertEqual(same(rows, changed, []), [(k, k + 5, 0) for k in (0, 10, 15, 20)])
        open_group = [rows[k] for k in (0, 1, 2, 3, 5, 4, *range(6, 30))]  # frame 4 is sent after the next keyframe
        self.assertEqual(same(open_group, open_group, []), [])
        self.assertEqual(same(rows, rows, [], "h264 of another size"), [])
        self.assertEqual(same(rows[:-1], rows[1:], []), [])

    def test_saving_in_studio_keeps_the_frames_the_edit_leaves_alone(self):
        movie = self.root / "talk.mp4"
        self.edit(movie, timeline=self.cut)
        before = partial._packets(movie, timeline.rate(review.record(movie)["timeline"]), None)
        page = self.page(movie)
        overlays = [{"i": i} for i in range(len(page["overlays"]))]
        overlays[0]["text"] = "Second"
        self.studio(movie, overlays=overlays)
        after = partial._packets(movie, timeline.rate(review.record(movie)["timeline"]), None)
        self.assertEqual(review.record(movie)["request"]["overlays"][0]["text"], "Second")
        same = {frame for frame, *_ in set(before[1]) & set(after[1])}
        self.assertTrue(same >= set(range(90, 390)), sorted(set(range(90, 390)) - same)[:5])
        self.assertFalse(same & set(range(15, 45)))


class UpdateTests(SessionTestCase):
    """An update of framx draws and mixes in its own way. What an edit does not change still stays as the user approved it."""

    def setUp(self):
        super().setUp()
        self.clip, self.voice = (make_video(self.media_dir / name) for name in ("clip.mp4", "voice.mp4"))
        for file in (self.clip, self.voice):
            make_index(file, sample_words())
        self.music = {"source": str(make_music(self.media_dir / "music.wav"))}
        self.logo = self.media_dir / "logo.png"
        self.paint("red")
        time.sleep(.05)  # a file that changed at the moment of the render does not count as the one it shows
        self.cut = {"size": "320x180", "captions": True, "video": [{"source": str(self.clip), "in": 0, "out": 3}],
                    "overlays": [{"image": str(self.logo), "box": [.8, .1, .1, .1]}, {"text": "First", "start": .5, "end": 1.5, "position": "top"}]}

    def paint(self, colour):
        subprocess.run([media.ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", f"color={colour}:s=64x64", "-frames:v", "1", str(self.logo)], check=True)

    def before(self, name="before.mp4", **timeline):
        """A movie from an earlier framx."""
        with mock.patch.object(render, "__version__", "0.1"):
            return self.edit(name, timeline={**self.cut, **timeline})[0]

    def after(self, movie, name, **change):
        return self.edit(name, video=movie["output"], version=movie["version"], **change)[0]

    def test_music_leaves_the_picture_and_a_title_leaves_the_sound(self):
        changed = lambda old, new: render.changed_ranges(review.record(old["output"]), review.record(new["output"])["layout"], 90)
        first = self.before()
        with_music = self.after(first, "music.mp4", audio=self.music)
        self.assertEqual(with_music["reused"], "picture")
        quiet = self.after(with_music, "quiet.mp4", loudness=-20)
        self.assertEqual(quiet["reused"], "picture")  # also one edit later
        self.assertTrue(self.after(first, "copy.mp4", audio=self.music, codec="copy")["same_video_packets"])
        for name, movie in (("titled", first), ("titled, music", with_music), ("titled, quiet", quiet)):
            titled = self.after(movie, f"{name}.mp4", replace_text=["First", "Second"])
            self.assertEqual(titled["reused"], "mix")
            self.assertNotIn("copied_frames", titled, name)  # one movie does not mix the pictures of two versions
            self.assertEqual(changed(movie, titled), [[0, 90]], name)
        third = self.after(titled, "third.mp4", replace_text=["Second", "Third"])
        self.assertIn("copied_frames", third)
        soft = self.after(third, "soft.mp4", loudness=-22)
        self.assertEqual(changed(soft, self.after(soft, "fourth.mp4", replace_text=["Third", "Last"])), [[15, 45]])

    def test_filters_and_a_caption_script_leave_the_picture_to_a_change_of_the_sound(self):
        script = self.media_dir / "words.ass"
        script.write_text("[Script Info]\nPlayResX: 320\nPlayResY: 180\n\n[V4+ Styles]\nFormat: Name, Fontname, Fontsize\nStyle: Word,Arial,20\n\n"
                          "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
                          "Dialogue: 0,0:00:00.20,0:00:01.00,Word,,0,0,0,,Hello\n")
        shot = {"source": str(self.clip), "in": 0, "out": 3, "filters": "crop=iw/2:ih,scale=320:180,setsar=1"}
        styled = {"captions": False, "caption_file": str(script), "filters": "eq=contrast=1.05", "video": [shot],
                  "overlays": [{"image": str(self.logo), "box": [.1, .1, .3, .3], "filters": "pad=80:80:8:8:color=navy"}]}
        first = self.edit("styled.mp4", timeline={**self.cut, **styled})[0]
        for name, change in (("music", {"audio": self.music}), ("quiet", {"loudness": -20}), ("copied", {"audio": self.music, "codec": "copy"})):
            with self.subTest(name):
                self.assertEqual(self.after(first, f"{name}.mp4", **change)["reused"], "picture")
        script.write_text(script.read_text().replace("Hello", "Hallo"))
        self.assertIsNone(self.after(first, "script.mp4", loudness=-20)["reused"])

    def test_a_filter_that_reads_a_file_or_a_clock_is_drawn_again(self):
        for chain in (None, "", "crop=474:576:172:0,scale=1080:1312,setsar=1,pad=1080:1920:0:608", "eq=gamma=1.2,hqdn3d", "crop=iw/2:ih"):
            self.assertTrue(recut.alone(chain), chain)
        for chain in ("lut3d=/film.cube", "lut3d=film.cube", "curves=psfile=a.acv", "subtitles=a.srt", "drawtext=text='%{localtime}'", "movie=/a.png[l];[in][l]overlay",
                      "random=30", "geq=random(1)*255", "eq=gamma=1.2,unknown=3"):
            self.assertFalse(recut.alone(chain), chain)

    def test_a_file_that_was_replaced_since_shows(self):
        first, was = self.before(), self.logo.stat()
        self.paint("blue")
        os.utime(self.logo, ns=(was.st_atime_ns, was.st_mtime_ns))  # Finder keeps the date of the file it puts there
        self.assertIsNone(self.after(first, "after.mp4", audio=self.music)["reused"])

    def test_an_edit_from_before_captions_broke_by_phrase_keeps_its_picture(self):
        for captions in (True, False):
            with self.subTest(captions=captions):
                with mock.patch.object(captioning, "by_phrase", return_value=False):
                    first = self.before(f"{captions}.mp4", captions=captions)
                path = render.record_path(first["output"])
                record = json.loads(path.read_text())
                self.assertNotIn("phrased", record["timeline"])  # framx 0.10 did not know it
                self.assertEqual(self.after(first, f"{captions}-music.mp4", audio=self.music)["reused"], "picture")

    def test_captions_stay_as_the_picture_shows_them(self):
        first = self.before()
        path = render.record_path(first["output"])
        record = json.loads(path.read_text())
        record["cues"] = [[start, end - .2, text] for start, end, text in record["cues"]]  # as an earlier framx timed them
        path.write_text(json.dumps(record))
        after = self.after(first, "after.mp4", audio=self.music)
        self.assertEqual((after["reused"], review.record(after["output"])["cues"]), ("picture", record["cues"]))
        narrated = self.before("narrated.mp4", video=[{"color": "#102030", "duration": 4}],
                               audio=[{"source": str(self.voice), "role": "voice", "start": 0}])
        self.assertIsNone(self.after(narrated, "later.mp4", replace={"/audio/0/start": .5})["reused"])  # the same words, later
