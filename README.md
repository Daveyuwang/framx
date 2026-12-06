# framx

<!-- mcp-name: io.github.Daveyuwang/framx -->

[![PyPI version](https://img.shields.io/pypi/v/framx.svg)](https://pypi.org/project/framx/)
[![CI status](https://github.com/Daveyuwang/framx/actions/workflows/ci.yml/badge.svg)](https://github.com/Daveyuwang/framx/actions/workflows/ci.yml)
[![macOS on Apple silicon](https://img.shields.io/badge/macOS-Apple%20silicon-555555.svg)][setup]
[![Apache 2.0 license](https://img.shields.io/badge/license-Apache%202.0-blue.svg)][license]

**Edit video with your coding agent on an Apple silicon Mac.** Cut a talk by its transcript, build a montage on the beat, or mix footage with graphics and narration. Your agent chooses the edit. framx renders it, checks the finished video, and opens a timeline where you can change a cut by clicking a word.

[Quickstart](#quickstart) · [Editor walkthrough][demo] · [Editing guide][guide] · [Benchmarks][benchmarks]

![A galloping horse freezes mid-stride with all four hooves in the air, then the original photographic plate reveals the full sequence.][gallop]

*The Horse in Motion*, an 18-second framx edit of Eadweard Muybridge’s 1878 photographs. [Download with sound (MP4)][film] · [Original plate, Library of Congress][plate]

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

- On eight held-out briefs in a 60-run study, Claude Code with framx 0.4.0 took **10.2 minutes** per edit (median) versus **17.0** without framx, using **51% fewer input tokens**. [Agent benchmark][agent-bench]
- On 60 English shot descriptions, SigLIP 2 averaged **86% recall** in the top five results within each video, versus **15%** for keyword search. [Retrieval benchmark][retrieval]
- The video check caught **36/36 planted defects** and passed **23/23 clean clips** on its tuning set. [Defects and controls][qc] · [Frame comparisons in DaVinci Resolve][resolve]

| Guide | What you’ll find |
| --- | --- |
| [Editing guide][guide] | Make a first cut, review flagged moments, and export to another editor. |
| [Setup and integrations][setup] | Connect an agent, install a plugin, or configure cloud services. |
| [CLI and MCP tools][tools] · [Timeline reference][timelines] | Script a cut or build a multi-track edit from JSON. |
| [Architecture][architecture] · [Benchmarks][benchmarks] | See how the renderer and checks work, and where they fall short. |

[demo]: https://raw.githubusercontent.com/Daveyuwang/framx/main/docs/demo.gif
[gallop]: https://raw.githubusercontent.com/Daveyuwang/framx/main/docs/horse-in-motion.webp
[film]: https://github.com/Daveyuwang/framx/raw/refs/heads/main/docs/horse-in-motion.mp4
[plate]: https://www.loc.gov/pictures/item/97502309/
[agent-bench]: https://github.com/Daveyuwang/framx/blob/main/eval/README.md#editing-with-an-agent
[retrieval]: https://github.com/Daveyuwang/framx/blob/main/eval/README.md#finding-shots-by-description
[qc]: https://github.com/Daveyuwang/framx/blob/main/eval/README.md#caption-and-video-checks
[resolve]: https://github.com/Daveyuwang/framx/blob/main/docs/renderer-notes.md#davinci-resolve-import
[agent]: https://github.com/Daveyuwang/framx/blob/main/AGENT_SETUP.md
[guide]: https://github.com/Daveyuwang/framx/blob/main/docs/README.md
[setup]: https://github.com/Daveyuwang/framx/blob/main/docs/setup.md
[tools]: https://github.com/Daveyuwang/framx/blob/main/docs/tools.md
[timelines]: https://github.com/Daveyuwang/framx/blob/main/docs/timelines.md
[architecture]: https://github.com/Daveyuwang/framx/blob/main/docs/ARCHITECTURE.md
[benchmarks]: https://github.com/Daveyuwang/framx/blob/main/eval/README.md
[license]: https://github.com/Daveyuwang/framx/blob/main/LICENSE
