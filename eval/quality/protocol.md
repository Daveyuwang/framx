# Video Prompts visual preference pilot

Does adding a matched reference and a timed shot suggestion improve a finished short film? The unit is one [brief](briefs.json). The primary comparison is the full suggestion versus the optional examples in framx [0.8.3](https://github.com/Daveyuwang/framx/blob/a171e74580aacfa0e3542e5d4cda1f1fbcd225d7/src/framx/creative.py). Use all twelve briefs once. Do not fit the matcher on these briefs, discard unfavourable outputs or rerender for aesthetic reasons.

## Production

Make an original, silent, six-second motion illustration for each brief at 960 × 540, 24 fps. All arms use the same author, medium, delivery requirements, one attempt and 300 s per attempt. Use isolated GPT-6.3 Astra sessions in Codex with high reasoning effort, no tools, no prior turns and no outside assets. Randomize the generation order with seed 903. Output a self-contained animated SVG. Apply the same restricted decoder and video encoder to all arms. Retain the original model outputs, input hashes, token counts and elapsed time. Retry only infrastructure failures before a completed answer. Report unusable answers and timeouts.

| Arm | Optional input after the common brief |
| --- | --- |
| Base | Matching example from 0.8.3, if any |
| Timing | Base plus a generic, duration-aware treatment without lookup |
| Match | A ranked example with its shot decision and visual check, falling back to Base |
| Full | Match plus the treatment adapted to the chosen example and brief |

Hold all other instructions fixed. Strip tool-discovery messages and source addresses in every arm. There is no internet access in the task. Where Base has no example, it measures a strong author working unaided. The Timing and Match arms test what each part adds on its own. Full against Timing and Full against Match are secondary comparisons.

## Judging the exports

Check each decoded file for dimensions, duration, frame count, motion and unintended audio. Build anonymous, equally spaced four-frame-per-second sequences from the MP4s. Give judges only the brief, delivery context and sampled pictures. Randomize the four positions per brief and reverse the order in a fresh session. Ask Claude Code and a separate Codex session for tied ranks, brief violations and time-specific evidence. Assess clarity and compliance, staging, visual continuity, pacing and emotional payoff. Do not credit polish that contradicts a hard constraint. Do not infer smooth playback between samples.

Interleave at least two calibration sets per judge with an exact duplicate, a heavily obscured copy and a blank copy. Require the duplicate to tie and both intact copies to outrank both faults in **both** orders on every control. Report a judge that fails calibration separately and omit its votes from the primary count. If no judge qualifies, report no reliable preference. Include an anonymous full-speed human ballot with ties. Human and model votes stay separate.

For each contrast count a win, tie or loss only when both orders and all qualified judges agree on the direction, including a tie. Count other cases as unresolved. A missing or invalid Full export is a loss against a valid control and vice versa. Report failures on both sides separately. Report all denominators, individual judge results, order sensitivity and the two-sided exact sign test on decisive briefs. Use 95% exact binomial intervals. Treat any new delivery failure, hard violation or confirmed loss as evidence against a lossless rollout. Claim a directional advantage only if the primary test favours Full at p < 0.05, with no added delivery failures and a majority of all briefs won. A null or inconclusive result cannot establish equivalence.

This pilot measures visual preference for short, synthetic motion design. It cannot establish general superiority for live footage, audio, long edits, any particular video generator or human taste. The [earlier editing benchmark](../README.md) measures a separate question about editing cost.
