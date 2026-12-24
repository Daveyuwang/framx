"""The optional generator: what it sends, what it saves and records, the limits it keeps, and where its tool shows."""
import base64
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs

import httpx
from PIL import Image

from framx import generate as gen, media, runs, timeline
from tests.helpers import IsolatedTestCase, make_video


def png(size: str) -> bytes:
    return subprocess.run([media.ffmpeg(), "-v", "error", "-f", "lavfi", "-i", f"color=c=0x3080c0:s={size}", "-frames:v", "1",
                           "-f", "image2pipe", "-c:v", "png", "-"], capture_output=True, check=True).stdout


PNG, FRAME = png("64x96"), png("320x480")  # a shot's input picture has sides of 300 px or more



class Resp:
    def __init__(self, status=200, body=None, content=b""):
        self.status_code, self._body, self.content = status, body, content
        self.text = json.dumps(body) if body is not None else ""

    def json(self):
        return self._body

    def raise_for_status(self):
        pass


class FakeArk:
    """Ark as the smoke test and the real task list saw it: pictures come back as a link or base64, a video task runs,
    then succeeds or fails, and the list shows tasks newest first. lost="before" drops a request before the provider
    acts on it, lost="after" once it has: either way no reply comes. A shot asked with sound comes as the sound clip."""

    def __init__(self, clip: bytes, polls_running=1, fail=None, picture_status=200, sound: bytes | None = None):
        self.sent, self.clip, self.polls, self.fail, self.picture_status = [], clip, polls_running, fail, picture_status
        self.tasks, self.b64, self.lost, self.sound = {}, False, None, sound

    def made_elsewhere(self, **body) -> str:
        """A task another tool started with the same key, now."""
        tid = f"cgt-{len(self.tasks) + 1}"
        self.tasks[tid] = {"polls": 0, "created_at": int(time.time()),
                           "body": {"model": gen.MODELS["video"], "duration": 5, "resolution": "720p", **body}}
        return tid

    def request(self, method, url, json=None, timeout=None, headers=None):
        where = url.split("/api/v3")[-1]
        self.sent.append((method, where, json))
        assert headers["Authorization"] == "Bearer test-key"
        if url.endswith("/images/generations"):
            if self.lost:
                raise httpx.ReadTimeout("The read operation timed out")
            if self.picture_status != 200:
                return Resp(self.picture_status, {"error": {"code": "InvalidParameter", "message": "bad size"}})
            d = {"b64_json": base64.b64encode(PNG).decode()} if self.b64 else {"url": "https://files.example/p.png"}
            return Resp(200, {"data": [{**d, "output_format": "png"}], "usage": {"generated_images": 1, "output_tokens": 4096}})
        if method == "POST":
            if self.lost == "before":
                raise httpx.ReadTimeout("The read operation timed out")
            tid = f"cgt-{len(self.tasks) + 1}"
            self.tasks[tid] = {"polls": 0, "body": json, "created_at": int(time.time())}
            if self.lost == "after":
                raise httpx.ReadTimeout("The read operation timed out")
            return Resp(200, {"id": tid})
        path, _, query = where.partition("?")
        if path == "/contents/generations/tasks":
            q = parse_qs(query)
            listed = sorted(([{"id": tid, "model": t["body"]["model"], "status": "running", "created_at": t["created_at"],
                               "duration": t["body"].get("duration"), "resolution": t["body"].get("resolution"),
                               "ratio": t["body"].get("ratio"), "draft": bool(t["body"].get("draft")),
                               "generate_audio": t["body"].get("generate_audio", True),
                               **{"draft_task_id": c["draft_task"]["id"] for c in t["body"].get("content") or []
                                  if c.get("type") == "draft_task"}}
                              for tid, t in reversed(self.tasks.items()) if t["body"]["model"] == q["filter.model"][0]]),
                            key=lambda t: -t["created_at"])
            page, size = int(q["page_num"][0]), int(q["page_size"][0])
            return Resp(200, {"items": listed[(page - 1) * size:page * size], "total": len(listed)})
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
        if url.endswith(".png"):
            return Resp(200, content=PNG)
        body = self.tasks[url.rsplit("/", 1)[1].removesuffix(".mp4")]["body"]
        return Resp(200, content=self.sound if self.sound and body.get("generate_audio") else self.clip)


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
        first.write_bytes(FRAME)
        r = gen.video(cfg, self.folder, "the light shifts slowly", seconds=4, ratio="9:16", image=str(first))
        body = fake.sent[0][2]
        self.assertEqual(body["ratio"], "adaptive")  # with a first frame the shot takes its shape
        frame = body["content"][1]
        self.assertEqual((frame["type"], frame["role"]), ("image_url", "first_frame"))
        self.assertEqual(frame["image_url"]["url"], "data:image/png;base64," + base64.b64encode(FRAME).decode())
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
        elsewhere = self.root / "out" / "finals"  # a finished shot for another folder, the draft's prompt given again
        r = gen.video(cfg, elsewhere, "a quiet street at night", from_draft="cgt-1", resolution="4k")
        self.assertEqual(gen.made(r["path"])["prompt"], "a quiet street at night")
        with self.assertRaisesRegex(ValueError, "keeps the draft's prompt: for another prompt, make a new draft"):
            gen.video(cfg, elsewhere, "a busy street", from_draft="cgt-1")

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

    def picture(self, name: str, w: int, h: int, alpha: bool = False) -> Path:
        path = self.media_dir / name
        Image.new("RGBA" if alpha else "RGB", (w, h), (200, 120, 40, 0) if alpha else (200, 120, 40)).save(path)
        return path

    def posts(self, fake) -> int:
        return len([s for s in fake.sent if s[0] == "POST" and s[1] == "/contents/generations/tasks"])

    def test_each_control_puts_its_fields_into_the_request_and_its_inputs_into_the_record(self):
        os.environ["FRAMX_GEN_LIMIT"] = "video_seconds=60,daily_video_seconds=60"
        os.environ["FRAMX_GEN_EXTRA"] = '{"image": {"response_format": "b64_json"}, "video": {"seed": 7}}'
        fake = self.ark(sound=make_video(self.media_dir / "tone.mp4", duration=1.0).read_bytes())
        cfg = gen.config()
        a, b, c = self.picture("a.png", 320, 480), self.picture("b.png", 320, 480), self.picture("c.png", 400, 400)
        gen.picture(cfg, self.folder, "the same desk at night", "1280x720", references=[str(a)])
        body = fake.sent[-1][2]
        self.assertEqual((body["image"], body["size"]), (gen.data_url(a), "1280x720"))  # one picture is sent as a string
        two = gen.picture(cfg, self.folder, "a paper star in the same style", transparent=True, references=[str(a), str(b)])
        body = fake.sent[-1][2]
        self.assertEqual(body["image"], [gen.data_url(a), gen.data_url(b)])
        self.assertEqual((body["background"], body["output_format"]), ("transparent", "png"))
        rec = gen.made(two["path"])
        paths = [str(a.resolve()), str(b.resolve())]
        self.assertEqual(rec["inputs"], [{"role": "reference", "path": p} for p in paths])
        self.assertEqual((rec["references"], rec["request"]["image"]), (paths, paths))  # the paths, not the pictures' bytes

        shot = gen.video(cfg, self.folder, "the drawing fills in", seconds=5, ratio="16:9", image=str(a), last_image=str(b),
                         audio=True)
        body = [s for s in fake.sent if s[0] == "POST" and s[1].endswith("/tasks")][-1][2]
        self.assertEqual([(x["role"], x["image_url"]["url"]) for x in body["content"][1:]],
                         [("first_frame", gen.data_url(a)), ("last_frame", gen.data_url(b))])
        self.assertEqual((body["ratio"], body["generate_audio"], body["seed"]), ("adaptive", True, 7))
        rec = gen.made(shot["path"])
        self.assertEqual(rec["request"]["seed"], 7)  # the record holds the request as sent, further options included
        self.assertEqual(rec["inputs"], [{"role": "first_frame", "path": paths[0]}, {"role": "last_frame", "path": paths[1]}])
        self.assertEqual(rec["references"], paths)
        self.assertEqual([x["image_url"]["url"] for x in rec["request"]["content"][1:]], paths)
        self.assertTrue(rec["sound"])
        self.assertIn("with sound", gen.report(shot, self.folder, cfg))

        ref = gen.video(cfg, self.folder, "a child draws at the desk", seconds=4, ratio="16:9",
                        references=[str(a), str(b), str(c)])
        body = [s for s in fake.sent if s[0] == "POST" and s[1].endswith("/tasks")][-1][2]
        self.assertEqual([x["role"] for x in body["content"][1:]], ["reference_image"] * 3)
        self.assertEqual((body["ratio"], body["generate_audio"]), ("16:9", False))
        rec = gen.made(ref["path"])
        self.assertEqual(rec["inputs"], [{"role": "reference", "path": str(p.resolve())} for p in (a, b, c)])
        self.assertFalse(rec["sound"])  # the clip's sound track is silent
        self.assertIn("no sound", gen.report(ref, self.folder, cfg))

        newer = dict(cfg, video_model="doubao-seedance-3-0-270101")  # a model framx does not know: sent as asked
        tiny = self.media_dir / "tiny.png"
        tiny.write_bytes(PNG)
        r = gen.video(newer, self.folder, "a long take", seconds=40, image=str(tiny))
        body = [s for s in fake.sent if s[0] == "POST" and s[1].endswith("/tasks")][-1][2]
        self.assertEqual((body["model"], body["duration"]), ("doubao-seedance-3-0-270101", 40))
        self.assertIn("framx does not know doubao-seedance-3-0-270101, so it sent the request as asked",
                      gen.report(r, self.folder, cfg))

    def test_what_a_model_cannot_take_is_refused_before_anything_is_counted_or_sent(self):
        fake = self.ark()
        cfg = gen.config()
        gen.picture(cfg, self.folder, "a card")
        draft = gen.video(cfg, self.folder, "a quiet street", seconds=4, draft=True)["task"]
        ledger = (self.folder / gen.LEDGER).read_bytes()
        sent = list(fake.sent)
        ok, alpha = self.picture("ok.png", 320, 480), self.picture("alpha.png", 320, 480, alpha=True)
        tiny, flat = self.picture("tiny.png", 10, 10), self.picture("flat.png", 1000, 40)
        wide = self.picture("wide.png", 3000, 300)
        notes = self.media_dir / "notes.png"
        notes.write_text("not a picture")
        pro, old = dict(cfg, image_model="doubao-seedream-5-0-pro-260628"), dict(cfg, image_model="doubao-seedream-4-0-260415")
        flash, older = dict(cfg, video_model="doubao-seedance-2-5-flash-261115"), dict(cfg, video_model="doubao-seedance-2-0-260128")
        folder = self.folder
        cases = [
            ("references: doubao-seedream-5-5-261028 takes up to 10 pictures, not 11",
             lambda: gen.picture(cfg, folder, "x", references=[str(ok)] * 11)),
            ("references: doubao-seedream-4-0-260415 takes up to 14 pictures, not 15",
             lambda: gen.picture(old, folder, "x", references=[str(ok)] * 15)),
            ("size 512x512: doubao-seedream-5-5-261028 makes 1K, 1.5K, 2K, or WIDTHxHEIGHT of 921,600 to 8,294,400 pixels",
             lambda: gen.picture(cfg, folder, "x", "512x512")),
            ("size 4K: doubao-seedream-5-5-261028 makes 1K, 1.5K, 2K", lambda: gen.picture(cfg, folder, "x", "4K")),
            ("size 2560x1920: doubao-seedream-5-0-pro-260628 makes .* 921,600 to 4,624,220 pixels",
             lambda: gen.picture(pro, folder, "x", "2560x1920")),
            ("transparent: doubao-seedream-4-0-260415 makes no transparent pictures; doubao-seedream-5-5-261028 does",
             lambda: gen.picture(old, folder, "x", transparent=True)),
            ("transparent: doubao-seedream-5-0-pro-260628 makes a transparent picture only from one reference picture that "
             "is transparent itself", lambda: gen.picture(pro, folder, "x", transparent=True, references=[str(ok)])),
            ("transparent: doubao-seedream-5-0-pro-260628", lambda: gen.picture(pro, folder, "x", transparent=True)),
            ("references: tiny.png is 10x10; doubao-seedream-5-5-261028 takes pictures with sides of at least 15 pixels",
             lambda: gen.picture(cfg, folder, "x", references=[str(tiny)])),
            ("references: flat.png is 1000x40, 25 times as wide as high; doubao-seedream-5-5-261028 takes 0.0625 to 16 times",
             lambda: gen.picture(cfg, folder, "x", references=[str(flat)])),
            ("references: notes.png is not a picture framx can read",
             lambda: gen.picture(cfg, folder, "x", references=[str(notes)])),
            ("references: .*missing.png does not exist",
             lambda: gen.picture(cfg, folder, "x", references=[str(self.media_dir / "missing.png")])),
            ("last_image: give image too, the picture the shot starts on",
             lambda: gen.video(cfg, folder, "x", last_image=str(ok))),
            ("references: a shot takes reference pictures or a first \\(and last\\) frame, not both",
             lambda: gen.video(cfg, folder, "x", image=str(ok), references=[str(alpha)])),
            ("references: doubao-seedance-2-5-260628 takes up to 30 pictures, not 31",
             lambda: gen.video(cfg, folder, "x", references=[str(ok)] * 31)),
            ("references: doubao-seedance-2-5-flash-261115 takes up to 10 pictures, not 11",
             lambda: gen.video(flash, folder, "x", references=[str(ok)] * 11)),
            ("image: tiny.png is 10x10; doubao-seedance-2-5-260628 takes pictures with sides of 300 to 6000 pixels",
             lambda: gen.video(cfg, folder, "x", image=str(tiny))),
            ("last_image: wide.png is 3000x300, 10 times as wide as high; doubao-seedance-2-5-260628 takes 0.4 to 2.5 times",
             lambda: gen.video(cfg, folder, "x", image=str(ok), last_image=str(wide))),
            ("seconds: doubao-seedance-2-5-260628 makes shots of 4 to 30 s", lambda: gen.video(cfg, folder, "x", seconds=31)),
            ("seconds: doubao-seedance-2-0-260128 makes shots of 4 to 15 s", lambda: gen.video(older, folder, "x", seconds=20)),
            ("resolution 1080p: doubao-seedance-2-5-flash-261115 makes 480p, 720p",
             lambda: gen.video(flash, folder, "x", resolution="1080p")),
            ("ratio 2:1: give one of 16:9", lambda: gen.video(cfg, folder, "x", ratio="2:1")),
            ("draft: doubao-seedance-2-5-flash-261115 makes no drafts; doubao-seedance-2-5-260628 does",
             lambda: gen.video(flash, folder, "x", draft=True)),
            ("audio: framx makes drafts without sound", lambda: gen.video(cfg, folder, "x", draft=True, audio=True)),
            ("audio: a draft's finished shot keeps the draft's sound",
             lambda: gen.video(cfg, folder, from_draft=draft, audio=True)),
            ("from_draft: the finished shot keeps the draft's prompt, pictures, length and shape",
             lambda: gen.video(cfg, folder, from_draft=draft, references=[str(ok)])),
            ("resolution 720p: a draft's finished shot is 1080p or 4k",
             lambda: gen.video(cfg, folder, from_draft=draft, resolution="720p")),
            ("from_draft: the finished shot keeps the draft's prompt, pictures, length and shape",
             lambda: gen.video(cfg, folder, from_draft=draft, ratio="9:16")),
            ("from_draft: the finished shot keeps the draft's prompt: for another prompt, make a new draft",
             lambda: gen.video(cfg, folder, "a new idea", from_draft=draft)),
            ("transparent: doubao-seedream-4-0-20260415 makes no transparent pictures",
             lambda: gen.picture(dict(cfg, image_model="doubao-seedream-4-0-20260415"), folder, "x", transparent=True)),
        ]
        for message, call in cases:
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                call()
        with mock.patch.object(gen, "REQUEST_MB", 0.0001), self.assertRaisesRegex(
                ValueError, "the pictures come to 0 MB as sent, and ark.cn-beijing.volces.com takes a request of up to 0.0001 MB"):
            gen.video(cfg, folder, "x", references=[str(ok)])
        with mock.patch.object(gen, "PICTURE_MB", ok.stat().st_size / 1e6), self.assertRaisesRegex(
                ValueError, "image: ok.png is 0.0 MB; doubao-seedance-2-5-260628 takes pictures under"):
            gen.video(cfg, folder, "x", image=str(ok))  # a shot's pictures must be under the size, a picture's up to it
        for extra, kind, keys in (('{"video": {"duration": 30, "seed": 7}}', "video", "duration"),
                                  ('{"image": {"sequential_image_generation": "auto", "model": "m"}}', "image",
                                   "model, sequential_image_generation")):
            with mock.patch.dict(os.environ, {"FRAMX_GEN_EXTRA": extra}), self.assertRaisesRegex(
                    ValueError, f"FRAMX_GEN_EXTRA: the {kind} options {keys} come from generate's own parameters"):
                gen.config()
        self.assertEqual((self.folder / gen.LEDGER).read_bytes(), ledger)  # nothing counted
        self.assertEqual(fake.sent, sent)  # and nothing sent

    def test_a_shot_request_with_no_reply_keeps_its_seconds_and_its_task_is_taken_over(self):
        fake = self.ark()
        cfg = gen.config()
        gen.video(cfg, self.root / "second" / "material", "a shot in another folder", seconds=4)  # cgt-1: framx knows it
        fake.lost = "after"  # the provider makes the task, and its reply never comes
        with self.assertRaisesRegex(gen.GenError, "no reply from ark.cn-beijing.volces.com \\(ReadTimeout: The read operation "
                                                  "timed out\\) after the shot request went out: the provider may be making "
                                                  "the shot, so its 5 s stay counted"):
            gen.video(cfg, self.folder, "rain on a window", seconds=5)
        pending = json.loads((self.folder / gen.LEDGER).read_text())["pending"]
        self.assertEqual((pending["model"], pending["seconds"], pending["request"]["duration"], pending["prompt"]),
                         (gen.MODELS["video"], 5, 5, "rain on a window"))
        self.assertLess(abs(time.time() - pending["sent"]), 60)
        self.assertLessEqual(pending["sent"], pending["failed"])  # when framx saw no reply
        self.assertEqual(gen.usage(self.folder, cfg)["video_seconds"], 5)
        fake.lost = None
        r = gen.video(cfg, self.folder, "rain on a window", seconds=5)  # asked again: the lost task is found, not paid again
        self.assertEqual(self.posts(fake), 2)
        self.assertEqual(r["task"], "cgt-2")
        self.assertIn("reached ark.cn-beijing.volces.com as task cgt-2: framx took that task over, so nothing is paid twice: "
                      "it is the shot this call asks for", gen.report(r, self.folder, cfg))
        self.assertEqual(gen.made(r["path"])["task"], "cgt-2")
        self.assertEqual(gen.usage(self.folder, cfg)["video_seconds"], 5)
        self.assertNotIn("pending", json.loads((self.folder / gen.LEDGER).read_text()))
        self.assertEqual(gen.fetch(cfg, self.folder, "pending")["note"], "no shot request for this folder is waiting for a reply")

    def test_with_no_task_listed_no_second_shot_goes_out_until_ten_minutes_have_passed(self):
        fake = self.ark()
        cfg = gen.config()
        fake.lost = "before"  # the request never reached the provider, and no reply came
        with self.assertRaisesRegex(gen.GenError, "its 5 s stay counted"):
            gen.video(cfg, self.folder, "rain on a window", seconds=5)
        fake.lost = None
        with self.assertRaisesRegex(gen.GenError, "lists no task for it yet. framx sends no other shot for this folder until it "
                                                  "knows, so it never pays twice"):
            gen.video(cfg, self.folder, "rain on a window", seconds=5)
        self.assertEqual(self.posts(fake), 1)
        r = gen.fetch(cfg, self.folder, "pending")
        self.assertIn('lists no task for it yet. framx sends no other shot for this folder until it knows, so it never pays '
                      'twice: call generate with folder and task="pending" to look again', gen.report(r, self.folder, cfg))
        self.assertEqual(gen.usage(self.folder, cfg)["video_seconds"], 5)
        gen.picture(cfg, self.folder, "a card")  # a picture cannot be that shot, so it goes out
        ledger = self.folder / gen.LEDGER
        own = json.loads(ledger.read_text())
        own["pending"]["sent"] -= gen.GIVE_UP  # ten minutes after the reply was lost
        own["pending"]["failed"] -= gen.GIVE_UP
        ledger.write_text(json.dumps(own))
        r = gen.video(cfg, self.folder, "rain on a window", seconds=5)
        self.assertIn("no task appeared for the shot request sent at", gen.report(r, self.folder, cfg))
        self.assertIn("its 5 s were given back", gen.report(r, self.folder, cfg))
        self.assertEqual(self.posts(fake), 2)
        self.assertEqual(gen.usage(self.folder, cfg)["video_seconds"], 5)  # 5 given back, 5 for this shot

        fake.lost = "before"  # the same, given back on request
        with self.assertRaises(gen.GenError):
            gen.video(cfg, self.folder, "waves on rocks", seconds=4)
        own = json.loads(ledger.read_text())
        own["pending"]["sent"] -= gen.GIVE_UP
        own["pending"]["failed"] -= gen.GIVE_UP
        ledger.write_text(json.dumps(own))
        self.assertIn("its 4 s were given back", gen.fetch(cfg, self.folder, "pending")["note"])
        self.assertEqual(gen.usage(self.folder, cfg)["video_seconds"], 5)

    def test_with_two_tasks_listed_both_are_named_and_the_one_picked_is_taken_over(self):
        fake = self.ark()
        cfg = gen.config()
        fake.lost = "after"
        with self.assertRaises(gen.GenError):
            gen.video(cfg, self.folder, "rain on a window", seconds=5)  # cgt-1
        fake.lost = None
        fake.made_elsewhere(generate_audio=False)  # cgt-2: another tool, the same key, the same moment and settings
        with self.assertRaisesRegex(gen.GenError, "lists 2 tasks framx did not start from around then: cgt-2 \\(created "
                                                  "[0-9:]+, 5 s at 720p, running\\), cgt-1 \\(created [0-9:]+, "
                                                  "5 s at 720p, running\\). Call generate with folder and task=<id>"):
            gen.video(cfg, self.folder, "a different shot", seconds=5)
        with self.assertRaisesRegex(gen.GenError, "lists 2 tasks"):
            gen.fetch(cfg, self.folder, "pending")
        with self.assertRaisesRegex(ValueError, "task cgt-7 was not started for .*, and it is not one of the tasks the "
                                                "provider lists from around the shot request sent at"):
            gen.fetch(cfg, self.folder, "cgt-7")
        self.assertEqual(self.posts(fake), 1)
        r = gen.fetch(cfg, self.folder, "cgt-1")  # the agent or the user picks the one that is this shot
        self.assertTrue(Path(r["path"]).exists())
        self.assertIn("as task cgt-1: framx took that task over", gen.report(r, self.folder, cfg))
        self.assertEqual(gen.usage(self.folder, cfg)["video_seconds"], 5)
        r = gen.video(cfg, self.folder, "a different shot", seconds=5)  # nothing is pending now: it goes out
        self.assertEqual((self.posts(fake), r["task"]), (2, "cgt-3"))

    def test_a_reply_that_says_no_gives_back_and_a_picture_with_no_reply_stays_counted(self):
        fake = self.ark()
        cfg = gen.config()
        real = fake.request

        def refuse(method, url, **kw):
            if method == "POST" and url.endswith("/tasks"):
                return Resp(500, {"error": {"code": "InternalServiceError", "message": "try later"}})
            return real(method, url, **kw)
        gen.httpx.request = refuse
        with self.assertRaisesRegex(gen.GenError, "HTTP 500 from ark.cn-beijing.volces.com: InternalServiceError: try later"):
            gen.video(cfg, self.folder, "rain on a window", seconds=5)

        def unreachable(method, url, **kw):
            raise httpx.ConnectError("connection refused")
        gen.httpx.request = unreachable
        with self.assertRaisesRegex(gen.GenError, "ConnectError reaching ark.cn-beijing.volces.com"):
            gen.video(cfg, self.folder, "rain on a window", seconds=5)
        self.assertEqual(gen.usage(self.folder, cfg)["video_seconds"], 0)
        self.assertNotIn("pending", json.loads((self.folder / gen.LEDGER).read_text()))
        gen.httpx.request = real
        fake.lost = "after"
        with self.assertRaisesRegex(gen.GenError, "the provider may have made the picture and charged for it, so it stays "
                                                  "counted"):
            gen.picture(cfg, self.folder, "a card")
        self.assertEqual(gen.usage(self.folder, cfg)["images"], 1)
        refused = [{"error": {"code": "OutputImageSensitive"}}]
        for data, made, kept in ((refused, 1, 2), ([None], 1, 3), (1, 1, 4), (refused, 0, 4)):  # a picture counted as made
            gen.httpx.request = lambda method, url, data=data, made=made, **kw: Resp(  # stays counted, even with none in it
                200, {"data": data, "usage": {"generated_images": made}})
            with self.assertRaisesRegex(gen.GenError, "counted a picture as made but sent none" if made else
                                        "no picture came back from ark.cn-beijing.volces.com"):
                gen.picture(cfg, self.folder, "a card")
            self.assertEqual(gen.usage(self.folder, cfg)["images"], kept)

    def test_the_lost_shot_is_found_however_long_its_request_took_and_only_by_its_settings(self):
        fake = self.ark()
        cfg = gen.config()
        ledger = self.folder / gen.LEDGER
        fake.lost = "after"
        with self.assertRaises(gen.GenError):
            gen.video(cfg, self.folder, "rain on a window", seconds=5)  # cgt-1
        fake.lost = None
        own = json.loads(ledger.read_text())
        own["pending"]["sent"] -= 300  # the request took five minutes to go out, and the task was made at its end
        ledger.write_text(json.dumps(own))
        other = fake.made_elsewhere(duration=8, generate_audio=False)  # cgt-2: another tool's shot, other settings
        r = gen.fetch(cfg, self.folder, "pending")
        self.assertEqual(r["task"], "cgt-1")
        self.assertIn("as task cgt-1: framx took that task over", gen.report(r, self.folder, cfg))

        fake.lost = "before"  # this one never reached the provider: only the other tool's task is listed
        with self.assertRaises(gen.GenError):
            gen.video(cfg, self.folder, "rain on a window", seconds=5)
        fake.lost = None
        note = gen.fetch(cfg, self.folder, "pending")["note"]
        self.assertIn(f"lists no task for it yet (it lists {other} (created", note)
        self.assertIn("8 s at 720p, running) with other settings: if one is this shot, call generate with folder and "
                      "task=<id>)", note)
        r = gen.fetch(cfg, self.folder, other)  # the agent's word goes: it takes that task
        self.assertEqual(r["task"], other)
        self.assertEqual(self.posts(fake), 2)

    def test_a_folder_never_takes_over_its_own_task_and_gives_back_to_the_day_it_took(self):
        fake = self.ark()
        cfg = gen.config()
        ledger, days = self.folder / gen.LEDGER, gen.storage.data_dir() / "gen-usage.json"
        fake.lost = "after"
        with self.assertRaises(gen.GenError):
            gen.video(cfg, self.folder, "rain on a window", seconds=5)  # cgt-1, its reply lost
        fake.lost = None
        own = json.loads(ledger.read_text())
        own["tasks"] = {"cgt-1": {"id": "cgt-1", "status": "saved", "path": "old.mp4"}}  # booked by an older framx
        yesterday = time.strftime("%Y-%m-%d", time.localtime(time.time() - 86400))
        for k in ("sent", "failed"):
            own["pending"][k] -= 86400  # sent yesterday, and nothing found since
        ledger.write_text(json.dumps(own))
        books = json.loads(days.read_text())
        books[yesterday] = books.pop(time.strftime("%Y-%m-%d"))
        books[time.strftime("%Y-%m-%d")] = {"images": 0, "video_seconds": 12}  # another folder's shots today
        days.write_text(json.dumps(books))
        self.assertIn("its 5 s were given back", gen.fetch(cfg, self.folder, "pending")["note"])
        books = json.loads(days.read_text())
        self.assertEqual((books[yesterday]["video_seconds"], books[time.strftime("%Y-%m-%d")]["video_seconds"]), (0, 12))
        self.assertEqual(json.loads(ledger.read_text())["tasks"]["cgt-1"]["path"], "old.mp4")

        fake.lost = "after"
        with self.assertRaises(gen.GenError):
            gen.video(cfg, self.folder, "waves on rocks", seconds=4)
        fake.lost = None
        for reply, says in (({"error": "busy"}, "sent a task list framx cannot read"),
                            ({"items": [], "total": 1}, "sent 0 of the 1 tasks it lists"),
                            ({"items": [{"id": "cgt-9", "status": "running"}], "total": 1}, "cannot read"),
                            ({"items": [{"id": "", "created_at": int(time.time())}], "total": 1}, "cannot read")):
            gen.httpx.request = lambda method, url, reply=reply, **kw: Resp(200, reply) if "?" in url else fake.request(
                method, url, **kw)
            with self.assertRaisesRegex(gen.GenError, f"{says}.*framx could not look for the task of the shot request sent at"):
                gen.video(cfg, self.folder, "waves on rocks", seconds=4)
        self.assertIn("pending", json.loads(ledger.read_text()))  # no answer, or part of one, is not "no task"
        self.assertEqual(self.posts(fake), 2)

    def test_sound_is_heard_on_any_channel(self):
        wav = self.media_dir / "wide.wav"  # two channels in opposite phase: a mono mix of them is silent
        subprocess.run([media.ffmpeg(), "-v", "error", "-f", "lavfi", "-i",
                        "aevalsrc=0.5*sin(440*2*PI*t)|-0.5*sin(440*2*PI*t):s=48000:d=1", str(wav)], check=True)
        self.assertLess(float(abs(media.load_audio(wav)).max()), 1e-3)
        self.assertTrue(gen._sound(wav))
        high = self.media_dir / "high.wav"  # an 11 kHz tone, faded in and out: 16 kHz sampling keeps none of it
        subprocess.run([media.ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "aevalsrc=0.5*sin(11000*2*PI*t)*min(t*20\\,1)"
                        "*min((1-t)*20\\,1):s=48000:d=1", str(high)], check=True)
        self.assertTrue(gen._sound(high))
        self.assertFalse(gen._sound(make_video(self.media_dir / "quiet.mp4", duration=1.0, silent=True)))

    def test_a_stopped_process_another_shape_or_another_draft_never_costs_a_second_shot(self):
        os.environ["FRAMX_GEN_LIMIT"] = "video_seconds=60,daily_video_seconds=60"
        fake = self.ark()
        cfg = gen.config()
        ledger = self.folder / gen.LEDGER

        def lose(when: str, **kw) -> dict:
            fake.lost = when
            with self.assertRaises(gen.GenError):
                gen.video(cfg, self.folder, **kw)
            fake.lost = None
            return json.loads(ledger.read_text())

        def stop(own: dict, took: float = 0):
            own["pending"]["sent"] -= took
            del own["pending"]["failed"]  # the process stopped before it saw no reply
            ledger.write_text(json.dumps(own))

        stop(lose("after", prompt="rain on a window", seconds=5), took=240)  # cgt-1, made as a four-minute upload ended
        self.assertEqual(gen.fetch(cfg, self.folder, "pending")["task"], "cgt-1")

        stop(lose("before", prompt="waves on rocks", seconds=5, ratio="16:9"))  # it never reached the provider
        tall = fake.made_elsewhere(ratio="9:16", generate_audio=False)  # cgt-2: another tool's shot, another shape
        self.assertIn(f"(it lists {tall} (created", gen.fetch(cfg, self.folder, "pending")["note"])
        self.assertLess(abs(time.time() - json.loads(ledger.read_text())["pending"]["failed"]), 60)  # framx's first look
        gen.fetch(cfg, self.folder, tall)  # the agent's pick settles it
        pend = {"seconds": 5, "request": {"resolution": "480p", "ratio": "16:9", "generate_audio": False}}
        self.assertTrue(gen._fits({"duration": 5, "resolution": "480p", "ratio": "54:31"}, pend))  # 864x496, Seedance 2.0
        self.assertFalse(gen._fits({"duration": 5, "resolution": "480p", "ratio": "7:3"}, pend))  # 21:9

        a = gen.video(cfg, self.folder, "a quiet street", seconds=4, draft=True)["task"]
        b = gen.video(cfg, self.folder, "a busy street", seconds=4, draft=True)["task"]
        lose("before", from_draft=a)
        final = {"duration": 4, "resolution": "1080p", "generate_audio": False}
        other = fake.made_elsewhere(content=[{"type": "draft_task", "draft_task": {"id": b}}], **final)
        self.assertIn(f"(it lists {other} (created", gen.fetch(cfg, self.folder, "pending")["note"])  # another draft's
        mine = fake.made_elsewhere(content=[{"type": "draft_task", "draft_task": {"id": a}}], **final)
        self.assertEqual(gen.fetch(cfg, self.folder, "pending")["task"], mine)
        self.assertEqual(self.posts(fake), 5)  # no request went out twice

    def test_a_booking_cut_short_keeps_its_task_for_its_own_folder(self):
        os.environ["FRAMX_GEN_LIMIT"] = "video_seconds=60,daily_video_seconds=60"
        fake = self.ark()
        cfg = gen.config()
        first, second, drafts = (self.root / "out" / x for x in ("first", "second", "drafts"))
        write = gen.storage.write_json

        def cut(folder: Path):  # framx stops after the index got a task, before the folder's ledger did
            def stops(path, data):
                if Path(path) == folder.resolve() / gen.LEDGER and data.get("tasks"):
                    raise SystemExit("framx stopped")
                write(path, data)
            return mock.patch.object(gen.storage, "write_json", stops)

        with cut(first), self.assertRaises(SystemExit):
            gen.video(cfg, first, "rain on a window", seconds=5)  # cgt-1
        fake.lost = "before"
        with self.assertRaises(gen.GenError):
            gen.video(cfg, second, "rain on a window", seconds=5)  # the same shot, which never reached the provider
        self.assertIn("lists no task for it yet", gen.fetch(cfg, second, "pending")["note"])  # not first's task
        self.assertEqual(gen.fetch(cfg, first, "pending")["task"], "cgt-1")

        with self.assertRaises(gen.GenError):
            gen.video(cfg, first, "waves on rocks", seconds=5)  # never reached the provider
        fake.lost = None
        chosen = fake.made_elsewhere(duration=8, generate_audio=False)  # the agent says this one is the shot
        with cut(first), self.assertRaises(SystemExit):
            gen.fetch(cfg, first, chosen)
        fake.made_elsewhere(generate_audio=False)  # a task that fits as well
        self.assertEqual(gen.fetch(cfg, first, "pending")["task"], chosen)  # the choice stands

        with cut(drafts), self.assertRaises(SystemExit):
            gen.video(cfg, drafts, "a quiet street", seconds=4, draft=True)
        draft, posts = list(fake.tasks)[-1], self.posts(fake)
        with self.assertRaisesRegex(ValueError, f"the booking of {draft} for .* was cut short"):
            gen.video(cfg, first, "a busy street", from_draft=draft)
        gen.fetch(cfg, drafts, "pending")  # finishes the booking
        with self.assertRaisesRegex(ValueError, "keeps the draft's prompt"):
            gen.video(cfg, first, "a busy street", from_draft=draft)
        self.assertEqual(self.posts(fake), posts)

    def test_a_picture_given_back_after_midnight_goes_back_to_the_day_it_was_taken(self):
        fake = self.ark(picture_status=400)
        cfg = gen.config()
        clock, ask = [time.time() - 86400], fake.request

        def late(method, url, **kw):
            clock[0] += 86400  # the refusal comes the next day
            return ask(method, url, **kw)
        with mock.patch.object(gen.time, "time", lambda: clock[0]), mock.patch.object(gen.httpx, "request", late), \
                self.assertRaisesRegex(gen.GenError, "HTTP 400"):
            gen.picture(cfg, self.folder, "a card")
        books = json.loads((gen.storage.data_dir() / "gen-usage.json").read_text())
        yesterday = time.strftime("%Y-%m-%d", time.localtime(time.time() - 86400))
        self.assertEqual((books[yesterday]["images"], books.get(time.strftime("%Y-%m-%d"), {}).get("images", 0)), (0, 0))
