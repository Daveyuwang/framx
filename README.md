# framx

<!-- mcp-name: io.github.Daveyuwang/framx -->

[![PyPI version](https://img.shields.io/pypi/v/framx.svg)](https://pypi.org/project/framx/)
[![CI status](https://github.com/Daveyuwang/framx/actions/workflows/ci.yml/badge.svg)](https://github.com/Daveyuwang/framx/actions/workflows/ci.yml)
[![macOS on Apple silicon](https://img.shields.io/badge/macOS-Apple%20silicon-555555.svg)][setup]
[![Apache 2.0 license](https://img.shields.io/badge/license-Apache%202.0-blue.svg)][license]

**Edit video with your coding agent on an Apple silicon Mac.** Cut a talk by its transcript, build a montage on the beat, or mix footage with graphics and narration. Your agent chooses the edit. framx renders it, checks the finished video, and opens a timeline where you can change a cut by clicking a word.

[Quickstart](#quickstart) · [Watch the demo][demo] · [Editing guide][guide] · [Benchmarks][benchmarks]

![A vertical clip in the framx editor, with the spoken passages on the left and the footage, captions and audio aligned on the timeline below][editor]

## Quickstart

Install with [uv](https://docs.astral.sh/uv/). framx requires Python 3.12+ and the Xcode Command Line Tools.

```bash
uv tool install framx
framx init
framx doctor
framx app
```

Choose a recording and a signed-in agent such as Claude Code or Codex. Try this brief with a talk.

> Cut a 45-second vertical clip around the speaker’s strongest argument. Keep the example that makes it convincing and caption the result.

The first transcription downloads a speech model (about 1.6 GB). The app saves new clips in `~/Movies/framx`. For an agent-led install, give your agent the [setup instructions][agent].

## Documentation

| Guide | What you’ll find |
| --- | --- |
| [Editing guide][guide] | Make a first cut, review flagged moments, and export to another editor. |
| [Setup and integrations][setup] | Connect an agent, install a plugin, or configure cloud services. |
| [CLI and MCP tools][tools] · [Timeline reference][timelines] | Script a cut or build a multi-track edit from JSON. |
| [Architecture][architecture] · [Benchmarks][benchmarks] | See how the renderer and checks work, and where they fall short. |

[demo]: https://raw.githubusercontent.com/Daveyuwang/framx/main/docs/demo.gif
[editor]: https://raw.githubusercontent.com/Daveyuwang/framx/main/docs/editor.png
[agent]: https://github.com/Daveyuwang/framx/blob/main/AGENT_SETUP.md
[guide]: https://github.com/Daveyuwang/framx/blob/main/docs/README.md
[setup]: https://github.com/Daveyuwang/framx/blob/main/docs/setup.md
[tools]: https://github.com/Daveyuwang/framx/blob/main/docs/tools.md
[timelines]: https://github.com/Daveyuwang/framx/blob/main/docs/timelines.md
[architecture]: https://github.com/Daveyuwang/framx/blob/main/docs/ARCHITECTURE.md
[benchmarks]: https://github.com/Daveyuwang/framx/blob/main/eval/README.md
[license]: https://github.com/Daveyuwang/framx/blob/main/LICENSE
