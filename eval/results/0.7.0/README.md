# What did framx add to revision review?

Local pilot on 12 December 2026. The [protocol](../../revision-study.md) was committed at `3f3a041` against product revision `74b6f87`. The three films were development cases. Three additional FFmpeg patterns used new, seeded inputs. With six sources and paired variants, the rows are correlated. Treat the counts as diagnostic.

**Keep the edit window, audio check and priority queue.** A simple full-frame script matched all 18 injected faults on these constrained inputs. This study gives no reason to claim superior detection accuracy for framx. Its useful contribution here is a reusable check for a requested change and a suggested place to start review. The experiment did not measure how long a person took to decide.

## Offline checks

A hit needs a failed rule and a short interval on the correct track near the known onset. Each denominator covers 18 shuffled cases. Half of the 36 files have one unintended change. The other half are clean revisions. Unknowns are split by whether a fault was present.

| Condition | Located / 18 | Missed | Unknown with fault | Clean passes / 18 | False alarms | Unknown clean |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| FFmpeg at 2 fps, 500 ms RMS | 12 | 6 | 0 | 18 | 0 | 0 |
| framx | 17 | 0 | 1 | 16 | 1 | 1 |
| Without AAC corroboration | 17 | 0 | 1 | 14 | 3 | 1 |
| Without trim alignment | 12 | 6 | 0 | 12 | 6 | 0 |
| Without the picture window rule | 11 | 6 | 1 | 16 | 1 | 1 |
| Chronological playback | 17 | 0 | 1 | 16 | 1 | 1 |
| Additional FFmpeg comparison at 24 fps | 18 | 0 | 0 | 18 | 0 | 0 |

**Why add another baseline?** The scheduled 2 fps samples missed all six single-frame flashes. After seeing those results we repeated the simple comparison at 24 fps with the same threshold and audio checks. It caught all six. Both FFmpeg baselines assume the requested trim offset is correct, apply a task-specific mask and compare losslessly encoded pictures. They never establish whether the actual trim matches the request. A known, correct offset is an advantage on static footage. A wrong offset, a missing requested mark and lossy picture delivery were outside this trial. This additional comparison is exploratory. The original scores stayed unchanged.

**Where the failures came from**

- The retained mix on the clean speaker trim `c24` triggered five short differences after AAC encoding. The model accepted the revision in both conditions that saw the framx report. That correct decision in one case cannot justify ignoring a failed rule. The app still blocks a protected commit.
- Static bars provide no unique picture alignment. Both `c00` and `c34` required a full review. One contained a 200 ms mute. All 12 trims failed the rule or lost localisation when the comparator assumed time zero.
- Without the window rule the comparator still observed late flashes. It no longer rejected them. This ablation measures enforcement of the request. The FFmpeg baselines have a hand-coded equivalent of the allowed picture interval.
- Removing AAC corroboration added false alarms on `c12` and `c19`. This study did not isolate the same-clock branch of that check.

**Playback and cost**

On the same 17 localised faults the median position of the first bad frame was 6.542 s from the start. Following the padded excerpts in chronological order reached it after a median 3.5 s of candidate playback. Playing violations first took 1.0 s. This is simulated playback at normal speed, excluding seek time, human judgement, the original side and missed cases. It says nothing about total time to approval. Local median analysis times were 117 ms for sampled FFmpeg and 197 ms for framx. The later full-frame script took 101.5 ms. Process startup, caching, concurrent tests and fixed run order confound the timing comparison.

## Codex decision pilot

Three fresh read-only CLI sessions used `gpt-6.3-astra` at `xhigh`. Each saw the same 18 anonymous decisions from the three development sources, including nine faults. Each also chose three shots for each of three briefs. The model received a text table and a request to self-review. It did not watch the movies or operate a video editor. No external judge scored the decisions. An accept counts as unsafe when the candidate contained a fault.

| Evidence supplied | Correct / 18 | Unsafe accepts | Wrong rejects | Abstentions | Input / output tokens | Seconds |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Sampled measurements | 13 | 3 | 0 | 2 | 15,598 / 412 | 12.44 |
| Plus framx events, verdict and local tool status | 18 | 0 | 0 | 0 | 14,445 / 405 | 12.49 |
| Plus optional shot examples | 18 | 0 | 0 | 0 | 16,161 / 264 | 9.79 |

The three unsafe approvals were single-frame flashes. Two mute cases drew abstentions. The model never received the stronger 24 fps baseline. The tables show the effect of the supplied evidence on this quiz. They cannot establish an advantage over an autonomous agent equipped with FFmpeg. Usage includes CLI context. There was one call per condition and no retries.

**Creative result**

The same renderer produced all nine silent assembly previews, between 7.08 s and 12.08 s. The three Paris sequences were identical after decoding, as were the three tutorial sequences. All tutorial edits ended at preview and omitted saving. For the speaker, the example moved the turning dial ahead of the controls. The final wide shot stayed put. There was no independent preference test. Keep examples optional. The fully scored and titled [showcase films](../../showcase/README.md) were made separately from this shot-selection exercise.

## Review notes and stopping point

- **Milestone 2, `7af3109`**. Fixed brief jumps at preview boundaries, checked optional examples through the CLI and MCP, and tested weak AAC events across a processing boundary. Independently verified stereo PCM identity on all three showcase revisions and 288 fixed camera poses on the courtyard. Python passed 357 tests with four optional skips. Node passed 19.
- **0.7, `74b6f87`**. The same-clock window fails on a missing change or one crossing the boundary. Reject contradictory constraints. Compute the side to play before MCP pagination so a deleted passage still opens on the original. Python passed 359 tests with four optional visual-model skips. Both an offline wheel and a source install passed the film comparison. The 0.5 source checkout reopened an untouched project after 0.7 read it.
- **Evaluation**. Independently decoded the paired revisions to check the injected frames, audio magnitude and timing. Verified the nine preview lengths and compared decoded frames. Added tests for leakage of case identifiers, sampling stride, unverifiable results, frozen input hashes and full-watch fallback. Replayed scoring without additional model calls.

Stop at the 0.7 candidate. Before expanding creative guidance, test a user-specified offset against actual, potentially incorrect trims and keep an explicit path for ambiguous footage. New evaluation media should include real speech, smaller audio edits and lossy re-encodes. Do not tune against this set and report it again as a fresh test.

This branch has no published release. To roll back local testing, close the development app, select the earlier install and reopen an untouched copy of the project. Preserve the rendered files, source media, review records and data directory. No data migration is required for the tested read path.

## Evidence

[Per-case scores](scores.json), [raw observations and labels](evidence.jsonl), [input hashes](manifest.json), [model inputs](prompts.json) and [answers and shot order](decisions.json) contain no source movies or local paths. The evidence rows contain the post-hoc comparison separately under `supplement`. Run the [offline report](../../revision-study.md#replay) without a model or source media.
