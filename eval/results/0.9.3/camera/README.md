# Does a different opening crop improve a pan or tilt?

**Keep camera review off by default.** On 12 new edits, the prototype matched
[v0.9.2](https://github.com/Daveyuwang/framx/tree/05e010ea9ef062697d43263be9e816ab81c850a2)
on 11 files and tied on the one changed film. The [pilot plan](../../../quality/original_brief/camera.md)
required two agreed wins to advance. The prototype added 2.64 seconds and
1,144 tokens per edit on average.

| Starting point | Wins | Losses | Ties | Split votes | Identical files | Missing |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 12 agent edits | 0 | 0 | 1 | 0 | 11 | 0 |
| Same 12 trims, full frame, exploratory | 2 | 0 | 2 | 1 | 7 | 0 |

Both rows compare camera review with 0.9.2, which kept every first cut.
Each win, loss or tie requires agreement in both viewing orders. The two
rows reuse footage and must be read separately. The judge saw sampled frames.
Viewer preference and the feel of continuous motion remain open questions.

## What changed in the agent edits

The prototype starts a pan or tilt farther back along its path and keeps
the destination fixed. In m07, a rightward pan from a dark ravine to bright
ridges, it moved the opening left and increased the initial zoom from 1.12×
to 1.24×. The judge called the two openings identical in both orders. We
checked the submitted images and confirmed that the openings differed and
the endings converged. We kept the tie. No pair gave a decisive preference,
so there is no sign test for this run.

A follow-up [motion measurement](movement.json) across all 144 frames found
that median pan speed rose from 1.98% to 3.65% of the frame width per second.
RMS shake fell from 0.046% to 0.033% of the frame width. These measurements
describe the change and carry no weight in the vote.

Of the other nine moving shots, six lacked room for a suitable crop. Two
already opened at or above the 1.30× limit. Four could not shift far enough
in the requested direction while preserving the ending. The motion check
rejected m01 for independent movement near the edges and m04 for diagonal
motion. The reviewer found no clear advantage in m02's waterfall tilt.
Both fixed-camera controls stayed unchanged.

## When the first cut uses the whole frame

After scoring the pilot, we repeated the comparison with the
[same trims](../../../quality/original_brief/neutral.md) and a centered
16:9 view without added zoom. This also changed the aspect ratio of eight
cuts. The two wins came from upward tilts. In m01 the opening showed the
creek before the waterfall appeared. In m03 the snowy ravine filled the
opening and delayed the first view of the sunlit rim. The authored m03
already opened at 1.30×. The three changed horizontal pans drew two ties
and one split between a tie and a win.

The two decisive comparisons give a two-sided exact sign test of p = 0.50.
Measured shake rose in all five changed films, although it stayed below
0.06% of the frame width. The m10 review timed out and kept the first cut.
This diagnostic cannot qualify the prototype for a larger trial.

**Next test.** Try the opening crop during first-cut selection on fresh
upward reveals. Compare it with the author's own crop and have viewers watch
both clips in motion. Check whether hiding the destination until the tilt
begins helps without making the movement look less steady.

## Cost and delivery

| Run | 0.9.2 mean | Prototype mean | Prototype p95 | Review calls | Prototype review tokens |
| --- | ---: | ---: | ---: | ---: | ---: |
| Agent edits | 0.07 s | 2.71 s | 16.12 s | 2 | 13,726 |
| Full frame | 0.12 s | 14.32 s | 30.43 s | 9 | 55,136 plus one unknown |

Times include skips, declined suggestions and timeouts. Version 0.9.2 used
zero model calls for review. The full-frame run added 14.20 seconds per cut.
Even the known tokens averaged 4,595 per cut. Both exceed the pilot limits
of eight extra seconds and 4,000 extra tokens. Across both runs we used 44
model calls, including authorship, calibration, judging and one development
call. The [tower development export](tower.json) matched the earlier
[r05 winner](../README.md) byte for byte and stayed out of the counts above.

All six changed exports kept the exact final crop coordinates, timing,
decoded audio and audio packets. Mean absolute RGB differences on the final
frame ranged from 1.78 to 3.27 levels out of 255, below the limit of four.
Delivery checks found no new issues. Both controls stayed unchanged in both runs.

## Reproduce the comparison

The [12 briefs](../../../quality/original_brief/camera.json) cover four
vertical moves, six horizontal moves and two fixed shots. Each uses a
different [National Park Service take](../../../quality/original_brief/camera-sources.json)
for six seconds at 24 fps. We fixed the sample before authorship and froze
the reviewer before inspecting the edits. Codex used `gpt-6.3-astra` at
`xhigh` for authorship and review. Each reviewer started from the same MP4
and had up to one 30-second vote. Claude Opus 5.5 at high effort passed the
duplicate and timed-reveal controls in both orders for each run. It compared
24 frames per film in each order with the version labels hidden.

The prototype uses `FRAMX_REVIEW_ALTERNATIVES=camera`. The earlier experiment
with broader alternatives was off. The [reproduction guide](../../../quality/original_brief/README.md)
explains offline scoring, playback and new runs. Use a fresh directory per run.

| Run | Decisions and votes | Export checks | Recount | Motion |
| --- | --- | --- | --- | --- |
| Agent edits | [Records](records.json) | [Delivery](delivery.json) | [Scores](scores.json) | [Measurements](movement.json) |
| Full frame | [Records](neutral/records.json) | [Delivery](neutral/delivery.json) | [Scores](neutral/scores.json) | [Measurements](neutral/movement.json) |
