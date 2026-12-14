# Grand Canyon follow-up

Can a reviewer improve more than a default title on new footage, using the original request alone? The [first study](../../results/0.9.2/initial.md) failed. Its outcomes, the archived films and development footage may now inform the design. Keep all first-study results and never pool them with the follow-up.

## Locked material

Use the [36 requests](canyon.json) and [48 unique source files](canyon-sources.json) listed here. The [National Park Service, Grand Canyon National Park](https://www.nps.gov/grca/learn/photosmultimedia/b-roll_hd_index.htm) supplies the footage. There is no overlap with earlier footage. Source selection used public descriptions and the middle eight seconds of each take. No model has reviewed these cuts at selection time. Hard cuts in source footage and insufficient footage were reasons to leave a file out.

Keep the [first protocol](protocol.md) for duration, frame rate, language and shape balance, stereo sound, arms and decision rules with these changes.

* Use Original, Plain, Checked, Local and Brief. The first study already tested Generic. Compare each method to Original and Brief to each other method on the same first cuts. A no-change decision means the original file goes into all comparisons. Report both clips changing to the same file separately from a tie. Log errors, omissions and vetoes.
* The 12 authored films with text also let the author choose the font size, backing and fade. This gives the agent control over the same typographic choices as the reviewer. There are 12 other authored films with no text and 12 default assemblies. All authors see the source frames and a single brief. No post-edit instruction is provided. Lock every first answer, including an invalid one. Do not inspect authored answers or deliveries until the review implementation is frozen.
* Keep the same model, reasoning effort and environment in all four review arms. Run the reviewer and the comparison methods in shuffled order with an empty decision cache. Use a fresh calibration for the independent judge before test scoring. The first study and extra archival check used 232 of 600 evaluation calls. Allow up to 368 more, including calibration. Check the budget before starting judgments and stop without claiming a result if it cannot cover all pairs.

## Success criteria

Require all of the original creative criteria on this set alone. Brief must win both orders in at least 11 of 36 comparisons with Original. At least one win must be on an authored film. A two-sided sign test on decisive pairs must give p below .05. Allow no agreed loss, missing pair or new delivery failure. A single adverse vote anywhere against Original prevents a clean safety claim. A retained file is neither a win nor evidence of improved craft. Report the 24 authored cuts and the 12 without text separately, even if none improve. Report the stronger plain critique alongside the shipped 0.9.1 reviewer. Do not infer superiority over either one from the primary test.

Require a lower median incremental review time and lower mean tokens than Checked. Report mean and p95 latency and costs on the same active cases. Six seconds median and 5,000 mean tokens are stretch targets. Count cached input once. Charge actual end-to-end time for producing or declining a candidate. Measure in-process repeats separately. Report file sizes for the review copies. Verify replay, delivery findings, exact audio, timing, frame count and resolution. Check the picture outside title regions on every new title edit, including edits that span the entire movie.

The judge sees decoded stills in time order. It cannot establish human preference or rule out losses in motion and sound. No result turns on automatic replacement of edits.
