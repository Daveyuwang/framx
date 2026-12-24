# Make an edit in chat

[Set up framx](setup.md#connect-an-agent) | [App tour](README.md) | [CLI and MCP tools](tools.md) | [Timeline format](timelines.md)

Stay in the conversation where the brief and files already live. Your agent chooses the material. framx can return timed evidence, an editable movie, subtitles and checks without opening a browser or launching a second agent. You can then ask for a revision, even in a fresh chat, by giving it the last saved movie.

> Pull out the speaker’s rule about meetings and the result. Keep the original pace, stay under 15 seconds and add captions. Give me the file and tell me what you checked.

> 把第一版改成竖屏和方形各一份，保持声音不变，给我看关键画面的对比。

Attach an accessible local path. After [connecting](setup.md#connect-an-agent), open a new session. A host can choose the task skill by name. Use `$framx` in Codex to specify it explicitly. The examples below use `framx` on PATH. In a source checkout prefix each command with `uv run`. Use a fresh output name each time.

Use [`framx call NAME`](tools.md#choose-a-tool) with the exact MCP arguments or run a short command such as `framx edit-video`. Command names accept the tool spelling too. Preview one to six output times with `preview_times=[0,2]` or `--at 0 --at 2`. With `dry_run=true`, only those frames render.

In chat, `edit_video` returns the movie and a matching SRT when it has subtitles. For the movie alone pass `sidecars="none"`. Use `sidecars="all"` to include word timings. The Python and command-line defaults still include word timings.

## Pick the shortest route

| Request | First action | What to look for |
| --- | --- | --- |
| Keep the introduction | `edit_video` with `video` and `cuts` | Source time in seconds, in playback order |
| Shorten both ends | `trim=[1.5,0.5]` or `--trim 1.5 0.5` | Seconds removed from the start and end of this movie, before speed changes |
| Play backward or make a loop | `direction="reverse"` or `direction="pingpong"` with `video` | Watch the turn and the seam. `mute=true` removes the entire audio stream. |
| [Slow a shot down](#slow-a-shot-down) | `speed=0.5` and `smooth=true` with `video` | Fast movement in the result |
| Remove a retake or a word | `prepare_edit` with `words=true`, then `edit_video` with `remove` | The exact occurrence, both sides of each join |
| [Cut every um and uh](#cut-every-um-and-uh) | `remove="fillers"` with `video` | The times and words in `fillers`, and what stayed in |
| [Add subtitles from files](#add-subtitles-from-files) | `subtitle_tracks=[{"source":"/work/en.srt","language":"en"}]` with `video` | The languages and line counts in `subtitle_tracks` |
| [Mute a word or a moment](#mute-a-word-or-a-moment) | `mute=["big shot",[12.3,12.8]]` with `video` | The times and words in `muted_parts`, and the captions |
| [Blur faces](#blur-faces-or-part-of-the-screen) | `hide="faces"` with `video` | The shots without a face in `notes`, and moments where one still shows in `check` |
| [Blur an address or a key](#blur-faces-or-part-of-the-screen) | `hide=[{"box":[0.6,0.05,0.35,0.06],"start":3,"end":8}]` with `video` | A frame from that time in the result |
| Keep a spoken line | `edit_video` with `quotes` | Exact transcript, unique match, captions on by default |
| Find the strongest argument | `prepare_edit` with `query` | Timed passages including context, uncertainty and earlier preferences |
| Remove black bars | `region="active"` or `--region active` | Inspect the selected frame edges. Check the position of any retained credit |
| Choose shots without speech | `prepare_edit` with `mode="shots"` | Scene labels, visible text and sampled picture |
| [Follow the rhythm of a film](#follow-the-rhythm-of-a-film) | `prepare_edit` with `mode="shots"` on that film | Its tempo, the cuts on a beat and the length of each shot in beats, in `rhythm` |
| [Show two cameras](#show-two-cameras-at-once) | `edit_video` with `panels` | Parallel views and one independent sound track |
| Build a film | `creative_tools`, then `edit_video` with `timeline` | A separate source and purpose for each shot, text and sound on editable tracks |
| Find a previous export by a line | `app` with `action="inspect"` and `query` | Matching movies, dates, sizes and output times |
| Fix a detail marked in the editor | Pass the copied `marks` to `prepare_edit` | Pinned output frames, active shots and overlays |
| Change one phrase | `replace_text` on the export | One editable match and the path that changed |
| Meet a file limit | `max_bytes` on `edit_video` or `deliver_versions` | Actual byte count, retained dimensions and mix, fine detail in motion |
| Deliver several formats | `deliver_versions` on the export | Rebuilt layouts, decoded mixes and comparison sheet |

## Steady a clip and apply a colour grade

```sh
framx edit-video stable.mp4 --video handheld.mov --stabilize --lut film.cube
framx edit-video softer.mp4 --video stable.mp4 --look '{"contrast":0.94}'
```

The second edit keeps the original clip, the LUT and the shake correction. Use `--no-stabilize` or `--look '{"lut":null}'` to remove one. For several different grades, put a `look` object on each timeline clip. The stabilizer enlarges the picture slightly to hide the edges it moves, so check that nothing important near the border is lost.

## Slow a shot down

```sh
framx edit-video slow.mp4 --video jump.mp4 --speed 0.5 --smooth
```

In chat, use `edit_video(video="/work/jump.mp4", output="/work/slow.mp4", speed=0.5, smooth=true)`. A 30 fps recording at half speed has 15 new pictures a second, so each one shows twice and the movement looks like steps. `smooth` draws the pictures between them. macOS 15.4 and later do this with Apple’s frame rate conversion, and FFmpeg does it on older systems or where that fails. Watch fast movement in the result, because the new pictures are estimates.

A cut inside the footage stays a cut, and a picture that stays on screen for a while stays still. Footage that already has enough pictures, such as 60 fps at half speed in a 30 fps movie, plays as recorded. The first shot of each picture size can take ten seconds longer while macOS gets ready. framx keeps the drawn pictures, so a later change to a title does not draw them again.

On a saved edit, `smooth=true` applies to every clip and video overlay that plays slower than it was recorded. `smooth=false` removes it. For one clip, set `"smooth": true` in the timeline or check **Smooth motion** in Studio.

## Follow the rhythm of a film

> Look at how ref.mp4 is cut to its music, then cut my skate clips to song.mp3 in the same way.

Your agent reads the film with `prepare_edit(video="/work/ref.mp4", mode="shots")`. For a film cut to music, the answer has a line like this.

```text
Cut to music at 112.5 BPM. All 8 cuts fall on a beat, 5 at the start of a bar of 4. Shots last 4 8 6 8 8 6 8 8 8 beats.
```

The agent starts your song on a bar and gives your clips the same lengths in its beats. `"snap": "beats"` in the timeline then puts each cut exactly on its beat. framx says nothing about the rhythm when the cuts could be on the beats by chance, or when the film has only a few cuts, no beat or more than eight minutes.

To follow the film again another time, ask your agent to keep it as a reference, or choose **Memory → References → Add reference clip…**.

## Make a silent loop

```sh
framx edit-video /work/loop.mp4 --video /work/original.mp4 --direction pingpong --mute --retime-to 6
```

Use `edit_video(video="/work/original.mp4", output="/work/loop.mp4", direction="pingpong", mute=true, retime_to=6)` in chat. The two passes together take six seconds. Omit `retime_to` to keep the source speed. Use `cuts` to choose the material before reversing it. Both halves point to the original footage. For a short loop at a fractional rate such as 30000/1001, framx may use 30 fps if the same frames fit the exact requested time. Choose `fps="source"` to keep the original rate. Keep existing credits visible. Review at least two repetitions in a player. To require a file with no audio stream, include `{"op":"no_audio"}` in your verification rules.

Pass the exported MP4 back as `video` to resize it or change a label. Direction applies to plain source shots. On a layered movie, edit the individual source shots or deliberately use `flatten=true` to reverse the finished picture and sound together.

For animated lettering, use `\n` inside a title string to force a line break within the same style. With `dry_run=true`, inspect `motion_layout` for row text and font sizes before writing a file.

## Cut a recording

A timed trim needs no transcript or model. For a shot with muted cutaways, a split screen or an edit with one continuous soundtrack and muted picture sources, the automatic check can match the delivered stereo sound to the expected source times in half-second windows. For fades on a continuous soundtrack, it applies the requested fade to the reference and checks both edges of the export. It reports the weakest correlation and the median level change, and checks clipping and long silences. If the match is uncertain, the result says so. Listen to that export. Check the pictures separately. For an insert, `inserts` lists the source in-point, mute state and output frame interval, and the sheet samples both sides of the cut. If an index already exists, framx can still warn when an exact time cuts through a word. To get an idea of the edit before encoding, add `--dry-run`. Indexes can be cached, but the plan writes no movie, captions, word map or render history.

```sh
framx edit-video trim.mp4 --video talk.mp4 --cuts '[[0,3.36]]' --json
```

For an untranscribed recording, trim pauses by sound level and give the voice a more even level in one pass through the editor.

```sh
framx edit-video interview-cut.mp4 --video interview.mp4 --trim-silence --voice-clean
framx edit-video talk.wav --video microphone.m4a --trim-silence --silence-db -42 --min-silence 0.8 --silence-padding 0.16
```

The MCP equivalents are `remove_silence=true` or `remove_silence={"threshold_db":-38,"min_silence":0.6,"padding":0.12}` and `voice_clean=true`. Tool definitions leave out these two, `stabilize` and `look`, so name them when you ask an agent. Silence detection reads the first audio stream. Every channel must stay below the threshold for the minimum interval. It leaves padding on audible edges, rounding outwards to keep whole picture frames. Review the cut list with `--dry-run --json` and listen at each join. Continuous music can mask pauses. Keep a lower threshold for soft speech. For a word-based edit, use `max_pause` instead.

For sound-only output, choose WAV, FLAC, M4A or MP3. These deliver a stereo 48 kHz mix and report the source ranges as JSON. Only movie exports reopen with live tracks in Studio.

A direct cut from one recording skips loudness normalization and keeps its level, unless a saved preference sets one. When mixing a cut, framx applies short ramps at the edges and limits peaks that would distort, so a loud effect lowers nothing around it. Only if that takes more than 6 dB does it lower the whole mix. Read `audio.limited` and `audio.change` for both in dB. A whole, unchanged AAC track in a compatible container can be copied, even when adding a title or reframing the picture. Check `same_audio_packets` for a confirmed match. Use `--loudness` for a target. `--loudness false` keeps the level, including the target of a saved edit. Append an independent layer with `--audio '{"source":"/work/score.wav","role":"music","fade_out":1}'`. On a saved edit this adds to the existing tracks. To replace the mix, add `--mute` or put `"replace":true` in the object, like `--audio '{"source":"/work/story.wav","role":"voice","replace":true}'`. `--mute` alone gives a silent delivery. The replacement silences the old picture sources and removes the other audio layers from the new edit. The previous file stays intact. If the mix drives captions or a waveform, specify the full timeline. On a constant-rate H.264 MP4, `--codec copy` keeps the original encoded frames for a sound change or a trim to one range. Check `same_video_packets`. Choose `--codec hevc` to deliver HEVC or `--codec h264` for wider compatibility. A new timeline normalizes by default. Set `"loudness":false` to preserve original levels under a picture insert or motion graphic.

For speech, find the setup and the consequence together. These times are from the [sample talk](../.claude/skills/verify-framx/features/headless.md). Read the times from your own recording.

```sh
framx prepare-edit talk.mp4 --query meetings --json
framx edit-video rule.mp4 --video talk.mp4 --cuts '[[6.84,19.11]]' \
  --max-duration 15 --captions --sheet rule.jpg --listen rule.wav --json
```

- Use `--quote 'the exact words'` in place of `--cuts`. Repeat the flag in playback order. If a line repeats, choose the sentence numbers below or give explicit times. Check any uncertain words against the audio. Correct spellings at the source with `fix-words`.
- For a single recording without other tracks or a file limit, `--speed` can raise the frame rate up to 60 fps. This keeps more motion at fast playback. For instance 29.97 fps at double speed becomes 59.94 fps. Use `--fps source` to keep the original rate or `--fps 24` for a fixed delivery rate. MCP accepts `fps="source"`, a number or a fraction such as `"30000/1001"`. Set `fps` inside a complete timeline.
- `--max-duration 15` rejects a cut over 15 seconds. It leaves natural speed alone. Trim or shorten pauses with `--max-pause` when appropriate. Only use `--speed` or `--retime-to` for a requested speed change. A complete timeline sets speed per moving clip.
- For long recordings pass the response’s `next_offset` as `--offset`. When the file already has an edit, the default is its timeline. Choose `--mode speech` or `--mode shots` to use the flattened output as a source.
- MCP takes absolute paths. It returns pictures unless disabled. An optional `listen_from` adds up to 20 seconds of mono audio at 16 kHz. These samples go to the calling agent. For local review use `--sheet` and `--listen`, with `--listen-from` for later joins. A mono excerpt cannot establish stereo quality.

## Keep everything between two spoken phrases

```sh
framx edit-video Section.mp4 --video Talk.mp4 --quote-range "When we arrived" "we packed up" --sidecars srt
framx edit-video Short.mp4 --video Section.mp4 --quote-range "" "the first night" --sidecars srt
```

In MCP use `quotes={"from":"When we arrived","through":"we packed up"}`. This selects the first phrase, everything between and the closing phrase. Omit one key or pass an empty string for one CLI endpoint to keep that edge. A list of quotes selects separate excerpts. Matching ignores case and punctuation, respects word boundaries and accepts only one ordered match. If a take repeats, use a longer phrase or choose from the returned intervals.

When you supply a saved movie, `quotes` searches the original words of its clips and narration in playback order. To close long speech gaps, set `max_pause` in seconds. Silent inserts stay in place. For numbered words and sentences, inspect the movie with `mode="speech"` and use its `transcript` ID. [The other tracks follow the cut](#cut-a-finished-movie).

Check if an authored or translated line needs new wording near a boundary.

### Cut a finished movie

Pass the exported MP4 as `video` with `remove`, `cuts` or `trim` in its own seconds. The result is a new edit from the original sources, so every track stays editable.

- Every shot that stays looks as it did. A title card or still gets shorter. A moving shot splits at the cut, with its zoom or camera move where it was.
- Music and loops play straight on. A trim at the start takes the same seconds off the song, so shots stay on their beats. The song now ends with the shorter movie. Listen to the end or give it a `fade_out`.
- Narration, sound effects and the sound of an overlay lose the part that was cut. A pinned sound goes when its moment is gone.
- Titles, pictures, subtitles and captions stay on the frames they were on. One that lies across the cut stays one item. A picture that moves there makes its whole move in the time that is left.
- A dissolve stays if both shots still reach over it. Otherwise it becomes a straight cut.

A cut within a frame of a picture cut lands on it. If part of the edit cannot follow, framx cuts the delivered picture and sound as footage, and the reply says why. Reasons are a caption file, a cut where a J or L cut overlaps, less than half a second left of a title card, and filters that count time. A new speed also needs an edit without separate audio. To cut the finished file on purpose, use `flatten=true`.

## Choose a specific take

Ask for “the second time she says it, including what happened next.” Each passage has a 1-based `number` in the original recording, even when you search or turn the page. Results include two lines on either side of each hit when available. Only matching lines carry `match: true`. Search looks for the full phrase first. If it finds no full phrase, it returns keyword matches. Read `best_match` and `match_type` before quoting anything. To explore a longer talk, omit the query and start at offset zero. The first page can include an `outline` with sample lines and offsets. Use the offsets without a query to read each section.

A speech search can also return `graphics`, up to eight time ranges with likely slides, charts or text across the bottom of the screen. For a simple captioned cut, pass the original `video` and `cuts` with automatic or written subtitles. The editor uses its shot index to reserve subtitle space on those diagrams. Inspect the frames, particularly when a chart occupies only part of a shot. Lines that would cover text in the footage, such as a name plate, move clear of it, and `notes` gives the times. For one fixed place, set `caption_style={"position":0.73,"size":0.9}` or pass that JSON to `--caption-style`. framx then moves nothing and reports text that the captions cover. The bottom edge is a fraction of frame height. Keep it at 0.73 or less for phone controls. Preview with `dry_run=true` or `--dry-run` to check the estimated caption area and font size before encoding. Type size is a scale. When fitting a wide shot onto a square with `pad` or `blur`, written captions you positioned by hand stay anchored to the fitted image. An explicit new placement takes precedence.

For tall phone exports, `fit="auto"` may trim the blank edges of a dark slide. A short two-column slide can place its notes below the chart if the plot grows and no note block shrinks. The divider must stay clear of text and marks. A broad, smooth change of lighting can cross it. Each view retains its share of the divider. Inspect the credit, labels and any highlights in motion. Use `fit="pad"` on that shot to keep the original columns and margins.

For a local audio excerpt, add `--listen hit.wav` to a speech query. The excerpt starts one second before the best hit on that page. An explicit `--listen-from 0` starts at the beginning. In MCP, `listen_from="match"` sends the excerpt to the agent. On a page without a match, specify a time instead.

When a transcript lacks punctuation, framx checks long passages for pauses in the recording. These breaks help you navigate. Listen to the surrounding words to check that a thought is complete. In **Quick cut → Select by text**, use Enter and Shift+Enter to move between results in context. Press the plus beside the first line, then Shift-click the last one to keep a range.

After reading the passages, send the original `video` and `version` with `selection` containing the returned `transcript` ID and an ordered list of `sentences`. For this sample the argument, rule and result span sentences 4 to 8. Check your transcript first. Adjacent numbers keep their original pause. This route also burns in captions and writes an SRT by default.

```sh
framx prepare-edit talk.mp4 --query meetings --json > passages.json
VERSION=$(python3 -c 'import json; print(json.load(open("passages.json"))["version"])')
python3 -c 'import json; print(json.dumps({"transcript": json.load(open("passages.json"))["transcript"], "sentences": [4,5,6,7,8]}))' > pick.json
framx edit-video take.mp4 --video talk.mp4 --version "$VERSION" \
  --selection pick.json --max-duration 15 --json
```

If a word correction, re-index or changed file invalidates a selection, read the recording again. In the editor, **Quick cut → Select by text** lets you hear the order and **Copy for agent** carries the same selection into chat.

## Cut out a take or a word

> 删掉前两句自我介绍，还有 “So we tried one rule” 开头那个 “So”。别的都留着，加字幕。

`remove` keeps the rest of the original recording in order. Give source times in seconds, for example `--remove '[[0,3.36]]'`. For a particular occurrence, ask for `--words` and use the 1-based word or sentence numbers you find. The sample talk starts sentence 5 with word 32. Inspect the words before using these numbers.

```sh
framx prepare-edit talk.mp4 --words --json > dialogue.json
VERSION=$(python3 -c 'import json; print(json.load(open("dialogue.json"))["version"])')
python3 -c 'import json; print(json.dumps({"transcript": json.load(open("dialogue.json"))["transcript"], "sentences": [1,2], "words": [32]}))' > omit.json
framx edit-video shorter.mp4 --video talk.mp4 --version "$VERSION" \
  --remove omit.json --captions --json
```

Drop either list if you only need one. Captions default off for removals. Each `removed` entry includes the omitted source range and `at` in output seconds. Listen across those joins. If a word overlaps another, listen to the original and supply explicit times. Use one of `--remove`, `--selection`, `--cuts` or `--quote` at a time.

## Cut every um and uh

> 把 um、uh 这些口头禅都剪掉，先告诉我剪哪几处，再导出。

```sh
framx edit-video clean.mp4 --video interview.mp4 --remove fillers --dry-run
```

In MCP use `remove="fillers"`. A transcript leaves most of these sounds out, so framx listens to the recording again for them. It cuts each one together with the pauses beside it, so that one natural pause is left. Then it listens to every cut. If a word beside the cut has changed, the cut moves away from it. If the word still changes, the sound stays in. The plan and the result list every sound in `fillers`, with its time and the words around it. One that stays in has no `cut`. Drop `--dry-run` to render.

Add `--max-pause 0.5` to shorten the other pauses as well, or `--trim-silence` to cut them by sound level. To drop other parts in the same edit, add their seconds to the list: `--remove '["fillers",[4,6.5]]'`. A saved edit keeps its titles, music and captions.

This works for English so far. “Like” and “you know” stay, because they often belong to the sentence. Remove those by word number, as above. Each cut is a jump in the picture, so lay B-roll over the ones that show. framx can miss one now and then, so listen to the result. On an M5 Mac it took 20 seconds to find 48 of these sounds in a 7-minute talk. It keeps the list, so the next edit of that recording starts at once.

## Mute a word or a moment

> 解说员说了几次“big shot”，把这几个字消音。前后的话别吃掉，画面不动。

```sh
framx edit-video clean.mp4 --video match.mp4 --mute-parts '["big shot",[12.3,12.8]]'
```

framx silences the words each time they are said, and seconds 12.3 to 12.8 of the movie you give it. For a single occurrence give its seconds. In MCP the same list goes in `mute`. The picture and the timing stay, and music plays on. A finished edit stays editable: later cuts and moves take the muted parts along, and `replace` with a shorter list under `/video/0/mute_at` brings a word back. Captions keep the muted words, so correct their text if it should go too.

## Blur faces or part of the screen

> 把视频里的人脸都模糊掉，后面我还要再剪。

```sh
framx edit-video clean.mp4 --video street.mp4 --hide-faces
```

framx finds the faces with Apple Vision on this Mac, follows each one and blurs it. In MCP use `hide="faces"`. The blur belongs to the edit. It stays on the faces when you cut, zoom or resize later, and it covers shots you add. `--no-hide-faces` or `hide=[]` shows them again.

The reply names the shots where framx found no face. After the export it looks through the movie again, twice a second in a short one, and lists the moments where a face may still show. Tiny, blurred or turned faces can be missed, so watch the movie before you share it. The recording itself and a project you export for another editor still show every face.

To blur an address or a key on screen, say where you see it. The box is `[left, top, width, height]` in fractions of the frame, and the times are seconds of the movie you give:

```sh
framx edit-video clean.mp4 --video demo.mp4 --hide-areas '[{"box":[0.6,0.05,0.35,0.06],"start":3,"end":8}]'
```

In MCP the same list goes in `hide`, and `["faces", ...]` does both. framx finds the footage that plays there, also in a crop, a zoom or a picture on top, and keeps the blur on it in later cuts and sizes. If the crop moves there, `notes` asks you to look at the result.

The saved edit holds the area as `/video/0/hide`, in fractions of the recording's own picture and its seconds. To move or remove it, use `replace` on that path. A shot with ffmpeg filters that move its picture needs the area in this form from the start.

In Studio, **Inspector → Blur** does both for the selected clip. Drag the box over the detail on the recording's picture.

## Find an earlier edit

> 找到上次那条讲 “no meeting without a decision” 的横版，我想再加个片尾。

Use `app(action="inspect", page="library", query="no meeting without a decision")` or `framx app --inspect --query "no meeting without a decision"`. This searches saved movies without opening a browser. Search for actual words, the clip name, a source name or its purpose. No semantic search or transcription runs here.

Check `size` and `saved`, then read the matching `output` with `prepare_edit`. Multiple formats can have the same title. If you cannot identify one, show the candidates and ask. The latest match may be a delivery cut. Only use matches with `current: true` and a matching version. In the app, click the time below the matching clip. Search keeps the original cue time and opens a frame containing the text when it can. In chat, if the match includes `frame`, pass it to `prepare_edit` in a [frame note](#mark-the-exact-frame) with the returned version.

## Make a sequence

Save this as `cut.json` and substitute the real source path. Each moving shot uses `source`, `in` and `out`. A title card or still uses `duration`. For an animated opening, try a [local motion title](timelines.md#motion-titles). For new artwork, retain the [original material and creation records](../src/framx/skills/framx/references/graphics.md).

```json
{
  "size": "1280x720",
  "story": ["Rule", "Result"],
  "video": [
    {"source": "/work/talk.mp4", "in": 6.84, "out": 13.0, "story": "Rule"},
    {"source": "/work/talk.mp4", "in": 13.0, "out": 19.11, "story": "Result"}
  ],
  "overlays": [{"text": "Small teams", "start": 0, "end": 3}]
}
```

```sh
framx edit-video v1.mp4 --timeline cut.json --json
```

### Show two cameras at once

> Put the two angles side by side. Keep the second camera's sound. Now switch sides and label each view for the first two seconds.

Use equal-length source ranges. Here each view is 960 × 540. The chosen recording plays continuously, even when its picture changes sides.

```sh
framx edit-video Pair.mp4 --panels \
  '{"clips":[{"source":"Day.mp4","in":2,"out":8},{"source":"Night.mp4","in":12,"out":18}],"sound":1}' \
  --size 1920x540 --fps 30 --sidecars none
framx edit-video Swap.mp4 --video Pair.mp4 --panels '{"order":[1,0]}' --sidecars none
framx edit-video Labels.mp4 --video Swap.mp4 --add-text \
  '[{"panel":0,"position":"top-left","text":"NIGHT","end":2},{"panel":1,"position":"top-left","text":"DAY","end":2}]' \
  --sidecars none --sheet auto
```

Use `panels` in MCP with absolute paths. Choose two to four source clips and `sound`, the zero-based audio source or `null` for silence. Layout options are `columns`, `rows` and `grid` for four views. Each source fits completely inside its cell. Use a canvas matching the combined aspect ratio to avoid borders.

In subsequent calls, the panel number means the current screen position, left to right then top to bottom. A label linked with `panel` moves and scales with that view. If you omit both colors in `add_text`, panel labels use white on a translucent dark background. Set `"background":"none"` to remove it. Omit it for a canvas title. To stack the two views, use `--video Labels.mp4 --panels '{"layout":"rows"}' --size 960x1080`. Add `--captions` to caption the view you hear. Compare `same_audio_packets` and inspect both label positions. Use `order` outside `panels` to reorder shots that play in sequence.

### Remove the black frame

Use `--region active` on a single source or set `region="active"` in `edit_video`. It samples the chosen footage and measures the picture inside matching black borders. Without an explicit size, the new picture takes the dimensions of the detected area. Set a specific size for delivery.

A small, stable mark in a corner of the black frame can be a credit. The automatic crop keeps that patch of the **original video** as a muted overlay. A direct `video` edit with a manual crop matching all four borders does this too if the mark lies entirely outside the crop. A tighter close-up keeps the requested framing. The mark follows a trim. It normally appears at the upper right and can move left to avoid a corner title. Inspect both corners. To place it yourself, adjust the overlay's `box` on the saved timeline. For moving marks or changing margins, check the footage by hand.

### Write a translation or instructions

> 给教程加一句“按下 M，点一下画面上的标志。”，从 3.54 秒显示到 6.548 秒。保留原声。

Add `"subtitles": [{"start": 3.54, "end": 6.548, "text": "按下 M，点一下画面上的标志。"}]` to the timeline. The times belong to the finished video. Use `\n` inside a cue to keep a deliberate line break in the picture and the SRT. Blank lines are removed. When a Chinese or Japanese line is too wide, framx can add a display break near punctuation. These extra breaks leave the SRT and editable text unchanged. Check the first frame and both sides of any cut, especially in screen recordings that hold a slide for a long time. In the editor, click the line on **ST**, change the wording and play just that interval with context.

In a result, `captions` counts the supplied lines and speech captions together. `speech_captions` counts speech captions alone. `captions: true` in the request asks for speech captions. Keep it off for a silent walkthrough. The SRT is separate from the word timings in `.words.json`. If you changed the SRT outside framx, keep it and render to a fresh movie name.

The default check reads each supplied line on its middle frame, or on two others if it misses the line there, and gives the time of any line it cannot read. Look at those frames. Compare the translation against the original yourself. A full check also listens for errors in simultaneous spoken captions.

### Add subtitles from files

> 把 en.srt 和 ja.srt 放进 talk.mp4，做成可以开关的字幕轨。

```sh
framx edit-video talk-subtitled.mp4 --video talk.mp4 --subtitle-tracks \
  '[{"source":"/work/en.srt","language":"en"},{"source":"/work/ja.srt","language":"ja","title":"日本語"}]'
```

Viewers pick a language in their player. The tracks start hidden, and `"default":true` turns one on. In MCP the same list goes in `subtitle_tracks`. The times in a file are those of the movie you give, also when the same call cuts it. framx copies the picture and sound, then reads each track back from the finished movie and compares it with the file.

The tracks belong to the edit. Later cuts, trims in Studio and new versions take the lines along, and a line returns with its shot. A file in a language the movie already has replaces that track, and `subtitle_tracks=[]` removes them all. Change a line with `replace_text`. `prepare_edit` shows how many lines a track has, and a rewritten timeline can name the track the same way. A recording that came with subtitle tracks keeps them, also when a new timeline joins it with others.

To draw one file on the picture instead, use `--subtitles /work/en.srt`.

## Revise one thing

For a cut, speed change, new title or resize, give the previous MP4 as `video`. Times now refer to the delivered movie. framx reopens the original media and tracks when the saved edit is available. For a title confined to one shot, use `shot` with its zero-based index or `"last"`. The title follows the cut when you reorder the shots.

```sh
framx edit-video titled.mp4 --video v1.mp4 \
  --add-text '{"text":"Dawn","position":"top-left","shot":"last"}' --sidecars none --json
```

When the words are unique, you can revise the title directly, even from another chat.

```sh
framx edit-video morning.mp4 --video titled.mp4 --replace-text Dawn 'First light' --sidecars none
```

The MCP equivalent is `replace_text=["Dawn","First light"]`. The match is literal and case sensitive. It can be part of a title line, motion label, text overlay, written subtitle or subtitle track. Check `text_change.path` and the new picture. For subtitles, request `--sidecars srt` to get the revised lines. Speech captions come from the transcript. Words baked into a picture have no editable field. Missing, stale or ambiguous matches stop before export.

The result of an edit includes `editable`. It lists video slots and the number of written text fields. With `can_recut`, [every track follows a cut or trim](#cut-a-finished-movie). With `can_order`, `--order '[1,0]'` swaps two shots with their titles, subtitles and own sound, and music under the whole movie stays in place. Give each slot exactly once. For shots tied by dissolves, J or L cuts, narration or partial music, set the new order on the full timeline. `title_edit_points` lists candidate join frames for short title changes. `copied_ranges` gives the start and exclusive end of each verified run of copied frames.

To add a logo without changing the previous layers, pass `--overlays '{"image":"/work/logo.png","box":[0.7,0.08,0.2,0.12],"fade":[0.3,0.5]}'`. The two fade values are seconds in and out. To save an editable copy at a new path, give just the old `video` and the new `output`. Keep the new file at its returned path so a later chat can find its edit.

To change a field in place on the new timeline, inspect the saved version first. Preserve the version as a string because it can exceed JavaScript’s exact integer range. If a movie or input changed, inspect the current edit again. Send a full replacement timeline for larger changes. A `timeline_page` is only part of the edit. Add its offset to indices in replacement paths.

```sh
framx prepare-edit v1.mp4 --json > saved.json
VERSION=$(python3 -c 'import json; print(json.load(open("saved.json"))["version"])')
framx edit-video v2.mp4 --base v1.mp4 --version "$VERSION" \
  --replace '{"/overlays/0/text":"One rule for meetings"}' \
  --rules '{"version":1,"preserve":[{"track":"mix"}]}' --json
```

Both `edit-video` and `diff` accept inline rules or a JSON or YAML file. `replace` takes zero-based JSON Pointer paths. It changes a value, adds a field such as `/fade_out` or `/overlays/0/color`, and takes out a title, picture, sound or subtitle given as `null`. Check the [comparison verdict](tools.md#compare-two-deliveries) separately from the media checks. Keep original source files and the local framx records on this Mac to revise later.

## Mark the exact frame

> 把我圈出的标志往上移一点，别动音轨。

In a saved movie, [attach a note](README.md#mark-a-detail) with **M** and choose **Copy for agent**. Pass the copied `marks` object to `prepare_edit`. To try the same handoff in the shell, use the saved first cut from above.

```sh
VERSION=$(python3 -c 'import json; print(json.load(open("saved.json"))["version"])')
printf '{"version":"%s","frames":[{"frame":15,"point":[0.5,0.2]},{"frame":30}]}\n' "$VERSION" > marks.json
framx prepare-edit v1.mp4 --marks marks.json --sheet details.jpg --json
```

Use 1 to 8 output frames, numbered from 0. Points are optional fractions of width and height measured from the top left. The ring leaves the center visible. Each returned frame includes active `video` and `overlays` indices. Both shots can be active in a transition. Inspect the picture to identify the right element. Preserve the supplied version and any protection rules. If the saved edit changed, ask for a fresh mark.

For “把圈里的这句改短”, look in the frame's `editable_text`. It lists current title lines, labels and supplied subtitles by their exact paths in the original request, even on a paged timeline. If the marked sentence is `{"/subtitles/1/text":"按下 M，点一下画面上的标志。"}`, send only `replace={"/subtitles/1/text":"按 M，点选画面上的标志。"}` with the movie, version and new output. These paths already include the full index. A mark can have several active layers. Inspect the frame first. Each frame lists up to 16 values of at most 512 characters. For longer text, read the timeline. For spoken captions, check the transcript or the supplied caption file.

For a transparent logo on a full-size canvas, cropping the blank space at the top and placing the remaining area at the same scale can move the whole graphic. For matching source and output dimensions, `"region":[0,0.04,1,0.96]` and `"box":[0,0,1,0.96]` lift it by 4% of the height. Check for content at the edges before cropping. If the overlay is already tightly cropped, change its box position alone. Compare the result at the marked frame. A passing mix or time-window rule alone cannot verify the position.

For a specific move, add a [`move_region` requirement](tools.md#compare-two-deliveries) to `edit_video` or `diff_video`. In a 1280 × 720 project, `{"op":"move_region","frame":324,"region":[0.07,0.30,0.26,0.32],"by":[0,-0.04]}` expects a nearby match 29 pixels higher. Select a distinctive patch from the original, then check the returned shift and both frames. Choose new examples for a different picture. If the detail repeats or is too faint, report the uncertainty.

## Ask what changed

Give a new chat the saved second movie. Ask which title changed, whether the audio moved and where to look. The first page of `prepare_edit` includes `revision` for a file made from a base movie or a delivery set. It checks that both files match before showing the earlier verdict.

- `revision.base` and `revision.version` identify the previous file. The top-level `version` identifies the current movie.
- `edits` lists each clip, title, sound and setting that was added, removed, moved or changed, with its old and new value. `edit_video` returns the same list for a plan and an export, so check there that nothing else changed. `changes` lists measured differences in the exported picture, timing and mix. Both lists show up to 12 entries. Check their totals. For a full report or a different pair, use [diff-video](tools.md#compare-two-deliveries).
- `hand_edits` lists what the user changed in the app after the movie was delivered. If you write out a new timeline for the same movie, `edit_video` lists the changes from the app that it would undo and returns `needs_review`. A `dry_run` lists them before the export. Pass that movie as `video` to keep them.
- `unsaved` lists what the user changed in the app and has not saved, and when. `edit_video` lists it too. The saved movie does not have these changes. If they belong in the edit, pass the movie as `video` with `unsaved=true` (`--unsaved`). Cuts, times and shot numbers then count in the changed cut, so preview it with `dry_run`. If the changes look old or unrelated, ask the user first. They stay in the app until the user saves or discards them.
- `first_review` includes context around the change. `coverage` describes what the measurements can miss. If `available` is false, inspect the current files again. A missing previous movie does not by itself block continuing the new edit.
- In the editor open [Compare versions](README.md#compare-saved-versions) to view paired frames. The comparison belongs to that pair of delivered files. Saving over a movie creates a different version.

## Deliver several sizes

Supply a video and a new directory. A saved framx export reopens its original tracks (`source_mode="timeline"`). A source file or a movie with a recorded external edit serves as footage (`source_mode="movie"`). Burned-in text stays in that picture. Use `--fit pad` to keep the edges, then inspect the text and audio comparison. If a saved master or its assets have changed unexpectedly, restore them before continuing.

By default `auto` adapts the framing for each size and pins the current saved version before rendering. In a square or upright frame, each shot fills the picture with a crop that follows its subject. Two people, titles, captions, slides and products on a plain background stay whole. The result names each shot that shows more than the crop. A shot with a `fit` of its own keeps it. Inspect the framing at each cut. To preserve both edges, set `fit="pad"`. `edit_video` frames a saved edit the same way when you give it another shape with `size` and the edit has no `fit` of its own.

A finished movie without a saved edit is framed shot by shot too, and so is one that you changed first, such as by adding an end card. framx finds its cuts, dissolves and fades, and gives each shot a clip without the black bars around it. A recording that mostly shows slides or a screen keeps its whole picture in one place instead. With `auto`, text in the picture stays whole, such as a title, a name plate, burned-in subtitles or a logo with words. A shot with text on both sides therefore stays small. A logo without words can be cut off, so look for one, and give that shot a `focus` or `"fit": "pad"`. The new movie keeps the sound as it was and has a timeline, so later sizes and changes start from its shots. `fit="crop"` also frames each shot on its own. It shows less of the picture and can cut text. `edit_video` frames a plain file the same way when you give it another shape with `size`, and so does Studio when the user picks a shape.

A shot that is zoomed in the wide version shows the same part of its picture in every size. That part becomes its `region`, and a screen recording keeps all of it. A crop follows the subject there. It also does so where the wide version had a `focus` in the middle, since that does not say which side to keep. A focus to one side stays.

Titles, logos, name plates and small pictures get a new place in each size. They keep their size against the short side of the frame and their distance from the edge they are near. What was drawn together stays together, such as a name on its plate. They move clear of captions, of the edge of a padded picture and of a product they stood beside. In 9:16 they also leave the parts free where phone apps draw their own text and buttons. A long corner title breaks onto two lines. A split screen, a large picture and a band from side to side keep their share of the frame. An overlay with an entry in the layout stays where you put it.

B-roll and other pictures over the whole frame are framed as shots are, with `"fit": "auto"`. A flash, a texture or a gradient covers the new frame. A graphic drawn across the picture, such as a ring around a tree, has to line up with it, so the shots under it keep their whole picture. `fit="crop"` crops both.

Over MCP use `deliver_versions` with `video`, `directory` and `sizes`.

```sh
framx deliver-versions v2.mp4 Social --size 9:16 --size 1:1 --sidecars none --json
```

For layout overrides, read the version first and pass it back explicitly. Use a fresh folder if you already exported the defaults. Choose one to six times inside the saved movie, up to 20 pictures across the whole set. In the vertical cut below, the first shot crops around a specific point and the first text overlay moves to the top. The other sizes use the default framing. Use the saved request’s zero-based indices. Adjust the values after looking at `framing.jpg`.

```sh
framx prepare-edit v2.mp4 --json > v2.json
VERSION=$(python3 -c 'import json; print(json.load(open("v2.json"))["version"])')
printf '%s\n' '{"9:16":{"video":{"0":{"focus":[0.62,0.5]}},"overlays":{"0":{"position":"top"}}}}' > layouts.json
framx deliver-versions v2.mp4 Social --version "$VERSION" \
  --size 9:16 --size 1:1 --size 4:5 --fit blur --layouts layouts.json \
  --dry-run --preview framing.jpg --at 1 --at 7 --at 11 --json
```

For the full set, reuse the same version and layout. Over MCP set `dry_run=true` with `preview_times` for a draft. Keep `preview_times` on delivery to compare those moments in the final MP4s, or omit the times for three automatic samples. With `pictures=false` and explicit times, read the JPEG at `sheet`. When delivery excludes the sheet, framx returns a unique temporary path. This also works with `--at` on the command line.

```sh
VERSION=$(python3 -c 'import json; print(json.load(open("v2.json"))["version"])')
framx deliver-versions v2.mp4 Social --version "$VERSION" \
  --size 9:16 --size 1:1 --size 4:5 --fit blur --layouts layouts.json --json
```

Choose one to six unique sizes. The presets are 1080×1920, 1080×1080, 1080×1350 and 1920×1080 (`16:9`). Custom sizes like `720x1280` take even dimensions. Use `blur` for a soft background, `pad` for bars or `crop` to fill. Camera moves and split views retain their own framing.

- A shot can set `fit`, `focus`, `background` and an input `region`. A focus point uses crop. A region selects part of the source after any existing filters.
- For a picture overlay, use `region` for the input crop and `box` for its output placement. Both take [left, top, width, height] in fractions from 0 to 1. Waveforms take a box. Text accepts `position` and `size`. To edit a moving box, revise the original path on the timeline.

framx plans the entire set before creating the new directory. It builds each size from the original edit, compares its audio with the master, and saves a separate editable movie. Check faces, graphic positions, camera endpoints and captions in each cut. `Comparison.jpg` shows three instants per size. `Delivery.json` lists the completed movies and subtitles with relative paths. A partial delivery lists pending sizes in the command result. Keep completed files and retry pending sizes in a new folder.

## Fit a file limit

Use `--max-bytes` for a hard limit on each movie. 1 MB means 1,000,000 bytes. 1 MiB means 1,048,576 bytes. Sidecars and the comparison sheet are separate. Check `media.bytes` first. If an existing file is small enough and the user wants no other changes, keep it.

To export the same layout from the original timeline, use the saved dimensions. Here the sample is 1280×720.

```sh
VERSION=$(python3 -c 'import json; print(json.load(open("v2.json"))["version"])')
framx deliver-versions v2.mp4 Share --version "$VERSION" --size 1280x720 \
  --max-bytes 1000000 --json
```

For a fresh cut, pass the same flag to `edit-video`. A dry run records the limit. The final render tests the normal output first. When needed, framx measures the audio and container overhead and runs [two-pass encoding](https://ffmpeg.org/ffmpeg.html#Video-Options) from the original picture sources. It keeps the dimensions, edit timing and audio settings. Each completed movie is measured and decoded. No oversized movie is published. If it cannot fit, allow more space or choose a shorter cut or smaller frame yourself.

For a title change, leave `flatten=false` to reopen the tracks. Check `same_audio_packets`, `same_srt` and `copied_frames` in the result when present. A missing field means that specific match has not been confirmed.

The default MP4 uses H.264 at CRF 17 for normal exports. Text revisions can keep the original video packets outside the affected interval. A byte limit takes priority over the default quality setting. A size-only revision that already fits keeps the verified original streams.

Check `media.bytes` for a single movie or `versions[].bytes` for a delivery set. `file_limit` includes the limit, normal export size and target video rate when compression was needed. Review motion, texture and small type at playback size.

Use `--sheet auto` to see the finished cut outside the delivery folder. `edit-video` and `prepare-edit` also accept `--listen auto`. Each sample gets a unique private temporary path. Supply an unused filename to keep a sample permanently.

```sh
framx deliver-versions v2.mp4 Posts --size 9:16 --size 1:1 \
  --sidecars none --sheet auto --at 1 --at 3
```

In the default check, framx reads each written subtitle from the encoded picture in each size. A line it cannot read sets that version to `needs_review` and names the frame to look at. Check the reported scope before relying on the result. A plain MP4 or an explicitly adopted external edit can also supply several sizes. It is [framed shot by shot](#deliver-several-sizes), and burned-in words stay part of its picture. A changed native source still stops the export.

## Read the result

| Result | Meaning |
| --- | --- |
| `planned` | Only the plan ran. |
| `decoded` | Streams decoded and frame count matched. Speech and visual composition still need review. |
| `ready` | Full local checks found no open issues. Inspect the film against the brief and review any accepted findings. |
| `needs_review` | Inspect findings, check errors, clipping, comparison rules or changes from the app that the new edit undoes. An output may already exist. |
| `partial` or `error` | See `error`, completed files and pending sizes. Check `preview_errors` if requesting samples. |

With `check=auto`, every export gets a media check. Supplied subtitle cues also get a reading check in the exported frames and a sound check. This cannot establish that a translation is correct. Speech edits, mixes and effects get a sound check for clipping and long silences. The result also lists what the render found, such as a word cut at an edge of an indexed recording, music that stops between bars or a person cut by a camera move. Multiple sizes default to media checks with separate mix comparisons.

A full check runs only when you ask for it with `--check full`. It transcribes the movie, compares speech captions with the sound and looks through the picture for people cut by a crop and stills held too long. It can take longer than the edit. Full checks here run locally. A host agent may still receive the tool responses and requested samples.

For short cuts at original speed, `clip_audio` can show how each continuous run of source audio matches the export. The check compares both channels on the expected clock, omitting 40 ms at each end of a run for ramps and rounding. Every run needs audible evidence. A missing result leaves timing unverified. For byte identity look for `same_audio_packets`. In a full review, if every written cue was read on screen and the entire script matches the independent transcription, the timing report uses those cues and lists the median and worst start offsets. Check other on-screen text separately.

Progress updates go to stderr in a terminal. They stay out of captured logs by default. Use `--progress` to stream them in a job. With `--json`, read the result from stdout. `edit-video` uses exit 2 for open issues, 3 for failed rules and 4 for unknown protections. `deliver-versions` uses 2 for partial delivery or review. Runtime errors exit 1. To check again without rendering, use `framx check v2.mp4 --no-cloud --strict --json`.

## Continue in another session

**Copy for agent** includes a local file path, the saved version and the current request or selection. For a custom library the copied text also includes the selected `FRAMX_CACHE` or `FRAMX_DATA` paths. Set these only for the local CLI commands that handle this request. Use the same library for the next edit. The `open` command in an export result carries these paths too.

A finished movie keeps its edit when it is renamed, copied or moved to another folder or disk. framx compares the file's length and SHA-256 with the movies it exported. The result reports `renamed`, and a note names the export it matches. A copy of an earlier version opens that version. Save revisions to a fresh path. The original record and its history stay as they are. This needs the exact bytes.

If another tool copied the picture and changed only the sound, the subtitle tracks or the container, framx still finds the edit. `prepare-edit` and `edit-video` name that movie and what is different, so you can continue there and make the outside change again. The same note appears when a new timeline plays a finished edit as footage, since its shots, titles and captions are then only part of the picture. A picture that was encoded again has no link to its edit.

If you expected a saved timeline, use `framx prepare-edit "/path/to/movie.mp4" --mode timeline --json`. A missing record can mean the other session uses a different library. Check the library and original assets before deciding to edit the finished movie as a single clip.

## Open only when it helps

Use `framx review v2.mp4` to compare frames, adjust timing by hand or correct captions. In **Shots**, select **Ask** to attach one shot to a request. Save any draft changes before using **Copy for agent**. The copy includes the local path, version and any protection rules. Only paste it into a chat you trust.
