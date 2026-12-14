# Can a first cut improve without another prompt?

**12 wins, 1 loss and 23 unchanged cuts in 36 films.** All 12 wins came from simple assemblies with a default title. Of 24 agent edits, one got worse and 23 stayed the same. No text-free film improved. The review saved time and tokens, but **missed the creative quality target**.

[Compare the designs](../../quality/original_brief/canyon.md) | [Recount or play the films](../../quality/original_brief/README.md) | [First study](initial.md)

## What changed

The local editor enlarged short titles, looked for open space and gave the image time without text. In c08, “Rush” moved clear of the kayak. In c13, the smaller title 《风雪》 was already legible. The larger type interrupted the whiteout that the brief asked to preserve. Both votes favored the original.

**What did the model add?** Local proposals alone produced the same 12 wins and two losses. The single model vote vetoed one premature cut, keeping the downward camera move to the base of the falls in c31. On the other 35 films, the two methods delivered identical files. This experiment supports the local title treatment on simple assemblies. It gives little evidence of an independent creative advantage from the model vote.

## What changed after the test

The reviewer now leaves an unboxed title with its own timing alone when the only change would be to enlarge it. On [offline replay](canyon/current.json) the new rule kept the original c13. The other 12 proposed files matched their earlier SHA-256 hashes, so the same votes still apply. This leaves **12 wins, no recorded losses and 24 unchanged films** on these cases, including all 24 authored originals.

This rule came from inspecting the loss. The replay reuses the old judgments. It cannot stand in for a fresh test, show a gain on agent edits or guarantee that other films will avoid regressions. All performance numbers below come from the frozen live run.

## Results on new footage

We fixed [36 requests](../../quality/original_brief/canyon.json) in English and Chinese before making the new cuts. Each film lasts six seconds. The [48 Grand Canyon sources](../../quality/original_brief/canyon-sources.json) come from the [National Park Service](https://www.nps.gov/grca/learn/photosmultimedia/b-roll_hd_index.htm). The [earlier Yellowstone study](initial.md) informed this implementation and is scored separately. The new author could choose title size, backing and fade as well as placement and timing. All 36 first edits rendered successfully.

Every row starts from the same 36 MP4s. The reviewer sees only the initial request and the relevant pictures or editing controls. Claude Opus 5.5 at high compared 24 decoded frames per export in both orders. A win or loss requires agreement. Two neutral votes give a tie. “Split” counts disagreements. “Same” means identical files. “Adverse” includes any film where even one vote favored the comparator. It overlaps losses and splits.

| Compared with the first cut | Wins | Losses | Ties | Split | Same | Adverse |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Single general critique | 10 | 4 | 7 | 4 | 11 | 7 |
| Released 0.9.1 review | 3 | 0 | 0 | 1 | 32 | 0 |
| Local proposal without a vote | 12 | 2 | 0 | 0 | 22 | 2 |
| **0.9.2 original brief** | **12** | **1** | **0** | **0** | **23** | **1** |

| Original brief directly against | Wins | Losses | Ties | Split | Same | Adverse |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Single general critique | 12 | 6 | 6 | 4 | 8 | 9 |
| Released 0.9.1 review | 11 | 1 | 0 | 1 | 23 | 2 |
| Local proposal without a vote | 1 | 0 | 0 | 0 | 35 | 0 |

The primary sign test on 13 decisive pairs gives a two-sided **p = .00342**. The [predefined rule](../../quality/original_brief/canyon.md) also required an authored win and no agreed losses. Both conditions failed. Other comparisons are descriptive. A general critique found six wins and two losses on authored edits, including four wins on text-free films. A cautious reviewer can miss valuable edits.

## Incremental review cost

All live reviewers used Codex GPT-6.3 Astra at xhigh. The runs used a cold decision cache, one at a time in shuffled order. Each timing includes local work, inference, rendering and verification. Tokens include input and output, with cached input counted once. The original file costs zero to keep without a review.

| Method | Calls | Median seconds | P95 seconds | Mean seconds | Mean tokens |
| --- | ---: | ---: | ---: | ---: | ---: |
| General critique | 36 | 17.810 | 33.925 | 20.272 | 7,531 |
| 0.9.1 review | 40 | 10.023 | 25.982 | 11.600 | 8,121 |
| Local proposal | 0 | 0.084 | 2.287 | 0.824 | 0 |
| **0.9.2 original brief** | **14** | **0.087** | **16.224** | **4.218** | **2,557** |

Mean review time fell **63.6%** and mean tokens fell **68.5%** against 0.9.1. The 87 ms median reflects 22 local skips. On the same 14 films that called the model, mean time fell from 15.701 to 10.726 seconds, median time from 11.337 to 10.416 seconds and mean tokens from 9,410 to 6,576. [Repeating those 14 requests](canyon/repeat.json) with a warm decision cache took a median 1.926 seconds and zero new calls. A replay still checks the files.

The study used 228 calls in all. They included 24 first cuts, 90 reviews, four calibration votes and two votes for each of 55 different file pairs. The judge picked the timed reveal and tied the duplicate in both orders. No answers, usage records or pairs were missing. There were no review timeouts.

## Delivery

All 144 decisions reproduced through the publication path. All 56 proposed exports across the four methods preserved frame timing, decoded sound and audio packets, with no new delivery findings. For the 13 original-brief suggestions, the minimum full-resolution SSIM outside the title regions was 0.990969. Their files were **58% larger at the median**, ranging from 30% to 94% larger. With review off, [422 searches, three tool lists and 18 delivery probes](canyon/defaults.json) matched 0.9.1.

This is a model preference test on sampled pictures of short nature clips. It cannot establish human preference, the quality of continuous movement, audio aesthetics or performance in other genres. Both orders come from one judge. Keep the original and watch the full candidate before deciding.

[Implementation tested](https://github.com/Daveyuwang/framx/tree/28c7107d7163dc1a89793d022b1e11696a553251) | [Raw records](canyon/records.json) | [Scores by group](canyon/scores.json) | [Delivery checks](canyon/delivery.json)
