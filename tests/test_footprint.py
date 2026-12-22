"""What framx sends an agent before any tool call, against the limits clients cut it at.

Claude Code 2.1.311 cuts MCP server instructions at 4,096 characters, and each tool description at 4,096 when tools
load upfront (16,384 through tool search). A parameter's description arrives whole, so render's timeline grammar
lives in its timeline parameter.
"""
import argparse
import asyncio
import json
import os
from unittest import mock

from mcp import Client

from framx import server
from tests.helpers import IsolatedTestCase

# Every timeline key and value the 0.4.4 render description documented, as it wrote them. The colour controls ("look")
# left it on purpose. See contract.UNLISTED.
TIMELINE_TERMS = [
    # the timeline object
    '"video"', '"overlays"', '"audio"', '"size"', '"fps"', '"captions"', '"loudness"', '"fade_in"', '"fade_out"',
    '"filters"', '"snap"', '"beats"', '"bars"', '"caption_style"', '"subtitles"', '"subtitle_tracks"', '"caption_file"', '"background"',
    # clips
    '"source"', '"in"', '"out"', '"speed"', '"reverse"', '"gain"', '"mute"', '"mute_at"', '"smooth"', '"at"', '"duration"', '"image"',
    '"color"', '"title"', '"motion"', '"orbit"', '"wave"', '"stack"', '"blur"', '0.1 to 100',
    '"transition"', '"type"', '"fade"', 'fadeblack', 'fadewhite', 'dissolve', 'wipeleft/right/up/down',
    'slideleft/right/up/down', 'smoothleft/right', 'circleopen', 'circleclose', 'radial', 'grain', 'zoomin', 'pixelize',
    '"fit"', '"pad"', '"region"', '"hide"', '"focus"', '"follow"', '[[x, y], [x, y]]', '"zoom"', '"#RRGGBB"',
    '"camera"', '[x, y, zoom]', '"land"', '"ease_in"', 'references/timelines.md',
    '"story"', '"alternative"', '"audition"',
    '"sequence"', '"pattern"', '"start_number"', '"count"', '"30000/1001"', 'frame-%04d.png', '.webp',
    # overlays
    '"text"', '"start"', '"end"', '"position"', '"top"', '"center"', '"bottom"', '"box"', '"contain"', '"cover"',
    '"opacity"', '"blend"', '"normal"', '"multiply"', '"screen"', '"add"', 'VP8/VP9 WebM', '"from"', '"to"', '"ease"',
    '"linear"', '"ease_out"', '"ease_in_out"', '"during"', '"above_captions"', '"loop"', '0.25 to 4', '"waveform"',
    '"voices"', '"mix"', 'fractions of output width', 'fractions of output height',
    # audio
    '"under"', '"duck"', '"by"', '"attack"', '"release"', '"role"', '"music"', '"voice"', '"effect"', 'LUFS',
    '"j_cut"', '"l_cut"', '"pin"', '"sync"', '"until"',
    # captions
    '"keywords"', '"highlight"', '"font"', '"area"', 'Arial Black', 'Helvetica Neue', 'Avenir Next', 'Futura',
    'Georgia', 'PingFang SC', 'Hiragino Sans GB', '9:16', 'null', 'fix_words', 'PlayResX', 'PlayResY',
    'the style Caption', '.words.json',
]
DEFINITIONS_044 = 34_247  # characters of the model-visible tool definitions in 0.4.4, as Claude Code sends them
RENDER_044 = 12_971  # render's part of them


