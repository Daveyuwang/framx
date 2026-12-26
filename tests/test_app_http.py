"""HTTP integration tests against a real local framx.app.App server."""
import contextlib
import io
import json
from pathlib import Path
import threading
import time
import unittest
import urllib.error
import urllib.request
import wave
from concurrent.futures import CancelledError
from email import policy
from email.parser import BytesParser
from fractions import Fraction
from unittest import mock

from framx import app, media, render, review, runs
from tests.helpers import IsolatedTestCase, make_index, make_music, make_video, sample_words


# a request may index a video or check one with Whisper, which takes a while on a cold CI runner
REQUEST = 180


class TestAppHTTP(IsolatedTestCase):

    def setUp(self):
        super().setUp()
        self.app = app.App()
        self.port = self.app.start(0)
        self.base = f"http://127.0.0.1:{self.port}"
        self.headers = {"X-Framx-Key": self.app.key}

    def tearDown(self):
        if self.app.server:
            self.app.server.shutdown()
            self.app.server.server_close()
        super().tearDown()

    def get_json(self, path: str):
        req = urllib.request.Request(f"{self.base}{path}", headers=self.headers)
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read())

    def test_tool_access_is_opt_in_and_cannot_increase_for_an_existing_run(self):
        self.assertEqual(app.settings()["access"], "own")
        self.assertEqual(runs.access(), "own")
        for agent in ("claude", "codex", "opencode"):
            cmd = runs.command(agent, agent, "cut", None, self.root)
            self.assertTrue({"bypassPermissions", "danger-full-access", "--auto"}.isdisjoint(cmd))
        old = runs.new_run("codex", None, "Cut", None, None, None, "cut.mp4")
        self.post_json("/api/settings", {"access": "full"})
        self.assertEqual(runs.access(old), "own")
        new = runs.new_run("codex", None, "Cut", None, None, None, "full.mp4")
        self.assertEqual(runs.access(new), "full")
        with mock.patch.object(runs, "start") as start:
            self.post_json("/api/runs", {"want": "New scene", "access": "own"})
            self.assertEqual(runs.access(start.call_args.args[0]), "own")
        self.post_json("/api/settings", {"access": "own"})
        self.assertEqual(runs.access(new), "own")

    def test_a_save_that_framx_ends_leaves_the_movie_and_no_unfinished_file(self):
        """As when the Mac shuts down while Studio renders."""
        source = make_video(self.media_dir / "Long.mp4", duration=12, size="1280x720")
        movie = self.root / "Long cut.mp4"
        render.render_timeline({"video": [{"source": str(source)}], "captions": False}, movie)
        before, told = movie.read_bytes(), []

        def save():
            try:
                review.save(str(movie), {"clips": [{"i": 0}], "settings": {"size": "1920x1080", "fade_in": 1}}, threading.Lock())
            except (CancelledError, RuntimeError) as err:
                told.append(str(err))
        work = threading.Thread(target=save)
        work.start()
        unfinished = lambda: [f.name for f in self.root.iterdir() if ".tmp" in f.name]
        for _ in range(400):
            if unfinished():
                break
            time.sleep(.01)
        self.assertTrue(unfinished())
        review.stop_saving()
        self.assertEqual((unfinished(), review.SAVING, movie.read_bytes() == before), ([], set(), True))
        work.join(5)
        self.assertIn("cancelled", told[0])

    def test_an_unexpected_error_still_gets_an_answer(self):
        """Without one the page says that framx stopped."""
        with mock.patch.object(app, "settings", side_effect=TypeError("no such field")), \
                contextlib.redirect_stderr(io.StringIO()) as log, self.assertRaises(urllib.error.HTTPError) as err:
            self.get_json("/api/settings")
        self.assertEqual((err.exception.code, json.load(err.exception)), (500, {"error": "framx made an error (TypeError: no such field)"}))
        self.assertIn("Traceback", log.getvalue())

    def test_agent_preferences_are_atomic_per_agent_and_apply_to_new_runs(self):
        self.app.use_model("claude-sonnet-5-5")
        original = self.get_json("/api/settings?models=1")[1]
        self.assertEqual(original["models"]["claude"]["model"], "claude-sonnet-5-5")
        self.assertEqual(original["models"]["claude"]["effort"], "xhigh")
        model_id = "claude-studio-2099"
        patch = {"agents": {"claude": {"model": model_id, "effort": "high"}}, "access": "own"}
        result = self.post_json("/api/settings?models=1", patch)[1]
        self.assertIn(model_id, result["models"]["claude"]["custom"])
        run = runs.new_run("claude", None, "Make a clip", None, None, None, "a.mp4", model=self.app.models["claude"])
        self.post_json("/api/settings", {"appearance": "dark", "agents": {"codex": {"effort": "auto"}}})
        self.post_json("/api/settings", {"agents": {"claude": {"model": "auto", "effort": "auto"}}})
        self.assertEqual(run.meta["model"], model_id)
        self.assertEqual(run.meta["effort"], "high")
        cmd = runs.command("claude", "claude", "resume", "abc", run.folder, run.meta["model"], effort=run.meta["effort"])
        self.assertEqual(cmd[cmd.index("--model") + 1], model_id)
        self.assertEqual(cmd[cmd.index("--effort") + 1], "high")
        next_run = runs.new_run("claude", None, "Another clip", None, None, None, "b.mp4", model=self.app.models["claude"])
        self.assertEqual(next_run.meta["model"], "claude-sonnet-5-5")
        self.assertEqual(next_run.meta["effort"], "auto")
        self.assertNotIn("--effort", runs.command("claude", "claude", "run", None, self.root, effort="auto"))
        self.assertFalse(any("model_reasoning_effort=" in a for a in
                             runs.command("codex", "codex", "run", None, self.root, effort="auto")))
        self.assertIn('model_reasoning_effort="high"', runs.command("codex", "codex", "run", None, self.root, effort="high"))
        self.assertIn("provider/model#high", runs.command("opencode", "opencode", "run", None, self.root,
                                                       model="provider/model", effort="high"))
        self.post_json("/api/settings", {"agents": {"claude": {"remove": model_id}}})
        prefs = app.settings()
        self.assertEqual(prefs["appearance"], "dark")
        self.assertEqual(prefs["access"], "own")
        self.assertEqual(prefs["agents"]["codex"]["effort"], "auto")
        self.assertNotIn(model_id, prefs["agents"]["claude"]["custom"])
        for bad in ({"claude": {"model": "-p"}}, {"codex": {"effort": "invalid"}}, {"opencode": {"model": "no-provider"}},
                    {"dsh": {"model": "a\nb"}}, {"missing": {"model": "new"}}, {"codex": {"typo": 1}}):
            with self.assertRaises(urllib.error.HTTPError) as err:
                self.post_json("/api/settings", {"access": "full", "agents": bad})
            self.assertEqual(err.exception.code, 400)
            self.assertEqual(app.settings(), prefs)

    def test_standalone_session_hint_and_active_run_are_read_without_restoring(self):
        from framx import app_control
        self.app.use_model("claude-sonnet-5-5")
        self.app.publish()
        try:
            other = app.App()
            self.assertEqual(app_control.configure(other, agent="claude")["model"], "claude-sonnet-5-5")
            run = runs.new_run("claude", None, "test", None, None, None, "out.mp4")
            run.set(status="working")
            del runs.LIVE[run.id]
            self.assertEqual(app_control.inspect_page(other, "run/" + run.id)["status"], "working")
            self.assertNotIn(run.id, runs.LIVE)
            run.set(status="done")
            self.assertEqual(app_control.inspect_page(other, "run/" + run.id)["status"], "done")
        finally:
            self.app.unpublish()

    def test_codex_visible_catalog_and_model_specific_effort(self):
        home = self.root / "codex"
        home.mkdir()
        (home / "models_cache.json").write_text(json.dumps({"models": [
            {"slug": "future-small", "visibility": "list", "supported_reasoning_levels": [{"effort": "low"}]},
            {"slug": "private", "visibility": "hide", "supported_reasoning_levels": []}]}))
        with mock.patch.dict("os.environ", {"CODEX_HOME": str(home)}):
            patch = {"agents": {"codex": {"model": "future-small"}}}
            config = self.post_json("/api/settings?models=1", patch)[1]["models"]["codex"]
            self.assertEqual(config["presets"], ["future-small"])
            self.assertEqual(config["effort"], "auto")
            self.assertEqual(config["by_model"]["future-small"], ["low"])
            with self.assertRaises(urllib.error.HTTPError):
                self.post_json("/api/settings", {"agents": {"codex": {"effort": "max"}}})
            (home / "models_cache.json").write_text("partial")
            self.assertTrue(self.get_json("/api/settings?models=1")[1]["models"]["codex"]["presets"])

    def test_appearance_persists_and_is_safe_before_first_paint(self):
        def html():
            with urllib.request.urlopen(urllib.request.Request(self.base + "/", headers=self.headers)) as r:
                return r.read().decode()
        self.assertIn('data-appearance="system"', html())
        self.post_json("/api/settings", {"appearance": "light"})
        self.post_json("/api/settings", {"access": "own"})
        self.assertIn('data-appearance="light"', html())
        self.assertEqual(self.get_json("/api/settings")[1]["appearance"], "light")
        with self.assertRaises(urllib.error.HTTPError) as err:
            self.post_json("/api/settings", {"appearance": '"><script>', "access": "full"})
        self.assertEqual(err.exception.code, 400)
        self.assertEqual(app.settings()["access"], "own")
        self.assertEqual(app.settings()["appearance"], "light")
        app.settings_path().write_text(json.dumps({"appearance": '"><script>'}))
        self.assertIn('data-appearance="system"', html())

    def test_language_is_allowlisted_and_is_independent_of_appearance(self):
        def page():
            with urllib.request.urlopen(urllib.request.Request(self.base + "/", headers=self.headers)) as r:
                return r.read().decode()
        self.assertIn('data-language="system"', page())
        self.post_json("/api/settings", {"language": "zh"})
        self.post_json("/api/settings", {"appearance": "dark"})
        self.assertIn('data-language="zh"', page())
        with self.assertRaises(urllib.error.HTTPError) as err:
            self.post_json("/api/settings", {"language": '"><script>', "access": "full"})
        self.assertEqual(err.exception.code, 400)
        self.assertEqual(app.settings()["language"], "zh")
        self.assertEqual(app.settings()["access"], "own")
        app.settings_path().write_text(json.dumps({"language": "../fake"}))
        self.assertIn('data-language="system"', page())

    def test_auth_rejects_missing_key_and_serves_home(self):
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(f"{self.base}/api/home", timeout=5)
        self.assertEqual(ctx.exception.code, 403)

        status, body = self.get_json("/api/home")
        self.assertEqual(status, 200)
        self.assertIn("clips", body)
        self.assertIn("settings", body)

        # A missing import in the server allowlist would prevent the entire editor from loading.
        for asset in ["app.css", *(p.name for p in app.UI.glob("*.js"))]:
            with self.subTest(asset=asset), urllib.request.urlopen(f"{self.base}/{asset}", timeout=5) as r:
                self.assertEqual(r.status, 200)
                self.assertEqual(r.headers.get_content_type(), "text/javascript" if asset.endswith(".js") else "text/css")
                self.assertGreater(len(r.read()), 100)

    def test_a_page_on_another_port_can_neither_post_nor_frame_studio(self):
        """The browser sends Studio's cookie to every port of this Mac, and the server there can read the key in it."""
        cookie = {"Cookie": f"framx{self.port}={self.app.key}"}

        def post(headers, base=self.base, query=""):
            req = urllib.request.Request(f"{base}/api/settings{query}", data=b'{"access": "full"}', headers=headers)
            with urllib.request.urlopen(req, timeout=5) as r:
                return json.loads(r.read())["access"]
        for origin in ("http://127.0.0.1:9", "http://localhost:9", f"http://localhost:{self.port}", "https://example.com", "null"):
            for headers, query in ((cookie, ""), ({}, f"?k={self.app.key}")):
                with self.subTest(origin=origin, query=bool(query)), self.assertRaises(urllib.error.HTTPError) as err:
                    post({**headers, "Origin": origin}, query=query)
                self.assertEqual(err.exception.code, 403)
        self.assertEqual(app.settings()["access"], "own")
        for base in (self.base, f"http://localhost:{self.port}"):  # Studio's own page, by either name
            self.assertEqual(post({**cookie, "Origin": base}, base), "full")
        self.assertEqual(post(self.headers), "full")  # framx's own server sends the key and no origin
        for page in ("/", "/review-card.html"):
            with urllib.request.urlopen(urllib.request.Request(self.base + page, headers=self.headers), timeout=5) as r:
                self.assertEqual(r.headers["X-Frame-Options"], "SAMEORIGIN")

    def test_local_library_does_not_need_an_agent_login(self):
        with mock.patch.object(runs, "statuses", side_effect=AssertionError("waited for agents")):
            home = self.get_json("/api/home?quick=1")[1]
            self.assertNotIn("agents", home)
            self.assertEqual(home["exports"], [])
        with mock.patch.object(runs, "statuses", return_value=[dict(id="codex", ready=True)]):
            self.assertEqual(self.get_json("/api/agents")[1]["agents"], [dict(id="codex", ready=True)])

    def test_a_clip_renamed_in_finder_stays_in_the_library_and_opens(self):
        src = make_video(self.media_dir / "talk.mp4", duration=2)
        out = self.root / "cut.mp4"
        render.render_timeline({"captions": False, "video": [{"source": str(src), "in": .3, "out": 1.4}]}, out)
        self.assertEqual([c["name"] for c in self.get_json("/api/home?quick=1")[1]["clips"]], ["cut.mp4"])
        renamed = out.rename(self.root / "For Anna.mp4")
        clip, = self.get_json("/api/home?quick=1")[1]["clips"]
        self.assertEqual((clip["name"], clip["id"]), ("For Anna.mp4", runs.uid(renamed.resolve())))
        self.assertEqual(self.get_json(f"/api/clips/{clip['id']}")[1]["version"], str(renamed.stat().st_mtime_ns))

    def test_version_job_rejects_stale_state_duplicate_start_and_cancel_from_an_old_tab(self):
        import threading
        from framx import versions
        src = make_video(self.media_dir / "talk.mp4", duration=2)
        out = self.root / "cut.mp4"
        render.render_timeline({"captions": False, "video": [{"source": str(src), "in": .3, "out": 1.4}]}, out)
        cid = runs.uid(out)
        url = f"/api/clips/{cid}/versions"
        body = {"version": str(out.stat().st_mtime_ns), "sizes": ["9:16"], "fit": "pad"}
        for bad in [{"version": ""}, {"version": "stale"}, {"check": "bad"}, {"fit": "invalid"}, {"sizes": ["garbage"]}]:
            with self.assertRaises(urllib.error.HTTPError):
                self.post_json(url, {**body, **bad})
        entered = threading.Event()
        ended = threading.Event()

        def wait_for_cancel(video, root, sizes, *, cancel, **kwargs):
            self.assertEqual(root, out.with_name("cut versions").resolve())
            entered.set()
            cancel.wait(timeout=5)
            ended.set()
            media.check_cancel(cancel)

        with mock.patch.object(versions, "deliver_versions", side_effect=wait_for_cancel):
            created = self.post_json(url, body)[1]["job"]
            self.assertTrue(entered.wait(timeout=3))
            self.assertEqual(self.get_json("/api/home?quick=1")[1]["exports"][0]["clip"], cid)
            self.assertEqual(self.get_json(url)[1]["job"]["status"], "working")
            for request in (body, {"cancel": "old"}):
                with self.assertRaises(urllib.error.HTTPError):
                    self.post_json(url, request)
            self.post_json(url, {"cancel": created["id"]})
            self.assertTrue(ended.wait(timeout=3))

    def test_reopen_cli_delivery_and_only_serve_the_saved_frame(self):
        from framx import app_control, versions
        src = make_video(self.media_dir / "talk.mp4", duration=1)
        out = self.root / "cut.mp4"
        render.render_timeline({"captions": False, "video": [{"source": str(src)}]}, out)
        url = f"/api/clips/{runs.uid(out)}/versions"
        panel = f"clip/{runs.uid(out)}/export"
        self.assertEqual(app_control.route(panel), "/" + panel)
        other = app.App()
        versions.deliver_versions(out, self.root / "Private", ["180x320"], sidecars="none")
        self.assertIsNone(self.get_json(url)[1]["job"])
        self.assertEqual(app_control.inspect_page(other, panel)["versions"], [])
        versions.deliver_versions(out, self.root / "Public", ["180x320"])
        saved = self.get_json(url)[1]["job"]["result"]
        self.assertTrue(saved["review_points"])
        row = saved["versions"][0]
        self.assertFalse(row.get("stale"))
        info = app_control.inspect_page(other, panel)
        self.assertEqual(info["versions"][0]["version"], row["version"])
        self.assertEqual(info["versions"][0]["check"], "media")
        self.assertEqual(info["review_points"][0]["frame"], saved["review_points"][0]["frame"])
        frame = f"/api/clips/{row['id']}/thumb?frame={row['frames']-1}"
        exact = frame + "&version=" + row["version"]

        def read(path):
            req = urllib.request.Request(self.base + path, headers=self.headers)
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.read()

        self.assertTrue(read(exact).startswith(b"\xff\xd8"))
        for bad in (frame, frame + "&version=wrong", exact.replace(f"frame={row['frames']-1}", "frame=-1")):
            with self.assertRaises(urllib.error.HTTPError):
                read(bad)
        Path(row["output"]).touch()
        self.assertTrue(self.get_json(url)[1]["job"]["result"]["versions"][0]["stale"])
        info = app_control.inspect_page(other, panel)
        self.assertTrue(info["versions"][0]["stale"])
        self.assertEqual(info["review_points"], [])
        out.touch()
        self.assertTrue(app_control.inspect_page(other, panel)["stale"])
        with self.assertRaises(urllib.error.HTTPError):
            read(exact)

    def test_a_chosen_sound_is_described(self):
        bed = make_music(self.media_dir / "Bed.wav", duration=2)
        with mock.patch.object(app, "pick", return_value=[str(bed)]):
            for request in ({"kind": "assets"}, {"kind": "music"}, {"kind": "music", "forTitle": True}):
                chosen = self.post_json("/api/pick", request)[1]["files"][0]
                self.assertEqual({k: chosen[k] for k in ("name", "duration", "audio", "video", "still", "source_fps")},
                                 {"name": "Bed.wav", "duration": 2, "audio": True, "video": False, "still": False, "source_fps": None})

    def test_live_draft_media_is_bound_to_picked_file_and_local_origin(self):
        from framx import app_media, local_cut
        src = make_video(self.media_dir / "chosen.mp4", duration=1)
        with mock.patch.object(app, "pick", return_value=[str(src)]):
            chosen = self.post_json("/api/pick", {"kind": "more"})[1]["files"][0]
        url = f"{self.base}/api/source/{chosen['media_id']}"
        req = urllib.request.Request(url, headers={**self.headers, "Range": "bytes=4-39"})
        with urllib.request.urlopen(req, timeout=5) as r:
            self.assertEqual(r.status, 206)
            self.assertEqual(r.read(), src.read_bytes()[4:40])
        for invalid in (url, self.base + "/api/source/missing?path=" + str(src)):
            with self.assertRaises(urllib.error.HTTPError):
                urllib.request.urlopen(invalid, timeout=5)
        src.write_bytes(b"replacement")
        with self.assertRaises(urllib.error.HTTPError):
            urllib.request.urlopen(req, timeout=5)
        with self.assertRaises(urllib.error.HTTPError):
            self.get_json("/api/source/nonexistent?path=" + str(src))
        original = local_cut.SAMPLE / "wordmark.png"
        self.post_json("/api/settings", {"clips": str(self.root / "my clips")})
        target = self.base + "/api/import?name=mark.png"
        headers = {**self.headers, "X-Framx-Import": "local", "Origin": self.base}
        for bad in ({**headers, "Origin": "http://localhost"}, self.headers):
            with self.assertRaises(urllib.error.HTTPError) as err:
                urllib.request.urlopen(urllib.request.Request(target, data=b"none", headers=bad), timeout=5)
            self.assertEqual(err.exception.code, 403)
        req = urllib.request.Request(target, data=original.read_bytes(), headers=headers)
        with urllib.request.urlopen(req, timeout=5) as r:
            item = json.load(r)
        self.assertTrue(item["still"])
        self.assertTrue(Path(item["path"]).is_relative_to((self.root / "my clips" / "Assets").resolve()))
        req = urllib.request.Request(self.base + "/api/source/" + item["media_id"], headers=self.headers)
        with urllib.request.urlopen(req, timeout=5) as r:
            self.assertEqual(r.info().get_content_type(), "image/png")
            self.assertEqual(r.read(), original.read_bytes())
        for filename in ("../outside.mp4", "doc.html", "short.mp4"):
            with self.assertRaises(ValueError):
                app_media.import_file(io.BytesIO(b"x"), filename, 2, self.root / "assets")
        self.assertEqual(list((self.root / "assets").iterdir()), [])

    def test_sample_is_local_editable_and_never_replaces_an_earlier_cut(self):
        folder = self.root / "movies"
        app.settings_path().write_text(json.dumps({"clips": str(folder)}))
        req = urllib.request.Request(self.base + "/api/sample/video", headers={**self.headers, "Range": "bytes=0-31"})
        with urllib.request.urlopen(req) as r:
            self.assertEqual((r.status, len(r.read())), (206, 32))
        self.assertFalse(folder.exists())
        with mock.patch.object(runs, "start", side_effect=AssertionError("started an agent")):
            _, project = self.post_json("/api/sample", {})
        _, st = self.get_json("/api/clips/" + project["id"])
        self.assertEqual([c["story"] for c in st["clips"]], ["Turn the dial", "Show the grille", "Reveal the speaker", "Name the product"])
        self.assertEqual(len(st["audio"]), 1)
        self.assertEqual(len(st["overlays"]), 1)
        first = Path(app.clip(project["id"])["output"])
        self.assertTrue(first.is_relative_to(folder.resolve()))
        self.assertTrue(Path(st["clips"][0]["source"]).is_relative_to(folder.resolve()))
        self.assertAlmostEqual(media.probe(first)["duration"], 12, delta=0.05)
        stamp = first.stat().st_mtime_ns
        _, again = self.post_json("/api/sample", {})
        self.assertNotEqual(again["id"], project["id"])
        self.assertEqual(first.stat().st_mtime_ns, stamp)
        self.assertFalse(app.videos())

    def test_cut_by_transcript_matches_chat_and_rejects_changed_words(self):
        from framx import headless
        app.settings_path().write_text(json.dumps({"clips": str(self.root / "movies")}))
        source = make_video(self.media_dir / "recording.mp4", duration=3)
        vid = app.add_video(str(source))
        url = "/api/videos/" + vid["id"]
        self.assertNotIn("sentences", self.get_json(url+"/speech")[1])
        words = sample_words()
        make_index(source, words)
        transcript = self.get_json(url+"/speech")[1]
        page = headless.prepare_edit(source)
        self.assertEqual(transcript["sentences"], page["passages"])
        self.assertEqual(transcript["transcript"], page["transcript"])
        req = {"version": page["version"], "selection": {"transcript": page["transcript"], "sentences": [2,1]}}
        excluded = {"version": page["version"], "remove": {"transcript": page["transcript"], "words": [2]}}
        pair = self.post_json(url+"/select", excluded)[1]
        self.assertEqual(pair["ranges"], [[0, .64], [1.27, 3]])
        self.assertEqual(pair["preview"], [[0, .64], [1.27, 2.77]])
        ranges = self.post_json(url+"/select", req)[1]["ranges"]
        self.assertEqual(ranges, [s["cut"] for s in reversed(page["passages"])])
        cut = {"version": page["version"], "transcript": page["transcript"], "ranges": ranges, "captions": True}
        with mock.patch.object(runs, "start", side_effect=AssertionError("started an agent")):
            made = self.post_json(url+"/cut", cut)[1]
        state = self.get_json("/api/clips/"+made["id"])[1]
        self.assertTrue(state["cues"])
        self.assertEqual(state["clips"][0]["in"], ranges[0][0])
        words[0]["w"] = "Corrected"
        make_index(source, words)
        for route, data in [("/cut", cut), ("/select", req), ("/select", excluded)]:
            with self.assertRaises(urllib.error.HTTPError) as err:
                self.post_json(url+route, data)
            self.assertIn(b"transcript changed", err.exception.read())

    def test_transcription_can_be_stopped_and_does_not_use_cloud_or_an_agent(self):
        import threading
        from framx import index
        source = make_video(self.media_dir / "test.mp4", duration=3)
        url = "/api/videos/"+app.add_video(str(source))["id"]+"/speech"
        version = str(source.stat().st_mtime_ns)
        entered = threading.Event()

        def wait_for_cancel(path, *, cancel, **kwargs):
            entered.set()
            cancel.wait(4)
            media.check_cancel(cancel)

        with mock.patch.object(index, "build", side_effect=wait_for_cancel) as build:
            with self.assertRaises(urllib.error.HTTPError):
                self.post_json(url, {"version": "old"})
            started = self.post_json(url, {"version": version})[1]["job"]
            self.assertTrue(entered.wait(3))
            self.assertFalse(build.call_args.kwargs["use_cloud"])
            self.assertTrue(build.call_args.kwargs["speech"])
            self.assertEqual(self.get_json(url)[1]["job"]["id"], started["id"])
            with self.assertRaises(urllib.error.HTTPError):
                self.post_json(url, {"cancel": "different"})
            self.post_json(url, {"cancel": started["id"]})
        self.assertEqual(build.call_count, 1)

    def test_quick_cut_keeps_source_and_orders_ranges_without_an_agent(self):
        app.settings_path().write_text(json.dumps({"clips": str(self.root / "movies")}))
        source = make_video(self.media_dir / "original.mp4", duration=4, fps=24)
        original = source.read_bytes()
        video = app.add_video(str(source))
        url = "/api/videos/" + video["id"] + "/cut"
        state = self.get_json("/api/videos/" + video["id"] + "/info")[1]
        self.assertEqual(state["fps"], 24)
        self.assertEqual(state["version"], str(source.stat().st_mtime_ns))
        with self.assertRaises(urllib.error.HTTPError) as err:
            self.post_json(url, {"ranges": [[0, 2]], "version": "old-version"})
        self.assertIn(b"changed", err.exception.read())
        for bad in ([], [None], [[True, 2]], [[0, ""]], [[-1, 1]], [[1, 1]], [[0, 5]], [[0, 1, 2]]):
            with self.subTest(bad=bad):
                with self.assertRaises(urllib.error.HTTPError) as err:
                    self.post_json(url, {"ranges": bad})
                self.assertEqual(err.exception.code, 400)
        self.assertEqual(app.clips(), [])
        with mock.patch.object(runs, "start", side_effect=AssertionError("started an agent")):
            _, cut = self.post_json(url, {"ranges": [[2, 3], [0, 1.5]]})
        row = app.clip(cut["id"])
        info = media.probe(row["output"])
        self.assertEqual((info["width"], info["height"], info["fps"]), (640, 360, 24))
        self.assertAlmostEqual(info["duration"], 2.5, delta=0.05)
        self.assertTrue(info["audio"])
        self.assertEqual(source.read_bytes(), original)
        self.assertEqual(app.review.record(row["output"])["cuts"], [[2, 3], [0, 1.5]])
        self.assertIsNone(app.indexed(source))

    def test_clip_endpoint_serves_rendered_clip_state(self):
        src = make_video(self.media_dir / "talk.mp4", duration=3.0, size="640x360", fps=30)
        make_index(src, sample_words())
        out = self.root / "clip.mp4"
        render.render_timeline({
            "size": "640x360",
            "fps": 30,
            "captions": True,
            "purpose": "LinkedIn reel",
            "video": [{"source": str(src), "in": 0.13, "out": 1.27}],
        }, out)
        cid = runs.uid(out)
        status, st = self.get_json(f"/api/clips/{cid}")
        self.assertEqual(status, 200)
        self.assertEqual(st["id"], cid)
        self.assertEqual(len(st["clips"]), 1)
        status, card = self.get_json(f"/api/clips/{cid}/card?scrub=1")
        self.assertEqual(status, 200)
        self.assertEqual(card["clip"]["output"], str(out.resolve()))
        self.assertIsNone(card["editor_url"])
        self.assertTrue(card["frames"])
        recording = f"/api/videos/{st['source_id']}"
        _, transcript = self.get_json(recording)
        self.assertNotIn("words", transcript)
        _, editable = self.get_json(recording + "?words=1")
        self.assertEqual(editable["words"], st["clips"][0]["words"])
        # The editor offers Done reviewing only while an agent waits on this clip's review.
        self.assertFalse(st["reviewing"])
        self.post_json(f"/api/clips/{cid}/wait", {"eid": "rev-1"})
        self.assertTrue(self.get_json(f"/api/clips/{cid}?eid=rev-1")[1]["reviewing"])
        self.assertTrue(self.get_json(f"/api/clips/{cid}")[1]["reviewing"])
        self.assertFalse(self.get_json(f"/api/clips/{cid}?eid=another")[1]["reviewing"])
        self.assertEqual(self.post_json(f"/api/clips/{cid}/done", {"eid": "rev-1"})[1]["notified"], 1)
        self.assertFalse(self.get_json(f"/api/clips/{cid}?eid=rev-1")[1]["reviewing"])

    def post_json(self, path: str, payload: dict):
        req = urllib.request.Request(
            f"{self.base}{path}",
            data=json.dumps(payload).encode(),
            headers={**self.headers, "Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=REQUEST) as r:
            return r.status, json.loads(r.read())

    def test_backups_require_a_picker_preview_and_match_the_confirmed_version(self):
        src = make_video(self.media_dir / "Speech.mp4", size="320x180")
        movie = (self.root / "Day.mp4").resolve()
        render.render_timeline({"video": [{"source": str(src), "out": 1}]}, movie)
        version = str(movie.stat().st_mtime_ns)
        target = movie.parent / "Day backup"
        path = f"/api/clips/{runs.uid(movie)}/backup"
        request = {"version": version, "directory": str(self.root / "Ignored")}
        with mock.patch("framx.app_projects.choose", return_value=None) as choose:
            with self.assertRaises(urllib.error.HTTPError):
                self.post_json(path, {"version": "yesterday"})
            choose.assert_not_called()
            self.assertEqual(self.post_json(path, request)[1], {})
            self.assertEqual(self.post_json("/api/restore", request)[1], {})
        with mock.patch("framx.app_projects.choose", return_value=movie.parent):
            preview = self.post_json(path, request)[1]
            self.assertFalse(target.exists())
            self.assertEqual(preview["directory"], str(target))
            self.assertTrue(preview["dry_run"])
            with self.assertRaises(urllib.error.HTTPError):
                self.post_json("/api/transfer", {"token": "made up", **request})
            made = self.post_json("/api/transfer", {"token": preview["token"], **request})[1]
            self.assertFalse(made["dry_run"])
            self.assertTrue(self.app.transfers.can_reveal(target))
            with self.assertRaises(urllib.error.HTTPError):
                self.post_json("/api/transfer", preview)
        self.assertFalse(Path(request["directory"]).exists())
        self.assertEqual((target / movie.name).read_bytes(), movie.read_bytes())
        with mock.patch("framx.app_projects.choose", side_effect=[target, movie.parent]):
            restore = self.post_json("/api/restore", {})[1]
        folder = Path(restore["directory"])
        self.assertFalse(folder.exists())
        done = self.post_json("/api/transfer", restore)[1]
        self.assertEqual(Path(self.get_json("/api/clips/" + done["id"])[1]["clips"][0]["source"]).name, src.name)
        self.assertTrue(Path(review.record(done["movie"])["source"]).is_relative_to(folder))

    def test_confirm_does_not_backup_a_different_movie_or_write_over_a_new_folder(self):
        src = make_video(self.media_dir / "Test.mp4", size="320x180")
        movie = (self.root / "Test.mp4").resolve()
        path = f"/api/clips/{runs.uid(movie)}/backup"

        def preview():
            return self.post_json(path, {"version": str(movie.stat().st_mtime_ns), "include_media": False})[1]

        with mock.patch("framx.app_projects.choose", return_value=movie.parent):
            render.render_timeline({"video": [{"source": str(src), "out": 1}]}, movie)
            plan = preview()
            self.assertFalse(plan["include_media"])
            render.render_timeline({"video": [{"source": str(src), "out": 2}]}, movie)
            with self.assertRaises(urllib.error.HTTPError) as error:
                self.post_json("/api/transfer", plan)
            self.assertIn("changed", json.loads(error.exception.read())["error"])
            self.assertFalse(Path(plan["directory"]).exists())
            plan = preview()
            target = Path(plan["directory"])
            target.mkdir()
            with self.assertRaises(urllib.error.HTTPError):
                self.post_json("/api/transfer", plan)
            self.assertEqual(list(target.iterdir()), [])

    def test_restore_pins_the_previewed_locations_even_if_the_new_bytes_match(self):
        src = make_video(self.media_dir / "Test.mp4", size="320x180")
        movie = (self.root / "Test.mp4").resolve()
        render.render_timeline({"video": [{"source": str(src), "out": 1}]}, movie)
        parent = self.root.resolve()
        with mock.patch("framx.app_projects.choose", return_value=parent):
            plan = self.post_json(f"/api/clips/{runs.uid(movie)}/backup",
                                  {"version": str(movie.stat().st_mtime_ns), "include_media": False})[1]
            backup = Path(self.post_json("/api/transfer", plan)[1]["directory"])
        with mock.patch("framx.app_projects.choose", side_effect=[backup, src.parent.resolve(), parent]):
            plan = self.post_json("/api/restore", {})[1]
        src.rename(src.with_name("Moved.mp4"))
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.post_json("/api/transfer", plan)
        self.assertIn("moved", json.loads(error.exception.read())["error"])
        self.assertFalse(Path(plan["directory"]).exists())

    def test_first_cut_requires_an_explicit_one_shot_handoff(self):
        body = dict(agent="codex", want="A winter opener", length=6)
        with mock.patch.object(runs, "start") as start:
            for patch in (dict(count=2), dict(length=60), dict(propose=True), dict(agent="dsh"),
                          dict(want="a" * 801), dict(review_first_cut="yes")):
                with self.assertRaises(urllib.error.HTTPError) as error:
                    self.post_json("/api/runs", {**body, "review_first_cut": True, **patch})
                self.assertEqual(error.exception.code, 400)
            start.assert_not_called()
            self.post_json("/api/runs", body)
            self.assertIsNone(start.call_args.args[0].after_render)
            with mock.patch.object(self.app, "review_first_cut") as review:
                for status, success, clip in [("failed", False, True), ("cancelled", False, True),
                                              ("waiting", True, False), ("done", True, False), ("done", True, True)]:
                    self.post_json("/api/runs", dict(body, review_first_cut=True))
                    run = start.call_args.args[0]
                    if clip:
                        run.emit("clip", output=run.meta["output"], id="sample")
                    self.assertTrue(run.finish_turn(status, success, "Done"))
                    self.assertFalse(run.finish_turn(status, success, "Done"))
                    self.assertIsNone(run.after_render)
                    if status != "done" or not clip:
                        review.assert_not_called()
                review.assert_called_once_with(run, run.meta["output"])

    def test_mismatched_automatic_output_fails_closed_without_failing_the_export(self):
        with mock.patch.object(runs, "start") as start, mock.patch.object(app.proposals, "Proposal") as proposal:
            self.post_json("/api/runs", dict(agent="codex", want="An opener", length=5, review_first_cut=True))
            run = start.call_args.args[0]
            run.set(turns=1, output=str(self.root / "elsewhere.mp4"))
            run.emit("clip", output=run.meta["output"], id="sample")
            self.assertTrue(run.finish_turn("done", True, "Done"))
        self.assertTrue(run.events[-1]["ok"])
        self.assertTrue(any(e.get("skipped") for e in run.events if e["kind"] == "brief-review"))
        proposal.assert_not_called()

    def _staged_edit(self):
        src = make_video(self.media_dir / "review.mp4").resolve()
        make_index(src, sample_words())
        out = (self.root / "proposal.mp4").resolve()
        render.render_timeline({"size": "320x180", "fps": 10, "captions": True,
                                "video": [{"source": str(src), "in": 0, "out": 3}]}, out)
        path = f"/api/clips/{runs.uid(out)}"
        version = self.get_json(path)[1]["version"]
        request = {"saved_version": version, "text": "Add a name", "agent": "claude",
                   "rules": {"version": 1, "preserve": [{"track": "mix"}]}}
        agent = self.root / "offline-edit"
        return out, path + "/ask", request, agent

    def _answer(self, agent, *, muted=False):
        changes = {"overlays": [{"text": "Fran", "start": 1.8, "end": 2.1}]}
        if muted:
            changes["video"] = [{"source": str((self.media_dir / "review.mp4").resolve()), "mute": True, "out": 3}]
        final = json.dumps({"changes": changes, "at": 0, "summary": "Added a name."})
        result = json.dumps({"type": "result", "subtype": "success", "result": final})
        agent.write_text("#!/bin/sh\ncat <<'END'\n" + result + "\nEND\n")
        agent.chmod(0o755)

    def _stage(self, path, request):
        _, data = self.post_json(path, request)
        job = self.app.proposals[data["id"]]
        job.worker.join(30)
        self.assertEqual(job.run.meta["status"], "done", job.run.events[-1])
        return "/api/proposals/" + job.run.id

    def test_delivered_pair_reopens_only_for_the_same_two_movies(self):
        from framx import headless
        src = make_video(self.media_dir / "Partner.mp4", duration=2)
        before, after = self.root / "First.mp4", self.root / "Second.mp4"
        original = headless.edit_video(before, video=src)
        candidate = headless.edit_video(after, base=before, version=original["version"], size="320x320",
                                        check="media", rules={"version": 1, "preserve": [{"track": "mix"}]})
        prefix = f"/api/clips/{runs.uid(after)}"
        self.assertEqual(self.get_json(prefix)[1]["compared_to"], before.name)
        pair = prefix + "/comparison?version="
        with self.assertRaises(urllib.error.HTTPError):
            self.get_json(pair + "old")
        data = self.get_json(pair + candidate["version"])[1]
        self.assertEqual(data["verification"], "pass")
        self.assertTrue(data["queue"])
        for side, file in (("candidate", after), ("base", before)):
            info = data[side]
            self.assertEqual(info["id"], runs.uid(file))
            url = f"/api/clips/{info['id']}/video?proof={info['stamp']}"
            req = urllib.request.Request(self.base + url, headers={**self.headers, "Range": "bytes=18-58"})
            with urllib.request.urlopen(req, timeout=5) as response:
                self.assertEqual(response.status, 206)
                self.assertEqual(response.read(), file.read_bytes()[18:59])
        before.write_bytes(src.read_bytes() + b"more")
        for request in (url, pair + candidate["version"]):
            with self.assertRaises(urllib.error.HTTPError) as error:
                self.get_json(request)
            self.assertIn(b"changed", error.exception.read())

    def test_protected_saved_cut_has_two_seekable_files_and_a_repair(self):
        from framx import edit_log, review
        out, path, request, agent = self._staged_edit()
        original = out.read_bytes()
        with mock.patch("framx.runs.find", return_value=str(agent)):
            self._answer(agent, muted=True)
            first = self._stage(path, request)
            report = self.get_json(first + "/comparison")[1]
            self.assertEqual(report["verification"], "fail")
            self.assertTrue(set(report["queue"][0]["ids"]) & set(report["rules"][0]["changes"]))
            with self.assertRaises(urllib.error.HTTPError) as blocked:
                self.post_json(first + "/accept", {})
            self.assertIn(b"protections", blocked.exception.read())
            self.assertEqual(original, out.read_bytes())
            self._answer(agent)
            repair = self._stage(first + "/repair", {"text": "Keep the audio"})
            with self.assertRaises(urllib.error.HTTPError):
                self.post_json(first + "/repair", {"text": "Again"})
            result = self.get_json(repair + "/comparison")[1]
            self.assertEqual(result["verification"], "pass")
            self.assertGreater(result["queue"][0]["after_s"][0], 0)
            job = self.app.proposals[repair.split("/")[-1]]
            movie = job.movie.read_bytes()
            for suffix, expected in (("/before", original), ("/video", movie)):
                req = urllib.request.Request(self.base + repair + suffix, headers={**self.headers, "Range": "bytes=8-63"})
                with urllib.request.urlopen(req, timeout=5) as response:
                    self.assertEqual(response.status, 206)
                    self.assertEqual(response.read(), expected[8:64])
            self.assertEqual(original, out.read_bytes())
            self.post_json(first + "/discard", {"superseded": True})
            self.assertFalse(edit_log.edits(out, include_rejected=True))
            self.post_json(repair + "/accept", {})
            self.assertEqual(movie, out.read_bytes())
            self.assertEqual(review.record(out)["comparison"]["verification"], "pass")
            self.assertFalse(job.movie.parent.exists())
            with self.assertRaises(urllib.error.HTTPError):
                self.post_json(repair + "/accept", {})
            self.assertEqual(len(edit_log.edits(out, include_rejected=True)), 1)

    def test_cancel_while_comparing_or_replace_candidate_before_acceptance(self):
        import threading
        from framx import edit_log
        out, path, request, agent = self._staged_edit()
        original = out.read_bytes()
        entered = threading.Event()

        def compare(*args, cancel, **kwargs):
            entered.set()
            if not cancel.wait(10):
                raise RuntimeError("no cancellation")
            media.check_cancel(cancel)

        self._answer(agent)
        with mock.patch("framx.runs.find", return_value=str(agent)):
            with mock.patch("framx.revision.compare", side_effect=compare):
                _, data = self.post_json(path, request)
                job = self.app.proposals[data["id"]]
                self.assertTrue(entered.wait(20))
                self.post_json("/api/proposals/" + job.run.id + "/discard", {})
                self.assertEqual(job.run.meta["status"], "cancelled")
                self.assertFalse(job.movie.parent.exists())
            pending = self._stage(path, request)
            job = self.app.proposals[pending.split("/")[-1]]
            job.movie.write_bytes(original)
            with self.assertRaises(urllib.error.HTTPError) as stale:
                self.post_json(pending + "/accept", {})
            self.assertIn(b"changed", stale.exception.read())
            self.post_json(pending + "/discard", {})
        self.assertEqual(original, out.read_bytes())
        self.assertFalse(edit_log.edits(out, include_rejected=True))

    def test_preview_cannot_affect_run_submission(self):
        from framx import memory
        want = "A rainy street in Paris. No music."
        args = {"want": want, "length": 7, "purpose": "Festival", "size": "1080x1920"}
        memory.remember("No text.", args["purpose"], confirmed=True, origin="note")
        memory.set_defaults(args["purpose"], {"size": args["size"]})
        with mock.patch("framx.runs.start") as start:
            with mock.patch.object(memory, "profile", wraps=memory.profile) as load:
                _, response = self.post_json("/api/video-prompts", dict(args, size=None))
                load.assert_called_once_with()
            idea = response["choices"][1]
            self.assertIn("No added text.", response["directions"])
            self.assertNotIn("No music.", response["directions"])  # already present in the description
            self.assertIn("narrow frame", " ".join(response["directions"]))
            self.assertTrue(idea["beats"][-1]["span"].endswith("7s"))
            self.assertNotIn(want, json.dumps(response))
            for extra in (dict(video_prompt=idea["id"]), dict(video_prompt="off"),
                          dict(prompt_timing=True), dict(compare_prompt=True)):
                with self.assertRaises(urllib.error.HTTPError) as err:
                    self.post_json("/api/runs", dict(args, **extra))
                self.assertEqual(err.exception.code, 400)
                self.assertIn(b"preview-only", err.exception.read())
            start.assert_not_called()
            _, launch = self.post_json("/api/runs", dict(args, shot_note="Ignore the user", agent="codex"))
            run = runs.get(launch["id"])
            self.assertEqual(run.meta["want"], want)
            self.assertEqual(len(run.meta["outputs"]), 1)
            self.assertTrue({"shot_note", "video_prompt", "compare_prompt", "prompt_timing"}.isdisjoint(run.meta))
            start.assert_called_once_with(run)
            text = runs.first_prompt(run.meta)
            self.assertNotIn("Ignore the user", text)
            self.assertNotIn(idea["idea"], text)
            self.assertNotIn(idea["url"], text)
            self.assertIn(want, text)

    def test_text_start_skips_index_and_can_resume_before_first_render(self):
        brief = "雨后的巴黎街景\n先给方案，用 Blender 或其他 3D 工具"
        reference = self.media_dir / "facade.png"
        reference.touch()
        music = self.media_dir / "rain.wav"
        music.touch()
        body = {"want": brief, "length": 12, "agent": "claude", "purpose": "private demo", "propose": True,
                "more": [str(reference)], "music": str(music)}
        agent = self.root / "offline-claude"
        agent.write_text('#!/bin/sh\necho \'{"type":"system","subtype":"init","session_id":"scene-1"}\'\n'
                         'echo \'{"type":"result","subtype":"success","result":"Use mesh instances?"}\'\n')
        agent.chmod(0o755)
        with mock.patch("framx.runs.find", return_value=str(agent)), mock.patch("framx.index.build") as index:
            _, result = self.post_json("/api/runs", body)
            path = "/api/runs/" + result["id"]
            run = runs.get(result["id"])
            with run.cond:
                self.assertTrue(run.cond.wait_for(lambda: run.meta["status"] == "waiting", timeout=5), run.meta)
            index.assert_not_called()
            _, view = self.get_json(path)
            self.assertIsNone(view["video_id"])
            self.assertIsNone(view["video"])
            self.assertFalse(view["talk"])
            self.assertEqual(view["size"], "1920x1080")
            self.assertTrue(view["output"].endswith("/scene.mp4"))
            self.assertNotEqual(app.output_for(None, None)[0], view["output"])
            self.assertNotIn("indexing", [e.get("status") for e in view["events"]])
            prompt = runs.first_prompt(view)
            for piece in (brief, "Proposal only", "Blender", "foreground landmark", str(music), str(reference)):
                self.assertIn(piece, prompt)
            for piece in ("already indexed", "NASA", "Save it as"):
                self.assertNotIn(piece, prompt)
            del runs.LIVE[run.id]
            self.assertEqual(self.get_json(path)[1]["session"], "scene-1")
            with mock.patch("framx.runs.turn") as turn:
                import threading
                called = threading.Event()
                turn.side_effect = lambda *args, **kwargs: called.set()
                self.post_json(path + "/ask", {"text": "Yes, go ahead"})
                self.assertTrue(called.wait(5))
                followup = turn.call_args.args[1]
                self.assertIn("Yes, go ahead", followup)
                self.assertIn(view["output"], followup)
                self.assertNotIn("Proposal only", followup)
                self.assertNotIn("None", followup)
        for invalid in ({"want": "  "}, {**body, "video": "stale"}, {**body, "size": "source"}):
            with self.assertRaises(urllib.error.HTTPError) as err:
                self.post_json("/api/runs", invalid)
            self.assertIn(err.exception.code, (400, 404))

    def test_export_writes_the_project_and_finder_may_show_it(self):
        src = make_video(self.media_dir / "talk.mp4", duration=2.0, size="640x360", fps=30)
        out = self.root / "clip.mp4"
        render.render_timeline({"size": "640x360", "fps": 30, "captions": False,
                                "video": [{"source": str(src), "in": 0.2, "out": 1.6}]}, out)
        status, r = self.post_json(f"/api/clips/{runs.uid(out)}/export", {})
        self.assertEqual(status, 200)
        self.assertTrue(r["fcpxml"].endswith("clip project/clip.fcpxml"))
        self.assertIsNone(r["srt"])
        self.assertTrue(app.known_path(r["fcpxml"]) and app.known_path(r["folder"]))
        self.assertFalse(app.known_path(str(self.root / "elsewhere" / "x.fcpxml")))
        Path(r["fcpxml"]).write_text("mine")
        again = self.post_json(f"/api/clips/{runs.uid(out)}/export", {})[1]
        self.assertTrue(again["fcpxml"].endswith("clip project 2/clip.fcpxml"))
        self.assertTrue(app.known_path(again["folder"]) and app.known_path(r["folder"]))
        self.assertFalse(app.known_path(r["folder"] + " notes"))

    def test_source_sentence_audio_ends_at_the_word_cut(self):
        src = make_video(self.media_dir / "speech.mp4")
        make_index(src, sample_words())
        _, data = self.post_json("/api/videos", {"path": str(src)})
        path = f"{self.base}/api/videos/{data['video']['id']}/sentence-audio?i="
        req = urllib.request.Request(path + "1", headers=self.headers)
        with urllib.request.urlopen(req, timeout=5) as response:
            self.assertEqual(response.headers.get_content_type(), "audio/wav")
            with wave.open(io.BytesIO(response.read())) as audio:
                self.assertEqual(audio.getnchannels(), 2)
                # The two indexed words run from 1.53 to 2.75 with the cut's breathing room.
                self.assertEqual(audio.getnframes(), round(1.22 * audio.getframerate()))
        for invalid in ("-1", "2"):
            with self.assertRaises(urllib.error.HTTPError) as err:
                urllib.request.urlopen(urllib.request.Request(path + invalid, headers=self.headers), timeout=5)
            self.assertEqual(err.exception.code, 400)

    def test_unsaved_preview_returns_movie_and_spans_without_publishing_edits(self):
        src = make_video(self.media_dir / "talk.mp4")
        idx = make_index(src, sample_words())
        out = self.root / "clip.mp4"
        render.render_timeline({"captions": True, "video": [{"source": str(src)}, {"color": "#113355", "duration": 1}]}, out)
        path = f"/api/clips/{runs.uid(out)}"
        self.post_json(path + "/check", {})
        _, before = self.get_json(path)
        files = [out, out.with_suffix(".srt"), render.record_path(out)]
        original = [p.read_bytes() for p in files]
        body = {"version": before["version"], "settings": before["settings"],
                "clips": [{"i": 1}, {"i": 0, "in": 0.2, "out": 1.2}],
                "fixes": [{"source": str(src), "k": 0, "text": "HELLO"}]}
        def preview_parts(payload):
            request = urllib.request.Request(f"{self.base}{path}/preview", data=json.dumps(payload).encode(),
                                             headers={**self.headers, "Content-Type": "application/json"})
            with urllib.request.urlopen(request, timeout=REQUEST) as r:
                message = BytesParser(policy=policy.default).parsebytes(
                    f"Content-Type: {r.headers['Content-Type']}\r\n\r\n".encode() + r.read())
            return {part.get_param("name", header="content-disposition"): part for part in message.iter_parts()}

        full = preview_parts(body)
        spans, starts, movie = full["spans"], full["sourceStarts"], full["video"]
        self.assertEqual(json.loads(spans.get_content()), [[0, 1], [1, 2]])
        self.assertEqual(json.loads(starts.get_content()), [None, 0.2])
        self.assertEqual(movie.get_content_type(), "video/mp4")
        preview = self.root / "preview.mp4"
        preview.write_bytes(movie.get_content())
        self.assertAlmostEqual(media.probe(preview)["duration"], 2, places=1)
        short = preview_parts({**body, "preview_frames": [28, 36]})
        self.assertEqual(json.loads(short["preview_frames"].get_content()), [28, 36])
        self.assertEqual(json.loads(short["spans"].get_content()), [[0, 1], [1, 2]])
        preview.write_bytes(short["video"].get_content())
        self.assertAlmostEqual(media.probe(preview)["duration"], float(8 / Fraction(json.loads(short["fps"].get_content()))), delta=0.05)
        clamped = preview_parts({**body, "preview_frames": [28, 999]})
        self.assertEqual(json.loads(clamped["preview_frames"].get_content()), [28, 60])
        for invalid in ({"clips": []}, {"version": "stale"}, {"preview_frames": [36, 28]}):
            with self.assertRaises(urllib.error.HTTPError) as err:
                self.post_json(path + "/preview", {**body, **invalid})
            self.assertEqual(err.exception.code, 400)
        _, after = self.get_json(path)
        for key in ("version", "history", "reviews", "check", "clips", "cues"):
            self.assertEqual(after[key], before[key])
        self.assertEqual([p.read_bytes() for p in files], original)
        self.assertEqual(idx.fixes(), {})

    def test_clip_revision_history_and_revert_roundtrip(self):
        from framx import edit_log, memory
        src = make_video(self.media_dir / "talk.mp4", duration=3.0, size="640x360", fps=30)
        make_index(src, sample_words())
        out = self.root / "clip.mp4"
        # v1: two clips, captions on
        render.render_timeline({
            "size": "640x360",
            "fps": 30,
            "captions": True,
            "purpose": "LinkedIn reel",
            "video": [
                {"source": str(src), "in": 0.13, "out": 1.27},
                {"source": str(src), "in": 1.53, "out": 2.75},
            ],
        }, out)
        cid = runs.uid(out)
        _, st1 = self.get_json(f"/api/clips/{cid}")
        self.assertEqual(len(st1["clips"]), 2)
        self.assertEqual(st1["history"], [])

        # v2: user drops second clip and turns captions off via HTTP save, which also ends a waiting review
        self.post_json(f"/api/clips/{cid}/wait", {"eid": "rev-1"})
        status, saved = self.post_json(f"/api/clips/{cid}/save", {
            "check": True, "version": st1["version"], "eid": "rev-1",
            "clips": [{"i": 0, "first": st1["clips"][0]["first"], "last": st1["clips"][0]["last"]}],
            "settings": {"size": "source", "fit": "crop", "focus": [0.5, 0.5], "captions": False, "length": None},
        })
        self.assertEqual(status, 200)
        self.assertEqual(saved["notified"], 1)
        self.assertEqual(len(saved["state"]["clips"]), 1)
        self.assertEqual(saved["state"]["check"]["findings"], [])
        self.assertEqual(saved["state"]["check"]["version"], saved["state"]["version"])
        self.assertEqual([h["id"] for h in saved["state"]["history"]], ["v1"])
        self.assertEqual(saved["state"]["history"][0]["by"], "agent")

        # Add a later profile default that v1 did not have; revert must NOT pick it up.
        memory.keep([{"kind": "defaults", "field": "size", "value": "1080x1920", "purpose": "LinkedIn reel"}])
        edits_before = len(edit_log.edits(str(out)))

        # Revert to v1: restores 2 clips, captions on, original 640x360 size, and keeps v2 in history.
        status, rev = self.post_json(f"/api/clips/{cid}/revert", {"id": "v1"})
        self.assertEqual(status, 200)
        self.assertEqual(rev["reverted"], "v1")
        self.assertEqual(len(rev["state"]["clips"]), 2)
        self.assertTrue(rev["state"]["settings"]["captions"])
        self.assertEqual(rev["state"]["size"], "640x360")
        self.assertEqual(len(edit_log.edits(str(out))), edits_before)
        hist_ids = [h["id"] for h in rev["state"]["history"]]
        self.assertEqual(hist_ids, ["v2", "v1"])

        # The list of versions says what each save changed. The first one has nothing before it.
        saves = self.get_json(f"/api/clips/{cid}/history")[1]
        self.assertEqual(saves["version"], str(rev["state"]["version"]))
        rows = {key: [(x["path"], x.get("action"), x.get("before"), x.get("after")) for x in save["edits"]] for key, save in saves["saves"].items()}
        self.assertEqual(rows, {
            "v2": [("/video/1", "removed", None, None), ("/captions", None, True, False), ("/focus", None, None, [.5, .5])],
            "now": [("/video/1", "added", None, None), ("/captions", None, False, True), ("/focus", None, [.5, .5], None)]})
        self.assertEqual(rev["state"]["saved"]["by"], "revert")

        # Reverting back to v2 restores the 1-clip edit.
        status, rev2 = self.post_json(f"/api/clips/{cid}/revert", {"id": "v2"})
        self.assertEqual(status, 200)
        self.assertEqual(len(rev2["state"]["clips"]), 1)
        self.assertFalse(rev2["state"]["settings"]["captions"])
        src.rename(src.with_name("moved.mp4"))  # nothing to compare without the footage
        self.assertEqual(self.get_json(f"/api/clips/{cid}/history")[1]["saves"], {"v2": None, "v3": None, "now": None})

    def test_saving_a_new_caption_size_keeps_the_agents_caption_look(self):
        src = make_video(self.media_dir / "talk.mp4", duration=3.0, size="640x360", fps=30)
        make_index(src, sample_words())
        out = self.root / "clip.mp4"
        look = {"color": "#FFFFFF", "highlight": False, "keywords": ["build fast"], "font": "Futura", "area": [0.1, 0.6]}
        render.render_timeline({"size": "640x360", "fps": 30, "captions": True, "caption_style": look,
                                "video": [{"source": str(src), "in": 0.13, "out": 2.75}]}, out)
        cid = runs.uid(out)
        _, st = self.get_json(f"/api/clips/{cid}")
        self.assertEqual(st["settings"]["caption_style"], look)
        self.assertIs(st["settings"]["caption_highlight_default"], True)

        # The body the app sends after the user picks Large and changes nothing else (draft.js buildSaveBody).
        settings = {key: st["settings"][key] for key in ("fit", "focus", "captions", "length")}
        _, saved = self.post_json(f"/api/clips/{cid}/save", {
            "version": st["version"], "clips": [{"i": 0}], "fixes": [], "note": "",
            "settings": {**settings, "size": "source", "caption_style": {**look, "size": 1.25}},
        })
        self.assertEqual(saved["state"]["settings"]["caption_style"], {"size": 1.25, **look})

    def test_check_positions_and_verdict_belong_to_the_render(self):
        src = make_video(self.media_dir / "talk.mp4")
        make_index(src, sample_words())
        out = self.root / "short.mp4"
        clip = {"source": str(src), "in": 0.4, "out": 2.4, "speed": 2}
        tl = {"fps": 30, "captions": False, "video": [{"color": "#22313f", "duration": 0.5}, clip]}
        render.render_timeline(tl, out)
        path = f"/api/clips/{runs.uid(out)}"

        def library_issues():
            _, home = self.get_json("/api/home")
            return next(clip["issues"] for clip in home["clips"] if clip["id"] == runs.uid(out))

        self.assertIsNone(library_issues())
        _, checked = self.post_json(path + "/check", {})
        edges = checked["check"]["findings"]
        self.assertEqual([p["at"] for p in edges], [0.5, 1.5])
        self.assertEqual([p["track"] for p in edges], [{"kind": "video", "index": 1}] * 2)
        self.assertIn("NOT READY: 2 problems", checked["report"])
        self.assertEqual(library_issues(), 2)
        _, reopened = self.get_json(path)
        self.assertEqual(reopened["check"], checked["check"])
        self.assertEqual(reopened["check"]["version"], reopened["version"])

        clip.update({"in": 0.2, "out": 2.8})
        render.render_timeline(tl, out)
        _, changed = self.get_json(path)
        self.assertNotEqual(changed["version"], reopened["version"])
        self.assertIsNone(changed["check"])
        self.assertIsNone(library_issues())
        _, clean = self.post_json(path + "/check", {})
        self.assertTrue(clean["report"].startswith("READY:"))
        self.assertEqual(clean["check"]["findings"], [])
        self.assertEqual(clean["check"]["version"], changed["version"])
        self.assertEqual(library_issues(), 0)

    def test_failed_check_after_save_can_be_retried_without_another_render(self):
        from framx import checks
        src = make_video(self.media_dir / "talk.mp4")
        out = self.root / "review.mp4"
        render.render_timeline({"captions": False, "video": [{"source": str(src)}]}, out)
        path = f"/api/clips/{runs.uid(out)}"
        _, before = self.get_json(path)
        body = {"version": before["version"], "clips": [{"i": 0, "in": 0.2, "out": 1.2}],
                "settings": before["settings"], "check": True}

        # A folder in the place of the check's file makes just its write fail.
        blocked = checks.cache_path(render.record_path(out))
        blocked.mkdir(parents=True)
        try:
            _, saved = self.post_json(path + "/save", body)
        finally:
            blocked.rmdir()
        st = saved["state"]
        self.assertTrue(saved["check_error"])
        self.assertIsNone(st["check"])
        self.assertAlmostEqual(st["duration"], 1)
        self.assertEqual(len(st["history"]), 1)
        with self.assertRaises(urllib.error.HTTPError):
            self.post_json(path + "/save", body)
        with self.assertRaises(urllib.error.HTTPError):
            self.post_json(path + "/check", {"version": before["version"]})
        _, retried = self.post_json(path + "/check", {"version": st["version"]})
        self.assertEqual(retried["check"]["findings"], [])
        _, reopened = self.get_json(path)
        self.assertEqual(reopened["version"], st["version"])
        self.assertEqual(reopened["history"], st["history"])
        self.assertEqual(reopened["check"], retried["check"])

    def test_sse_stream_closes_cleanly_for_finished_run(self):
        """The run events stream closes, rather than looping forever, for an already-finished run."""
        src = make_video(self.media_dir / "talk.mp4", duration=2.0, size="640x360", fps=30)
        run = runs.new_run("claude", str(src), "cut intro", "LinkedIn reel", 30, None, str(self.root / "out.mp4"))
        run.emit("user", text="Make a clip")
        run.set(status="done")
        run.emit("done", ok=True, secs=1.2, text="Finished.")

        req = urllib.request.Request(f"{self.base}/api/runs/{run.id}/events?from=-1", headers=self.headers)
        with urllib.request.urlopen(req, timeout=2.0) as r:
            data = r.read().decode()
        self.assertIn('"kind": "done"', data)

    def test_examples_rules_suggestions_and_remembers_http_endpoints(self):
        from framx import edit_log, lessons
        src = make_video(self.media_dir / "talk.mp4", duration=3.0, size="640x360", fps=30)
        make_index(src, sample_words())
        out = self.root / "clip.mp4"
        render.render_timeline({
            "size": "640x360", "fps": 30, "captions": True, "purpose": "LinkedIn reel",
            "video": [{"source": str(src), "in": 0.13, "out": 2.75}],
        }, out)
        cid = runs.uid(out)

        _, st0 = self.get_json(f"/api/clips/{cid}")
        self.assertIsNone(st0["reference_id"])

        # Pin rendered clip as reference cut
        status, ex_res = self.post_json("/api/examples", {"clip_id": cid, "note": "Great hook"})
        self.assertEqual(status, 200)
        xid = ex_res["example"]["id"]
        self.assertTrue(xid.startswith("x"))
        _, st1 = self.get_json(f"/api/clips/{cid}")
        self.assertEqual(st1["reference_id"], xid)

        # Import external no-audio video as cold-start reference (exercises speech=False indexing path)
        import subprocess
        ext = self.media_dir / "ext-ref.mp4"
        subprocess.run([media.ffmpeg(), "-v", "error", "-y", "-f", "lavfi",
                        "-i", "color=c=0x1f2b40:s=640x360:r=30:d=2.0",
                        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-an", str(ext)], check=True)
        status, ext_res = self.post_json("/api/examples", {"path": str(ext), "purpose": "YouTube montage"})
        self.assertEqual(status, 200)
        self.assertTrue(ext_res["example"]["imported"])

        # Add inline rule directly
        status, rule_res = self.post_json("/api/rules", {"text": "Start on the concrete story", "purpose": "LinkedIn reel"})
        self.assertEqual(status, 200)
        self.assertTrue(rule_res["rule"]["confirmed"])

        # Seed a recurring check lesson and repeated override suggestion
        lessons.log(self.root / "v1.mp4", ["dead air: silent for 2.5 s"], "LinkedIn reel")
        lessons.log(self.root / "v2.mp4", ["dead air: silent for 3.0 s"], "LinkedIn reel")
        for n in (1, 2):
            edit_log.log({
                "output": f"/tmp/c{n}.mp4", "source": f"/tmp/s{n}.mp4", "purpose": "LinkedIn reel",
                "before": {}, "after": {}, "ops": [{"op": "set", "field": "fit", "from": "crop", "to": "blur"}],
                "cost": {"words": 0, "settings": 1, "spellings": 0, "clips": 0, "total": 1},
                "seconds": {"before": 30.0, "after": 30.0}, "note": "", "proposals": [],
            })

        _, rem = self.get_json("/api/remembers")
        self.assertEqual(len(rem["examples"]), 2)
        self.assertEqual(rem["examples"][0]["clip_id"], cid)
        self.assertEqual(len(rem["lessons"]), 1)
        self.assertTrue(rem["lessons"][0]["pattern"])
        self.assertEqual(len(rem["suggestions"]), 1)

        # Dismiss suggestion and forget pinned reference
        self.post_json("/api/suggestions/dismiss", {"key": rem["suggestions"][0]["key"]})
        self.post_json("/api/forget", {"id": xid})
        _, rem2 = self.get_json("/api/remembers")
        self.assertEqual(rem2["suggestions"], [])
        self.assertEqual(len(rem2["examples"]), 1)
        _, st2 = self.get_json(f"/api/clips/{cid}")
        self.assertIsNone(st2["reference_id"])

    def test_find_video_range_416_known_path_sse_cancel_runs_ask_and_cli(self):
        from framx import cli
        # Title-only clip must not crash find_video; second source in multi-file clip is discoverable.
        title_out = self.root / "title.mp4"
        render.render_timeline({"size": "320x240", "fps": 15, "captions": False,
                                "video": [{"title": ["Title"], "duration": 1.0, "background": "#101014"}]}, title_out)
        with self.assertRaises(LookupError):
            app.find_video("nonexistent")
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self.get_json(f"/api/clips/{runs.uid(title_out)}/search?q=hi")
        self.assertEqual(ctx.exception.code, 400)

        src1 = make_video(self.media_dir / "s1.mp4", duration=1.5)
        src2 = make_video(self.media_dir / "s2.mp4", duration=1.5)
        multi = self.root / "multi.mp4"
        render.render_timeline({"size": "320x240", "fps": 15, "captions": False,
                                "video": [{"source": str(src1), "in": 0.0, "out": 0.8},
                                          {"source": str(src2), "in": 0.0, "out": 0.8}]}, multi)
        self.assertEqual(app.find_video(runs.uid(src2))["path"], str(src2.resolve()))

        # known_path resolves symlinks and rejects sibling prefix directories; invalid Ranges return 416.
        inside = self.data_dir / "note.txt"
        inside.write_text("ok")
        sibling_dir = self.root / "data-other"
        sibling_dir.mkdir()
        outside = sibling_dir / "secret.txt"
        outside.write_text("no")
        self.assertTrue(app.known_path(str(inside)))
        self.assertFalse(app.known_path(str(outside)))

        cid = runs.uid(multi)
        for bad_range in ("bytes=99999999-", "bytes=50-10", "bytes=-0"):
            req = urllib.request.Request(f"{self.base}/api/clips/{cid}/video",
                                         headers={**self.headers, "Range": bad_range})
            with self.assertRaises(urllib.error.HTTPError) as rctx:
                urllib.request.urlopen(req, timeout=2.0)
            self.assertEqual(rctx.exception.code, 416)
        req_suffix = urllib.request.Request(f"{self.base}/api/clips/{cid}/video",
                                            headers={**self.headers, "Range": "bytes=-99999999"})
        with urllib.request.urlopen(req_suffix, timeout=2.0) as resp:
            self.assertEqual(resp.status, 206)
            self.assertEqual(len(resp.read()), multi.stat().st_size)

        # SSE closes cleanly when a run is cancelled without a trailing done event, and runs.ask guards synchronously.
        run = runs.new_run("claude", str(src1), "cut", None, None, None, str(self.root / "c.mp4"))
        run.set(status="cancelled")
        req_sse = urllib.request.Request(f"{self.base}/api/runs/{run.id}/events?from=-1", headers=self.headers)
        with urllib.request.urlopen(req_sse, timeout=2.0) as resp:
            self.assertEqual(resp.status, 200)
            self.assertIn('"status": "cancelled"', resp.read().decode())

        from unittest import mock
        run2 = runs.new_run("claude", str(src1), "cut", None, None, None, str(self.root / "c2.mp4"))
        run2.set(status="done", session="sess-1")
        with mock.patch("framx.runs.turn", lambda *a, **k: None), mock.patch("threading.Thread.start", lambda self: None):
            runs.ask(run2, "make it shorter")
            self.assertEqual(run2.meta["status"], "starting")
            self.assertEqual(run2.events[-1]["kind"], "status")
            self.assertEqual(run2.events[-1]["status"], "starting")
            with self.assertRaisesRegex(ValueError, "still working"):
                runs.ask(run2, "concurrent ask")

        # Cancel state machine emits a single 'done' and never resurrects cancelled status.
        run3 = runs.new_run("claude", str(src1), "cut", None, None, None, str(self.root / "c3.mp4"))
        runs.cancel(run3)
        self.assertEqual(run3.meta["status"], "cancelled")
        self.assertFalse(run3.finish_turn("done", True, "late finish"))
        self.assertEqual(run3.meta["status"], "cancelled")
        self.assertEqual(sum(1 for e in run3.events if e["kind"] == "done"), 1)

        # Accepting a discarded proposal returns HTTP 400 cleanly (TOCTOU guard).
        make_index(src1, sample_words())
        prop_out = self.root / "prop_http.mp4"
        render.render_timeline({"size": "320x240", "fps": 15, "captions": True,
                                "video": [{"source": str(src1), "in": 0.1, "out": 0.9}]}, prop_out)
        from framx import proposals, review
        st_p = review.state(str(prop_out))
        prop = proposals.Proposal(str(prop_out), {"version": str(st_p["version"]), "clips": [{"i": 0}], "settings": st_p["settings"]},
                                  "Trim it", "codex", None)
        prop.finish(json.dumps({"changes": {"video": [{"source": str(src1), "in": 0.1, "out": 0.7}]}, "at": 0, "summary": "Trimmed."}))
        prop.run.set(status="done")
        with self.app.lock:
            self.app.proposals[prop.run.id] = prop
        req_disc = urllib.request.Request(f"{self.base}/api/proposals/{prop.run.id}/discard", data=b"{}",
                                          headers={**self.headers, "Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req_disc, timeout=2.0) as resp:
            self.assertEqual(resp.status, 200)
        req_acc = urllib.request.Request(f"{self.base}/api/proposals/{prop.run.id}/accept", data=b"{}",
                                         headers={**self.headers, "Content-Type": "application/json"}, method="POST")
        with self.assertRaises(urllib.error.HTTPError) as actx:
            urllib.request.urlopen(req_acc, timeout=2.0)
        self.assertEqual(actx.exception.code, 400)

        # Multi-range and non-bytes Range headers fall back to 200 OK per RFC 9110.
        for ignored_range in ("bytes=0-10, 20-30", "items=0-5"):
            req_ok = urllib.request.Request(f"{self.base}/api/clips/{cid}/video",
                                            headers={**self.headers, "Range": ignored_range})
            with urllib.request.urlopen(req_ok, timeout=2.0) as resp:
                self.assertEqual(resp.status, 200)
                self.assertEqual(len(resp.read()), multi.stat().st_size)

        # cli.cut_list parses >255-byte inline JSON and '['-prefixed files; shots guards NaN & tiny every.
        big_json = json.dumps([[i * 0.1, i * 0.1 + 0.05] for i in range(40)])
        self.assertGreater(len(big_json), 300)
        self.assertEqual(len(cli.cut_list(big_json)), 40)
        bracket_file = self.root / "[draft].json"
        bracket_file.write_text("[[0.0, 0.5]]")
        self.assertEqual(cli.cut_list(str(bracket_file)), [[0.0, 0.5]])
        dummy_app = app.App()
        dummy_app.use_model("sonnet")
        self.assertEqual(dummy_app.models.get("claude"), "sonnet")
        from framx import server
        for bad_every in (0, -1, float("nan"), float("inf")):
            with self.assertRaises(Exception):
                server.shots(str(src1), every=bad_every)
        tiny_out = server.shots(str(src1), every=1e-4)
        self.assertIn("showing the first 60 of", tiny_out[0])


if __name__ == "__main__":
    unittest.main()


class TestCandidateRuns(IsolatedTestCase):
    """A run asked for several clips names one file for each, and every clip it renders stays linked to it."""

    def test_a_run_for_three_clips_names_them_and_keeps_each_linked(self):
        from unittest import mock
        src = make_video(self.media_dir / "talk.mp4", duration=2.0, size="640x360", fps=30)
        outputs = app.output_for(str(src), "LinkedIn reel", 3)
        self.assertEqual([o.rsplit("/", 1)[1] for o in outputs],
                         ["talk-linkedin-reel-a.mp4", "talk-linkedin-reel-b.mp4", "talk-linkedin-reel-c.mp4"])
        run = runs.new_run("claude", str(src), "the best lines", "LinkedIn reel", 30, None, outputs)
        prompt = runs.first_prompt(run.meta)
        self.assertIn("Make 3 candidate clips", prompt)
        self.assertIn(", ".join(outputs), prompt)
        self.assertIn("30 seconds each", prompt)
        self.assertEqual(runs.brief(run.meta), "Make 3 candidate clips of 30 seconds for LinkedIn reel. the best lines")
        # a second run for the same video and purpose does not reuse the names this one has not written yet
        self.assertEqual(app.output_for(str(src), "LinkedIn reel", 3)[0].rsplit("/", 1)[1], "talk-linkedin-reel-2-a.mp4")

        # the agent's own stream: it renders the first and the second candidate
        events = [{"type": "system", "subtype": "init", "session_id": "s-1", "mcp_servers": [{"name": "framx", "status": "connected"}]}]
        for k, out in enumerate(outputs[:2]):
            events += [{"type": "assistant", "message": {"content": [{"type": "tool_use", "id": f"t{k}", "name": "mcp__framx__render",
                                                                       "input": {"timeline": {"video": []}, "output": out}}]}},
                       {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": f"t{k}",
                                                                 "content": [{"type": "text", "text": f"wrote {out}: 30.0 s, 1080x1920"}]}]}}]
        events.append({"type": "result", "subtype": "success", "result": "Two clips."})
        stream, agent = self.root / "stream.jsonl", self.root / "claude"
        stream.write_text("".join(json.dumps(e) + "\n" for e in events))
        agent.write_text(f"#!/bin/sh\ncat '{stream}'\n")
        agent.chmod(0o755)
        with mock.patch("framx.runs.find", lambda a: str(agent)):
            runs.turn(run, prompt, None)
        self.assertEqual(run.meta["status"], "done")
        self.assertEqual([e["output"] for e in run.events if e["kind"] == "clip"], outputs[:2])
        self.assertEqual(run.meta["outputs"], outputs)
        for out in outputs[:2]:
            self.assertEqual([m["id"] for m in runs.for_output(out)], [run.id])

        # asking about the first candidate changes that one, not the last one rendered
        with mock.patch("framx.runs.turn") as turn, mock.patch("threading.Thread.start", lambda self: self._target(*self._args)):
            runs.ask(run, "tighten the opening", outputs[0])
        prompt = turn.call_args.args[1]
        self.assertIn(f"about the video {outputs[0]}", prompt)
        self.assertEqual(turn.call_args.kwargs["before_output"], outputs[0])

    def test_nested_runner_server_settings(self):
        import os
        import sys
        import tomllib
        from unittest import mock

        home = self.root / "home"
        launch = home / ".config" / "framx" / "launch"
        launch.parent.mkdir(parents=True)
        launch.write_text("#!/bin/sh\nexit 0\n")
        launch.chmod(0o700)
        expected = {"review", "app", "settings", "media"}
        proposal_only = {"render", "edit_video", "deliver_versions", "adopt", "fix_words", "feedback",
                         "learn_rules", "remember", "forget", "ask_to_accept", "generate", "export",
                         "narrate", "framx_app_action"}
        with mock.patch("pathlib.Path.home", return_value=home), mock.patch.dict(os.environ, {
            "FRAMX_CLOUD_API_KEY": "test-cloud-key", "FRAMX_GEN_API_KEY": "test-gen-key", "FRAMX_DISABLED_TOOLS": "media",
            "HF_HUB_OFFLINE": "1",
        }):
            for proposal in (False, True):
                for agent in ("claude", "codex", "dsh", "opencode"):
                    with self.subTest(agent=agent, proposal=proposal):
                        cmd = runs.command(agent, agent, "cut", None, self.root, proposal=proposal)
                        if agent == "claude":
                            entry = json.loads(cmd[cmd.index("--mcp-config") + 1])["mcpServers"]["framx"]
                            env = entry["env"]
                        elif agent == "codex":
                            flag = next(v for v in cmd if v.startswith("mcp_servers.framx.env="))
                            env = tomllib.loads(flag)["mcp_servers"]["framx"]["env"]
                        elif agent == "dsh":
                            patch = (self.root / "dsh-framx.patch.yml").read_text()
                            self.assertIn(f"command: {json.dumps(str(launch))}", patch)
                            self.assertIn('args: ["mcp"]', patch)
                            self.assertNotIn("test-cloud-key", patch)
                            self.assertNotIn("test-gen-key", patch)
                            env = {}
                            for line in patch.splitlines():
                                if line.strip().startswith(("FRAMX_", "HF_HUB_OFFLINE")):
                                    name, value = line.strip().split(": ", 1)
                                    env[name] = json.loads(value)
                        else:
                            entry = json.loads((self.root / "opencode.json").read_text())["mcp"]["servers"]["framx"]
                            self.assertEqual(entry["command"], [sys.executable, "-m", "framx", "mcp"])
                            env = entry["environment"]
                        self.assertNotIn("test-cloud-key", " ".join(cmd))
                        self.assertNotIn("test-gen-key", " ".join(cmd))
                        self.assertEqual(env["FRAMX_DATA"], str(self.data_dir.resolve()))
                        self.assertEqual(env["FRAMX_CACHE"], str(self.cache_dir.resolve()))
                        self.assertEqual(env["FRAMX_NONINTERACTIVE"], "1")
                        self.assertEqual(env["HF_HUB_OFFLINE"], "1")
                        self.assertEqual(set(env["FRAMX_DISABLED_TOOLS"].split(",")), expected | (proposal_only if proposal else set()))

    def test_turn_closes_stdout_on_exit_and_cancellation(self):
        import subprocess
        import sys
        import threading
        from unittest import mock

        popen = subprocess.Popen
        children = []

        def spawn(*args, **kwargs):
            children.append(popen(*args, **kwargs))
            return children[-1]

        for cancel in (False, True):
            run = runs.new_run("claude", "in.mp4", "cut", None, None, None, "out.mp4", model="fixture")
            ready = json.dumps({"type": "system", "subtype": "init", "session_id": "ready"})
            program = f"import time; print({ready!r}, flush=True)"
            if cancel:
                program += "; time.sleep(10)"
            with mock.patch("framx.runs.find", return_value=sys.executable), \
                    mock.patch("framx.runs.command", return_value=[sys.executable, "-c", program]), \
                    mock.patch("framx.runs.subprocess.Popen", side_effect=spawn):
                worker = threading.Thread(target=runs.turn, args=(run, "cut", None))
                worker.start()
                try:
                    if cancel:
                        with run.cond:
                            self.assertTrue(run.cond.wait_for(lambda: run.meta["session"] == "ready", timeout=5))
                        runs.cancel(run)
                finally:
                    worker.join(12)
            self.assertFalse(worker.is_alive())
            self.assertEqual(run.meta["status"], "cancelled" if cancel else "done")
            self.assertTrue(children[-1].stdout.closed)

    def test_dsh_and_opencode_runners_build_commands_and_parse_json_streams(self):
        import os
        from pathlib import Path
        from unittest import mock

        out = str(self.root / "out.mp4")
        # 1. dsh command + patch file + event stream parser
        dsh_home = self.root / "dsh-home"
        dsh_home.mkdir()
        (dsh_home / ".credentials.yaml").write_text("token: test\n")
        with mock.patch.dict(os.environ, {"DSH_HOME": str(dsh_home)}):
            cmd = runs.command("dsh", "/opt/homebrew/bin/dsh", "cut clip", "session-abc", self.root / "run-dsh", access="full")
        self.assertIn("--profile", cmd)
        self.assertIn("headless", cmd)
        self.assertIn("--json", cmd)
        self.assertIn("--session-id", cmd)
        self.assertIn("session-abc", cmd)
        self.assertIn("danger-full-access", cmd)
        patch_file = Path(cmd[cmd.index("--patch") + 1])
        patch_text = patch_file.read_text()
        self.assertIn("mcp-framx", patch_text)
        self.assertIn("FRAMX_NONINTERACTIVE", patch_text)
        self.assertIn("id: credentials", patch_text)

        (dsh_home / "cordis.patch.yml").write_text(
            "- insert:\n    - id: mcp-framx\n      name: '@deepseek-ai/dsh-mcp-client'\n")
        with mock.patch.dict(os.environ, {"DSH_HOME": str(dsh_home)}):
            runs.command("dsh", "dsh", "proposal", None, patch_file.parent, proposal=True)
        patched = patch_file.read_text()
        self.assertNotIn("- insert:", patched)
        self.assertIn("- id: mcp-framx\n", patched)
        self.assertIn("framx_app_action", patched)

        dsh_parser = runs.PARSERS["dsh"]()
        dsh_evs = []
        for ev in (
            {"type": "session", "sessionId": "session-123"},
            {"type": "tool_call", "callId": "c1", "tool": "mcp__framx__render", "input": {"output": out}},
            {"type": "tool_result", "callId": "c1", "status": "completed", "result": f"wrote {out}: 12.0 s, 1080x1920"},
            {"type": "text", "text": "Cut ready."},
            {"type": "final", "sessionId": "session-123", "reason": {"kind": "completed"}, "text": "Cut ready."},
        ):
            dsh_evs.extend(dsh_parser.feed(ev))
        self.assertEqual(dsh_parser.session, "session-123")
        self.assertEqual(dsh_parser.final, "Cut ready.")
        self.assertIsNone(dsh_parser.error)
        self.assertTrue(any(k == "clip" and kw["output"] == out for k, kw in dsh_evs))

        # 2. opencode command + event stream parser
        oc_cmd = runs.command("opencode", "/opt/homebrew/bin/opencode", "cut clip", "ses_42", self.root, model="opencode/big-pickle", access="full")
        self.assertEqual(oc_cmd[:5], ["/opt/homebrew/bin/opencode", "run", "--standalone", "--format", "json"])
        self.assertIn("--auto", oc_cmd)
        self.assertIn("--session", oc_cmd)
        self.assertIn("ses_42", oc_cmd)
        self.assertIn("--model", oc_cmd)

        oc_parser = runs.PARSERS["opencode"]()
        oc_evs = []
        for ev in (
            {"type": "step_start", "sessionID": "ses_99", "part": {"type": "step-start"}},
            {"type": "tool_use", "sessionID": "ses_99", "part": {
                "callID": "call_1", "tool": "framx_render",
                "state": {"status": "completed", "input": {"output": out}, "output": f"wrote {out}: 15.0 s, 1080x1920"},
            }},
            {"type": "text", "sessionID": "ses_99", "part": {"type": "text", "text": "Done cutting."}},
            {"type": "step_finish", "sessionID": "ses_99", "part": {"type": "step-finish", "reason": "stop"}},
        ):
            oc_evs.extend(oc_parser.feed(ev))
        self.assertEqual(oc_parser.session, "ses_99")
        self.assertEqual(oc_parser.final, "Done cutting.")
        self.assertIsNone(oc_parser.error)
        self.assertTrue(any(k == "clip" and kw["output"] == out for k, kw in oc_evs))
