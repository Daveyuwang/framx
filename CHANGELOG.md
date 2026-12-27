# Changelog

## 0.14.1 (2026-12-27)

- **Subtitles after a cut.** When a shot has word timings, cutting part of a sentence in Studio or with `edit_video` removes those words from the written subtitle, the movie and the SRT. Undo the cut in Studio and the words come back. Translations and lines over narration stay as written. Studio remembers which lines you rewrote, even after you restore a backup.
- **Bilingual subtitles.** Long lines in the bilingual layout now fit inside the picture. The SRT keeps the words and line breaks you wrote.
- **Keyboard timing.** In Studio, ten one-second steps now reach ten seconds even at 23.976, 29.97 or 59.94 fps. Repeated frame steps in Quick cut also keep their place. Both players show the last frame you asked for even when you press the keys faster than the video can decode.
- **Split screens.** You can split the background of a split screen in Studio and save it with the labels still attached to their panels.
- **Slow motion on Mac.** If the system draws a black or clipped frame between two normally exposed pictures, framx can now catch it and redraw the shot with FFmpeg. Older cached slow motion is regenerated on the next render.

## 0.14.0 (2026-12-26)

- **Compare exported sizes.** In Studio, open **Inspector → Export → Compare sizes** to see the same frame across your exports and play the seconds around it. Timed findings come first. Name plates, brief titles and long subtitles help you choose what to watch. Studio shows the checks run on each file. The CLI and MCP return the same review times and reasons.
- **Fix one size.** Click a picture to open that version at the exact frame with its shot or text selected. Move a label, save and compare the two frames, or copy the frame and version for an agent. Other sizes keep their edits. Studio warns you if the file has changed or has a pending draft.
- **Back up reframed edits.** Backups now keep editable crop regions on shots and picture layers. Previously a crop created by framx could prevent the backup from being saved.

## 0.13.0 (2026-12-26)

- **Editable backups.** In Studio, open **Inspector → Export → framx backup** to keep a saved movie, its timeline, earlier versions and originals together. Choose **Restore backup…** on Home to continue in a new library. In the terminal, use `framx backup` and `framx restore`. You can also keep originals on a separate drive and check the matches before restoring.
- **Text across sizes.** Sync now stops if Studio has a pending draft on an earlier cut. The message names the movie with the unsaved changes.

## 0.12.0 (2026-12-25)

- **Revising an edit.** In Studio, titles, pictures, written subtitles and effects on one shot follow it through trims and moves. Restore a missing item individually. When an agent continues from a saved movie, it can see the last Studio changes. A full timeline based on that movie stops before encoding if it would undo them.
- **One correction across sizes.** `deliver-versions --sync-text` updates a title or written subtitle in several saved cuts. Each keeps its own framing, text placement and sound.
- **Talks and podcasts.** Put a name and role on a lower third. Show a slide next to the speaker, or above them on a phone. Bars animates an excerpt of the mix with a timer and progress line.
- **Moved footage.** `framx relink` checks the contents of the originals in their new folder and reconnects a saved edit. Use `--remember` on older projects before moving their files.
- **Export checks.** framx now checks the sound while reading written subtitles on the exported frames.

## 0.11.1 (2026-12-25)

- **Checking a copy.** Copy or rename an export, even over a previous draft, and framx checks it against its own timeline. It used to skip some checks or say the file had changed outside framx. You can now see the report when you open the copy in Studio.
- **Amounts in captions.** The check reads “$92K” and “92,000” as the same amount. A different digit still matters.
- **Screen recordings.** When you zoom in on a control, framx is less likely to warn that you cut off a person in the app’s video player. It also recognises a row of numbered labels in the recording and leaves them out of the speech check.

## 0.11.0 (2026-12-25)

- **Captions.** English captions break between phrases, such as after a comma or before “and” and “who”. They seldom part “the” from its noun or “we” from its verb now. In 600 sentences from real talks, interviews and commentary, 12% of the captions in a vertical video ended inside a phrase, down from 25%. In a wide video it was 3%, down from 17%. An edit that you saved earlier keeps its lines until you change its size or caption style.
- **Titles.** A title of two lines on a background has one box behind both, in Studio too. Each line used to have its own, and where the two met it was darker.
- **Changes to the sound.** New music or another level copies the picture as it is, also when shots have FFmpeg filters or the edit has a caption script of its own. The picture was encoded again before, and `codec="copy"` was refused.
- **Edits stay open.** Agents no longer see the option that turns a saved edit into a flat file. They took it for a way to leave the movie alone.
- **Caption style.** `caption_style` beside a whole timeline goes into it. It used to be refused.
- **Agents.** The first page that an agent reads shows how to write what people ask for most, such as a name plate, a crossfade, music under a voice, blurred faces and switchable subtitles. In 24 recorded requests, agents went on to search framx’s documents 50 times. The page now has the words of 45 of those searches. It had those of 31.

After you update, the next change to an edit with a two-line title on a background draws those parts once more.

## 0.10.6 (2026-12-24)

- **Setup.** After an update, Codex could go on reading older instructions for framx, while `framx init` and `framx doctor` reported that everything was fine. `framx init` now updates the shared copy in every case. If framx's plugin in Codex has other instructions, both commands say so and show the command that updates it.

## 0.10.5 (2026-12-24)

- **Name plates.** A name plate or a caption that is part of the footage stays whole when a single shot becomes vertical or square. The crop could cut it in two before. Whole films already kept theirs.

## 0.10.4 (2026-12-24)

- **Vertical versions.** More names, titles and pages stay whole when a single shot fills a narrower frame. The crop goes as far to the side as the name on a product needs, for small letters too, as long as it shows as much of the product. Title cards with words to the left and right, and pages full of text such as a team list or a letter, show their whole picture.
- **Projects for other editors.** The notes tell you which clips to reverse in the editor, since a project plays them forward.

## 0.10.3 (2026-12-24)

- **Blurred areas.** Studio shows a new blur at once in every place that plays the same moment, such as a teaser at the start, a held frame or a picture in picture. Before, it appeared there only after a save.

## 0.10.2 (2026-12-24)

- **Vertical versions.** The crop stands a little to the side when that leaves a large name on a product whole, also while the product turns. It used to stay in the middle and could cut the name in half.

## 0.10.1 (2026-12-24)

- **Sizes.** Bring a video to another size in steps, and each shot is framed from its original picture every time. A square video that became 4:5 and then 16:9 used to lose its top and bottom. Bars that you ask for after an automatic crop are black again. A crop that has to widen, such as for a long title, stands on a blurred background and not on black.
- **Transcripts.** Recordings that an earlier version transcribed get back spoken words such as “music” and “applause” the next time you or your agent use them. framx does not listen to them again. If that corrects captions that you already have, the words are listed among the changes of the next version.
- **Muted words.** If your agent uses a muted moment a second time, such as in a teaser, framx names the clip in which it can be heard.
- **Colors.** An HD video on top is as bright as a shot. It used to be slightly darker. Recordings in PAL show their true greens.
- **Films.** A finished video that plays backwards is framed shot by shot too. A title card over a shot with FFmpeg filters shows how that shot ends.
- **Studio.** Shorten a shot, and the transition beside it gets shorter with it. What you selected stays selected after a save, and Delete removes the end card too. The list of changes says in plain words how a camera move changed. Unsaved cuts and corrections stay on their words when your agent transcribes the recording again. If Studio is stopped during a save, it leaves no unfinished video behind.
- **Files.** A MOV or M4V file from an earlier version keeps its edit when you rename it. A movie that another one replaced has its versions again when you put a backup back.

After you update, the next change to an edit with an HD video on top draws those parts once more.

## 0.10.0 (2026-12-24)

This release also contains everything under 0.9.3, which was not published on its own.

### Keep editing any version

- Cut a sentence, change a title or drop the logo in chat, and the video stays an edit. Music, narration, titles and captions follow the cut. Whatever you did not ask about stays as you approved it, also after an update of framx.
- Your changes in Studio are hard to lose. Unsaved ones survive a closed page and a restart. Your agent reads every saved change with its old and new value, and framx names those that a new cut would undo.
- When your agent makes a new version while you edit, **Add to this version** puts your changes on it. After you remove or reorder shots, **Move with the shots** puts titles, pictures and subtitles back on theirs.
- A finished movie keeps its edit when you copy, rename or move it. Your reviews and unsaved changes follow a renamed movie. When an agent uses one as plain footage, framx names the edit behind it.
- A project for Final Cut Pro, DaVinci Resolve or Jianying keeps crops that follow someone, push-ins and moving pictures as keyframes. Final Cut Pro and Resolve each get a file of their own. Files that you keep in a project folder stay there when you export again.

