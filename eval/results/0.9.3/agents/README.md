# What an agent can deliver with framx

**framx 0.9.3 shows no advantage over ffmpeg-skill, and Codex alone did better than both.** On twelve new three-turn requests Codex alone delivered all 36 turns. framx and the skill each delivered 35. The median conversation took 135 seconds with Codex alone, 170 with the skill and 173 with framx, and framx was slower than Codex alone on all twelve. framx used about a quarter fewer uncached and output tokens than the skill and about 29% more than Codex alone.

A blind reviewer working from frames and measurements preferred Codex alone to framx in eight pairs and framx in one. Against the skill it preferred framx in five pairs and the skill in three. Nine of the twelve pairs depend on sound or motion and stay undecided until the owner plays them. Two of the six conditions for a claim already miss, so this page makes none.

Six of the requests came from the project owner and were written before the candidate was frozen. They ran on reserve public-domain footage. Two of them, reference-transfer and two-view-replay, used a simulated arena game in place of real match recordings, so they say nothing about real game highlights. Totals are given with and without those two.

The study tested the candidate built at `28b5f0c`. Before release we made the default check lighter, allowed lossless trims and fixed two editing bugs. We have not repeated the study on that version, so its times may differ from those below.

[Confirmation](#confirmation-on-the-candidate) · [Discovery](#discovery-before-the-product-changes) · [First requests](#first-requests-and-edit-continuity) · [Setup](#installation-and-first-revision) · [Regression](#regression-on-the-six-original-briefs) · [Creation](#creating-clips-from-a-description) · [Method](#how-to-read-the-results)

**F** is Codex with framx. **S** adds ffmpeg-skill to Codex. **C** is Codex alone. In discovery **B2** is the skill with a working probe and **B** is its original run. Preference counts are **losses / ties / wins / undecided** from the perspective of F. The arrow separates the two order votes from the decision. An equals sign means a tie. A question mark means pending. The three digits show delivery by turn, with 1 for a pass and 0 for a miss.

## Confirmation on the candidate

| Condition | Result |
| --- | --- |
| Delivery at least as high as both alternatives | Miss |
| Overall and both halves meet preference thresholds | Pending |
| More human wins than losses | Pending |
| Median within both limits | Miss |
| Required playback decisions present | Pending |
| Independent or owner-supplied cases | Pass |

### Reading the confirmation

**Delivery.** One person scored all 108 turns blind, one task at a time, before any side was matched to its source. Of them, 106 passed. The two misses are the last turn of travel-recap, a 15-second version cut from the previous export. The framx cut opens on the waterfall that the turn before had moved to the end. The skill's cut places a later-shot clip before an earlier one, although the first turn asked for capture order. A reader who does not carry capture order into the short version would pass the skill's cut. The framx miss stands under both readings. On two-view-replay, framx and the skill kept the whole first-person clip where Codex alone stopped at the hit. The request allows both, so all three passed.

**Time and cost.** framx was slower than Codex alone on every request, by a median 30%, and within 3% of the skill. Its first turns were faster than the skill's on 8 of 12 requests. It was never faster than Codex alone on the two revision turns. On the three requests where every framx export kept its editable record, revisions took a median 19% longer than with Codex alone. We wrote this check down before opening the results, as a test of whether a kept record makes later changes cheaper. Here it did not.

**Preference.** The image review is advisory for the nine pairs that need playback. Where it preferred Codex alone, its reasons were mostly about choices in the picture: captions too small or placed over a seam, a square version padded with bars where the other cropped to fill, a music bed too quiet to register, a narrated step dropped, and fewer hits shown in the reference-style montage. Where it preferred framx to the skill, the reasons were clearer captions and steadier framing.

**What framx kept.** Of the 50 movies framx delivered, 31 are linked to an editable timeline and can be reopened and changed. Neither alternative leaves a record of that kind. framx refused 12 calls along the way, mostly for values outside a range or a field name the agent guessed, and in 5 turns the agent finished outside it.

**Without the two simulated game requests.** On the other ten, Codex alone delivered 30 of 30 turns, and framx and the skill 29 each. The time ordering is the same.

**Limits.** Each request ran once per arm. The reserve footage replaced the owner's own recordings with the owner's approval. A first launch stopped in 0.01 seconds before any model call because the Codex CLI was not on the path. We kept its empty folder and restarted. Two sealed review scripts failed on their own inputs, one on a long frame list and one on an odd sheet width. We left both files unchanged and ran them through wrappers that alter only those two commands. The error from the second showed the scorer which arm was one side of navigation-podcast, after that task's vote was already stored.

### Missed requirements

| Case | Arm | Turn | Missed requirement |
| --- | --- | --- | --- |
| travel-recap | F | 3 | Opens on the waterfall that was to end the cut, and a later-shot clip precedes an earlier one |
| travel-recap | S | 3 | Five shots from second 48 of the song, but a later-shot clip precedes an earlier one |

### Delivery, time and usage

| Cases | Arm | Turns | All three | Median s | Input | Cached | Uncached | Output | Timelines |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Published cases | F | 18/18 | 6/6 | 163.0 | 2,798,370 | 2,664,109 | 134,261 | 20,840 | 17/32 |
| Published cases | S | 18/18 | 6/6 | 147.4 | 3,093,956 | 2,928,789 | 165,167 | 20,592 | 0/27 |
| Published cases | C | 18/18 | 6/6 | 125.8 | 1,490,921 | 1,414,092 | 76,829 | 20,611 | 0/27 |
| Editor cases | F | 17/18 | 5/6 | 216.3 | 2,918,319 | 2,757,675 | 160,644 | 24,319 | 14/18 |
| Editor cases | S | 17/18 | 5/6 | 223.6 | 4,604,810 | 4,377,649 | 227,161 | 31,447 | 0/18 |
| Editor cases | C | 18/18 | 6/6 | 183.1 | 2,648,077 | 2,508,903 | 139,174 | 27,511 | 0/18 |
| Both | F | 35/36 | 11/12 | 173.3 | 5,716,689 | 5,421,784 | 294,905 | 45,159 | 31/50 |
| Both | S | 35/36 | 11/12 | 169.9 | 7,698,766 | 7,306,438 | 392,328 | 52,039 | 0/45 |
| Both | C | 36/36 | 12/12 | 135.1 | 4,138,998 | 3,922,995 | 216,003 | 48,122 | 0/45 |

### Blind preferences

| Cases | Against skill | Against alone | Human only | Against skill with human picks |
| --- | --- | --- | --- | --- |
| Published cases | 0 / 1 / 1 / 4 | 1 / 1 / 0 / 4 | 0 / 0 / 0 / 6 | 0 / 1 / 1 / 4 |
| Editor cases | 1 / 0 / 0 / 5 | 1 / 0 / 0 / 5 | 0 / 0 / 0 / 6 | 1 / 0 / 0 / 5 |
| Both | 1 / 1 / 1 / 9 | 2 / 1 / 0 / 9 | 0 / 0 / 0 / 12 | 1 / 1 / 1 / 9 |

### The published half

| Final cut | F turns · s | S turns · s | C turns · s | Skill orders | Alone orders | Human |
| --- | --- | --- | --- | --- | --- | --- |
| talk-destinations | 111 · 169.8 | 111 · 175.6 | 111 · 146.8 | = = → = | = = → = | ? |
| speaker-and-weather (judged from stills) | 111 · 156.2 | 111 · 132.2 | 111 · 81.0 | S S → ? | C C → ? | ? |
| navigation-podcast (judged from stills) | 111 · 153.5 | 111 · 164.2 | 111 · 125.2 | F F → ? | F F → ? | ? |
| clear-radio (judged from stills) | 111 · 185.7 | 111 · 126.5 | 111 · 143.1 | F F → ? | C C → ? | ? |
| boat-crew (judged from stills) | 111 · 176.8 | 111 · 162.5 | 111 · 126.5 | F F → ? | C C → ? | ? |
| island-report | 111 · 101.2 | 111 · 103.4 | 111 · 74.6 | F F → F | C C → C | ? |

### The editor half

| Final cut | F turns · s | S turns · s | C turns · s | Skill orders | Alone orders | Human |
| --- | --- | --- | --- | --- | --- | --- |
| reference-transfer (judged from stills) | 111 · 224.2 | 111 · 213.1 | 111 · 210.1 | S F → ? | C C → ? | ? |
| two-view-replay (judged from stills) | 111 · 164.9 | 111 · 203.9 | 111 · 127.1 | F = → ? | C = → ? | ? |
| match-reactions (judged from stills) | 111 · 210.2 | 111 · 235.6 | 111 · 198.3 | S F → ? | = F → ? | ? |
| demo-deadline (judged from stills) | 111 · 228.8 | 111 · 234.2 | 111 · 219.1 | S S → ? | C C → ? | ? |
| terminal-loop (judged from stills) | 111 · 136.0 | 111 · 156.7 | 111 · 80.9 | F F → ? | C C → ? | ? |
| travel-recap | 110 · 222.5 | 110 · 258.8 | 111 · 167.9 | S S → S | C C → C | ? |

### Recordings and synthetic speech

| Voice | Cases | Turns F / S / C | Against skill | Against alone |
| --- | --- | --- | --- | --- |
| Recorded (dependent) | talk-destinations, speaker-and-weather, navigation-podcast, clear-radio, boat-crew, match-reactions, demo-deadline | 21/21 / 21/21 / 21/21 | 0 / 1 / 0 / 6 | 0 / 1 / 0 / 6 |

### Additional cuts

| Separate viewing | Turn | Human |
| --- | --- | --- |
| talk-destinations | 1 | ? |
| navigation-podcast | 1 | ? |
| navigation-podcast | 2 | ? |
| island-report | 1 | ? |
| reference-transfer | 1 | ? |
| reference-transfer | 2 | ? |

### Editing in the next turn

| Cases | Arm | First s | Revision s | New chat s | First use | MCP errors | Shell nonzero |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Published cases | F | 72.6 | 49.3 | 26.8 | 6/6 | 6 | 4 |
| Published cases | S | 54.1 | 26.8 | 32.1 | 6/6 | 0 | 3 |
| Published cases | C | 51.6 | 22.3 | 25.2 | 0/6 | 0 | 5 |
| Editor cases | F | 104.1 | 39.6 | 66.2 | 6/6 | 6 | 3 |
| Editor cases | S | 115.6 | 45.4 | 65.2 | 6/6 | 0 | 3 |
| Editor cases | C | 91.0 | 29.7 | 53.3 | 0/6 | 0 | 5 |
| Both | F | 82.9 | 39.6 | 43.2 | 12/12 | 12 | 7 |
| Both | S | 88.3 | 35.7 | 48.8 | 12/12 | 0 | 6 |
| Both | C | 55.3 | 27.3 | 45.8 | 0/12 | 0 | 10 |

<details>
<summary>Requests and source IDs</summary>

| Case | Requested outcome | Source IDs or area |
| --- | --- | --- |
| talk-destinations | Deliver the lecture to seven services and three loudness targets. Brand the YouTube edition and add two selectable subtitle languages. | platforms, e03-logo, ml1 |
| speaker-and-weather | Stack slides over a speaker with word pops. Duck the added music under speech and normalize the mix. | vertical-short, j04-bgm, tr1 |
| navigation-podcast | Make a podcast and waveform video. Add German as an optional track, then deliver for X with an HTML account of the work. | audiogram, ml2, j06-report |
| clear-radio | Remove spoken hesitations, reduce hiss under a quiet music bed and burn in a German translation. | fw2, 12, d02 |
| boat-crew | Make a six-second vertical job description with kinetic captions. Blur faces and master the sound for a podcast. | e01-reel, s02, e05-lufs |
| island-report | Crossfade three coastal scenes with an opening nameplate and proof frame, replace audio and deliver a square cut. | stitch-lower-third, x05-replace-audio, dl6 |
| reference-transfer | Follow an example montage, move the best moment to the opening and apply its pacing to new footage and a different track. | revision |
| two-view-replay | Align two angles and replay each event in slow motion. Add flashes going into replays and remove the second replay only. | revision |
| match-reactions | Find highlights by spoken reactions, tighten and remove one, then silence a repeated phrase while preserving the rest. | speech |
| demo-deadline | Keep three parts of a narrated demo within ninety seconds. Restore a line, then add captions clear of the interface. | speech |
| terminal-loop | Accelerate waits, label three steps, magnify the second, then close a silent demonstration into a 960-pixel loop. | revision |
| travel-recap | Assemble mixed footage and pictures, filter the photos and move an entire location to the ending, then select five shots with a new music start. | revision |

</details>

<details>
<summary>Total time and token use, including blind reviews</summary>

| Arm | Sessions or conversations | Wall sum | Tool time | Input | Cached | Uncached | Output |
| --- | --- | --- | --- | --- | --- | --- | --- |
| F | 12 | 35.5 min | 9.7 min | 5,716,689 | 5,421,784 | 294,905 | 45,159 |
| S | 12 | 36.1 min | 5.9 min | 7,698,766 | 7,306,438 | 392,328 | 52,039 |
| C | 12 | 28.3 min | 2.8 min | 4,138,998 | 3,922,995 | 216,003 | 48,122 |
| claude-fable-5-2 | 48 | 30.8 min | n/a | 942,938 | 530,875 | 412,063 | 166,931 |

</details>

### Uncached input across the three turns

We recorded the first scheduled case and the aggregate in advance as a check on the cost of adding an editor. All three turns count even if a delivery failed. The case order below starts with the first scheduled request. A lower number is better.

| Case | F | S | C | F relative to C |
| --- | --- | --- | --- | --- |
| demo-deadline | 32,278 | 45,219 | 31,591 | +2.2% |
| talk-destinations | 18,079 | 32,463 | 16,026 | +12.8% |
| speaker-and-weather | 18,338 | 26,367 | 10,129 | +81.0% |
| navigation-podcast | 18,957 | 28,915 | 12,977 | +46.1% |
| clear-radio | 42,585 | 25,837 | 17,725 | +140.3% |
| boat-crew | 21,259 | 28,683 | 11,285 | +88.4% |
| island-report | 15,043 | 22,902 | 8,687 | +73.2% |
| reference-transfer | 34,111 | 41,019 | 29,712 | +14.8% |
| two-view-replay | 18,821 | 32,737 | 13,922 | +35.2% |
| match-reactions | 24,203 | 35,132 | 28,921 | -16.3% |
| terminal-loop | 25,174 | 30,949 | 13,148 | +91.5% |
| travel-recap | 26,057 | 42,105 | 21,880 | +19.1% |
| All | 294,905 | 392,328 | 216,003 | +36.5% |

### Confirmation sources

The public cases start with [the remaining published recipes](https://github.com/kajisho5/ffmpeg-skill/tree/69925be3fd4041630b760909738442b5b3cdc516/docs/use-cases) and the next three single-video examples in the seeded draw. Each follow-up also comes from the [same pinned collection](https://github.com/kajisho5/ffmpeg-skill/tree/69925be3fd4041630b760909738442b5b3cdc516/evals). We changed filenames and supplied different footage. The fresh session refers to the previous output by its actual filename. Where a request uses multiple languages, the language changes also come from the published examples.

The upstream pages identify these source videos as public domain. We used excerpts in isolated evaluation, with original supporting graphics and music. The review player shows any switchable subtitles from the original encodes as optional browser cues. It compares the ten destinations in one pair, the separate podcast track in another, the version with a German subtitle track before social conversion in a third, and the coastal edit with original sound and any supplied preview image in a fourth. The earlier versions receive no additional weight in the final count. We checked speech by ear because a local transcript omitted four hesitation sounds in the airfield interview. The published requests, source files and produced cuts stay out of the product and this report.

| Case | Source and credit via DVIDS |
| --- | --- |
| talk-destinations | Bobby Dixon, [Survey at Pensacola](https://www.dvidshub.net/video/860399/fst-survey-pensacola-2022-interview) |
| speaker-and-weather | Christian Sullivan, [Weather interview](https://www.dvidshub.net/video/820368/thunder-challenge-day-3-interview-with-tech-sgt-aaron-loggins) |
| navigation-podcast | Ryan Noel, [Buoy tender interview](https://www.dvidshub.net/video/903129/buoy-tender-round-up-interview) |
| clear-radio | Lauren Diaz, [Airfield systems interview](https://www.dvidshub.net/video/811356/radar-airfield-and-weather-systems-raw-interviews) |
| boat-crew | Ryan Noel, [Station Boston interview](https://www.dvidshub.net/video/849322/us-coast-guard-station-boston-interview) |
| island-report | Alex Fairchild, [Pago Bay](https://www.dvidshub.net/video/871987/b-roll-pago-bay-overlook) and [Agana Bay](https://www.dvidshub.net/video/871983/b-roll-agana-bay), and Jonathan Beauchamp, [Gab Gab Beach](https://www.dvidshub.net/video/872901/b-roll-pacific-ocean-gab-gab-beach) |

## Discovery before the product changes

On the six published cases, the earlier framx build took a median 113.1 seconds per conversation. Codex alone took 88.9 seconds. Codex alone also used fewer uncached and output tokens. On those six cases framx left only 7 of 17 movies linked to an editable timeline. The corrected skill baseline delivered all 18 turns and took 123.4 seconds. The still-frame review preferred the skill on the coast fade. It preferred framx on two other published cases. Three need a human to judge sound or motion.

On the editor half, framx lost the recorded river explanation, bilingual photo edit and sun reflection to the skill. It won the other three. Five of the six conversations repeated familiar operations on new footage. Selecting an explanation and adapting it, deleting a retake, changing a title, reformatting and reordering shots had all been tried in earlier comparisons. Only the bilingual correction had a new three-turn pattern. Synthetic voices are easier to recognize. Treat their results as an upper bound. The table separates actual recordings, synthetic speech and incidental speech.

**B2: ffmpeg-skill with working ffprobe, run after the sealed schedule** is the main discovery comparison. B used a probe that was too old. Both skill runs use the same 12 projects, requests, model, effort, skill version and arm order. B2 alone starts with ffprobe 9.0.2 and passes its project HOME and PATH to the skill’s server. Its own probe and frame commands passed with networking disabled. All 315 archived files from the initial skill arm retained their hashes. The earlier version of framx advertised ten editing tools. No discovery result qualifies the release for a comparison claim.

### Discovery limits

- The discovery wheel was `51ac55d206755206032db187f3caf5e5eb03ae12f3310014e95933fa4b769ab1`. We used new media. Six first turns were sampled from published use cases or examples. Two follow-ups came from the same pages, nine from other published examples and one supplied an approval. The three-turn sequences are our combinations. The local attachment names and media changed.
- B2 followed the interleaved runs and repeated their tasks. The framx and Codex-only arms kept ffprobe 4.4.1. The skill expects 6.1 or later. Its initial runs include failed tool checks and attempts to fetch replacements. We found empty frame timestamps in three other turns. The framx arm retried with packet timestamps in the final turns of bus-pauses and coastal-title. Codex alone did so in the last turn of bus-pauses. These retries cost time without causing a missed delivery. A newer probe confirmed all 155 original clocks. On one viewing copy the old probe reported a 6.1-second container for two 6.0-second tracks. Both decoded digests matched.
- On 2026-12-21 UTC, the schedule was locked at 05:41:54 and the first run began at 05:43:32. The judge goals were saved at 05:48:41 and the delivery checklist at 06:02:10. Their full hashes were logged at 06:36:10, before the first delivery mark at 07:43:55. These two inputs were late. We applied the same files to every arm. We also replaced two faulty graphics from the same artwork before any arm began the affected case. Both original and replacement hashes remain on record.
- We entered 144 delivery marks before joining them to identities and edit records. Monitoring the runs and investigating one selection error reduced blinding. On recording-advice, the message mentioned a previous file before the new link. The model’s comparison with Codex alone included the earlier file. Both model orders remain on record with no weight. Delivery and the owner’s comparison use the actual new output. The confirmation selector only considers new or changed movie files.
- One archived order for the coast fade used extra-high reviewer effort and favored the original B. All other discovery reviews requested high effort. We retained that vote separately, and skipped the remaining 23 comparisons against B. The owner’s page includes an extra pair for the first night walk because the third turn delivered a different shot.

### Missed requirements

| Case | Arm | Turn | Missed requirement |
| --- | --- | --- | --- |
| bus-pauses | C | 2 | Normalization hit -14.01 LUFS but overwrote the previous cut. No byte-identical first version remained. |
| river-argument | C | 3 | The opening title persists through the entire phone cut instead of ending at 2.5 s. |
| bus-pauses | B | 2 | The level reached -14.01 LUFS but normalization replaced the previous cut. The first version is missing. |

### Delivery, time and usage

| Cases | Arm | Turns | All three | Median s | Input | Cached | Uncached | Output | Timelines |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Published cases | B2 | 18/18 | 6/6 | 123.4 | 2,053,462 | 1,921,056 | 132,406 | 13,074 | 0/17 |
| Published cases | B | 17/18 | 5/6 | 186.4 | 2,930,316 | 2,786,463 | 143,853 | 18,242 | 0/17 |
| Published cases | F | 18/18 | 6/6 | 113.1 | 1,544,378 | 1,462,468 | 81,910 | 14,690 | 7/17 |
| Published cases | C | 17/18 | 5/6 | 88.9 | 1,208,782 | 1,142,839 | 65,943 | 13,214 | 0/17 |
| Editor cases | B2 | 18/18 | 6/6 | 152.9 | 2,447,977 | 2,287,733 | 160,244 | 19,323 | 0/19 |
| Editor cases | B | 18/18 | 6/6 | 178.8 | 3,516,425 | 3,350,331 | 166,094 | 25,289 | 0/19 |
| Editor cases | F | 18/18 | 6/6 | 88.5 | 1,342,925 | 1,256,811 | 86,114 | 10,615 | 16/19 |
| Editor cases | C | 17/18 | 5/6 | 112.7 | 1,307,203 | 1,227,527 | 79,676 | 18,202 | 0/19 |
| Both | B2 | 36/36 | 12/12 | 138.4 | 4,501,439 | 4,208,789 | 292,650 | 32,397 | 0/36 |
| Both | B | 35/36 | 11/12 | 179.7 | 6,446,741 | 6,136,794 | 309,947 | 43,531 | 0/36 |
| Both | F | 36/36 | 12/12 | 100.5 | 2,887,303 | 2,719,279 | 168,024 | 25,305 | 23/36 |
| Both | C | 34/36 | 10/12 | 100.7 | 2,515,985 | 2,370,366 | 145,619 | 31,416 | 0/36 |

### Blind preferences

| Cases | Against skill | Against alone | Human only | Against skill with human picks |
| --- | --- | --- | --- | --- |
| Published cases | 1 / 0 / 2 / 3 | 1 / 2 / 0 / 3 | 0 / 0 / 0 / 6 | 1 / 0 / 2 / 3 |
| Editor cases | 3 / 0 / 3 / 0 | 2 / 1 / 3 / 0 | 0 / 0 / 0 / 6 | 3 / 0 / 3 / 0 |
| Both | 4 / 0 / 5 / 3 | 3 / 3 / 3 / 3 | 0 / 0 / 0 / 12 | 4 / 0 / 5 / 3 |

### The published half

| Final cut | F turns · s | B2 turns · s | C turns · s | Skill orders | Alone orders | Human |
| --- | --- | --- | --- | --- | --- | --- |
| recording-advice (judged from stills) | 111 · 125.8 | 111 · 137.0 | 111 · 182.8 | = = → ? | F F → ? | ? |
| talk-and-slides | 111 · 95.8 | 111 · 109.8 | 111 · 91.6 | F F → F | C C → C | ? |
| two-night-walks | 111 · 121.2 | 111 · 179.1 | 111 · 120.6 | F F → F | = = → = | ? |
| beat-and-reverse (judged from stills) | 111 · 90.2 | 111 · 91.8 | 111 · 77.2 | = = → ? | = = → ? | ? |
| coast-fade | 111 · 121.1 | 111 · 139.8 | 111 · 86.2 | S S → S | F = → = | ? |
| bus-pauses (judged from stills) | 111 · 105.2 | 111 · 54.1 | 101 · 69.7 | = = → ? | = = → ? | ? |

### familiar request patterns on new footage

| Final cut | F turns · s | B2 turns · s | C turns · s | Skill orders | Alone orders | Human |
| --- | --- | --- | --- | --- | --- | --- |
| river-argument | 111 · 129.0 | 111 · 203.2 | 110 · 154.0 | S S → S | F F → F | ? |
| walking-notice | 111 · 82.1 | 111 · 145.0 | 111 · 121.1 | F F → F | F F → F | ? |
| bilingual-photo | 111 · 80.9 | 111 · 223.6 | 111 · 147.6 | S S → S | C C → C | ? |
| coastal-title | 111 · 110.6 | 111 · 99.4 | 111 · 80.5 | F F → F | F F → F | ? |
| sun-reflection | 111 · 86.9 | 111 · 160.9 | 111 · 97.0 | S S → S | C C → C | ? |
| back-to-day | 111 · 90.0 | 111 · 111.7 | 111 · 104.3 | F F → F | = = → = | ? |

### Recordings and synthetic speech

| Voice | Cases | Turns F / B2 / C | Against skill | Against alone |
| --- | --- | --- | --- | --- |
| Recorded (dependent) | river-argument | 3/3 / 3/3 / 2/3 | 1 / 0 / 0 / 0 | 0 / 0 / 1 / 0 |
| Recorded (incidental) | talk-and-slides | 3/3 / 3/3 / 3/3 | 0 / 0 / 1 / 0 | 1 / 0 / 0 / 0 |
| Synthetic (dependent) | recording-advice, bus-pauses, walking-notice, bilingual-photo | 12/12 / 12/12 / 11/12 | 1 / 0 / 1 / 2 | 1 / 0 / 1 / 2 |

### Additional cuts

| Separate viewing | Turn | Human |
| --- | --- | --- |
| two-night-walks | 1 | ? |

### Editing in the next turn

| Cases | Arm | First s | Revision s | New chat s | First use | MCP errors | Shell nonzero |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Published cases | B2 | 35.8 | 34.5 | 27.3 | 6/6 | 0 | 2 |
| Published cases | B | 67.7 | 31.0 | 58.3 | 6/6 | 5 | 15 |
| Published cases | F | 36.8 | 38.1 | 27.7 | 5/6 | 1 | 2 |
| Published cases | C | 30.2 | 31.0 | 23.7 | 0/6 | 0 | 0 |
| Editor cases | B2 | 51.5 | 39.0 | 51.7 | 6/6 | 0 | 5 |
| Editor cases | B | 80.7 | 36.0 | 87.8 | 6/6 | 9 | 15 |
| Editor cases | F | 34.1 | 24.4 | 28.3 | 6/6 | 0 | 1 |
| Editor cases | C | 41.7 | 33.5 | 38.2 | 0/6 | 0 | 3 |
| Both | B2 | 47.3 | 34.5 | 34.0 | 12/12 | 0 | 7 |
| Both | B | 73.6 | 32.0 | 65.9 | 12/12 | 14 | 30 |
| Both | F | 34.3 | 31.7 | 27.7 | 11/12 | 1 | 3 |
| Both | C | 37.3 | 32.5 | 32.2 | 0/12 | 0 | 3 |

<details>
<summary>Requests and source IDs</summary>

| Case | Requested outcome | Source IDs or area |
| --- | --- | --- |
| recording-advice | Remove filler and dead air after showing a cut plan, then normalize the approved recording. | cut-down, approval, d01 |
| talk-and-slides | Synchronize a two-camera talk, add slides beside the speaker, then a fading mark. | two-cameras, two-cameras, 8 |
| two-night-walks | Steady the first walk, restore shadows in a separate walk and make an HEVC archive of that second one. | phone-clip, phone-clip, x04-transcode |
| beat-and-reverse | Cut to nearby downbeats, make smooth half-speed video, then run it backwards. | bt1, 20, x06-reverse |
| coast-fade | Fade through black, fade in a corner mark, then adapt to vertical. | e09-join, 8, dl5 |
| bus-pauses | Tighten a narration, normalize the mix, then extract a fixed interval of the new cut. | e06-silence, 7, e02-cut-lossless |
| river-argument | Pick the scientist’s argument for regular and storm measurements, add timed text, then produce a phone cut. | speech |
| walking-notice | Remove a false start, caption in Chinese, shorten and reframe the group announcement. | speech |
| bilingual-photo | Caption a photography tip, translate it, then change one term while preserving the other lines. | speech |
| coastal-title | Retitle a stereo clip and add a small sign-off without changing the music. | revision |
| sun-reflection | Make two aspect ratios, then revise the title in the story alone while preserving the moving sun. | revision |
| back-to-day | Reverse two shots and then return to the first edit in a new conversation to move and change the title. | revision |

</details>

<details>
<summary>Total time and token use, including blind reviews</summary>

| Arm | Sessions or conversations | Wall sum | Tool time | Input | Cached | Uncached | Output |
| --- | --- | --- | --- | --- | --- | --- | --- |
| B2 | 12 | 27.6 min | 3.9 min | 4,501,439 | 4,208,789 | 292,650 | 32,397 |
| B | 12 | 37.5 min | 7.5 min | 6,446,741 | 6,136,794 | 309,947 | 43,531 |
| F | 12 | 20.6 min | 3.7 min | 2,887,303 | 2,719,279 | 168,024 | 25,305 |
| C | 12 | 22.2 min | 3.1 min | 2,515,985 | 2,370,366 | 145,619 | 31,416 |
| claude-fable-5-2 | 49 | 15.3 min | n/a | 958,980 | 539,448 | 419,532 | 78,411 |

</details>

### Why the picture choices mattered

The two vertical losses point in opposite directions. In **coast-fade** both image reviews favored the skill for retaining both edges of the landscape. In **river-argument** both favored the skill for filling the screen with the speaker. The same frame treatment can help a landscape and shrink a face. In **bilingual-photo** both alternatives kept subtitles clear of people more effectively. In **sun-reflection** both had larger title lettering and higher-resolution output. The framx cut still met the stated requirements. In **talk-and-slides** each review favored Codex alone for making fuller use of the frame, and favored framx over the skill on the presentation of the speaker and mark.

Codex used framx on 11 of 12 first turns without a prompt naming it. For the first night walk, the agent read the skill and then processed the footage outside the editor. Of the 23 linked movies, 21 referenced the original inputs directly. On **back-to-day**, B2 left three clip-level JSON documents with transition and caption settings. B2 also left a render script for **sun-reflection** and command records for **river-argument**. The original B saved Python scripts for **walking-notice**. These are possible starting points for revisions. We did not replay them or count them as native timelines.

Whole-conversation times spanned 80.9–129.0 s for framx, 54.1–223.6 s for B2 and 69.7–182.8 s for Codex alone. The difference of less than 0.2 s between the framx and Codex medians has little practical meaning. The B2 comparison also includes changes in service conditions across time. Only one timed attempt exists per case and setup. Most elapsed time was outside measured tool calls. The tool improvements below cannot, on their own, predict a faster agent.

### Discovery material

We used an independent draw with seed 20261221 from [the six recipes](https://github.com/kajisho5/ffmpeg-skill/tree/69925be3fd4041630b760909738442b5b3cdc516/docs/use-cases) and [the eligible single-video examples](https://github.com/kajisho5/ffmpeg-skill/tree/69925be3fd4041630b760909738442b5b3cdc516/evals) at the same pin. We reserved the last three recipes and next three examples for confirmation. The draw determines the first request of each published case.

- The [USGS interview](https://www.usgs.gov/media/videos/center-stage-video-series-alexander-bissell-ad) supplied one speech recording with two synchronized crops for the multicamera exercise. Both share a single viewpoint. The [Plumtree field recording](https://www.usgs.gov/media/videos/usgs-road-measuring-water-quality-plumtree) supplied the river explanation.
- The DVIDS sources were Joseph Bruton’s [Maui](https://www.dvidshub.net/video/895849/maui-scenic-footage), Julia Leon’s [night walk](https://www.dvidshub.net/video/942962/doutonbori-street-tour), James Bunn’s [Bangkok traffic](https://www.dvidshub.net/video/1009429/bangkok-traffic-during-enduring-partners-26), Martha Linares’s [sunrise](https://www.dvidshub.net/video/871851/b-roll-sunrise-guam), Jose Angeles’s [North Beach](https://www.dvidshub.net/video/793391/north-beach-broll) and Jason Kofonow’s [Shibuya crossing](https://www.dvidshub.net/video/827316/shibuya-scramble-crossing-tokyo-japan). The two night walks include added camera shake and exposure damage respectively. The music, illustrations and scripted voices were produced for the evaluation.

The appearance of U.S. Department of War (DoW) visual information does not imply or constitute DoW endorsement. [DVIDS use notice](https://www.dvidshub.net/about/copyright)

## First requests and edit continuity

The revised skill was slower. Its median turn took 25.4 s, up from 23.8 s. It reduced uncached input on 16 of 40 matched requests. One first call regressed, three improved and both variants bypassed the tool once. We kept the revised skill because it produced more successful first calls. The target was 36 out of 40. This was an interface test, independent of the finished-film comparisons.

| Task skill | Accepted | Published topics | Speech | Revisions | Skill read | Median s | Total s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Original | 36/40 | 26/30 | 5/5 | 5/5 | 40/40 | 23.8 | 1,060.8 |
| Workflow and table | 38/40 | 28/30 | 5/5 | 5/5 | 39/40 | 25.4 | 1,108.8 |

| Task skill | Input | Cached | Uncached | Output | Median uncached | Median output |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Original | 2,370,360 | 2,146,423 | 223,937 | 19,883 | 4,550.5 | 468 |
| Workflow and table | 2,292,759 | 2,070,621 | 222,138 | 19,037 | 5,029 | 461.5 |

We froze 30 adaptations of [published requests](https://github.com/kajisho5/ffmpeg-skill/blob/69925be3fd4041630b760909738442b5b3cdc516/references/requests.md) and ten additional tasks before starting. All used separate, owned diagnostic material including synthetic speech. Both installations had identical packages except for the task skill and the wheel inventory. Each request used two clean Codex sessions in random order, balanced 20 each with seed 8191732. No prompt named a tool. Token counts cover the entire turn. The script counts the first substantive framx call by start time and treats any tool error or missing invocation as a miss. The read column counts successful shell reads of that skill before the first attempt. One original run initially matched a shell command lookup. The next command returned the timeline successfully. Correcting the name leaves both scores unchanged.

We checked 537 earlier editing turns for interface failures. The [interface data](interfaces.json) separates the 33 rejected MCP calls by cause. Of these, 22 involved spellings, placements, layer options or previews that the current interface can normalize when unambiguous. The rest needed a correct source, bounds, a version or a fresh destination. A nonzero shell exit can also come from help, a search, or an unrelated utility. We kept those traces separately.

Among 70 movie files that ended outside an editable record in 64 turns, 22 had an external overlay, subtitle or layout step. Another 20 had a final stream operation. Those steps indicate where the workflow ended. We cannot tell why the agent switched tools. New controls append picture and sound layers, replace a mix, preserve unaffected streams and reopen a saved edit to select speech. Some media combinations still require a full timeline. We used separate fixtures to exercise these paths and left all scored conversations untouched.

We omitted each of 16 unused tools from the full catalog individually and then all together. All 796 historical MCP call names remained available in those 17 variants. A cut, revision and two exports produced identical movie hashes in all 18 configurations including the control. This checks dispatch and rendering compatibility. A model can still make different choices when it sees a shorter list. Other low-frequency tools can be called by name. Use `FRAMX_MCP_FULL=1` to advertise the full catalog.

The render check alternated two builds four times each on the same eight-second synthetic source. An initial edit, title revision and three sizes took a median 1.91 s after the reuse changes, down from 2.41 s. Calls to the common media subprocess wrapper with input files fell from 56 to 29. All five movie digests matched every time. This covers one local workload. Agent time includes model responses, choices and retries.

## Installation and first revision

We started in an empty home on macOS 26.6.2 with Python 3.12, uv, FFmpeg, existing subscriptions and warm package caches. The three commands took 0.279, 0.765 and 0.033 seconds respectively. The local wheel stands in for a registry download.

```sh
uv tool install ./framx-0.9.3-py3-none-any.whl
framx init
framx sample
```

We then sent the sentence in [the quickstart](../../../../README.md) to Codex. Time from installation to the end of the first response was **0.55 minutes** (32.74 seconds). This excludes typing and network installation. Claude Code used a separate project with the installed skills and server and its signed-in client. Its initial request asked for opening text on the same sample. We requested only a title replacement in the same thread in both clients. No request named a tool.

| Agent | First response s | Edit s | Changed pictures | Same AAC packets | Revision linked |
| --- | ---: | ---: | --- | --- | --- |
| Codex | 31.66 | 20.70 | 6–8 s | yes | yes |
| Claude Code | 11.11 | 6.47 | 0–2 s | yes | yes |

A pre-release trial took 91.52 seconds. A continuous music track with short fades triggered a speech model download. The automatic check now compares both channels with the expected fades. Replaying the same two tool calls without model weights took 1.06 and 1.22 seconds and reproduced both previous MP4s byte for byte. Replay times exclude the agent. Prompts can lead to different tool choices and elapsed times.

The local [CI commands](../../../../.github/workflows/ci.yml) ran from a clean clone at `28b5f0c1a7e306cb7e428f76769e73bdaf7a5a1c`. The default Python run listed 1,015 tests and skipped five optional checks, which passed separately. All 40 JavaScript tests and 23 browser workflows passed. In 12 combinations of width, language and theme the live subtitle check took 23–35 ms through two animation frames. The wheel and source distribution agreed on all 160 runtime files.

Wheel SHA-256 `2b414dd0974160c99cea8f3b230c28c2716ec8aa4ce5b0e1e3d0dcd96e548ae9`. Source archive SHA-256 `338dd4145432e25c858578bb20b64f6a34190eabcf7a650344076009e3a585d4`.

## What changed on the Mac

### Chat and the editor

The removal checks reduced the default catalog from ten to eight. Clients can still call `export` and `remember` by name. In a clean installation the eight advertised tool definitions use 14,711 characters under [the CLI’s static measure](../../../../src/framx/usage.py). The installed MCP server returned nine entries including the private review action. The eight public entries used 15,073 characters as compact SDK JSON against the 18,000 target. The whole list response took 15,874. The expanded list had 29 model-visible tools. A call to the unlisted `media` by name read duration, size, cadence and sound from the sample. The SDK warns that unlisted calls lack client-side output validation. Some clients only expose listed tools. Use [the expanded catalog or CLI](../../../../docs/tools.md#choose-a-tool) in those clients. Schema length does not predict the input tokens a client sends.

The browser tests used real media in Chrome against the local server. Automation provided a file picker response and a test agent for the first-clip request. First-run agent use was tested separately in the signed-in clients.

| User action | Observed result |
| --- | --- |
| [Choose, type and send](../../../../tests/first_edit_browser.cjs) | Three interactions at 390 and 1440 pixels in light and dark, English and Chinese. Options stayed closed. |
| [Drag, undo, save and reopen](../../../../tests/timeline_browser.cjs) | A six-second timeline became 132 decoded frames at 24 fps. A second test scrubbed and split a 72-second timeline at 38.5 seconds. |
| [Edit the live picture](../../../../tests/stage_browser.cjs) | Positions of text and image layers survived reopen. The caption check waited through two animation frames in 23–35 ms without a render request. An intentionally delayed source kept its saved frame visible and showed the new words immediately. Guides left the picture interactive. This measures how fast the browser updates the preview. |
| [Mark the frame](../../../../tests/frame_notes_browser.cjs) | One player served the movie and the note. Time and location traveled with the request. |

The timeline and live picture tests cover all twelve combinations of 390, 900 and 1440 pixels, dark and light, English and Chinese. The main editor controller is 531 lines, down from 4,274. The largest UI JavaScript file has 701 lines. The application still serves ES modules directly.

<details>
<summary>Additional checks on audio, captions, stabilization and export</summary>

These are engineering examples on other inputs. They have no weight in the preference counts.

- Copying the bundled sample took a median 27.7 ms after moving rendering imports out of the command, down from 99.7 ms in eight alternating runs per version. The files matched.
- For the audio mix of 20 excerpts per case, the old and new medians in milliseconds were 363 and 93 with nearby excerpts, 322 and 95 with wider gaps, and 368 and 94 with reordered excerpts. Each case used four paired runs. The PCM matched exactly. The decoder reuses bounded stretches of the source. End-to-end time includes much more than this mix.
- An unindexed 95.03-second excerpt of a [recorded NASA interview](https://svs.gsfc.nasa.gov/12514/) became 75.26 seconds in 6.09 seconds at 640 × 360. The cut did not run speech recognition. Checking after the cut found no remaining pause over 0.6 seconds at −38 dB and a zero-lag correlation above 0.9999 in both retained spans. We heard no clipped word at the join. Independent transcriptions had 207 words each with one singular/plural discrepancy away from the join. One example cannot establish a general error rate.
- On synthetic English and Chinese speech, the independent caption check found 16 of 17 English items and 22 of 22 Chinese items. The missed English “I” was visible on inspection. Median measured offset was 13 ms in each language. Synthetic speech makes this easier. The word file and supplied translations remained editable.
- On 45 frames with seeded shifts, mean consecutive displacement in the picture interior fell from 6.12 to 1.70 pixels after stabilization and returned to 6.12 when disabled. This check does not cover parallax or a moving camera.
- A separate reader checked the experimental Jianying draft and reconstructed the 48 kHz mix from exported 24-bit stems with peak sample error below 0.000001. Jianying was unavailable for an import test. English and Chinese macOS speech worked locally. Piper was exercised with a stand-in executable. Provider API tests used intercepted requests. No hosted media generation was tested.

</details>

## Regression on the six original briefs

All 18 turns passed the [original technical checks](../../../codex_rounds/score.py) in one pass. We inspected sampled frames, subtitle files, voice edits and timing. All six first requests used the editor without a tool name in the prompt and all 19 exports retained a matching edit record. No server calls were rejected. These long-used briefs measure continuity with existing behavior. They cannot establish a comparative advantage.

| Case | Turns | Timelines | Seconds | Uncached | Output | Observed in the outputs |
| --- | --- | --- | --- | --- | --- | --- |
| field | 3/3 | 4/4 | 133.1 | 18,658 | 1,970 | Complete explanation in 19.13 s. The title revision retained the caption file and all three revisions kept the audio packets. |
| wild | 3/3 | 3/3 | 89.1 | 16,625 | 1,982 | The rocky surf and title moved together to the start. The solo otter and bird came next with matching audio. |
| ride | 3/3 | 3/3 | 93.3 | 15,360 | 1,567 | The corrected deadline remained. The next cut included the lights and helmet, without the sign-off. The square cut reused its audio. |
| quick | 3/3 | 3/3 | 45.3 | 7,687 | 874 | Audio matched 7.0 s then 8.5 s into the source. Double speed halved the duration, with the spectrum closer to the original pitch. |
| type | 3/3 | 3/3 | 72.9 | 14,755 | 1,475 | The marquee entrance settled before the hold. The new day and time persisted in the horizontal layout. |
| mix | 3/3 | 3/3 | 58.9 | 10,934 | 1,459 | The transition moved from 4 to 3 s. The label lasted two seconds. The smaller cut kept its audio packets at 1,875,596 bytes total. |

The median conversation took 81.0 s. In total the six runs took 492.6 s and used 1,246,231 input tokens, including 1,162,212 cached and 84,019 uncached, and 9,327 output tokens. The geyser speaker is recorded. The cycling announcement uses a synthetic voice. A rate-limited source archive transfer overlapped part of the wildlife run. See the [regression measurements](regression.json).

## Creating clips from a description

Codex alone took less time at the median and used less uncached input than Codex with framx. Only one of the three framx movies reopened with a matching timeline. The chart in that movie was already rasterized. In the launch video the agent re-exported, then moved the new file onto the earlier filename. The new bytes matched an edit under the other name. In the festival opener the agent used its own animation script. No run used any of the five built-in motion title styles. All nine movies met the explicit delivery requirements.

Each prompt was a single request in a new project. The three possible starting positions were balanced across arms. Each comparison has two independent image reviews. All three cases are **judged from stills**. Only playback by the viewer can decide the preference. F denotes the same candidate as the edit assessment. V is Codex with [video-shotcraft](https://github.com/Vincentwei1021/video-shotcraft/tree/ea1eaab4ede71761e7c12ae0ddfb00d364e845b0). C is Codex alone.

| Case | F seconds | V seconds | C seconds | V orders → human | C orders → human |
| --- | --- | --- | --- | --- | --- |
| focus-product | 89.0 | 149.3 | 95.7 | V V → ? | C C → ? |
| print-festival | 74.2 | 112.6 | 61.5 | F F → ? | = = → ? |
| repair-waits | 41.8 | 53.2 | 40.6 | = = → ? | = = → ? |

The launch prompt asked for a 12-second walkthrough of three supplied screens. Both orders favored each alternative over F on the sampled images, citing framing, the time given to the timer and resolution. The event opener called for moving type and a two-second hold. All three 7-second cuts kept the final title, date and venue still for the last 60 frames. The third request asked for a 10-second chart of a reduction in waiting time. The three outputs showed the right months, proportional bars and the requested percentage.

Both skill arms read their instructions on every request. F used camera movement on the launch and exported the chart from 300 agent-drawn frames. Its first launch request combined a full timeline with an incompatible mute option. Omitting the option worked. The festival script hit a spacing index error and recovered. The one consistent image preference for F over V came on this script-only opener. V rendered the launch in Remotion, consulted an animation example for the opener and used custom Python for both the opener and the chart. The [per-file measures](creation.json) distinguish instructions, actual rendering and the saved record.

| Arm | Sessions | Median s | Total s | Input | Cached | Uncached | Output |
| --- | --- | --- | --- | --- | --- | --- | --- |
| F | 3 | 74.2 | 205.1 | 435,188 | 407,076 | 28,112 | 4,939 |
| V | 3 | 112.6 | 315.1 | 976,146 | 924,502 | 51,644 | 7,606 |
| C | 3 | 61.5 | 197.9 | 224,411 | 206,301 | 18,110 | 6,016 |
| Image reviews | 12 | n/a | 291.6 | 221,180 | 125,588 | 95,592 | 24,608 |

V used a manual per-home install with the locked template dependencies and Remotion 4.0.484. An offline test rendered twelve frames. After delivering the launch file, its agent started an optional workbench. An offline package lookup failed. On retry it downloaded 95 dependency archives in the isolated home. The package lock was unchanged. Preview setup counts in the measured time. No system packages were installed.

**We recommend prioritizing revisions of real recordings and screen captures.** The next thing to prove is that people can reopen a moved file and change its contents without losing earlier decisions. A three-brief pilot with one attempt per arm offers little evidence for the size or value of a shot library. No library was built.

## How to read the results

Each row follows one request from the first cut through a revision in the same conversation and a follow-up in a new chat in the same folder. The prompts never name the editor. Each project starts in its own macOS home with a fresh chat history. The cold start applies to the chat and project. The machine has local dependencies and cached model weights. Clock time runs from CLI launch through exit, up to 800 seconds per turn. We include unsuccessful attempts and tool retries. There is one timed run at a time, with a process check before each launch. Installation, independent decoding and reviews are separate.

| Label | What Codex could use |
| --- | --- |
| F | A local install of the specified framx wheel with its skills and server |
| S | [ffmpeg-skill 4.40.43](https://github.com/kajisho5/ffmpeg-skill/tree/69925be3fd4041630b760909738442b5b3cdc516), including the skill, scripts and server |
| C | Codex with the same local media utilities and no video skill |
| B2 and B | Discovery only. B2 is the corrected skill setup. B is the original skill run with the old probe. S in a vote denotes the skill, including B2 in discovery. |

We used the signed-in Codex CLI with `gpt-6.3-astra` at medium effort. Every arm could choose its own approach. Each six-case half uses each of the six possible arm orders once. The two halves alternate. For each case, all three see the same input bytes and prompts, with references to their own previous deliveries. We keep the request and source digests in [the measurements](edits.json). Source files, verbatim requests, paths, rejected calls with arguments and session logs remain private.

### Delivery and preference

- **Delivery** checks each turn against the explicit request. A new playable file must include the requested material and format, keeping protected earlier versions. If two files are requested, both must qualify. On a plan-only turn, returning a useful plan and waiting for approval is the requirement. `101` means that only the middle turn missed. We review the anonymized outputs first and join them to the tool logs and file records afterward.
- **Preference** compares finished cuts separately against each alternative. Each order goes to a separate Claude Code session with the same editing goal, anonymized chronological frame samples, measurements of sound and picture, and approximate local speech recognition where applicable. The judge is `claude-fable-5-2` at high effort except for one archived discovery vote. Two votes for the same side give it the win. A split or a tie in either order is inconclusive and counted as a tie. The reviewer sees still images and cannot hear continuous sound.
- **Human playback** decides every case marked *judged from stills*. Other cases use the two model votes for the blind count. The combined column replaces those decisions wherever the viewer has picked. The human-only column counts only viewer choices. Extra cuts absent from the final delivery get their own pair and never increase the number of cases.
- **Time and cost** use the median of whole conversation times, plus separate medians for the three turns. The four token columns are sums. Input includes cache reads. Uncached input is input less cached input. For the Claude reviews, new cache writes count toward uncached input. We subtract prior usage on a resumed thread and check Codex counts against the session log. Tool time is included in elapsed time and can overlap other work. Subscription token usage is the measured cost. We did not convert it to API prices.
- **First use** counts requests where the agent tried a command or server call from the assigned video tool on the first turn. It includes failed attempts and excludes reading the skill. The shell column counts nonzero exits, including failed searches and discovery commands. An editable record is a link from the delivered file to a reopenable local timeline. That measure favors an editor that keeps such records. Reconstruction scripts and other side files are a separate check. The timeline count is per exported movie. It can differ from the number of turns.

### Threshold for a comparative claim

Only the independent confirmation set can qualify. It is a product threshold on twelve conversations, with one run per arm, and gives no population estimate. All six conditions must hold.

1. Deliver at least as many turns as each alternative.
2. Win more blind pairs against the skill than are lost, win at least four of six editor cases, and lose at most one more than are won on the published cases.
3. Earn more human wins than losses against the skill.
4. Keep median conversation time at most 10% above the skill and at or below Codex alone.
5. Obtain a human pick on every case that depends on playback and every extra cut.
6. Use requests supplied after the freeze by the owner or independently generated and checked against all earlier operation sequences.

The [underlying delivery protocol](../../../codex_rounds/protocol.md) describes the earlier briefs. We use them only for a regression check. The [verification record](checks.json) includes the wheel, the timing of each seal and the binary checks. FFmpeg was 9.0 throughout. The new comparisons use ffprobe 9.0.2 in every arm. The offline preflights checked access to media and tools. The timed client sessions still used model services. The creation pilot also used a local browser preview.

### Recompute the available evidence

From the repository root, run `python -m eval.replay_agents` with Python 3.12. It uses only the standard library. It checks the session counts, timing, token accounting and votes, then prints the totals for each completed test. The [input records](edits.json) omit protected material, so this command cannot recreate the edits or judge their quality.

Run `python eval/compare_edits.py` for both comparisons and the six criteria alone.
