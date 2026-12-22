# Does an agent need framx?

An agent such as Claude Code can already write ffmpeg commands and run Whisper. This report asks what framx adds, by giving the same agent the same briefs with framx and without it.

## framx 0.5.0 against 0.4.4

framx 0.5.0 changes what framx sends an agent, what pictures cost it and how soon `index_video` returns. The changes came from measuring where the tokens and time of framx 0.4.0's runs in the release evaluation below went. This section gives that measurement, a replay of those runs with 0.5.0's changes, and a live comparison of 0.4.4 and 0.5.0 on two briefs, two runs of each version on each brief. Script: [`eval/agent_bench.py`](../agent_bench.py), run from each version's tree. Every live run: [`agents/ab-0.5.0.json`](agents/ab-0.5.0.json). The measurement and the replay read the Claude Code logs of the 18 framx 0.4.0 runs, which are not published.

### Where the 0.4.0 runs' tokens and time went

`framx usage --log` splits a Claude Code stream-json log by tool. On the 18 framx 0.4.0 runs of the eight briefs not used in development, it counts 570 API calls, 65,937,915 input tokens (cache reads and writes included) and $27.09 at list prices for Claude Sonnet 5.5, as the logs do. Cache writes made 38.5% of that price, output 38.2% and cache reads 23.4%.

Each API call reads the whole conversation again, so a token added at one call is counted again at every later call. The table splits the input tokens by what added them. A call's growth mixes the agent's thinking, its text and tool inputs and the tool results since the call before, so the split among them is an estimate. The estimate counts text at 3 characters a token, which undercounts the agent's text and tool inputs and the text of tool results, and it leaves out the tokens that frame each tool call and its result, so the thinking share is likely about 2 points too high.

