"""One colour stays the same through every way framx draws a picture."""
import io
import subprocess
import unittest

import numpy as np
from PIL import Image

from framx import kinetic, media, render, timeline
from tests.helpers import SessionTestCase

RED = (192, 32, 32)
HEX = "#C02020"
ASS = """[Script Info]
ScriptType: v4.00+
PlayResX: 1280
PlayResY: 720

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: P,Arial,80,&H002020C0,&H002020C0,&H002020C0,&H002020C0,0,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:00.00,0:00:09.00,P,,0,0,0,,{\\pos(400,100)\\p1}m 0 0 l 400 0 400 300 0 300{\\p0}
"""


class TestColours(SessionTestCase):
    def setUp(self):
        super().setUp()
        self.png = self.root / "red.png"
        Image.new("RGB", (64, 64), RED).save(self.png)

    def video(self, name, size, matrix, names=True, colour="C02020", primaries="bt709"):
        """A red recording coded with this matrix, which its file may leave out."""
        path = self.root / f"{name}.mp4"
        said = (matrix, primaries, "bt709", "tv") if names else ("unknown",) * 4
        subprocess.run([media.ffmpeg(), "-v", "error", "-f", "lavfi", "-i", f"color=c=0x{colour}:s={size}:r=30:d=0.5,format=rgb24",
                        "-vf", f"scale=out_color_matrix={matrix}:out_range=tv,format=yuv420p,setparams=colorspace={said[0]}:"
                        f"color_primaries={said[1]}:color_trc={said[2]}:range={said[3]}", "-crf", "5", str(path)], check=True)
        return {"source": str(path), "in": 0, "out": .5}

    def shown(self, movie, *points):
        """The colour at (frame, x, y), by the matrix the file names."""
        info = media.probe(movie)
        w, h = info["width"], info["height"]
        raw = subprocess.check_output([media.ffmpeg(), "-v", "error", "-i", str(movie), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"])
        frames = np.frombuffer(raw, np.uint8).reshape(-1, h, w, 3)
        return [tuple(map(int, frames[f, int(y * h), int(x * w)])) for f, x, y in points]

    def assertRed(self, colour, within=3):
        self.assertLessEqual(max(abs(int(a) - b) for a, b in zip(colour, RED)), within, colour)

    def render(self, name, video, **more):
        out = self.root / name
        render.render_timeline({"size": "1280x720", "fps": 30, "captions": False, "video": video, **more}, out)
        return out

    def test_footage_cards_pictures_and_lettering_show_one_red(self):
        script = self.root / "red.ass"
        shots = [self.video("hd", "1280x720", "bt709"), self.video("unnamed", "1280x720", "bt709", names=False),
                 self.video("sd", "640x480", "smpte170m"), self.video("old", "640x480", "smpte170m", names=False),
                 self.video("web", "960x540", "bt709", names=False),
                 {"title": ["End"], "background": HEX, "duration": .5}, {"image": str(self.png), "duration": .5}]
        self.assertEqual([media.probe(c["source"])["matrix"] for c in shots[:5]], ["bt709", "bt709", "smpte170m", "smpte170m", "bt709"])
        logo = {"image": str(self.png), "start": 0, "end": 3.5, "box": [.02, .05, .2, .3]}
        for name, text in (("own", ASS), ("named", ASS.replace("PlayResX", "YCbCr Matrix: TV.709\nPlayResX"))):
            script.write_text(text)
            out = self.render(f"{name}.mp4", shots, overlays=[logo], caption_file=str(script))
            line = subprocess.run([media.ffmpeg(), "-hide_banner", "-i", str(out)], capture_output=True, text=True).stderr
            self.assertIn("yuv420p(tv, bt709, progressive)", line)
            for k in range(7):
                for colour in self.shown(out, *((15 * k + 7, x, y) for x, y in ((.5, .95), (.1, .15), (.45, .3)))):
                    with self.subTest(script=name, shot=k):
                        self.assertRed(colour)

    def test_a_movie_in_display_p3_shows_the_same_red(self):
        shot = self.video("p3", "640x360", "bt709", colour="B1352D", primaries="smpte432")  # the numbers of this red there
        layer = {"source": shot["source"], "box": [0, 0, 1, 1]}
        out = self.render("wide.mp4", [shot, {"source": shot["source"], "at": .2, "duration": .5}, {"color": "#000000", "duration": 1.5}],
                          overlays=[{**layer, "start": 1, "end": 1.5}, {**layer, "start": 1.5, "end": 2.5, "loop": True}], size="640x360")
        for colour in self.shown(out, *((k, .5, .5) for k in (7, 22, 37, 52, 70))):
            self.assertRed(colour)

    def test_a_video_on_top_is_as_light_as_a_shot(self):
        for matrix, near in (("bt709", 1), ("smpte170m", 4)):  # a resized picture in the other matrix is a few levels off
            shot = self.video(matrix, "640x360", matrix, colour="808080")
            layer = {"source": shot["source"], "box": [0, 0, .25, .25]}
            out = self.render(f"grey {matrix}.mp4", [shot, {"color": "#000000", "duration": 1}], overlays=[
                {**layer, "start": .5, "end": 1}, {**layer, "start": 1, "end": 1.5, "opacity": .5}])
            below, above, half = (np.array(colour) for colour in self.shown(out, (7, .1, .1), (22, .1, .1), (37, .1, .1)))
            with self.subTest(matrix):
                self.assertLessEqual(abs(below - above).max(), near)
                np.testing.assert_allclose(half, below / 2, atol=3)

    def test_a_recording_in_the_primaries_of_pal_shows_the_same_green(self):
        """As in QuickTime and Chrome. Both take those of NTSC differently, so they stay as they are."""
        for primaries, off in (("bt470bg", True), ("smpte170m", False)):
            path, green = self.root / f"{primaries}.mp4", (32, 160, 64)
            subprocess.run([media.ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "color=c=0x%02X%02X%02X:s=640x480:r=30:d=0.5,format=gbrp" % green
                            + ",setparams=colorspace=gbr:color_primaries=bt709:color_trc=bt709:range=pc,"
                            f"zscale=p={primaries}:m={primaries}:r=tv,format=yuv420p", "-crf", "5", str(path)], check=True)
            before = self.shown(path, (5, .5, .5))[0]
            now, = self.shown(self.render(f"from {primaries}.mp4", [{"source": str(path), "in": 0, "out": .5}]), (5, .5, .5))
            with self.subTest(primaries):
                self.assertGreater(max(abs(a - b) for a, b in zip(before, green)), 6)
                self.assertLess(max(abs(a - b) for a, b in zip(now, green if off else before)), 5)

    def test_a_blurred_card_is_a_darker_red(self):
        photo = self.root / "red.jpg"
        Image.new("RGB", (64, 64), RED).save(photo, quality=95)
        out = self.render("card.mp4", [self.video("hd", "1280x720", "bt709"), {"title": ["End"], "duration": .5},
                                       {"image": str(photo), "duration": .5}, {"title": ["End"], "duration": .5}])
        for shot, card in zip(self.shown(out, (7, .1, .1), (37, .1, .1)), self.shown(out, (22, .1, .1), (52, .1, .1))):
            self.assertRed(shot)
            np.testing.assert_allclose(card, np.array(RED) * .45, atol=4)

    def test_filters_of_a_plain_colour_and_of_cards_show(self):
        plain = {"duration": .5, "filters": "hue=s=0"}
        out = self.root / "grey.mp4"
        render.render_timeline({"size": "320x180", "fps": 30, "captions": False, "video": [
            {**plain, "color": HEX}, {**plain, "title": ["Go"], "background": HEX}, {**plain, "title": ["Go"], "background": HEX, "motion": {"style": "wave"}},
            {**plain, "color": HEX, "filters": "crop=100:100"}]}, out)  # which still fills the frame
        for frame in (3, 18, 33):
            self.assertLess(np.ptp(self.shown(out, (frame, .1, .1))), 6, frame)
        self.assertLess(max(abs(a - b) for a, b in zip(self.shown(out, (48, .95, .95))[0], RED)), 4)

    def test_a_blurred_card_shows_its_shot_as_it_ends(self):
        shot = {**self.video("hd", "640x360", "bt709"), "filters": "drawbox=x=iw/2:w=iw/2:h=ih:color=0x2040C0:t=fill"}  # half of it is blue
        shots = {"filtered": shot, "cropped": {**shot, "region": [.5, 0, .5, 1]}, "zoomed": {**shot, "zoom": [1, 3], "focus": [1, .5]},
                 "graded": {**shot, "look": {"saturation": 0}}, "faded": {**shot, "filters": "fade=out:st=0.2:d=0.2"}, "cut short": {**shot, "filters": "select='lt(t,.2)'"}}
        out = self.render("cards.mp4", [c for shot in shots.values() for c in (shot, {"title": ["End"], "duration": .5})], size="320x180")
        for k, name in enumerate(shots):
            last, card = (self.shown(out, (30 * k + frame, .05, .1), (30 * k + frame, .95, .9)) for frame in (14, 20))
            with self.subTest(name):
                np.testing.assert_allclose(card, np.array(last) * .45, atol=6)

    def test_a_range_of_mixed_footage_looks_like_the_whole_cut(self):
        fade = {"transition": {"type": "fade", "duration": .2}}
        video = [self.video("sd", "640x480", "smpte170m"), {**self.video("hd", "1280x720", "bt709"), **fade},
                 self.video("unnamed", "1280x720", "bt709", names=False)]
        whole = self.render("whole.mov", video)
        frames = timeline.normalize({"size": "1280x720", "fps": 30, "video": video})["frames"]
        part = self.root / "part.mov"
        render.render_timeline({"size": "1280x720", "fps": 30, "captions": False, "video": video}, part, preview_frames=(frames - 10, frames))
        self.assertRed(self.shown(whole, (frames - 5, .5, .5))[0])
        self.assertRed(self.shown(part, (5, .5, .5))[0])

    def test_stills_and_motion_titles_keep_the_red(self):
        for name, args in {"hd": ("1280x720", "bt709"), "unnamed": ("1280x720", "bt709", False), "sd": ("640x480", "smpte170m")}.items():
            path = self.video(name, *args)["source"]
            for picture in (media.frames(path, [.1])[0][1], media.sheet(path, [(.1, "a")]), media.sheet(path, [(.1, "a"), (.2, "b")])):
                with self.subTest(source=name), Image.open(io.BytesIO(picture)) as im:  # a JPEG reader always assumes BT.601
                    self.assertRed(im.convert("RGB").getpixel((im.width // 8, im.height - 9)), 6)
            self.assertRed(media.output_frame(path, 3, 30, 64, 36, None)[30, 32])
        clip = timeline.normalize({"size": "320x180", "video": [{"title": ["Red"], "motion": {"style": "orbit"}, "background": HEX, "duration": 1}]})["video"][0]
        for output in ("preview", "project"):
            out = self.root / f"{output}.mov"
            kinetic.draw_clip(clip, (320, 180), 30, out, 2, output=output)
            with self.subTest(output=output):
                self.assertRed(self.shown(out, (1, .98, .98))[0])


if __name__ == "__main__":
    unittest.main()
