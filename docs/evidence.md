# What framx adds

[Project home](../README.md) | [Run the evaluations](../eval/README.md) | [Try an edit](agent-workflow.md)

[Try the current workflow](../eval/README.md#check-the-chat-workflow) with a local product edit, a protected revision, two destination sizes and a Codex discovery check.

The [three-turn Codex study](../eval/codex_rounds/README.md) measures spontaneous use in ordinary requests with GPT-6.3. It includes an initial delivery, a revision and a new conversation in the same project. It reports every development round, the first attempts on new requests, repeated runs, decoded media checks and token use.

**The latest comparison found no advantage over Codex alone.** On [twelve new three-turn requests](../eval/results/0.9.3/agents/README.md), Codex alone delivered all 36 turns and framx 0.9.3 delivered 35. framx was slower on every request, by a median 30%. A blind reviewer working from frames and measurements preferred Codex alone in eight pairs and framx in one. framx kept 31 of its 50 movies as timelines that can be reopened, which the other setups do not do. Version 0.10 changed framing, captions and sound that the reviewer had marked down. It has not been compared yet.

The studies below are older. They describe their own releases, prompts and agents. They predate the current interface and did not measure spontaneous selection.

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

[review-study]: https://github.com/Daveyuwang/framx/blob/v0.9.1/eval/results/0.9.1/README.md
[visual-edits]: https://github.com/Daveyuwang/framx/blob/v0.9.0/eval/results/0.9.0/editing/README.md
[isolation]: https://github.com/Daveyuwang/framx/blob/v0.9.0/eval/results/0.9.0/isolation.md
[visual-prompts]: https://github.com/Daveyuwang/framx/blob/v0.9.0/eval/results/0.9.0/README.md
[visual-frames]: https://github.com/Daveyuwang/framx/blob/v0.9.0/eval/results/0.9.0/README.md#requirements-and-visible-defects
[agent-bench]: https://github.com/Daveyuwang/framx/blob/main/eval/README.md#editing-with-an-agent
[paris-bench]: https://github.com/Daveyuwang/framx/blob/main/eval/results/0.8.0/README.md
[review-bench]: https://github.com/Daveyuwang/framx/blob/main/eval/results/0.8.3/README.md
[benchmarks]: https://github.com/Daveyuwang/framx/blob/main/eval/README.md
