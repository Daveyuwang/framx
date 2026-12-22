"""Problems the user accepts. Every finding has a kind whose tier says whether it can be accepted; the agent can only
ask, through ask_to_accept; the user accepts in the app, for one render or, for a still picture, for clips like it;
check_video and every saved report apply what the user accepted whenever they are read."""
import ast
import asyncio
import json
import os
from unittest import mock
import re
import urllib.error
import urllib.request
import wave
from pathlib import Path

import numpy as np
from mcp import Client

from framx import app, capcheck, checks, feedback, lessons, render, review, runs, server, sound
from tests.helpers import IsolatedTestCase, make_index, make_video, rework, sample_words

SRC = Path(__file__).resolve().parents[1] / "src" / "framx"


async def list_tools() -> dict:
    async with Client(server.mcp, mode="legacy") as client:
        return {t.name: t for t in (await client.list_tools()).tools}


def call(name: str, args: dict) -> tuple[bool, str]:
    """A tool call through the MCP client, as an agent makes it: (failed, text)."""
    async def run():
        async with Client(server.mcp, mode="legacy") as client:
            r = await client.call_tool(name, args)
            return r.is_error, r.content[0].text
    return asyncio.run(run())


class TestAccept(IsolatedTestCase):

    def setUp(self):
        super().setUp()
        self.app = None

    def tearDown(self):
        if self.app and self.app.server:
            self.app.server.shutdown()
            self.app.server.server_close()
        super().tearDown()

    def url(self, path: str) -> str:
        """The address of an API path of the app, started on first use."""
        if not self.app:
            self.app = app.App()
            self.port = self.app.start(0)
        return f"http://127.0.0.1:{self.port}/api/{path}"

    def post(self, path: str, body: dict) -> tuple[int, dict]:
        """POST to the app's API with its key, as the editor does."""
        req = urllib.request.Request(self.url(path), data=json.dumps(body).encode(),
                                     headers={"X-Framx-Key": self.app.key, "Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def get(self, path: str) -> dict:
        req = urllib.request.Request(self.url(path), headers={"X-Framx-Key": self.app.key})
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read())

    def accept(self, out: Path, issue: dict, scope="clip", action="accept") -> tuple[int, dict]:
        """The user's click on a finding in the editor's Checks tab, with the key the editor sends."""
        key = [issue["kind"], issue.get("track"), issue["at"], issue["end"], issue["title"], issue["detail"]]
        return self.post("exceptions", {"clip": runs.uid(out), "version": str(out.stat().st_mtime_ns), "action": action,
                                        "scope": scope, "key": key})

    def report(self, out: Path) -> dict:
        return checks.latest(render.record_path(out), str(out.stat().st_mtime_ns))

    def test_every_finding_names_a_kind_with_a_tier(self):
        calls = []
        for path in sorted(SRC.rglob("*.py")):
            for node in ast.walk(ast.parse(path.read_text())):
                if isinstance(node, ast.Call) and getattr(node.func, "id", getattr(node.func, "attr", None)) == "finding":
                    kind = next((k.value for k in node.keywords if k.arg == "kind"), None)
                    calls.append((path.name, node.lineno, kind.value if isinstance(kind, ast.Constant) else kind))
        self.assertGreaterEqual(len(calls), 25)
        self.assertEqual([c for c in calls if c[2] not in checks.TIERS], [])
        by_tier = {t: {k for k, x in checks.TIERS.items() if x == t} for t in ("never", "clip", "purpose")}
        self.assertEqual(by_tier["never"], {"frames_missing", "transparency_lost", "changed_after", "clipped_sound",
                                            "caption_unread", "caption_words", "caption_carryover", "caption_timing",
                                            "shot_stale"})
        self.assertEqual(by_tier["clip"], {"caption_listen", "clipped_word", "flash", "subject_cut", "dead_air",
                                           "covers_captions", "cue_lost", "face_shows",
                                           "shot_preview", "shot_source_changed", "shot_timing"})
        self.assertEqual(by_tier["purpose"], {"still_picture", "missing_subtitle", "caption_under_buttons", "music_off_bar",
                                              "music_mid_phrase"})
        self.assertEqual(checks.tier("something_new"), "never")
        self.assertEqual(set(checks.TIERS) - set(lessons.READS), set())  # every kind reads in profile and lessons
        # the stored kind wins; text from before kinds were stored is still read by its words
        listen = checks.finding("Listen to “lesson”", "possibly wrong caption words: ...", 1.0, 2.0, kind="caption_listen")
        self.assertEqual(lessons.kind(listen), "caption_listen")
        self.assertEqual(lessons.kind(listen["detail"]), "caption_words")
        self.assertEqual(lessons.kind({"detail": "dead air: the sound is silent for 2.5 s"}), "dead_air")
        # captions under a phone app's buttons cannot be left in a clip for one of those apps
        under = checks.finding("Captions sit under the app's buttons", "...", 0.0, 5.0, kind="caption_under_buttons")
        self.assertIsNone(checks.refusal(under, "clip", "LinkedIn post"))
        for purpose in ("TikTok story", "Instagram reel", "YouTube Shorts", "Facebook Reels"):
            self.assertIn("TikTok, Instagram, Reels or Shorts", checks.refusal(under, "clip", purpose))
        self.assertEqual(checks.refusal(under, "purpose", "LinkedIn post"), "can be accepted for this clip only")
        # the app's Assistant drafting a proposal cannot ask either
        cmd = runs.command("claude", "claude", "brief", None, self.root, proposal=True)
        self.assertIn("mcp__framx__ask_to_accept", cmd[cmd.index("--disallowedTools") + 1:])

    def cut_clip(self) -> tuple[Path, Path, dict]:
        """A render whose two cuts interrupt words (problems the user may accept for this clip), changed after the
        render to lose its last three frames and adopted (a problem nobody may accept)."""
        src = make_video(self.media_dir / "talk.mp4")
        make_index(src, sample_words())
        out = self.root / "cut.mp4"
        tl = {"fps": 30, "captions": False, "purpose": "LinkedIn post",
              "video": [{"color": "#22313f", "duration": 0.5}, {"source": str(src), "in": 0.4, "out": 2.4, "speed": 2}]}
        render.render_timeline(tl, out)
        rework(out, "-t", "1.4", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "copy")
        review.adopt(out, "trimmed the end")
        return src, out, tl

    def test_the_agent_asks_and_only_the_user_accepts(self):
        src, out, tl = self.cut_clip()
        failed, text = call("ask_to_accept", {"video": str(out), "problem": 1, "why": "the pause reads better"})
        self.assertTrue(failed)
        self.assertIn("has not been checked since this render", text)
        first = capcheck.check_text(out, use_cloud=False)
        self.assertTrue(first.startswith("NOT READY: 3 problems"), first)
        self.assertIn("you can ask the user to accept problem 1 or 2 with ask_to_accept if you leave it", first)
        issues = self.report(out)["findings"]
        self.assertEqual([(x["kind"], x["scopes"]) for x in issues],
                         [("clipped_word", ["clip"]), ("clipped_word", ["clip"]), ("frames_missing", [])])

        # what the tool refuses: never-tier problems, numbers not in the report, long reasons, other files
        for args, said in (({"problem": 3, "why": "nobody will notice"}, "Frames missing) cannot be accepted"),
                           ({"problem": 4, "why": "x"}, "1 to 3"), ({"problem": 0, "why": "x"}, "1 to 3"),
                           ({"problem": 1, "why": "x" * 301}, "at most 300 characters"), ({"problem": 1, "why": " "}, "why:"),
                           ({"problem": 1, "why": "x", "video": str(src)}, "not a render framx made")):
            failed, text = call("ask_to_accept", {"video": str(out), **args})
            self.assertTrue(failed, args)
            self.assertIn(said, text)
        self.assertEqual(feedback.exceptions()["exceptions"], [])
        # a report saved since by a framx that did not name kinds: nothing in it can be accepted until the video is
        # checked again
        saved = checks.cache_path(render.record_path(out))
        now = saved.read_text()
        saved.write_text(json.dumps({**json.loads(now), "findings": [{k: v for k, v in x.items() if k != "kind"}
                                                                     for x in json.loads(now)["findings"]]}))
        self.assertEqual([x["scopes"] for x in self.report(out)["findings"]], [[], [], []])
        failed, text = call("ask_to_accept", {"video": str(out), "problem": 1, "why": "x"})
        self.assertIn("is no longer open", text)
        saved.write_text(now)

        failed, text = call("ask_to_accept", {"video": str(out), "problem": 1, "why": "the word ends as the picture changes"})
        self.assertFalse(failed, text)
        self.assertIn("It stays a problem, and check_video says NOT READY, until the user accepts it in the framx app", text)
        item, = feedback.exceptions()["exceptions"]
        self.assertEqual((item["state"], item["scope"], item["kind"], item["asked"]["why"], item["decided"]),
                         ("asked", "clip", "clipped_word", "the word ends as the picture changes", None))
        self.assertEqual(item["version"], str(out.stat().st_mtime_ns))
        failed, text = call("ask_to_accept", {"video": str(out), "problem": 1, "why": "again"})
        self.assertTrue(failed)
        self.assertIn(f"you asked already [{item['id']}]", text)
        asked = self.report(out)
        self.assertEqual(asked["asked"], [item["id"]])
        self.assertEqual(asked["findings"][0]["asked"]["why"], "the word ends as the picture changes")
        text = checks.as_text(asked)
        self.assertTrue(text.startswith("NOT READY: 3 problems"))
        self.assertIn(f"(you asked the user to accept it [{item['id']}]; it stays until they do)", text)

        # no tool call the model can make accepts anything: the tool has no argument for a decision, the other ways
        # an agent sets what the user would (remember, index_video names, fix_words, adopt) leave the problems open,
        # and only the app's handler calls checks.decide
        with mock.patch.dict(os.environ, {"FRAMX_MCP_FULL": "1"}):
            tools = asyncio.run(list_tools())
        self.assertEqual(set(tools["ask_to_accept"].input_schema["properties"]), {"video", "problem", "why"})
        for name, args in (("ask_to_accept", {"video": str(out), "problem": 1, "why": "x", "scope": "purpose",
                                              "state": "accepted", "decided": {"by": "editor"}}),
                           ("remember", {"rule": "Leave cuts that interrupt a word", "purpose": "LinkedIn post",
                                         "confirmed": True, "settings": {"captions": False}}),
                           ("index_video", {"video": str(out), "names": ["Hello"], "cloud": False}),
                           ("fix_words", {"video": str(src), "fixes": [{"wrong": "world", "right": "word"}]}),
                           ("adopt", {"video": str(out), "change": "accepted the cuts"}),
                           ("framx_app_action", {"action": "confirm", "id": item["id"]})):
            failed, text = call(name, args)  # the ask is there already; nothing changed to adopt; no such rule
            self.assertEqual(failed, name in ("ask_to_accept", "adopt", "framx_app_action"), text)
            self.assertEqual(feedback.exceptions()["exceptions"], [item], name)
            self.assertEqual((len(self.report(out)["findings"]), self.report(out)["accepted"]), (3, []), name)
        self.assertEqual([p.name for p in SRC.rglob("*.py") if re.search(r"\bdecide\(", p.read_text()) and p.name != "checks.py"],
                         ["app.py"])

        # what the app refuses
        cut, other, frames = self.report(out)["findings"]
        req = urllib.request.Request(self.url("exceptions"), data=b"{}", method="POST")
        with self.assertRaises(urllib.error.HTTPError) as no_key:
            urllib.request.urlopen(req, timeout=10)
        self.assertEqual(no_key.exception.code, 403)
        for issue, scope, action, said in ((frames, "clip", "accept", "cannot be accepted"),
                                           (cut, "purpose", "accept", "for this clip only"),
                                           (other, "clip", "decline", "nothing to decline")):
            status, body = self.accept(out, issue, scope, action)
            self.assertEqual(status, 400)
            self.assertIn(said, body["error"])
        status, body = self.post("exceptions", {"clip": runs.uid(out), "version": "1", "action": "accept",
                                                "key": [cut["kind"], cut.get("track"), cut["at"], cut["end"], cut["title"],
                                                        cut["detail"]]})
        self.assertEqual((status, body["error"]), (400, "The video changed since this check. Reopen the clip to review the new render."))

        # the user declines, then accepts after all; and accepts the other cut without an ask
        status, body = self.accept(out, cut, action="decline")
        self.assertEqual(status, 200)
        self.assertEqual(body["check"]["findings"][0]["asked"]["state"], "declined")
        self.assertIn(f"(the user declined to accept it [{item['id']}])", checks.as_text(body["check"]))
        failed, text = call("ask_to_accept", {"video": str(out), "problem": 1, "why": "please"})
        self.assertIn("the user declined to accept it", text)
        self.accept(out, cut)
        status, body = self.accept(out, other)
        self.assertEqual(status, 200)
        report = body["check"]
        self.assertEqual([x["kind"] for x in report["findings"]], ["frames_missing"])
        self.assertEqual([(x["exception"], x["scope"]) for x in report["accepted"]][0], (item["id"], "clip"))
        self.assertEqual(report, self.report(out))
        self.assertEqual(report, self.get(f"clips/{runs.uid(out)}")["check"])
        self.assertEqual(next(c for c in self.get("home")["clips"] if c["id"] == runs.uid(out))["issues"], 1)
        text = checks.as_text(report)
        self.assertTrue(text.startswith("NOT READY: 1 problem to fix"))
        self.assertIn("accepted by the user, not fixed (say so when you hand over):", text)
        self.assertRegex(text, rf"- \[{item['id']}\] Cut interrupts “.+” at \d\.\d\d s: accepted for this clip in the framx "
                               r"editor on \d{4}-\d\d-\d\d \d\d:\d\d")
        # lessons read the user's decisions without a new check: the cuts were accepted, not left
        kinds = lessons.summary()
        self.assertEqual([kinds[k][x] for k in ("clipped_word", "frames_missing") for x in ("left", "accepted")], [0, 1, 1, 0])

        # the profile shows them; the Remembers page lists them; forgetting one brings it back without a new check
        self.assertIn(f"[{item['id']}] cut edges that clip a word at", feedback.profile_text())
        self.assertEqual(len(self.get("remembers")["accepted"]), 2)
        self.assertIn(f"forgot [{item['id']}]", feedback.forget(item["id"]))
        self.assertEqual(len(self.report(out)["findings"]), 2)
        self.assertEqual((lessons.summary()["clipped_word"]["left"], lessons.summary()["clipped_word"]["accepted"]), (1, 0))

        # a new version of the file is not what the user accepted: after adopt, and after a new render
        rework(out, "-c:v", "libx264", "-preset", "ultrafast", "-crf", "30", "-c:a", "copy")
        review.adopt(out, "made it smaller")
        again = capcheck.check_video(out, use_cloud=False)
        self.assertEqual(([x["kind"] for x in again["findings"]], again["accepted"]),
                         (["clipped_word", "clipped_word", "frames_missing"], []))
        self.assertEqual(feedback.accepted(), [])
        status, body = self.accept(out, again["findings"][1])
        self.assertEqual(len(body["check"]["accepted"]), 1)
        render.render_timeline(tl, out)
        capcheck.check_text(out, use_cloud=False)
        fresh = self.report(out)
        self.assertEqual(([x["kind"] for x in fresh["findings"]], fresh["accepted"]), (["clipped_word", "clipped_word"], []))
        self.assertEqual(feedback.accepted(), [])
        self.assertNotIn("problems the user accepted", feedback.profile_text())
        # what was accepted or asked for the versions that are gone is dropped when the next one is stored
        call("ask_to_accept", {"video": str(out), "problem": 2, "why": "the word ends on the last frame"})
        self.assertEqual([(x["state"], x["version"]) for x in feedback.exceptions()["exceptions"]],
                         [("asked", str(out.stat().st_mtime_ns))])

    def test_each_ask_and_acceptance_is_about_one_problem(self):
        """Problems of one kind side by side, here text overlays over the captions, two shown together and one right
        after them: an ask or an acceptance of one leaves the others as they were."""
        out = self.root / "titles.mp4"
        render.render_timeline({
            "size": "360x360", "fps": 30, "purpose": "LinkedIn post", "video": [{"color": "#203040", "duration": 3}],
            "subtitles": [{"start": 0.5, "end": 1.5, "text": "Hola a todos"}, {"start": 1.5, "end": 2.5, "text": "Buenos días"}],
            "overlays": [{"text": "Ada Lovelace", "start": 0.5, "end": 1.5, "position": [0.5, 0.8]},
                         {"text": "Analyst", "start": 0.5, "end": 1.5, "position": [0.5, 0.85]},
                         {"text": "London", "start": 1.5, "end": 2.5, "position": [0.5, 0.8]}]}, out)
        capcheck.check_text(out, use_cloud=False)
        name, role, city = self.report(out)["findings"]
        self.assertEqual([(x["kind"], x["title"], x["at"], x["end"]) for x in (name, role, city)],
                         [("covers_captions", "Text covers the captions", 0.5, 1.5)] * 2
                         + [("covers_captions", "Text covers the captions", 1.5, 2.5)])

        # the agent asks about the last one, then the first: each ask is about its own problem
        for n, why in ((3, "the city is part of the name card"), (1, "the name stays on screen with its card")):
            failed, text = call("ask_to_accept", {"video": str(out), "problem": n, "why": why})
            self.assertFalse(failed, text)
        city_ask, name_ask = (x["id"] for x in feedback.exceptions()["exceptions"])
        self.assertEqual([(x.get("asked") or {}).get("id") for x in self.report(out)["findings"]], [name_ask, None, city_ask])
        self.assertIn(f"3. {city['detail']} (you asked the user to accept it [{city_ask}]", checks.as_text(self.report(out)))
        self.assertIn(f"2. {role['detail']}\n", checks.as_text(self.report(out)))

        # the user accepts the city, then the role shown at the same time as the name, without an ask
        self.accept(out, city)
        status, body = self.accept(out, role)
        self.assertEqual(status, 200)
        report = body["check"]
        self.assertEqual([(x["detail"], x["asked"]["id"]) for x in report["findings"]], [(name["detail"], name_ask)])
        role_ok = feedback.exceptions()["exceptions"][-1]["id"]
        self.assertEqual([(x["detail"], x["exception"]) for x in report["accepted"]],
                         [(role["detail"], role_ok), (city["detail"], city_ask)])
        text = checks.as_text(report)
        self.assertTrue(text.startswith("NOT READY: 1 problem"), text)
        for ok, span in ((role_ok, "0.5-1.5"), (city_ask, "1.5-2.5")):
            self.assertIn(f"- [{ok}] Text covers the captions at {span} s: accepted for this clip", text)
        self.assertEqual(self.accept(out, city), (400, {"error": "That problem is not open in the latest check of this render."}))

        # what is left is still the agent's to fix; once the user accepts it too, the lessons count none left
        self.assertEqual(lessons.summary()["covers_captions"]["left"], 1)
        self.accept(out, name)
        self.assertTrue(checks.as_text(self.report(out)).startswith("READY: nothing left to fix; 3 problems the user accepted"))
        self.assertEqual({k: lessons.summary()["covers_captions"][k] for k in ("left", "accepted")}, {"left": 0, "accepted": 1})

    def test_a_still_picture_accepted_for_clips_like_this(self):
        rate = sound.RATE
        t = np.arange(11 * rate) / rate
        talk = self.media_dir / "voice.wav"
        with wave.open(str(talk), "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(rate)
            w.writeframes((0.3 * np.sin(2 * np.pi * 180 * t) * (0.6 + 0.4 * np.sin(2 * np.pi * 1.5 * t)) * 32767).astype(np.int16).tobytes())

        def card(name: str, purpose: str) -> Path:
            """A narration over one card that never changes: the picture stands still."""
            out = self.root / name
            render.render_timeline({"size": "320x568", "fps": 30, "captions": False, "purpose": purpose,
                                    "video": [{"color": "#203040", "duration": 11}],
                                    "audio": [{"source": str(talk), "role": "voice"}]}, out)
            return out

        story = card("story.mp4", "TikTok reading of a short story")
        capcheck.check_text(story, use_cloud=False)
        still, = self.report(story)["findings"]
        self.assertEqual((still["kind"], still["scopes"]), ("still_picture", ["clip", "purpose"]))
        self.assertIn("asked the user", capcheck_ask(story, "a reading over the book's cover is what the user's channel posts"))
        status, body = self.accept(story, still, "purpose")
        self.assertEqual(status, 200)
        item, = feedback.exceptions()["exceptions"]
        self.assertEqual((item["state"], item["scope"], item["purpose"], item["decided"]["by"]),
                         ("accepted", "purpose", "TikTok reading of a short story", "editor"))
        self.assertEqual(body["check"]["findings"], [])
        self.assertEqual(body["check"]["accepted"][0]["like"], "TikTok reading of a short story")

        # a later render whose purpose names the same platform and has all the words of this one keeps it, with a word
        # more; another platform does not
        later = card("later.mp4", "TikTok reading of a short story for kids")
        text = capcheck.check_text(later, use_cloud=False)
        self.assertTrue(text.startswith("READY: nothing left to fix; 1 problem the user accepted is listed below"), text)
        self.assertRegex(text, rf'- \[{item["id"]}\] Picture stands still at \d+\.\d-\d+\.\d s: accepted for clips like '
                               '"TikTok reading of a short story" in the framx editor on \\d{4}-')
        self.assertIn('this render\'s purpose is "TikTok reading of a short story for kids"', text)
        other = capcheck.check_video(card("other.mp4", "LinkedIn reading of a short story"), use_cloud=False)
        self.assertEqual([x["kind"] for x in other["findings"]], ["still_picture"])
        self.assertEqual(other["accepted"], [])
        self.assertIn(f"[{item['id']}] a picture that stands still under the voice: accepted for clips like",
                      feedback.profile_text("TikTok reading of a short story for kids"))
        self.assertNotIn(f"[{item['id']}]", feedback.profile_text("LinkedIn reading of a short story"))

        # the log keeps accepted kinds apart from the kinds left; story.mp4, checked before the user accepted its still
        # picture in the app, counts as accepted too, so the kind is no pattern to warn agents about
        rows = {Path(c["video"]).name: c for c in lessons.checks()}
        self.assertEqual((rows["story.mp4"]["kinds"], rows["story.mp4"]["accepted"]), (["still_picture"], []))
        self.assertEqual((rows["later.mp4"]["kinds"], rows["later.mp4"]["accepted"]), ([], ["still_picture"]))
        self.assertEqual(lessons.summary()["still_picture"], {"found": 3, "fixed": 0, "left": 1, "accepted": 2,
                                                              "videos": ["story.mp4", "later.mp4", "other.mp4"]})
        self.assertNotIn("still_picture", lessons.patterns())

        # forgetting it brings NOT READY back at once, in every report and in the lessons, without a new check
        feedback.forget(item["id"])
        for out in (story, later):
            self.assertTrue(checks.as_text(self.report(out)).startswith("NOT READY: 1 problem"))
        self.assertEqual({k: lessons.summary()["still_picture"][k] for k in ("left", "accepted")}, {"left": 3, "accepted": 0})
        self.assertIn("a picture that stands still under the voice (left in 3 of 3 videos)", lessons.warning())


STILL = checks.finding("Picture stands still", "the picture stands still for 6.0 s at 0.0-6.0 s", 0.0, 6.0, kind="still_picture")
DEAD = checks.finding("Dead air", "dead air inside the video: 20.0-23.0 s", 20.0, 23.0, kind="dead_air")
CUT = checks.finding("Subject is cut off at the left", "a face is cut by the frame's left edge", 31.0, 34.0,
                     kind="subject_cut")
WORDS = checks.finding("Caption words differ", "wrong caption words: “lesson”", 1.0, 2.0, kind="caption_words")


class TestAcceptRules(IsolatedTestCase):
    """The rules around accepting problems, on a stand-in render: a file with a render record and a saved check."""

    def fake(self, path: Path, findings: list, purpose: str | None = "LinkedIn post", left: dict | None = None) -> str:
        """A render of `findings` as the agent's check_video left it: saved, numbered for ask_to_accept. Its version."""
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")
        version = str(path.stat().st_mtime_ns)
        rec = render.record_path(path)
        rec.parent.mkdir(parents=True, exist_ok=True)
        rec.write_text(json.dumps({"output": str(path.resolve()), "mtime": int(version), "settings": {"purpose": purpose}}))
        checks.save(path, rec, {"version": version, "findings": findings, "lessons": left or {}, "notice": None,
                                "measurements": []})
        checks.numbered(path, self.report(path))  # what check_text does after check_video
        return version

    def report(self, path: Path) -> dict:
        return checks.latest(render.record_path(path), str(path.stat().st_mtime_ns))

    def test_ask_takes_the_number_from_the_agents_report(self):
        clip = self.root / "clip.mp4"
        version = self.fake(clip, [STILL, DEAD, CUT])
        self.assertIn("1. the picture stands still", checks.as_text(self.report(clip)))
        # the user accepts problem 1 in the app before the agent asks about its problem 2, the dead air
        checks.decide(clip, version, checks._key(STILL), True)
        self.assertIn("problem 2 (Dead air at 20.0-23.0 s)", checks.ask(clip, 2, "the pause before the punchline is meant"))
        self.assertEqual([(x["title"], (x.get("asked") or {}).get("why")) for x in self.report(clip)["findings"]],
                         [("Dead air", "the pause before the punchline is meant"), ("Subject is cut off at the left", None)])
        with self.assertRaisesRegex(ValueError, r"problem 1 \(Picture stands still\) is no longer open"):
            checks.ask(clip, 1, "the card is the cover")
        with self.assertRaisesRegex(ValueError, "1 to 3"):
            checks.ask(clip, 4, "x")
        # the agent's next check numbers the problems open now
        checks.numbered(clip, self.report(clip))
        self.assertIn("problem 2 (Subject is cut off", checks.ask(clip, 2, "the face leaves the frame on purpose"))

    def test_a_decision_keeps_exceptions_for_a_file_out_of_reach(self):
        promo, other, gone = self.root / "Footage" / "promo.mp4", self.root / "other.mp4", self.root / "gone.mp4"
        checks.decide(promo, self.fake(promo, [DEAD]), checks._key(DEAD), True)
        checks.decide(gone, self.fake(gone, [DEAD]), checks._key(DEAD), True)
        (self.root / "Footage").rename(self.root / "Ejected")  # the drive is not mounted
        gone.unlink()  # removed from a folder that is still there
        self.fake(other, [CUT])
        checks.ask(other, 1, "the face leaves the frame on purpose")
        (self.root / "Ejected").rename(self.root / "Footage")
        self.assertEqual([Path(x["output"]).name for x in feedback.exceptions()["exceptions"]], ["promo.mp4", "other.mp4"])
        self.assertEqual(len(self.report(promo)["accepted"]), 1)

    def test_forget_removes_only_what_the_user_accepted(self):
        clip = self.root / "clip.mp4"
        version = self.fake(clip, [DEAD, CUT])
        checks.ask(clip, 1, "the pause before the punchline is meant")
        ask_id = feedback.exceptions()["exceptions"][0]["id"]
        with self.assertRaisesRegex(ValueError, rf"\[{ask_id}\] is no preference but an ask"):
            feedback.forget(ask_id)
        checks.decide(clip, version, checks._key(DEAD), False)
        with self.assertRaisesRegex(ValueError, "the user declined to accept it"):
            feedback.forget(ask_id)
        with self.assertRaisesRegex(ValueError, f"the user declined to accept it \\[{ask_id}\\]"):
            checks.ask(clip, 1, "please")
        checks.decide(clip, version, checks._key(CUT), True)
        ok = feedback.exceptions()["exceptions"][-1]["id"]
        self.assertIn(f"forgot [{ok}]", feedback.forget(ok))
        self.assertEqual([x["id"] for x in feedback.exceptions()["exceptions"]], [ask_id])

    def test_which_purposes_are_like_the_accepted_one(self):
        for accepted, later, like in (
                ("TikTok reading of a short story", "TikTok reading of a short story for kids", True),
                ("TikTok reading of a short story", "LinkedIn reading of a short story", False),
                # words in any script count, and a purpose with no words is like no other
                ("Сказка на ночь", "Отчёт для инвесторов", False), ("Сказка на ночь", "Сказка на ночь для детей", True),
                ("TikTok Сказка", "TikTok dance challenge", False), ("잠자리 동화", "투자자 보고서", False),
                ("睡前故事", "睡前故事给孩子", True), ("TikTok", "TikTok dance", False), ("TikTok", "for TikTok", True),
                # vowel signs in Hindi belong to their word ("story" is not like "what did the leader say")
                ("कहानी", "क्या कहा नेता ने", False), ("बच्चों की कहानी", "क्या कहा नेता ने बच्चों को", False),
                ("बच्चों की कहानी", "बच्चों की कहानी TikTok पर", False), ("बच्चों की कहानी", "बच्चों की नई कहानी", True),
                # negations, comparisons and quantifiers count
                ("TikTok story with no b-roll", "TikTok story with b-roll", False),
                ("LinkedIn post under 30 s", "LinkedIn post over 30 s", False),
                ("TikTok clip not for kids", "TikTok clip for kids", False), ("all hands recap", "hands recap", False),
                # every platform the accepted purpose names, whatever order the platforms are listed in
                ("TikTok reading of a short story", "YouTube and TikTok reading of a short story", True),
                ("Instagram reel", "Instagram and LinkedIn reel", True),
                ("TikTok and YouTube story", "TikTok story", False), ("YouTube Shorts story", "YouTube story", False),
                ("bedtime story", "TikTok bedtime story", False)):
            self.assertEqual(feedback.like(accepted, later), like, (accepted, later))
        under = checks.finding("Captions sit under the app's buttons", "...", 0.0, 5.0, kind="caption_under_buttons")
        for purpose in ("TikTok, also on YouTube", "Instagram and YouTube", "LinkedIn and Instagram", "YouTube Shorts",
                        "Facebook Reels", "shorts for LinkedIn", "Daily TikToks for the bakery", "tik-tok promo",
                        "IG story"):
            self.assertIn("TikTok, Instagram, Reels or Shorts", checks.refusal(under, "clip", purpose), purpose)
        self.assertIsNone(checks.refusal(under, "clip", "YouTube and LinkedIn"))

    def test_the_lessons_note_names_only_kinds_still_open(self):
        clip = self.root / "clip.mp4"
        left = {"still_picture": "a picture that stands still under the voice were left in 2 of 2 earlier videos",
                "dead_air": "dead air inside the video were left in 2 of 2 earlier videos"}
        version = self.fake(clip, [STILL, DEAD], left=left)
        self.assertIn("(dead air inside the video were left in 2 of 2 earlier videos; a picture that stands still",
                      checks.as_text(self.report(clip)))
        checks.decide(clip, version, checks._key(STILL), True)
        text = checks.as_text(self.report(clip))
        self.assertIn("handed over unfixed before (dead air inside the video were left in 2 of 2", text)
        self.assertNotIn("stands still under the voice were left", text)
        checks.decide(clip, version, checks._key(DEAD), True)
        self.assertIsNone(self.report(clip)["note"])

    def test_not_ready_offers_ask_to_accept_only_for_problems_it_takes(self):
        clip = self.root / "clip.mp4"
        self.fake(clip, [WORDS, DEAD, CUT])
        self.assertIn("why; you can ask the user to accept problem 2 or 3 with ask_to_accept if you leave it):",
                      checks.as_text(self.report(clip)))
        checks.ask(clip, 2, "the pause before the punchline is meant")
        self.assertIn("you can ask the user to accept problem 3 with ask_to_accept", checks.as_text(self.report(clip)))
        checks.ask(clip, 3, "the face leaves the frame on purpose")
        words = self.root / "words.mp4"
        self.fake(words, [WORDS])
        own = checks.apply({"version": "1", "findings": [DEAD], "lessons": {}, "notice": None, "measurements": []},
                           None, None)  # a file framx did not render
        for result in (self.report(clip), self.report(words), own):
            self.assertIn("tell the user which one you leave and why):", checks.as_text(result))
            self.assertNotIn("ask_to_accept", checks.as_text(result))

    def test_what_framx_0_4_reads_from_the_data_folder(self):
        """framx 0.4 reads the same checks.jsonl and rewrites profile.json with only the keys it knows."""
        lessons.log(self.root / "a.mp4", [checks.finding("Listen", "possibly wrong caption words: x", 1.0, 2.0,
                                                         kind="caption_listen"), DEAD,
                                          checks.finding("Flash", "a flash", 1.0, 1.1, kind="flash")], "LinkedIn post")
        row, = lessons.checks()
        self.assertEqual((row["kinds"], row["found"]), (["caption_words", "dead_air", "other"],
                                                        ["caption_listen", "dead_air", "flash"]))
        self.assertEqual(sorted(lessons.summary()), ["caption_listen", "dead_air", "flash"])
        # acceptances live in their own file; any a build of 0.5 kept in profile.json move there on first read
        (self.data_dir / "profile.json").write_text(json.dumps({"rules": [], "next": 4, "later": {"kept": True},
                                                                "exceptions": [{"id": "w3", "state": "accepted"}]}))
        self.assertEqual(feedback.exceptions(), {"exceptions": [{"id": "w3", "state": "accepted"}], "next": 4})
        self.assertNotIn("exceptions", json.loads((self.data_dir / "profile.json").read_text()))
        feedback.remember("Keep clips under a minute", "LinkedIn post", confirmed=True)
        self.assertEqual(json.loads((self.data_dir / "profile.json").read_text())["later"], {"kept": True})
        self.assertEqual(feedback.exceptions()["exceptions"], [{"id": "w3", "state": "accepted"}])

def capcheck_ask(video: Path, why: str) -> str:
    failed, text = call("ask_to_accept", {"video": str(video), "problem": 1, "why": why})
    assert not failed, text
    return text
