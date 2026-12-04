"""The optional generator: what it sends, what it saves and records, the limits it keeps, and where its tool shows."""
import base64
import json
import os
import subprocess
import sys
from pathlib import Path
from unittest import mock

from framx import generate as gen, media, runs, timeline
from tests.helpers import IsolatedTestCase, make_video

PNG = subprocess.run([media.ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "color=c=0x3080c0:s=64x96", "-frames:v", "1",
                      "-f", "image2pipe", "-c:v", "png", "-"], capture_output=True, check=True).stdout



class Resp:
    def __init__(self, status=200, body=None, content=b""):
        self.status_code, self._body, self.content = status, body, content
        self.text = json.dumps(body) if body is not None else ""

    def json(self):
        return self._body

    def raise_for_status(self):
        pass


class FakeArk:
    """Ark as the smoke test saw it: pictures come back as a link or base64, a video task runs, then succeeds or fails."""

    def __init__(self, clip: bytes, polls_running=1, fail=None, picture_status=200):
        self.sent, self.clip, self.polls, self.fail, self.picture_status = [], clip, polls_running, fail, picture_status
        self.tasks, self.b64 = {}, False

    def request(self, method, url, json=None, timeout=None, headers=None):
        self.sent.append((method, url.split("/api/v3")[-1], json))
        assert headers["Authorization"] == "Bearer test-key"
        if url.endswith("/images/generations"):
            if self.picture_status != 200:
                return Resp(self.picture_status, {"error": {"code": "InvalidParameter", "message": "bad size"}})
            d = {"b64_json": base64.b64encode(PNG).decode()} if self.b64 else {"url": "https://files.example/p.png"}
            return Resp(200, {"data": [{**d, "output_format": "png"}], "usage": {"generated_images": 1, "output_tokens": 4096}})
        if method == "POST":
            tid = f"cgt-{len(self.tasks) + 1}"
            self.tasks[tid] = {"polls": 0, "body": json}
            return Resp(200, {"id": tid})
        tid = url.rsplit("/", 1)[1]
        t = self.tasks[tid]
        t["polls"] += 1
        body = t["body"]
        if t["polls"] <= self.polls:
            return Resp(200, {"id": tid, "status": "running"})
        if self.fail:
            return Resp(200, {"id": tid, "status": self.fail, "error": {"message": "content policy"}})
        return Resp(200, {"id": tid, "status": "succeeded", "model": body["model"], "duration": body.get("duration", 5),
                          "draft": bool(body.get("draft")), "resolution": body.get("resolution"),
                          "usage": {"completion_tokens": 48437, "total_tokens": 48437},
                          "content": {"video_url": f"https://files.example/{tid}.mp4"}})

    def get(self, url, timeout=None, follow_redirects=True):
        return Resp(200, content=PNG if url.endswith(".png") else self.clip)


