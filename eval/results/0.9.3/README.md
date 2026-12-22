# Can more visual choices improve an agent's first cut?

**Keep the extra choices off by default.** All 11 completed first cuts produced the same final files under the pilot and 0.9.2. Five extra model calls raised mean review time from 1.03 to 7.47 seconds. The twelfth brief, r10, had no first cut.

[Study design](../../quality/original_brief/ridge.md) | [Raw records](records.json) | [Scores by case](scores.json) | [Delivery checks](delivery.json) | [Reproduction guide](../../quality/original_brief/README.md)

## Blind comparisons

Each row counts all 12 planned films. A win, loss or tie requires agreement in both viewing orders. A split covers any disagreement. Identical files count separately, including an unchanged original.

| Comparison | Wins | Losses | Ties | Splits | Identical | Missing |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Pilot vs 0.9.2 | 0 | 0 | 0 | 0 | 11 | 1 |
| Pilot vs first cut | 0 | 0 | 1 | 0 | 10 | 1 |
| 0.9.2 vs first cut | 0 | 0 | 1 | 0 | 10 | 1 |
| One-pass critique vs first cut | 1 | 3 | 0 | 3 | 4 | 1 |
| Pilot vs one-pass critique | 3 | 1 | 0 | 3 | 4 | 1 |

The three wins against the one-pass critique all came from keeping the original. The critique made the rafting crew too small in r02, lost the drop beside the mule trail in r03 and let a third person into a sunset shot in r04. Four other suggestions failed export checks. Only the one-pass critique scored a win on a film without text.

**The next experiment should test where the camera move begins.** In r05 the winning critique started lower. The windows sit near the top edge and more of the pine fills the opening frame. The judge preferred the longer climb to the top. The pilot only offered to remove the zoom and its vote timed out. Test a lower starting view that keeps the same ending on new climbs and reveals. Keep r05 for development.

The pilot missed the target of two wins over 0.9.2, including one without text. There were no decisive pairs for a sign test against 0.9.2 or the original. Both comparisons involving the one-pass critique had four decisive cases and a two-sided exact sign test of p = 0.625. These data do not establish superiority.

## Why the extra calls changed nothing

The pilot left the original search in place. If that search returned no edit, it could offer a title trim, an earlier cut, or a change in framing. It could show up to two alternatives alongside the original in the same anonymous visual vote. A failed check or an unfavorable vote ended the review.

| New comparison | What the reviewer saw | Result |
| --- | --- | --- |
| r03, mule trail | A shorter title | The longer title still left the trail visible. |
| r04, sunset | Remove the zoom | The tighter shot kept a third person out of frame. |
| r05, tower | Remove the zoom | The review reached its 30-second limit. |
| r07, dusk | Cut to sunset earlier | Both edits gave the ending enough time. |
| r08, river | A shorter title | Both held the title long enough and kept the boat visible. |

The one change that both preview methods offered was r12. Each cut to the turbulence at frame 88, about 3.67 seconds into the film. The one-pass critique chose frame 84. The exported files determine which pairs get judged. Identical files need no vote.

## Cost per completed first cut

| Reviewer | Calls charged | Mean seconds | Median seconds | p95 seconds | Mean tokens |
| --- | ---: | ---: | ---: | ---: | ---: |
| 0.9.2 | 1 | 1.03 | 0.07 | 10.31 | 610 |
| Pilot | 6 | 7.47 | 7.41 | 30.34 | 3,056 recorded |
| One-pass critique | 11 | 34.41 | 28.02 | 67.61 | 7,938 |

Each mean includes all 11 available first cuts, including local skips. Times include previewing and checking the result. The identical r12 preview request used one answer charged to both reviewers. The pilot reported 33,612 tokens plus unknown usage on r05. Its token advantage over the one-pass critique is unverified. The model time limits exclude local work.

## How to read the evidence

The [design](../../quality/original_brief/ridge.md) fixed [12 briefs](../../quality/original_brief/ridge.json) and [18 new takes](../../quality/original_brief/ridge-sources.json) from [Grand Canyon National Park](https://www.nps.gov/grca/learn/photosmultimedia/b-roll_hd_index.htm). Six briefs were in English and six in Chinese. All requested six-second films. Earlier studies used the same location and some similar subjects. The requested author and reviewer were Codex with GPT-6.3 Astra at xhigh. One Claude Opus 5.5 judge at high effort saw 24 frames per file in both orders. It chose the timed reveal and tied the duplicate in both orders before scoring.

The r10 author timed out twice at 90 seconds. The second attempt used the same input. Neither produced an answer. Both attempts count toward cost. The harness now records the first timeout and moves on. The r05 review timeout kept the first cut in comparisons and appears separately in the review counts.

The [development run](development.json) used six selected edits from the [previous study](../0.9.2/README.md). Both orders favored showing the full river for scale in c26 and cutting earlier to a breaking wave in c30. Trimming the title in c13 and shifting an existing crop in a second attempt on c20 each drew a win and a tie. Those 15 development calls informed the design. Their outcomes stay separate from this pilot.

This test measures one model's preferences on sampled frames. It cannot establish viewer preference or assess motion and sound continuously. [Watch the edits and verify the numbers offline](../../quality/original_brief/README.md).

## Delivery and reproduction

The study used 52 calls, including 13 attempts at first cuts, 17 unique reviews, four controls and 18 judgments on nine distinct pairs. The [delivery replay](delivery.json) verified all 33 review decisions across the 11 available films. Nine proposals across the three methods preserved frame timing, decoded audio and audio packets, with no new delivery findings. Two of the nine proposals were the same r12 export.

After scoring, the extra search became opt-in. The archived input hashes identify the implementation tested before that switch. The study runner enables it for the pilot and disables it for earlier reviewers. All 33 decisions and proposed exports reproduced after this change. With the switch unset, the initial choices matched 0.9.2 on 95 first cuts across the four sets.

The [ordinary editing check](defaults.json) compares 0.9.2 with the same Git tree updated only in the two reviewer modules. All 422 inputs and matches, three tool lists and 18 movie probes matched.

To try the extra search on a local framx render, use the original brief and a fresh output path. The selected agent receives the brief and sampled frames. The command can use your agent quota. Check the whole movie before accepting a suggestion.

```bash
FRAMX_REVIEW_ALTERNATIVES=1 framx self-review clip.mp4 --agent codex \
  --brief "Follow the shape of a wave and finish with a crash." --out option.mp4 --json
```