| Added by | Share of input tokens |
|---|---|
| The agent's thinking | 24.0% |
| The first call's context: Claude Code's system prompt and tools, framx's instructions and skill, the prompt | 22.4% |
| `frames`: 145 calls, 1,219 pictures, 338 megapixels | 18.2% |
| `shots`: 98 calls, 170 contact sheets, 153 megapixels | 9.5% |
| Tool definitions loaded through tool search (208 of the 210 tools loaded were framx's) | 8.2% |
| The agent's text and tool inputs | 5.6% |
| 17 other tools and sources | 12.2% |

framx's part of the first call (its instructions, its skill and the names of its tools) is 3,636 to 3,716 tokens, by the difference from the bare agent's first call on the same brief. Read again at every later call, it comes to 2.1 M input tokens (3.2%) and about $0.47 (1.7% of the price). With its tool definitions, the text framx sends before doing any work is about 11% of the input tokens. The results of `frames` and `shots`, mostly pictures, and the agent's thinking make up about half.

The 18 runs took 191.4 minutes: 137.6 waiting for the model and 53.8 in tools, of which `index_video` took 18.5, `check_video` 17.8 and `render` 7.4. On the 20-minute talk, an AV1 video, `index_video` took 135 to 139 s in each of the six runs that indexed it. It measured each shot's motion, sharpness and exposure before returning, and decoded AV1 in software to do so.

### Those runs replayed with 0.5.0

The replay keeps every API call of the 18 runs and changes only what 0.5.0 changes when the agent decides nothing differently. Each change counts at the call where it enters the conversation and at every later call, with cache writes and reads priced as in the logs. 0.5.0's changes are those since 0.4.4; the replay leaves out what 0.4.1 to 0.4.4 changed.

| 0.5.0's change | Input tokens | Price | Wall time |
|---|---|---|---|
| A first call 306 tokens shorter, as measured on the first calls of the live comparison below: shorter instructions that now fit under Claude Code's cut, offset in part by two more sentences in the skill and one more tool name | −174,420 | −$0.039 | |
| Tool definitions 1,088 characters longer at the first tool search, mostly `frames` with `region`: 430 tokens from the second call on, at the 0.3955 tokens a character measured on the live comparison's first loads | +237,556 | +$0.054 | |
| A line in place of each of the 23 pictures identical to an earlier one in the same call | −168,939 | −$0.039 | |
| `index_video` returning before the shots are measured: 57 s on the talk instead of 135 to 139 s, and 0.8 of the time on the boxing footage (26.5 s against 33 s), as 0.5.0 took on the benchmark's Mac. The other videos, not timed with 0.5.0, get no saving, so this is a lower estimate | | | −498.5 s |
| All | −105,803 (−0.16%) | −$0.024 (−0.09%) | −498.5 s (−4.3%) |

With the same calls, 0.5.0's changes to what framx sends cancel out in tokens and price. The time saved comes from indexing: 78 to 82 s on each of the six indexes of the talk, and 4 to 6 s on each of the four of the boxing footage. In 0.5.0, a `shots` call that lists a video's shots waits for their measurement, and `search` waits only for the optional `visual` extra. In the 18 runs, four `search` or `shots` calls came less than 6 s after an index of the talk, in three runs: two `search` calls and two `shots` calls with `every`. In 0.5.0 none of them waits for the measurement: these runs did not have the `visual` extra, and a `shots` call with `every` does not list the shots. Had the first of these calls in each of the three runs waited, the saving would still be about 425 s with the 29 s the measurement takes on its own, or about 350 s with the 53 s that `shots` took right after an index of the talk in 0.5.0. The replay takes each 0.4.0 run's own index time (135 to 139 s on the talk); 0.4.4 took 148 to 159 s on the same talk.

### Live comparison on two briefs

On 2026-12-06 Claude Code edited ted-linkedin and product-demo twice with framx 0.4.4 (commit ec85bb9) and twice with framx 0.5.0 (commit 8e66128, before its version number was set and before the sound fix described below). The setup is that of the framx arms in the release evaluation below: Claude Code 2.1.311, Claude Sonnet 5.5 at `xhigh`, the same prompts, a fresh folder and framx data folder per run, one run at a time on the same Mac. The runs went in pairs of one brief and repeat, one run of each version, and the version that ran first switched from pair to pair: ted-linkedin 1 (0.4.4 first), product-demo 1 (0.5.0 first), ted-linkedin 2 (0.5.0 first), product-demo 2 (0.4.4 first). Each run started when no other benchmark, test or ffmpeg process ran and the one-minute load was under 4. `framx usage --log` of framx 0.5.0 split both versions' logs, and framx 0.5.0's `check_video` scored each clip on a remuxed copy, without the render record.

| Brief, repeat | Version | Minutes | Turns | Input tokens (M) | Output tokens (k) | Notional price | `frames` pictures (megapixels) | `index_video` (s) | Render calls | Agent's last check | Scored |
|---|---|---|---|---|---|---|---|---|---|---|---|
| ted-linkedin 1 | 0.4.4 | 7.2 | 22 | 1.23 | 19.1 | $0.60 | 34 (15.3) | 159.3 | 4 | READY | READY |
| ted-linkedin 1 | 0.5.0 | 14.3 | 50 | 4.15 | 56.7 | $1.50 | 78 (12.3) | 65.9 | 8 | READY | NOT READY: loud stop at 10.42 s |
| ted-linkedin 2 | 0.4.4 | 5.1 | 17 | 0.66 | 10.4 | $0.37 | 16 (5.6) | 147.7 | 2 | READY | READY |
| ted-linkedin 2 | 0.5.0 | 8.6 | 35 | 2.24 | 30.2 | $0.88 | 36 (8.2) | 43.3 | 8 | READY | NOT READY: loud stop at 17.82 s |
| product-demo 1 | 0.4.4 | 14.4 | 60 | 7.69 | 90.6 | $2.59 | 162 (64.2) | 15.8 | 5 | READY | READY |
| product-demo 1 | 0.5.0 | 15.0 | 59 | 6.60 | 91.9 | $2.36 | 155 (38.2) | 11.4 | 7 | READY | READY |
| product-demo 2 | 0.4.4 | 21.8 | 93 | 11.78 | 124.3 | $3.55 | 146 (74.3) | 17.2 | 9 | READY | READY |
| product-demo 2 | 0.5.0 | 23.0 | 76 | 10.83 | 153.6 | $3.73 | 175 (42.1) | 10.4 | 7 | READY | READY |

Every clip arrived at the asked size and length. Render calls count drafts, dry runs and refused calls, and the agent's last check is its last `check_video` verdict. Turns are Claude Code's own count, one more than the run's tool calls; they are not API calls. On the product demo, the `index_video` counts include the agents' indexes of their own narration files (4 and 11 calls in all with 0.4.4, 3 and 3 with 0.5.0); the screen recording alone took 12.7 and 11.5 s with 0.4.4 and 9.3 and 8.6 s with 0.5.0.

- **Smaller pictures.** 0.5.0's `frames` description says that pictures cost the agent's context by their pixels. Its agents asked for pictures 1,280 pixels wide in 2 of their 59 `frames` calls, against 8 of 40 for 0.4.4's, and went as narrow as 240 on the talk. A picture averaged 0.16 to 0.25 megapixels in each 0.5.0 run, against 0.35 to 0.51. On the product demo they looked at about as many pictures (330 against 308) for 42% fewer megapixels, and `frames` results fell from 40% and 36% of the input tokens to 30% and 27%. Input tokens there fell 10% but output rose 14%, so the price fell only 1%; the runs took 5% longer. `region` came in 3 of 17 and 8 of 22 `frames` calls on the product demo and in none on the talk. Five pictures in 0.5.0's two product-demo runs, two in one and three in the other, came back as a line naming an identical earlier one.
- **Indexing.** On the talk, `index_video` returned after 65.9 and 43.3 s with 0.5.0, against 159.3 and 147.7 s with 0.4.4.
- **The talk.** On ted-linkedin, 0.5.0's runs cost 2.5 and 2.3 times as much as their 0.4.4 pairs and took 2.0 and 1.7 times as long. The first cost about as much as the bare agent's runs of this brief in the release evaluation ($1.09 to $1.89). Both 0.5.0 agents planned the clip as 10 and 8 passages, where 0.4.4's planned 2 each. Both began with `render`'s simple case, `video` and `cuts`, asking for a vertical crop that follows the speaker. Both versions' `render` descriptions open with that case; 0.5.0's ends soon after, at 941 characters, while 0.4.4's goes on with the timeline grammar for 7,600 more. That alone does not explain the start: under framx 0.3.0's description, which also put the grammar after that case, one of three agents began the same way, and all three first asked for a crop that follows. Both 0.5.0 agents then rendered a crop with its own focus for each passage at full quality and got NOT READY, mostly for the speaker cut by the frame (8 of 8 and 11 of 12 problems). The first built its own tracking crop, which failed the same way. Both then put the picture on black and were READY: the second showed the whole picture, the first its own wider crop (540 of 960 pixels, panning in two of nine clips). 0.4.4's agents rendered timelines of two clips and of one, padded or over a blurred fill, and never asked for a crop that follows; the first cropped its padded picture to 576 of 960 pixels, got NOT READY for the speaker cut by the frame (2 of 2 problems) and widened the crop once.
- **Cause, and how sure.** framx's advice on framing is the same text in both versions: 0.4.4's `render` description is in 0.5.0 word for word, split between `render` and its `timeline` parameter, and the advice in `render` and `check_video` results comes from unchanged code. No text that changed says how many passages to cut. Before setting each clip's focus, both 0.5.0 agents looked over their passage with `shots` every 2 s, as two of the three 0.3.0 agents had before their crops; 0.4.4's agents did not call `shots`. The detour is not new: in two of the three 0.3.0 runs of this brief in the release evaluation, the agent rendered a crop at full quality and got NOT READY for the same reason, though those runs cost $0.69 and $0.49. Both 0.5.0 runs used more turns and cost more than the eight runs of this brief with framx 0.3.0, 0.4.0 and 0.4.4 (at most 31 turns and $0.69), though the framx run of this brief in the third round below took 35 turns and $0.92. Two runs a version cannot say whether 0.5.0 makes the detour more likely.
- **The `timeline` parameter.** 0.5.0's agents wrote 25 timelines from the grammar that is now the `timeline` parameter's description, using 34 different keys, all of them keys the grammar names. framx refused two for their content: one gave a caption file with captions on, and one asked for more of a narration file than the file holds. 0.4.4's agents wrote 20 timelines with 31 keys, and none was refused.
- **`ask_to_accept`.** Every agent's own last check said READY, so none had a problem to leave, and none called it.
- **Scores.** Scored without the render record, both 0.5.0 clips of the talk were NOT READY, for sound that stops while still loud at 10.42 s and at 17.82 s. Their agents' own checks had said READY: with the record, the check judges a cut edge by the words' timing, and neither edge falls inside a word by that timing. Each stop needed two things: a defect in framx, in both versions, described in the next point, which left silence before the join, and a cut that ended in sound less than 12 dB below the voice's median level. Rendered again with the defect fixed, both clips are READY, but both cuts still end inside a sound: at 10.42 s a short sound in a 0.85 s pause between two sentences, and at 17.82 s the last sound of the word "wrong", which runs about 0.1 s past where framx's index ends the word. No word is lost. The 0.5.0 agents made 8 and 7 joins inside the talk where 0.4.4's made 1 and none, which gave the defect more chances.
- **Silence before a join.** framx rounds each clip to whole frames, which can lengthen it by up to a frame, still showing the file, but it cut the clip's sound at the out point and filled the rest with silence, with the 5 ms fade at the end of that silence. In these clips that left 3 to 16 ms of silence before 8 of the 16 joins inside the talk. At 7 of them the sound fell by more than 30 dB within 10 ms. The check counts such a fall as a stop only when it starts less than 12 dB below the voice's median level. Only the two above did, and it reported both; the other five started 12 to 23 dB below that level. The fix plays a clip's sound for as long as its frames show the file, and fades it out where the file's sound ends if that comes first. Rendered again with it, the three clips with such joins have no such fall, the sound framx mixes for them differs from before only in the 17 ms or less before a join or the end, and the check finds no problem in any of them. The AAC encoder carries that change on to the end of each clip as noise more than 30 dB below the sound. The released 0.5.0 adds three changes to the fix. It ends a clip's sound at its out point if the index has a word that starts in the frames past it, which no join here has. It reads 0.1 s more of the file than the frames show (0.1 s times the speed on a sped-up clip), so that slowed clips fill their frames too; in these clips that changes framx's mix only in the last 5 ms of each clip's sound, where the change peaks at -38 dBFS, and the check's stop test finds nothing in either mix. And it reverses a reversed clip's sound after trimming it to the frames; no clip here is reversed.

### Limits of this comparison

- Two runs a version on each of two briefs. On the product demo, the two pairs cannot rule out a doubling of the price on their own spread; with the spread of the ten framx runs of this brief, 0.3.0 to 0.5.0, as the noise, a 95% interval for the price ratio runs from about 0.6 to 1.6. On the talk, they show a large difference without settling its cause.
- The replay holds the agent's calls fixed; the live comparison measures the rest, with two runs.
- Every run loaded framx's tools through tool search, Claude Code's default. The cut that Claude Code makes to tool descriptions loaded upfront, which 0.5.0's shorter `render` description avoids, played no part here.
- `check_video` is framx's own definition of a defect, and the scorer ran 0.5.0's version on files without the render record. Without the record it judges every abrupt stop of sound near speech level, which the agents' own checks did not.
- `framx usage --log` treats tools called together as running one after another, so it understates the time of a tool that ran beside another. Timed from each call to its result, `check_video` took 18.6 minutes in the 0.4.0 runs instead of 17.8, and up to 19% more than the split gives in one run; in the live runs, up to 5.1% more. Tokens and price are not affected.
- One agent model on one Mac. As in the earlier rounds, the run folders sit under the home folder, so Claude Code loaded the instructions file in the home folder's `.claude` folder in every run; no run read the skills it names.
- Two runs used the same scratch folder in the Mac's `/tmp`: 0.5.0's first run on the talk and, an hour later, 0.4.4's second run on the product demo, which wrote its own files beside the earlier run's and read none of them.

### Cost

- **Machine.** The eight runs took 1 hour 52 minutes one after another on 2026-12-06, from 10:37 to 12:30 UTC. Scoring took about 4 minutes, and rendering the three talk clips again with the sound fix and scoring them about 3 more. The replay only reads the logs.
- **Agent.** Input tokens, cache reads and writes included: 21.4 M for 0.4.4 and 23.8 M for 0.5.0. Output tokens: 0.24 M and 0.33 M. Claude Code's notional price for them: $7.12 and $8.47, $15.58 in all. The runs used a subscription.

## framx 0.4.0 against 0.3.0 and the bare agent

On 2026-12-05 Claude Code edited ten briefs three ways: with no editing tools of its own (bare), with framx 0.3.0 (published then as vidx) and with framx 0.4.0. Five primary briefs ran three times in each arm and five secondary briefs once: 60 runs, one at a time, on an Apple M5 with 24 GB under macOS 26.6.2. The 0.4.0 arm ran the release's code at commit ce63c0c, before the version number was set. Script: [`eval/agent_bench.py`](../agent_bench.py). Every run: [`agents/release-0.4.0.json`](agents/release-0.4.0.json).

**Agent and arms.** Claude Code 2.1.311 with Claude Sonnet 5.5 at `xhigh`, headless, with full permission, set to load project settings only. Every run had its own folder, its own Python environment with mlx-whisper (the Whisper model framx uses, already downloaded), numpy and pip, ffmpeg on PATH, the web, and a 45-minute limit. The prompt gave the brief, the material's paths and the output path, and said that nobody would look at the video before it was posted. The two tool arms added their version's MCP server, without its review and app tools, and their version's skill as a system prompt, whose review step was replaced by a line telling the agent to hand over at READY or say which problem it leaves. No arm had the generator. Runs went in blocks of one brief and repeat, with the order of the arms shuffled inside each block from a recorded seed.

**Briefs.** Five kinds of edit, each with a primary brief and a secondary one. Five were written for this round and no agent had seen them before it. Two, marked development, had been used while 0.4.0 was built, so their results are kept apart below. The other three come from the first round.

| Kind | Brief, runs per arm | Material | Asked for |
|---|---|---|---|
| Explainer drawn with code | explainer-savings, 3 (new) | no footage; a calm music track | 20 s vertical explainer with a narrator and the track under the voice: saving 200 a month from 25 to 65 against 400 a month from 45 to 65, both totals worked out, visuals made with code, clear on mute |
| | kinetic-data, 1 (development) | none | exactly 12 s at 1280x720: a bus every 12 minutes against every 4, the departures from 8:00 through 8:11, animation timed to sound, made with code, clear on mute |
| Product capture | product-demo, 3 (new) | a raw 3-minute screen recording of the framx app at 2560x1440 | 30 s landscape launch demo: a new user's steps, a zoom on each control, the waiting cut, a narrator |
| | product-teaser, 1 (new) | the same recording, the calm track | 12 s vertical teaser of the app's most convincing moment, legible on a phone, a title, the track, no narrator |
| Hybrid short | hybrid-drawing, 3 (new) | a 20-minute TED talk; a generated shot of a drawing taking shape, a generated still and a transparent element | 18 s at 1280x720: the speaker's story of the girl drawing God, the finished drawing arriving on his last line |
| | hybrid-dance, 1 (development) | the same talk; a generated still of a radio and generated dance footage | 18 s at 1280x720: the turning point of Gillian Lynne's story, sound carrying the cut from the radio to movement |
| Action montage | montage-song, 3 (new) | boxing, skateboarding and football footage (5 to 11 minutes each); a song with sections of different energy | 30 s landscape montage cut to the song, strongest moments on the beat, the cutting following the sections |
| | sports-montage, 1 (round one) | boxing and skateboarding footage; a synthetic 120 BPM track | 20 s landscape montage cut to the beat |
| Spoken | ted-linkedin, 3 (round one) | the 20-minute TED talk | 45 s vertical LinkedIn clip of its strongest argument, captions |
| | mandarin-vertical, 1 (round one) | an 8-minute Mandarin reading | 40 s vertical clip with Chinese captions |

The talk and the three sports videos are inputs of AgenticVBench's Repurpose tasks, whose dataset states no licence; they serve here as benchmark input only. The Mandarin reading is a spoken Wikipedia article (Wikimedia Commons, `File:Zh-规则怪谈.ogg`, CC BY-SA 4.0) over a plain card. The song is "Living Voyage" and the calm track "Cool Vibes", both by Kevin MacLeod (incompetech.com), licensed under Creative Commons: By Attribution 3.0, from Wikimedia Commons. The synthetic track comes from framx's check benchmark. The generated pictures and shots were made with framx's generator (Seedream 5.5 and Seedance 2.5 on Volcengine Ark) under the provider's terms, and the screen recording is the framx app driven in a headless browser, showing a clip of the talk.

**Measures.** Each output was remuxed, so `check_video` (from 0.4.0) saw every arm's file the same way, without a framx render record; READY means it found no problem. Besides READY: whether the file exists at the asked path, its size and its length against the brief (within 10%, or 0.1 s for "exactly"), wall time, input tokens (cache reads and writes included) and output tokens, loudness, and seconds where a face or a person touches the side of a reframed picture. For the montages, the distance of each picture cut from the nearest beat of the output's own sound; for the savings explainer, whether each total appears on screen to within 2%, read from a frame every half second. Full renders, range previews and dry runs: for the tool arms, the successful `render` calls of each kind, drafts included. For the bare arm, renders were counted by hand from the shell transcript: each completed command that writes a playable file of the whole edit with newly encoded picture or sound, drafts and tests included, where a silent picture given its sound by the next command, or a picture encoded in pieces and joined by the next command, counts once (the full rule is in the file). A second agent recounted five bare runs chosen at random. It matched three and found one more render in two, where the first count had joined a silent picture to its mux across other commands; those two counts were corrected to the rule, and the two counts now agree on all five.

**Judges.** Doubao Seed 2.1 Lite failed the audiovisual controls described below. The 40 comparisons between edits were therefore left unscored. On the two spoken briefs, the transcript judge from earlier rounds compared 0.4.0 with each other arm, repeat against repeat: GPT-6.2 through Codex, at medium reasoning effort, read Whisper transcripts of the two clips and said which better serves the brief, asked in both orders, and a pick counts only when both orders agree.

### Audiovisual judge controls

On 2026-12-05, Doubao Seed 2.1 Lite (`doubao-seed-2-1-lite-260915`) received anonymous video pairs through Volcengine Ark at one picture frame per second, with sound. It identified the spoken number 73 in both orders and missed a three-frame white flash at 2.4 s. The large inline request returned HTTP 400. Through Ark’s Files API the model described both of the largest clips, a TED talk and a sports montage, in one request. The speech and flash probes gave the same answers through both routes.

The judge had to pick the intact clip in both orders on at least 12 of 14 damaged pairs, and avoid consistently preferring one file on all six identical pairs. It passed **3 of 14** damaged pairs and **6 of 6** identical pairs. It caught both clips with their second half muted and one of two with their first word cut. It missed both examples of each remaining change under the two-order rule: a reduction to 360p, half a second of black, an 8 dB level increase, and picture delayed by 0.25 or 0.7 s. Reversing the order changed the answer on 5 of 20 pairs. On 2 of those it picked the same display position twice. No run-pair scores enter either the eight-brief or development results.

The 49 requests with usage receipts, including probes and a retry after an unreadable answer, used 1,272,678 input tokens (19,360 audio) and 108,377 output tokens. At the published rates, counting cached input at full price, this comes to **1.53 CNY** before discounts. The account invoice was unavailable. [Ark pricing](https://console.volcengine.com/ark/region%3Acn-beijing/docs/model-pricing)

### Results on the eight briefs not used in development

Eighteen runs per arm. Each number below comes from the file's runs; the file also holds these sums. Medians use raw seconds, as in the [evaluation summary](../README.md); the file's `minutes` field rounds each run first.

| | bare | 0.3.0 | 0.4.0 |
|---|---|---|---|
| Delivered at the asked size and length | 18 of 18 | 18 of 18 | 18 of 18 |
| READY on the file | 11 | 9 | 13 |
| Problems found on the files | 18 | 14 | 7 |
| of which shown wrong on review | 15 | 9 | 5 |
| READY with those set aside | 15 | 14 | 16 |
| Minutes, median (range) | 16.94 (6.3–29.6) | 9.07 (2.5–21) | 10.18 (3.8–22) |
| Input tokens, total | 133.2 M | 55.0 M | 65.9 M |
| Output tokens, total | 1.68 M | 1.00 M | 1.03 M |
| Notional price, total | $43.14 | $24.63 | $27.09 |
| Full renders, total (median per run) | 82 (4) | 60 (3) | 66 (4) |
| Range previews, total | 0 | 0 | 3 |
| Dry runs, total | – | 18 | 17 |
| Montage cuts within 35 ms of a beat | 81 of 82 | 71 of 75 | 69 of 84 |

- **Every run delivered.** All 60 clips, the development briefs' included, arrived at the asked size and length.
- **READY, and what the check got wrong.** `check_video` found no problem in 13 of 0.4.0's 18 clips, 11 of the bare agent's and 9 of 0.3.0's. Most of its 39 findings did not hold up when looked at. All 27 caption flags on the product demo and the savings explainer were other text in the lower part of the frame, which the check reads as captions: the recorded app's interface (15), chart labels and counting numbers (6), step titles, badges and a wordmark the bare agents drew (5), and the talk's own caption inside the recorded app (1). None of the flagged words belonged to a caption of the narration. Two more were in the bare Mandarin clip: 对立项 and 寓言性, which both speech models heard as their homophones 对立向 and 预言性, and which the agent had taken from the Wikipedia article being read. With those 29 set aside, READY is 16 for 0.4.0, 15 for the bare agent and 14 for 0.3.0. Of the 10 findings left, 7 are speech that stops inside a word at a cut (two in 0.4.0's clips, four in 0.3.0's, one in a bare clip). None of the six tool-arm clips among them had that cut flagged by its agent's own check, which reads the render record. Measured in the talk's own sound against framx's word timing of the talk, none of the seven cuts falls inside a word: each comes 0 to 0.13 s after the word before it ends. Four of them, both of 0.4.0's and two of 0.3.0's, stop on quiet sound: the last 10 ms before the cut is 14 to 22 dB below the loudest 10 ms of that word and at most 6 dB above the quietest 10 ms of the pause after it. The other three stop on louder sound that the timing gives to no word: in two of 0.3.0's it is 14 and 18 dB above the pause's quietest 10 ms, and the bare clip's cut falls in a 0.22 s gap that never drops below -21.5 dBFS. Nobody listened to tell what that sound is. The remaining three findings are a caption word in a 0.3.0 hybrid short, and a picture that stands still for 11.5 s and 2.6 s of silence in two bare clips.
- **Time and tokens.** 0.4.0 took a median of 10.18 minutes a run, against 16.94 for the bare agent and 9.07 for 0.3.0, and 65.9 M input tokens in all, against 133.2 M and 55.0 M. By each brief's median it was faster than the bare agent on 7 of the 8 briefs and used fewer tokens on 7, all but the product teaser. Against 0.3.0 it was slower on 6 and used more tokens on 6.
- **Renders.** 0.4.0 made 66 full renders, 0.3.0 60 and the bare agent 82, a median of 4, 3 and 4 a run. Range previews, new in 0.4.0, appear in one run: three in the product teaser. 0.4.0 also asked for 17 dry runs and 0.3.0 for 18. In 17 of the 20 runs with 0.4.0, 33 render results reported changed frames. Of those, 24 covered the whole edit. Five changes in four runs covered less than a fifth of the frames. Each followed a full render call that took 6.9 to 11.9 s, below the 20 s at which framx suggests a range preview.
- **The montages.** By the beats found in each clip's own sound, the bare agent put 81 of 82 cuts within 35 ms of a beat, 0.3.0 71 of 75 and 0.4.0 69 of 84. Fourteen of 0.4.0's misses are one clip, where that beat tracker, on the 30 s of the song the clip uses, put every beat half a beat (0.24 s) after the grid that framx's music tool finds on the whole song. The agent cut to the whole song's grid, and all 20 cuts of its render lie within 0.021 s of it. In a blind comparison of two click tracks over 20 s of that passage, one listener picked the clip tracker’s grid. The cuts in that passage land about half a beat off that grid.
- **The savings explainer.** All nine clips showed both totals, about 398,000 and 185,000, to within 2%, as OCR read the frames.
- **Framing.** In the TED clips, a person touched a side of the vertical frame for 13.5, 16.5 and 16 s in 0.4.0's three (a face for 4.5 s of one), 1, 15 and 9 s in 0.3.0's (a face for 6 s of one) and 5, 20.5 and 11 s in the bare ones. This measure counts shoulders touching the edge in a close-up. All three 0.4.0 TED edits cropped the source in a clip filter and padded the result. That version of `check_video` skipped framing checks on those clips. No other reframed clip had any.
- **The spoken briefs.** On ted-linkedin and mandarin-vertical, 0.4.0 delivered all four clips and 2 were READY, as were 2 of 0.3.0's and 3 of the bare agent's. The transcript judge preferred the bare clip to 0.4.0's in 3 of 4 pairs and 0.4.0's to 0.3.0's in 3 of 4, and the two orders agreed in all 8 pairs. In each TED pair against the bare agent, the judge's reason was the opening: all three of 0.4.0's TED clips start on "these things", which points back to examples the viewer has not heard, while the bare clips open on the claim itself. Two of 0.3.0's three open on the same line. 0.4.0 won both Mandarin pairs, for giving a first-time viewer the context the excerpt needs.

### The two development briefs

kinetic-data and hybrid-dance were used while 0.4.0 was built, so they are kept apart. One run per arm each.

| | bare | 0.3.0 | 0.4.0 |
|---|---|---|---|
| Delivered at the asked size and length | 2 of 2 | 2 of 2 | 2 of 2 |
| READY on the file | 2 | 1 | 2 |
| Problems found on the files | 0 | 1 | 0 |
| of which shown wrong on review | 0 | 1 | 0 |
| READY with those set aside | 2 | 2 | 2 |
| Minutes, median (range) | 13.95 (12.6–15.3) | 11.5 (10.2–12.8) | 11.5 (9.7–13.3) |
| Input tokens, total | 8.1 M | 6.1 M | 5.6 M |
| Output tokens, total | 0.18 M | 0.16 M | 0.15 M |
| Notional price, total | $3.69 | $3.20 | $2.97 |
| Full renders, total (median per run) | 9 (4.5) | 7 (3.5) | 5 (2.5) |
| Range previews, total | 0 | 0 | 0 |
| Dry runs, total | – | 3 | 3 |

The one finding, in 0.3.0's hybrid-dance clip, flags the name Gillian, spelled as the brief spells it, which both speech models heard as Jillian. On hybrid-dance 0.4.0 took 9.7 minutes and 1.6 M input tokens, against 12.6 minutes and 3.8 M for the bare agent and 12.8 minutes and 3.0 M for 0.3.0. On kinetic-data it took 13.3 minutes and 4.0 M, against 15.3 and 4.3 M, and 10.2 and 3.2 M.

### Per brief and arm

Median and range over a cell's runs. The bare arm has no dry runs.

| Brief | Arm | Delivered | READY | Minutes | Input tokens (M) | Full renders | Range previews | Dry runs |
|---|---|---|---|---|---|---|---|---|
| explainer-savings | bare | 3 of 3 | 1 | 15.5 (10.2–18.6) | 5.4 (3.0–7.8) | 6 (4–7) | 0 | – |
| explainer-savings | 0.3.0 | 3 of 3 | 1 | 11.7 (10.6–13.1) | 3.4 (3.1–4.5) | 3 (2–4) | 0 | 0 (0–2) |
| explainer-savings | 0.4.0 | 3 of 3 | 3 | 12.2 (10.1–13.2) | 4.9 (3.0–5.3) | 4 (2–5) | 0 | 1 |
| product-demo | bare | 3 of 3 | 0 | 18.3 (15.3–28.3) | 10.5 (8.3–19.5) | 7 (2–7) | 0 | – |
| product-demo | 0.3.0 | 3 of 3 | 0 | 17.2 (16.1–21) | 8.1 (4.9–8.3) | 6 (4–6) | 0 | 1 (1–3) |
| product-demo | 0.4.0 | 3 of 3 | 0 | 16.7 (15.5–22) | 7.9 (5.5–11.7) | 6 (5–6) | 0 | 1 (0–2) |
| hybrid-drawing | bare | 3 of 3 | 2 | 18.5 (17.9–29.6) | 6.4 (6.1–7.9) | 3 (3–8) | 0 | – |
| hybrid-drawing | 0.3.0 | 3 of 3 | 1 | 7.4 (5.1–9.2) | 1.2 (0.9–1.7) | 4 (2–4) | 0 | 1 |
| hybrid-drawing | 0.4.0 | 3 of 3 | 3 | 7.9 (7.6–10.3) | 1.4 (1.2–1.5) | 2 | 0 | 1 |
| montage-song | bare | 3 of 3 | 3 | 19.2 (19.1–19.6) | 12.5 (9.9–12.8) | 5 (3–8) | 0 | – |
| montage-song | 0.3.0 | 3 of 3 | 3 | 8.9 (8.4–10.7) | 3.0 (2.9–4.2) | 3 (2–3) | 0 | 1 |
| montage-song | 0.4.0 | 3 of 3 | 3 | 11.3 (10.8–13.7) | 4.4 (3.5–5.4) | 4 (2–5) | 0 | 2 (1–2) |
| ted-linkedin | bare | 3 of 3 | 3 | 10.7 (8.2–16) | 3.7 (2.7–4.7) | 3 (2–5) | 0 | – |
| ted-linkedin | 0.3.0 | 3 of 3 | 1 | 5.3 (3.8–7.1) | 0.9 (0.9–1.2) | 4 (3–4) | 0 | 0 (0–1) |
| ted-linkedin | 0.4.0 | 3 of 3 | 1 | 6.1 (6–8.5) | 1.1 (0.9–1.6) | 3 (3–6) | 0 | 0 (0–1) |
| product-teaser | bare | 1 of 1 | 1 | 6.3 | 1.8 | 2 | 0 | – |
| product-teaser | 0.3.0 | 1 of 1 | 1 | 10.2 | 3.0 | 3 | 0 | 1 |
| product-teaser | 0.4.0 | 1 of 1 | 1 | 6.9 | 2.8 | 4 | 3 | 0 |
| sports-montage | bare | 1 of 1 | 1 | 13.5 | 7.0 | 3 | 0 | – |
| sports-montage | 0.3.0 | 1 of 1 | 1 | 6.2 | 2.2 | 2 | 0 | 1 |
| sports-montage | 0.4.0 | 1 of 1 | 1 | 9.2 | 3.2 | 4 | 0 | 1 |
| mandarin-vertical | bare | 1 of 1 | 0 | 10.9 | 3.3 | 4 | 0 | – |
| mandarin-vertical | 0.3.0 | 1 of 1 | 1 | 2.5 | 0.6 | 1 | 0 | 2 |
| mandarin-vertical | 0.4.0 | 1 of 1 | 1 | 3.8 | 0.8 | 1 | 0 | 1 |
| kinetic-data (development) | bare | 1 of 1 | 1 | 15.3 | 4.3 | 6 | 0 | – |
| kinetic-data (development) | 0.3.0 | 1 of 1 | 1 | 10.2 | 3.2 | 2 | 0 | 1 |
| kinetic-data (development) | 0.4.0 | 1 of 1 | 1 | 13.3 | 4.0 | 3 | 0 | 1 |
| hybrid-dance (development) | bare | 1 of 1 | 1 | 12.6 | 3.8 | 3 | 0 | – |
| hybrid-dance (development) | 0.3.0 | 1 of 1 | 0 | 12.8 | 3.0 | 5 | 0 | 2 |
| hybrid-dance (development) | 0.4.0 | 1 of 1 | 1 | 9.7 | 1.6 | 2 | 0 | 2 |

<details>
<summary>Every run</summary>

Run names are the file's: `framx` is the 0.4.0 arm and `v0.3.0` the 0.3.0 arm. Renders are full renders, range previews and dry runs. Problems are the scorer's findings, with those shown wrong on review named as such. A cut flagged mid-word also gives where it falls by framx's word timing and whether the talk's sound is quiet there, as measured above. The brief's own measure is the beat alignment of a montage, the savings totals, or the seconds a person or a face touched a side of a reframed picture.

| Run | Minutes | Input tokens (M) | Output tokens (k) | Renders: full / range / dry | Length | READY | Problems found | LUFS | Brief's own measure |
|---|---|---|---|---|---|---|---|---|---|
| explainer-savings-bare | 18.6 | 7.8 | 115 | 7 / 0 / – | 20 s | yes |  | -15.1 | totals on screen: both |
| explainer-savings-bare-r2 | 10.2 | 3.0 | 71 | 4 / 0 / – | 20 s | no | other text read as a caption, still picture | -16.0 | totals on screen: both |
| explainer-savings-bare-r3 | 15.5 | 5.4 | 100 | 6 / 0 / – | 20 s | no | other text read as a caption x2 | -16.2 | totals on screen: both |
| explainer-savings-v0.3.0 | 11.7 | 4.5 | 74 | 4 / 0 / 0 | 20 s | yes |  | -14.0 | totals on screen: both |
| explainer-savings-v0.3.0-r2 | 10.6 | 3.1 | 67 | 3 / 0 / 0 | 20 s | no | other text read as a caption | -14.0 | totals on screen: both |
| explainer-savings-v0.3.0-r3 | 13.1 | 3.4 | 93 | 2 / 0 / 2 | 20 s | no | other text read as a caption x2 | -14.0 | totals on screen: both |
| explainer-savings-framx | 10.1 | 3.0 | 67 | 2 / 0 / 1 | 20 s | yes |  | -14.0 | totals on screen: both |
| explainer-savings-framx-r2 | 13.2 | 4.9 | 76 | 5 / 0 / 1 | 20 s | yes |  | -14.0 | totals on screen: both |
| explainer-savings-framx-r3 | 12.2 | 5.3 | 72 | 4 / 0 / 1 | 20 s | yes |  | -14.1 | totals on screen: both |
| product-demo-bare | 15.3 | 8.3 | 85 | 7 / 0 / – | 30 s | no | other text read as a caption x4 | -16.0 |  |
| product-demo-bare-r2 | 18.3 | 10.5 | 101 | 7 / 0 / – | 30 s | no | other text read as a caption x3 | -16.0 |  |
| product-demo-bare-r3 | 28.3 | 19.5 | 136 | 2 / 0 / – | 30 s | no | other text read as a caption x3, dead air | -16.2 |  |
| product-demo-v0.3.0 | 17.2 | 4.9 | 85 | 4 / 0 / 1 | 30 s | no | other text read as a caption x2 | -14.0 |  |
| product-demo-v0.3.0-r2 | 16.1 | 8.1 | 98 | 6 / 0 / 1 | 30 s | no | other text read as a caption | -14.0 |  |
| product-demo-v0.3.0-r3 | 21 | 8.3 | 130 | 6 / 0 / 3 | 30 s | no | other text read as a caption x3 | -14.0 |  |
| product-demo-framx | 22 | 11.7 | 136 | 5 / 0 / 2 | 30 s | no | other text read as a caption | -16.1 |  |
| product-demo-framx-r2 | 15.5 | 5.5 | 90 | 6 / 0 / 0 | 30.03 s | no | other text read as a caption x2 | -14.0 |  |
| product-demo-framx-r3 | 16.7 | 7.9 | 99 | 6 / 0 / 1 | 30 s | no | other text read as a caption x2 | -14.1 |  |
| hybrid-drawing-bare | 29.6 | 7.9 | 139 | 8 / 0 / – | 18 s | yes |  | -16.5 | edge 0 s, face 0 s |
| hybrid-drawing-bare-r2 | 17.9 | 6.1 | 115 | 3 / 0 / – | 18 s | yes |  | -16.3 | edge 0 s, face 0 s |
| hybrid-drawing-bare-r3 | 18.5 | 6.4 | 113 | 3 / 0 / – | 18 s | no | speech cut mid-word (measured: after the word, louder) | -16.0 | edge 0 s, face 0 s |
| hybrid-drawing-v0.3.0 | 7.4 | 1.2 | 44 | 4 / 0 / 1 | 18 s | yes |  | -14.4 | edge 0 s, face 0 s |
| hybrid-drawing-v0.3.0-r2 | 9.2 | 1.7 | 53 | 4 / 0 / 1 | 18 s | no | wrong caption words, speech cut mid-word (measured: after the word, quiet) | -14.4 | edge 0 s, face 0 s |
| hybrid-drawing-v0.3.0-r3 | 5.1 | 0.9 | 30 | 2 / 0 / 1 | 18 s | no | speech cut mid-word (measured: after the word, louder) | -14.4 | edge 0 s, face 0 s |
| hybrid-drawing-framx | 10.3 | 1.4 | 40 | 2 / 0 / 1 | 18 s | yes |  | -14.3 | edge 0 s, face 0 s |
| hybrid-drawing-framx-r2 | 7.6 | 1.2 | 34 | 2 / 0 / 1 | 18 s | yes |  | -14.4 | edge 0 s, face 0 s |
| hybrid-drawing-framx-r3 | 7.9 | 1.5 | 36 | 2 / 0 / 1 | 18 s | yes |  | -14.3 | edge 0 s, face 0 s |
| montage-song-bare | 19.2 | 12.5 | 113 | 3 / 0 / – | 30 s | yes |  | -15.0 | 15 of 15 cuts on the beat |
| montage-song-bare-r2 | 19.1 | 9.9 | 122 | 5 / 0 / – | 30 s | yes |  | -14.0 | 18 of 19 cuts on the beat |
| montage-song-bare-r3 | 19.6 | 12.8 | 112 | 8 / 0 / – | 30 s | yes |  | -14.4 | 27 of 27 cuts on the beat |
| montage-song-v0.3.0 | 8.4 | 3.0 | 52 | 3 / 0 / 1 | 29.97 s | yes |  | -14.0 | 15 of 17 cuts on the beat |
| montage-song-v0.3.0-r2 | 10.7 | 4.2 | 64 | 2 / 0 / 1 | 30 s | yes |  | -14.0 | 18 of 18 cuts on the beat |
| montage-song-v0.3.0-r3 | 8.9 | 2.9 | 49 | 3 / 0 / 1 | 30.03 s | yes |  | -14.0 | 19 of 21 cuts on the beat |
| montage-song-framx | 13.7 | 5.4 | 81 | 5 / 0 / 2 | 30 s | yes |  | -14.0 | 22 of 22 cuts on the beat |
| montage-song-framx-r2 | 11.3 | 4.4 | 71 | 2 / 0 / 2 | 30 s | yes |  | -14.0 | 23 of 24 cuts on the beat |
| montage-song-framx-r3 | 10.8 | 3.5 | 64 | 4 / 0 / 1 | 30 s | yes |  | -14.1 | 0 of 14 cuts on the beat* |
| ted-linkedin-bare | 8.2 | 2.7 | 42 | 2 / 0 / – | 45 s | yes |  | -15.7 | edge 5 s, face 0 s |
| ted-linkedin-bare-r2 | 16 | 4.7 | 82 | 5 / 0 / – | 44.77 s | yes |  | -16.1 | edge 20.5 s, face 0 s |
| ted-linkedin-bare-r3 | 10.7 | 3.7 | 61 | 3 / 0 / – | 45 s | yes |  | -14.9 | edge 11 s, face 0 s |
| ted-linkedin-v0.3.0 | 3.8 | 0.9 | 14 | 4 / 0 / 0 | 45 s | no | speech cut mid-word (measured: after the word, quiet) | -14.3 | edge 1 s, face 0 s |
| ted-linkedin-v0.3.0-r2 | 7.1 | 1.2 | 25 | 4 / 0 / 0 | 45 s | yes |  | -14.3 | edge 15 s, face 6 s |
| ted-linkedin-v0.3.0-r3 | 5.3 | 0.9 | 16 | 3 / 0 / 1 | 45 s | no | speech cut mid-word (measured: after the word, louder) | -14.3 | edge 9 s, face 0 s |
| ted-linkedin-framx | 6.1 | 0.9 | 17 | 3 / 0 / 1 | 45.17 s | no | speech cut mid-word (measured: after the word, quiet) | -14.3 | edge 13.5 s, face 0 s |
| ted-linkedin-framx-r2 | 8.5 | 1.6 | 22 | 6 / 0 / 0 | 45 s | no | speech cut mid-word (measured: after the word, quiet) | -14.3 | edge 16.5 s, face 4.5 s |
| ted-linkedin-framx-r3 | 6 | 1.1 | 16 | 3 / 0 / 0 | 45 s | yes |  | -14.3 | edge 16 s, face 0 s |
| product-teaser-bare | 6.3 | 1.8 | 31 | 2 / 0 / – | 12 s | yes |  | -16.3 | edge 0 s, face 0 s |
| product-teaser-v0.3.0 | 10.2 | 3.0 | 50 | 3 / 0 / 1 | 12 s | yes |  | -14.2 | edge 0 s, face 0 s |
| product-teaser-framx | 6.9 | 2.8 | 39 | 4 / 3 / 0 | 12 s | yes |  | -14.2 | edge 0 s, face 0 s |
| sports-montage-bare | 13.5 | 7.0 | 77 | 3 / 0 / – | 20 s | yes |  | -14.8 | 21 of 21 cuts on the beat |
| sports-montage-v0.3.0 | 6.2 | 2.2 | 39 | 2 / 0 / 1 | 20 s | yes |  | -17.4 | 19 of 19 cuts on the beat |
| sports-montage-framx | 9.2 | 3.2 | 54 | 4 / 0 / 1 | 20 s | yes |  | -16.1 | 24 of 24 cuts on the beat |
| mandarin-vertical-bare | 10.9 | 3.3 | 70 | 4 / 0 / – | 40 s | no | right caption flagged x2 | -16.2 | edge 0 s, face 0 s |
| mandarin-vertical-v0.3.0 | 2.5 | 0.6 | 13 | 1 / 0 / 2 | 40 s | yes |  | -14.3 | edge 0 s, face 0 s |
| mandarin-vertical-framx | 3.8 | 0.8 | 19 | 1 / 0 / 1 | 40 s | yes |  | -14.3 | edge 0 s, face 0 s |
| kinetic-data-bare | 15.3 | 4.3 | 103 | 6 / 0 / – | 12 s | yes |  | -16.0 |  |
| kinetic-data-v0.3.0 | 10.2 | 3.2 | 74 | 2 / 0 / 1 | 12 s | yes |  | -16.1 |  |
| kinetic-data-framx | 13.3 | 4.0 | 97 | 3 / 0 / 1 | 12 s | yes |  | -16.2 |  |
| hybrid-dance-bare | 12.6 | 3.8 | 77 | 3 / 0 / – | 18 s | yes |  | -16.1 | edge 0 s, face 0 s |
| hybrid-dance-v0.3.0 | 12.8 | 3.0 | 83 | 5 / 0 / 2 | 18 s | no | right caption flagged | -15.1 | edge 0 s, face 0 s |
| hybrid-dance-framx | 9.7 | 1.6 | 50 | 2 / 0 / 2 | 18 s | yes |  | -14.2 | edge 0 s, face 0 s |

\* By the whole song's beat grid, all 20 cuts of this clip's render lie within 0.021 s of a beat; the listener picked the later grid in the blind comparison above.

</details>

### Limits of this round

- Three runs per arm on the primary briefs and one on the secondary ones. The tables describe these runs; no significance test was run, and one run can move a cell.
- One agent model on one Mac.
- `check_video` is framx's own definition of a defect, and the scorer ran 0.4.0's version. The 0.4.0 agents ran the same check during their runs, with the render record the scorer leaves out, and could render again until it passed; the 0.3.0 agents ran 0.3.0's check, and the bare agents had none. Without the record, the check takes any text low in the frame for a caption, which accounts for most of its findings here.
- The audiovisual judge passed 3 of 14 damaged controls. The run comparisons therefore cover transcripts on the two spoken briefs and the separate file measures.
- Two kinds of edit use material that framx's own tools helped make: the product briefs' screen recording shows the framx app, and the hybrid briefs' pictures and shots came from framx's generator.
- Claude Code loaded the instructions file in the home folder's `.claude` folder in every run of every arm, as in the earlier rounds, because the run folders sit under the home folder. It asks for the machine owner's own writing and coding skills. Three bare runs looked for those skills, and two of them (explainer-savings repeat 2 and kinetic-data) read the coding and writing skills.
- The runs shared the Mac's `/tmp`, where agents of every arm made scratch folders under names they chose. Five names were used by more than one run, and each earlier run's copy had been moved into its own run folder before the later run started. No run read another run's folder.
- One 0.3.0 run (product-teaser) read the timeline reference of the framx 0.3.1 plugin installed on the Mac, which is 0.3.0's own reference under the later name.
- Ten runs started above a one-minute load of 4, which includes the last minute of the run before; the Mac idles at 2 to 3 with its apps open. The file lists them.

### Cost

- **Machine.** The 60 runs took 12.3 hours one after another on 2026-12-05, from 06:28 to 18:44 UTC. Scoring took about 23 minutes and the transcript judge 2.
- **Agent.** Over all 60 runs, input tokens, cache reads and writes included: 141.3 M for the bare arm, 61.1 M for 0.3.0 and 71.6 M for 0.4.0. Output tokens: 1.86 M, 1.15 M and 1.18 M. Claude Code's notional price for them: $46.83, $27.83 and $30.07, $104.73 in all. The runs used a subscription.
- **Judge.** 16 requests to GPT-6.2 through Codex on a ChatGPT subscription, which shows no price per request. Transcription and every measure ran on the Mac.

## Claude Code with and without framx

2026-11-30, Apple M5. The first round ran framx 0.2 before its release, without the fixes listed below; the second round ran it with the first four, and a third round on 2026-12-01 ran it with the caption look that came from the second. Script: [`eval/agent_bench.py`](../agent_bench.py). Numbers: [`agents/results.json`](agents/results.json).

**Briefs.** Eight, written as a user would. Each names a shape and a length, and five also name the platform and what the clip is for:

| Brief | Material | Asked for |
|---|---|---|
| ted-linkedin | 20-minute TED talk | 45 s vertical LinkedIn clip of its strongest argument, captions |
| tim-tiktok | 14-minute TED talk | 30 s vertical TikTok that starts on the funniest moment, captions |
| greta-square | 5-minute speech | 40 s square Instagram clip of the most forceful passage, captions |
| keynote-exact | 55-minute conference keynote | landscape YouTube highlight of the main announcement, captions, exactly 60 s |
| panel-exchange | 44-minute panel, people talking over each other | 45 s vertical clip of one exchange between two panelists, captions |
| mandarin-vertical | 8-minute Mandarin reading | 40 s vertical clip with Chinese captions |
| sports-montage | boxing and skateboarding footage, a 120 BPM track | 20 s landscape montage cut to the beat, the track the only sound |
| tim-short-music | 14-minute TED talk, the same track | 45 s vertical YouTube Short, music under the voice, captions, an end card naming the speaker |

**Arms.** Claude Code 2.1 with Claude Sonnet 5.5 at the effort the framx app uses (`xhigh`), headless, with full permission as an app run has. Both arms have the shell, ffmpeg on PATH, a Python with mlx-whisper (the same Whisper model framx uses, already downloaded) and numpy, the web, and pip. The framx arm adds framx's MCP server and the plugin's skill as a system prompt, with its review step replaced by a line telling the agent to hand over at READY or say which problem it leaves; nothing else differs. Neither starts with an index or a profile, so indexing counts in the framx arm's time. The prompt says nobody will look at the video before it is posted. After a two-run pilot on greta-square, runs go four at a time from a queue in brief order, so the two runs of a brief start within three minutes of each other and share the machine's load.

**Measures.** Every output is remuxed so that `check_video` sees both arms the same way, as a file without a framx render record. It then reports caption words against the speech (with Apple's speech model as the second listener), captions past a cut or out of time, speech cut mid-word, distortion and dead air. On top of that: whether the file exists at the asked path, its size and length against the brief (within 10%, or 0.1 s for "exactly"), loudness, seconds where a face touches the edge of a reframed picture, and for the montage how far each picture cut sits from the nearest beat of the output's own sound. Two blind judges compare the pair for each brief. One, from another model family (GPT-6.2 through Codex), reads the two clips' transcripts and says which better serves the brief, asked in both orders; a split counts as a tie. The other is a pair of Claude reviewers, a social-video editor and a strict QA reviewer, who see contact sheets (a frame every 2.5 s and a frame after each cut) labelled A and B, with the key kept from them, and judge the picture only.

**Caveat on the judge of craft.** `check_video` is framx's own check. It was validated on planted defects and real recordings ([`CHECK.md`](CHECK.md)), and it reads the file, not the edit, but a reader should weigh that it is framx's definition of a defect.

### Results

| Brief | Minutes, framx / bare | Input tokens (k), framx / bare | Findings on the file, framx / bare | Transcript judge | Visual reviewers (framx : bare) |
|---|---|---|---|---|---|
| ted-linkedin | 10.5 / 11.7 | 1,206 / 3,002 | 1 / 0 | bare | 0 : 2 |
| tim-tiktok | 12.3 / 13.1 | 2,498 / 2,341 | 1 / 0 | bare | 1 : 1 |
| greta-square | 5.9 / 7.0 | 911 / 1,906 | 0 / 0 | framx | 0 : 2 |
| keynote-exact | 10.4 / 25.5 | 1,020 / 8,697 | 0 / 1 | bare | 0 : 2 |
| panel-exchange | 17.0 / 45, stopped | 2,192 / not reported | 4 / 3 | bare | 0 : 2 |
| mandarin-vertical | 2.8 / 6.8 | 627 / 1,542 | 0 / 1 | framx | 0 : 2 |
| sports-montage | 5.4 / 9.2 | 2,275 / 3,312 | 0 / 0 | (no speech) | 0 : 2 |
| tim-short-music | 21.5 / 17.7 | 4,599 / 5,506 | 0 / 4 | bare | 2 : 0 |
| **All** | median 10.5 / 12.4 | 15,328 / 26,307 or more | 6 / 9 | framx 2, bare 5 | 3 : 13 |

**Faster and cheaper, with the largest time gaps on the two longest recordings.** The framx arm took less time on 7 of 8 briefs and used fewer tokens on 6 of the 7 that reported them. On the 55-minute keynote it took 10 minutes against 26, and on the 44-minute panel 17 minutes against a bare run stopped at the 45-minute limit (it had written a clip by then, which is scored). The 8-minute Mandarin reading also ran in under half the time, while the 14- and 20-minute talks gained little and one was slower. It used 42% fewer input tokens, at $6.83 of API-equivalent cost against $10.68, and the bare figures leave out the stopped run, which never reported its usage.

**Craft: a little cleaner, and no caption past a cut.** Both arms delivered every clip at the asked size and length, including the exact 60 s. On the files, the check found nothing in 5 of 8 framx clips and 4 of 8 bare ones. Agents writing their own caption code left a caption on screen past a cut 4 times; framx, which ends a clip's captions with the clip, never did in this round, as in the earlier pilot (in the second round its check caught two in the TikTok, where the voice ran on under muted cutaways). Wrong caption words, as the check flags them, were 4 for framx, all in the panel, and 4 for the bare arm, with a fifth bare flag where the check's OCR read a slide's grid of boxes as "00000D". framx's own check had never read the panel captions: the agent's name tags sat in the caption band for the whole clip, and the check left out every frame under a text overlay there (fixed since; on that clip it now reads 44 caption lines and flags 2 of their words). In two framx clips the file-only check heard speech stop abruptly: in the TED clip at a cut framx's own check had passed, and in the TikTok at a seam between two clips of one passage. Without listening, those two stay unresolved. framx brought every spoken clip to -14.0 to -14.6 LUFS; the bare clips ran from -13.9 to -16.4. Both cut the montage on the beat: 18 of 18 cuts within 2 ms for framx, 21 of 21 within 5 ms for the bare arm, on a synthetic track whose beats fall on exact half seconds.

**Not better clips.** Both judges preferred the bare arm. The transcript judge chose it on 5 of 7 spoken briefs, with both orders agreeing every time: the framx agent's picks often opened on a line that leans on what came before ("And they say..."). The agents picked those openings, and `plan_cuts` moved each opening at most 0.14 s, into the pause. In the music-bed Short, though, framx's index had split a sentence at a comma, so `plan_cuts` kept an opening that starts mid-sentence. The visual reviewers chose the bare clip in 13 of 16 reviews. The bare agents styled their captions (outlined, key words in colour, larger in two clips) where five of the seven captioned framx clips copied the boxed example in the `render` tool's description, sometimes low in the frame where TikTok, Reels and Shorts draw their own text. In the TED clip the framx agent fell back to a blurred fill after framing flags; in the montage it cropped the 4:3 skate footage to fill 16:9, which softened it and cut riders at the edge, a crop the framing check does not examine, while the bare agent kept the footage whole over a blurred fill. And for the audio-only Mandarin reading, the bare agent made an audiogram with a moving waveform while framx left a still card.

**What framx's own check did to the agent.** The framx arm handed over READY in 5 of 8 briefs. In the other 3 it explained the problems it left, and all were framing or seam flags with every face whole in the frame: a speaker's shoulders or arm touching the edge of the crop (in the panel, the arm of a speaker the source frame itself cuts off), and a passage the agent had split to frame each part, reported as cut inside a word. 14 of the arm's 24 checks failed only on framing or seam flags, and 9 of its 26 render calls came straight after one of them: 4 of the 5 for the TikTok clip and 3 of the 5 for the 40-second greta clip. In the TED clip those flags were real, since the crop clipped the speaker's head.

### What the benchmark changed in framx

These fixes went into framx 0.2 before its release ([`CHANGELOG.md`](../../CHANGELOG.md)); the second round ran with the first four:

1. A close-up whose face is whole and in the middle half of the frame no longer fails the framing check. A face cut by the edge still does, and so does a body cut with the face beside the edge.
2. Clips that pick up the same file where the one before stopped are mixed as one stretch of sound, and the check no longer counts their seam as a cut inside a word. (In the second round the seam was no longer flagged but still mixed as two clips with a 5 ms fade at the join; a review found that, and the mix now plays it straight through.)
3. Chinese and Japanese captions break between the words that Apple's tokenizer finds, instead of by width alone.
4. In a 9:16 frame, default captions sit above the bottom quarter and in from the right edge, where the platforms draw their own text and buttons, and the `render` tool no longer suggests a box behind them.
5. After the second round: the caption check reads captions under a text overlay instead of leaving those frames out.

Then the framx arm ran all eight briefs again; the bare clips are the same ones.

| | framx, first round | framx, second round |
|---|---|---|
| Handed over READY | 5 of 8 | 8 of 8 |
| Checks that failed only on framing or seam flags | 14 of 24 | 4 of 19 |
| Framing flags / seam flags | 67 / 20 | 25 / 0 |
| Full render calls (that failed) | 26 (2) | 22 (0) |
| Minutes, median | 10.5 | 10.5 |
| Input tokens | 15.3 M | 9.2 M |
| Clips with no finding on the file | 5 of 8 | 6 of 8 |
| Transcript judge against the bare clips (framx : bare : tie) | 2 : 5 : 0 | 3 : 1 : 3 |
| Visual reviewers against the bare clips (framx : bare) | 3 : 13 | 4 : 12 |

- **The check sent agents round less often.** Every run handed over READY, and checks that failed only on framing or seam flags fell from 14 to 4, but renders that produced a clip fell only from 24 to 22. In the panel, READY came without a new render: the agent re-indexed the recording with the disputed caption words as names, which the check then accepts as written without listening again, and checked the same file again; the file-only check, which has no names, still flags 3 caption words and a cut there. The framing flags that remain are mostly real: in the TED talk the speaker leans and turns in a close shot, so a tall crop cuts his face at times, and the agent again chose a blurred fill. The check also missed some: in the music-bed Short both reviewers saw the speaker's face cut at four moments that the check passed. The file-only measure, with the same Apple Vision, found a face at the edge for only 1 s of that clip and none at those four moments, so detection missed most of them; the 1 s it did find the check also missed, because it counts only a cut that lasts a second inside one clip, and the agent had split the talk into clips mostly one to three seconds long.
- **Chinese captions came back to the check.** In the first round the agent wrote the Mandarin captions by hand, because framx's split words in half, so the check had nothing to read; in the second it used framx's captions, and the check read all 16 lines.
- **Editorial verdicts moved with the run, not the fixes.** None of the fixes touches which passage an agent picks, yet the transcript judge went from 2 : 5 to 3 : 1 with 3 ties; in two briefs both agents picked the same passage. One rerun of the framx arm moved the verdicts about as much as the gap between the arms, so one run per brief cannot tell the arms apart on content.
- **The picture is still the gap.** The visual reviewers still preferred the bare clips: 7 of their 12 picks came down to the bare captions and layout (larger bold type in two balanced lines, key words in colour, the audiogram), and 5 to framing, among them the blurred fill in the TED clip, where framx's captions were the larger ones. framx's default caption is bold white text with a thin black outline, one style for every word. The bare agent also placed the keynote's captions beside the speaker's inset, which `caption_style` cannot do.

### Third round, with the new caption look

On 2026-12-01 the framx arm ran the eight briefs again at commit 66d63b6, which draws captions the way the second round's reviewers preferred: Arial Black with an outline and a soft shadow, at most two even rows, key words in colour, above the platforms' buttons in a tall frame. The bare clips are the same ones, and two blind reviewers again compared contact sheets of each pair, one as an editor and one as QA. The transcript judge was not run again.

| | framx, second round | framx, third round |
|---|---|---|
| Handed over READY | 8 of 8 | 6 of 8 |
| Checks that failed only on framing or seam flags | 4 of 19 | 10 of 25 |
| Framing flags / seam flags | 25 / 0 | 41 / 0 |
| Full render calls | 22 | 27 |
| Minutes, median | 10.5 | 12.1 |
| Input tokens | 9.2 M | 14.6 M |
| Clips with no finding on the file | 6 of 8 | 4 of 8 |
| Visual reviewers against the bare clips (framx : bare) | 4 : 12 | 9 : 7 |

- **Captions drew level.** Summed over the 16 reviews, the reviewers scored the captions 61 for framx and 60 for the bare clips. Framing still trailed, 48 against 51.
- **Where framx lost.** It won the TikTok, the keynote and the music-bed Short 2 : 0, split the greta clip, the panel and the montage 1 : 1, and lost the TED talk and the Mandarin reading 0 : 2. In the TED talk the bare clip showed the whole 4:3 picture on black; the framx agent, avoiding the blurred fill, moved its own crop with ffmpeg expressions in the clip's `filters`, which cut the speaker's head at times. The framing check looked at those clips and passed them: the face Apple Vision found never touched a side, and in a frame narrower than its source the check does not look at the top, where the reviewers saw the hair cut. In the Mandarin reading the bare audiogram beat framx's still card again, and the reviewers faulted framx's Chinese captions for running across sentences and splitting a word between two captions: the transcript has no punctuation to break at. In the montage both reviewers saw heads cut by the 4:3 crop.
- **Two clips were not READY.** In the greta clip `check_video` returned a bare error four times, and the agent handed the clip over without a check; the same file checks READY when run again, and the cause was not found. The TikTok left one framing flag.
- **The agents also chose differently.** The TikTok and Short agents cropped every clip rather than leaving bars, and spent more renders on framing flags than in the second round, so not all of the change comes from the captions. One run per brief, as before.
- Another change to the check was being written in the same checkout while this round ran; none of its messages appear in the agents' logs.

### Fourth round, with the agent's own looks

On 2026-12-01 the framx arm ran the eight briefs again at commit fa67b21, which lets an agent bring its own look into the timeline: a `caption_file` (an .ass script written from the `.words.json` that every render leaves next to the video, and still read by the check), any installed caption font, a `background` (a colour, a blurred copy or a picture such as a card) behind a picture that does not fill the frame, a two-point `focus` that stacks two crops of one picture, and `adopt` for a render changed afterwards with other tools. The skill gained a step that points agents to them. The question was whether they win back the two briefs framx lost 0 : 2 in the third round, the TED talk and the Mandarin reading. The runs used a copy of that commit with its own environment, because framx was being edited in the main checkout at the time. The bare clips, the contact sheets and the reviewers' prompt are the same as in the third round, and the reviewers were again Claude Opus 5.5.

| | framx, third round | framx, fourth round |
|---|---|---|
| Handed over READY | 6 of 8 | 8 of 8 |
| Checks that failed only on framing or seam flags | 10 of 25 | 5 of 17 |
| Framing flags / seam flags | 41 / 0 | 32 / 0 |
| Full render calls | 27 | 17 |
| Minutes, median | 12.1 | 7.3 |
| Input tokens | 14.6 M | 9.7 M |
| Clips with no finding on the file | 4 of 8 | 6 of 8 |
| Visual reviewers against the bare clips (framx : bare) | 9 : 7 | 9 : 7 |

- **The agents left the new features almost unused, and the verdict stayed 9 : 7.** No agent wrote a `caption_file`, chose a font of its own or called `adopt`. The TED agent read the `.words.json` and still drew framx's captions. Two agents tried a feature and dropped it: the Mandarin agent gave its timeline a dark background colour in a dry run and rendered without it, and the panel agent rendered two-point splits twice. One final clip uses a new field, the panel's `"background": "blur"`, which is the blurred fill `fit` already offered. This round therefore measures what agents reach for with the current skill, not what the features can make.
- **TED and Mandarin lost 0 : 2 again, for the same reasons as before.** The TED agent drafted a plain crop, a blurred fill and a follow crop, then panned its own crop with ffmpeg expressions in the clips' `filters`, as in the third round. Its follow draft had widened to the whole picture on black, the layout of the bare clip that won, and the agent turned it down for a tighter picture. Both reviewers chose the bare clip again: the framx crop enlarges the picture 2.7 times and is soft, it leaves the head no room and cuts its top at times, and its name tag sits on the speaker's jaw. Both scored its framing 3, up from 2, still under the bare clip. The Mandarin agent kept the source's flat dark frame with framx's captions, a yellow title and a credit line, and drew no waveform. Both reviewers chose the bare audiogram again, and faulted framx's captions for running one sentence into the next and splitting words between two captions ("撕" ends one caption and "下来" opens the next): the transcript has no punctuation to break at.
- **The check passed the TED crop without looking at it.** A clip given no `focus` follows its subject, and framx plans that crop on the source's 4:3 picture, before the clip's own `filters`. So it took the agent's 9:16 crop for the whole picture: the render reported that the view "widens to the whole picture", which the agent saw was wrong and ignored, and `check_video` skips the sides of a clip shown whole. The file-only measure found a face at the side for 7 s of that clip. The third round's check had no such skip.
- **The panel's split did not hold.** The two panelists sit side by side, so each of the agent's two crops also held part of the other or of a neighbour, and the check flagged a person cut by the edge 6 and then 12 times. After two tries the agent showed the whole wide shot over a blurred copy, which both reviewers scored 2 for framing, and the panel went from 1 : 1 to 0 : 2. The montage went the other way, from 1 : 1 to 2 : 0, on the same kind of 4:3 crop that cost it a pick before. The other four briefs kept their third-round verdicts.
- **Fewer rounds of rendering.** Every run handed over READY, with 17 full renders against 27, in a median 7.3 minutes against 12.1. The TikTok took 6 renders over framing flags and ended with most shots cropped to a near-square around the speaker over a blurred copy, which both reviewers preferred to the bare clip's letterbox. Its file has a flaw both reviewers saw and the check passed: one clip starts 0.1 s before a cut in the talk's own footage, so three frames of a wide audience shot flash between two close-ups at 15.3 s. The file-only check found speech stopping inside a word at one cut in the TikTok and one in the Mandarin clip, cuts framx's own check had passed, as in the first round. On the bare clips the same check found problems in 4 of 8.
- **Scores.** Summed over the 16 reviews, captions scored 61 for framx and 57 for the bare clips, framing 47 against 49 and overall 50 against 52. The bare clips are the same as in the third round, yet their sums moved by up to 3 points, about the size of the gaps.
- One run per brief, as before, and the agents' choices change from run to run: the panel and montage verdicts moved with layouts the agents chose, not with features they used.

### A picture that moves, on the Mandarin reading

In every earlier round the framx agent handed over the audio-only Mandarin reading as one still card under changing captions, and the reviewers chose the bare agent's audiogram every time. On 2026-12-01 framx gained a `waveform` overlay (the voice drawn as it plays, named in the skill and the `render` tool) and a check that reports a picture standing still for over half the video. The framx arm then ran the Mandarin brief three times, each in its own folder, against the same bare clip. Two blind reviewers, an editor and a QA reviewer, compared each pair from contact sheets. Their prompts were written again from the description above, since the earlier ones were not kept, so the comparison with earlier rounds shows direction only.

| Run | Minutes | Renders | Waveform in the first render | check_video | Reviewers (framx : bare) |
|---|---|---|---|---|---|
| 1 | 4.8 | 4 | yes | READY, READY | 2 : 0 |
| 2 | 4.8 | 3 | yes | READY | 1 : 1 |
| 3 | 4.8 | 2 | yes | READY, READY | 2 : 0 |

- **The tool, not the check, moved the picture.** All three runs handed over a clip with a waveform of the voice, and each had it in its first render, before any check; the still-picture check never fired in these runs. Two runs also put a slow push-in on a card image under the waveform.
- **Reviewers picked the framx clip in 5 of 6 reviews**, against 0 of 8 on this brief over the earlier rounds, and scored it higher on framing, captions and overall (23, 21 and 20 against 20, 19 and 16, summed). The one pick for the bare clip, by QA, was for a caption missing at 22.5 s in run 2.
- **Friction:** all three agents first gave an overlay's box in pixels; `render`'s error set each right on the next call. An earlier attempt at these runs found that a voices waveform on a cropped clip made ffmpeg repeat frames until the Mac ran out of memory; that was fixed before the runs above.
- **Cost:** 1.4 to 1.6 M input tokens and $0.54 to $0.61 of API-equivalent cost per run.

### With a generator for pictures and shots

Also on 2026-12-01, framx's optional `generate` tool (Volcengine Ark: Seedream 5.5 pictures, Seedance 2.5 shots) was set against the same framx without it, on three briefs where the clip needs pictures the recording does not have: the Mandarin reading, Tim Urban's story of his college thesis "with its numbers" (cards or pictures welcome), and Ken Robinson's story of Gillian Lynne (shots of the places it describes welcome). Each arm ran each brief once; the framx side of the Mandarin brief is the first run above. The generator arm had a limit of 8 pictures and 15 s of video per clip, drafts included, and two sentences in its prompt on that limit, on drafts and on never starting a shot from the speaker's face. Its key came from the environment, never a command line or prompt, and a scan found it in none of the runs' logs, prompts or files. The same two blind reviewers saw each pair twice, once in each order.

| Brief | Minutes, framx / with generate | What the generator arm made | Reviewers' picks (framx : with generate) |
|---|---|---|---|
| Mandarin reading | 4.8 / 10.7 | 6 pictures, all used, cut to the lines they show, under the voice's waveform | 0 : 4 |
| Tim Urban, thesis numbers | 6.3 / 7.0 | nothing: it drew its number cards with code, as the framx arm did | 0 : 4 |
| Ken Robinson, Gillian Lynne | 17.2 / 20.4 | 7 pictures and a 4 s shot (a 480p draft, then 1080p from it), 7 of 9 files used | 0 : 4 |

- **The arm with the generator won every pick, 12 of 12.** Where it generated, the reviewers named the pictures: a 1930s classroom, the oak-panelled room, the radio, the stage; the torn map and the hand holding the strip of paper. In the Tim Urban brief it generated nothing, so that win is a difference between two runs of the same approach, not the generator's.
- **Without the generator the agent found material too.** For the Gillian Lynne story the framx arm downloaded six stock clips from Mixkit and recorded each one's licence; the reviewers still preferred period pictures made for the story.
- **Where material came from was recorded in both arms.** Every file an agent made or downloaded got a `.made.json` beside it, from the skill's instructions, with its source and licence. One agent wrote "False" as a string for `ai_generated`, which framx then read as true; it reads it as false now.
- **Both arms handed over READY.** The generator arm's three runs took 1.84 to 3.29 M input tokens and $0.92 to $1.94, against 1.41 to 5.79 M and $0.54 to $2.22 for framx alone. Generation cost about 21 yuan in all on Ark: 13 pictures, and the shot's 38,830 and 196,425 tokens.
- **Limits:** one run per brief and arm, so the per-brief verdicts show direction; the reviewers are Claude, like the agents; the generator arm also had two extra prompt sentences.

### Set up by another agent

On 2026-12-01 a non-Claude agent set framx up from `AGENT_SETUP.md` alone: DeepSeek Harness 0.2.2 (`dsh headless`, a DeepSeek model, full access, no approvals), in an empty home folder, told to follow the document (installing from the local checkout rather than GitHub, since `framx init` was not yet pushed) and then make a 20-second vertical clip with captions from a 42-second talk read by a system voice. The model and package caches were shared, so nothing large was downloaded.

- **It set itself up.** It installed framx, found `framx` missing from PATH and used `~/.local/bin/framx` as the document says, ran `framx init` (which registered framx with all five harnesses it found) and `framx doctor` (ok, 21 tools over MCP).
- **It edited in the same session.** framx's MCP tools were not in its session yet, so it read `framx skill` and worked through the commands: `media`, `index`, `transcript`, `plan`, `render`, `timeline` and `check`. It delivered a 20.03 s 1080x1920 clip with 13 caption lines that `framx check` called READY, in about 6 minutes (45 steps, 1.2 M input tokens, mostly cached, and 22 k output).
- **The next session had the tools.** A second session in the same home loaded framx's 21 tools from the entry `framx init` wrote in `~/.dsh/cordis.patch.yml`, with tool calls allowed 30 minutes, and its `check_video` call over MCP returned READY on the same clip.
- **Limits:** one run, one harness, a made talk. Neither key appeared in any file the runs wrote.

### Limits

- One run per brief and arm, eight briefs. The second round shows how much a single run moves; treat per-brief verdicts as anecdotes and the totals as direction.
- The briefs were written for this benchmark. The material is the sources of AgenticVBench tasks, a Wikimedia reading, and a synthetic 120 BPM track from framx's own check benchmark.
- `check_video` is framx's own check, the visual reviewers are Claude like the agents in both arms, and the transcript judge reads words, not timing or sound.
- The second round shared the machine with the scorer and other jobs, so its times are, if anything, slower than the first round's.
- The cost figures are Claude Code's own API-equivalent prices; the runs used a subscription.

## Earlier AgenticVBench pilot

2026-11-19, an early framx: its index and cut commands, before the timeline engine, the READY check and the app. Five Repurpose tasks from [AgenticVBench](https://arxiv.org/abs/2605.27705), a third-party benchmark of video post-production tasks written by industry experts and scored 0 to 1 by programmatic checks and LLM judges: a 5-minute speech, three talks of 14 to 55 minutes and a 44-minute panel, each cut into a short clip with captions to a brief. Claude Code with Claude Sonnet 5.5 in the benchmark's own Linux container, two trials per task and arm, 30 runs:

- **A**, the task as given: the agent has the container's tools, including Whisper base.
- **B**, plus a word-timed transcript from Whisper large-v3-turbo made on the Mac.
- **C**, plus framx's index and commands (search, snap cuts to the pauses between words, captions from the cut list).

| | A | B | C |
|---|---|---|---|
| Score, mean of five tasks (without the caption penalty) | 0.62 (0.71) | 0.77 (0.77) | 0.69 (0.77) |
| Agent time, mean (median) | 557 s (528 s) | 256 s (185 s) | 149 s (135 s) |
| Slowest run | 1111 s | 795 s | 324 s |
| Wrong caption words per 100 lines, verified by hand | about 7.3 | about 1.3 | about 1.2 |
| Captions left on screen past a cut | 3 | 1 | 0 |

- **A good transcript is most of the quality gain.** Without the caption penalty, B and C scored the same (0.77), both above A on the three long recordings. A's caption errors came from Whisper base in the container ("course correct" captioned as "course track").
- **framx made the agent faster and steadier, not better.** C took a median 135 s against 185 s for B and 528 s for A, and its slowest run was 324 s against 795 s and 1111 s. It never left a caption past a cut, which agents writing their own caption code did four times.
- **What lost points was editorial.** After captions, the most points went on which passages to use and whether the clip opens with a reason to watch, and the arms differed little there (0.07 to 0.11 of a task's points lost per run, two trials each). Cutting mid-sentence also cost points, which word-level snapping did not prevent; framx's `plan_cuts` now widens cuts to whole sentences.
- **The judges missed real caption errors.** Of about 11 outputs with wrong caption words, checked frame by frame, the benchmark's −50 caption penalty hit 2. On re-judging, a file with a wrong caption word ("1.0" for "stable") was missed both times, and one with a caption past a cut was penalised in two of three tries. This is why framx checks captions by a vote of OCR, Whisper and a second speech model rather than with a model judge ([`CHECK.md`](CHECK.md)).

Two trials per task show direction only. A used a weaker Whisper than B and C, so B's gain over A mixes a better transcript with not having to transcribe inside the run. With its baseline, a discarded first round and the re-judging, the pilot cost about $54 in Anthropic API calls, mostly the Opus judge; the Qwen judge's usage was not recorded.
