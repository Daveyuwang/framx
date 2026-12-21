# Can one visual vote improve an agent's first cut?

This pilot tests alternatives on [12 new requests](ridge.json). The 24 authored
Grand Canyon edits in [0.9.2](../../results/0.9.2/README.md) are development
material. After its title fix that version kept all 24. A one-pass critique
won six and lost two against the same originals. Use both baselines.

## First cuts

Use the middle eight seconds of [18 different Grand Canyon takes](ridge-sources.json)
from the [National Park Service](https://www.nps.gov/grca/learn/photosmultimedia/b-roll_hd_index.htm).
Select by description and source thumbnails before authorship. No source file
appears in the earlier studies. The location and types of shot recur.
Keep the [Canyon author, timeline and judge](canyon.md). Each six-second cut
uses one or two shots with a fixed stereo bed. Half of the requests ask for
a title. Six are in English and six in Chinese. Keep every first response.
Do not inspect the new cuts or answers until the review implementation is fixed.

## Comparison and decision

Compare each first cut with a single general critique, released 0.9.2
original-brief review and the new review. Also compare the new review directly
with each reviewer. Start all methods from identical files, shuffle the run
order and charge the full review time, including skips, previews and checks.
Use the same Codex model and effort. Reuse the answer for identical anonymous
preview requests on the same film, charging its cost to both methods. Each
review may use at most one model call. Keep the 30-second limit for the two
preview methods and the existing 90-second limit for the general critique.

Use the [original ballot](../self_review/ballots.py) on distinct files only.
Check a timed reveal and a duplicate in both orders before interpreting votes.
One independent model sees 24 decoded frames from each file in both orders.
Count agreement once per film. Report ties, splits, unchanged files and missing
results separately. Check every proposed export against the preview where
applicable, then replay delivery and verify timing, sound and new findings.

Advance to a larger study if the new reviewer wins at least twice against
0.9.2, including one text-free win, with no agreed loss against the original
or 0.9.2, no missing results and no new delivery failures. Require lower mean
tokens and elapsed time than the general critique. Report its direct wins and
losses too. A split containing an adverse vote rules out a clean safety claim.
This is a screening decision. Report the exact sign test and reserve any
claim of superiority for a larger independent test with viewer judgments.

Allow 20 development calls and 140 study calls including calibration,
authorship and scoring. Check the remaining budget before judging. Stop after
one hour of model time. No private recordings, file paths or audio go to the models.
