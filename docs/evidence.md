# What has been measured

[Project home](../README.md) | [Run the evaluations](../eval/README.md) | [Edit in chat](agent-workflow.md)

**framx has not been shown to beat Codex alone.** What it adds is an edit you can open again.

## The latest comparison

[Twelve new requests of three turns each](../eval/results/0.9.3/agents/README.md), run in Codex with framx 0.9.3 and without it. The pass conditions were committed before the first run, and framx did not meet them.

| | Codex alone | With framx 0.9.3 |
| --- | ---: | ---: |
| Turns that delivered | 36 of 36 | 35 of 36 |
| Median conversation | 135 s | 173 s, slower on all twelve |
| Pairs that a blind model reviewer preferred, of 12 | 8 | 1 |
| Movies that open again as a timeline | 0 of 45 | 31 of 50 |

The reviewer was a model. It worked from frames and measurements, without sound, and did not decide the other three pairs.

**Since then.** Versions 0.10 and 0.11 changed the framing, captions and sound that the reviewer had marked down. Six of the same requests then ran once more, with a 0.11.0 candidate only. The median conversation took 143 seconds. In the earlier runs it was 163 with 0.9.3 and 126 for Codex alone. The target set beforehand was 138, so this missed it. We had also seen these requests before, so the rerun guides our work and proves nothing. [Details](https://github.com/Daveyuwang/framx/pull/13)

## Older results

These describe their own versions, prompts and agents. None of them measured whether an agent picks framx by itself.

| Question | Result |
| --- | --- |
| Does framx save time in Claude Code? | With 0.4.0 and Sonnet 5.5, yes. The median edit took 10.2 minutes against 16.9, and the total input tokens halved. framx was faster and used fewer in 15 of 18 pairs. Blind reviewers preferred framx in 4 pairs, Claude Code alone in 2, and could not decide on 12. [Benchmark][agent-bench], [exports][visual-edits] |
| Does copying unchanged streams help? | With 0.8.0 it cut the median time of three revisions from 12.2 to 8.9 seconds, with identical picture and sound in 9 of 9 pairs. [Paris test][paris-bench] With 0.11.0 a change of sound takes 0.23 seconds, and a full render of the same film 2.4. [Rerun](renderer-notes.md#saves-that-encode-only-the-change) |
| Do the local checks find a broken revision? | With 0.8.3 they found 6 of 6 planted faults in 12 synthetic revisions. Codex with FFmpeg also scored 12 of 12. [Check test][review-bench] |
| Does a second look improve a title? | With 0.9.2 a blind judge preferred all 12 revised default titles. Of 24 cuts made by an agent, 23 stayed the same and 1 got worse. [36 films](https://github.com/Daveyuwang/framx/blob/05e010ea9ef062697d43263be9e816ab81c850a2/eval/results/0.9.2/README.md) |
| Do shot suggestions make better films? | Not with 0.9.0. They won 2 pairs, lost 3 and left 6 undecided, so they stay optional. [Suggestions][visual-prompts] |

[Reproduce the results](../eval/README.md) or read the [three-turn study in Codex](../eval/codex_rounds/README.md) with every development round.

[visual-edits]: https://github.com/Daveyuwang/framx/blob/a030b648b00f3c2ce0a3f1638989e7e9a901e39e/eval/results/0.9.0/editing/README.md
[visual-prompts]: https://github.com/Daveyuwang/framx/blob/a030b648b00f3c2ce0a3f1638989e7e9a901e39e/eval/results/0.9.0/README.md
[agent-bench]: https://github.com/Daveyuwang/framx/blob/main/eval/README.md#editing-with-an-agent
[paris-bench]: https://github.com/Daveyuwang/framx/blob/main/eval/results/0.8.0/README.md
[review-bench]: https://github.com/Daveyuwang/framx/blob/main/eval/results/0.8.3/README.md
