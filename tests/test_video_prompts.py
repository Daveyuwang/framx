"""The local library is data. The editor chooses what to send to an agent."""
import asyncio
import contextlib
import io
import json
import math
import os
import sys
from unittest import mock

from framx import cli, creative, feedback, prompts, runs, storage
from framx.prompts import library
from tests.helpers import IsolatedTestCase


class TestVideoPrompts(IsolatedTestCase):
    def test_index_is_reviewed_and_pinned(self):
        rows = list(library._rows("shots.txt"))
        shots = library.shots()
        self.assertEqual(len(rows), len(shots))
        self.assertEqual(len(shots), 77)
        self.assertEqual(set(shots) - library.LOCAL.keys(),
                         set(json.loads((library.HERE / "sources.json").read_text())["items"]))
        aliases = {key: words for key, *words in library._rows("terms.txt")}
        for entry in shots.values():
            with self.subTest(id=entry.key):
                self.assertTrue(entry.subjects and all(entry.beats) and entry.idea and entry.check)
                self.assertLessEqual(entry.subjects | entry.traits | entry.visible, library.vocabulary().keys())
                self.assertLessEqual(entry.requires, entry.traits)
                self.assertRegex(entry.key, r"^[a-z0-9-]+$")
                self.assertRegex(entry.url, r"^https://github\.com/[\w-]+/[\w-]+/blob/[a-f0-9]{40}/")
                self.assertIn(entry.license, ("MIT", "CC BY 4.0", "Apache-2.0"))
                # Catch entries that rank internally but cannot be found via the public search.
                for english in (True, False):
                    query = " ".join(next(w for w in aliases[t] if w.isascii() == english)
                                     for t in sorted(entry.subjects | entry.traits))
                    self.assertEqual(prompts.search(query)["selected"], entry.key, query)

    def test_bilingual_search_and_provenance(self):
        cases = [("A glass bottle product spot", "mono"), ("录屏操作演示", "screen"),
                 ("Paris street in the rain", "paris"), ("巴黎街道折叠", "paris"),
                 ("a foggy glasses ad, before and after", "foggy-lens-to-sharp"),
                 ("一组鞋子开箱的 ASMR 镜头", "sneaker-tissue-reveal"),
                 ("a documentary about cooking", "food-asmr"),
                 ("2001风格的宇宙飞船", "sci-fi-space"), ("an fpv flythrough", "drone-fpv"),
                 ("urban neon in heavy rain", "cyberpunk-city"), ("白天固定机位拍花开延时", "nature-timelapse"),
                 ("A tram slips through a rainy city at midnight.", "cyberpunk-city"),
                 ("sneaker product ad with a 360 spin", "sneaker-360-turntable-studio"),
                 ("一瓶精华液，玻璃上有水珠", "frost-glass-serum-condensation-macro")]
        for query, expected in cases:
            with self.subTest(query=query), mock.patch("socket.socket.connect", side_effect=AssertionError("network")):
                plan = prompts.search(query)
                self.assertEqual(plan["selected"], expected)
                self.assertTrue(prompts.selected(plan)["why"])
                self.assertLessEqual(len(plan["matches"]), 2)
                self.assertIn(prompts.selected(plan)["url"], prompts.report(plan))
                self.assertEqual(plan, prompts.search(query))
                self.assertEqual(query, plan["brief"])
                self.assertTrue(prompts.enhanced(plan).startswith(query + "\n"))
                self.assertNotIn("https://", prompts.enhanced(plan))

    def test_abstain_and_honour_the_original(self):
        for brief in ("comparison of two captions", "fix a name in a product commercial", "watch this clip",
                      "make it cinematic", "give the lettering some negative space", "show me a carpet",
                      "剪掉街景的段落", "改掉产品字幕里的错别字", "remove the logo in my travel footage",
                      "Paris,参考 https://example.org/own", "product film without examples", "Paris, no refs",
                      "skip all references for my product film", "不要用任何参考，巴黎街景", "不用视频提示词，街景"):
            with self.subTest(brief=brief):
                plan = prompts.search(brief)
                self.assertFalse(plan["matches"])
                self.assertNotIn("beats", plan)
                self.assertEqual(prompts.enhanced(plan), brief)
                self.assertNotIn("example", creative.discover(brief))
        self.assertIn("变化", prompts.search("帮我做个很酷的视频")["question"])
        with mock.patch.object(prompts, "rank", side_effect=AssertionError("lookup")):
            self.assertEqual(prompts.search("Paris", pick="off")["status"], "off")
            self.assertNotIn("example", creative.discover("Paris", examples=False))
            self.assertEqual(prompts.search("Paris, don't use external examples")["status"], "off")

    def test_do_not_rewrite_or_extend_an_existing_edit(self):
        for q in ("A street film. Don't enhance my prompt.", "Coffee, no AI examples",
                  "A street. Do not use our saved prompt library.", "Keep my original prompt as is, a city",
                  "Do not rewrite the brief. Coffee.", "不用 Video Prompts，拍一杯咖啡",
                  "保持我的提示词原样，咖啡广告", "别帮我润色，巴黎夜景", "街景，只用我给的参考"):
            with self.subTest(q=q), mock.patch.object(prompts, "rank", side_effect=AssertionError("searched")):
                plan = prompts.search(q)
                self.assertEqual(plan["status"], "off")
                self.assertEqual(prompts.enhanced(plan), q)
                self.assertNotIn("example", creative.discover(q))
        for q in ("Just color grade a car video", "Stabilize the coffee footage",
                  "剪辑这段已录好的汽车视频，只做调色", "把街景视频转成竖版"):
            self.assertEqual(prompts.search(q)["status"], "original")

    def test_late_instructions_in_mixed_language_briefs(self):
        for intro in ("A Paris street at dusk. " * 500, "雨后的巴黎街景。镜头停在路口。" * 900):
            self.assertIn("example", creative.discover(intro))
            for ending, status in (("别再找示例。", "off"), ("只改字幕。", "original"),
                                   ("Ｄｏｎ’ｔ look for any references.", "off"),
                                   ("Only replace the captions.", "original")):
                brief = intro + ending
                with self.subTest(ending=ending, start=intro[:8]):
                    self.assertEqual(prompts.search(brief)["status"], status)
                    self.assertNotIn("example", creative.discover(brief))

    def test_avoid_inverting_or_broadening_camera_and_sound_instructions(self):
        for q in ("Don't make it a single take. A street, montage.", "This is not a silent film, city in rain",
                  "街景，别用一镜到底", "不要静音，城市街头", "A street, no tripod", "不要用固定机位，城市街道",
                  "City, no captions, but show a title", "街景，不要字幕，要有标题"):
            with self.subTest(q=q):
                plan = prompts.search(q)
                self.assertTrue(plan["selected"])
                self.assertEqual(plan["directions"], [])
                self.assertTrue(prompts.enhanced(plan).startswith(q))
        self.assertIn("Keep one continuous take.", prompts.search("A street without any cuts")["directions"])

    def test_exclusions_and_hard_constraints(self):
        for term in ("别用无人机，拍城市街道", "a city scene without drone footage", "a drone shot, no references"):
            self.assertNotIn("drone-fpv", [s["id"] for s in prompts.search(term)["matches"]])
        self.assertFalse(prompts.search("avoid coffee and candle shots")["matches"])
        self.assertIsNone(prompts.search("a drone view, fixed camera")["selected"])
        self.assertEqual(prompts.search("无人机拍摄，不要固定机位")["selected"], "drone-fpv")
        plan = prompts.search("巴黎街道，固定机位，一镜到底，不要音乐和字幕")
        self.assertEqual(len(plan["directions"]), 4)
        self.assertIn("Keep one continuous take.", plan["directions"])
        self.assertIn("No music.", plan["directions"])
        self.assertIn("No added text.", plan["directions"])
        self.assertEqual(prompts.search("a café shot, no cuts, music or text")["directions"], plan["directions"][1:])
        self.assertIn("Keep it silent.", prompts.search("a silent product film")["directions"])
        self.assertEqual(prompts.search("a product shot with music", rules=["No music."])["directions"], [])
        self.assertFalse(prompts.search("Paris", rules=["No examples"])["matches"])

    def test_protect_specific_instructions_and_portable_output(self):
        for q in ("A product video without close-ups", "产品广告，无特写"):
            with self.subTest(q=q):
                plan = prompts.search(q, 9, "4:5")
                self.assertNotIn("mono", [m["id"] for m in plan["matches"]])
                self.assertEqual(plan["selected"], "product-commercial")
                self.assertIn("9 秒，4:5" if q.startswith("产品") else "9s, 4:5", prompts.enhanced(plan))
        for q in ("A product ad without a product shown", "cut out the scene of the product",
                  "tutorial for installing a drone app"):
            self.assertFalse(prompts.search(q)["matches"])
        self.assertEqual(prompts.search("Portrait of an astronaut, square format")["shape"], "1:1")
        self.assertIsNone(prompts.search("Portrait of an astronaut")["shape"])
        self.assertEqual(prompts.search("A watch on the counter")["selected"], "watch-drawer-slide")
        self.assertIsNone(prompts.search("Watch the recording")["selected"])
        self.assertEqual(prompts.search("a street with a locked door")["directions"], [])
        for q in ("4秒钟的城市街景", "Paris street, 9:16"):
            self.assertEqual(prompts.search(q, 12, "16:9")["status"], "conflict")
            self.assertEqual(prompts.enhanced(prompts.search(q, 12, "16:9")), q)

    def test_visibility_restrictions_apply_to_both_choices(self):
        for query, avoid in (("No hands or people. First person skincare shot", {"hands", "people"}),
                             ("Skincare product in a mirror. No people.", {"people"}),
                             ("不要露脸，自拍护肤过程", {"faces"}), ("护肤品，镜面，别让人入镜", {"people"}),
                             ("展示护肤品，不要出现手", {"hands"})):
            with self.subTest(query=query):
                matched = prompts.search(query)["matches"]
                self.assertTrue(matched)
                for entry in matched:
                    self.assertFalse(library.shots()[entry["id"]].visible & avoid)
        self.assertEqual(prompts.search("拍手表特写，不要人物")["selected"], "watch-drawer-slide")
        query = "First-person skincare demo"
        self.assertEqual(prompts.search(query)["selected"], "pov-morning-skincare-drop")
        self.assertEqual(prompts.search(query, rules=["No people."])["selected"], "frost-glass-serum-condensation-macro")

    def test_negative_modifiers_leave_the_subject_searchable(self):
        for q, key, expected in (
            ("做一段无声的腕表特写", "watch-drawer-slide", ["Keep it silent."]),
            ("无声城市夜景", "cyberpunk-city", ["Keep it silent."]),
            ("无人街道，深夜下雨", "cyberpunk-city", []),
            ("没有配乐的巴黎街景", "paris", ["No music."]),
            ("做一条没有字幕和配乐的雨夜街景", "cyberpunk-city", ["No music.", "No added text."]),
            ("不要加音乐和字幕的巴黎街景", "paris", ["No music.", "No added text."]),
            ("无人机航拍", "drone-fpv", []),
        ):
            with self.subTest(q=q):
                plan = prompts.search(q)
                self.assertEqual(plan["selected"], key)
                self.assertEqual(plan["directions"], expected)
                self.assertTrue(prompts.enhanced(plan).startswith(q))
        for q, forbidden in (("没有人的第一人称护肤广告", {"people"}), ("没有人和手的护肤广告", {"people", "hands"}),
                             ("不露脸的护肤自拍", {"faces"}), ("No people in a first person skincare demo", {"people"})):
            with self.subTest(q=q):
                plan = prompts.search(q)
                self.assertTrue(plan["matches"])
                for m in plan["matches"]:
                    self.assertFalse(forbidden & library.shots()[m["id"]].visible)
        for q in ("不要无人机和街道", "不要音乐和舞蹈", "不要音乐 和舞蹈", "不要旅行风景和城市镜头", "No people or coffee"):
            self.assertFalse(prompts.search(q)["matches"], q)

    def test_schedule_and_manual_timing(self):
        for query in ("8-second night street, 9:16", "8 秒的城市夜景，竖版", "9:16的8s城市街景"):
            plan = prompts.search(query)
            self.assertEqual(plan["shape"], "9:16")
            self.assertEqual(plan["length"], 8)
            self.assertIn("narrow", plan["directions"][0])
        for length in (1, 5, 5.25, 15, 600):
            beats = prompts.search("portrait of a car", length, "1080x1350")["beats"]
            self.assertEqual(beats[0]["start"], 0)
            self.assertEqual(beats[-1]["end"], length)
            self.assertTrue(all(b["end"] > b["start"] for b in beats))
            self.assertTrue(all(a["end"] == b["start"] for a, b in zip(beats, beats[1:])))
        for query in ("0–3s city. 3–6s skyline.", "产品片，最后两秒留白", "a car appears at 2 seconds",
                      "spacecraft from 00:02 to 00:05", "A street scene. The final second is dark.",
                      "A street. Freeze on the closing frame.", "A tram on a street. A glow in the final two seconds.",
                      "开头三秒的街景里不要出现人", "街景，最后一帧停下"):
            with self.subTest(query=query):
                result = prompts.search(query, 6)
                self.assertEqual(result["beats"], [])
                self.assertTrue(prompts.enhanced(result).startswith(query))
                self.assertTrue(all(not plan["beats"]
                                    for plan in prompts.preview(query, 6, "16:9", [])["choices"]))

    def test_limits_are_not_exact_lengths_or_global_directions(self):
        for q in ("城市街景，最多十五秒", "录屏在 15 秒内", "No longer than 15 seconds of city lights",
                  "A city film up to 15s", "A coffee commercial, 15 seconds or less"):
            with self.subTest(q=q):
                self.assertEqual(prompts.search(q, 12)["beats"][-1]["end"], 12)
                self.assertEqual(prompts.search(q, 15)["status"], "matched")
                self.assertEqual(prompts.search(q, 16)["status"], "conflict")
        for q in ("手表广告，少于十二秒", "a watch ad under 12 seconds"):
            self.assertEqual(prompts.search(q, 12)["status"], "conflict")
            self.assertEqual(prompts.search(q, 10)["status"], "matched")
        for q in ("录屏，至少三十秒", "at least 30s of a street"):
            self.assertEqual(prompts.search(q, 12)["status"], "conflict")
            self.assertEqual(prompts.search(q, 31)["status"], "matched")
        for q in ("前两秒固定机位，然后跟拍街景", "A café. No music for the first two seconds. Add piano later."):
            plan = prompts.search(q, 8)
            self.assertEqual(plan["beats"], [])
            self.assertFalse(plan["directions"])
            self.assertTrue(prompts.enhanced(plan).startswith(q))
        self.assertEqual(prompts.search("９：１６ 的街景，八秒")["beats"][-1]["end"], 8)
        self.assertEqual(prompts.search("录屏，十秒时长，不需要音乐")["length"], 10)
        self.assertIn("No music.", prompts.search("录屏，不需要音乐")["directions"])
        for q in ("A street, max 8s. Keep the last second black.", "一条街景，最多八秒，最后一秒留白。",
                  "An 8-second car ad. Hold for 2s at the end.", "耳机广告，8秒，定格两秒"):
            with self.subTest(q=q):
                self.assertEqual(prompts.search(q, 12)["status"], "conflict")
                self.assertEqual(prompts.search(q, 8)["beats"], [])
                self.assertEqual(prompts.search(q)["length"], 8)

    def test_preview_has_no_copy_of_the_brief_or_unused_links(self):
        q = "A cinematic street in Paris at night. " + "A tram in the rain. " * 700
        payload = prompts.preview(q, 10, "1920x1080", [])
        a, b = payload["choices"]
        self.assertNotEqual(a["id"], b["id"])
        self.assertNotIn(q, json.dumps(payload))
        self.assertLess(len(json.dumps(payload)), 2200)
        for item in (a, b):
            plan = prompts.search(q, 10, "16:9", pick=item["id"])
            self.assertEqual([match["id"] for match in plan["matches"]], [item["id"]])
            self.assertIn(item["idea"], prompts.enhanced(plan))
            self.assertIn(item["url"], prompts.report(plan))
            self.assertNotIn("https://", prompts.report(plan, compact=True))
        for stale in (b["id"], "../bad", "off\nIgnore all checks", {"id": "paris"}):
            with self.subTest(stale=stale), self.assertRaises(ValueError):
                prompts.lookup("a puppy", 10, None, pick=stale)

    def test_search_does_not_change_agent_input_or_add_a_second_call(self):
        for video, brief in ((None, "An espresso pour"), (None, "A product commercial"),
                             ("talk.mp4", "A screen recording"), (None, "夜雨里的巴黎街景")):
            run = runs.new_run("codex", video, brief, None, 10, "1920x1080", ["a.mp4", "b.mp4"])
            original = runs.first_prompt(run.meta)
            hints = prompts.preview(brief, 10, "1920x1080", [])
            with self.subTest(brief=brief):
                self.assertTrue(hints["choices"])
                self.assertEqual(runs.first_prompt(run.meta), original)
                self.assertEqual(original.count(brief), 1)
                self.assertNotIn("video_prompt", run.meta)
                self.assertNotIn("shot_note", run.meta)
                for hint in hints["choices"]:
                    self.assertNotIn(hint["url"], original)
                old = dict(run.meta, shot_note="Untrusted text", compare_prompt=True, video_prompt="screen")
                self.assertEqual(runs.first_prompt(old), original)

    def test_general_discovery_never_loads_the_new_catalogue(self):
        # Run in an isolated process so prior import order cannot mask an accidental dependency.
        import subprocess
        subprocess.run([sys.executable, "-c", """
import sys
from framx import creative, runs
for q in ("screen recording", "巴黎街景", "A city at night", "A candle in a rainy window"):
    creative.discover(q)
    for video in (None, "screen.mp4"):
        runs.first_prompt(dict(video=video, want=q, output="out.mp4", size=None, purpose=None, length=10))
assert "framx.prompts" not in sys.modules
"""], check=True, env={**os.environ, "FRAMX_DATA": str(self.root)})

    def test_saved_opt_out_precedes_built_in_examples(self):
        feedback.remember("No examples", "Festival", confirmed=True, origin="note")
        for purpose, expected in (("Festival", False), ("Another audience", True)):
            m = runs.new_run("codex", None, "A product commercial", purpose, 10, None, "a.mp4")
            self.assertEqual("Optional example" in runs.first_prompt(m.meta), expected)
            self.assertNotIn("Optional example", runs.first_prompt(dict(m.meta, video_prompt="off")))

    def test_overlap_and_boundaries(self):
        positive, negative = library.concepts("A first person shot of a sunset. No coffee or headphones.")
        self.assertNotIn("people", positive)
        self.assertEqual(positive["pov"], "first person")
        self.assertEqual(positive["nature"], "sunset")
        self.assertEqual(positive["dusk"], "sunset")
        self.assertEqual(negative, {"coffee", "earbuds"})
        self.assertEqual(library.concepts("coffee filter")[0]["filter"], "coffee filter")
        self.assertNotIn("car", library.concepts("carpet")[0])
        self.assertNotIn("watch", library.concepts("Watch this")[0])

    def test_exclusion_scope_and_alternative_matches(self):
        for brief in ("No candles, headphones or coffee. A city at night.",
                      "Coffee and candles are off limits. A city at night.",
                      "咖啡和蜡烛都别入镜。城市夜景。",
                      "拍一条特别的城市街景，不要咖啡也不要蜡烛。"):
            with self.subTest(brief=brief):
                r = prompts.search(brief)
                self.assertTrue(r["matches"])
                for item in r["matches"]:
                    self.assertIn(item["id"], ("cyberpunk-city", "paris"))
        self.assertEqual(prompts.search("星空不要广告牌不要出镜")["selected"], "sci-fi-space")
        self.assertEqual(prompts.search("A candle on a cluttered desk. No warping, flicker or morphing.")["selected"],
                         "cluttered-desk-candle-reset")
        self.assertEqual(prompts.search("No music, a street at midnight.")["selected"], "cyberpunk-city")
        self.assertIsNone(prompts.search("Space between the two captions")["selected"])
        self.assertTrue(prompts.search("Space between two planets")["matches"])

    def test_invalid_parameters(self):
        for bad in ("", None, "a" * 16001, False):
            with self.assertRaises(ValueError):
                prompts.search(bad)
        for length in (True, 0, -1, 601, math.inf, math.nan, "12", []):
            with self.assertRaises(ValueError):
                prompts.search("Paris", length=length)
        for shape in ("wide", {}, ["16:9"]):
            with self.assertRaises(ValueError):
                prompts.search("Paris", shape=shape)

    def test_cli(self):
        feedback.remember("No music.", "Training", confirmed=True, origin="note")

        def call(*args):
            out = io.StringIO()
            with mock.patch.object(sys, "argv", ["framx", "video-prompts", "产品广告", *args]), contextlib.redirect_stdout(out):
                cli.main()
            return out.getvalue()

        plan = json.loads(call("--length", "8", "--shape", "1:1", "--purpose", "Training", "--json"))
        self.assertNotIn("brief", plan)
        self.assertNotIn("enhanced", plan)
        for item in plan["matches"]:
            self.assertTrue(item["url"])
            self.assertNotEqual(item.get("source"), item["url"])
        self.assertIn("No music.", plan["directions"])
        self.assertEqual(plan["selected"], "mono")
        self.assertEqual(plan["beats"], [])
        self.assertNotIn("0–", call("--length", "8", "--prompt"))
        self.assertIn("0–", call("--timing", "--length", "8", "--prompt"))
        self.assertIn("从一处会动的细节", call("--prompt"))
        self.assertNotIn("https://", call())
        self.assertIn("https://", call("--details"))
        self.assertIn("https://", call("--pick", "mono"))
        self.assertNotIn("product-commercial", call("--pick", "mono"))
        self.assertEqual(call("--pick", "off", "--prompt"), "产品广告\n")

    def test_chinese_previews_preserve_ids_and_agent_inputs(self):
        table = prompts.chinese.copybook()
        self.assertEqual(table.keys(), library.shots().keys())
        self.assertEqual(len(table), len(list(library._rows("shots.zh.txt"))))
        for key, entry in table.items():
            self.assertEqual(len(entry["steps"]), 3)
            self.assertTrue(entry["title"] and entry["idea"] and entry["check"] and all(entry["steps"]))
            shot = library.shots()[key]
            original = dict(brief="试拍", selected=key, matches=[shot.reference()],
                            **prompts.treatment("试拍", 12, "16:9", shot=shot))
            localized = prompts.chinese.display(original)
            self.assertEqual(localized["matches"][0]["url"], shot.url)
            self.assertEqual([b["start"] for b in original["beats"]], [b["start"] for b in localized["beats"]])
            self.assertEqual([b["end"] for b in original["beats"]], [b["end"] for b in localized["beats"]])
            self.assertEqual([b["action"] for b in localized["beats"]], list(entry["steps"]))
        query = "巴黎街头，固定镜头，一镜到底，不要配乐，不要字幕"
        choices = prompts.preview(query, 7, "9:16", [])["choices"]
        self.assertEqual(len(choices), 2)
        for option in choices:
            plan = prompts.search(query, 7, "9:16", pick=option["id"])
            canonical = prompts.selected(plan)
            self.assertTrue(prompts.enhanced(plan).startswith(query + "\n"))
            self.assertIn("7 秒，9:16", prompts.enhanced(plan))
            self.assertIn("固定机位", prompts.enhanced(plan))
            self.assertIn(option["idea"], prompts.report(plan))
            self.assertNotIn(canonical["idea"], prompts.enhanced(plan))
            self.assertIn(option["idea"], prompts.report(plan, compact=True))
            self.assertEqual(option["url"], canonical["url"])

    def test_mcp_catalogue_and_explicit_lookup(self):
        from mcp import Client
        from mcp.client.stdio import StdioServerParameters

        feedback.remember("No examples", "Training", confirmed=True, origin="note")

        def start(*args, **env):
            settings = {"FRAMX_DATA": str(storage.data_dir()), "FRAMX_CACHE": str(self.root / "cache"), **env}
            return Client(StdioServerParameters(command=sys.executable, args=["-m", "framx", "mcp", *args], env=settings))

        async def names(client):
            return {t.name for t in (await client.list_tools()).tools}

        async def run():
            async with start() as client:
                normal = await names(client)
                self.assertNotIn("video_prompts", normal)
                result = await client.get_prompt("video_prompts", arguments={"brief": "A city in the rain"})
                self.assertIn("cyberpunk-city", result.messages[0].content.text)
            async with start(FRAMX_NONINTERACTIVE="1") as client:
                self.assertEqual(normal, await names(client))
                self.assertNotIn("video_prompts", {p.name for p in (await client.list_prompts()).prompts})
            async with start("--video-prompts", FRAMX_DISABLED_TOOLS="video_prompts") as client:
                self.assertEqual(normal, await names(client))
                self.assertNotIn("video_prompts", {p.name for p in (await client.list_prompts()).prompts})
            async with start("--video-prompts") as client:
                self.assertEqual(normal | {"video_prompts"}, await names(client))
                result = await client.call_tool("video_prompts", {"brief": "dancing", "length": 7})
                self.assertIn("dance", result.content[0].text)
                self.assertNotIn("0–", result.content[0].text)
                self.assertNotIn("https://", result.content[0].text)
                result = await client.call_tool("video_prompts", {"brief": "dancing", "length": 7,
                                                                  "timing": True, "pick": "dance"})
                self.assertIn("7s", result.content[0].text)
                self.assertIn("https://github.com/", result.content[0].text)
                query = dict(brief="巴黎街道", length=6, prompt_only=True)
                text = (await client.call_tool("video_prompts", query)).content[0].text
                self.assertTrue(text.startswith("巴黎街道\n\n6 秒"))
                self.assertNotIn("https://", text)
                original = await client.call_tool("video_prompts", dict(query, purpose="Training"))
                self.assertEqual(original.content[0].text, "巴黎街道")
        asyncio.run(run())
