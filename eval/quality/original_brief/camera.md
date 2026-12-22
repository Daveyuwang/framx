# Can an opening crop make a camera move read more clearly?

Compare original-brief review with tagged v0.9.2 on [12 new briefs](camera.json).
Use [12 different Grand Canyon takes](camera-sources.json) from the
[National Park Service](https://www.nps.gov/grca/learn/photosmultimedia/b-roll_hd_index.htm).
Select the footage using thumbnails and the direction of source motion before
authorship. The first four shots move vertically, the next six horizontally.
The last two are fixed-camera controls. All are single shots without titles.
The [earlier tower example](../../results/0.9.3/README.md) is development only.

Use the [same author and judge](ridge.md). Lock the first response, including
timeouts, for each six-second film. Keep authors' answers and cuts unseen until
the camera code is frozen. Run both methods in shuffled order, starting from
the same MP4. Give each at most one 30-second model vote. Share and charge
identical requests as in the earlier pilot. Disable the broader alternatives
in both methods. Count skips, timeouts, refusals and blocks in elapsed time.
Limit the work to 100 calls including authors, development and calibration,
and one hour of model time.

Judge each distinct pair in both orders against the original brief using
24 decoded frames per film. Require both calibration controls in both orders.
Compare each method with the first cut and compare the methods directly.
Record agreement once per film. Separate splits, ties, identical files and
missing results. Report the two-sided exact sign test on agreed preferences.
A model looking at sampled frames cannot establish viewer preference or
continuous motion quality.

Advance to a larger viewer study only with at least two agreed wins against
0.9.2, at least one new win over a first cut, no adverse votes against either,
no missing cuts, review errors or delivery regressions and both controls
unchanged. Require at most eight extra seconds and 4,000 extra tokens on
average per available film. Unknown token costs cannot pass. Replay delivery,
verify timing and sound and check the opening change and final framing on
decoded exports. A camera proposal must preserve the final crop geometry and
stay within four levels of mean absolute RGB difference at the last frame.
Keep this pilot separate from earlier studies. This decision does not enable
the experiment by default.
