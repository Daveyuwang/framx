# When does visual self-review help?

**It helped most when the editor had a specific new direction.** In the original study, the blind judge preferred the revision for **9 of 12** new directions in both orders. The other three kept the original. A general one-pass reviewer also did well. There is no demonstrated advantage over that reviewer.

**The primary test found no clear improvement from rechecking the original brief.** The reviewer kept 11 of 12 first cuts. The judge split between a win and a tie on the remaining one. On a separate test of default titles, the judge preferred **4 of 6** revisions in both orders. These are short motion illustrations. The study does not establish better creative quality for video in general.

[Preview the edits](../../quality/README.md#watch-all-18-proposed-changes) | [Verify the exports](../../quality/README.md#vote-on-verified-exports) | [Protocol](../../quality/self_review/protocol.md) | [Original records](records.json) | [Recount](summary.json) | [Additional checks](additional.json)

## What the tests compared

Codex with GPT-6.3 Astra at xhigh assembled 12 six-second movies from 36 motion illustrations. Each used three shots, a title, a common stereo bed and one of three aspect ratios. The author saw the source images and the brief. It chose the order, segments, pacing, framing and title treatment. We kept every first cut. Half the briefs are in Chinese. The [first briefs and later directions](../../quality/self_review/cases.json) were fixed before authorship.

Each movie was reviewed twice, once against the brief and once against a new direction. Each review started from the same export. The second question reuses the films and cannot supply 12 more independent observations.

| Condition | What changes |
| --- | --- |
| Original | Deliver the first movie. No review calls. |
| Plain | One general critique by the same model. It sees the same rendered frames, available edits and output schema as Focused. It can keep the cut. |
| Focused | Change the instruction to require a specific visible problem and protect what already works. |
| Local checks | Reject changes that fail the picture, timing, mix or delivery checks. Apply this step to both reviewers. |
| Checked | Start with the exact Focused answer. If its render passes, ask a fresh session to compare the cuts in random order. Require a preference for the revision at a changed frame and no stated risk. |

A separate Claude Opus 5.5 judge at high effort saw the applicable goal and **24 decoded frames per movie**, sampled at 4 fps. It received no filenames, proposal, justification or audio. We showed each distinct pair twice, reversing the order. A win, loss or tie requires agreement. Conflicting decisions remain **split**. **Kept** means unchanged, including vetoes. It earns no creative credit. Both a clear reveal and identical-movie controls passed in both orders. These are model judgments. No human votes are included.

## Original ablation

### Same brief, 12 films

| Compared with original | Wins | Losses | Ties | Split | Kept | At least one adverse vote |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Plain | 2 | 1 | 2 | 4 | 3 | 3 |
| Plain with local checks | 2 | 1 | 2 | 3 | 4 | 3 |
| Focused | 0 | 0 | 0 | 2 | 10 | 0 |
| Focused with local checks | 0 | 0 | 0 | 1 | 11 | 0 |
| **Checked** | **0** | **0** | **0** | **1** | **11** | **0** |

The [primary criterion](../../quality/self_review/protocol.md) was unmet. There were no decisive Checked pairs for a sign test. The conservative instruction also missed real opportunities. Plain made a watch dial fill the last frame more strongly. It hurt a different ending by moving the title into a corner where it looked like a watermark.

### New direction, same 12 films

| Compared with original | Wins | Losses | Ties | Split | Kept |
| --- | ---: | ---: | ---: | ---: | ---: |
| Plain | 12 | 0 | 0 | 0 | 0 |
| Plain with local checks | 10 | 0 | 0 | 0 | 2 |
| Focused | 12 | 0 | 0 | 0 | 0 |
| Focused with local checks | 10 | 0 | 0 | 0 | 2 |
| **Checked** | **9** | **0** | **0** | **0** | **3** |

The new directions were actionable. For example, one asked the editor to save a film title until the final second. Another asked for a tiny satellite against a wide horizon. Both reviewers often picked the same move. Checked won all nine decisive comparisons with the original (two-sided exact sign test, p = 0.0039). This follow-up was exploratory. The nine wins measure response to a changed goal.

In the [direct comparison](../../quality/self_review/comparison.md) with Plain after local checks, **Checked won 1 and lost 1** on the original brief, with 2 ties, 4 splits and 4 byte-identical results. On the new direction it **won 2 and lost 1**, with 1 tie and 8 identical results. Identical files required no vote.

## What changed after the experiment

Two local checks mistook a moved title and a reordered shot for lost detail. A sparse comparison also missed the bird’s crouch in a reordered sequence. The revised checks measure the image around the lettering and match reordered frames on their original shot clocks. When the frames match, the second reviewer learns that both cuts contain the same action. The order stays blind.

We [replayed all 48 first answers](replay.json) and reproduced the same **35 candidate files** byte for byte. Four second looks had new evidence. We reused every other decision and all independent ballots. The updated logic recovered all three missed changes. It reached **12/12** on the new direction, as did Plain with the revised local checks. The original-brief result stayed at **0/12**. This replay uses known cases. It is a diagnostic, not a fresh replication.

### Two separate stress tests

| Test | Wins | Losses | Ties | Split | Kept |
| --- | ---: | ---: | ---: | ---: | ---: |
| [Portrait conversion](../../quality/self_review/transfer.md), Plain | 3 | 3 | 0 | 0 | 4 |
| Portrait, Plain with local checks | 0 | 1 | 0 | 0 | 9 |
| Portrait, Checked | 0 | 0 | 0 | 0 | 10 |
| [Default title](../../quality/self_review/titles.md), Focused with local checks | 4 | 0 | 0 | 2 | 0 |
| Default title, Checked | **4** | **0** | **0** | **1** | **1** |

**Portrait.** Ten additional source movies used automatic subject following. Focused kept every first cut, so there was no second call. Plain showed that changing the crop could help or hurt. Five technical vetoes excluded three wins and two losses. The only change that passed was a loss. Local checks alone cannot judge a composition. [Portrait records](portrait.json)

**Title.** Six clips used a default text overlay. The brief supplied the name without instructions on placement or timing. On the watch, the reviewer removed the title after 2.25 seconds so the hands and mechanism were visible at the finish. It declined a change to a candle scene that later drew opposite votes. The four decisive wins give p = 0.125. This small, exploratory test reuses footage. It measures improvements to template defaults. [Title records](titles.json)

## What it cost

These are measured CLI input plus output tokens per review. Input includes cache hits once. Reasoning is already included in output. Elapsed review time includes setup and candidate rendering. Plain and Focused share the same local checks. Focused is timed before the second call. Reported percentiles use nearest rank for p95.

| Run | Reviews | Calls | Median seconds | p95 seconds | Median tokens | Total tokens |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Original study, Plain | 24 | 24 | 13.15 | 28.87 | 8,227 | 199,447 |
| Original study, Focused | 24 | 24 | 9.41 | 26.74 | 8,184 | 197,465 |
| Original study, Checked | 24 | 35 | 13.62 | 32.13 | 8,316 | 283,673 |
| Portrait, Plain | 10 | 10 | 21.95 | 33.65 | 7,507 | 75,389 |
| Portrait, Checked | 10 | 10 | 8.00 | 10.59 | 7,144 | 71,556 |
| Default title, Focused | 6 | 6 | 13.98 | 19.69 | 7,426 | 44,648 |
| Default title, Checked | 6 | 12 | 20.51 | 31.69 | 14,442 | 87,163 |

The original Checked path used **42.2% more total tokens** than Plain. The median hides the second turn. With a new direction, Checked took a median **21.19 s and 16,020 tokens**, compared with **9.99 s and 8,119 tokens** for Plain. The later trials disabled unused Codex tools. They also used different media and requests, so the change in cost cannot be attributed to that optimization alone.

Original authorship took 12 calls and 107,463 tokens. Independent scoring, including calibration and direct comparisons, took 64 calls and 417,419 tokens. The four replay checks used 28,293 tokens. The two stress tests added 24 independent votes and 156,875 tokens. These evaluation costs are excluded from per-review totals.

## Delivery and the ordinary path

We [replayed the final implementation](delivery.json) on the recorded decisions for 40 review requests across the three tests. The 18 offered versions matched the evaluated candidate hashes. All **18/18** preserved frame times, decoded stereo and encoded audio payloads. The full local checks found no issues on either side. Of the 11 with frames outside the edit span, 3 matched exactly there and 8 had a minimum native-resolution SSIM of **0.990546 or better**. The other 7 spanned the entire film. A moved title spans both appearances. The check also looks for visible edits in the gap. Compression can still change pixels.

Starting from the original MP4 sources, we reconstructed **18/18 pairs** with the same file hashes. Starting from the drawings, 8 of 36 source MP4s differed on the same machine. The viewer keeps these reconstructions separate and disables voting on them.

Ordinary editing makes **zero review calls**. Against 0.9.0, the [isolation check](defaults.json) matched production inputs and search results on **422/422** requests. Default MCP schemas and instructions matched in three configurations. All 18 ordinary render cases matched across **2,304 decoded frames**, audio and check results, including the deliberately failing music control.

These results cannot rule out creative regressions on new material. The judge could miss brief events, audio cues or motion between frames. It belongs to a single model family. Watch the complete edit with sound before accepting it.
