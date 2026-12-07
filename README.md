# framx

<!-- mcp-name: io.github.Daveyuwang/framx -->

[![PyPI version](https://img.shields.io/pypi/v/framx.svg)](https://pypi.org/project/framx/)
[![CI status](https://github.com/Daveyuwang/framx/actions/workflows/ci.yml/badge.svg)](https://github.com/Daveyuwang/framx/actions/workflows/ci.yml)
[![macOS on Apple silicon](https://img.shields.io/badge/macOS-Apple%20silicon-555555.svg)][setup]
[![Apache 2.0 license](https://img.shields.io/badge/license-Apache%202.0-blue.svg)][license]

**Edit video with your coding agent on an Apple silicon Mac.** Cut a talk by its transcript, build a montage on the beat, or mix footage with graphics and narration. Your agent chooses the edit. framx renders it, checks the finished video, and opens a timeline where you can change a cut by clicking a word.

[Quickstart](#quickstart) · [Review the result](#review-the-result) · [Editing guide][guide] · [Benchmarks][benchmarks]

![President Kennedy says “We choose to go to the Moon.” Then the Apollo 11 countdown runs, each count a giant numeral over a new shot, until the Saturn V lifts off.][liftoff]

*Liftoff*, a 20-second edit that Claude made with framx from NASA’s Apollo 11 film. The cuts land on the announcer’s counts, framx checked the captions against his words, and the clock is drawn in code. [Watch with sound (MP4)][liftoff-mp4]. Footage and voices: [NASA][nasa], public domain. Music: “Born of the Sky” by [Scott Buckley][buckley], CC BY 4.0.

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

## Review the result

![The review card in Claude's desktop app: a frame of the film, its length and shape, “Checks passed”, a strip of its clips, and buttons to open it in the editor or end the review. The review has ended and the card reads “Passed to the chat. Continue there.”][card]

In a chat that supports MCP Apps, such as Claude or Codex, the agent hands over the render as a card with its check result.

![The same film in the framx editor: the clip script, the frame at zero, and a timeline with the clips, the overlay drawn in code, the captions, two voice tracks and the music with its beats.][editor]

Open it in the editor to change a cut by clicking a word, or ask the agent for the change. [Editing guide][guide]

## Generate pictures and shots

![A cherry tree on a hill passes from snow to blossom, to full leaf, to red leaves and back to snow, while a marker travels around a year dial and the month’s name changes.][year]

*One year*, a 14-second loop made without a camera. With `framx generate` (Seedream 5.5 and Seedance 2.5), Claude made a picture of the tree in each season and four shots that run from one picture to the next. It drew the year dial in code and gave each month two beats of the music. [Watch with sound (MP4)][year-mp4]. Music: “Wildflowers” by [Scott Buckley][wildflowers], CC BY 4.0. [Set up generation][generation]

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

[liftoff]: https://raw.githubusercontent.com/Daveyuwang/framx/main/docs/liftoff.webp
[liftoff-mp4]: https://github.com/Daveyuwang/framx/releases/download/v0.5.0/liftoff.mp4
[card]: https://raw.githubusercontent.com/Daveyuwang/framx/main/docs/review-card.png
[editor]: https://raw.githubusercontent.com/Daveyuwang/framx/main/docs/editor.png
[nasa]: https://images.nasa.gov/details/KSC_69-71212-sRGB
[buckley]: https://www.scottbuckley.com.au/library/born-of-the-sky/
[year]: https://raw.githubusercontent.com/Daveyuwang/framx/main/docs/one-year.webp
[year-mp4]: https://github.com/Daveyuwang/framx/releases/download/v0.5.0/one-year.mp4
[wildflowers]: https://www.scottbuckley.com.au/library/wildflowers/
[generation]: https://github.com/Daveyuwang/framx/blob/main/docs/setup.md#image-and-video-generation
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
