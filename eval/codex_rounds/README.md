# Three turns with Codex

[Original prompts](briefs.json) · [First new requests](holdout.json) · [Additional requests](additional.json) · [Decision rule](protocol.md) · [Confirmation plan](validation.md) · [Revision checks](revision-check.md) · [Confirmation after round six](confirmation.md) · [Continuity](continuity.md) · [Transfer](additional.md) · [Candidate checks](release.md) · [New combinations](mixed.md) · [Handoffs](handoff.md) · [Next checks](chat.md) · [Requests without filenames](casual.md) · [Recheck](recovery.md) · [Packaged editor](last-check.md) · [Offline viewer](reproduce.md#compare-the-results-offline) · [Reproduction](reproduce.md) · [Measurements](results/)

The same signed-in Codex CLI edited the same files twice, once alone and once with the standard framx installation. No prompt named an editor. The first request started a fresh thread. The second revised the cut in that thread. A third request opened a new thread with access to the same project. Each case started from a clean project and empty edit history on both sides.

## What changed

The first build slowed down five of the six tasks and lost a chart. On the same six tasks in [round 17](#seventeenth-run) and [round 18](#eighteenth-run-reverse-order), the installed agent used framx on all 12 first requests. Both sides delivered 36 of 36 turns. The median paired time fell 22.56% and 30.86%, output fell 35.41% and 41.44%, and **uncached input rose 23.20% and 19.44%**. Both starting orders met the [decision rule](protocol.md#decision). These figures refer to the measured package, before later interface changes.

The clearest benefit was reopening a motion graphic in a fresh thread. A simple trim sometimes took longer. Bare Codex made a more legible phone chart on the last run. One assisted reply had a broken link to a valid file. The separate [three filename-free requests](#conversational-requests-after-the-timing-fix) also triggered on all first attempts after fixes.

**Previously unseen requests were harder.** The first additional and mixed groups took 80% and 71% longer with framx. One of nine filename-free deliveries failed on first exposure. The rest of this page includes failures and repeats. The first exposure to each prompt is the relevant test of transfer. A repeat on known material measures regression. These local results do not establish a general quality advantage or compare competitors.

### Paired changes

Negative means less with framx. Each percentage is the median of the within-pair changes for the named group. Each pair counts once. The delivery columns give Codex alone followed by Codex with framx. A faster failure counts against the delivery requirement.

| Run | Seconds | Output | Input | Uncached input | Faster | First use | Deliveries |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [1](results/round-1.json) | +73.15% | +0.74% | +77.94% | +63.14% | 1/6 | 6/6 | 18 → 17 |
| [2](results/round-2.json) | +5.63% | −28.70% | +16.69% | +35.73% | 3/6 | 6/6 | 18 → 18 |
| [3](results/round-3.json) | −22.85% | −45.45% | +2.94% | +20.55% | 5/6 | 6/6 | 18 → 18 |
| [4](results/round-4.json) | −21.10% | −44.13% | −9.62% | +7.36% | 6/6 | 6/6 | 18 → 18 |
| [First new requests](results/new-tasks.json) | −5.92% | −17.22% | +27.35% | +35.05% | 3/4 | 3/4 | 12 → 12 |
| [Same interview, five new pairs](results/repeats.json) | −11.66% | −36.69% | −17.61% | +8.98% | 3/5 | 5/5 | 15 → 15 |
| [5](results/round-5.json) | −10.68% | −34.09% | +12.19% | +17.71% | 4/6 | 6/6 | 18 → 18 |
| [6](results/round-6.json) | +2.51% | −19.52% | +20.08% | +23.43% | 3/6 | 6/6 | 17 → 18 |
| [7](results/round-7.json) | +3.54% | −11.90% | +30.98% | +21.76% | 3/6 | 6/6 | 18 → 18 |
| [8](results/round-8.json) | −21.10% | −35.65% | −14.27% | +13.23% | 5/6 | 6/6 | 18 → 18 |
| [Reverse order](results/confirm.json) | −18.32% | −41.46% | +10.33% | +19.39% | 5/6 | 6/6 | 18 → 18 |
| [Four exposed tasks, reversed](results/recheck.json) | −10.81% | −32.16% | +10.27% | +17.60% | 3/4 | 4/4 | 9 → 12 ([12 → 12 on review](#four-previously-seen-requests-reverse-order)) |
| [Additional transfer](results/extra-tasks.json) | +80.36% | +27.30% | +133.36% | +77.61% | 0/3 | 3/3 | 9 → 9 |
| [Five interview repeats on round eight](results/repeats-2.json) | −35.61% | −60.09% | −36.22% | −22.98% | 5/5 | 5/5 | 15 → 15 |
| [9](results/round-9.json) | −0.37% | −33.66% | +1.21% | +39.91% | 3/6 | 6/6 | 18 → 18 |
| [10](results/round-10.json) | −12.40% | −29.71% | +6.91% | +14.68% | 5/6 | 6/6 | 18 → 18 |
| [Three exposed tasks, reversed](results/follow.json) | −6.56% | −25.23% | +44.86% | +67.58% | 2/3 | 3/3 | 9 → 9 |
| [Four tasks again](results/checked.json) | +2.24% | −17.60% | +17.69% | +27.12% | 1/4 | 4/4 | 9 → 12 ([12 → 12 on review](#second-four-task-regression)) |
| [First three combinations](results/mixed.json) | +70.96% | +21.05% | +98.20% | +139.76% | 1/3 | 3/3 | 8 → 9 |
| [11](results/round-11.json) | −11.98% | −31.27% | −9.60% | +16.40% | 6/6 | 6/6 | 18 → 18 |
| [12](results/round-12.json) | −15.63% | −38.13% | +0.56% | +6.78% | 4/6 | 6/6 | 18 → 18 |
| [Three combinations after repairs](results/remixed.json) | +3.95% | −28.35% | +56.45% | +139.95% | 1/3 | 3/3 | 9 → 9 |
| [Playlist, radio and cutaway again](results/handoffs.json) | −9.77% | −15.04% | +30.82% | +33.12% | 2/3 | 2/3 | 9 → 9 |
| [Four tasks after handoffs](results/transfers.json) | −14.27% | −39.68% | −0.78% | +28.34% | 4/4 | 4/4 | 12 → 12 |
| [13](results/round-13.json) | −27.58% | −44.97% | −17.76% | +5.75% | 6/6 | 6/6 | 18 → 18 |
| [14](results/round-14.json) | −23.72% | −42.10% | −20.50% | +14.56% | 5/6 | 6/6 | 18 → 18 |
| [No filenames](results/casual.json) | −20.59% | −53.30% | −12.56% | −9.37% | 2/3 | 2/3 | 9 → 8 |
| [No filenames, reversed](results/casual-recheck.json) | −23.23% | −50.79% | −4.37% | +16.38% | 2/3 | 3/3 | 9 → 9 |
| [No filenames, repeated](results/casual-repeat.json) | −16.29% | −47.69% | −4.91% | +1.91% | 2/3 | 3/3 | 9 → 9 |
| [15](results/round-15.json) | −22.13% | −36.22% | −20.87% | +22.87% | 5/6 | 6/6 | 18 → 18 |
| [16](results/round-16.json) | −22.64% | −36.84% | −9.18% | −0.59% | 4/6 | 6/6 | 18 → 18 |
| [No filenames, packaged check](results/casual-final.json) | −28.07% | −46.95% | −18.86% | +7.40% | 3/3 | 3/3 | 9 → 9 |
| [17](results/round-17.json) | −22.56% | −35.41% | −6.74% | +23.20% | 6/6 | 6/6 | 18 → 18 |
| [18](results/round-18.json) | −30.86% | −41.44% | −1.71% | +19.44% | 5/6 | 6/6 | 18 → 18 |

Both groups used `gpt-6.3-astra` at medium effort. All times include Codex startup, tool execution, media checks, failures and retries. They exclude installing software and assembling the evaluation. Usage comes from Codex. For a resumed thread we subtracted the previous cumulative counts and checked the result against the individual model requests. Cached input is already part of input. Reasoning is already part of output. Uncached input is the difference between input and reported cached input. These quantities do not imply a dollar cost.

### Fourth run and first new requests

Same wheel for both blocks. Values give Codex alone → Codex with framx, summed over the three turns. The first six pairs ran in the opposite order from round three.

| Edit | Seconds | Output tokens | Input tokens | Uncached input |
| --- | ---: | ---: | ---: | ---: |
| Interview and diagram | 131.3 → 106.1 | 3,419 → 2,072 | 317,239 → 260,436 | 18,985 → 19,681 |
| Wildlife teaser | 85.6 → 69.4 | 2,538 → 1,368 | 186,968 → 211,670 | 12,242 → 14,503 |
| Mandarin retake | 92.0 → 70.9 | 2,519 → 1,457 | 206,346 → 203,601 | 13,646 → 15,153 |
| Trim and double speed | 70.7 → 38.9 | 1,621 → 641 | 142,467 → 92,886 | 5,641 → 5,538 |
| Late show title | 136.3 → 51.7 | 4,281 → 1,084 | 263,768 → 145,113 | 20,378 → 11,991 |
| Mix and compress | 62.4 → 54.1 | 1,704 → 1,156 | 122,708 → 143,665 | 5,878 → 13,034 |
| New snow survey | 96.1 → 74.7 | 2,358 → 1,393 | 232,289 → 210,537 | 13,314 → 17,187 |
| New aerial montage | 76.8 → 79.4 | 1,955 → 1,658 | 150,716 → 217,055 | 11,305 → 15,941 |
| New animated invitation | 128.1 → 122.5 | 3,605 → 2,911 | 218,628 → 261,991 | 13,253 → 14,777 |
| New email attachment | 47.3 → 43.8 | 1,103 → 969 | 98,998 → 133,507 | 4,719 → 8,112 |

Round four took 578.41 → 391.07 seconds across all six cases and 16,082 → 7,778 output tokens. Input was 1,239,496 → 1,057,371, of which 1,162,726 → 977,471 was cached. Uncached input rose from 76,770 to 79,900. The two revisions together took less time in all six pairs, a median decrease of 24.42%. The new conversation alone took less time in five pairs, a median decrease of 26.66%.

The four new tasks took 348.39 → 320.42 seconds and 9,021 → 6,931 output tokens. Total input rose from 700,631 to 823,090. Uncached input rose from 42,591 to 56,017. The first cut took slightly longer at the median (+1.06%). The two revisions together were quicker on all four tasks, a median decrease of 9.04%.

### Five independent repeats

The same fourth build repeated the interview, title and two mobile versions five times. The starting arm alternated. All 40 movies decoded. Both groups retained the sound across revisions and kept the diagram visible. Vertical layout still mattered. One unaided edit rearranged the chart and its text vertically, making the diagram larger. A framx-assisted edit made an intermediate MOV, lost the slide index and wrapped a long cue across four lines.

| Pair | First | Seconds alone → with framx | Output tokens alone → with framx |
| --- | --- | ---: | ---: |
| 1 | Alone | 122.1 → 162.6 | 3,314 → 2,330 |
| 2 | With framx | 134.9 → 115.4 | 3,628 → 2,297 |
| 3 | Alone | 140.3 → 150.5 | 3,706 → 3,284 |
| 4 | With framx | 153.9 → 136.0 | 4,264 → 1,721 |
| 5 | Alone | 160.8 → 114.4 | 4,411 → 2,766 |

Median elapsed times were 140.3 → 136.0 s. The median paired reduction was 11.66%. Both definitions differ from the 4.66% reduction obtained by adding all seconds first. The same-thread revision was faster in four pairs and the fresh-thread request in two. Tool time increased sharply on two full reviews of the mobile exports. All five pairs used fewer output tokens with framx. Uncached input increased on four.

Of 20 movies on the assisted side, 17 retained editable records. Thirteen of these directly referenced original assets and four used a local intermediate. In the fifth pair the agent chose to flatten, then used an external mux and adopted that file. Both later movies and the revised master remained playable but lacked a reproducible native timeline.

### Fifth run

Both agents delivered all 18 turns. The time reduction missed the 20% criterion. Across the six tasks, seconds fell from 602.05 to 480.62 and output from 17,584 to 9,537 tokens. Summing seconds gives a larger benefit than the 10.68% median because the slow animation task improved the most, from 170.7 to 70.2 s. The median time saving for the first edit was 0.49%, for both revisions together 17.87% and for the fresh session alone 24.94%. Uncached input increased from 77,459 to 82,822. Despite the increase on the typical task, total input summed over all six fell from 1,265,801 to 1,215,620, including 1,188,342 and 1,132,798 cached tokens respectively.

- Both Mandarin SRTs matched all 82 scored characters on the first edit and all 68 on the revision. The median absolute difference at the corresponding sentence edges was smaller for Codex alone (42.5 vs 65.7 ms on the first edit).
- Of 19 assisted movies, 13 referenced original inputs and three retained editable motion titles. A redundant `captions=false` led the trim and speed change to use an intermediate movie. The second trim's luma SSIM was 0.9949 alone and 0.9932 with framx.
- The file-size task took 53.8 vs 70.3 s. Requesting source size on a saved version selected the 1392×782 camera clip instead of the 1280×720 master. The agent recovered the required output and original audio but lost the native record. On the corrected build a separate replay of the command preserved all 240 frames, both sources and the title in a 1,913,032-byte MP4. It copied the AAC packets intact. This replay does not alter the score.
- A separate replay of the adopted movie from repeat five produced both sizes from that file, with the same audio packets and new editable records. The external movie remains a single clip. Its original text is still part of the picture.

### Sixth run

Round six missed both median targets. Total seconds fell from 542.91 to 507.86 and total output from 15,630 to 10,021. Total input rose from 1,110,031 to 1,324,957, with 75,311 and 80,064 uncached tokens. First edits were 9.39% faster at the median, same-thread revisions 2.01% slower and fresh conversations 34.27% slower. The two revisions combined took 8.74% longer. Among the five pairs with all deliveries on both sides, time fell by 5.83% and output by 24.97%.

- The one failed unaided delivery missed the duration gate by about 2.4 ms. Its double-speed picture lasted 3.520167 s for a target of 3.5 s and the sound lasted 3.501396 s. That is a numerical failure unlikely to be visible in playback.
- All six first requests used framx. Two of the six fresh conversations finished outside it. Seventeen of 19 assisted movies had a native record, including 14 with original media and three with motion graphics.
- The assisted interview took 171.5 s against 130.6 s alone. A passage lookup exceeded the page limit. A preview path in the shared system temporary directory was already taken. Both retries remain in the time. The [next protocol](confirmation.md) records how trial files in shared scratch space are handled.
- In a separate replay after this round, relative trim and double speed both referenced the original night footage. The source offset was within 1 ms of 8.5 s in both files. The second trim's luma SSIM increased from 0.9932 to 0.9952 relative to the earlier intermediate-based render. These are repair measurements.

### Seventh run

All six first turns used the editor. Both sides delivered all 18 requests. Only two same-thread revisions called framx, and only one of the six pairs kept the original tracks through all three turns. Of the 19 assisted movies, five referenced input footage directly, three contained motion titles and two used an earlier export. The other nine lacked a matching record. All 12 substantive calls counted by request used the CLI. Ten requests mentioned help and twelve mentioned FFprobe. The one nonzero assisted command ended with a Unix diff between two different timelines. The export succeeded.

The six conversations totaled 568.13 → 499.78 seconds, 17,010 → 12,413 output tokens and 1,303,765 → 1,455,673 input tokens. Uncached input was 78,112 → 83,742. The late show accounted for more time saved than the total difference across the six cases. The median time instead increased by 3.54%. The first cut was 4.98% quicker, the same-thread revision 6.72% slower and the fresh session 9.80% quicker at the median.

- The interview took 131.2 → 165.0 s. The editor caught a cut into a word and the agent shortened it. The second turn added a title outside the editor. Both sides kept the encoded sound, the same SRT and the whole chart. In both phone versions the captions were relatively small. On the separate Mandarin recording both sides again matched the script. The median difference at sentence edges on the first cut was 44.3 ms alone and 76.3 ms assisted.
- The title animation took 158.7 → 63.1 s and 5,375 → 1,261 output tokens. Both layouts used a skyline. One featured a moon and crossed beams. The other featured an amber star and a fine border. Both changed the date and reflowed the title for the wide composition.
- A direct trim normalized the original sound. The agent replaced it with the source audio outside the editor. Both final trims were close to 0 dB RMS difference from the source. In a separate replay before that external fix, the original editor had raised the level by 12.76 and 13.36 dB. With normalization off for a single recording, those differences fell to −0.035 and −0.041 dB. The largest timing error among the sampled audio windows was 0.5 ms. The [next check](continuity.md) keeps this diagnostic separate from the decision.

### Eighth run

In all six conversations the agent used framx on the first cut and continued on both revisions. All 19 assisted movies were editable from the supplied footage (16) or the original motion graphics (3). All 18 requests invoked the editor through MCP. Neither arm left extra visible files. Four unaided and two assisted actions reported an error. The assisted agent specified comparison times with both image return and file output suppressed. It recovered on the next call. A separate command to check the end of the cycling clip also exited with a failure.

| Three requests | Elapsed seconds | Output tokens | All input | Uncached input |
| --- | ---: | ---: | ---: | ---: |
| Interview | 142.1 → 105.2 | 4,181 → 2,011 | 395,366 → 290,226 | 22,286 → 17,173 |
| Wildlife | 90.7 → 75.3 | 2,483 → 1,719 | 215,432 → 195,503 | 12,707 → 13,897 |
| Retake | 97.4 → 80.0 | 2,934 → 1,898 | 196,650 → 227,186 | 12,904 → 15,111 |
| Trim and speed | 59.3 → 44.9 | 1,359 → 870 | 131,053 → 105,784 | 5,173 → 6,490 |
| Motion title | 166.3 → 53.8 | 5,407 → 1,168 | 331,778 → 139,772 | 23,579 → 10,354 |
| Splice and compress | 58.8 → 59.8 | 1,621 → 1,329 | 123,504 → 148,816 | 5,845 → 10,619 |
| **Total** | **614.5 → 419.0** | **17,985 → 8,995** | **1,393,783 → 1,107,287** | **82,494 → 73,644** |

Cached tokens totaled 1,311,289 → 1,033,643. The animation saved 112.4 of the 195.5 seconds and more uncached input than the net savings. The median time reduction on the five remaining pairs was 17.9%. By stage on all six, the median reduction was 7.97% for the initial request, 18.61% for the revision and 44.34% in a fresh conversation. The two revisions combined took less time on every pair. The [tool intervals](latency.json) occupied 56.48 → 78.48 seconds. Other time, including responding and starting up, fell from 558.02 to 340.48 seconds. There were 107 → 88 usage events.

- Both interview versions used the same English words. The assisted horizontal cut kept the captions below the chart. The unaided version overlaid its lower axis. Both phone versions separated the text and diagram. Both kept identical audio through the revisions. On wildlife the [detected title intervals](lettering.json) moved with the rock shot from the end to the start, maintaining 3.3033 and 3.5035 seconds respectively.
- Both Mandarin cuts matched all 82 scored characters, then all 68. Median differences at sentence boundaries were 59.3 and 63.0 ms. Text on the assisted square post was much larger. The first line left little room at the edges.
- Both trims matched the requested original sound within 1 ms. RMS changes stayed under 0.05 dB. At double speed the first output retained 210 frames and the assisted one retained 105. Both lasted 3.5035 s and had spectra much closer to the original pitch than to an octave-up reference.
- The late-show openers used a crescent moon and an amber star respectively. Both preserved the entrance and new date and reflowed from two headline lines to one on the wide screen. The assisted agent used `replace_text` for the reschedule. On the final compression both retained the earlier audio packets and the 3–5 s title. Files occupied 1,910,820 and 1,913,032 bytes.

### Reverse order, same build

The reverse run passed delivery, output, tool use and the count of faster pairs. **It missed the 20% median time target.** It took 214.3 fewer seconds overall, including 133.7 on the title sequence. The five other pairs improved by 15.4% at the median. Four cases were faster in both orders. The trim and the splice each changed direction. Uncached input rose on four pairs although the total fell. Cached input totaled 1,344,101 → 1,033,124.

| Three requests | Elapsed seconds | Output tokens | All input | Uncached input |
| --- | ---: | ---: | ---: | ---: |
| Interview | 140.0 → 92.6 | 3,847 → 1,744 | 407,553 → 239,726 | 20,250 → 17,949 |
| Wildlife | 93.0 → 78.7 | 2,792 → 1,812 | 205,232 → 229,508 | 12,525 → 14,956 |
| Retake | 88.4 → 69.6 | 2,549 → 1,330 | 189,563 → 206,296 | 12,485 → 14,904 |
| Trim and speed | 48.5 → 50.6 | 1,121 → 955 | 109,965 → 131,998 | 4,850 → 7,993 |
| Motion title | 186.4 → 52.7 | 5,357 → 1,061 | 412,018 → 153,859 | 29,531 → 11,497 |
| Splice and compress | 55.6 → 53.4 | 1,590 → 1,230 | 105,969 → 152,541 | 6,558 → 13,505 |
| **Total** | 611.9 → 397.7 | 17,256 → 8,132 | 1,430,300 → 1,113,928 | 86,199 → 80,804 |

Follow-ups together were faster by 20.79% at the median. On a fresh conversation the change was −22.56% for time, −44.51% for output and +39.01% for uncached input. On the motion title alone, Codex inspected frames and wrote another rendering script for the wide version in 101.0 seconds. With framx it reopened the animation, planned the new frame size and rendered it in 19.0 seconds. Both retained the new schedule and entrance. The first used a crescent moon over the headline. The second used a star, a skyline and stage lights.

Both groups kept the chart and moved the wildlife label with the surf. The assisted phone version put the interview title and captions outside the action. The square Mandarin captions were also larger. The 2× clip again retained only 105 of 210 frames in the assisted arm. The two compressed movies fit in 1,905,332 and 1,922,580 bytes respectively and preserved their audio packets. The NIGHT label was smaller with framx. Mean luma SSIM against the preceding movie was 0.97762 → 0.98008. That check measures compression, not how good the original edit was.

The agent used framx on every request. It used the CLI with `--flatten` for the last compression. The saved record for that file points to an intermediate movie, so the editable label is in the earlier version. The other 18 movies retained their sources or native animation. Tool calls occupied 58.09 → 80.30 seconds. The rest of the interaction took 553.86 → 317.36 seconds across 105 → 87 usage events.

### Four previously seen requests, reverse order

On the same wheel, framx was used for all 12 requests. Every assisted movie retained the original material or editable motion design. Uncached input was higher on all four tasks. The first revisions alone took 1.67% longer at the median. A fresh conversation was 21.60% faster. The time difference across all three exchanges came mainly from the invitation.

| Three requests | Elapsed seconds | Output tokens | All input | Uncached input |
| --- | ---: | ---: | ---: | ---: |
| Snow survey | 108.8 → 87.4 | 2,718 → 1,631 | 283,052 → 254,451 | 15,241 → 16,492 |
| Aerial cuts | 80.5 → 78.9 | 2,105 → 1,593 | 157,032 → 208,548 | 13,261 → 15,729 |
| Invitation | 197.7 → 63.5 | 4,208 → 1,435 | 262,526 → 234,829 | 13,765 → 16,048 |
| Trim and compress | 42.6 → 44.5 | 1,068 → 1,047 | 98,591 → 128,803 | 4,540 → 6,884 |
| **Total** | 429.5 → 274.3 | 10,099 → 5,706 | 801,201 → 826,631 | 46,807 → 55,153 |

**Both arms delivered all 12 on review.** The frozen detector reports only 9 for Codex alone. It missed the slow expanding ripples in all three unaided invitations. In 64×36 grayscale samples at 10 Hz the largest mean absolute differences between consecutive frames were 0.816, 0.809 and 0.728, below the threshold of 1.0. [Pairing frames one second apart](reproduce.md#check-a-slow-animation) on the same samples, all 30 comparisons exceeded 1.0 on every invitation in both arms. The masked frames show the rings moving. We retain the original flags and do not claim a delivery advantage. Removing that pair gives 2.02% less time and 24.32% less output at the median.

- Both retained the two survey answers, shortened the clip to the second question and answer and added a two-second title. The unaided version rescued a small USGS credit from the black margin. The assisted version cropped it out. The square assisted captions were easier to read and covered some of the snowshoes. This is a presentation issue beyond the stated requirement to retain the people and words.
- The unaided coastal edit filled the tall frame with part of the bridge and one boat. The assisted one kept the whole view, both boats and the source credit inside a smaller picture. Both labels ended at 2 s.
- Both posters carried the new date and venue. The unaided design kept the main title horizontal on the portrait version. The other stacked the two characters and used smaller type for the details.
- Uncaptioned excerpts matched the requested 14 s and 16 s source offsets. Compression left the prior sound unchanged at 857,949 and 876,239 bytes respectively.

### Three new requests on the same build

[Tasks and checks](additional.md) · [All three conversations](results/extra-tasks.json)

| Three requests | Elapsed seconds | Output tokens | All input | Uncached input |
| --- | ---: | ---: | ---: | ---: |
| Playlist | 94.9 → 158.8 | 2,577 → 2,954 | 203,332 → 474,493 | 13,045 → 23,169 |
| Radio | 103.2 → 186.2 | 3,026 → 3,852 | 182,645 → 383,558 | 12,755 → 20,738 |
| Cutaway | 55.3 → 107.9 | 1,427 → 2,011 | 102,052 → 245,605 | 5,591 → 13,814 |
| **Total** | 253.4 → 452.8 | 7,030 → 8,817 | 488,029 → 1,103,656 | 31,391 → 57,721 |

Both arms delivered 9/9. Codex used framx on all three first requests and eight of nine turns. Every conversation took longer and used more output. Median elapsed time rose 80.36%, output 27.30% and uncached input 77.61%. With three observations these are descriptions of failures to transfer, with no claim about a population. No later fix changes this result.

* On the playlist the agent searched for subtitle positioning, retried with a number instead of a point, then resorted to flattening a captioned movie to make a square. An encoded frame can preserve the picture and lose the separate text track. The speaker starts on “Now” and ends on “sleep” in both first cuts. The short versions end at “Yellowstone”.
* On the radio spot the agent made PNG sequences by hand, rebuilt the images for a number change, and finished the wide cut outside framx. The control also wrote its own animation. Both preserved seven seconds of sound. Minimum measured local correlation to the original WAV was 0.99889. The capture script recorded the input WAV byte count per turn, its SHA-256 at setup and the original source. For this block we also verified the hash after each conversation and the filesystem change time predating its first turn. The runner now hashes every source at every turn.
* The day and night edits landed on frames 90–149, 60–149 and 30–119 on both sides. The day sound continued through each switch, with timing within 1 ms at the measured windows. Both exported the second and third labels within the exact night intervals. The assisted trim used the rendered movie as its source after the tool could not carry the separate insert.

The criteria on the [primary suite](protocol.md) continue to apply to that suite alone. These new tasks expose losses in simple compositing, creative rendering and layout changes.

### Five more interview pairs

These ten cold conversations used the same wheel as round eight. The unaided agent went first on pairs 1, 3 and 5. The [earlier five pairs](#five-independent-repeats) used the fourth build. All comparisons here use the same requests about infrasound and the diagram, so the five repeats test run-to-run variation on one familiar job.

| Three requests | Elapsed seconds | Output tokens | All input | Uncached input |
| --- | ---: | ---: | ---: | ---: |
| Pair 1 | 151.0 → 97.2 | 4,367 → 1,691 | 393,038 → 250,685 | 22,211 → 17,108 |
| Pair 2 | 142.8 → 95.1 | 3,939 → 1,778 | 392,542 → 230,827 | 20,546 → 16,727 |
| Pair 3 | 127.0 → 103.5 | 3,563 → 1,758 | 309,546 → 282,395 | 19,575 → 19,342 |
| Pair 4 | 162.0 → 100.0 | 4,878 → 1,928 | 370,955 → 258,831 | 24,632 → 17,551 |
| Pair 5 | 150.9 → 93.1 | 4,079 → 1,628 | 454,392 → 211,993 | 23,364 → 16,394 |
| **Total** | 733.8 → 488.9 | 20,826 → 8,783 | 1,920,473 → 1,234,731 | 110,328 → 87,122 |

- Both sides delivered 15/15 turns. All 40 movies decoded. All 20 assisted files could be reopened with the original video and text. The title appeared for the first three seconds in the revisions. The lowest sampled audio correlation to the source was 0.9827 alone and 0.9999 with framx.
- Each of the five pairs used less time, output and uncached input with framx. Median elapsed time fell from 150.9 to 97.2 seconds. Individual time savings ran from 18.4% to 38.3%. The median paired saving was 35.61%. Across the two revision turns combined it was 32.25%.
- The plot stayed visible in the phone cuts, often with small type. In the fourth pair the unaided agent used more of the screen for the diagram by moving the notes below it. I preferred that arrangement for reading. The next build tries to separate columns only when it finds an empty gutter across the whole clip and can enlarge the plot without shrinking the notes. A highlight that crosses the gutter keeps the columns together.

### Ninth run

The [candidate](release.md) passed delivery and output, and missed both time conditions. The total fell by 84.0 seconds. The motion title alone saved 98.9 seconds. The median was almost unchanged and just three pairs were faster. The median same-thread revision saved 19.13%, the fresh conversation 7.64% and the two revisions together 6.18%. Cached input totaled 1,185,284 → 1,118,385.

| Three requests | Elapsed seconds | Output tokens | All input | Uncached input |
| --- | ---: | ---: | ---: | ---: |
| Interview | 129.3 → 148.1 | 3,533 → 2,232 | 361,984 → 296,007 | 18,249 → 22,830 |
| Wildlife | 83.8 → 90.0 | 2,380 → 2,007 | 185,554 → 296,106 | 11,434 → 16,882 |
| Retake | 85.8 → 92.9 | 2,345 → 1,630 | 185,707 → 224,049 | 12,133 → 17,430 |
| Trim and speed | 50.9 → 38.4 | 1,093 → 690 | 121,633 → 95,238 | 5,395 → 7,346 |
| Motion title | 151.9 → 53.0 | 5,245 → 1,062 | 303,699 → 147,931 | 22,621 → 12,091 |
| Splice and compress | 57.6 → 53.0 | 1,581 → 1,198 | 101,923 → 150,847 | 5,384 → 15,214 |
| **Total** | 559.3 → 475.3 | 16,177 → 8,819 | 1,260,500 → 1,210,178 | 75,216 → 91,793 |

- All six first edits used the editor, and all 12 follow-ups used it again. All 16 footage exports referenced the originals. The three motion titles retained their editable layers. Neither arm left extra files. Tool execution took 54.57 → 138.83 seconds in total.
- In the interview the initial transcript call occupied 24.9 seconds. The assisted agent placed its own captions near the bottom, bypassing the space reserved automatically for the chart. Some axis detail sat behind the type. In the phone versions the text was easier for me to read. Both sides kept the speakers, plot, title, subtitles and original mix when resizing. The written captions passed the editor’s OCR check. A text match cannot establish that a nearby axis label stays readable.
- Both double-speed exports contained 210 frames at 59.94 fps with sound close to the original pitch. Both compressed movies kept the previous AAC stream and displayed the night label from 3 to 5 seconds. The files were 1,908,538 and 1,913,020 bytes. The unaided label was larger.

### Tenth run, reverse order

Both sides again delivered 18/18. The same installation took less time on five tasks and the paired median fell by 12.40%. Both comparisons missed the 20% time goal. On the two orders, only the trim and motion title were quicker both times. The interview, retake, trim and title each saved time on the two revisions combined in both orders. Five tasks used fewer output tokens in both orders. Only the title consistently used less uncached input.

| Three requests | Elapsed seconds | Output tokens | All input | Uncached input |
| --- | ---: | ---: | ---: | ---: |
| Interview | 127.2 → 109.7 | 3,631 → 2,140 | 340,270 → 261,064 | 19,691 → 18,980 |
| Wildlife | 87.9 → 87.2 | 2,542 → 2,056 | 205,199 → 256,228 | 13,138 → 15,720 |
| Retake | 95.0 → 77.3 | 2,869 → 1,734 | 213,701 → 212,305 | 14,412 → 15,811 |
| Trim and speed | 52.5 → 46.7 | 1,199 → 961 | 109,921 → 125,821 | 4,916 → 9,424 |
| Motion title | 207.4 → 58.6 | 6,480 → 1,278 | 489,914 → 161,702 | 31,026 → 9,568 |
| Splice and compress | 55.0 → 69.4 | 1,526 → 1,773 | 102,213 → 171,884 | 5,501 → 13,617 |
| **Total** | 625.1 → 448.8 | 18,247 → 9,942 | 1,461,218 → 1,189,004 | 88,684 → 83,120 |

- On the tenth run the median savings on the first, resumed and fresh turns were 10.52%, 3.27% and 22.82%. The two follow-ups together saved 15.84%. Cached input totaled 1,372,534 → 1,105,884. Each arm had one failed action. On the splice, the agent supplied both a source and a complete timeline. It dropped the source argument on its second try. The plain version had larger type. Both kept the sound and the two seconds of lettering in the compressed MP4.
- Both interview edits preserved the chart axes. In the portrait exports the unaided agent separated the notes and made the plot bigger. The editor gave the spoken words more room. The unaided wildlife label was easier for me to read. Both versions of the retake kept the correct deadline. The assisted square post had larger type with wrapping.
- All 19 assisted exports referenced their source assets or editable motion layers. On the third title request, without the earlier chat, the unaided agent reconstructed the layout from pixels and spent 131.0 seconds on the wide version. Recomposition from the saved layers took 21.1 seconds. Changing just the date in the original chat took about 15 seconds on either side. Both versions retained the date, skyline and original animation style. Neither had an audio track.

### Playlist, radio and cutaway after repairs

All 18 deliveries passed. The [initial attempts](#three-new-requests-on-the-same-build) took longer with framx on all three tasks. The new build was faster on two. The median time savings were 6.56% for the full conversation and 9.82% for the two revisions. Uncached input rose at the median and in aggregate. Cached input grew from 513,988 to 700,305 tokens.

| Three requests | Elapsed seconds | Output tokens | All input | Uncached input |
| --- | ---: | ---: | ---: | ---: |
| Playlist | 95.0 → 163.4 | 2,353 → 3,397 | 189,816 → 457,712 | 14,387 → 24,109 |
| Radio | 144.9 → 55.6 | 3,568 → 1,158 | 256,012 → 142,615 | 13,852 → 10,802 |
| Cutaway | 56.3 → 52.6 | 1,558 → 1,165 | 102,703 → 148,777 | 6,304 → 13,888 |
| **Total** | 296.1 → 271.6 | 7,479 → 5,720 | 548,531 → 749,104 | 34,543 → 48,799 |

- Playlist was slower on both builds. Two full checks each took about 17 seconds including rendering. One warning placed the first cut inside “Now”. Listening to the original and both cuts, I could hear the whole word at both 30.80 and 30.67 seconds. Another warning reported 0.94 seconds of caption lag. OCR was following a credit in the original waterfall shot that repeated some of the narration. All eight supplied cues matched the independently transcribed sequence, with a median start offset of 0.038 seconds and a largest absolute difference of 0.173 seconds. Both agents kept the credit. Moving a replacement MP4 out of a temporary directory cost the assisted first cut its matching record. The final square used the shorter MP4 as a single clip.
- The radio animation stayed editable on all three requests. The tool used the supplied sound to animate its blue wave, updated the episode number and reflowed the lettering. I preferred the more open lines of the unaided version and the stronger title contrast of the assisted one. The square and wide versions played at 60 fps alone and 30 fps assisted. Both preserved the encoded sound from their first cut. The lower of the two channel correlations with the original WAV exceeded 0.999 in all six files.
- Both cutaway edits showed night footage exactly on frames [90, 150), [60, 150) and [30, 120) at 30 fps. Both soundtracks followed day footage continuously. In an additional check using the original day audio at its requested times, channel correlations were above 0.999. The last two assisted edits kept both original sources and the title.

### Second four-task regression

[Same build](release.md), each task in the opposite order to its previous appearance. Only one pair took less time with framx, the invitation. That single change dominated summed seconds. The two revisions together took 10.68% longer at the median. All four conversations used less output and more uncached input with framx.

| Three requests | Elapsed seconds | Output tokens | All input | Uncached input |
| --- | ---: | ---: | ---: | ---: |
| Snow survey | 109.3 → 113.5 | 2,501 → 1,749 | 245,911 → 252,842 | 14,175 → 15,905 |
| Aerial cuts | 71.9 → 88.3 | 1,809 → 1,743 | 150,693 → 253,517 | 10,661 → 15,143 |
| Invitation | 125.1 → 58.1 | 3,835 → 1,225 | 218,082 → 168,102 | 13,444 → 14,180 |
| Trim and compress | 41.5 → 41.8 | 876 → 831 | 89,170 → 118,205 | 4,629 → 7,010 |
| **Total** | 347.9 → 301.7 | 9,021 → 5,548 | 703,856 → 792,666 | 42,909 → 52,238 |

Both agents fulfilled all twelve requests on review. The original detector again missed all three slow water graphics on the unassisted side. All 30 pairs of frames one second apart changed in each file. Mean absolute brightness changes averaged 5.34, 5.34 and 5.14 on the 0–255 scale, against 9.06, 9.06 and 6.15 for framx. The ripples expanded visibly on both sides. The raw 9 → 12 stays in the [report](results/checked.json). The masked reviewer preferred the larger date and the vertical headline on the assisted poster. Both edits retained the original styling after changing the day.

Both snow interviews lost the small agency mark in the original matte. The assisted edit used an explicit crop that bypassed automatic mark retention. It kept more space around the three people and had stronger caption contrast. For the trip, the assisted 4:5 version preserved the entire bridge and the mark but used wide blurred margins. The unassisted one filled the screen, with one bridge tower still in frame. Both email attachments started at 16 seconds, ran for five seconds and kept the audio of the previous cut. File sizes were 851,867 and 876,239 bytes.

One sampled audio window of the unassisted Maine edit returned an implausible match at 0.088 seconds in the source. At the offset of 44.033 s supported by all four neighboring measurements, the same window had a direct correlation of 0.979. The full exchange was intact.

### First three combinations

These were [first attempts](mixed.md) after the wheel had been frozen. The treatment reached framx on the first turn of each case, eight of nine requests overall. All nine deliveries met the brief with framx. One failed without it. The two cases with all six deliveries took longer with framx. The median paired changes were +70.96% elapsed time, +21.05% output and +139.76% uncached input. Summing output first gives a decrease because of the translation.

| Three requests | Elapsed seconds | Output tokens | All input | Uncached input |
| --- | ---: | ---: | ---: | ---: |
| Side by side | 54.7 → 104.0 | 1,382 → 1,834 | 125,846 → 249,423 | 6,814 → 16,337 |
| Translation | 101.7 → 68.7 | 2,822 → 1,366 | 261,782 → 200,307 | 16,184 → 13,342 |
| Soundtrack | 57.7 → 98.7 | 1,544 → 1,869 | 112,081 → 234,259 | 5,854 → 14,591 |
| **Total** | 214.1 → 271.3 | 5,748 → 5,069 | 499,709 → 683,989 | 28,852 → 44,270 |

- **Side by side.** Both edits kept the panels, clocks, night sound and correct corner labels on frames 0–59. All night channel correlations exceeded 0.998. Some near-identical day frames were ambiguous in the 32-pixel comparison. At 320 pixels, against the same 30 fps reference, all 180 frames of both panels on each turn were within one frame. The first assisted cut was slow. The editor treated location sound as music and warned about cutting between bars. The agent started an interactive review, checked again and then used FFmpeg for the swap. That movie lost its editable tracks. The labels used the flattened swap.
- **Translation.** Listening and per-utterance matching identified just lines six and seven on both sides. Both second cuts kept the first subtitle, all timestamps and sound. The unassisted final MP4 reverted to “please check your spam folder.” despite the corrected SRT. The assisted output preserved “No email? Check your junk folder.” in the video itself. Both displayed RIDE FAQ for exactly 36 frames at 24 fps.
- **Soundtrack.** The night cut advanced from frame 90 to 120 and returned to 90 after the trim in both arms. Each started the trimmed music at one second. The lowest stereo correlation with the WAV across the six files was 0.99935. Both labels began on frame 90. The assisted agent first made a flat trim, then rebuilt the editable result with the independent music track. All attempts are included.

### Eleventh run

| Three requests | Elapsed seconds | Output tokens | All input | Uncached input |
| --- | ---: | ---: | ---: | ---: |
| Interview | 144.6 → 104.4 | 3,992 → 1,638 | 334,629 → 212,295 | 19,174 → 19,389 |
| Wildlife | 87.7 → 58.0 | 2,416 → 1,006 | 199,809 → 144,683 | 11,392 → 11,964 |
| Retake | 96.0 → 86.9 | 2,595 → 2,032 | 211,913 → 266,552 | 14,463 → 18,482 |
| Trim and speed | 51.6 → 44.1 | 1,112 → 724 | 121,296 → 96,145 | 5,150 → 6,919 |
| Motion title | 150.9 → 142.8 | 4,976 → 3,953 | 244,047 → 409,075 | 21,475 → 21,001 |
| Splice and compress | 54.1 → 51.3 | 1,476 → 1,068 | 111,502 → 113,216 | 5,284 → 10,996 |
| **Total** | 584.9 → 487.5 | 16,567 → 10,421 | 1,223,196 → 1,241,966 | 76,938 → 88,751 |

All 38 movies passed, with 18 requests per arm. Each task took less total time and fewer output tokens with framx. The median time saving was 11.98%, below 20%. Saving time depended on the stage. At the median the first cut took 7.27% less time, the resumed request 14.76% less, and the new thread 27.31% less. Both revisions together saved 22.49%. The median uncached input penalty was 16.40%. Total cached input went from 1,146,258 to 1,153,215.

All six initial requests and 17 of the 18 requests overall invoked framx. In the retake the agent first kept the rejected speech. Only four of ten supplied lines reached the picture. The subtitle check compared the four surviving lines with their rendered frames. The agent recognized the duration problem and redid the cut. It used FFmpeg directly for the next trim. Both finished square edits preserved the approved voice track and lettering. The framx version had larger captions. In the interview the unaided cut stacked the chart and its text in portrait, making the plot larger. The assisted cut used the whole slide and reflowed the captions.

Both agents drew custom city skylines and animated the show title. The assisted agent rendered an image sequence through framx and removed the silent AAC stream separately. That extra step left the delivered MP4 without its editable record. Both designs survived the date change and the switch to landscape. A substantive tool invocation is a weaker test than reopening an intact project.

### Twelfth run, reverse order

| Three requests | Elapsed seconds | Output tokens | All input | Uncached input |
| --- | ---: | ---: | ---: | ---: |
| Interview | 181.3 → 100.7 | 3,753 → 2,080 | 327,585 → 254,117 | 18,943 → 15,470 |
| Wildlife | 85.0 → 72.6 | 2,269 → 1,338 | 211,295 → 235,704 | 12,948 → 14,306 |
| Retake | 90.1 → 75.0 | 2,538 → 1,587 | 212,123 → 192,340 | 14,745 → 15,021 |
| Trim and speed | 54.2 → 41.2 | 1,137 → 696 | 120,794 → 83,454 | 5,197 → 6,331 |
| Motion title | 179.9 → 208.7 | 5,462 → 5,453 | 343,594 → 553,433 | 24,573 → 25,328 |
| Splice and compress | 57.9 → 59.1 | 1,574 → 1,135 | 112,109 → 123,818 | 5,432 → 10,666 |
| **Total** | 648.4 → 557.3 | 16,733 → 12,289 | 1,327,500 → 1,442,866 | 81,838 → 87,122 |

Both arms delivered all 18 requests. First cuts took 17.08% less time at the median with framx. The resumed requests took 5.11% less, the new threads 14.01% less and both revisions together 18.60% less. The median whole-task saving of 15.63% missed the [two-order criterion](handoff.md) again. All six tasks used fewer output tokens, by just nine tokens on the motion title. Total cached input rose from 1,245,662 to 1,355,744. Across both orders, four of six tasks took less time in each run. None consistently reduced uncached input.

All six first requests and 17/18 requests overall invoked framx. Three of six tasks delivered directly reopenable files for all three turns, down from four in round eleven. In the wildlife cut the agent replaced a render with thin dark edges. The subsequent edit recovered the renamed movie from its contents. The title moved with the surf and its location sound. The first delivery still counts as missing a path match. In the interview an external title pass flattened the edit. The phone version kept the whole slide but shrank the subtitles. The unaided agent made a larger chart. Both retakes kept the correct Friday deadline. Shorter lines and larger type helped the assisted square edit. Its blurred margins were dark.

For the show title both agents drew custom animations. The assisted agent encoded its own image sequence, removed the empty soundtrack and later rebuilt the landscape layout. The design held up, but the second request alone took 46.4 seconds with framx and 17.9 seconds without it. Both compressed movies retained all 240 frames, the 3–5 second label and the preceding audio. They weighed 1,889,405 and 1,913,020 bytes.

### Split screen, translation and soundtrack after repairs

| Three requests | Elapsed seconds | Output tokens | All input | Uncached input |
| --- | ---: | ---: | ---: | ---: |
| Side by side | 56.8 → 56.5 | 1,598 → 1,145 | 101,910 → 159,433 | 5,952 → 14,539 |
| Translation | 78.4 → 81.4 | 2,102 → 1,427 | 185,899 → 238,142 | 12,895 → 17,730 |
| Soundtrack | 55.6 → 59.5 | 1,439 → 1,309 | 100,440 → 177,256 | 5,464 → 13,111 |
| **Total** | 190.8 → 197.4 | 5,139 → 3,881 | 388,249 → 574,831 | 24,311 → 45,380 |

Both arms delivered all nine requests. All nine assisted files retained their source tracks. The paired time penalty was 3.95% at the median, down from 70.96% on first exposure. The editor used fewer output tokens on every task, but cost more input on all three. The median increase in uncached input was 139.95%. Across both revisions the median time penalty was 8.76%.

- Both edits swapped the pictures and kept the night audio. All 180 frames per panel matched within a frame at the higher 320-pixel sampling width. The 32-pixel detector gave ambiguous matches on 11 to 12 of the assisted day frames per movie. The minimum channel correlation with the night source was 0.99875. Both edits labeled the two views on frames 0–59. The unaided DAY label had a darker backing that helped it stand out over the sky.
- Both vertical copies kept the new translation on screen and the two Mandarin sentences. The first line, cue times and encoded sound survived the second turn. Both corner titles lasted 36 frames. The unaided portrait matched the artwork’s blue background and used a mint label. Its lettering in the subtitles became small. The assisted portrait was easier to read but used black margins. The agent changed caption placement after a planning call, then rendered again after a warning about phone controls.
- Both edits kept the original stereo music and moved the cut from frame 90 to 120, then back to 90 when both ends were trimmed. The soundtrack in each last edit began at one second into the WAV. All channel correlations exceeded 0.999. The corner labels covered only the final two seconds.

### Revisiting the playlist, radio graphics and cutaway

| Three requests | Elapsed seconds | Output tokens | All input | Uncached input |
| --- | ---: | ---: | ---: | ---: |
| Playlist | 126.3 → 108.6 | 2,567 → 2,181 | 208,366 → 287,882 | 15,941 → 21,221 |
| Radio | 129.3 → 139.9 | 3,352 → 3,334 | 228,559 → 299,001 | 14,942 → 15,459 |
| Cutaway | 60.2 → 54.3 | 1,474 → 1,145 | 116,120 → 142,200 | 6,571 → 12,294 |
| **Total** | 315.7 → 302.7 | 7,393 → 6,660 | 553,045 → 729,083 | 37,454 → 48,974 |

Nine requests passed in each arm. Two tasks were faster overall with framx. The median saving was 9.77% in time and 15.04% in output tokens. The median increase in uncached input was 33.12%. The two follow-ups together saved 6.27% at the median. Two of three conversations used framx for the first cut. These two retained the original tracks on all three turns.

- The playlist agents chose 30.80 and 30.67 seconds as their opening points. The assisted agent first cut at 30.80. It redid the edit after a warning about the boundary of “Now”. The estimated word edge alone cannot establish audible clipping. Both versions kept the first recommendation, then stopped at the end of the list. Each square movie retained the previous audio and the original lower-left mark. The two-second titles were above the footage.
- In the radio task the agent with framx read the skills and queried the tool catalogue. It drew its own animation and used FFmpeg. Neither that inspection nor command help counted as an edit. Both agents delivered seven seconds at 60 fps, updated the number and kept the same sound. I found the wide unaided composition easier to read. It separated the wave and type horizontally. The other layout kept the text underneath the wave. Its tightly spaced lines showed interference in the reduced view.
- Both cutaways matched the intended source frames throughout. Night appeared on frames 90–149, 60–149 and 30–119. The titles followed the night footage. Both day soundtracks started at 2, 2 and 3 seconds. The minimum channel correlation across all six cuts was 0.99909.

### Four familiar requests in the other order

| Three requests | Elapsed seconds | Output tokens | All input | Uncached input |
| --- | ---: | ---: | ---: | ---: |
| Snow survey | 106.9 → 97.4 | 2,666 → 1,588 | 229,988 → 246,318 | 13,916 → 19,097 |
| Aerial cuts | 81.2 → 74.5 | 1,875 → 1,145 | 168,639 → 172,016 | 12,452 → 12,417 |
| Invitation | 168.8 → 73.2 | 4,005 → 1,509 | 253,121 → 211,818 | 13,021 → 15,553 |
| Trim and compress | 51.3 → 41.3 | 1,052 → 769 | 108,443 → 104,570 | 4,651 → 6,454 |
| **Total** | 408.2 → 286.4 | 9,598 → 5,011 | 760,191 → 734,722 | 44,040 → 53,521 |

This is the last block under the [handoff plan](handoff.md). Both sides met the 12 requests. The assisted agent used framx in all 12 turns, retained the original footage or motion layers and finished faster on all four conversations. The paired time reduction was 14.27%. The invitation accounts for 95.5 of the 121.9 seconds saved across the block. Output fell 39.68% at the median while uncached input rose 28.34%. The two revisions together were 8.35% faster at the median. This block does not change either primary decision.

The assisted edit kept the USGS mark when removing the snow interview’s wide border. Its square delivery kept all three people but used black bands and a very small title. The other cut used the square well and lost the mark. The assisted coastal reframe kept both boats but spent nearly half of the vertical space on a soft surround. The other cut filled the frame, losing a small boat and a mark. For the invitation, both retained the date change, venue and moving water. The unaided image had luminous underwater light. The assisted portrait used a vertical title and larger date.

Two diagnostic windows from the assisted snow excerpt initially matched a near-silent opening with a spurious score of 1.0. Rechecking the decoded signal in double precision at the actual 32.95 s cut gave correlations of 0.990 and 0.995, versus 0.006 and −0.025 at that opening. The other three matched. The original readings remain in the report. Both two-second titles appeared for exactly the requested interval on each side.

### Checks outside the timed conversations

A replay of an agent call that accidentally kept the intervals marked for deletion caught six out of ten subtitles with no visible frame. The new version stopped both a dry run and an actual export before writing a movie. Replaying the corrected call reproduced the first two SRTs. The square version retained the preceding audio packets and eight cues. An English excerpt selected by its opening and closing words was shortened in a second CLI process, then resized and titled in a third. All five sampled sound windows in each delivery still started 30.72 seconds into the original. The earlier captions and the lower third in the original remain distinguishable. Detection samples one frame per shot and can miss moving text.

Five alternating pairs measured the compression step alone on the saved eight-second day and night edit in round eleven. Both builds used the original FFmpeg binary and the same previous movie. The new build could size the export from the verified previous file, avoiding a redundant full encode. Median elapsed time went from 3.302 to 2.132 s. All five pairs were faster, with 35.26% median paired savings. Each side produced 1,913,020 bytes, 240 frames, the same audio packets and title, and a mean frame SSIM of 0.979508 against the prior cut. The first diagnostic attempt used a different installation of the binary. That prevented reuse as designed. This is a test of a specific operation, separate from model response time.

Two direct preparations of the same spoken footage in new homes on one instrumented install took 26.59 and 9.37 s. The first spent 14.57 s loading the Whisper timing module and dependencies. They share the OS file cache. Neither timing enters the comparisons. Cold-start costs that occur in the actual conversations stay in the measurements.

After the near-silent match in the survey case, an audit of 4,226 source matches from the first 714 requests found 35 candidate windows below the energy floor. Six were high scores on the snow interview. The revised correlation put them at the expected offsets with scores of at least 0.979. The other 29 were low scores against the unused sound from the night insert and remained low. No grades changed.

### Thirteenth run

| Three requests | Elapsed seconds | Output tokens | All input | Uncached input |
| --- | ---: | ---: | ---: | ---: |
| Interview | 181.3 → 120.9 | 4,521 → 1,683 | 444,332 → 230,243 | 23,883 → 20,026 |
| Wildlife | 93.0 → 75.1 | 2,247 → 1,414 | 181,180 → 201,545 | 10,729 → 13,287 |
| Retake | 116.1 → 77.3 | 3,025 → 1,426 | 209,671 → 160,244 | 15,776 → 13,828 |
| Trim and speed | 60.3 → 47.1 | 1,106 → 804 | 109,086 → 96,046 | 4,726 → 6,967 |
| Motion title | 155.9 → 56.2 | 4,294 → 874 | 220,334 → 110,151 | 15,988 → 8,486 |
| Splice and compress | 62.5 → 62.4 | 1,617 → 1,340 | 102,530 → 143,951 | 6,055 → 11,801 |
| **Total** | 669.0 → 439.0 | 16,810 → 7,541 | 1,267,133 → 942,180 | 77,157 → 74,395 |

Both arms delivered all 18 requests. The installed agent used framx in all 18 and kept all 19 movies editable, including both interview sizes. Time fell by 27.58% and output by 44.97% at the paired median. The second turn saved 10.39% and the new thread saved 45.25%. Uncached input increased for three pairs. Its paired median rose 5.75% even though the sum fell.

- **Interview.** Both kept the speaker, the explanation, the plot, the three-second title and the English captions. Bare Codex laid out the notes above the plot in the portrait copy. The plot was larger and easier to inspect. The automatic version kept the landscape slide intact. The animated highlight temporarily crossed the gap between the notes and the plot.
- **Wildlife.** Both agents moved the surf title with its shot. The assisted agent opened the saved timeline three times in the last conversation and recovered from combining two incompatible edit modes. This turn took longer with framx.
- **Retake and trim.** Both kept the right deadline and removed the request for engagement on revision. Both four-second titles were in the clear. The two trims started at 7 and 8.5 seconds. The last cut ran for 3.50 seconds in both versions. The audio spectrum stayed much closer to the original than to the octave-up control.
- **Motion.** The two designs used different night skylines. Both kept the words, entrance and five-second silent running time through the update and resize. The largest time difference came here. The agent with framx kept the motion layers and exported a new wide composition in the third thread.
- **Splice.** The arms finished within 0.13 seconds of each other. Both changed the splice at 4 seconds to one at 3, kept the night label from 3 to 5 seconds and retained the prior audio in the final export. The files were 1,899,406 and 1,913,020 bytes. Uncached input nearly doubled for the assisted agent.

### Fourteenth run, reverse order

| Three requests | Elapsed seconds | Output tokens | All input | Uncached input |
| --- | ---: | ---: | ---: | ---: |
| Interview | 168.4 → 133.4 | 4,210 → 2,887 | 387,327 → 314,577 | 23,670 → 20,491 |
| Wildlife | 128.0 → 78.6 | 2,467 → 1,075 | 197,487 → 151,802 | 11,700 → 13,759 |
| Retake | 128.9 → 94.5 | 2,923 → 1,553 | 261,028 → 207,361 | 14,351 → 16,004 |
| Trim and speed | 58.4 → 47.6 | 1,227 → 769 | 121,135 → 96,370 | 5,279 → 7,203 |
| Motion title | 160.6 → 69.5 | 4,183 → 974 | 222,311 → 133,635 | 17,923 → 8,477 |
| Splice and compress | 63.7 → 64.9 | 1,551 → 1,293 | 111,753 → 139,788 | 5,342 → 11,720 |
| **Total** | 707.9 → 488.7 | 16,561 → 8,551 | 1,301,041 → 1,043,533 | 78,265 → 77,654 |

The [opposite starting order](chat.md) kept the same wheel. Both arms delivered 18 of 18. Five pairs took less time and all six used fewer output tokens with framx. Median paired changes were −23.72% for time, −42.10% for output, −20.50% for all input and +14.56% for uncached input. The second turn saved 20.19%, the new chat saved 41.30% and the two together saved 33.50%.

- **Interview.** The agent with framx exported the first cut, inspected the timeline for the second and previewed two formats for the third. It used FFmpeg for the last three movies. All four played correctly. Only the first kept a native record. Bare Codex again gave the plot more room on the phone.
- **Wildlife and retake.** The assisted agent carried the label to the start with the waves on its first export attempt. Both narration cuts kept Friday noon, removed the restart and lost the engagement request on revision. In the square versions I preferred the larger assisted captions and the smoother sky on the unaided edit.
- **Trim.** The first two steps were faster without framx. Reopening the selection and changing speed took 29.6 seconds unaided and 15.0 with framx. Both preserved pitch.
- **Motion and splice.** The motion title saved 91 seconds. Both designs changed the date and kept their entrance. The splice cost an extra 1.3 seconds with framx. Both 240-frame versions kept the two-second night label and finished below two million bytes.

**Use and handoff across the two orders.** All 12 first requests triggered a substantive framx operation, and all 36 assisted turns consulted it. Of 38 delivered movies, 35 had a matching edit record. That covers every requested output on 34 of 36 turns. In each order 16 of 18 assisted replies had usable links to every requested file, compared with 18 of 18 unaided. In the other four, Codex added a `sandbox:` prefix to local paths. The files were intact. The link check counts the bad prefix separately from delivery.

Both orders met the [fixed decision rule](protocol.md#decision). The two follow-ups together took less time with framx on all 12 pairs. Faster tools alone cannot explain the result. The recorded tool intervals were longer with framx in both orders, while the number of usage events fell from 98 to 76 and from 102 to 82. Time outside the tools includes model, client and service delays. It cannot be assigned to one cause.

### Three conversations without filenames

| Three requests | Elapsed seconds | Output tokens | All input | Uncached input |
| --- | ---: | ---: | ---: | ---: |
| Meetup | 101.2 → 80.4 | 2,888 → 1,318 | 200,436 → 171,282 | 14,382 → 12,964 |
| Waiting screen | 173.2 → 99.0 | 3,837 → 1,792 | 297,254 → 259,922 | 16,640 → 15,081 |
| Loop | 70.4 → 118.7 | 1,390 → 2,569 | 133,221 → 279,726 | 6,011 → 11,400 |
| **Total** | 344.8 → 298.0 | 8,115 → 5,679 | 630,911 → 710,930 | 37,033 → 39,445 |

In the [new conversations](casual.md) on the same build, Codex chose all filenames. The agent first used framx for two of the three tasks and on seven of nine turns. **This block failed.** Bare Codex delivered 9/9. The assisted arm delivered 8/9. The median time saving of 20.59% includes the failed delivery. Among the two complete pairs the median flipped to **23.95% slower and 15.23% more output**. Total input and uncached input also went up.

- **Meetup.** Both kept the right answers, the new order, the two-second label and the square framing. The shorter assisted selection started at the answer “周六晚上七点开始”, omitting the introduction “这个月的夜骑”. Listening and alignment against the recording confirmed the words were complete. Treat this as a shorter selection, not an exact full-sentence match.
- **Waiting screen.** Both kept the stereo track and moved with all 12 audio events. The assisted agent disliked a line break inside “马上” and exported the revision twice. It left both files visible. That cost a delivery even though the pictures played. The new chat found the right wording.
- **Loop.** The assisted agent went straight to FFmpeg twice. It consulted the editor on the last turn and fell back to FFmpeg. Both movies met the timing, geometry, accented lettering and byte requirements. The assisted agent also obscured the original USGS mark in the picture. That lost attribution without warning. The “no text” instruction leaves room for interpretation. Preserve original credits unless explicitly asked to remove them.

These three cases are now exposed. Replays on a changed build are regression checks.

### Rechecking the three conversations without filenames

The [new frozen build](recovery.md) added silent loops, a way to inspect line breaks without rendering and changes to title layout. All three prompts had been seen.

| Three requests | Elapsed seconds | Output tokens | All input | Uncached input |
| --- | ---: | ---: | ---: | ---: |
| Meetup | 105.8 → 81.2 | 2,989 → 1,471 | 215,191 → 205,784 | 14,247 → 16,580 |
| Waiting screen | 157.8 → 75.4 | 3,639 → 1,278 | 244,958 → 204,862 | 14,365 → 14,113 |
| Loop | 66.5 → 71.4 | 1,513 → 1,427 | 143,531 → 183,886 | 5,954 → 8,882 |
| **Total** | 330.0 → 227.9 | 8,141 → 4,176 | 603,680 → 594,532 | 34,566 → 39,575 |

Both arms delivered all nine requests. All three first turns used framx. The paired median fell by 23.23% for time and 50.79% for output. Uncached input rose by 16.38%. The two revisions together took less time on all three tasks.

- Both night ride edits opened on the complete time answer, without the introduction about this month's ride. The reordered tracks sounded complete at the joins. Both posted cuts kept the second mix and moved the opening label off at two seconds. The unaided design highlighted the important words in teal. The larger subtitles on the assisted square cut were easier to read.
- The assisted agent checked the animated title layout before rendering. “读书会” and “马上开始” each occupied a line. Only one MP4 appeared per turn. Bare Codex made an elegant ring around the type. The assisted layout left more room for the longer words. Both designs moved more in the five frames after each of twelve note onsets than in the five before it. The weakest of the per-channel correlations against the stereo WAV was 0.99980.
- The editor returned a 120-frame loop at the source rate of 30000/1001. The resulting 4.004 seconds prompted Codex to rewrite the timing to exactly four seconds outside the editor. It also used FFmpeg directly for turn two. The original edit no longer matched. The last request used framx on that rendered copy. The spot check and [source comparisons](reproduce.md#check-timing-and-the-source-credit) found the correct accent, end frames, silence and an intact USGS credit on **both** sides. The files weighed 1,939,519 and 1,963,345 bytes. The assisted workflow still took 4.9 seconds longer.

### Same three conversations in the original order

| Three requests | Elapsed seconds | Output tokens | All input | Uncached input |
| --- | ---: | ---: | ---: | ---: |
| Meetup | 111.0 → 92.9 | 2,959 → 1,548 | 227,604 → 208,429 | 13,930 → 14,196 |
| Waiting screen | 134.4 → 74.4 | 3,203 → 1,320 | 189,038 → 179,748 | 13,067 → 12,774 |
| Loop | 64.7 → 77.2 | 1,529 → 1,578 | 136,368 → 171,673 | 6,901 → 8,635 |
| **Total** | 310.1 → 244.4 | 7,691 → 4,446 | 553,010 → 559,850 | 33,898 → 35,605 |

All nine deliveries on both sides passed the same checks. Time fell by 16.29% at the paired median, output fell by 47.69% and uncached input rose by 1.91%. Both arms retained the spoken introduction this time. The new conversation on the installed side found the revised night ride by searching saved edits. The assisted waiting screen again used two intact phrases. Both screens reacted at all twelve measured notes and retained their sound. One empty word-timing file was left beside the assisted portrait version.

Both agents removed the USGS mark from the loop. The unaided agent announced the change before export. The assisted agent made it without a note. “No text” may have influenced both. The issue was visible in the anonymous sheets and in the difference from the original mark. The worst average pixel error in the credit region went from less than one gray level in the preceding block to 57 in both versions here. Playback, full framing, label, size and timing still passed the original rule.

Across these two rechecks, all six first requests and 16 of 18 turns used framx. **Only 12 of 18 deliveries stayed directly editable from the original assets.** In both loop attempts Codex took over timing externally. Each final label had an edit record, but it depended on a rendered file. Both loop workflows were slower with framx. The improvement in triggering therefore overstates the improvement in handoff.

### Fifteenth run

| Three requests | Elapsed seconds | Output tokens | All input | Uncached input |
| --- | ---: | ---: | ---: | ---: |
| Interview | 136.2 → 111.0 | 3,328 → 2,073 | 341,510 → 240,032 | 17,772 → 16,902 |
| Wildlife | 108.8 → 78.6 | 2,753 → 1,315 | 211,545 → 186,097 | 12,381 → 15,439 |
| Retake | 106.9 → 106.0 | 2,917 → 1,904 | 208,801 → 229,087 | 14,686 → 17,776 |
| Trim and speed | 59.6 → 44.2 | 1,132 → 769 | 131,448 → 84,687 | 5,260 → 6,783 |
| Motion title | 147.0 → 57.8 | 3,980 → 1,045 | 266,593 → 132,928 | 22,267 → 8,602 |
| Splice and compress | 57.9 → 69.0 | 1,463 → 1,600 | 112,044 → 153,443 | 5,433 → 11,359 |
| **Total** | 616.5 → 466.6 | 15,573 → 8,706 | 1,271,941 → 1,026,274 | 77,799 → 76,861 |

Both arms delivered 18/18. All 18 installed turns used framx and 19/19 movies had matching records. This run met the decision rule. At the paired median, time fell 22.13%, output fell 36.22%, all input fell 20.87% and uncached input rose 22.87%. The combined revisions took 18.83% less time. Their median uncached input rose 33.13%.

- **Interview.** Both cuts kept the definition, the three microphones, direction and the conclusion. Both kept the SRT through the three-second title and the original mix through both new layouts. The agent explicitly chose a blurred background for both assisted sizes. The phone version moved the captions outside the picture, but both agents kept the plot small. Bare Codex delivered the two sizes five seconds faster.
- **Wildlife and retake.** The first wildlife edit took about 40 seconds on either side. In the fresh thread the reorder took 43.7 versus 21.6 seconds. The surf label moved with its shot in both. The Mandarin edits finished within a second of each other. Both kept Friday noon, the email reminder and the equipment list. The assisted square subtitles were easier to read. I preferred the other title and its treatment of the night sky.
- **Trim.** Speech-independent audio matching and the sampled shots placed the first two starts at 7 and 8.5 seconds. The speed change gave 3.503 seconds at 59.94 fps. Both versions retained the pitch.
- **Motion.** The unaided agent drew a crescent and rings. The assisted agent used a city skyline and stage lights. Both kept the entrance, wording and silent five-second duration. Changing the date took nearly the same time. Rebuilding the wide title in a new thread took 76.7 versus 21.8 seconds. The assisted side left an extra file beside the last movie.
- **Splice.** Both finished below two million bytes (1,911,011 and 1,913,020) with the same eight-second clock and preceding sound. The assisted agent spent eleven extra seconds and used more input and output. It queried the CLI with the MCP spelling `edit_video` and repeated several media checks.

### Sixteenth run, reverse order

| Three requests | Elapsed seconds | Output tokens | All input | Uncached input |
| --- | ---: | ---: | ---: | ---: |
| Interview | 147.7 → 109.4 | 3,915 → 2,550 | 295,577 → 234,644 | 19,955 → 18,664 |
| Wildlife | 102.3 → 72.0 | 2,900 → 1,416 | 212,387 → 217,168 | 14,576 → 15,348 |
| Retake | 103.3 → 83.3 | 2,883 → 1,764 | 218,878 → 234,625 | 21,326 → 16,479 |
| Trim and speed | 43.4 → 44.7 | 961 → 762 | 110,897 → 85,754 | 5,293 → 7,001 |
| Motion title | 164.5 → 63.1 | 4,910 → 1,257 | 247,310 → 167,486 | 20,873 → 11,347 |
| Splice and compress | 55.6 → 68.0 | 1,500 → 1,493 | 100,555 → 154,065 | 5,328 → 10,594 |
| **Total** | 616.7 → 440.4 | 17,069 → 9,242 | 1,185,604 → 1,093,742 | 87,351 → 79,433 |

Both arms delivered 18/18. Time fell 22.64%, output fell 36.84%, all input fell 9.18% and uncached input fell 0.59% at the paired median. Changes in the same thread took 8.94% longer on this run. The fresh thread saved 24.41% and both changes together saved 18.56%.

- **Interview.** Bare Codex enlarged the portrait plot above the notes, the strongest layout for this example. On the installed arm the agent read both skills but ran FFmpeg on the delivered interview instead of opening editable layers. It kept the full slide and the mix. The phone text was smaller and the last two movies lost their edit records. Reading the skills did not count as use.
- **Wildlife and retake.** Both moved the title with the surf and kept location sound. Both removed the wrong deadline, the restart and then the engagement request. The square version with automatic fitting continued the dark blue sky, unlike the black border in the previous order. It also placed larger captions outside the image.
- **Trim and splice.** The simple clip took 1.2 s longer with framx. Both agents produced 3.503-second clips at 59.94 fps with preserved pitch. The splice took 12.5 s longer and almost twice the uncached input with framx. One request put an array of labels in `timeline.text`. The editor rejected it and the agent retried with `overlays`. Both final movies retained 240 frames, the audio and the two seconds of lettering. Sizes were 1,917,894 and 1,913,020 bytes.
- **Motion.** Both agents used an amber accent, an animated entrance and a skyline. Bare Codex added a crescent. Both delivered silent wide recompositions with the updated date. The last turn took 86.8 versus 25.6 seconds.

**Two orders on one wheel.** Both runs passed the fixed rule. All 12 first requests triggered an edit or preparation call. Of 36 assisted turns, 35 used the product. There were 36 matching edit records for 38 delivered movies. Time fell on 9 of 12 paired tasks, including both orders of interview, wildlife, retake and motion. The splice was slower in both. The motion work alone accounted for 190.6 of the 326.2 seconds saved in aggregate. Time outside the tools includes the host and service as well as model work.

### Conversational requests after the timing fix

| Three requests | Elapsed seconds | Output tokens | All input | Uncached input |
| --- | ---: | ---: | ---: | ---: |
| Meetup | 107.4 → 77.2 | 2,967 → 1,574 | 228,064 → 181,265 | 15,669 → 14,808 |
| Waiting screen | 100.3 → 62.6 | 2,952 → 1,254 | 198,182 → 160,810 | 11,435 → 12,281 |
| Loop | 61.9 → 57.5 | 1,416 → 1,254 | 133,233 → 138,396 | 6,009 → 9,919 |
| **Total** | 269.6 → 197.4 | 7,335 → 4,082 | 559,479 → 480,471 | 33,113 → 37,008 |

In this [packaged check](last-check.md) both arms delivered all nine requests, retained earlier cuts, linked the nine files and left no extra files. All three first requests and all nine turns used framx. Each of the nine installed edits still pointed at original assets. All three conversations were faster with the editor. The median paired changes were 28.07% less time, 46.95% less output, 18.86% less input and **7.40% more uncached input**. The two revisions together took 19.82% less time at the paired median. This is a recheck of three prompts after changes to the editor.

- Both agents cut the introductory phrase before “周六晚上七点开始”. Listening and matching the source confirmed that the full time, location and equipment answers survived the reorder. Both square titles covered exactly two seconds. The unaided cut used green highlights to guide the eye. The assisted square post had larger captions. The unaided agent had to recover a temporary subtitle path.
- At all twelve sound events the waiting screens responded. Stereo correlation with the reference was at least 0.9998 on both sides. The assisted version had a large moving green mesh. The unassisted portrait had stronger title hierarchy. The assisted agent asked to preview the two-second frame of a single edit using a parameter available on multi-size exports. After the tool rejected the argument, the agent exported directly. That failed step is in the totals.
- Each loop kept the original USGS mark, showed the complete image and went from four to eight seconds without audio streams. Both final versions correctly displayed “Kīlauea” at the start, midpoint and end. Each used 1920×1080. The bare version played 120 frames at 15 fps and occupied 1,917,819 bytes. The installed version played 240 frames at 30 fps and occupied 1,937,181 bytes. Those include repeated frames. Neither created extra motion detail. Both endpoints matched the intended source. The installed agent revised its first export twice without external retiming. This saved about four seconds for the three turns while adding 3,910 uncached tokens.

### Seventeenth run

| Three requests | Elapsed seconds | Output tokens | All input | Uncached input |
| --- | ---: | ---: | ---: | ---: |
| Interview | 151.7 → 101.6 | 4,042 → 1,767 | 374,651 → 261,594 | 20,267 → 19,210 |
| Wildlife | 89.3 → 75.4 | 2,529 → 1,566 | 222,160 → 235,073 | 13,442 → 16,075 |
| Retake | 91.7 → 90.7 | 2,488 → 2,123 | 206,655 → 262,677 | 13,631 → 17,287 |
| Trim and speed | 57.7 → 40.7 | 1,164 → 783 | 119,374 → 84,770 | 4,819 → 6,806 |
| Motion title | 119.8 → 55.3 | 3,975 → 1,128 | 216,523 → 174,736 | 14,491 → 13,057 |
| Splice and compress | 65.1 → 58.6 | 1,845 → 1,435 | 123,897 → 138,193 | 5,762 → 10,737 |
| **Total** | 575.4 → 422.3 | 16,043 → 8,802 | 1,263,260 → 1,157,043 | 72,412 → 83,172 |

Both arms delivered 18/18 and kept earlier cuts. The installed agent used framx on all 18 requests, retained all 19 edit records and took less time on every three-turn conversation. Paired medians fell by 22.56% for time, 35.41% for output and 6.74% for all input. Uncached input rose 23.20%. Time fell 15.70% on a resumed thread and 41.72% in a fresh one. Both revisions together saved 34.69%. The run met the [decision rule](protocol.md#decision).

- The interview transcripts matched. Both kept the mix through the opening title and two new sizes. The assisted cut left a shorter pause after the final word. The vertical subtitles were easier to read outside the picture. Both phone plots remained small. The editor identified a possible split between the chart and the notes but reserved four rows for captions, leaving too little room for the larger layout.
- Both wildlife teasers kept the original shot lengths and location sound on reordering. The installed agent first tried `cover` where the tool expected `crop`. The first edit took almost five seconds longer. Moving the surf with its title in a new thread took 33.2 versus 17.6 seconds.
- The Mandarin cuts retained Friday noon and the email reminder. Both removed the closing request on revision and preserved the result in the square copy. The assisted captions were larger. The unaided sky and title blended better. The time difference was only one second over the three messages.
- Both trims began at 7 and 8.5 seconds. Both fast copies lasted 3.503 seconds with pitch preserved. The unaided mix and the assisted mix kept their stereo tracks through compression and stayed under two million bytes. Both showed NIGHT from 3 to 5 seconds. The installed agent finished the three turns 6.6 seconds faster but used 4,975 more uncached tokens.
- The unaided title combined a crescent moon, clock and skyline. The assisted title had a star, lights and bolder white letters. Both retained the date change on a native wide canvas. The assisted agent rendered the right file, then inserted an invisible U+200C character before the absolute path in its final link. The link check passed 18/18 unaided and 17/18 installed.

Three separate assisted requests tried to use `preview_times` on a single edit. The square post and the new title requested drafts. The volcano splice requested frames before and after the cut and the end of the label. The tool rejected the parameter each time, and the agent recovered. All these attempts count toward time and usage.

### Eighteenth run, reverse order

| Three requests | Elapsed seconds | Output tokens | All input | Uncached input |
| --- | ---: | ---: | ---: | ---: |
| Interview | 153.3 → 99.7 | 4,274 → 1,759 | 391,764 → 228,011 | 20,469 → 20,290 |
| Wildlife | 100.7 → 73.7 | 3,030 → 1,604 | 227,990 → 237,455 | 14,781 → 15,389 |
| Retake | 94.0 → 79.6 | 2,853 → 1,831 | 225,979 → 224,673 | 12,526 → 16,881 |
| Trim and speed | 45.3 → 49.4 | 937 → 951 | 111,335 → 108,175 | 5,278 → 7,858 |
| Motion title | 156.4 → 55.1 | 5,184 → 1,123 | 257,309 → 147,367 | 18,220 → 11,068 |
| Splice and compress | 88.2 → 56.0 | 1,610 → 1,338 | 102,628 → 127,283 | 5,633 → 11,134 |
| **Total** | 638.0 → 413.6 | 17,888 → 8,606 | 1,317,005 → 1,072,964 | 76,907 → 82,620 |

Both arms delivered and linked all 18 requests. The installed agent used framx on all 18 and had a matching edit for each of the 19 movies. Time fell by 30.86% at the paired median, output fell 41.44% and total input fell 1.71%. **Uncached input rose 19.44%.** The two follow-ups together were 29.44% faster. Revising in the same conversation saved 12.47% and picking up a previous movie in a new one saved 37.58%.

The unaided interview had a much larger vertical chart, with the notes and original credit above it. The assisted treatment kept the captions larger on the talking head. The same tradeoff appeared in the square night ride. I preferred the unaided starry extension and the assisted captions. Both kept the right deadline and the equipment reminder. The wildlife reorder carried sound and title to their new positions on both sides.

The fast cuts passed the pitch and timing checks. Bare Codex took 4.1 seconds less over the three turns. A request to retain original levels with `loudness=false` failed on the first assisted call. That setting was only exposed inside a timeline. The single-edit preview failed on the square notice and the timed night label. Each was retried. Both final splices were stereo, 240 frames and below two million bytes. The duration of the first two unaided calls was high relative to their tool time. No time was subtracted.

The assisted title used the same skyline design seen in the previous run. The other used a crescent and slowly revealed the date. Updating the wording was three seconds faster unaided. The wide recomposition took 91.7 versus 18.8 seconds. The motion-title task accounts for 101.3 of the 224.4 seconds saved in total on this run.

Both [opposite starting orders](last-check.md) passed. The same five tasks were faster in both. This compares the package identified in the reports. It predates the smaller tool catalogue and editor changes. The time and usage numbers do not measure those changes.

## What the viewer gets

- **Interviews.** In round one the phone version covered a diagram. Subsequent versions reserved space for captions and retained the chart. Larger reflowed captions helped on a small screen, but the blurred copy of the speaker could distract. The new snow survey retained both answers, then only the Maine question and answer. Some lines broke awkwardly. The square crop made the people larger in the unaided version.
- **Picture and sound.** The surf title followed the surf when the agent reordered the wildlife shots. In round four, the surf moved from the final 3.50 or 3.80 seconds to the opening at the corresponding length. The Mandarin correction kept the Friday deadline and removed the discarded take. The two double-speed clips took half the time and retained spectral shapes much closer to the original sound than to an octave-up control. The unaided version kept twice as many video frames during fast playback.
- **Graphic design.** Both late-show titles had readable entrances and held the new time. Codex alone drew a moon and skyline. The framx composition used a fine frame and stage details, then reflowed the lettering from its original text for the wide screen. Both animated invitations showed correctly formed Chinese text and moving water. The unaided version set the headline vertically on the tall poster. Neither invitation used a framx timeline.
- **Composition and compression.** On the new California brief the unaided agent filled the frame with a tighter crop. framx preserved both boats and the corner mark but reduced the subject size. The night label was present from 3 to 5 seconds in both round-four small files. The final files were 1,891,418 and 1,911,932 bytes. Both kept the prior encoded audio.

[Full-resolution luma measurements](fidelity.json) compare unadorned trims with their sources and compressed files with the previous delivery. On the snow survey trim, the unaided agent used lossless H.264. The five-second result had a mean luma SSIM of 1.000 at 8,806,345 bytes. The editor used 700,450 bytes with 0.9914. After the size request both were above 0.995 relative to their own preceding file. Frame alignment, resizing and source quality limit this comparison. A high score cannot establish better storytelling.

The [reports](results/) include masked notes, dimensions, clocks, hashes, caption timing and sound evidence. Each clip was decoded independently. Frame sheets used random X and Y labels before matching notes to the corresponding arms. One reviewer also developed the editor, saw progress information and could recognize characteristic layouts. The first new aerial run's status text mentioned a blurred background. A search for an error in the eighth run also exposed a filename and frame sampling time from a cycling verification command before that visual comparison. Treat these judgments as qualitative observations. No independent preference panel was conducted.

## Use, delivery and continued editing

A first use requires an actual editing, preparation or checking call during the initial request. Tool discovery, reading a skill, looking at a profile and help do not qualify. A failed invocation can count as an attempt. The `successful_calls` and `delivered` fields distinguish a working call from delivery of all requested files. The new invitation used the creative tool inventory, then made its own animation. A failed attempt to reopen the file in the third turn is recorded as such.

A native record requires a matching movie fingerprint and available direct inputs. The [additional source audit](lineage.json) separates direct use of the supplied sources from a timeline that embeds an earlier MP4. In round three, two of the 19 saved movies used a flattened export. In round four, 16 directly referenced the input media and three contained editable motion graphics. In the first new requests, seven referenced original media and two used an earlier MP4. None of these counts test whether another method can edit a movie using its own files.

In the [handoff calculation](reproduce.md#recompute-published-results), all three turns have to pass and every movie has to retain either the original media or the editable motion graphics. This occurred in 0, 5, 5, 6, 4 and 4 out of six pairs on the first six primary runs, respectively. It happened in two of the four new requests and three of the five interview repeats. A second-turn edit in another tool can bake a title into the picture. Reopening the file in framx may still succeed, but the new record cannot recover that text layer.

The [tool audit](actions.json) counts each indicator at most once per request. CLI and MCP indicate a substantive invocation. Both can occur on the same turn. Help and ffprobe refer to shell commands that mention them, including compound commands. `full` indicates an explicit request for the full check. `view_image` counts a separate image call and misses pictures returned inside tools. An error includes any nonzero shell command or failed MCP action, even when a subsequent attempt succeeded. The audit cannot tell whether a check was necessary.

The `mcp_resumed` diagnostic records requests where an MCP edit reported a decoded export from a matching MP4 and a versioned timeline. `mcp_renamed` is the subset where the tool recovered a renamed input. Neither counts CLI recovery, plans or failed calls. A later action can still replace a working file. These diagnostics leave the original path-based record and delivery counts unchanged.

The `links` diagnostic checks the final agent message for direct Markdown links to all requested movies and SRTs. It resolves relative paths against the project and checks the movie names and hashes against that turn’s file list. It excludes external URLs and plain text filenames. It does not test how a given chat client opens a link. File delivery and link coverage are reported separately.

`app_guide` and `edit_guide` flag shell output containing the respective skill header. In rounds five through eight, both headers appeared on 46 of 48 first messages in a new conversation and on none of 24 resumed messages. These observations distinguish the tools the agent chose from the cost of reading instructions. They cannot attribute an exact number of input tokens to a particular file.

## Scope and adverse results

One primary pair was interrupted by host sleep and both sides were restarted before scoring. A long request delay in the first wildlife revision stayed in the totals. The failed first phone delivery, extra files, tool errors and later regressions remain in the reports. The two pilot briefs tested the harness and guided early development before the six primary cases were locked. In those pilots, first attempts were slower with framx, including 172 versus 103 seconds on a synthetic office interview and 149 versus 102 seconds on the bundled product clip. They do not enter any comparison above.

The samples are small. Changing the starting arm limits an order effect without removing differences in model decisions, service latency, OS caches and heat. Blindness here refers to the absence of a product name in user messages. The installed skill and tools are visible to the agent. Results describe these files, this machine and these recorded sessions.
