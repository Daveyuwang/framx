# Did Video Prompts improve the films?

**Better retrieval did not establish better films.** On the 11 complete pairs, both reviewers agreed on **2 wins for the full suggestion, 3 losses and 6 unresolved cases**. The clearest gains came from making a movement easier to read. The clearest losses came when staging displaced the requested ending or feeling.

**What to use.** Start with the brief. Try a shot idea if a visual choice is still open. Include the suggested timing only when the action and payoff have room to move. Keep the original when comparing two takes. The app defaults to the original brief and leaves suggested timing off.

This experiment tests **six-second silent motion illustrations**. An [independent review of earlier edits](editing/README.md) covers screen recordings, speech, sports and music-led edits. The two studies use different movies, authors and versions.

[Creative comparisons](#creative-preference-on-complete-pairs) | [Same-frame examples](#requirements-and-visible-defects) | [Choosing between takes](#can-a-second-take-help) | [Reproduction](#cost-and-reproduction)

## Finding a useful example

| Local search | First choice accepted | Requests correctly skipped |
| --- | ---: | ---: |
| Subject terms alone | 16/24 | 16/16 |
| Subject plus descriptive context | **24/24** | **16/16** |

These are [constructed bilingual requests](../../quality/lookup.txt) with one or more acceptable IDs. Both searches require a subject and respect explicit opt-outs. The first drops descriptive modifiers and format evidence. Some examples require a specific action or setting. Dropping those words prevents them from qualifying. This diagnostic checks the index against its own scope. It does not measure general recall or video quality.

After warming the index, 1,000 searches on an Apple M5 took **0.105 ms median** and **0.283 ms at the 95th percentile**. This measures the search function in one Python process. It excludes startup, reading saved rules, browser interaction and model calls. Run `python -m eval.quality.lookup --time --details` to see every query and time your machine.

## What changed in the films

One author, GPT-6.3 Astra at high reasoning effort in Codex, received the same brief and delivery requirements in four fresh sessions. Each call had one attempt and a 300-second limit. No files, tools, web search or prior conversation were available. We randomized production order. The output was an original animated SVG which we rendered to a 960 × 540 MP4 at 24 fps.

| Version | Extra direction the author saw |
| --- | --- |
| Base | The 0.8.3 example if matched. Otherwise the brief alone. |
| Timing | Base plus a generic three-part plan, timed for the brief. |
| Match | A ranked shot decision and a visual check. |
| Full | Match plus the three timed actions for that shot. |

The [12 primary briefs](../../quality/briefs.json) were written with knowledge of the source collections before the matcher was built. They include six English and six Chinese requests. **0.8.3 matched none of them.** The three older examples in the separate comparison below check a different question, what changes when both versions already have a match. We also checked that an unrelated request, a request to skip examples and a caption correction received exactly the same unenhanced input. We did not charge for identical generations.

The [protocol](../../quality/protocol.md), [coverage and selection rules](../../quality/addendum.md) and [frozen prompts](../../quality/study.py) specify the comparisons. Rebuilding the study inputs from both pinned revisions reproduced the original SHA-256 digest. Each finished clip is one draw, so random differences between renders count toward the uncertainty. The comparison isolates prompt content. It excludes the app's other agent instructions, UI, source links and tool discovery. A two-clip app request uses one agent session and can share context between takes.

## Results on the 12 primary briefs

**The first version in each row is the one being scored.** A win, loss or tie needs agreement across both presentation orders and every calibrated reviewer. Other votes remain unresolved. A missing film loses to a valid delivery. The first row is the primary test. Other contrasts are exploratory.

| Comparison | Win | Loss | Tie | Unresolved | p | Exact 95% interval |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| Full vs Base | 3 | 3 | 0 | 6 | 1 | 11.8% to 88.2% |
| Match vs Base | 5 | 3 | 0 | 4 | 0.7266 | 24.5% to 91.5% |
| Timing vs Base | 4 | 1 | 0 | 7 | 0.375 | 28.4% to 99.5% |
| Full vs Match | 2 | 3 | 0 | 7 | 1 | 5.3% to 85.3% |
| Full vs Timing | 2 | 5 | 0 | 5 | 0.4531 | 3.7% to 71.0% |

### Creative preference on complete pairs

This count excludes missing or invalid deliveries on either side. A timeout cannot show whether the other clip was more creative.

| Comparison | Win | Loss | Tie | Unresolved | p | Exact 95% interval |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| Full vs Base | 2 | 3 | 0 | 6 | 1 | 5.3% to 85.3% |
| Match vs Base | 4 | 3 | 0 | 4 | 1 | 18.4% to 90.1% |
| Timing vs Base | 3 | 1 | 0 | 7 | 0.625 | 19.4% to 99.4% |
| Full vs Match | 2 | 3 | 0 | 7 | 1 | 5.3% to 85.3% |
| Full vs Timing | 2 | 5 | 0 | 5 | 0.4531 | 3.7% to 71.0% |

**Match alone won four complete pairs. Adding timing to Match won two and lost three in the direct comparison.** Full lost to generic Timing on five of twelve briefs. The other seven included two wins and five unresolved cases. No contrast demonstrated a general creative advantage. A held pose, a new angle or an extra detail can help one brief and distract from another.

The study used the [frozen matcher](https://github.com/Daveyuwang/framx/commit/08ee09e76e285e80dafb58b6a4706014d5e9f01f). Its Full arm supplied a schedule for the watch even though the brief specified the last second. After the study we separated timing from the shot idea in the app, CLI and MCP, extended recognition of explicit cues and asked agents to check the requested action and ending. Tests verify these controls. The study does not measure a creative gain from the later changes.

The two-sided exact sign test and the 95% Clopper-Pearson interval use decisive briefs only. The interval estimates the share of wins **among decisions**, so unresolved cases still matter. An advantage requires p below 0.05 on the primary comparison, wins on a majority of all 12 briefs and no additional delivery failures. An inconclusive result cannot establish equality.

### Where both versions already supplied an example

These three pre-existing prompts cover Paris, a product film and a screen demo. The original examples are part of Base here. These votes stay separate.

| Comparison | Win | Loss | Tie | Unresolved | p | Exact 95% interval |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| Full vs Base | 1 | 0 | 0 | 2 | 1 | 2.5% to 100.0% |
| Match vs Base | 1 | 0 | 0 | 2 | 1 | 2.5% to 100.0% |
| Timing vs Base | 1 | 0 | 0 | 2 | 1 | 2.5% to 100.0% |
| Full vs Match | 0 | 2 | 0 | 1 | 0.5 | 0.0% to 84.2% |
| Full vs Timing | 1 | 1 | 0 | 1 | 1 | 1.3% to 98.7% |

## Can a second take help?

We tested a rule an editor could use after rendering two candidates. One reviewer could replace Base only if it ranked Full higher in both orders and flagged no hard violation. The other reviewer then evaluated the replacements. This analysis was specified after generation began and before votes were collected. We ran it in both directions on the 11 complete primary pairs.

| Selecting model | Original kept | Full chosen | Independent wins | Independent losses | Inconsistent |
| --- | ---: | ---: | ---: | ---: | ---: |
| Opus, checked by Astra | 9 | 2 | **2** | 0 | 0 |
| Astra, checked by Opus | 7 | 4 | **2** | 1 | 1 |

Both selected the earbuds and noodles. Astra also selected the car, which Opus rejected twice, and the lighthouse, where Opus changed its vote. **Keeping an original is not a win.** The two directions reuse the same films and ratings. Reviewers saw all four versions, so these are simulations of selection. Two accepted replacements are too few to promise no loss. This workflow requires a second render and review. The app leaves the choice with the user.

## How to read the ballots

GPT-6.3 Astra and Claude Opus 5.5 each ranked the same four movies twice in fresh sessions, once in a shuffled order and once in reverse. Each reviewer saw the brief and 24 decoded samples per movie, four per second. They assessed clarity, staging, continuity, rhythm, the ending and hard requirements. Reviewers saw no treatment names or generation prompts. One reviewer belongs to the same model family as the author. Neither saw real-time playback. **No human votes were collected.**

Both reviewers passed **4/4 calibration presentations** each. They tied exact duplicates and ranked both intact versions above a heavily obscured one and a blank one in both orders on both tests. Each also passed **2/2 sensitivity presentations** with a re-encode, a two-second freeze and two foreign cuts. All **72** judgments were usable and contained time references. These controls test recognition of particular faults. They cannot establish human taste.

### Every brief

W favours the first version, L favours the second, T is a tie and ? means unresolved. Each two-letter entry records one model's two presentations. A dagger (†) denotes a delivery decision. The lost slot appeared as a blank clip. Entries 13 to 15 belong to the separate comparison.

| Case | Full vs Base, Astra | Full vs Base, Opus | Full vs Base | Match vs Base | Timing vs Base | Full vs Match | Full vs Timing |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 01 Midnight tram | LL | LL | L | ? | ? | L | L |
| 02 Pour-over coffee | WW | WW | W† | W† | W† | ? | ? |
| 03 Satellite | WL | WT | ? | W | ? | ? | ? |
| 04 Earbuds | WW | WW | W | W | ? | W | W |
| 05 Blossoms | LL | TL | ? | L | ? | ? | ? |
| 06 Mountain road | WW | LL | ? | L | ? | ? | L |
| 07 Wristwatch | LL | LL | L | L | L | L | ? |
| 08 Candle | LW | LL | ? | ? | W | ? | L |
| 09 Bird | LW | TT | ? | W | W | ? | L |
| 10 Noodles | WW | WW | W | W | W | ? | ? |
| 11 Running shoe | LL | LL | L | ? | ? | L | L |
| 12 Lighthouse | WW | LW | ? | ? | ? | W | W |
| 13 Paris | LW | WL | ? | ? | ? | L | W |
| 14 Speaker | WW | WW | W | W | W | ? | ? |
| 15 Screen recording | WL | LL | ? | ? | ? | L | L |

### Model disagreement and possible losses

Each reviewer column shows **wins / losses / ties / unresolved** after requiring agreement in both orders for that reviewer. The next column lists every case with a loss vote from a qualified judge, including conflicting votes. A change between a tie and a preference also counts as an order change.

**Primary briefs**

| Comparison | Astra | Opus | At least one loss vote | Order changed a decision |
| --- | --- | --- | --- | --- |
| Full vs Base | 5 / 4 / 0 / 3 | 3 / 5 / 1 / 3 | 01, 03, 05, 06, 07, 08, 09, 11, 12 | 03, 05, 08, 09, 12 |
| Match vs Base | 5 / 3 / 0 / 4 | 5 / 6 / 0 / 1 | 01, 05, 06, 07, 08, 11, 12 | 01, 08, 11, 12 |
| Timing vs Base | 8 / 1 / 0 / 3 | 4 / 2 / 0 / 6 | 03, 04, 05, 06, 07, 11, 12 | 01, 03, 04, 05, 06, 11, 12 |
| Full vs Match | 3 / 6 / 0 / 3 | 4 / 7 / 0 / 1 | 01, 02, 03, 05, 06, 07, 08, 09, 10, 11 | 03, 08, 09, 10 |
| Full vs Timing | 3 / 7 / 0 / 2 | 3 / 6 / 2 / 1 | 01, 03, 05, 06, 07, 08, 09, 10, 11 | 03, 07, 10 |

**Older prompts**

| Comparison | Astra | Opus | At least one loss vote | Order changed a decision |
| --- | --- | --- | --- | --- |
| Full vs Base | 1 / 0 / 0 / 2 | 1 / 1 / 0 / 1 | 13, 15 | 13, 15 |
| Match vs Base | 2 / 0 / 0 / 1 | 2 / 0 / 0 / 1 | 13, 15 | 13, 15 |
| Timing vs Base | 2 / 1 / 0 / 0 | 1 / 0 / 0 / 2 | 13, 15 | 13, 15 |
| Full vs Match | 0 / 3 / 0 / 0 | 1 / 2 / 0 / 0 | 13, 14, 15 | None |
| Full vs Timing | 1 / 2 / 0 / 0 | 2 / 1 / 0 / 0 | 14, 15 | None |

### Requirements and visible defects

The five decisive creative pairs are shown below. Each row uses the same frame number on both sides of the original MP4s, scaled to 480 × 270. We selected illustrative moments after scoring. The judgments used the sampled sequences.

| Case | Base | Full |
| --- | --- | --- |
| **04, 2.50 s**<br>Full won | ![Earbuds on opposite sides of an orbit](frames/04-base.jpg) | ![Earbuds turning together](frames/04-full.jpg) |
| **10, 3.75 s**<br>Full won | ![Noodles merge into one brown shape](frames/10-base.jpg) | ![Separate strands visible above the broth](frames/10-full.jpg) |
| **01, 4.00 s**<br>Base won | ![A luminous whale crosses the moon above a tram](frames/01-base.jpg) | ![Tram lights reflect on the street](frames/01-full.jpg) |
| **07, 5.25 s**<br>Base won | ![A diagonal glint crosses the dial](frames/07-base.jpg) | ![The light sweep has finished](frames/07-full.jpg) |
| **11, 3.25 s**<br>Base won | ![The shoe compresses before a rebound](frames/11-base.jpg) | ![The sole turns toward the camera](frames/11-full.jpg) |

- **Earbuds and noodles.** The brief asked for a duet. From 2.00 to 2.75 s the two earbuds approach and turn together before returning to the case. In the food film, viewers can follow individual strands out of the broth, though the top edge is tight.
- **Tram.** The reflections were readable, but both reviewers preferred the quiet surprise of a whale crossing the moon in Base.
- **Watch.** The brief singled out the final second. In Full the glint passes around 4.25 to 4.75 s. Base saves the effect for 5.25 s.
- **Running shoe.** The brief asked for recovery after a setback. Base shows compression at 3.25 s and a rebound. Full spends that moment showing the sole.

The reviewers also reported two possible violations. Neither flag was used to rewrite the votes.

| Case | Finding |
| --- | --- |
| 02 Base | Both reviewers saw a blank slot in both orders. The author timed out during the coffee task. The placeholder is excluded from creative preference. |
| 15 Full | In one presentation Opus flagged a manual drag in place of a shortcut. The export shows the trim handle moving from about 1.00 to 4.25 s. This is a possible instruction failure in the separate three-brief set. |

### Every frame

**59 of 60** attempts delivered 144 frames at the requested resolution, rate and duration without an audio track. We checked all **8,496 delivered frames**. The missing Base attempt is counted once in every contrast that uses it. Both matched arms delivered 15/15 across the two sets.

The [motion scan](../../quality/screen.py) compares neighbouring frames. Three clips held almost still for at least a second. The blossoms in 05 Full settled from 4.79 s. The screen in 15 Full held its result from 4.62 s, and 15 Timing from 4.92 s. Large changes appeared in 09 Full at frames 111 and 112 as the bird flattened on landing, and during transitions or reframing in 13, 14 and 15. The scan found the control's 48-frame freeze and both inserted cuts at frames 48 and 96. These diagnostics informed inspection only. Judges never saw the flags.

## Cost and reproduction

| Arm | Attempts | Delivered | Input tokens | Cached input | Output tokens | Median seconds for replies |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Primary Base | 12 | 11/12 | 163,906 | 25,472 | 76,845 | 207.0 |
| Primary Timing | 12 | 12/12 | 178,998 | 49,024 | 85,856 | 203.2 |
| Primary Match | 12 | 12/12 | 183,542 | 31,360 | 87,199 | 222.3 |
| Primary Full | 12 | 12/12 | 183,892 | 57,472 | 86,824 | 206.6 |
| Overlap Base | 3 | 3/3 | 45,109 | 0 | 22,960 | 204.2 |
| Overlap Timing | 3 | 3/3 | 43,653 | 0 | 20,038 | 171.3 |
| Overlap Match | 3 | 3/3 | 45,745 | 14,976 | 21,590 | 227.2 |
| Overlap Full | 3 | 3/3 | 45,210 | 0 | 22,277 | 204.9 |

The table reports recorded CLI token counts. Input includes cache reads. The timeout has no usage record, so its missing tokens are excluded. In the 11 complete primary pairs, Full used **168,807 input tokens against 163,906** for Base, up **3.0%**. Output rose **4.4%** from 76,845 to 80,238 tokens. Full added a median of 372 characters to the author's instructions. Session overhead and generation vary. The model totals do not isolate the cost of that text alone.

Machine sleep affected production near 01 Base, 02 Base and 13 Match. The timeout may therefore reflect the host. The elapsed figures describe these sessions and cannot support a speed comparison. No failures were retried for artistic reasons.

The author reported 890,055 input tokens and 423,589 output tokens across the 59 replies. Review required another 36 sessions per model. Astra reported 770,670 input and 13,111 output tokens. Opus reported 72 uncached input, 343,326 cache creation, 23,364 cache read and 37,527 output tokens. Accounting differs by provider. **Recounting the results uses zero model calls.** Reading and checking the published trial took a median of 6.8 ms over 21 runs in a warm Python process. This excludes video rendering, playback and new votes.

The render environment used Chrome 159.0.8154.58, Playwright 1.62.1, FFmpeg 9.0 and OpenCV 5.1.0 on Apple silicon. We rendered all archived inputs again on the same Mac without new model calls. **51/59 delivered MP4s matched byte for byte.** The remaining eight differed (01 Match, 01 Timing, 04 Full, 07 Full, 10 Base, 10 Timing, 12 Base and 13 Match). All still passed delivery checks. We decoded each differing pair at the original 24 fps and compared the absolute differences in each 8-bit colour channel. The largest frame mean was 1.304 out of 255 at frame 143 of 10 Timing. An individual channel differed by as much as 56. Both sampled sheets matched on 53/59 films. Keep the original movie and sheet hashes with their votes. A rerender can change the pictures a reviewer would see.

Use [the replay guide](../../quality/README.md) to inspect the exports, run a separate human ballot or recompute results offline. The [trial file](trial.json) contains prompts, model outputs, frame-sheet hashes, delivery checks and judgments. The [summary](summary.json) contains per-case decisions, flagged violations, costs and selection outcomes. Use the restricted renderer for the stored artwork. The records verify internal consistency and cannot authenticate a remote service.
