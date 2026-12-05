# Benchmarks

[Project home](../README.md) · [Architecture](../docs/ARCHITECTURE.md)

## Editing with an agent

Claude Code (Sonnet 5.5) edited the same eight briefs with framx and with FFmpeg and Whisper. The briefs included a keynote, a panel, a Mandarin reading and a sports montage. Later rounds reran the framx arm against the same baseline clips. [Method and per-brief results](runs/AGENTS.md)

| Measure | Result |
| --- | --- |
| Time and tokens | In round one, framx finished faster on 7 of 8 briefs. The 55-minute keynote took 10 minutes versus 26. Reported input tokens totaled 42% fewer with framx. One baseline run timed out without reporting tokens. |
| Visual preference | Blind reviewers preferred the baseline clips in 13 of 16 picks in round one and 12 of 16 in round two. With revised caption styling, framx won 9 of 16 in each of the next two rounds. |
| Final checks | All 8 framx runs in round four handed over a READY clip. Checking the files without their render records still found issues in 2 of 8. |

**Agent setup.** In one run with a fresh home directory, DeepSeek Harness installed framx from its setup instructions and delivered a checked 20-second vertical clip in about six minutes. It used the CLI while the MCP tools loaded. [Setup run](runs/AGENTS.md#set-up-by-another-agent)

**Generated material.** Three briefs called for pictures the recording could not supply. Blind reviewers picked the generation-enabled clips in 12 of 12 reviews, with order reversed. The agent used the generator in two briefs and drew cards in the third. Generation cost about 21 yuan, with one run per brief and configuration. [Generation comparison](runs/AGENTS.md#with-a-generator-for-pictures-and-shots)

## Caption and video checks

The check caught **36 of 36 planted defects** and passed all 23 clean test clips. The thresholds were tuned on these cases. Two new picture checks make a video NOT READY only on evidence from framx's render record: frames missing, or an overlay's transparent part drawn opaque by a change made after the render. Six picture measurements, such as black stretches, flicker and text contrast, say where they occur without blocking the video, and each found its planted case at the right time. Neither new problem came up on ten earlier agent edits held out from tuning. A separate test used 12 edits from three real recordings. The check flagged three clips, all with genuine transcript errors, and missed another error where both speech models heard “a lot my index” for “LlamaIndex.” The real-recording set used uncropped clips. [Defects, controls and missed cases](runs/CHECK.md)

## Speech recognition

On two English TED talks, the local 8-bit Whisper model had **3.4% and 5.3% word error rates**. On the 14-minute talk, quantization and reusing the encoder output reduced indexing time from 56 to 37 seconds and peak memory from 2.1 to 1.5 GB. A 55-minute talk indexed in 112 seconds on an M5. Accuracy measurements for other languages are limited to a synthetic Mandarin reading. [ASR methods, timings and precision sweep](runs/ASR.md)

## Finding shots by description

Sixty descriptions of shots in ten videos, written in English and in Chinese, compared framx's keyword match on Vision labels and on-screen text with the SigLIP 2 image-text model. Each description names one to five shots in its video. A second labeller, working blind on 20 of the descriptions, agreed with a Cohen's kappa of 0.90. Within a video, SigLIP 2 placed on average **86% of the described shots in its top five for English queries and 69% for Chinese**, against 15% and 7% for the keyword match. The English gap is 71 points (95% interval 61 to 80). Ranking the shots of all ten videos at once, SigLIP 2 placed 80% and 53%. The keyword match did best on text shown on screen, at 56% for English queries, where SigLIP 2 placed 94%. framx's `search` adds these shots when the optional `visual` extra is installed. It runs the model on MLX with 8-bit weights, whose vectors for the same frames match the publisher's (mean cosine 0.9998). With framx's own frame decoding, Recall@5 stays within one point of the figures above. Reading the pictures adds 3 to 22 seconds to indexing ten minutes of 1080p H.264, and about 40 seconds for ten minutes of 720p AV1. [Benchmark script](retrieval_bench.py)

## Review memory

A simulated user reviewed 15 briefs in each of two task orders. Saved settings and rules requiring evidence from a second video cut total edit cost by 37% against no memory. A later three-order comparison measured a further 9% reduction with pinned references and revised prompts, concentrated in one order (*p* = 0.23). These runs measure the simulated user’s revision effort. [Evaluation script](simusers.py) · [Simulated preferences](preferences.json)

## Renderer experiments

Development measurements cover numbered image sequences, alpha blending, frame-range previews and the cost of revising the ending of a ten-minute edit. The engineering notes include input sizes, machine details, decoded-frame comparisons and timing tables. [Renderer experiments](../docs/renderer-notes.md) · [Sequence benchmark](sequence_bench.py) · [Preview benchmark](range_bench.py)
