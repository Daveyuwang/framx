# Did the faster edits also look better?

**The reviewers preferred framx in 4 pairs and Claude Code alone in 2. They could not settle the other 12.** The cost savings in the [0.4.0 editing benchmark](../../../runs/EDITING.md#framx-040-against-030-and-the-bare-agent) hold. The new review of those exports found real losses as well as wins. It does not establish better creative quality overall.

This retrospective review covers **36 archived movies** made by Claude Code with Sonnet 5.5. None used Video Prompts. The [new-shot experiment](../README.md) tests that feature separately.

## What the reviewers could see

We paired movies by brief and repeat, keeping all 18 pairs outside development. In fresh sessions, GPT-6.3 Astra and Claude Opus 5.5 each saw the request, 32 evenly spaced frames per movie and, for spoken clips, approximate timestamps and words from a local transcription of the soundtrack. They received no tool histories, package labels, cost figures or earlier findings. They saw both orders separately. Each had to cite a visible time in both clips.

Both reviewers passed **8/8 control presentations** each. They tied duplicate edits and detected obscured content and a held image in both orders. All 88 responses were usable. This tests whether reviewers can identify these defects. It cannot establish how well their taste matches a viewer's. They could not hear the audio or judge precise beat sync. There were **0 human ballots** at reporting time.

| Unit | Preferred framx | Preferred Claude Code alone | Tie | Unresolved |
| --- | ---: | ---: | ---: | ---: |
| Astra, both orders | 5 | 6 | 0 | 7 |
| Opus, both orders | 8 | 5 | 0 | 5 |
| Both reviewers, both orders | **4** | **2** | 0 | **12** |
| Faster with fewer input tokens, both reviewers | 4 | 1 | 0 | 10 |
| Distinct briefs, both reviewers | 2 | 1 | 0 | 5 |

Astra changed its decision on 7 pairs and Opus on 5. All 12 unresolved pairs had a reversal. Different order and a fresh model session both varied. At least one vote went against framx on 14 of 18 pairs. The 72 individual picks split 38 to 34. Counting them as independent tests would overstate the evidence.

The five repeated tasks each need two matching pair outcomes out of three. The three other tasks count once. Only 3 of 8 briefs had a clear direction. The two-sided exact sign test gives **p = 1.00**, with an exact 95% interval of **9.4% to 99.2%** for the framx share among decisive briefs. The 15 faster, lower-input pairs are a descriptive subset selected by cost.

## Every comparison

Each letter is a separate presentation. W favours framx, L favours the bare agent. A pair needs four matching votes.

| Brief | Repeat | Astra | Opus | Result |
| --- | ---: | --- | --- | --- |
| Savings explainer | 1 | WL | LL | Unresolved |
| Savings explainer | 2 | WL | WW | Unresolved |
| Savings explainer | 3 | WL | WW | Unresolved |
| Drawing story | 1 | LW | WW | Unresolved |
| Drawing story | 2 | LL | LW | Unresolved |
| Drawing story | 3 | LL | LW | Unresolved |
| Mandarin vertical | 1 | WW | WW | framx |
| Montage with a song | 1 | WW | WW | framx |
| Montage with a song | 2 | LW | LL | Unresolved |
| Montage with a song | 3 | WW | WL | Unresolved |
| Product demo | 1 | LL | LL | Bare |
| Product demo | 2 | WW | WW | framx |
| Product demo | 3 | LL | LL | Bare |
| Product teaser | 1 | LW | LL | Unresolved |
| Sports montage | 1 | WW | WW | framx |
| TED talk | 1 | WL | WW | Unresolved |
| TED talk | 2 | LL | LW | Unresolved |
| TED talk | 3 | LL | WL | Unresolved |

Both reviewers flagged colliding captions at 40.50 s in the third bare TED clip. Astra also flagged the second framx drawing reveal at 16.10 s. The local transcript places the last line at about 16.30 s. The small offset and approximate speech timing make that second flag uncertain. These observations do not override the recorded votes.

## What changed when we repaired the two losses?

We revisited both losing product demos after the first review. We used framx to reframe the original screen recording and give the existing narration cue its own space, then spliced each replacement into a separate lossless master. The original files remain unchanged.

| Demo | Problem in the delivered edit | Changed window | Changed frames | Against its own original | Against the bare edit |
| --- | --- | --- | ---: | --- | --- |
| 1 | At 8.80 s two layers of captions compete with the Remove button. | 7.00 to 10.60 s | 108/900 | **4/4** preferred repair | **4/4** preferred bare |
| 3 | At 26.93 s the final playback cuts off the speaker's face. | 26.40 to 28.80 s | 72/900 | **4/4** preferred repair | 3 bare, 1 repair. Unresolved |

The **1,620 frames outside the two windows** matched exactly. Both original audio packet streams and decoded samples matched their repaired versions. Both repairs passed the local delivery checks. The first still needed to show the finished result before the closing card. In the third, the narration and the visible task could line up better.

These are two hand-selected repairs informed by reviewer feedback. The same reviewer models assessed them in fresh sessions. This is a demonstration of a review and repair workflow. It neither changes the original score nor estimates the effect of automatic suggestions. The screen-demo guidance in 0.9.0 now asks the agent to inspect the click, the visible result, narration and competing text.

## Inspect the records

Run `python -m eval.quality.editorial` and `python -m eval.quality.repairs` offline. The [review protocol](../../../quality/archive.md), [individual votes and media fingerprints](trial.json), [counts](summary.json) and [repair records](repairs.json) are available here. The source videos, sampled images and speech remain local. See [replay instructions](../../../quality/README.md) and the [repair method](../../../quality/repairs.md).
