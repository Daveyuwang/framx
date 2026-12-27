# Benchmarks

[Project home](../README.md) | [Architecture](../docs/ARCHITECTURE.md)

## Real three-turn comparisons

[Codex with framx, ffmpeg-skill and no video skill](results/0.9.3/agents/README.md) is the largest comparison. **Codex alone did better than framx 0.9.3 and the skill**: it delivered 36 of 36 turns against 35 for each, and a median conversation took 135 seconds against 173 with framx. Later versions have not been compared in full. The page reports delivery and blind preferences separately, including the pairs that still need human playback. It also covers installation, first calls and three creation tasks with video-shotcraft. Run `python -m eval.replay_agents` offline to check the counts and recompute the results.

[Continuing after a person's cut](results/0.14.0/README.md) asks whether an agent's next version brings back what a person cut out. In a pilot of three videos in Claude Code with Opus 5.6, both sides kept 18 of 18 cuts, and framx 0.14.0 was no faster at the median.

[Codex alone and with framx](codex_rounds/README.md) compares delivery quality, elapsed time and reported token use across an initial request, a revision and a new conversation. The user prompts never name the editor. Replay the published measurements locally or inspect the [evaluation rules](codex_rounds/protocol.md).

## Check the chat workflow

From the repository root on an Apple silicon Mac with the project environment, use a fresh directory for each run.

```sh
uv run python eval/agent_workflow.py /tmp/framx-demo
uv run python eval/codex_discovery.py
```

- [The workflow](agent_workflow.py) uses a real MCP client with isolated local data and the bundled [Mono source](../src/framx/sample/README.md). It renders a 12-second product film, recovers its timeline, changes one headline with the mix and surrounding picture protected, reads it back, previews framing and exports vertical and square versions. All four renders must contain 360 frames and pass local checks. Both versions must pass the mix comparison. Play `Mono v2.mp4`, inspect `Framing.jpg`, `Social/Comparison.jpg` and `Results.json`. The folder contains the sources and state needed to reopen the timeline.
- [The discovery check](codex_discovery.py) requires the Codex CLI. It inspects local skill and MCP tool lists through the [Codex app server](https://learn.chatgpt.com/docs/app-server) in temporary trusted projects. It checks both skill names in a checkout and again after a user installation in a temporary home.
- Neither exercise sends a model turn or measures automatic routing. For a speech cut, follow the [local verification recipe](../.claude/skills/verify-framx/features/headless.md). For historical model comparisons, see [the benchmark summaries](../docs/evidence.md).

## Does a visual review improve the cut?

The [camera movement pilot](results/0.9.3/camera/README.md) compares a new opening crop with 0.9.2. On 12 agent edits, one pan tied and 11 files matched. Two upward reveals won in a separate check that started from full-frame footage.

The [0.9.3 pilot](results/0.9.3/README.md) tests whether a different crop, title duration or cut point improves an agent's first edit. It compares the same films with 0.9.2 and a one-pass critique.

The [0.9.2 study](results/0.9.2/README.md) tests the first cut with the original brief alone. It separates default titles, authored edits and shots without text, and reports review time and token use. [Verify the results or watch the edits](quality/original_brief/README.md).

The [0.9.1 study](results/0.9.1/README.md) compares one general critique, a critique tied to a visible problem and a separate comparison of both cuts. It reports gains, losses, disagreements and unchanged edits separately. [Watch the full pairs or reproduce the checks](quality/README.md#self-review).

## Does a shot idea help?

[Search and delivery checks](results/0.9.0/isolation.md) compare the local search with its earlier implementation and the ordinary edit with 0.8.3. They measure response time, context, retrieval misses and decoded picture and sound.

The [Video Prompts study](results/0.9.0/README.md) separates finding a relevant example from making a better film. It compares the same short brief four ways, with and without a matched idea and a timing plan. The [archived editing review](results/0.9.0/editing/README.md) asks what happened to the quality of the cuts that saved time and tokens in 0.4.0.

Run these checks offline from the repository root. The [reproduction guide](quality/README.md) explains how to play the finished clips anonymously.

| Command | What it checks |
| --- | --- |
| `python -m eval.quality.self_review.score` | Verify both orders of the blind votes, decisions, protections and costs without calling a model. |
| `python -m eval.quality.lookup --time` | Rank 24 constructed requests and skip 16 more. Compare subject matching with the full search. |
| `python -m eval.quality.score` | Recount the new-shot comparisons, including failures, calibration and order effects. |
| `python -m eval.quality.editorial` | Recount decisions on the 36 archived edits, grouping repeat attempts by brief. |
| `python -m eval.quality.repairs` | Check the results of reframing the two screen recordings that lost. |

## Run a quick review benchmark

Run these from the checkout with the framx environment active. All four commands work offline.

| Command | What it checks |
| --- | --- |
| `python eval/review_bench.py` | Recompute decisions, fault locations, timing and token totals from [six recorded Codex sessions](results/0.8.3/README.md). |
| `python eval/review_bench.py "$(mktemp -d)"` | Generate 12 pairs and run the current picture and sound checks. This took 4.53 seconds locally, including fixture generation. |
| `python eval/replay_evidence.py` | Recompute the [36-case revision study and ablations](results/0.7.0/README.md), plus the earlier 18-case text-only pilot. |
| `python eval/memory_replay.py` | Check saved preferences against [eight constructed histories](results/0.8.1/README.md). |

The 0.8.3 tool-use trial was a tie. Codex reviewed 12/12 correctly using FFmpeg and Python, with the same score when given a framx report. Making the CLI available on its own led to zero framx calls. [See the protocol and optional live runs](results/0.8.3/README.md).

In the earlier ablation, framx located 17/18 faults. Removing trim alignment reduced that to 12 and removing the allowed picture window reduced it to 11. A full-frame FFmpeg script with the correct trim offset supplied located all 18. [Inspect the controls and false alarms](results/0.7.0/README.md).

## Saved revisions

[Three Paris edits](results/0.8.0/README.md) compare a full render with stream reuse and test whether a repair restores the approved picture. The replay runs locally without a model.

## Editing with an agent

Before starting Claude Code, run `.venv/bin/python eval/agent_bench.py preflight OUT` with a directory outside the repository. This checks the CLI version, command search path and links in the local skills without loading footage or starting Claude. The [runner](agent_bench.py) also performs these checks at the start of `run`. The framx runs use the same executable for the CLI and MCP and get a full copy of the plugin's skills. The bare runs get neither.

For framx 0.4.0, Claude Code (Sonnet 5.5) edited ten briefs three ways: with no editing tools of its own, with framx 0.3.0 and with framx 0.4.0. Five briefs ran three times in each arm and five once, 60 runs in all: an explainer drawn with code, a product demo from a screen recording, a talk mixed with generated pictures, a montage cut to a song, and spoken clips. framx's `check_video` read every output file the same way, without the render record. [Method and every run](runs/EDITING.md#framx-040-against-030-and-the-bare-agent)

| Eight briefs not used to build 0.4.0, 18 runs per arm | Bare agent | framx 0.3.0 | framx 0.4.0 |
| --- | --- | --- | --- |
| Delivered at the asked size and length | 18 | 18 | 18 |
| READY on the file | 11 | 9 | 13 |
| READY with the findings shown wrong set aside | 15 | 14 | 16 |
| Minutes per run, median | 16.94 | 9.07 | 10.18 |
| Input tokens, total | 133.2 M | 55.0 M | 65.9 M |
| Full renders, total | 82 | 60 | 66 |

Pairing by brief and repeat, Sonnet 5.5 with 0.4.0 used less time and fewer input tokens than the same agent without framx in 15 of 18 pairs. The agent could still use shell tools, including FFmpeg. The medians above use [raw elapsed seconds](runs/agents/release-0.4.0.json) before rounding. The tool setup combined the MCP server and skill. The web editor was outside this comparison.

In a [later blind review](results/0.9.0/editing/README.md), two models saw the request, sampled frames and a transcript where available. They agreed on **4 wins for framx, 2 losses and 12 unresolved pairs**. Of the 15 pairs that saved both time and tokens, 4 won, 1 lost and 10 remained unresolved. Across eight distinct briefs there was no clear visual winner. Neither model heard the soundtracks.

On review, 29 of the check's 39 findings on these briefs were wrong: most were other text low in the frame, such as the recorded app's interface or a chart's labels, read as captions. The audiovisual judge picked the intact clip in both orders on 3 of 14 damaged controls, below the required 12, so the edits have no audiovisual ranking. On the two spoken briefs, a transcript judge preferred the bare agent's clip to 0.4.0's in 3 of 4 pairs, and 0.4.0's to 0.3.0's in 3 of 4.

**framx 0.11.0 on the same eight briefs.** On 25 December 2026 the 36 runs with and without framx were repeated with 0.11.0, the same Claude Code, model, effort and material. The measures were fixed before the first run and no run was repeated or left out.

| Eight briefs, 18 runs per arm | Bare agent | framx 0.11.0 |
| --- | --- | --- |
| Delivered at the asked size and length | 18 | 18 |
| READY on the file | 13 | 14 |
| Minutes per run, median | 14.46 | 11.97 |
| Input tokens, total | 117.5 M | 104.1 M |

framx was faster in 13 of the 18 pairs and used fewer input tokens in 12. A two-sided sign test on the 13 gives p of about 0.10. The bare agent was also faster than on 5 December, by 15% at the median, so rounds on different days differ by about as much as the two arms do here. `check_video` answered NOT READY in 8 of the 18 framx runs. Five ended on READY. The other three were the product demo, where all but one of the last findings were a person inside the recorded app's player that a zoom onto a control cuts. The agents left them and said why. `check_video` now recognises a recorded screen by its small text. These briefs were analysed during development after 0.4.0, and no judge has compared the movies. [Every run](runs/agents/release-0.11.0.json)

**Limits of the 0.11.0 setup.** The runner provided the MCP server but left the CLI off `PATH` and copied only the reference pages. The prompt linked to an editing guide outside that directory. In 10 of 18 framx runs the shell reported that it could not find `framx`. In 9 runs the agent used `find` to look for skills. These counts overlap. The table includes all that work. We have not measured how much time or context the corrected setup saves.

**framx 0.5.0 against 0.4.4.** In framx 0.4.0's 18 runs on the eight briefs above, the results of `frames` and `shots`, mostly pictures, added about 28% of the input tokens and the agent's thinking an estimated 22 to 24%; framx's instructions, skill and tool definitions together added about 11%. Replayed with 0.5.0's changes, the same calls take 0.16% fewer tokens, and 4.3% less time because indexing no longer waits for the shots' measurement. In a live comparison with two runs of each version on each of two briefs, 0.5.0's agents asked for pictures with about half as many pixels. On the product demo they used 42% fewer megapixels of pictures and 10% fewer input tokens, at about the same price. On the talk, both 0.5.0 runs took a detour through crops that cut off part of the speaker and cost 2.5 and 2.3 times as much as 0.4.4's, which two runs cannot pin on the version. Scored without the render record, both 0.5.0 clips of the talk were NOT READY for sound that stops while still loud. Both stops came from silence that framx left before some joins, in 0.4.4 and in the pre-release 0.5.0 these runs used. The released 0.5.0 fills that silence with the clip's own sound. Rendered again with an earlier version of that fix, whose sound differs from the release's only in the last 5 ms of each clip, both clips are READY. [Method, replay and every run](runs/EDITING.md#framx-050-against-044)

**Earlier rounds.** framx 0.2 against the bare agent on eight spoken and montage briefs, one run each: in round one framx finished faster on 7 of 8 and used 42% fewer input tokens, not counting a bare run that stopped without reporting them. Blind reviewers of contact sheets preferred the bare clips in 13 of 16 picks in round one, and the framx clips in 9 of 16 in each of the two rounds after its captions changed. [Earlier rounds](runs/EDITING.md#claude-code-with-and-without-framx)

**Agent setup.** In one run with a fresh home directory, DeepSeek Harness installed framx from its setup instructions and delivered a checked 20-second vertical clip in about six minutes. It used the CLI while the MCP tools loaded. [Setup run](runs/EDITING.md#set-up-by-another-agent)

**Generated material.** Three briefs called for pictures the recording could not supply. Blind reviewers picked the generation-enabled clips in 12 of 12 reviews, with order reversed. The agent used the generator in two briefs and drew cards in the third. Generation cost about 21 yuan, with one run per brief and configuration. [Generation comparison](runs/EDITING.md#with-a-generator-for-pictures-and-shots)

## Creative brief with no source footage

[Paris after rain](briefs/paris-after-rain.md) starts from one sentence about a dreamlike street. Give the agent only the opening request to test how it develops a shot and chooses tools. For a separate revision test, give every editor the same 12-second treatment and ask for one timing change while preserving the camera and sound. The brief includes a draft timeline and negative controls.

## Replay a revision against an approved clip

Run `.venv/bin/python eval/revision_controls.py OUT` on a set of pairs built by `agent_bench.py controls OUT --clips RUNS`. It reads `OUT/judge/controls.json`, `key.json` and the clips, then prints a JSON report. The replay runs locally without a model or an API key. For a small test that creates its own media, run `.venv/bin/python -m unittest tests.test_revision_controls`.

Each pair has an approved reference and either a copy or one known change. The replay measures picture and audio timing, newly black frames, central image detail and audio levels. The report shows what it detected, whether that matched the intervention and any false alarms on copies. A detected trim says how much of the opening was removed. It cannot tell whether the cut interrupted a word. This exercise measures specific changes relative to a reference. It does not rank two independent edits.

### Exercise the shipping comparator

Run `.venv/bin/python eval/revision_controls.py OUT --engine diff` against the same archive. The engine receives only the two file paths. The scorer checks for a detection that matches the planted intervention, including its timing or magnitude where specified. Inspect the event count, alignment and review time too. A matching event can coexist with unnecessary review windows.

In a development replay on 12 December 2026, the comparator found a matching event on all 14 changed pairs and flagged none of six copies. Two picture delays had a measured offset but no reliable alignment for the whole file. Both head trims also triggered extensive mix review. These cases informed the thresholds. The counts measure calibration on known interventions and do not establish performance on unseen edits.

For a creative self-review, keep the original short request and inspect an opening, midpoint, ending and motion interval. Record an observable claim, its timestamp and an unresolved risk for each. Keep the self-review separate from the decoded checks. The [Paris case](briefs/paris-after-rain.md) provides a controlled second edit.

## Caption and video checks

The check caught **36 of 36 planted defects** and passed all 23 clean test clips. The thresholds were tuned on these cases. Two new picture checks make a video NOT READY only on evidence from framx's render record: frames missing, or an overlay's transparent part drawn opaque by a change made after the render. Six picture measurements, such as black stretches, flicker and text contrast, say where they occur without blocking the video, and each found its planted case at the right time. Neither new problem came up on ten earlier agent edits held out from tuning. A separate test used 12 edits from three real recordings. The check flagged three clips, all with genuine transcript errors, and missed another error where both speech models heard “a lot my index” for “LlamaIndex.” The real-recording set used uncropped clips. [Defects, controls and missed cases](runs/CHECK.md)

## Speech recognition

On two English TED talks, the local 8-bit Whisper model had **3.4% and 5.3% word error rates**. On the 14-minute talk, quantization and reusing the encoder output reduced indexing time from 56 to 37 seconds and peak memory from 2.1 to 1.5 GB. A 55-minute talk indexed in 112 seconds on an M5. Accuracy measurements for other languages are limited to a synthetic Mandarin reading. [ASR methods, timings and precision sweep](runs/ASR.md)

## Finding shots by description

Sixty descriptions of shots in ten videos, written in English and in Chinese, compared framx's keyword match on Vision labels and on-screen text with the SigLIP 2 image-text model. Each description names one to five shots in its video. A second labeller, working blind on 20 of the descriptions, agreed with a Cohen's kappa of 0.90. Within a video, SigLIP 2 placed on average **86% of the described shots in its top five for English queries and 69% for Chinese**, against 15% and 7% for the keyword match. The English gap is 71 points (95% interval 61 to 80). Ranking the shots of all ten videos at once, SigLIP 2 placed 80% and 53%. The keyword match did best on text shown on screen, at 56% for English queries, where SigLIP 2 placed 94%. framx's `search` adds these shots when the optional `visual` extra is installed. It runs the model on MLX with 8-bit weights, whose vectors for the same frames match the publisher's (mean cosine 0.9998). With framx's own frame decoding, Recall@5 stays within one point of the figures above. Reading the pictures adds 3 to 22 seconds to indexing ten minutes of 1080p H.264, and about 40 seconds for ten minutes of 720p AV1. [Benchmark script](retrieval_bench.py)

## Review memory

The [0.8.1 decision replay](results/0.8.1/README.md) checks repeated saves, reversals, conflicting evidence and purpose boundaries against 0.8.0 without a model.

A simulated user reviewed 15 briefs in each of two task orders. Saved settings and rules requiring evidence from a second video cut total edit cost by 37% against no memory. A later three-order comparison measured a further 9% reduction with pinned references and revised prompts, concentrated in one order (*p* = 0.23). These runs measure the simulated user’s revision effort. [Evaluation script](simusers.py) | [Simulated preferences](preferences.json)

## Renderer experiments

Development measurements cover numbered image sequences, alpha blending, frame-range previews and the cost of revising the ending of a ten-minute edit. The engineering notes include input sizes, machine details, decoded-frame comparisons and timing tables. [Renderer experiments](../docs/renderer-notes.md) | [Sequence benchmark](sequence_bench.py) | [Preview benchmark](range_bench.py)

## Local review exercises

- [0.7 revision pilot](results/0.7.0/README.md) compares two FFmpeg baselines, four ablations and three Codex evidence conditions. [Method and replay](revision-study.md)

- [Three short edits](showcase/README.md) exercise a delayed move, revised product copy and a shorter screen-recorded action. Compare the decoded exports and check the mix against the first cut.

- [Two original Paris shots](paris/README.md) cover a text-only start, an 11.76-second showcase, a repeatable timing revision and five negative controls.
- Run `.venv/bin/python eval/review_demo.py RECORDING MUSIC EMPTY_DIRECTORY` with a distinctive moving recording of at least 58 seconds and music of at least 60 seconds. The test uses a scripted response. It changes a name, trims three seconds, plants a 250 ms music delay and checks the repair from the same unsaved draft. The last turn opens the committed clip and makes another revision. A fresh comparison reads exported files without a render record. The exercise expects unambiguous alignment and nonrepeating audio. Keep its outputs private.
