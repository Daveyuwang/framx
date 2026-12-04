# Does an agent need framx?

An agent such as Claude Code can already write ffmpeg commands and run Whisper. This report asks what framx adds, by giving the same agent the same briefs with framx and without it.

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