### See what changed and what is wrong

- Each revision lists what changed, clip by clip and title by title, with old and new values. In Studio, look under **Compare** and **Inspector → Earlier versions**.
- After a cut, a comparison shows just that cut and checks everything that stayed at its new place.
- **Checks** and the review card say in plain words what is wrong and what to do about it, in English and in Chinese.

### Start from your own style

- Make the same change in two videos, and your agent asks once whether to keep it. A setting that you remove is not suggested again. Saved captions, loudness, fades and title looks reach the first version of the next video.
- Keep a film whose rhythm you like as a reference. framx reads its tempo and how its cuts fall on the beat, so your agent can cut other clips the same way.

### Ask for more in one request

- Blur faces, or an address or a key on screen. The blur stays in place through later cuts, zooms and sizes. framx can miss tiny, blurred or turned faces, so watch the video before you share it.
- Mute a word, or take every “um” and “uh” out of an English talk. The rest of the edit stays as it is.
- Ask for smooth slow motion, and framx draws the pictures that the recording lacks. Ask for steady footage, and a shaky shot keeps its course without mirrored edges.
- Add subtitles in several languages that viewers switch on in their player. The lines follow later cuts.

### Make vertical and square versions

- Name the new size, and each shot fills the frame around the person speaking or around what draws the eye. Slides, screen recordings, titles and captions in the picture stay whole. Of 109 shots from real recordings, 106 now fill a 9:16 frame, up from 7. A finished video that framx did not make is framed shot by shot too.
- Titles, name plates and logos stay readable. They keep their size, and move clear of captions and of the buttons in phone apps.
- Studio shows the new layout before you save. Drag anything, and it stays there. What you set for a shot stays in every size too, such as black bars or a crop of your own.

### Wait less

- A small change saves in seconds, because framx encodes only the part you changed. On an M5 Mac, a new title in a 2-minute 1080p video took 3 seconds instead of 19. Cutting a sentence from a 5-minute captioned talk took 10 instead of 25.
- First exports are faster too. A 60-second 1080p cut with subtitles took 15 seconds instead of 21, and a film of 24 photos 10 instead of 49.
- Long recordings and edits with many shots need less memory. A cut from a 42-minute video used 3.4 GB instead of 6.7, and an edit with 108 shots 2.7 GB instead of 8.8.
- Cancel a request in your agent, and framx stops too. It leaves no unfinished video behind.

### Edit in Studio

- Most edits play live while you change them, with their crops, zooms, transitions, colors and captions as the movie will have them. Sound and picture go on through each cut, in Safari too.
- Waveforms stay on the timeline while you edit, and the ruler zooms in to single frames. A save keeps your place. Delete removes what you select, and Cmd+S saves.
- Change the color, box and weight of a title, choose captions that play word by word for your own subtitles, and hold a frame exactly as its shot shows it.

### Read captions and titles

- Captions stay off text that is already in the footage, such as a name plate or a score. They work in a split screen and for a speaker in the corner.
- Long titles and subtitles break between words in Chinese and Japanese too. Arabic and Hebrew read in the right direction, and a long word or web address fits the frame. Braces and backslashes appear as you typed them. Emoji are left out of the picture, and framx says so.

### Trust the picture and the sound

- Colors come out as you chose them, on title cards, in captions and in logos. iPhone photos open as they are, in their own colors. Recordings from DV and HDV cameras keep their shape.
- More files work as they are. Animated WebP and PNG pictures play. Recordings made in a browser, slow-motion footage at 240 frames a second and transparent HEVC from Apple’s apps can be edited. An HDR clip laid over the video shows its whole picture.
- Recordings whose sound starts late or has a gap stay in sync, and so do their captions and cuts.
- Transcripts and captions keep words such as “music” and “applause” when someone says them. A video with only music opens on its shots, without an invented “Thank you.”
- One loud effect no longer lowers everything around it.

### Update for your safety

- Studio now refuses requests from other pages on your Mac. While Studio was open, a page served from another local port could change its settings or start an agent.

### After you update

- The first change to the picture of an earlier edit encodes the whole video. Blurred backgrounds are softer then, frames held in a vertical or square video look as their shot does, and DV recordings get their true shape.
- framx reads recordings whose sound starts late once more.

## 0.9.3 (2026-12-21)