class TestGenerate(IsolatedTestCase):

    def setUp(self):
        super().setUp()
        self.env = mock.patch.dict(os.environ, {"FRAMX_GEN_API_KEY": "test-key", "FRAMX_GEN_LIMIT": ""})
        self.env.start()
        self.addCleanup(self.env.stop)
        for k in [k for k in os.environ if k.startswith("FRAMX_GEN_") and k not in ("FRAMX_GEN_API_KEY", "FRAMX_GEN_LIMIT")]:
            del os.environ[k]  # the shell's own generator settings stay out; patch.dict puts them back
        self.folder = self.root / "out" / "material"
        self.clip = make_video(self.media_dir / "shot.mp4", duration=1.0, silent=True).read_bytes()
        self.addCleanup(mock.patch.stopall)
        mock.patch.object(gen, "POLL", 0).start()

    def ark(self, **kw) -> FakeArk:
        fake = FakeArk(self.clip, **kw)
        mock.patch.object(gen.httpx, "request", fake.request).start()
        mock.patch.object(gen.httpx, "get", fake.get).start()
        return fake

    def test_a_picture_is_saved_with_its_record_and_counted(self):
        fake = self.ark()
        cfg = gen.config()
        self.assertEqual(gen.describe(cfg)["host"], "ark.cn-beijing.volces.com")
        self.assertNotIn("test-key", json.dumps(gen.describe(cfg)))
        r = gen.picture(cfg, self.folder, "an open book with a sprout, flat illustration", "1024x1024", transparent=True,
                        name="book card")
        path = Path(r["path"])
        self.assertEqual((path.parent, path.name, path.read_bytes()), (self.folder.resolve(), "book-card.png", PNG))
        _, where, body = fake.sent[0]
        self.assertEqual(where, "/images/generations")
        self.assertEqual({k: body[k] for k in ("model", "size", "watermark", "output_format", "background")},
                         {"model": gen.MODELS["image"], "size": "1024x1024", "watermark": False, "output_format": "png",
                          "background": "transparent"})
        rec = gen.made(path)
        self.assertEqual({k: rec[k] for k in ("how", "ai_generated", "model", "prompt")},
                         {"how": "generate", "ai_generated": True, "model": gen.MODELS["image"],
                          "prompt": "an open book with a sprout, flat illustration"})
        self.assertEqual(rec["usage"]["output_tokens"], 4096)
        self.assertEqual(gen.made_note(path), f"AI-generated with {gen.MODELS['image']}")
        self.assertEqual(gen.usage(self.folder, cfg)["images"], 1)
        self.assertIn("7 pictures and 15 s of video left for this folder", gen.report(r, self.folder, cfg))
        fake.b64 = True  # a picture sent back in the reply itself
        self.assertEqual(Path(gen.picture(cfg, self.folder, "an open book")["path"]).read_bytes(), PNG)

    def test_a_shot_is_made_without_sound_waited_for_and_recorded(self):
        fake = self.ark(polls_running=2)
        cfg = gen.config()
        r = gen.video(cfg, self.folder, "slow push through an empty library at dawn", seconds=5, ratio="9:16")
        method, where, body = fake.sent[0]
        self.assertEqual((method, where), ("POST", "/contents/generations/tasks"))
        self.assertEqual({k: body[k] for k in ("duration", "ratio", "resolution", "generate_audio", "watermark")},
                         {"duration": 5, "ratio": "9:16", "resolution": "720p", "generate_audio": False, "watermark": False})
        self.assertNotIn("draft", body)
        self.assertEqual(Path(r["path"]).read_bytes(), self.clip)
        rec = gen.made(r["path"])
        self.assertEqual((rec["task"], rec["usage"]["completion_tokens"], rec["references"]), ("cgt-1", 48437, []))
        self.assertEqual(gen.usage(self.folder, cfg)["video_seconds"], 5)
        self.assertIn("no sound", gen.report(r, self.folder, cfg))

    def test_a_shot_from_a_picture_takes_its_shape_and_names_it(self):
        fake = self.ark()
        cfg = gen.config()
        first = self.media_dir / "frame.png"
        first.write_bytes(PNG)
        r = gen.video(cfg, self.folder, "the light shifts slowly", seconds=4, ratio="9:16", image=str(first))
        body = fake.sent[0][2]
        self.assertEqual(body["ratio"], "adaptive")  # with a first frame the shot takes its shape
        frame = body["content"][1]
        self.assertEqual((frame["type"], frame["role"]), ("image_url", "first_frame"))
        self.assertEqual(frame["image_url"]["url"], "data:image/png;base64," + base64.b64encode(PNG).decode())
        rec = gen.made(r["path"])
        self.assertEqual(rec["references"], [str(first.resolve())])
        self.assertEqual(rec["request"]["content"][1]["image_url"]["url"], str(first.resolve()))  # not the picture's bytes

    def test_a_draft_and_the_shot_made_from_it_both_count(self):
        fake = self.ark()
        cfg = gen.config()
        d = gen.video(cfg, self.folder, "a quiet street at night", seconds=5, ratio="16:9", draft=True)
        self.assertEqual({k: fake.sent[0][2][k] for k in ("draft", "resolution")}, {"draft": True, "resolution": "480p"})
        self.assertIn("pass from_draft=cgt-1", gen.report(d, self.folder, cfg))
        gen.video(cfg, self.folder, from_draft="cgt-1")
        final = [b for m, w, b in fake.sent if m == "POST"][1]
        self.assertEqual(final["content"], [{"type": "draft_task", "draft_task": {"id": "cgt-1"}}])
        self.assertEqual(final["resolution"], "1080p")
        self.assertNotIn("generate_audio", final)  # Ark refuses it for a draft's finished shot
        self.assertEqual(gen.usage(self.folder, cfg)["video_seconds"], 10)

    def test_limits_per_folder_and_per_day_and_failures_give_back(self):
        os.environ["FRAMX_GEN_LIMIT"] = "images=2,video_seconds=8,daily_images=4"
        fake = self.ark()
        cfg = gen.config()
        self.assertEqual(cfg["limits"]["daily_video_seconds"], gen.LIMITS["daily_video_seconds"])
        gen.picture(cfg, self.folder, "one")
        gen.picture(cfg, self.folder, "two")
        with self.assertRaisesRegex(ValueError, "images 2 used of 2, this asks 1"):
            gen.picture(cfg, self.folder, "three")
        other = self.root / "second" / "material"
        gen.picture(cfg, other, "three")  # another clip's folder has its own book, the day has one for all
        fake.picture_status = 400
        with self.assertRaisesRegex(gen.GenError, "HTTP 400 from ark.cn-beijing.volces.com: InvalidParameter: bad size"):
            gen.picture(cfg, other, "four")
        self.assertEqual((gen.usage(other, cfg)["images"], gen.usage(other, cfg)["daily_images"]), (1, 3))  # given back
        fake.picture_status = 200
        gen.picture(cfg, self.root / "third" / "material", "four")
        with self.assertRaisesRegex(ValueError, "daily images 4 used of 4"):
            gen.picture(cfg, self.root / "fourth" / "material", "five")
        with self.assertRaisesRegex(ValueError, "video seconds 0 used of 8, this asks 10"):
            gen.video(cfg, self.folder, "too long", seconds=10)
        with self.assertRaisesRegex(ValueError, "FRAMX_GEN_LIMIT: 'pictures'"):
            with mock.patch.dict(os.environ, {"FRAMX_GEN_LIMIT": "pictures=3"}):
                gen.config()

    def test_a_shot_still_running_is_fetched_by_its_task_once(self):
        fake = self.ark(polls_running=1)
        cfg = gen.config()
        r = gen.video(cfg, self.folder, "waves on rocks", seconds=6, wait=0)
        self.assertEqual((r["task"], r["status"]), ("cgt-1", "running"))
        self.assertIn("task=cgt-1", gen.report(r, self.folder, cfg))
        got = gen.fetch(cfg, self.folder, "cgt-1")
        self.assertTrue(Path(got["path"]).exists())
        again = gen.fetch(cfg, self.folder, "cgt-1")
        self.assertEqual((again["path"], again["saved_before"]), (got["path"], True))
        self.assertEqual(len([s for s in fake.sent if s[0] == "POST"]), 1)  # never made again
        self.assertEqual(gen.usage(self.folder, cfg)["video_seconds"], 6)  # nor counted again
        with self.assertRaisesRegex(ValueError, "was not started for"):
            gen.fetch(cfg, self.root / "elsewhere", "cgt-1")

    def test_a_shot_that_fails_gives_its_seconds_back(self):
        self.ark(fail="failed")
        cfg = gen.config()
        with self.assertRaisesRegex(gen.GenError, "not made \\(failed\\): content policy; its 5 s were given back"):
            gen.video(cfg, self.folder, "a crowd", seconds=5)
        self.assertEqual(gen.usage(self.folder, cfg)["video_seconds"], 0)
        self.assertEqual(gen.usage(self.folder, cfg)["daily_video_seconds"], 0)
        gen.picture(cfg, self.folder, "a card")
        gen.video(cfg, self.folder, "a quiet sea", seconds=5, wait=0)  # still running: 5 s counted
        with self.assertRaisesRegex(gen.GenError, "was not made"):
            gen.fetch(cfg, self.folder, "cgt-2")
        with self.assertRaisesRegex(gen.GenError, "were given back"):  # fetched again: not given back twice
            gen.fetch(cfg, self.folder, "cgt-2")
        self.assertEqual(gen.usage(self.folder, cfg)["video_seconds"], 0)

    def test_a_shot_whose_wait_breaks_off_names_its_task(self):
        fake = self.ark(polls_running=1)
        cfg = gen.config()
        real = fake.request

        def flaky(method, url, **kw):
            if method == "GET":
                return Resp(503, {"error": {"code": "ServiceUnavailable", "message": "busy"}})
            return real(method, url, **kw)
        gen.httpx.request = flaky
        with self.assertRaisesRegex(gen.GenError, "HTTP 503 .* busy; the shot may still be made: call generate with folder "
                                                  "and task=cgt-1 to fetch it"):
            gen.video(cfg, self.folder, "rain on a window", seconds=5)
        gen.httpx.request = real
        self.assertTrue(Path(gen.fetch(cfg, self.folder, "cgt-1")["path"]).exists())
        self.assertEqual(gen.usage(self.folder, cfg)["video_seconds"], 5)

    def test_two_fetches_of_one_task_save_it_once_and_a_missing_link_names_the_task(self):
        fake = self.ark(polls_running=1)
        cfg = gen.config()
        gen.video(cfg, self.folder, "waves on rocks", seconds=5, wait=0)
        real_get, inner = fake.get, []

        def racing(url, **kw):  # another fetch of the same task saves it while this one downloads
            if not inner:
                inner.append(None)
                inner[0] = gen.fetch(cfg, self.folder, "cgt-1")
            return real_get(url, **kw)
        gen.httpx.get = racing
        outer = gen.fetch(cfg, self.folder, "cgt-1")
        self.assertEqual((outer["path"], outer.get("saved_before")), (inner[0]["path"], True))
        self.assertEqual(len(list(self.folder.glob("*.mp4"))), 1)
        self.assertEqual(len(list(self.folder.glob("*.made.json"))), 1)

        real_request = fake.request

        def no_link(method, url, **kw):
            r = real_request(method, url, **kw)
            if method == "GET" and r._body.get("status") == "succeeded":
                r._body.pop("content")
            return r
        gen.httpx.request = no_link
        with self.assertRaisesRegex(gen.GenError, "task cgt-2 finished but .* sent no link.*task=cgt-2 to fetch it"):
            gen.video(cfg, self.folder, "rain on a window", seconds=5)
        gen.httpx.request = real_request
        self.assertTrue(Path(gen.fetch(cfg, self.folder, "cgt-2")["path"]).exists())

    def test_where_material_came_from_is_measured_with_or_without_a_record(self):
        self.ark()
        cfg = gen.config()
        card = Path(gen.picture(cfg, self.folder, "a title card")["path"])
        found = self.folder / "found.png"
        found.write_bytes(PNG)
        drawn = self.folder / "chart.png"
        drawn.write_bytes(PNG)
        gen.made_path(drawn).write_text(json.dumps({"how": "code", "ai_generated": False, "tool": "a Python script"}))
        n = timeline.normalize({"size": "320x568", "video": [{"image": str(card), "duration": 1}, {"image": str(found), "duration": 1},
                                                             {"image": str(drawn), "duration": 1}]})
        line = gen.provenance(n)
        self.assertIn(f"AI-generated: {card.name} ({gen.MODELS['image']})", line)
        self.assertIn("no record of how they were made or where they came from (write <file>.made.json beside each): found.png",
                      line)
        self.assertNotIn("chart.png", line)
        self.assertEqual(gen.made_note(drawn), "made with a Python script")
        stock = self.folder / "stock.png"  # an agent's own record, its flag written as a string
        stock.write_bytes(PNG)
        gen.made_path(stock).write_text(json.dumps({"how": "download", "ai_generated": "False", "source": "https://example.com/x",
                                                    "license": "free licence"}))
        self.assertEqual(gen.made_note(stock), "downloaded from https://example.com/x, free licence")
        self.assertTrue(gen.ai({"ai_generated": "True"}) and not gen.ai({"ai_generated": "False"}) and not gen.ai(None))
        self.assertIsNone(gen.provenance(timeline.normalize({"size": "320x568", "video": [{"color": "#000000", "duration": 1}]})))

        # a render of them: the app, the export, the check and media all say where each came from
        from framx import capcheck, render, review, server
        from framx.export import export
        out = self.root / "out" / "clip.mp4"
        render.render_timeline({"size": "320x568", "captions": False, "video": [
            {"image": str(card), "duration": 1}, {"image": str(found), "duration": 1}, {"image": str(drawn), "duration": 1}]}, out)
        self.assertEqual([c["made"] for c in review.state(out)["clips"]],
                         [f"AI-generated with {gen.MODELS['image']}", None, "made with a Python script"])
        self.assertIn(f"AI-generated material, with how each was made in the .made.json beside it: {card.name}",
                      " ".join(export(out)["notes"]))
        self.assertIn(line, capcheck.check_video(out, use_cloud=False)["measurements"])
        listed = server.media(str(self.folder))
        self.assertIn(f"{card.name}: picture, 64x96, png, AI-generated with {gen.MODELS['image']}", listed)
        self.assertIn("chart.png: picture, 64x96, png, made with a Python script", listed)

    def test_the_tool_shows_only_with_a_key_and_never_in_a_proposal(self):
        code = ("import asyncio; from framx import server; "
                "print('generate' in [t.name for t in asyncio.run(server.mcp.list_tools())], 'generate' in server.mcp.instructions)")
        env = {k: v for k, v in os.environ.items() if not k.startswith("FRAMX_GEN_")}
        off = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, check=True).stdout.split()
        on = subprocess.run([sys.executable, "-c", code], env={**env, "FRAMX_GEN_API_KEY": "k"}, capture_output=True, text=True,
                            check=True).stdout.split()
        self.assertEqual((off, on), (["False", "False"], ["True", "True"]))
        cmd = runs.command("claude", "claude", "brief", None, self.root, proposal=True)
        self.assertIn("mcp__framx__generate", cmd[cmd.index("--disallowedTools") + 1:])
        self.assertNotIn("mcp__framx__generate", runs.command("claude", "claude", "brief", None, self.root))
        codex = next(x for x in runs.command("codex", "codex", "brief", None, self.root, proposal=True) if "disabled_tools=" in x)
        self.assertIn("generate", json.loads(codex.split("disabled_tools=", 1)[1]))
