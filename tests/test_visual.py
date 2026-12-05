"""Search by what shots show (the optional extra visual): the MLX port's vectors against the publisher's, and the
part of search it adds, on clips made here, for one video and for a folder.

The reference vectors in fixtures/siglip2-reference.npz come from the publisher's implementation (transformers and
torch at 32 bits) for the pictures and queries below. To make them again, in an environment that has those two:
python -m tests.test_visual --reference
"""
import asyncio
import json
import subprocess
import sys
import unittest
from pathlib import Path

import numpy as np
from mcp import Client

from framx import edit, media, server, visual
from tests.helpers import IsolatedTestCase, make_index

FIXTURE = Path(__file__).parent / "fixtures" / "siglip2-reference.npz"
QUERIES = ["a sunny landscape with a green field", "a red square", "black and white stripes", "a chessboard",
           "television colour bars", "一个黄色的笑脸", "夜空中的星星和月亮", "海上的日落"]
NEEDS = "needs the optional extra visual: pip install 'framx[visual]'"


def pictures() -> list[np.ndarray]:
    """One picture for each query, drawn with numpy alone so that it is the same on every machine."""
    n = visual.SIZE
    yi, xi = np.mgrid[0:n, 0:n]
    y, x = (yi + 0.5) / n, (xi + 0.5) / n

    def paint(base, *layers):
        out = np.empty((n, n, 3))
        out[:] = base
        for mask, colour in layers:
            out[mask] = colour
        return np.clip(np.rint(out), 0, 255).astype(np.uint8)

    def disc(cx, cy, r):
        return np.hypot(x - cx, y - cy) < r
    bars = [(191, 191, 191), (191, 191, 0), (0, 191, 191), (0, 191, 0), (191, 0, 191), (191, 0, 0), (0, 0, 191)]
    ring = np.hypot(x - 0.5, y - 0.5)
    return [
        paint(np.stack([70 + 110 * y, 130 + 80 * y, 220 + 20 * y], -1), (y > 0.62, (60, 140, 60)),
              (disc(0.72, 0.25, 0.09), (255, 220, 60))),
        paint((255, 255, 255), ((abs(x - 0.5) < 0.2) & (abs(y - 0.5) < 0.2), (220, 30, 30))),
        paint((0, 0, 0), ((xi // 16) % 2 == 0, (255, 255, 255))),
        paint((0, 0, 0), ((xi // 32 + yi // 32) % 2 == 0, (255, 255, 255))),
        paint((0, 0, 0), *[(xi * 7 // n == k, c) for k, c in enumerate(bars)]),
        paint((170, 210, 240), (disc(0.5, 0.5, 0.4), (250, 210, 40)),
              (disc(0.37, 0.38, 0.05) | disc(0.63, 0.38, 0.05) | ((ring > 0.2) & (ring < 0.26) & (y > 0.6)), (30, 30, 30))),
        paint((10, 15, 40), (((xi * 73 + yi * 151) % 211 == 0) & ((xi * 37 + yi * 17) % 5 == 0), (255, 255, 255)),
              (disc(0.75, 0.25, 0.1) & ~disc(0.79, 0.22, 0.09), (240, 240, 200))),
        paint(np.stack([90 + 160 * y, 40 + 80 * y, 110 - 70 * y], -1), (y > 0.65, (20, 30, 60)),
              (disc(0.5, 0.65, 0.12) & (y <= 0.65), (255, 200, 80))),
    ]


def clip(path: Path, pics: list[np.ndarray]) -> edit.Index:
    """A clip that holds each picture for a second, indexed with one shot per picture and no vectors yet, as framx
    indexed videos before the extra."""
    subprocess.run([media.ffmpeg(), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s",
                    f"{visual.SIZE}x{visual.SIZE}", "-r", "1", "-i", "-", "-r", "25", "-c:v", "libx264", "-crf", "18",
                    "-pix_fmt", "yuv420p", str(path)], input=b"".join(p.tobytes() for p in pics), check=True)
    return make_index(path, [], [{"i": k, "s": float(k), "e": float(k + 1)} for k in range(len(pics))])


@unittest.skipUnless(visual.available(), NEEDS)
class TestParity(IsolatedTestCase):
    def test_vectors_match_the_publishers(self):
        ref = np.load(FIXTURE)
        for name, got, want in (("pictures", visual.embed_images(pictures()), ref["images"]),
                                ("queries", visual.embed_text(QUERIES), ref["texts"])):
            want = want.astype(np.float32)
            cos = np.sum(got * want, axis=1) / np.linalg.norm(want, axis=1)
            with self.subTest(name):
                self.assertGreaterEqual(cos.mean(), 0.999)
                self.assertGreaterEqual(cos.min(), 0.99)


@unittest.skipUnless(visual.available(), NEEDS)
class TestSearch(IsolatedTestCase):
    HEAD = "shots that look like the query (an image-text model, best first):"

    def search(self, video, query) -> str:
        async def run():
            async with Client(server.mcp) as client:
                return (await client.call_tool("search", {"video": str(video), "query": query})).content[0].text
        return asyncio.run(run())

    def looks(self, text) -> list[str]:
        rest = text.split("\n")[text.split("\n").index(self.HEAD) + 1:]
        return rest[:rest.index("")] if "" in rest else rest

    def test_an_older_index_gains_its_vectors_on_first_search(self):
        pics = pictures()
        idx = clip(self.media_dir / "a.mp4", [pics[1], pics[2], pics[5]])  # red square, stripes, smiley
        self.assertFalse((idx.dir / "visual.npy").exists())
        self.assertTrue(self.looks(self.search(idx.source, "a red square"))[0].startswith(
            "shot 0 [0.00-1.00], closest frame at 0.50 (score "))
        record = json.loads((idx.dir / "visual.json").read_text())
        self.assertEqual(record["keyframes"], [[0, 0.5], [1, 1.5], [2, 2.5]])
        self.assertEqual([record[k] for k in ("model", "revision", "bits")], [visual.MODEL, visual.REVISION, visual.BITS])
        vectors = np.load(idx.dir / "visual.npy")
        self.assertEqual((vectors.shape, vectors.dtype), ((3, visual.WIDTH), np.float16))
        self.assertTrue(self.looks(self.search(idx.source, "一个黄色的笑脸"))[0].startswith("shot 2 "))

    def test_a_moment_without_a_picture_is_left_out(self):
        path, pics = self.media_dir / "tail.mp4", pictures()
        subprocess.run([media.ffmpeg(), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s",
                        f"{visual.SIZE}x{visual.SIZE}", "-r", "1", "-i", "-", "-f", "lavfi", "-t", "8", "-i", "sine",
                        "-r", "25", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(path)],
                       input=b"".join(p.tobytes() for p in pics[:3]), check=True)
        idx = make_index(path, [])  # one shot over the whole file, as when no cut is found: 3 s of picture, 8 s of sound
        self.assertIn(self.HEAD, self.search(path, "a red square"))
        kept = json.loads((idx.dir / "visual.json").read_text())["keyframes"]
        e = idx.shots[0]["e"]  # 15% has a picture, 50% the last one 2 s before it, 85% none within 2 s
        self.assertEqual(kept, [[0, round(0.15 * e, 3)], [0, round(0.5 * e, 3)]])
        self.assertEqual(np.load(idx.dir / "visual.npy").shape, (2, visual.WIDTH))

    def test_a_folder_ranks_the_shots_of_all_its_videos_in_one_list(self):
        pics = pictures()
        clip(self.media_dir / "a.mp4", [pics[1], pics[2]])  # red square, stripes
        clip(self.media_dir / "b.mp4", [pics[5], pics[3]])  # smiley, chessboard
        (self.media_dir / "c.mp4").write_bytes((self.media_dir / "a.mp4").read_bytes())  # not indexed
        text = self.search(self.media_dir, "a yellow smiley face")
        shots = self.looks(text)
        self.assertTrue(shots[0].startswith("b.mp4 shot 0 [0.00-1.00], closest frame at 0.50 "))
        self.assertEqual(sorted(line.split()[0] for line in shots), ["a.mp4", "a.mp4", "b.mp4", "b.mp4"])
        self.assertTrue(text.endswith("not indexed, so not searched: c.mp4"))


def make_reference():
    """Write FIXTURE with the publisher's implementation, as eval/retrieval_bench.py runs it."""
    from PIL import Image

    from eval.retrieval_bench import Model
    model = Model(visual.MODEL, visual.REVISION)
    inputs = model.processor(images=[Image.fromarray(p) for p in pictures()], return_tensors="pt").to(model.device)
    with model.torch.no_grad():
        images = model._unit(model.model.get_image_features(**inputs))
    np.savez(FIXTURE, images=images.astype(np.float16), texts=model.texts(QUERIES).astype(np.float16))


if __name__ == "__main__":
    make_reference() if sys.argv[1:] == ["--reference"] else unittest.main()
