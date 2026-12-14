# Does a second look improve a cut with just the original brief?

The primary comparison is **Brief vs Original** on 36 six-second movies. A viewer sees the same request for both versions. No additional direction, hints about a mistake, or example answer go to the author, reviewer or judge.

## Material and first edits

[Development](dev.json) uses 12 edits. [Test](test.json) fixes 36 different edits, 18 in each language, 12 in each aspect ratio. No source file crosses cases. Subjects and shooting conditions can recur. The [source list](sources.json) records file hashes and credit links. Test footage comes from the [National Park Service, Yellowstone](https://www.nps.gov/yell/learn/photosmultimedia/videolibrary.htm). Development also uses [NOAA Ocean Exploration, Windows to the Deep 2021](https://oceanexplorer.noaa.gov/expedition-ex2107-media-resources/).

Use the middle eight seconds of each take at 24 fps. Lock the output shape and a quiet stereo bed across versions. Keep the first valid or invalid answer. A missing first cut counts as missing in every arm. Never select takes after seeing scores.

* **Default** uses a centered six-second trim, the renderer's default crop and a full-length title with default placement. This measures a simple assembly separately.
* **Solo** lets GPT-6.3 Astra at xhigh choose a six-second segment, framing, movement and any requested title.
* **Pair** also lets the author set the order, cut point and source segments. Each shot appears once.

Each group has 12 test edits. Half the authored films in each group have no text. Evaluate authored work and text-free work separately so a large effect on simple titles cannot stand in for an effect on finished edits.

## Comparisons

| Version | Change from the same MP4 |
| --- | --- |
| Original | Keep it. Zero review cost. |
| Plain | A single general critique from the same model with the 0.9.1 controls and export checks. |
| Checked | Run the released 0.9.1 diagnosis, checks and optional second vote. Supply only the original brief as its goal. |
| Local | The first local alternative from Brief, subject to delivery checks, without an editorial vote. |
| Generic | The preview vote without positive style cues in local selection. Retain explicit constraints and give the voter the whole brief. |
| Brief | Select local alternatives with the original intent, then allow one anonymous, randomly ordered visual vote with the original among the choices. |

Run the review arms in seeded order using Codex GPT-6.3 Astra at xhigh. Verify the 0.9.1 code against its tag. Keep every completed answer including errors, timeouts and refusals. Resume only interrupted infrastructure work, with a log. For identical inputs within a film, reuse the same decision and charge its time and tokens to both arms. Freeze the implementation before test reviews. Development results cannot count toward the 36.

## Decision rule

A different model, Claude Opus 5.5 at high, gets only the original request and 24 decoded frames per file, at four per second. Use the [0.9.1 ballot](../self_review/ballots.py) twice, reversing order. Verify that the judge picks the timed reveal over the spoiler and ties a duplicate in both orders before interpreting wins. Reuse identical file pairs for the same brief. Compare all outputs with Original, and Brief directly with the other methods. Count unchanged files separately. Count each brief once. Two matching preferences decide a win or loss. Two ties give a tie. Report disagreement, any individual adverse votes and missing votes separately.

For a primary gain require at least 11 wins in 36, including at least one authored win, a two-sided exact sign test below .05 on decisive pairs, no agreed losses, no missing pairs, and no new delivery failures. Any adverse vote precludes a claim of unambiguous safety. Report comparisons with other methods descriptively. A gain against Original alone does not establish an advantage over another reviewer. Check clock, decoded audio, resolution, cadence, visible differences outside the edit and delivery findings on every proposed export. Never replace the original.

Measure incremental time from review setup to the final decision, including preview, inference, rendering and comparison. Report median and p95, exact CLI input plus output tokens (cached input counted once), active cases, and means including abstentions. Separate authorship and scoring costs. Target lower median latency and mean tokens than Checked, with stretch targets of six seconds and 5,000 tokens. Bound each new review to one model call. Use at most 160 development and 600 test model calls and re-evaluate after six hours of inference.

This study estimates model preference on sampled pictures of short nature edits. Motion, audio aesthetics, viewer preference and other genres require separate evidence. The two orders test position sensitivity. They are correlated observations. No finite result guarantees zero regressions.