- Run `framx sample` and ask your agent for an edit. In the app, choose footage and describe a clip in one place. See [six edits and their requests](docs/examples/README.md).
- Reopen an earlier export from a new chat. Edit titles, cuts and sound, deliver multiple versions, and compare the decoded picture, mix and captions. MCP advertises [eight tools by default](docs/tools.md#choose-a-tool). Additional tools remain available by name or with `FRAMX_MCP_FULL=1`.
- Switch between Chinese and English. Import media in Assets, trim and split on a zoomable timeline, and drag text, pictures and crops on a live canvas. Press M to mark a frame. New installations use the agent’s own permissions for unattended runs.
- Trim one range with `--codec copy` to keep the original picture and sound. If the range does not start on a keyframe, framx names the nearest times that do. Speeds now go up to 100x.
- Drag one end of a spoken clip in Studio and the other end stays in place when you save, including a pause before the first word.
- Exports finish sooner. The default check decodes the movie, reads written subtitles and finds clipping and long silences. Use `--check full` to also compare captions with the speech and look for people cut by a crop.
- Remove long pauses, clean dialogue, stabilize footage, apply a color look or a cube LUT, and edit captions with word-level timing. Ask for `remove_silence`, `voice_clean`, `stabilize` or `look` by name, since tool definitions leave them out. Export an experimental Jianying draft with separate audio stems.
- Choose a local or explicitly configured voice and image or video provider. [Check provider access and costs](docs/tools.md#create-material-from-a-description) before generating material.

## 0.9.2 (2026-12-14)

- In **New clip**, choose **Self-review the first cut** to check a short visual edit against your original request. The first cut stays available while the check runs. Open **Assistant → Compare cuts** to decide whether to use a suggestion.
- Use [`--brief` or `original_brief`](docs/tools.md#self-review) for the same review from a terminal or agent. framx screens alternatives locally and sends the brief and sample frames to your chosen agent in at most one call. Ordinary edits make no review calls.
- To give a new direction, edit the goal under **Assistant → Self-review** or use `--goal`.
- A short film title can become easier to read. A narrow crop can shift to keep action in frame. Title edits preserve the mix and check the surrounding picture on every frame. Review copies can be larger than the first cut. [See the 36-film comparison and the safeguard added after it](eval/results/0.9.2/README.md).

## 0.9.1 (2026-12-13)

- In **Assistant → Self-review**, give a visual goal to Codex or Claude Code. The agent can try one change to framing, shot order, pacing or a title. It can also keep your edit.
- Inspect the original and result at the cited frames. Compare both versions before saving. The sound and frame clock must match. Ordinary edits make no review calls.
- Use [`framx self-review`](docs/tools.md#self-review) or enable `framx mcp --self-review` to create a separate, editable option. Both send sampled frames and edit details to the selected agent.
- [Compare the results](eval/results/0.9.1/README.md) for first cuts, follow-up directions and default titles. Replay the decisions offline or watch the pairs in random order.

## 0.9.0 (2026-12-13)

- Preview up to two shot ideas from 77 local references. In **New clip**, start from a description, open **Video Prompts** and choose **Copy prompt** for a draft. Suggested timing is optional. Search never starts a render or changes your description.
- Search in English or Chinese with [`framx video-prompts`](docs/tools.md#video-prompts). Look up sources and checks by ID. MCP clients can invoke a prompt or opt into the read-only tool.
- Switch between candidate clips and reopen the selected clip after reloading. Unsaved changes stay in place when another clip finishes.
- [Replay the comparisons](eval/quality/README.md) locally. They cover retrieval, agent inputs, decoded picture and sound, blind comparisons of motion illustrations and [18 pairs of earlier edits](eval/results/0.9.0/editing/README.md).

## 0.8.3 (2026-12-12)

### Create a clip

- Start with a recording or describe a scene in **New clip**. Add music or reference images, ask for a plan and reply in **Assistant** before the first render.
- Discover local tools and possible sources of material with `framx creative-tools`, MCP `creative_tools` or `framx doctor --creative`. Skip shot examples with `--no-examples` or `examples=false`.
- Search the library, jump between cuts and focus the viewer. Choose System, Light or Dark in **Settings**. Local review cards follow the app theme. Chat cards follow their host.

### Review a revision

- Pin a frame or timestamped finding in a review card. **Open in editor** takes you to that moment. If framx cannot confirm the editor opened, use the browser link. The local card previews decoded video frames. Chat cards can request sharper samples from hosts that support app tools.
- Compare proposals against saved cuts or unsaved drafts. Protect the picture or mix, check highlights with **Play A/B** and request a repair if needed. A failed or unverified protection blocks acceptance. [Review guide](docs/README.md#review-a-proposed-edit)
- Compare files locally with `framx diff` or MCP `diff_video`. Require a picture or mix change in a time window with `change_within`. Export a short comparison with `framx diff --ab`. Audio comparison rechecks isolated AAC differences, though short changes can still escape detection. [Commands and limits](docs/tools.md#compare-two-deliveries)
- Inspect a delivery with `framx inspect`. Render reports include separate ranges for changes. When the previous MP4 and its inputs still match, framx can reuse an unchanged video or audio stream.

### Learn from reviews

- Agents can use [`learn_rules`](docs/tools.md#review-and-remember) to infer and save editing preferences. A rule based on one recording stays in **Suggestions** until you keep it or a second source supports it. **Add rule** remains optional.
- In **Memory**, search by purpose, see the reviews behind a rule, pause it or restore a dismissed suggestion. For settings, each source gets one vote. A suggestion needs at least two matching sources and a strict majority. [Memory tests](eval/results/0.8.1/README.md)
- **New clip** previews confirmed rules in the agent brief. An agent can also propose a preference alongside a cut. Choose **Keep preference** to save it.

### Configure your agent

- Choose a model and reasoning effort for each agent. Save a custom model ID or return to Auto. Changes apply to new runs. **Connection details** shows the model ID, version and executable.
- Agents can use `settings` to read and update preferences and `app` to inspect saved state, open a specific panel and manage Memory. Editing runs cannot change the model or permissions.

### Guides and benchmarks

- Explore the [English](https://daveyuwang.github.io/framx/en/) and [Chinese](https://daveyuwang.github.io/framx/zh/) guides. Enlarge screenshots, search by task or command and switch languages at the same section.
- [Three Paris revisions](eval/results/0.8.0/README.md) took a median of 8.91 seconds with stream reuse and 12.21 seconds with full renders. Decoded picture and sound matched in all nine pairs.
- On [12 synthetic revisions](eval/results/0.8.3/README.md), local checks made 12/12 correct decisions and located 6/6 faults without a model call. Codex also scored 12/12 with or without a framx report. The [revision pilot](eval/results/0.7.0/README.md) covers FFmpeg baselines, four ablations and uncertain results.

## 0.5.0 (2026-12-06)

**What framx sends an agent**
- The server instructions reach the model whole. Claude Code cuts an MCP server's instructions at 4,096 characters, and 0.4.4's ran to 4,495 before the line with the path of framx's ffmpeg, so their last rules never arrived: change a rendered file in place only as a last resort and then call `adopt`, always pass absolute paths, and where framx's ffmpeg is. The instructions now open with the rules on absolute paths and `adopt`, and leave what each tool does to its own description. They come to 2,652 characters, and 3,045 with a 120-character ffmpeg path and the generator line, so the ffmpeg line after them arrives too.
- `render` arrives whole when tools load upfront. With tool search off (`ENABLE_TOOL_SEARCH=false`), Claude Code also cuts each tool description at 4,096 characters, and `render`'s description of 8,582 lost its last 4,486: the rest of the audio keys, snap, loudness, captions, `caption_style`, `subtitles`, `caption_file`, `.words.json`, sequences, how a transition shortens the edit and when a render replaces a file. The timeline grammar is now the description of the `timeline` parameter, which Claude Code sends whole (in a captured request a 10,000-character parameter description arrived unchanged), and `render`'s own description keeps what it does and the simple case in 941 characters. In captured first requests of Claude Code 2.1.311 the instructions arrive without a cut, and with tool search off `render` arrives as framx serves it. `render`'s whole definition, parameters included, comes to 13,360 characters, against 12,971 in 0.4.4. All tool definitions come to 36,485 characters, against 34,247: `frames` grew by 821 with `region`, and the new `ask_to_accept` adds 907.

**Usage**
- framx records each MCP tool call in `usage.jsonl` in its data folder: how long the call took, the stages it reported and the size of what it sent back. Arguments are kept as sizes, except `video`, `output` and `path`, which are kept as the paths given. `framx usage` summarizes the log by tool. `framx usage --static` shows what each tool definition, the instructions and the skill add to a request. It counts every tool even where the shell sets `FRAMX_DISABLED_TOOLS`, and says which tools that variable hides. `framx usage --log FILE` splits a Claude Code stream-json log's input tokens, price and time by tool. In the 0.4.0 release evaluation, on the 18 framx 0.4.0 runs of the eight briefs not used to build that release, it counts 570 API calls, 65,937,915 input tokens and $27.09, as the logs do. It estimates that later calls reading `frames` results again make up 18.2% of the input tokens, and `shots` results 9.5%. `FRAMX_USAGE_LOG=0` turns the log off. A failed call is logged with the class of the error that stopped it.
- `framx doctor` warns when the instructions framx's MCP server sends are longer than the 4,096 characters Claude Code reads.

**Pictures**
- `frames` takes `region` (`framx frames --region X Y W H`): `[x, y, width, height]` in fractions of the picture from the top left, as in overlay boxes. It shows only that part, `width` pixels wide but never wider than the part's own pixels. With `grid`, a region shows the whole picture's lines that fall inside it, labelled with the whole picture's fractions, and `instagram-reels` draws the safe zone's edges where they cross the region; the text says whether the region lies inside, outside or across the edge of the zone, with the zone's bounds, and `framx frames` prints the same line. `framx frames --region` names each picture after its region too, such as `talk-12.00-region-0.25-0.1-0.5-0.5.jpg`, so a crop does not replace the whole frame saved at the same time. On the 2560 × 1440 screen recording of the 0.4.0 release evaluation, the lower right quarter at width 640 is a 640 × 360 picture with the same detail as that quarter of the whole frame at width 1280, and its clip titles and caption words are legible. By an estimate of one token per 28-pixel square plus 39 per picture, it costs about 338 tokens and the whole frame 1,235.
- In place of a picture identical to an earlier one in the same call, the `frames` tool returns a line such as "clip.mp4 at 4.00 s: the same picture as at 2.00 s"; `framx frames` still saves every picture. In the 0.4.0 release evaluation, 23 pictures were identical to another in the same call, from a screen held still or a still video.
- The `frames` description tells the agent that pictures cost its context by their pixels, that `shots` with `every` is the cheap way to look over many moments, and that `region` reads small text and details at up to full resolution. The server instructions, the skill and its graphics and timeline guides mention `region` too.

**Speed**
- `index_video` returns once the transcript and the tagged shots are ready, without waiting for the measurement of the shots' motion, sharpness and exposure. That measurement starts once the shots are tagged, so it runs beside the transcription and goes on in the background after `index_video` returns. With the optional `visual` extra, `index_video` then reads the shots' pictures for `search` in the background, except on the extra's first use, when it downloads the model and reads them before returning, as before. `shots` waits for the measurement when it lists a video's shots, `search` for the reading of pictures and a second `index_video` of the same video for both, each saying so in its progress, and `framx index` exits when both are done. A failure there is logged and leaves the index usable. In the index's `meta.json`, `build_seconds` is now the time until the transcript and the tagged shots are ready, and a build that measures the shots adds `motion_seconds`, the measurement's own time. The measurement now decodes AV1 of an even width and height with the Mac's hardware decoder, whose 8-bit and 10-bit frames are the same as software decoding gives. When the hardware decoder fails at any point, as on Macs without AV1 decoding (M1 and M2) or at a sequence header that changes partway, such as where AV1 encodes of two sizes are joined with `-c copy`, the video is measured again in software from the start. AV1 of an odd width or height is decoded in software, as the hardware's last column or row differs. On an M5 MacBook Air with speech on and an empty cache, `index_video` took 57 s instead of 158 s on a 20-minute 720p AV1 talk, and 26 and 27 s instead of 33 s on 11 minutes of 720p H.264. Called right after it, `shots` took up to 53 s and 8 s instead of 4 s and 0.7 s, as it waited for the measurement. Measured on its own, the talk took 29 s with hardware decoding instead of 128 s, to the same values. H.264 stays in software, which took 14 s against 18 s with hardware. At most two of these measurements run at once on the Mac, whichever framx server runs them (each agent session, app run and benchmark run starts its own), so indexing many videos in a row, in one session or several, does not decode them all together; a `shots` call on a video whose measurement is still waiting its turn measures that video itself.

**Check**
- An agent that leaves a problem `check_video` found can ask the user to accept it with the new `ask_to_accept` tool, giving its reason. Only the user accepts, in the app's Checks tab: for that render, or, for a still picture, also for later clips whose purpose names every platform the accepted clip's purpose names, or none when it names none, and contains every other word of it, in any language, except small words such as "of"; "not", "no", "under" and "over" count, and a purpose that names only platforms covers only purposes with no other words. `check_video` then lists the problem as accepted, not fixed, and says READY when nothing else is left. A new render or `adopt` brings back a problem accepted for one render. Missing frames, lost transparency, distorted sound and wrong, unreadable or mistimed captions cannot be accepted, nor captions under the app's buttons when the purpose names TikTok, Instagram or YouTube Shorts anywhere, or says reels or shorts. `ask_to_accept` (`framx ask-to-accept`) takes the problem's number in the agent's own latest `check_video` report, so a problem the user accepts in the meantime never shifts the numbers, and it refuses a problem that is no longer open. The NOT READY line offers `ask_to_accept` only for the problems it would take, and names them. `forget` removes only accepted problems, not the agent's asks or the user's declines. The note about kinds of problems left in earlier videos names only kinds still open after the user's acceptances. Accepted problems and asks are kept in their own file, `exceptions.json`, because framx 0.4 rewrites `profile.json` without keys it does not know, and `checks.jsonl` keeps "kinds" in the kinds 0.4 knows (0.5.0 reads the precise kinds from a new "found" field), so framx 0.4 can still use a data folder 0.5.0 has written. With nothing accepted, the check benchmark gives all 76 cases the verdict and kinds of problem it gave before. The server instructions and the skill say that only the user accepts and that `ask_to_accept` asks them; `check_video`'s description says that `ask_to_accept` puts the agent's reason in the app, where the user can accept it.

**Sound**
- A clip's sound now plays for as long as its frames show the file. framx rounds each clip to whole frames, which can lengthen it by up to a frame, still showing the file, but it cut the sound at the out point and filled the rest with silence, with the 5 ms fade at the end of the silence. In the comparison under Evaluation, that left 3 to 16 ms of silence before 8 of the 16 joins in the clips of the 20-minute talk, and `check_video` without the render record reported two of them as sound that stops while still loud. Rendered again, the sound framx mixes for the three clips with those joins differs only in the 17 ms or less before a join or the end, and the check finds no problem in them. If the source's index has a word that starts in those extra frames, the sound still ends at the out point, so the clip does not play the start of a word the cut leaves out. An audio track of the same file that starts within a frame of where the clip ends, as a voice carried across a cutaway does, takes over at its `in` or where it starts, whichever comes first but never before the out point, with a 5 ms crossfade, so the same sound is not heard twice. If the file's sound ends before the frames do, the sound now fades out where it ends. A slowed clip fills its frames too: framx reads 0.1 s more of the file, since ffmpeg returns slowed sound a little shorter than it should last. At normal speed, a reversed clip's sound now matches its picture; it could be up to a frame off, and further if the file's sound ended inside the clip. At other speeds it is as far off its picture as a forward clip's sound, which ffmpeg's change of speed moves by tens of milliseconds at half speed and more when slower. In a file whose sound starts after its picture, a clip that starts before the sound does still plays it early by the difference, and now late by the difference if the clip is reversed.

**App and review card**
- Redesigned the browser editor (`framx app`) around a quieter resting state: row controls appear on hover, keyboard focus or selection, Settings sections collapse to a one-line summary, and **Done reviewing** replaces **Save and render** only while an agent waits for a review (`app.reviewing()`).
- Rewrote the SEP-1865 MCP App review card (`review-card.html`, `mcp_app.py`) as a self-contained single-clip card that follows the host's light or dark theme, scrubs frames on demand (`scrub=True` in `framx_app_action`) where the host forwards tool requests, and falls back to a copyable editor URL and a chat completion message in hosts that do not.
- Added [design guidelines](docs/design-guidelines.md) covering layout, visual tokens, keyboard behaviour and verification checks for both interfaces.

**Evaluation**
- framx 0.5.0 against 0.4.4, in [`eval/runs/EDITING.md`](eval/runs/EDITING.md#framx-050-against-044): where the tokens and time of framx 0.4.0's runs in the release evaluation went, those runs replayed with 0.5.0's changes, and a live comparison on two briefs, two runs of each version on each brief.

## 0.4.4 (2026-12-06)

**Export**
- DaVinci Resolve now imports narration from a video file as audio only. Focused crops and held frames fill the canvas, and padded pictures keep the vertical offset that framx uses for captions. In a 640 × 480 FCPXML timeline, Resolve 21.2.1 matched both picture edges on all 78 frames before the dissolve. The 0.4.3 export placed the picture 12 pixels too high.

## 0.4.3 (2026-12-05)

**Check**
- `check_video` now reports a subject cut off by a clip’s crop or zoompan filter when the clip uses `pad` or `blur`. It checks the edges of the foreground picture and suggests how to move, widen or remove the crop. On six saved vertical TED edits it flagged three stretches in one 0.4.0 edit and six in one 0.3.0 edit. All 76 cases in the check benchmark kept their verdicts and finding types.

## 0.4.2 (2026-12-05)

**Check**
- `check_video` again reports the caption problems that 0.4.1's rules for telling captions from other text let through, in the five cases below. Those rules and these changes apply to every video the check reads, framx's own renders included, not only to files framx did not render as the 0.4.1 note said. In the 0.4.0 release evaluation the caption check reports exactly what 0.4.1 does on all 60 clips, so the 27 flags on text that was not a caption stay gone. In a test that swapped each word of framx's own captions in turn for a wrong one, over Whisper's timing of four recordings (6,236 cases), 0.4.1 missed 168 of the wrong words 0.4.0 found, and the check now misses 9. framx's check benchmark gives every case the verdict it gave with 0.4.1. A caption is still not checked when a second voice says more words than it shows while it is up, and captions shown 0.6 s or more early or late are still dropped, with their timing, when OCR misses the captions between them.
  - Text on screen with a caption, such as the footage's own subtitles, a pop-up or a tooltip, no longer hides a wrong word in the caption. In 0.4.1 a wrong word went unreported whenever another line taken for a caption showed the word that was said. Now that excuses it only in three cases: the other line is a caption before or after it; the line only repeats words of the other line, as a title over a caption does; or the wrong words are at the line's start or end and the other line shares no word with it, as a tooltip beside a caption does.
  - A caption with a wrong word is checked whatever word it starts with. To tell a caption from other text, the check measures how far a line is shown from its words by matching the line with the speech nearby. A common first word such as "the" could match an earlier "the", and a two-word caption with one wrong word matched nothing, so the line seemed out of step with the speech and was not checked. The check now also tries the line where its first or second word is found among the words said around it, and on time.
  - A caption shown less than 0.6 s early or late is judged against the speech it shows. 0.4.1 judged it against the speech heard while it is up, so when OCR missed the next caption, that caption's words counted as speech no caption shows, and the late caption was taken for other text.
  - A caption held past a cut after its words are said is judged up to the cut, and reported as staying past it. 0.4.1 counted the speech after the cut against it, so it was taken for other text, and neither a wrong word in it nor its staying past the cut was reported.
  - A name tag stacked with the captions is no longer taken for one. 0.4.1 counted every line stacked with a line as part of it, so a name tag up over several captions in turn passed as a caption, could be reported as staying past a cut, and hid a caption's wrong word when it showed the word that was said, such as "gross" for "growth" in a caption under a tag that reads "Head of Growth". Now a stacked line counts as part of a line only when it is up for at least 80% of that line's time, alone or in runs of the same words, or when all the lines stacked with it show the same words, as a row that OCR reads in pieces does.
- Three more ways OCR reads a caption's rows apart no longer hide a wrong word or make captions look early. In the 0.4.0 release evaluation the caption check reports exactly what it did before this change on all 60 clips, and in the test that swaps each word of framx's own captions for a wrong one it still misses 9 of 6,236. framx's check benchmark gives every case the verdict it gave with 0.4.1.
  - A caption of three rows reads as one line in whatever order OCR lists its rows. 0.4.1 joined a row only to rows already joined that it is stacked with, and the top and bottom rows of three are not stacked with each other. When OCR listed the top row before the middle one and lost the bottom row a frame before the others left, the bottom row stood alone, and a wrong word in it, such as "bilt" for "built", went unreported.
  - A row that OCR reads small in the frame where it appears, as when a caption pops in, and then misses for a frame, is still joined with the row above it. The check places each line at its median over every frame it is read in. 0.4.1 used only the frames before the miss, so the row seemed too far below the one above, was read as text of its own, and a wrong word in it went unreported.
  - A caption that OCR reads as two lines leaving at different times no longer counts as early. 0.4.1 measured the lower line from its own first word, which is said after the upper line's words, so the lower line counted as shown early by as long as the upper line takes to say. With few captions, the check could then report captions on time as 0.6 s ahead of the speech, or captions 1.2 s late as 0.6 s late. Each line is now measured from the first word of the caption lines stacked with it.
- In a file framx did not render, every abrupt stop of the sound is judged on its own. 0.4.1 skipped any stop 0.2 s or less after the one before, and the skips chained: after a stop that passed as a faded tail, the loud stops that followed it were never judged. A word cut as it faded, followed after 15 ms of digital silence by a 0.15 s piece of the next word cut while still loud, passed. Now only a fall that starts 10 ms or less after the one before counts as the same stop. A loud stop's message gives its measure past the level that passes: 11 dB below its peak for a fall of 11.7 dB, where 12 dB would pass, 7 dB above a quieter moment for a rise of 6.2 dB, and "after digital silence" for a stop that follows it, in place of a rise of more than 140 dB. On the 60 clips of the 0.4.0 release evaluation the check reports the same stops at the same times as before, and framx's check benchmark gives every case the verdict it gave with 0.4.1.

**Editing**
- `plan_cuts` (and `framx plan`) reports a clip that opens on words that point back to something said before it, and the skill asks for an opening that makes sense to someone who heard nothing before it. In English these are a first word such as "And", "But", "Because", "That's" or "Which" outside a question, or "these", "those", "they", "he" or "she" among the first four words, except "these days" and "those who". In Chinese they are 所以, 但是, 而, 与此同时 and the like at the start, 他, 她 or 它 first, or 这些, 这种, 他们 and the like among the first six characters. Other languages are not judged. In the 0.4.0 release evaluation all three of framx's ted-linkedin clips opened on "What these things have in common", and in all three pairs the transcript judge preferred the bare agent's clip for its opening. `plan_cuts` raised no problem with that opening, and in one run it reported a start at "that kids will take a chance" as mid-sentence, after which the agent moved the start back to "What these things". On that evaluation's spoken clips the rule flags all six TED openings by framx 0.4.0 and 0.3.0, and none of the three bare TED openings or the three Mandarin ones. Over every sentence of three or more words it flags 110 of 284 in the TED talk, 67 of 147 in a second talk and 5 of 36 in the Mandarin reading. All but two of them lean on an earlier sentence; the two are "She's called Gillian Lynne", which names her at once, and the rhetorical "Who does everything they should?". In three new ted-linkedin runs on this code, with the evaluation's agent, model and effort, all three clips open on "What we do know is, if you're not prepared to be wrong, you'll never come up with anything original": two planned that opening first, and one moved there after `plan_cuts` reported its first choice, "If they don't know, they'll have a go". Against the evaluation's three bare clips the transcript judge, in both orders, called two pairs the same and preferred one bare clip, which opens partway into the sentence on "Kids will take a chance". With 0.4.0 it preferred all three bare clips.

## 0.4.1 (2026-12-05)

**Check**
- In a file framx did not render, `check_video` no longer reports a cut in a pause as speech stopped inside a word. It still finds where the sound stops abruptly, and now judges each stop by the sound just before it. A stop whose last 20 ms are at least 12 dB below the loudest moment of the half second before, and at most 6 dB above the quietest moment of the 0.2 s before, ends a tail that has faded and passes. Any other stop cuts off sound that is still loud, as a cut inside a word or at the start of the next word does, and the message says just that: without framx's record the check cannot tell a word from a breath or the room's sound. In the 0.4.0 release evaluation the check flagged seven cuts in clips of a TED talk, none of them inside a word. The four on a faded tail now pass, and the three that stop loud sound are still reported. framx's check benchmark gives every case the verdict it gave with 0.4.0: all 36 planted defects NOT READY and all 23 clean clips READY.
- In a file framx did not render, `check_video` no longer takes other text in the lower part of the picture for captions of the speech. A line now counts as a caption only when it keeps pace with the speech: at least half of what is said while it is up is on it, or on the lines stacked with it, and shown by captions. A label, a step title, a counter or an app's own text stays up while more is said than it shows, and a headline that echoes the narration stays up while words no caption shows are said. Text that changes at the same moment as a caption is joined to it only when it sits within 0.9 of a line's height above or below it, as a caption's second line does. A caption's words are no longer compared with words another caption shows, so a button or headline that OCR reads beside the narration is not reported. In the 0.4.0 release evaluation, all 27 caption flags in the product demos and explainers were on text that was not a caption: the recorded app's screens, chart labels and counters, step titles, badges and a wordmark, and a recorded talk's own caption. None of them is reported now. On the other 47 clips the evaluation scored, the caption check reports what it did before, including the wrong caption word in a hybrid short: "lesson" where the speech has "list and the". framx's check benchmark gives all 36 planted defects NOT READY and all 23 clean clips READY, as before. Of its ten held-out clips one changes: an edit of the TED talk made without framx is now READY. Its flag compared the caption's first word, "And", with "his desk", the last words of the caption before. Neither Whisper nor Apple's speech model hears that "And", but the check reports words a caption shows in place of the speech, not words it adds.

## 0.4.0 (2026-12-05)

**Graphics made with code**
- Numbered PNG or WebP frames play as a `"sequence"`, as a clip on the video track or as an overlay: `{"pattern": "/abs/chart-%04d.png", "start_number": 0, "count": 360, "fps": 30}`, at any rate from 1 to 120 fps, fractional ones such as `"30000/1001"` included. Before encoding, framx checks that every frame exists with the first frame's size and pixel format, and a render or export stops if a frame changed after the timeline was prepared. In a test of 60 synthetic RGBA frames at 1280x720, PNG and lossless WebP kept every alpha sample and visible colour exactly, and H.264 lost the alpha.
- Media overlays now also keep the transparency of VP8 and VP9 WebM files with alpha. An overlay's `filters` run on its own picture before it is fitted to its box, so `"filters": "colorkey=0x00ff00:0.15:0.05"` keys out a green screen, and `"fit": "cover"` crops the picture to fill its box, where the default `"contain"` shows it whole.
- `"blend"` on an image, video or sequence overlay: `"multiply"` darkens the picture below, `"screen"` lightens it and `"add"` adds light, clipping each colour channel at its maximum. `"normal"` stays the default. Blends follow the W3C compositing equations on SDR, display-referred colour (HDR is converted to SDR first), and the overlay's alpha, `opacity` and `fade` set their strength.
- An overlay's `box` can move and resize: `{"from": [...], "to": [...], "ease": "linear" | "ease_out" | "ease_in_out", "during": [start, end]}`, placed on every output frame of the move, so a range preview shows the same frames as the full render. `"loop": true` replays a video or sequence overlay from its `in` and `"speed"` from 0.25 to 4 retimes it, both only while it stays muted, as overlays are unless they set `"mute": false`. `"above_captions": true` draws an image, video or sequence overlay over the text and captions. A video looped from a later `in` is refused when one pass of its frames would need more than an estimated 2 GiB of memory: cut that part into its own file and loop it from its start.
- `export` writes each sequence as a ProRes 4444 MOV with alpha at the sequence's own rate, and turns a loop into repeated pieces. The .fcpxml carries blend modes and opacity natively (Add as mode 8), keys a moving box on every frame of its move and keeps speed as a time map. The .otio keeps blend modes and moves in framx's metadata and speed as a LinearTimeWarp. The notes name what an editing app shows differently, such as a move in the .otio or an overlay above the captions. The tested projects passed the FCPXML 1.9 DTD and reopened in OpenTimelineIO 0.18.1; importing them into Final Cut Pro, Resolve or Premiere Pro has not been tried.
- The app's editor lists frame sequences, trims them and changes their speed. Its saves keep an overlay's move, `above_captions`, `loop` and `speed`, unless the user drags the overlay's box, which replaces the move with a still box.

**Previews of a changed part**
- `render` takes `preview_frames: [start, end]` (`framx timeline --preview-frames START END`) and renders output frames [start, end) on the full edit's clock, from only the parts of the edit that reach those frames, so overlay animation, captions, transitions and looping sound keep their timing. On a ten-minute edit (a 960x720 AV1 talk rendered at 320x240 and 30 fps with its sound muted, and a text overlay changed near the end), a 60-frame preview took 2.44 s and the full render 119.76 s in one run on a loaded Mac, and the preview's 60 frames matched the full render's byte for byte. A preview's sound comes from a mix of the whole edit. Up to 1 GiB of recent mixes is kept, so after a change to the picture alone the next preview reuses its mix.
- A render's record now keeps the edit's frame layout. A full render or dry run to a file framx rendered before says `frames [a, b) of N (x-y s) changed since the last render to this path`, or that no frame changed. If the last full render took 20 s or more and the change covers under a fifth of the frames, the line gives the `preview_frames` call that shows them first. A dry run of an edit of 60 s or more, to a file framx has not rendered, says how to preview a changed part before encoding every frame. A change to the whole edit, such as its size, rate, filters, caption style or any sound input, is reported as the whole edit, without advice.

**Sound**
- Each audio track takes `filters`, an FFmpeg audio chain that runs on the sped-up or looped sound before gain and ducking (`"filters": "highpass=f=80"`), and its `speed` now goes from 0.25 to 4 (0.5 to 2 before). Chains of `volume`, `pan`, `afade`, `acompressor` and EQ filters keep the source's word and beat times. The timeline's `"snap"` refuses a first music track whose filters could move its beats, and says what to do instead.

**Reading the material**
- `index_video` also measures each shot, in one more decode of the video: camera pan and shake from optical flow, sharpness ranked among the video's shots, and exposure (mean brightness, the share of the picture at black and at white, and tint). `shots` gives them in words beside each shot, such as `steady, pans 0.12 frame widths/s`, `sharp (2 of 40)`, `dark`, `12% at white` or `warm tint`. An index from an earlier version gains them on its next `index_video` or first `shots`. Measuring ten minutes of 1080p30 (scaled up from 720p) took 11.5 s at 2.8 Mbps and 63.0 s with film grain at 90 Mbps, with nothing else running. framx now depends on `opencv-python`.
- `frames` takes `grid` (`--grid`): a labelled line every tenth of the width and height, in the fractions `box`, `position` and `focus` use. On a 9:16 video, `grid: "instagram-reels"` also outlines the safe zone Meta publishes for Reels ads (14% at the top, 35% at the bottom and 6% at each side).
- With the optional `visual` extra (`uv tool install 'framx[visual]'`), `search` adds the shots that look like a description in English or Chinese, each at its closest frame. It runs Google's SigLIP 2 (`google/siglip2-base-patch16-256`) on this Mac through MLX with 8-bit weights, whose vectors match the publisher's (mean cosine 0.9998), and its first use downloads about 1.5 GB. On 60 descriptions of shots in ten videos, searching one video at a time, it placed on average 86% of the described shots in its top five for English queries and 69% for Chinese, against 15% and 7% for the keyword match on Vision labels and on-screen text. Ranking the shots of all ten videos at once, it placed 80% and 53%. A second labeller, working blind on 20 of the descriptions, agreed with a Cohen's kappa of 0.90. Reading the pictures adds 3 to 22 s to indexing ten minutes of 1080p H.264 and about 40 s for ten minutes of 720p AV1, and a video indexed earlier reads them on its first search. `framx doctor` then adds a picture model line.
- `search` (and `framx search`) also takes a folder: it searches every indexed video in it, ranks the matching shots of all of them in one list, and names the video and sound files not indexed yet. The command line shows its progress on stderr.

**Generator**
- `generate` takes `references` (`--references`) to keep a subject or look from other pictures in a picture or a shot, `image` and `last_image` (`--image`, `--last-image`) for a shot's first and last frames (a shot takes references or frames, not both), and `audio=true` (`--audio`) for a shot with sound made with it. Drafts are made without sound, and a draft's finished shot is 1080p or 4K. The `.made.json` beside each result lists its input pictures with their roles and whether it has sound.
- framx knows what each current Volcengine Ark model takes (how many references, which lengths, resolutions and picture sizes) and refuses a request the model cannot take before anything is counted or sent, saying what it takes. A model framx does not know gets the request with a note.
- A shot request that got no reply stays counted, since Ark may still be making it. framx then sends no other shot for that folder until it finds a matching task in Ark's task list, which costs nothing to read: it takes a single match, names several for `task=<id>`, and gives the seconds back after ten minutes with none. `task="pending"` looks now. A picture request with no reply stays counted too.

**Check**
- Two new problems make `check_video` say NOT READY, both only with framx's record of the render: frames missing, when the file holds fewer frames than framx rendered, and a transparent region drawn opaque, when an adopted change made after the render flattened an overlay's transparent parts (framx draws those frames again through a lossless range preview to compare).
- Six new measurements give their times and never block: stretches of a single colour, exposure or tint jumps at cuts, flicker, the WCAG contrast of each text overlay against the picture under it (counting framx's black outline), text inside AI-generated pictures (read at 2 frames a second and reported when read twice or more), and an opaque overlay on a flat ground, often a picture that lost its alpha. Renders and dry runs give that last note too.
- framx's check benchmark now has 36 planted defects and 23 clean clips, up from 32 and 11 in 0.3.0, which caught all 32 and passed all 11. The check catches all 36 and passes all 23, with its thresholds tuned on these cases. Each of the seven planted measurement cases was found at its time, neither new problem came up on ten earlier edits held out from tuning, and the picture checks took 0.17 s on average on the 43 earlier cases.

**Skill and docs**
- The skill is rewritten for edits that mix footage, graphics drawn with code, generated or found material, narration and music. A new `graphics` reference (`framx skill --ref graphics`) covers frame naming, rates, transparency, moving overlays, loops, speed and reading positions off a grid. The MCP server's instructions name the new checks and the search by what shots show.
- The README is shorter, and setup, tools, timelines and renderer notes have their own pages in `docs/`.

## 0.3.1 (2026-12-03)

- Renamed from vidx to framx: the package, the `framx` command, the MCP server and its `skill://framx/`, `ui://framx/` and `framx://profile` resources, the plugins and the skill. Settings are now `FRAMX_*`, and data, cache and config live in `~/Library/Application Support/framx`, `~/.cache/framx` and `~/.config/framx`. Move those folders and rename the variables to keep an earlier setup.
- First release on PyPI (`uv tool install framx`) and in the MCP Registry (`io.github.Daveyuwang/framx`).

## 0.3.0 (2026-12-03)

**Setup with any agent**
- `AGENT_SETUP.md`: the steps an agent follows to install framx, register it and check it, and to start editing through framx's commands while its tools load.
- `framx init` registers framx's MCP server and skill with Claude Code, Codex, OpenCode (both `mcp.servers.framx` and `mcp.framx`, plus `opencode.jsonc` detection), Antigravity and DeepSeek Harness (parsed with PyYAML so comments and multi-line lists stay intact) in each one's own config (and prints the entry for any other harness), with tool calls allowed 30 minutes where a harness limits them. It starts the server by its absolute path or through `~/.config/framx/launch`, leaves registrations you made yourself as they are, points entries init wrote at the current framx (except a Claude Code entry with its own `env`, which gets a note), isolates malformed configs per harness, copies a file before changing it, never writes an API key, and `--dry-run` shows the changes.
- `framx doctor` (`--json` for agents) checks the Mac, ffmpeg, Swift, the data and cache folders, the speech model, the cloud and generator settings, starts the server as a harness would and probes both `2025-11-25` and `2026-07-28` MCP handshakes, and audits each installed harness for registration, timeouts, and DeepSeek Harness secret stripping, each failure with its fix.
- The canonical framx skill is split into a concise `SKILL.md` and four focused `references/*.md` guides (`timelines`, `captions`, `material`, `review-memory`), exposed via `framx skill --list` / `--ref`, synced into `plugins/claude-code`, `plugins/codex`, and a new in-repo `plugins/antigravity` plugin, and served over MCP via the SEP-2640 `io.modelcontextprotocol/skills` extension (`skills/list`, `skills/get`, `skill://framx/*` resources with SHA-256 digests) alongside a dynamic `framx://profile` resource.
- MCP protocol upgrades for long-running work and human-in-the-loop review:
  - Capability-negotiated, task-optional MCP Tasks (`io.modelcontextprotocol/tasks` on `2026-07-28` and metadata fallback on `2025-11-25`) backed by an async `JobManager` with cooperative cancellation (`tasks/get`, `tasks/update`, `tasks/cancel`, `tasks/result`, `tasks/list`) and live ffmpeg/generator progress reporting; non-Task clients continue running synchronously.
  - Capability-gated Form and URL MCP Elicitation (disabled automatically when `FRAMX_NONINTERACTIVE=1`): `remember` confirms before replacing user-confirmed rules, `feedback` asks pending platform taste/length questions directly, and `review` supports URL-mode handoff with a **Done reviewing** button (`POST /api/clips/<id>/done`) and standalone `framx app` reuse.
  - Lightweight SEP-1865 MCP App review card (`ui://framx/review-card.html`, `io.modelcontextprotocol/ui`) with an app-only `framx_app_action` callback and an Antigravity `aux_pane` entrypoint.
  - Optional loopback-only Streamable HTTP transport (`framx mcp --http`, guarded by a `0600` Bearer token in `~/.config/framx/http-token`).
- `framx app` now supports DeepSeek Harness (`dsh --profile headless --json`) and OpenCode (`opencode run --format json`) alongside Claude Code and Codex, and opens in Bench and Review mode with clear guidance when no headless CLI agent is ready.
- `check_video` surfaces concrete stderr on ffmpeg and Apple Vision helper failures instead of bare exit codes, checks zoomed crops of any shape (tall ones included) for top/bottom face cuts in the source, and follows and checks the picture a clip's own `filters` make (no false widening note, and the edges of custom filter crops are checked).
- `render` and `check_video` report flash frames when a clip's `in` or `out` sits a few frames from a hard shot cut in its source file.
- Chinese and Japanese captions break at speaker pauses and between whole words (keeping particles, directional/result complements, closing/opening punctuation and two-character compounds together).
- `generate` saves a fetched video task atomically once under a lock and reports a missing download link with its task id.
- The plugins' launcher also finds framx in `~/.local/bin` when an app starts it with a short PATH, and the Codex plugin passes the generator's settings on.
- One Whisper run at a time on the whole Mac, whatever cache folder each process uses.
- The app keeps the model of the session that opened it only when Claude Code or Codex can run it (a Claude or OpenAI model), instead of handing any other model id to Codex.

**Workflow**
- Optional generator: with `FRAMX_GEN_API_KEY` set, the `generate` tool (and `framx generate`) makes a picture or a short video shot with a generation API, tested on Volcengine Ark (Seedream 5.5 pictures, transparent ones included; Seedance 2.5 shots without sound, from a prompt or a first-frame picture, with 480p drafts). Results go into the clip's material folder with a `.made.json` record beside each; `FRAMX_GEN_LIMIT` caps pictures and seconds of video per folder and per day, a failed request gives its share back, and a shot still being made is fetched later by its task id without making it again. The app's proposals never get the tool, and Settings shows the generator without its key.
- Where material came from: a `<file>.made.json` beside a file (written by `generate`, or by the agent for material it made with code or downloaded) shows in `media`, under the clip in the editor and in an export's notes, and `check_video` measures the AI-generated files in a render and names material in a `material` folder with no record.
- `export` (also `framx export` and **Export project** in the editor) writes a clip's edit as an .fcpxml for Final Cut Pro and DaVinci Resolve and an .otio for Premiere Pro and Resolve, with the captions as an .srt. Clips point at the original files; what an editing app cannot take as framx drew it comes as stills and markers, and the export lists it.
- The app makes up to five candidate clips from one brief, each from a different part of the video, and the editor switches between them.
- The editor puts a picture over the video at the playhead, holds the frame at the playhead, and adds a clip or picture from another file. A picture the agent put over the video can be retimed, moved to a preset place or removed.
- Render records keep each sound track's level against its own file.
- A timeline overlay can draw the sound as it plays: `{"waveform": "voices" | "mix", "box": [x, y, width, height]}`, with `start`, `end`, `color`, `opacity` and `fade`. "voices" draws the clips' own sound and voice tracks without the music under them. `render` reports a waveform that sits across the captions, the editor lists it with its times, and an export leaves it out and names it in its notes.
- A frame held at the last frame of its file, and so a blurred end card after a clip that plays to the end of its file, no longer drops out of the render: a held frame is the frame on screen at its time.

**Captions**
- A new default look, from the agent benchmark's visual reviews: Arial Black in white with an outline and a soft shadow, at most two even rows per caption, and the word being spoken in yellow. Chinese and Japanese captions use PingFang and colour no word. Square and wide frames get larger captions placed higher, clear of a player's controls.
- Rows break at a comma or a breath rather than after a word such as "the", "and" or "every", or a number that counts the next word ("11 | hours"), never inside a key phrase, and reluctantly between two capitalised words. A row holds as many characters as the font, size and frame width allow, and framx breaks the rows itself, so a larger size no longer leaves libass to wrap them at random; a single word too wide for the row is drawn smaller instead of running off the frame. Korean counts as wide as Chinese.
- `caption_style` takes `keywords` (phrases coloured in place of the spoken word), `highlight` (their colour, or `false`), `color`, `font` (any font installed on the Mac: framx measures how wide it draws in one ffmpeg run of about 0.05 s and refuses one libass cannot find, which it would replace with another face such as Helvetica or Monaco), and `area` (the span of the width to centre the captions in). `size` is now a scale against the default for the frame, 1 being the default; a size from before, a fraction of the frame's height, keeps its ratio to the earlier default (within 0.5 to 2), so it draws larger along with the new default. A key set to null goes back to framx's default, also over the user's profile.
- The simple `render` (video and cuts) takes `caption_style` too, and a kept caption look fills in only the keys the agent leaves out.
- A box behind the captions is one box around both rows.
- The `render` tool no longer tells the agent to leave the caption look alone. `render` and `check_video` report captions placed under a phone app's buttons in a 9:16 frame and text overlays that cover the captions; a text overlay at "bottom" moves up above the captions instead. Two rows placed near the top, or a subtitle that wraps to more, move down far enough to keep the first row in the frame.
- The app's caption sizes are relative to the default, and it can turn the word colour off.
- `check_video` reads captions from where the render drew them, so captions moved up or made larger are still checked, and says NOT READY when it can read none of a render's captions, where before it passed with "checked 0 caption lines". It does not ask this of captions in a script Apple Vision cannot read (such as Hindi or Greek), captions under a title card, or a file rendered before this version, and it judges caption placement only in files rendered with it.
- The word colour leaves Hindi and Thai vowel signs with their letters, and the letter spacing that keeps heavy Latin type apart is left out for Arabic, Hebrew, Hindi, Thai and other scripts whose letters join, so they draw as before. A key word matches whole words only ("well" no longer colours "we'll"; in Chinese captions, a whole word).
- A kept caption look leaves out key words and the caption area, which belong to one video, and an app proposal that changes one caption key keeps the others.
- `caption_file`: the agent's own `.ass` script, burned in over the picture, for captions `caption_style` cannot draw, such as word-by-word karaoke or a second language. Its lines in the style `Caption` caption the speech: they go into the `.srt`, `check_video` compares them with what is said, and a wrong word is to be corrected in the file, which the finding names, not with `fix_words`. Caption lines of the same text that touch or overlap are one caption (87 karaoke events became 15). Lines in other styles are drawn and not compared, and the check leaves them out of what it reads, as it did a French line on a TED excerpt. A Caption line most of whose words are not spoken within 0.6 s of it is reported from the word times alone, where the speech has a transcript. A `caption_file` turns framx's captions off unless `captions` is true, and the app shows its lines and leaves them, and the video's shape, to the agent.
- `render` and `dry_run` write a `.words.json` next to the video (`clip.words.json` for `clip.mp4`): every word as it plays, in output seconds, with its file and its time there, and how framx groups the words into captions, also with captions off. A proposal accepted in the app brings its own.
- `check_video` compares captions with the speech on every video, also when framx's captions are off, so captions the agent burns in itself are checked; their fix says to correct them where they were drawn, not with `fix_words`. When it reads no captions and the render drew none, it says so as a measurement; a `caption_file` whose Caption lines it can read none of is NOT READY, as framx's own captions are. A wrong word in the agent's own captions was caught on three real talks, while five real clips without captions stayed READY. Without framx's own lines to compare, an OCR misread is harder to dismiss: on one of three talks with the agent's own styled captions, a 0.3 s misread was flagged. A check of a 30 to 45 s clip without framx's captions took about 10 to 25 s, where it was skipped before; the app's Save and check runs the same check.

**Check**
- `check_video` reports a picture that stands still: when nothing in the frame but the captions changes for 10 s or more and over half the video, as in a voice read over one card, it says NOT READY and names the fixes (a waveform of the voice, a new card or picture for each part, pictures or footage under the voice, or telling the user why it stays still); still stretches of 3 s or more are measured. A swapped label or a title fading in on the card does not count as movement; a cut, a new slide, footage, a speaker's inset and a waveform do.
- A caption word given to `index_video` as a name is no longer accepted without listening: it gets the second listen like any flagged word, and is set apart as a name only when it looks like one (CamelCase, or not a dictionary word) and that listen hears something close. In the agent benchmark, an agent had passed the wrong caption words as names to turn NOT READY into READY without a new render; on a clip of a real talk with "streams" captioned for "dreams" and "streams" passed as a name, the check now reports the wrong word, where before it reported nothing.
- When flagged caption lines get no second listen, because the Mac runs macOS before 26 (Apple's speech model needs 26), the language's model is not installed or the helper fails, and no cloud listener is set up, `check_video`, `framx check` and the app say so and why, where before those lines were left flagged with no reason given.

**HDR footage**
- HDR video (HLG, as iPhones film by default, and PQ) is converted to SDR BT.709 in renders, frames and contact sheets, and in the pictures Apple Vision reads for shot tags and following the subject. Before, it came out grey and washed out, and a render kept the HLG tags on an 8-bit file. The conversion follows Apple's own. `media` says when a file is HDR.

**Framing**
- The framing check tells a clip with a fixed focus to move it toward the cut side first, then to follow the subject, and a clip that already follows to be split where the subject moves with each part framed on its own; the whole picture on the clip's background (`"fit": "pad"`) is last. The render note on a follow crop that had to widen no longer suggests a fixed focus for the whole clip. A part of a clip cut where the subject moves that still cuts its subject can still be told to follow, which widens again.
- A crop wider than its source, such as 4:3 footage filled to 16:9, is checked for a face cut off at the top or bottom, and told to move its focus up or down. The faces are found in the source, where they are whole, and the crop's rows say how much of each the frame keeps; on the rendered frame Vision boxes a face whose eyes are cut off as if it were whole. On a 4:3 TED talk filled to 16:9, a fifth of the face separated the framings with the eyes cut off (0.27 of the face or more) from close-ups that only trim the forehead (0.12 or less).
- A clip that follows its subject and had to widen to the whole picture is not checked at its sides, where only the recording's own edge can cut the subject. On a TED talk at 1080x1920 that edge cut the speaker's shoulder for 6 s, and the check said NOT READY though no crop could fix it; it now says READY.
- In a clip shorter than two seconds the framing check looks four times over the clip and reports a cut seen in two looks in a row, which is half the clip. Before, a cut had to last a full second inside one clip, so a face cut in a clip under a second never counted, and one in a clip of one to two seconds counted only when it lasted most of the clip.
- `background` on a picture clip, or for the whole timeline: a colour, `"blur"`, or a still picture such as a card the agent made, filling the frame around a picture that does not fill it (`"fit": "pad"`, or a follow crop that widened). It is black by default, so a follow crop that widens now shows the picture on black, where before it sat over a blurred copy of itself; `"background": "blur"` brings that back. App saves and reverts of earlier renders render with the new fill.
- Such a picture, and one with `"fit": "blur"`, is placed so its bottom edge does not run through framx's captions: up above them when room is left, otherwise down so the captions sit on it. On a TED talk at 1080x1920 the 4:3 picture now sits from 17% to 59% of the height, the captions below it.
- Two focus points, `"focus": [[x1, y1], [x2, y2]]`, show two crops of one clip's picture, stacked in a tall or square frame and side by side in a wide one, each tightened by `zoom`. In a tall or square frame, the captions sit on the seam between the crops when every picture clip is split, and render says which `position` puts them there otherwise. The framing check looks at each crop on its own, at its sides where it trims the picture's width and at the top and bottom where it trims its height, and names the focus point to move. On a four-person panel at 1080x1920, points [[0.11, 0.42], [0.88, 0.34]] with zoom [2.5, 2.5] showed one speaker in each crop with no framing finding.

**Changes made after the render**
- `adopt` (and `framx adopt VIDEO CHANGE`) keeps a change the agent made in place to a file framx rendered, such as a colour grade or a sound pass, as that render, when the file keeps its size and its length within 0.15 s (ffmpeg's loudnorm rounds the length up to the next 0.1 s). `check_video` then checks it with its timeline again, reading its captions and picture from the file and taking a line as framx's own when half its words or more are among framx's captions there, and the app opens, checks and saves it. It is not a new version: the next render, the agent's or an app save, starts from the timeline without the change, and the render report or `feedback` says so.
- Until it is adopted, a render changed in place is NOT READY in `check_video`, `render` will not write over it and names `adopt` instead, and the app's Save, Preview, Revert, and Ask with unsaved edits refuse it with a message for the user; Ask without edits goes to the agent, which can adopt the change. A file of another size or length is treated as one framx did not render, and the app tells the user to ask for a new render.

## 0.2.0 (2026-11-30)

The first version meant for other people to use. 0.1.0 cut clips by speech; 0.2.0 is an editing bench with an app, a timeline engine, a release check and a memory of the user's edits.

**Editing**
- One JSON timeline for the whole edit: clips from several files, stills, title cards, speed, transitions, overlays, text, music and other sound with ducking under voices, subtitles, loudness.
- Cut edges kept clear of each word's sound, an end card, and crop focus.
- Music analysis: tempo, beats, 3/4 or 4/4 bars, song parts and which come back, and how to play a track in a given length with its phrases whole. Cuts snap to the beat or the bar.
- Crops that follow the subject with Apple Vision, widening over a blurred fill when the action is too wide.
- Narration with a voice on the Mac; `fix_words` for transcript errors; caption looks.
- Speech in Chinese, Japanese and other languages, and other-language lines found inside an English talk.
- Shots tagged by Apple Vision (scene labels, text on screen, people and faces), searchable.

**Checking**
- `check_video` opens with READY or NOT READY: caption words against the speech with a second listen from Apple's speech model, captions past a cut or out of time, speech cut mid-word, distortion, dead air, people cut by the edge of a clip cropped from a wider picture, music joined off the bar, untranslated lines.
- `framx lessons`: kinds of problems agents keep leaving across videos.

**App and agents**
- `framx app`: a local web app that runs the user's own Claude Code or Codex, with its own sign-in, shows the agent's steps live, and opens the result in a word-level, multi-track editor with draft preview, agent proposals, undo and redo, and a review of the check's findings.
- Plugins for Claude Code and Codex.

**Memory**
- Typed defaults per platform (size, fit, captions and their look, end card, music level, length), rules that need a second video before they apply, one question per platform about what clips should keep, pinned reference cuts and revision examples with the user's reason. Everything kept can be seen and forgotten.

**Fixed after an agent benchmark**
- `check_video` no longer calls a close-up NOT READY because the shoulders touch the frame's edge: a face cut by the edge still counts, and so does a body cut with the face beside the edge. One agent re-rendered a well-framed close-up four times and still handed it over NOT READY.
- Clips that pick up the same file where the one before stopped, as when a passage is split to frame each part, are mixed as one stretch of sound. The seam is no longer reported as a cut inside a word, and a word across it keeps its caption.
- Chinese and Japanese captions break between the words that Apple's NaturalLanguage tokenizer finds, instead of by width alone, and a Japanese particle stays with the word before it.
- In a 9:16 frame, default captions sit above the bottom quarter and in from the right edge, where TikTok, Reels and Shorts draw the account, description and buttons, and the render tool no longer suggests a box behind them.
- The caption check reads captions under a text overlay. Before, every frame under an overlay in the caption band was left out, so a name tag kept up for a whole clip turned the check off.
- A clip's own `filters` apply to its picture before it is fitted to the frame. A crop there, in the source's pixels, made the whole render fail.

**Also fixed**
- Saving an edit in the app no longer fails when the words the user leaves out cannot fill the length the clip came with: the clip follows the edit, and a length the user sets in the same save still holds.

**Speed**
- Whisper large-v3-turbo at 8 bit with each window encoded once: on a 14-minute talk, indexing took 34% less time and 30% less memory than the same model at 16 bit through stock mlx-whisper, with nearly the same word error rate (5.28% against 5.22% on the longer test talk).

**Evaluation**
- Benchmarks for speech recognition, the release check and Claude Code with and without framx, in [`eval/runs`](eval/runs), and a simulated user for the memory loop, in [`eval/simusers.py`](eval/simusers.py).

## 0.1.0 (2026-11-19)

Cut a clip from a long recording by what is said: a local word-timed index, cuts placed in the quiet points between words, captions, and a check of the burned-in captions against the speech, as an MCP server and a CLI.
