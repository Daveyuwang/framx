# framx

<!-- mcp-name: io.github.Daveyuwang/framx -->

[![PyPI version](https://img.shields.io/pypi/v/framx.svg)](https://pypi.org/project/framx/)
[![CI status](https://github.com/Daveyuwang/framx/actions/workflows/ci.yml/badge.svg)](https://github.com/Daveyuwang/framx/actions/workflows/ci.yml)
[![macOS on Apple silicon](https://img.shields.io/badge/macOS-Apple%20silicon-555555.svg)][setup]
[![Apache 2.0 license](https://img.shields.io/badge/license-Apache%202.0-blue.svg)][license]

**Edit video with your coding agent on an Apple silicon Mac.** Give your agent a recording or describe a scene. It chooses the shots and timing. framx renders the cut, checks the finished video and lets you compare revisions on an editable timeline.

[**Documentation**][docs] | [**中文文档**][zh] | [Quickstart](#quickstart) | [Benchmarks](#what-framx-adds)

![President Kennedy says “We choose to go to the Moon.” Then the Apollo 11 countdown runs, each count a giant numeral over a new shot, until the Saturn V lifts off.][liftoff]

In *Liftoff*, Claude cut 20 seconds of Apollo 11 footage to the announcer’s countdown and drew the clock in code. framx checked the captions against the recording. [NASA][nasa] supplied the public domain footage and voices. “Born of the Sky” by [Scott Buckley][buckley] is licensed under CC BY 4.0.

## Quickstart

This walkthrough uses the development version on `main`. You’ll need [uv](https://docs.astral.sh/uv/), Python 3.12 or later and the Xcode Command Line Tools. For the PyPI release, see [Setup][setup].

```bash
uv tool install git+https://github.com/Daveyuwang/framx@main
framx init
framx doctor
framx app
```

Choose a signed-in agent such as Claude Code or Codex. In **Settings → Agents**, you can pick a [model and reasoning effort][models]. To limit the default full tool access, switch **Tool access** to **Agent permissions**.

In **New clip**, choose a recording of a talk and select **What is said**. Set the length to **45 s** and the shape to **9:16**. Try this brief.

> Open with the speaker’s strongest claim. Keep the example that backs it up, skip the introductions and add captions.

Click **Make the clip**. The first transcription downloads a speech model (about 1.6 GB). New clips go to `~/Movies/framx`.

## Review the result

Open the clip from the library or a [review card in chat][card]. In **Checks**, jump to a flagged moment to hear a clipped word or inspect a mistimed caption. Click a word in the transcript to adjust the cut.

If the captions cover the speaker’s name, ask **Assistant** to move them up. Select **Keep the audio mix** to preserve the sound. Compare [**Before** and **After**][revisions] before accepting the change. If framx can’t verify that the mix stayed the same, it blocks acceptance.

Your agent can learn from edits you repeat. In [**Memory**][memory], inspect the reviews behind a suggested rule, keep it or dismiss it.

## What framx adds

| Task | Result |
| --- | --- |
| [Edit eight briefs with Claude Code][agent-bench] | With framx 0.4.0, Sonnet 5.5 finished faster and used fewer input tokens in 15 of 18 paired runs. Both setups delivered all 18 clips at the requested size and length. |
| [Revise the Paris cut three times][paris-bench] | Reusing unchanged streams cut median proposal time from 12.21 to 8.91 seconds. Decoded picture and sound matched in all nine pairs. The guard blocked all six attempts that also restored a deleted title. |
| [Check 12 revisions with Codex][review-bench] | Codex with FFmpeg and Python scored 12/12. Adding a framx report also scored 12/12. Both located all six faults. |

These tests measure delivery, revision time and error detection. They leave creative preference open. [Reproduce the results and inspect the ablations][benchmarks].

## Generate pictures and shots

![A cherry tree on a hill passes from snow to blossom, to full leaf, to red leaves and back to snow, while a marker travels around a year dial and the month’s name changes.][year]

In *One year*, Claude used [framx generate][generation] with Seedream 5.5 and Seedance 2.5 to make four seasonal views of a tree and the shots between them. It drew the dial in code and gave each month two beats of “Wildflowers” by [Scott Buckley][wildflowers] (CC BY 4.0). The loop lasts 14 seconds.

To try your own idea, choose [**Start from a description**][description]. For a local 3D example, see how [a Paris street folds overhead in Blender][paris].

## Documentation

| Guide | What you’ll find |
| --- | --- |
| [Editing guide][guide] | Review flagged moments, revise a cut and export to another editor. |
| [Setup and integrations][setup] | Connect an agent, install a plugin or give your agent the [setup instructions][agent]. |
| [CLI and MCP tools][tools] | Script a cut or build a multi-track edit from a [JSON timeline][timelines]. |
| [Architecture][architecture] | See how framx renders a clip and checks the result. |
| [Benchmarks][benchmarks] | Explore the [agent comparison][agent-bench], [revision tests][revision-tests] and [memory evaluation][memory-tests]. |

[docs]: https://daveyuwang.github.io/framx/en/
[zh]: https://daveyuwang.github.io/framx/zh/
[liftoff]: https://raw.githubusercontent.com/Daveyuwang/framx/main/docs/liftoff.webp
[card]: https://daveyuwang.github.io/framx/en/review/#open
[models]: https://daveyuwang.github.io/framx/en/agents/#model
[revisions]: https://daveyuwang.github.io/framx/en/review/#compare
[memory]: https://daveyuwang.github.io/framx/en/memory/
[description]: https://daveyuwang.github.io/framx/en/create/
[paris]: https://github.com/Daveyuwang/framx/blob/main/eval/paris/README.md
[nasa]: https://images.nasa.gov/details/KSC_69-71212-sRGB
[buckley]: https://www.scottbuckley.com.au/library/born-of-the-sky/
[year]: https://raw.githubusercontent.com/Daveyuwang/framx/main/docs/one-year.webp
[wildflowers]: https://www.scottbuckley.com.au/library/wildflowers/
[generation]: https://daveyuwang.github.io/framx/en/privacy/#generate
[agent-bench]: https://github.com/Daveyuwang/framx/blob/main/eval/README.md#editing-with-an-agent
[paris-bench]: https://github.com/Daveyuwang/framx/blob/main/eval/results/0.8.0/README.md
[review-bench]: https://github.com/Daveyuwang/framx/blob/main/eval/results/0.8.3/README.md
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
