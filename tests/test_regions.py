"""Exercise a frame-note correction against the encoded logo, including source-area versus output-box semantics."""
from pathlib import Path
import subprocess

import cv2
import numpy as np

from framx import framing, headless, local_cut, media, review, timeline
from tests.helpers import IsolatedTestCase


def frame(path):
    data = subprocess.check_output([media.ffmpeg(), "-v", "error", "-i", str(path), "-map", "0:v:0",
                                    "-frames:v", "1", "-pix_fmt", "gray", "-f", "rawvideo", "-"])
    return np.frombuffer(data, np.uint8).reshape(720, 1280)


class TestRegion(IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.logo = str(Path(local_cut.SAMPLE / "wordmark.png").resolve())
        self.overlay = {"image": self.logo, "box": [0, 0, 1, 1]}
        self.plan = {"size": "1280x720", "fps": 30, "captions": False,
                     "video": [{"color": "#EEEEEE", "duration": .4}], "overlays": [self.overlay]}

    def test_move_logo_by_four_percent_without_resizing_it(self):
        first, second = self.root / "Launch.mp4", self.root / "Revision.mp4"
        version = headless.edit_video(first, timeline=self.plan, check="media")["version"]
        marks = {"version": version, "frames": [{"frame": 5, "point": [.26, .46]}]}
        read = headless.prepare_edit(first, marks=marks)
        self.assertEqual(read["marks"]["frames"][0]["overlays"], [0])
        options = {"region": [0, .04, 1, .96], "box": [0, 0, 1, .96]}
        read["timeline"]["overlays"][0].update(options)
        headless.edit_video(second, timeline=read["timeline"], base=first, version=version, check="media")
        x, y, w, h = 80, 222, 343, 223
        patch = frame(first)[y:y+h, x:x+w]
        scores = cv2.matchTemplate(frame(second), patch, cv2.TM_CCOEFF_NORMED)
        _, confidence, _, position = cv2.minMaxLoc(scores)
        self.assertEqual(position, (x, y - round(720*.04)))
        self.assertGreater(confidence, .99)
        self.assertEqual(review.state(second)["overlays"][0]["region"], options["region"])
        adjusted = headless.prepare_edit(second)["timeline"]
        # Starting a new delivery from this version must not apply the crop twice.
        for src in (self.plan, adjusted):
            via_layout = framing.adapt(src, "1280x720", "pad", {"overlays":{"0":options}})
            direct = timeline.normalize(adjusted)["overlays"]
            self.assertEqual(timeline.normalize(via_layout)["overlays"], direct)
            self.assertEqual(direct[0]["filters"].count("crop="), 1)

    def test_area_is_after_filters_and_before_fitting(self):
        clip = {"image": self.logo, "duration": .5, "region": [.2, 0, .6, 1], "filters": "hflip"}
        normalized = timeline.normalize({"size": "640x360", "captions": False, "video": [clip]})
        self.assertTrue(normalized["video"][0]["filters"].startswith("hflip,crop=iw*0.60000000:ih*1.00000000:iw*0.20000000"))
        self.assertEqual(clip["filters"], "hflip")
        for bad in (None, {}, [.5, 0, 1, 1], [0, .1, 1, 1], [0, 0, False, 1], [0, 0, .001, 1]):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "region"):
                timeline.normalize({"size":"640x360", "video": [{**clip, "region": bad}]})

    def test_region_rejected_anywhere_it_would_be_ignored(self):
        region = [0, 0, .5, .4]
        for changes in ({"video":[{"title":["Here"], "duration":1, "region":region}]},
                        {"overlays":[{"text":"abc", "region":region}]}, {"region":region},
                        {"audio":[{"source":self.logo, "region":region}]}):
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, "region"):
                timeline.normalize({**self.plan, **changes})
