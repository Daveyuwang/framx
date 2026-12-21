# framx

<!-- mcp-name: io.github.Daveyuwang/framx -->

[![PyPI version](https://img.shields.io/pypi/v/framx.svg)](https://pypi.org/project/framx/)
[![CI status](https://github.com/Daveyuwang/framx/actions/workflows/ci.yml/badge.svg)](https://github.com/Daveyuwang/framx/actions/workflows/ci.yml)
[![macOS on Apple silicon](https://img.shields.io/badge/macOS-Apple%20silicon-555555.svg)][setup]
[![Apache 2.0 license](https://img.shields.io/badge/license-Apache%202.0-blue.svg)][license]

**Make and edit video in the chat you already use.** Give your agent a recording, a rough idea or last week’s export. framx finds the source moments, renders the cut on your Mac and checks what changed. Open the same edit later to move a shot, correct a word or compare versions.

[**First edit**](#quickstart) | [Work in chat](https://github.com/Daveyuwang/framx/blob/main/docs/agent-workflow.md) | [App tour](https://github.com/Daveyuwang/framx/blob/main/docs/README.md) | [Documentation][docs] | [中文文档][zh] | [Examples](#examples) | [Benchmarks](https://github.com/Daveyuwang/framx/blob/main/docs/evidence.md)

![Five shots in the framx editor. A note at 10.8 seconds asks the agent to move the logo and tagline up by 4% while protecting the soundtrack.][editor]

*Mono M01*, a 12-second product edit made with the bundled footage. [Light mode][light] | [Mark a frame for your agent](https://github.com/Daveyuwang/framx/blob/main/docs/agent-workflow.md#mark-the-exact-frame) | [Rebuild this edit](https://github.com/Daveyuwang/framx/blob/main/eval/README.md#check-the-chat-workflow)

## Quickstart

Use an Apple silicon Mac with [uv](https://docs.astral.sh/uv/), Python 3.12+ and the Xcode Command Line Tools. [Install a release][setup] or run the commands below from this checkout to [connect your agent](https://github.com/Daveyuwang/framx/blob/main/docs/setup.md#connect-an-agent).

```bash
uv run framx init
uv run framx doctor
```

In a new session, give your agent a recording and ask for the cut.

> From /Users/me/Movies/talk.mp4, keep the speaker’s rule about meetings and the example that proves it. Keep it under 15 seconds at natural speed. Add captions and give me the file.

If the agent needs a hint, start with **$framx**. Follow up with “Make a vertical and a square version. Keep the sound and show me the framing.” [Try the same edit from the terminal](https://github.com/Daveyuwang/framx/blob/main/docs/agent-workflow.md).

**Try it without signing in.** Run `uv run framx app` and choose **Edit sample**. Open **Shots**, move the reveal, play the cut and save a new render. For your own footage, choose **New clip → Choose a file… → Quick cut**. Use **Select by text** to hear and keep sentences.

**Start from an idea.** [Describe a scene](https://github.com/Daveyuwang/framx/blob/main/docs/README.md#start-from-a-description), try a local **Motion title** or use **Copy for agent** to continue in chat. Check [agent access](https://github.com/Daveyuwang/framx/blob/main/docs/README.md#agent-access) before starting an unattended run. The first speech edit may download a model of about 1.6 GB.

## Review the cut

Choose **Review** in the library or open a [review card in chat][card]. Click the filmstrip to pin a moment. **Open in editor** takes you there.

<img src="https://raw.githubusercontent.com/Daveyuwang/framx/main/docs/review-card.png" width="638" alt="Paris after rain in the local review card, paused at 3.3 seconds with checks passed.">

- **Check the render.** Play a flagged moment in **Checks**. Click a word in the transcript to correct a caption or adjust the cut.
- **Review a first cut.** For a short visual edit, select [Review the first cut against my brief][self-review]. Your chosen agent can compare sampled frames against the original brief. Watch both versions before deciding what to keep.
- **Protect the mix.** To reframe a shot without changing the sound, select **Assistant → Protect → Keep the audio mix**. Compare [Before and After][revisions]. If framx can’t verify the mix, it blocks acceptance.
- **Reuse an edit.** Your agent can learn from repeated changes. In [Memory][memory], see which reviews support a rule, pause it or edit its wording.

## What framx adds

[Reopen a saved revision](https://github.com/Daveyuwang/framx/blob/main/docs/README.md#compare-saved-versions) to see the changed fields, play both cuts or compare the same frame. [Make a 12-second product film and verify a title change](https://github.com/Daveyuwang/framx/blob/main/eval/README.md#check-the-chat-workflow) with the bundled footage.

In [18 paired edits](https://github.com/Daveyuwang/framx/blob/main/docs/evidence.md), Claude Code used **50.5% fewer input tokens** with framx 0.4.0. Median editing time fell **39.9%**. Both setups delivered every clip. Blind reviewers left 12 pairs unresolved.

## Examples

| Watch | How it was cut |
| --- | --- |
| [Paris after rain, 14.5 seconds][film] | Four [Blender shots][paris] cut to a 132 BPM score. |
| [Liftoff, 20 seconds][liftoff] | Claude timed public domain [NASA][nasa] footage to the Apollo 11 countdown. framx checked the captions. Music by Scott Buckley, [Born of the Sky][buckley] (CC BY 4.0). |
| [One year, 14 seconds][year] | A tree cycles through four seasons, with two beats for each month. [Generated shots][generation] by Seedream 5.5 and Seedance 2.5. Music by Scott Buckley, [Wildflowers][wildflowers] (CC BY 4.0). |

## Documentation

| Guide | What you’ll find |
| --- | --- |
| [Chat and terminal](https://github.com/Daveyuwang/framx/blob/main/docs/agent-workflow.md) | Pick passages, revise a saved cut and deliver several sizes. |
| [Editing guide][guide] | Review flagged moments, revise a cut and export to another editor. |
| [Setup and integrations][setup] | Connect an agent, install a plugin or give your agent the [setup instructions][agent]. |
| [CLI and MCP tools][tools] | Script a cut or build a multi-track edit from a [JSON timeline][timelines]. |
| [Architecture][architecture] | See how framx renders a clip and checks the result. |
| [Benchmarks][benchmarks] | Explore the [agent comparison][agent-bench], [revision tests][revision-tests] and [memory evaluation][memory-tests]. |

[film]: https://github.com/Daveyuwang/framx/releases/download/v0.8.3/paris-after-rain.mp4
[editor]: https://raw.githubusercontent.com/Daveyuwang/framx/main/docs/shots.png
[light]: https://raw.githubusercontent.com/Daveyuwang/framx/main/docs/shots-light.png
[docs]: https://daveyuwang.github.io/framx/en/
[zh]: https://daveyuwang.github.io/framx/zh/
[liftoff]: https://raw.githubusercontent.com/Daveyuwang/framx/main/docs/liftoff.webp
[card]: https://daveyuwang.github.io/framx/en/review/#open
[self-review]: https://daveyuwang.github.io/framx/en/review/#self-review
[revisions]: https://daveyuwang.github.io/framx/en/review/#compare
[memory]: https://daveyuwang.github.io/framx/en/memory/
[paris]: https://github.com/Daveyuwang/framx/blob/main/eval/paris/README.md
[nasa]: https://images.nasa.gov/details/KSC_69-71212-sRGB
[buckley]: https://www.scottbuckley.com.au/library/born-of-the-sky/
[year]: https://raw.githubusercontent.com/Daveyuwang/framx/main/docs/one-year.webp
[wildflowers]: https://www.scottbuckley.com.au/library/wildflowers/
[generation]: https://daveyuwang.github.io/framx/en/privacy/#generate
[agent-bench]: https://github.com/Daveyuwang/framx/blob/main/eval/README.md#editing-with-an-agent
[revision-tests]: https://github.com/Daveyuwang/framx/blob/main/eval/README.md#saved-revisions
[memory-tests]: https://github.com/Daveyuwang/framx/blob/main/eval/README.md#review-memory
[agent]: https://github.com/Daveyuwang/framx/blob/main/AGENT_SETUP.md
[guide]: https://daveyuwang.github.io/framx/en/cut/
[setup]: https://github.com/Daveyuwang/framx/blob/main/docs/setup.md
[tools]: https://daveyuwang.github.io/framx/en/commands/
[timelines]: https://daveyuwang.github.io/framx/en/timeline/
[architecture]: https://github.com/Daveyuwang/framx/blob/main/docs/ARCHITECTURE.md
[benchmarks]: https://github.com/Daveyuwang/framx/blob/main/eval/README.md
[license]: https://github.com/Daveyuwang/framx/blob/main/LICENSE
