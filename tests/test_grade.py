"""Measure the picture and revisit clip treatments across fresh edits."""
import itertools
import os
from pathlib import Path
import subprocess

import numpy as np

from framx import capcheck, grade, headless, media, render, review, timeline
from tests.helpers import IsolatedTestCase, make_video


def cube(path, rotate=False):
    rows = ["TITLE \"Test\"", "LUT_3D_SIZE 2", "DOMAIN_MIN 0 0 0", "DOMAIN_MAX 1 1 1"]
    for b,g,r in itertools.product(range(2), repeat=3):
        values = (b,r,g) if rotate else (r,g,b)
        rows.append(" ".join(map(str,values)))
    path.write_text("\n".join(rows)+"\n")


def first_frame(path):
    raw = subprocess.check_output([media.ffmpeg(), "-v","error","-i",str(path),"-frames:v","1","-f","rawvideo",
                                   "-pix_fmt","rgb24","-"])
    return np.frombuffer(raw,np.uint8).reshape(180,320,3)


def jitter(path):
    # A stationary textured scene, with small camera translations on both axes.
    rng = np.random.default_rng(410)
    tile = rng.integers(0,256,size=(60,100),dtype=np.uint8).repeat(4,0).repeat(4,1)
    tile[112:128,192:208] = 255
    raw = bytearray()
    for dx,dy in rng.integers(-5,6,size=(45,2)):
        raw.extend(tile[30+dy:210+dy,40+dx:360+dx].tobytes())
    subprocess.run([media.ffmpeg(), "-v","error","-f","rawvideo","-pix_fmt","gray","-s","320x180","-r","30",
                    "-i","-","-c:v","libx264","-crf","12","-pix_fmt","yuv420p",str(path)],input=raw,check=True)


def motion(path):
    raw = subprocess.check_output([media.ffmpeg(), "-v","error","-i",str(path),"-f","rawvideo","-pix_fmt","gray","-"])
    frames = np.frombuffer(raw,np.uint8).reshape(-1,180,320)
    # Phase correlation on an interior crop, ignoring mirrored edges and the initial frame.
    spectrum = np.fft.rfft2(frames[1:,24:-24,24:-24].astype(float))
    cross = spectrum[1:]*np.conj(spectrum[:-1])
    peak = np.fft.irfft2(cross/np.maximum(1e-9,np.abs(cross)))
    h,w = peak.shape[1:]
    y,x = np.unravel_index(np.argmax(peak.reshape(len(peak),-1),axis=1),(h,w))
    mean = float(np.mean(np.hypot(np.minimum(x,w-x),np.minimum(y,h-y))))
    return len(frames),mean


class ClipGrade(IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.table = self.root/"秋 'a,b' [x]; gamma=.CUBE"
        self.movie = self.root/"in.mp4"
        self.out = self.root/"grade.mp4"

    def test_colour_table_survives_revision_and_cannot_inject_filter_syntax(self):
        make_video(self.movie, duration=1.5, size="320x180")
        cube(self.table, True)
        delivered = headless.edit_video(self.out,video=self.movie,look={"lut":str(self.table)}, check="media")
        self.assertTrue(delivered["same_audio_packets"])
        before, after = first_frame(self.movie)[0:12,0:12].mean((0,1)), first_frame(self.out)[0:12,0:12].mean((0,1))
        np.testing.assert_allclose(after,before[[2,0,1]],atol=5)
        request = headless.prepare_edit(self.out)["timeline"]
        n = timeline.normalize(request)
        self.assertEqual(n["video"][0]["lut"]["kind"],"lut3d")
        self.assertEqual(Path(request["video"][0]["look"]["lut"]),self.table.resolve())
        with self.subTest(graph=True):
            _, filters = render.graph(n)
            self.assertIn("lut3d=file=colour-",filters)
            self.assertNotIn("gamma=",filters)
            self.assertNotIn(self.table.name,filters)
        revised = self.root/"revised.mp4"
        headless.edit_video(revised, video=self.out, look={"contrast":1.1},check="media")
        self.assertEqual(headless.prepare_edit(revised)["timeline"]["video"][0]["look"],
                         {"contrast":1.1,"lut":str(self.table.resolve())})
        rec = review.record(self.out)
        stat = self.table.stat()
        cube(self.table, False)
        os.utime(self.table,ns=(stat.st_atime_ns,stat.st_mtime_ns))
        self.assertEqual(capcheck.changed_since(n,rec["rendered_at"]),self.table.name)
        with self.assertRaisesRegex(ValueError,"changed"):
            headless.revision_guard(self.out,rec)()
        with self.assertRaisesRegex(ValueError,"changed"):
            grade.filters(n["video"][0], self.root)
        newer = timeline.normalize(request)
        self.assertNotEqual(render.frame_layout(n, ([],render.caption_look(n)))["streams"]["picture"],
                            render.frame_layout(newer, ([],render.caption_look(newer)))["streams"]["picture"])

    def test_tone_curve_and_invalid_cube(self):
        make_video(self.movie,duration=.8,size="320x180")
        self.table.write_text("LUT_1D_SIZE 2\n1 1 1\n0 0 0\n")
        request = {"video":[{"source":str(self.movie),"look":{"lut":str(self.table)}}]}
        headless.edit_video(self.out,timeline=request,check="media")
        np.testing.assert_allclose(first_frame(self.out)[4,4].astype(int),255-first_frame(self.movie)[4,4],atol=6)
        for raw in ("invalid", "LUT_3D_SIZE 2\n0 0 0\n", "LUT_1D_SIZE 2\n1 1 1\n0 0 nan\n"):
            with self.subTest(raw=raw), self.assertRaisesRegex(ValueError,"look.lut"):
                self.table.write_text(raw)
                timeline.normalize(request)
        for bad in (False,"other.txt",str(self.root/"missing.cube")):
            with self.subTest(path=bad), self.assertRaisesRegex(ValueError,"look.lut"):
                timeline.normalize({"video":[{"source":str(self.movie),"look":{"lut":bad}}]})

    def test_stabilize_preserves_clock_and_reduces_shake(self):
        jitter(self.movie)
        result = headless.edit_video(self.out,video=self.movie,stabilize=True,check="media")
        count, before = motion(self.movie)
        frames, after = motion(self.out)
        self.assertEqual((count,frames,result["frames"]),(45,45,45))
        self.assertGreater(before,3)
        self.assertLess(after,.15*before)
        request = headless.prepare_edit(self.out)["timeline"]
        self.assertTrue(request["video"][0]["stabilize"])
        self.assertNotIn("filters",request["video"][0])
        self.assertEqual(timeline.normalize(request)["video"][0]["stabilize"],[0,1.5,1])
        with self.assertRaisesRegex(ValueError,"stabilize"):
            timeline.normalize({"video":[{"source":str(self.movie),"at":0,"duration":1,"stabilize":True}]})
        with self.assertRaisesRegex(ValueError,"stabilize"):
            timeline.normalize({"video":[{"source":str(self.movie)}],
                                "overlays":[{"source":str(self.movie),"start":0,"end":1,"stabilize":True}]})
