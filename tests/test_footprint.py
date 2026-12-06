"""What framx sends an agent before any tool call, against the limits clients cut it at.

Claude Code 2.1.311 cuts MCP server instructions at 4,096 characters, and each tool description at 4,096 when tools
load upfront (16,384 through tool search). A parameter's description arrives whole, so render's timeline grammar
lives in its timeline parameter.
"""
import asyncio
import json
from unittest import mock

from mcp import Client

from framx import server
from tests.helpers import IsolatedTestCase

# Every timeline key and value the 0.4.4 render description documented, as it wrote them.
TIMELINE_TERMS = [
    # the timeline object
    '"video"', '"overlays"', '"audio"', '"size"', '"fps"', '"captions"', '"loudness"', '"fade_in"', '"fade_out"',
    '"filters"', '"snap"', '"beats"', '"bars"', '"caption_style"', '"subtitles"', '"caption_file"', '"background"',
    # clips
    '"source"', '"in"', '"out"', '"speed"', '"reverse"', '"gain"', '"mute"', '"at"', '"duration"', '"image"',
    '"color"', '"title"', '"blur"', '0.1 to 10',
    '"transition"', '"type"', '"fade"', 'fadeblack', 'fadewhite', 'dissolve', 'wipeleft/right/up/down',
    'slideleft/right/up/down', 'smoothleft/right', 'circleopen', 'circleclose', 'radial', 'grain', 'zoomin', 'pixelize',
    '"fit"', '"pad"', '"focus"', '"follow"', '[[x, y], [x, y]]', '"zoom"', '"#RRGGBB"', '"look"', '"brightness"',
    '"contrast"', '"saturation"', '"gamma"',
    '"sequence"', '"pattern"', '"start_number"', '"count"', '"30000/1001"', 'frame-%04d.png', '.webp',
    # overlays
    '"text"', '"start"', '"end"', '"position"', '"top"', '"center"', '"bottom"', '"box"', '"contain"', '"cover"',
    '"opacity"', '"blend"', '"normal"', '"multiply"', '"screen"', '"add"', 'VP8/VP9 WebM', '"from"', '"to"', '"ease"',
    '"linear"', '"ease_out"', '"ease_in_out"', '"during"', '"above_captions"', '"loop"', '0.25 to 4', '"waveform"',
    '"voices"', '"mix"', 'fractions of output width', 'fractions of output height',
    # audio
    '"under"', '"duck"', '"by"', '"attack"', '"release"', '"role"', '"music"', '"voice"', '"effect"', 'LUFS',
    # captions
    '"keywords"', '"highlight"', '"font"', '"area"', 'Arial Black', 'Helvetica Neue', 'Avenir Next', 'Futura',
    'Georgia', 'PingFang SC', 'Hiragino Sans GB', '9:16', 'null', 'fix_words', 'PlayResX', 'PlayResY',
    'the style Caption', '.words.json',
]
DEFINITIONS_044 = 34_247  # characters of the model-visible tool definitions in 0.4.4, as Claude Code sends them


class TestFootprint(IsolatedTestCase):

    def listed(self):
        async def run():
            async with Client(server.mcp) as client:
                return (await client.list_tools()).tools
        return [t for t in asyncio.run(run()) if ((t.meta or {}).get("ui") or {}).get("visibility") != ["app"]]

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

    def test_tool_definitions_do_not_grow(self):
        total = sum(len(json.dumps({"name": f"mcp__framx__{t.name}", "description": t.description or "",
                                    "input_schema": t.input_schema}, separators=(",", ":"), ensure_ascii=False))
                    for t in self.listed() if t.name != "generate")
        self.assertLessEqual(total, DEFINITIONS_044 * 1.02)