class TestFootprint(IsolatedTestCase):

    @mock.patch.dict(os.environ, {"FRAMX_MCP_FULL": "1"})
    def listed(self):
        async def run():
            async with Client(server.mcp) as client:
                return (await client.list_tools()).tools
        return [t for t in asyncio.run(run()) if ((t.meta or {}).get("ui") or {}).get("visibility") != ["app"]]

    def test_prepare_adds_local_indexes_without_overwriting_edits(self):
        tool = next(t for t in self.listed() if t.name == "prepare_edit")
        hints = tool.annotations.model_dump(by_alias=True)
        self.assertIs(hints["destructiveHint"], False)
        self.assertIs(hints["idempotentHint"], True)
        self.assertIs(hints["openWorldHint"], False)
        self.assertFalse(hints["readOnlyHint"])  # may populate the local speech index

    def test_core_flags_and_mcp_have_one_parameter_registry(self):
        from framx import contract, tool_call
        available = self.listed()
        self.assertLessEqual(contract.CORE, {tool.name for tool in available})
        for tool in available:
            if tool.name not in contract.CORE | {"generate"}:
                continue
            registered = server.mcp.describe(tool.name)
            self.assertEqual(registered["inputSchema"], tool.input_schema)
            parser = tool_call.flags(registered)
            args = {a.dest: a for a in parser._actions if a.dest != "help"}
            self.assertEqual(set(args), set(tool.input_schema["properties"]))
            self.assertEqual({k for k, a in args.items() if a.required}, set(tool.input_schema.get("required", [])))
            for name, action in args.items():
                self.assertIn("--" + name.replace("_", "-"), action.option_strings)
                self.assertEqual(action.help, tool.input_schema["properties"][name].get("description", ""))
                self.assertEqual(action.default, argparse.SUPPRESS)

    def test_instructions_fit_with_a_long_ffmpeg_path_and_the_generator_line(self):
        path = "/" + "f" * 119
        with mock.patch("framx.media.ffmpeg", return_value=path):
            text = server.INSTRUCTIONS + server.tools_line() + server.GENERATE
        self.assertIn(path, text)
        self.assertLessEqual(len(text), 3_900)
        for rule in ("Times are in seconds", "Always pass absolute paths", "Start with profile", "call adopt"):
            self.assertIn(rule, server.INSTRUCTIONS[:300])
        for pointer in ("skill://framx/", "framx://profile"):
            self.assertIn(pointer, server.INSTRUCTIONS)

    def test_every_tool_description_fits(self):
        sizes = {t.name: len(t.description or "") for t in self.listed()}
        sizes["generate"] = len(server.generate.__doc__)  # listed only when a generator is set up
        self.assertEqual({name: n for name, n in sizes.items() if n > 4_000}, {})

    def test_render_documents_every_timeline_key(self):
        render = next(t for t in self.listed() if t.name == "render")
        text = render.description + " " + " ".join(p.get("description", "") for p in render.input_schema["properties"].values())
        text = " ".join(text.split())  # a term may wrap onto the next line
        self.assertEqual([term for term in TIMELINE_TERMS if term not in text], [])

    def test_listed_schemas_carry_no_titles(self):
        # pydantic repeats each parameter's name as a title; framx sends its schemas without them
        def titles(node, schema=True):
            if isinstance(node, list):
                return sum((titles(x) for x in node), [])
            if not isinstance(node, dict):
                return []
            found = ["title"] if schema and isinstance(node.get("title"), str) else []
            for key, value in node.items():
                if key in ("properties", "patternProperties", "$defs"):
                    found += sum((titles(v) for v in value.values()), [])
                elif key in ("items", "prefixItems", "additionalProperties", "propertyNames", "anyOf", "oneOf", "allOf", "not"):
                    found += titles(value)
            return found
        self.assertEqual({t.name: n for t in self.listed() if (n := len(titles(t.input_schema)))}, {})

    def test_render_definition_grows_little(self):
        # render may add 2% of what all tool definitions came to in 0.4.4; other tools grow with the features they add
        render = next(t for t in self.listed() if t.name == "render")
        size = len(json.dumps({"name": "mcp__framx__render", "description": render.description,
                               "input_schema": render.input_schema}, separators=(",", ":"), ensure_ascii=False))
        self.assertLessEqual(size - RENDER_044, DEFINITIONS_044 * 0.02)
