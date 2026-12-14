# Yellowstone first pass

The first implementation cut mean review time by **52%** and mean token use by **60%** against 0.9.1. It failed the creative test. Compared with the first cut, both votes preferred the new cut twice and the original once. All six changes were on simple assemblies. The reviewer kept every agent edit.

[Protocol](../../quality/original_brief/protocol.md) | [Implementation](https://github.com/Daveyuwang/framx/tree/b894dbac227d09112419a1263486fea31f92edae) | [Recount and playback](../../quality/original_brief/README.md)

## What the judge preferred

Every row includes all 36 requests. Codex GPT-6.3 Astra at xhigh made the 24 agent edits and reviewed the cuts. Claude Opus 5.5 at high judged 24 frames from each export in both orders with the original brief. It passed both calibration pairs. Two matching votes determine a win, loss or tie. Split includes a tie in one order and a preference in the other. Adverse counts films with at least one vote for the comparator, including losses. The two orders of a pair count as one observation.

| Comparison | Wins | Losses | Ties | Split | Same file | Adverse | Sign test p |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Plain critique vs original | 11 | 1 | 7 | 5 | 12 | 3 | .0063 |
| Checked 0.9.1 vs original | 5 | 0 | 0 | 0 | 31 | 0 | .0625 |
| First local choice vs original | 2 | 1 | 1 | 4 | 28 | 3 | 1 |
| Generic preview vs original | 1 | 0 | 0 | 3 | 32 | 1 | 1 |
| **Brief vs original** | **2** | **1** | **0** | **3** | **30** | **2** | **1** |
| Brief vs plain critique | 2 | 10 | 7 | 6 | 11 | 14 | .0386 |
| Brief vs checked 0.9.1 | 1 | 5 | 0 | 2 | 28 | 6 | .2188 |
| Brief vs first local choice | 0 | 1 | 1 | 2 | 32 | 2 | 1 |
| Brief vs generic preview | 1 | 1 | 0 | 0 | 34 | 1 | 1 |

Only Brief vs original was the primary test. The sign test excludes equal files, split votes and ties. No pairs were missing. The other contrasts are descriptive. Plain critique found five wins on agent edits including two without text, but it also introduced a loss on an agent edit.

Shortening the title let viewers see the bison in t04. Delaying it let the geyser build in t08. Cutting the small title in 《暖流》 to two seconds hurt its readability in t09. Votes split on t01, t03 and t10. Of the remaining cases, 19 had no local candidate, five were declined and six failed a guard. Restricting the edit to the first available type of change missed opportunities on films with existing camera moves.

## Incremental review cost

| Method | Calls | Median seconds | P95 seconds | Mean seconds | Mean tokens | Median seconds when called | Mean tokens when called |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Plain critique | 36 | 18.184 | 32.782 | 18.965 | 7,527 | 18.184 | 7,527 |
| Checked 0.9.1 | 41 | 8.952 | 34.940 | 12.386 | 8,347 | 8.952 | 8,347 |
| Local | 0 | 0.429 | 1.972 | 0.827 | 0 | n/a | n/a |
| Generic | 17 | 0.435 | 21.854 | 6.368 | 3,395 | 13.086 | 7,190 |
| Brief | 17 | 0.430 | 19.644 | 5.894 | 3,325 | 11.008 | 7,042 |

Skipping the model on 19 films explains much of the saving. On the same 17 active films, Checked had a 10.581 s median versus 11.008 s for Brief. A [repeat of those 17 requests](repeat.json) after restoring the decision cache used zero calls and had a 1.428 s median. The cold numbers include the whole review, with identical calls charged to both arms. Reuse saved ten actual calls. This run used 227 model calls including 24 first cuts, four calibration votes and 98 judgments on 49 unique pairs. The [development set](dev/README.md) and archived movies are separate.

## Delivery and scope

All 47 offered exports across methods reproduced on replay. They kept frame timing, the decoded mix and audio packets. No new delivery findings appeared. This check cannot establish that a change is aesthetically safe. A separate check of the exact 12 first cuts from 0.9.1, without follow-up direction, yielded 11 unchanged files and one tie. It used three review calls and two votes. [Archived cases](archive.json) and [totals](archive-scores.json) preserve that check.

Technical parity with review off covered [422 lookups, three tool lists and 18 delivery cases](defaults.json). Model preferences on sampled frames cannot establish human preference, motion or audio quality. The source videos are [National Park Service footage of Yellowstone](https://www.nps.gov/yell/learn/photosmultimedia/videolibrary.htm).

[Raw records](records.json) | [Scores and subgroups](scores.json) | [Delivery replay](delivery.json)
