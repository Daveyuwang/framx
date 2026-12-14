# framx

<!-- mcp-name: io.github.Daveyuwang/framx -->

[![PyPI version](https://img.shields.io/pypi/v/framx.svg)](https://pypi.org/project/framx/)
[![CI status](https://github.com/Daveyuwang/framx/actions/workflows/ci.yml/badge.svg)](https://github.com/Daveyuwang/framx/actions/workflows/ci.yml)
[![macOS on Apple silicon](https://img.shields.io/badge/macOS-Apple%20silicon-555555.svg)][setup]
[![Apache 2.0 license](https://img.shields.io/badge/license-Apache%202.0-blue.svg)][license]

**Edit video with your coding agent on an Apple silicon Mac.** Give your agent a recording or describe a scene. It chooses the shots and timing. framx renders the cut, checks the finished video and lets you compare revisions on an editable timeline.

[**Quickstart**](#quickstart) | [App tour][tour] | [Documentation][docs] | [中文文档][zh] | [Examples](#examples) | [Benchmarks](#what-framx-adds)

In [18 paired edits](#what-framx-adds), Claude Code used **50.5% fewer input tokens** with framx 0.4.0. Median editing time fell **39.9%**.

![The framx editor at 7.7 seconds. Four shots sit above the music waveform. In Assistant, a request to zoom in on the final reflection has Keep audio mix selected.][editor]

[*Paris after rain*][film] in framx 0.8.3. Four shots, 14.5 seconds, one 132 BPM score. [Light mode][light] | [How the Blender shots were made][paris]

## Quickstart

Use [uv](https://docs.astral.sh/uv/), Python 3.12 or later and the Xcode Command Line Tools. Sign in to Claude Code, Codex or another [supported agent][models] on your Mac. If you installed framx from PyPI before, replace the first command with `uv tool upgrade framx`.

```bash
uv tool install framx
framx init
framx doctor
framx app
```

1. In **Settings → Agents**, choose your [model and reasoning effort][models]. **Full access** lets the agent run tools without asking. Choose **Agent permissions** to block actions that require approval.
2. Open **New clip → Choose a file…** and pick a recorded talk. Select **What is said**, **45 s** and **9:16**.
3. Describe the cut and click **Make the clip**. Try a request like this.

> Open with the speaker’s strongest claim. Keep the example that backs it up, skip the introductions and add captions.

The first transcription downloads a speech model of about 1.6 GB. Open the result in **Library**. By default, framx saves the movie in `~/Movies/framx`.

**No recording?** [Start from a description][description] like “A tram slips through a rainy city at midnight.” [Video Prompts][prompts] offers up to two local shot ideas. Browse them or copy a draft. Your clip request stays unchanged.

## Review the cut

Choose **Review** in the library or open a [review card in chat][card]. Click the filmstrip to pin a moment. **Open in editor** takes you there.

<img src="https://raw.githubusercontent.com/Daveyuwang/framx/main/docs/review-card.png" width="638" alt="Paris after rain in the local review card, paused at 3.3 seconds with checks passed.">

- **Check the render.** Play a flagged moment in **Checks**. Click a word in the transcript to correct a caption or adjust the cut.
- **Review a first cut.** For a short visual edit, select [Self-review the first cut][self-review]. Your chosen agent can compare sampled frames against the original brief. Watch both versions before deciding what to keep.
- **Protect the mix.** To reframe a shot without changing the sound, select **Assistant → Protect parts of the edit → Keep the audio mix**. Compare [Before and After][revisions]. If framx can’t verify the mix, it blocks acceptance.
- **Reuse an edit.** Your agent can learn from repeated changes. In [Memory][memory], see which reviews support a rule, pause it or edit its wording.

## What framx adds

In the [Claude Code benchmark][agent-bench], Sonnet 5.5 edited eight held-out briefs. With framx, it finished faster and used fewer input tokens in **15 of 18 pairs**.

| Metric | Claude Code alone | With framx 0.4.0 | Reduction |
| --- | ---: | ---: | ---: |
| Total input tokens, including cache | 133.2M | **65.9M** | **50.5%** |
| Median time per edit | 16.94 min | **10.18 min** | **39.9%** |
| Full renders | 82 | **66** | **19.5%** |

Both setups delivered **18/18** clips at the requested size and length. In a [blind review of the same exports][visual-edits], two models agreed on **4 wins for framx** and **2 for Claude Code alone**. **12 pairs remained unresolved.** Reviewers saw sampled frames and transcripts without audio.

- **One brief, 63.6% less review time and 68.5% fewer tokens on average** than 0.9.1. In the [36-film comparison](https://github.com/Daveyuwang/framx/blob/v0.9.2/eval/results/0.9.2/README.md), a blind judge preferred all **12** revised default titles. Of **24** agent edits, **23** stayed the same and **1** got worse. A later safeguard kept that original on replay.
- **9 of 12 cuts improved with a new direction.** In the [0.9.1 study][review-study], a blind model judge preferred the new cut in both orders on 9 briefs. The other 3 kept the original. The study found no reliable edge over a single review call.
- **Video Prompts runs on request.** Opening the preview left the agent’s instructions unchanged on [422/422 inputs][isolation]. Compared with 0.8.3, the app kept **24 tools** and delivered identical decoded picture and sound on **17/17** valid timelines.
- **81.7% shorter search replies.** Median reply size fell from **189 to 34.5 tokens** since the earlier preview. The first suggestion matched [24/24 constructed requests][visual-prompts], up from **16/24** with subjects alone.
- **Why keep suggestions optional?** In a [blind comparison][visual-prompts], adding an idea and timing won **2** pairs, lost **3** and left **6** unresolved. One original timed out. [Compare the frames][visual-frames].
- **27.0% less revision time.** In the [Paris test][paris-bench] (0.8.0), reusing unchanged streams cut the median for three revisions from **12.21 s to 8.91 s**. Decoded picture and sound matched in **9/9** pairs. The guard blocked **6/6** attempts to restore a deleted title.
- **12/12 correct decisions with 0 model calls.** The [local checks in 0.8.3][review-bench] located **6/6** injected faults in 12 synthetic revisions. Codex with FFmpeg and Python also scored **12/12** with or without a framx report.

[Reproduce the results and inspect the ablations][benchmarks].

## Examples

| Watch | How it was cut |
| --- | --- |
| [Liftoff, 20 seconds][liftoff] | Claude timed public domain [NASA][nasa] footage to the Apollo 11 countdown. framx checked the captions. Music by Scott Buckley, [Born of the Sky][buckley] (CC BY 4.0). |
| [One year, 14 seconds][year] | A tree cycles through four seasons, with two beats for each month. [Generated shots][generation] by Seedream 5.5 and Seedance 2.5. Music by Scott Buckley, [Wildflowers][wildflowers] (CC BY 4.0). |

## Documentation

| Guide | What you’ll find |
| --- | --- |
| [Editing guide][guide] | Review flagged moments, revise a cut and export to another editor. |
| [Setup and integrations][setup] | Connect an agent, install a plugin or give your agent the [setup instructions][agent]. |
| [CLI and MCP tools][tools] | Script a cut or build a multi-track edit from a [JSON timeline][timelines]. |
| [Architecture][architecture] | See how framx renders a clip and checks the result. |
| [Benchmarks][benchmarks] | Explore the [agent comparison][agent-bench], [revision tests][revision-tests] and [memory evaluation][memory-tests]. |

[film]: https://github.com/Daveyuwang/framx/releases/download/v0.8.3/paris-after-rain.mp4
[editor]: https://raw.githubusercontent.com/Daveyuwang/framx/main/docs/editor.png
[light]: https://raw.githubusercontent.com/Daveyuwang/framx/main/docs/editor-light.png
[docs]: https://daveyuwang.github.io/framx/en/
[zh]: https://daveyuwang.github.io/framx/zh/
[liftoff]: https://raw.githubusercontent.com/Daveyuwang/framx/main/docs/liftoff.webp
[card]: https://daveyuwang.github.io/framx/en/review/#open
[models]: https://daveyuwang.github.io/framx/en/agents/#model
[self-review]: https://daveyuwang.github.io/framx/en/review/#self-review
[review-study]: https://github.com/Daveyuwang/framx/blob/v0.9.1/eval/results/0.9.1/README.md
[revisions]: https://daveyuwang.github.io/framx/en/review/#compare
[memory]: https://daveyuwang.github.io/framx/en/memory/
[description]: https://daveyuwang.github.io/framx/en/create/
[prompts]: https://github.com/Daveyuwang/framx/blob/v0.9.0/docs/README.md#start-from-a-description
[visual-edits]: https://github.com/Daveyuwang/framx/blob/v0.9.0/eval/results/0.9.0/editing/README.md
[isolation]: https://github.com/Daveyuwang/framx/blob/v0.9.0/eval/results/0.9.0/isolation.md
[visual-prompts]: https://github.com/Daveyuwang/framx/blob/v0.9.0/eval/results/0.9.0/README.md
[visual-frames]: https://github.com/Daveyuwang/framx/blob/v0.9.0/eval/results/0.9.0/README.md#requirements-and-visible-defects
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
[tour]: https://github.com/Daveyuwang/framx/blob/main/docs/README.md
[guide]: https://daveyuwang.github.io/framx/en/cut/
[setup]: https://github.com/Daveyuwang/framx/blob/main/docs/setup.md
[tools]: https://daveyuwang.github.io/framx/en/commands/
[timelines]: https://daveyuwang.github.io/framx/en/timeline/
[architecture]: https://github.com/Daveyuwang/framx/blob/main/docs/ARCHITECTURE.md
[benchmarks]: https://github.com/Daveyuwang/framx/blob/main/eval/README.md
[license]: https://github.com/Daveyuwang/framx/blob/main/LICENSE
