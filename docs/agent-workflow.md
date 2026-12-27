# Edit in chat

[Setup](setup.md) | [Studio](README.md) | [CLI and MCP tools](tools.md) | [Timelines](timelines.md)

Give your agent the path of a video on this Mac and say what you want. You get a movie, its subtitles if it has any, and a list of what was checked. For the next change, in this chat or a new one, name the last movie.

> Pull out the speaker’s rule about meetings and the result. Keep the original pace, stay under 15 seconds and add captions.

> 把第一版改成竖屏和方形各一份，保持声音不变，给我看关键画面的对比。

This page shows each kind of edit with its terminal command. Agents use the same names with underscores: `--max-duration 15` is `max_duration=15` in `edit_video`. A repeated option becomes a list, so `--quote` is `quotes`, `--size` is `sizes` in `deliver_versions`, and `--at` is `preview_times`. `--lut` goes inside `look`. Other differences are named where they occur.

- Times are in seconds. MCP needs absolute paths.
- Give every result a new file name. The previous movie and your footage are never changed.
- Add `--dry-run` to see the plan. With `--at 0 --at 2 --sheet preview.jpg` it also draws those frames, up to six.

## Find your edit

| You want to | Use | More |
| --- | --- | --- |
| Keep parts you know the times of | `--cuts '[[2,6]]'` or `--trim 1.5 0.5` | [Cut a recording](#cut-a-recording) |
| Keep a spoken line | `--quote "the exact words"` | [Cut a recording](#cut-a-recording) |
| Keep what lies between two phrases | `--quote-range FIRST LAST` | [Between two phrases](#keep-everything-between-two-phrases) |
| Choose one of several takes | `--selection` | [Choose a specific take](#choose-a-specific-take) |
| Drop a take or a word | `--remove` | [Cut out a take or a word](#cut-out-a-take-or-a-word) |
| Drop every um and uh | `--remove fillers` | [Cut every um and uh](#cut-every-um-and-uh) |
| Silence a word | `--mute-parts` | [Mute a word or a moment](#mute-a-word-or-a-moment) |
| Hide a face or an address | `--hide-faces`, `--hide-areas` | [Blur faces or part of the screen](#blur-faces-or-part-of-the-screen) |
| Slow down, reverse or loop | `--speed`, `--direction` | [Change the motion](#slow-a-shot-down) |
| Show two views at once | `--panels` | [Show two cameras at once](#show-two-cameras-at-once) |
| Add subtitles | `--subtitles`, `--subtitle-tracks` | [Add subtitles](#add-subtitles-from-files) |
| Combine shots, titles and music | `--timeline` | [Build a sequence](#build-a-sequence) |
| Change one title or field | `--replace-text`, `--replace` | [Revise one thing](#revise-one-thing) |
| Make other sizes | `framx deliver-versions` | [Deliver several sizes](#deliver-several-sizes) |
| Stay under a file size | `--max-bytes` | [Fit a file limit](#fit-a-file-limit) |

## Cut a recording

With known times there is nothing to transcribe.

```sh
framx edit-video trim.mp4 --video talk.mp4 --cuts '[[0,3.36]]'
```

To find a passage first, search what is said. The answer gives the times and the lines around each hit.

```sh
framx prepare-edit talk.mp4 --query meetings
framx edit-video rule.mp4 --video talk.mp4 --cuts '[[6.84,19.11]]' \
  --max-duration 15 --captions
```

- `--quote "the exact words"` finds the line for you. Repeat it for more lines, in playing order. It adds captions unless you pass `--no-captions`.
- `--max-duration` refuses a longer cut. It never speeds anything up.
- `--trim-silence` cuts quiet stretches by sound level, without a transcript. `--max-pause 0.5` shortens pauses between words. Listen to the joins, because music can hide a pause.
- `--voice-clean` evens out a voice and lowers background noise.
- An output that ends in `.wav`, `.flac`, `.m4a` or `.mp3` gives you the sound alone.
- For a video without speech, `framx prepare-edit trip.mp4 --mode shots` lists the shots.

`--trim-silence`, `--voice-clean`, `--stabilize` and `--look` are left out of the MCP tool definition. Name them when you ask an agent. In MCP the first is `remove_silence=true`.

## Keep everything between two phrases

```sh
framx edit-video section.mp4 --video talk.mp4 --quote-range "When we arrived" "we packed up"
framx edit-video short.mp4 --video section.mp4 --quote-range "" "the first night"
```

An empty phrase keeps that end of the movie. In MCP use `quotes={"from":"When we arrived","through":"we packed up"}`. Case and punctuation do not matter. If a phrase is said more than once, framx lists the places and you give a longer one. Captions are on here too.

## Choose a specific take

> Use the second time she says it, and what happened next.

Every sentence has a number. Pass the numbers in playing order, with the version and the transcript ID from the first command.

```sh
framx prepare-edit talk.mp4 --query meetings --json > passages.json
VERSION=$(python3 -c 'import json; print(json.load(open("passages.json"))["version"])')
python3 -c 'import json; print(json.dumps({"transcript": json.load(open("passages.json"))["transcript"], "sentences": [4,5,6,7,8]}))' > pick.json
framx edit-video take.mp4 --video talk.mp4 --version "$VERSION" --selection pick.json
```

Neighbouring sentences keep the pause between them. This route adds captions and an SRT unless you pass `--no-captions`. To hear a hit, add `--listen hit.wav` to the search. If you correct the transcript or replace the file, read the numbers again.

In Studio, **Quick cut → Select by text** does the same by ear.

## Cut out a take or a word

> 删掉前两句自我介绍，还有 “So we tried one rule” 开头那个 “So”。别的都留着，加字幕。

With known times, use `--remove '[[0,3.36]]'`. For a single word or sentence, ask for the numbers.

```sh
framx prepare-edit talk.mp4 --words --json > dialogue.json
VERSION=$(python3 -c 'import json; print(json.load(open("dialogue.json"))["version"])')
python3 -c 'import json; print(json.dumps({"transcript": json.load(open("dialogue.json"))["transcript"], "sentences": [1,2], "words": [32]}))' > omit.json
framx edit-video shorter.mp4 --video talk.mp4 --version "$VERSION" --remove omit.json --captions
```

The result lists what was removed and where each join plays. Listen there. Use only one of `--remove`, `--selection`, `--cuts` and `--quote` at a time.

When you revise a saved edit with `--remove`, `--cuts` or `--trim`, framx uses the original shot's word timings to remove matching words from written subtitles. The new movie, SRT and editable line use the same wording. Check translations, independent narration and any line you rewrote in Studio yourself. Those keep their wording. If the source has no word timings, the line keeps its wording too. Run `framx prepare-edit talk.mp4 --mode speech --words` on the source first to get them.

Omit `--codec copy` when a cut changes a subtitle on the picture. The existing picture still shows the old words.

## Cut every um and uh

> 把 um、uh 这些口头禅都剪掉，先告诉我剪哪几处，再导出。

```sh
framx edit-video clean.mp4 --video interview.mp4 --remove fillers --dry-run
```

framx listens to the recording again, because a transcript leaves most of these sounds out. It cuts each one with the pauses around it, then listens to the cut. If a word beside it would change, the sound stays in. The result lists every sound, including those it kept.

- Remove `--dry-run` to export. Add `--max-pause 0.5` to shorten other pauses too.
- To drop other parts in the same edit, use `--remove '["fillers",[4,6.5]]'`.
- It works for English so far. “Like” and “you know” stay, because they often belong to the sentence.
- Each cut is a jump in the picture. Lay B-roll over the ones that show.

A 7-minute talk with 48 of these sounds took 20 seconds on an M5 Mac. The next edit of that recording starts at once.

## Mute a word or a moment

> 解说员说了几次“big shot”，把这几个字消音。前后的话别吃掉，画面不动。

```sh
framx edit-video muted.mp4 --video match.mp4 --mute-parts '["big shot",[12.3,12.8]]'
```

This silences the words every time they are said, and the seconds you give. Music plays on. In MCP the list goes in `mute`. Captions still show the words, so correct the text if it should go too.

## Blur faces or part of the screen

> 把视频里的人脸都模糊掉，后面我还要再剪。

```sh
framx edit-video faces.mp4 --video street.mp4 --hide-faces
framx edit-video address.mp4 --video demo.mp4 \
  --hide-areas '[{"box":[0.6,0.05,0.35,0.06],"start":3,"end":8}]'
```

A box is left, top, width and height, as fractions of the frame. In MCP both go in `hide`, as in `hide=["faces",{"box":[0.6,0.05,0.35,0.06],"start":3,"end":8}]`.

- The blur belongs to the edit and stays in place when you cut, zoom or resize. Face blur also covers shots you add later.
- An area covers the footage you placed it on. It does not follow a moving object or reach other files, so check new shots.
- `--no-hide-faces` or `hide=[]` shows everything again.
- The result names shots without a face, and moments where one may still show. framx can miss a face that is tiny, blurred or turned away, so watch the movie before you share it.
- Your recording and an exported project still show every face.

## Slow a shot down

```sh
framx edit-video slow.mp4 --video jump.mp4 --speed 0.5 --smooth
```

`--smooth` draws the pictures that slow motion lacks, so movement does not look like steps. It uses Apple’s frame rate conversion on macOS 15.4 and later, and FFmpeg otherwise. If a generated picture has no sampled brightness levels in the range of its two neighbors, framx redraws the shot with FFmpeg. Watch fast movement, because these pictures are estimates. Footage with enough frames plays as recorded.

`--retime-to 6` sets the length instead of the speed.

## Make a silent loop

```sh
framx edit-video loop.mp4 --video original.mp4 --direction pingpong --mute --retime-to 6
```

This plays the shot forward, then backward. Use `--direction reverse` for backward alone. Watch at least two rounds. On a movie with layers, reverse the single shots in its timeline.

## Steady a clip and apply a colour grade

```sh
framx edit-video stable.mp4 --video handheld.mov --stabilize --lut film.cube
framx edit-video softer.mp4 --video stable.mp4 --look '{"contrast":0.94}'
```

The second edit keeps the correction and the LUT. `--no-stabilize` or `--look '{"lut":null}'` removes one. Steadying enlarges the picture slightly, so check what sits near the edge.

## Follow the rhythm of a film

> Look at how ref.mp4 is cut to its music, then cut my skate clips to song.mp3 in the same way.

Your agent reads the film with `prepare_edit(video="/work/ref.mp4", mode="shots")`. The answer has a line like this one.

```text
Cut to music at 112.5 BPM. All 8 cuts fall on a beat, 5 at the start of a bar of 4. Shots last 4 8 6 8 8 6 8 8 8 beats.
```

It then gives your clips the same lengths in the beats of your song. `"snap": "beats"` in the timeline puts each cut on its beat. framx stays silent about the rhythm when the cuts could match by chance, or when the film is longer than eight minutes.

## Show two cameras at once

> Put the two angles side by side. Keep the second camera's sound. Now switch sides and label each view for the first two seconds.

```sh
framx edit-video Pair.mp4 --size 1920x540 --fps 30 --panels \
  '{"clips":[{"source":"Day.mp4","in":2,"out":8},{"source":"Night.mp4","in":12,"out":18}],"sound":1}'
framx edit-video Swap.mp4 --video Pair.mp4 --panels '{"order":[1,0]}'
framx edit-video Labels.mp4 --video Swap.mp4 --add-text \
  '[{"panel":0,"position":"top-left","text":"NIGHT","end":2},{"panel":1,"position":"top-left","text":"DAY","end":2}]'
```

For a slide and a speaker, give the image a panel of its own. It lasts as long as the video. Add a name and role on two lines.

```sh
framx edit-video Talk.mp4 --size 1280x720 --panels \
  '{"clips":[{"image":"Slide.png"},{"source":"Speaker.mov","in":0,"out":8}],"sound":1}' \
  --add-text '{"panel":1,"style":"lower-third","text":"Ada Lovelace\nAnalyst","end":4}'
framx edit-video Phone.mp4 --video Talk.mp4 --size 9:16
```

- Give at least one video. Use two to four views with equal video ranges. `sound` counts the clips from 0, and `null` makes the movie silent.
- Two views sit side by side in landscape and stack in square or portrait. The slide gets the wider column. Choose `layout` of `columns` or `rows` to fix the arrangement, or `grid` for four. On an earlier pair, use `--panels '{"layout":"auto"}'` to turn on automatic layout.
- `panel` counts the views on screen from the top left. A label follows its view when you swap them.

## Remove the black frame

`--region active` finds the picture inside black borders and crops to it. A small mark in a corner of the border may be a credit, so framx keeps it as a layer. Check both corners.

## Add subtitles from files

> 把 en.srt 和 ja.srt 放进 talk.mp4，做成可以开关的字幕轨。

```sh
framx edit-video talk-subtitled.mp4 --video talk.mp4 --subtitle-tracks \
  '[{"source":"/work/en.srt","language":"en"},{"source":"/work/ja.srt","language":"ja","title":"日本語"}]'
```

Viewers choose a language in their player. The tracks start hidden, unless one has `"default":true`. Picture and sound are copied, and the lines follow later cuts. A new file in the same language replaces the old one, and `subtitle_tracks=[]` removes all of them.

To draw one file on the picture, use `--subtitles /work/en.srt`. Its times refer to the input movie. When you cut in the same command, matching words follow the shot as above. Lines you supply as JSON use the new movie's times and keep the text you give them.

### Write the lines yourself

> 给教程加一句“按下 M，点一下画面上的标志。”，从 3.54 秒显示到 6.548 秒。保留原声。

```sh
framx edit-video tutorial2.mp4 --video tutorial.mp4 --subtitles \
  '[{"start":3.54,"end":6.548,"text":"按下 M，点一下画面上的标志。"}]'
```

The times count in the finished movie. Use `\n` for a line break. framx reads each line back from the picture and names any it cannot read. It cannot tell you whether a translation is right.

## Build a sequence

For several files, titles or music, write a [timeline](timelines.md). Save this as `cut.json` with a real path.

```json
{
  "size": "1280x720",
  "video": [
    {"source": "/work/talk.mp4", "in": 6.84, "out": 13.0},
    {"source": "/work/talk.mp4", "in": 13.0, "out": 19.11}
  ],
  "overlays": [{"text": "Small teams", "start": 0, "end": 3}]
}
```

```sh
framx edit-video v1.mp4 --timeline cut.json
```

## Revise one thing

Pass the last movie as `--video`. framx opens the saved edit, so its shots, titles and sound stay separate and unchanged.

```sh
framx edit-video titled.mp4 --video v1.mp4 \
  --add-text '{"text":"Dawn","position":"top-left","shot":"last"}'
framx edit-video morning.mp4 --video titled.mp4 --replace-text Dawn 'First light'
```

- `shot` ties a title to one shot, counted from 0 or `"last"`. It moves with that shot.
- `--replace-text` changes one exact phrase in a title, a label or a written subtitle. If it finds none or several, nothing is exported. Words that are part of a picture cannot be changed.
- `--order '[1,0]'` puts the shots in a new order. Titles, subtitles and their own sound go along, and music under the whole movie stays.
- `--audio '{"source":"/work/score.wav","role":"music","under":18,"fade_out":1}'` adds a track. Add `"replace":true` to replace the whole mix.
- `--overlays '{"image":"/work/logo.png","box":[0.7,0.08,0.2,0.12],"fade":[0.3,0.5]}'` adds a picture.

### Cut a finished movie

`--cuts`, `--remove` and `--trim` also work on a movie with titles and music. Times count in that movie.

- A title card or a still gets shorter. A moving shot splits, with its zoom where it was.
- Music plays straight on. A trim at the start takes the same seconds off the song, so cuts stay on the beat. Give the new end a fade.
- Narration, effects, titles and captions lose the part that was cut.
- A dissolve stays if both shots still reach over it.

When something cannot follow, such as a caption script of your own, framx cuts the finished picture instead and says why.

### Change any field

Read the edit, then change values by path. Paths count from 0, and `null` removes an item.

```sh
framx prepare-edit v1.mp4 --json > saved.json
VERSION=$(python3 -c 'import json; print(json.load(open("saved.json"))["version"])')
framx edit-video v2.mp4 --base v1.mp4 --version "$VERSION" \
  --replace '{"/overlays/0/text":"One rule for meetings"}' \
  --rules '{"version":1,"preserve":[{"track":"mix"}]}'
```

If the sound changed, `--rules` marks the new movie `needs_review` and the command exits with 3. The movie is still written. [All rules](tools.md#compare-two-deliveries)

## Mark the exact frame

> 把我圈出的标志往上移一点，别动音轨。

In Studio, press **M**, click the detail, then choose [**Copy for agent**](README.md#mark-a-detail). Your agent passes the copied `marks` to `prepare_edit`, which returns those frames with a ring around the spot and the layers that are active there.

```sh
printf '{"version":"%s","frames":[{"frame":15,"point":[0.5,0.2]},{"frame":30}]}\n' "$VERSION" > marks.json
framx prepare-edit v1.mp4 --marks marks.json --sheet details.jpg
```

You can mark up to eight frames, counted from 0. The point is a fraction of the width and height. If the edit has changed since, mark it again.

## Ask what changed

> What did you change between v1.mp4 and v2.mp4? Is the sound the same?

`prepare_edit` on the later movie returns `revision`, with the earlier file and every clip, title, sound and setting that is different. For any two files, use [`framx diff`](tools.md#compare-two-deliveries).

If you changed the edit in Studio, your agent sees that too. `hand_edits` lists what you saved after the last delivery, and `unsaved` what you have not saved. A later edit can also show `earlier_studio_edits` from the last Studio save. Those paths belong to that older version.

This needs a movie that framx made. An agent can also cut one with FFmpeg, and that leaves no edit to open. To check, run `framx prepare-edit clip.mp4 --mode timeline`. It lists the shots and titles, or says that the movie has no saved timeline.

Use the latest MP4 with `--video` for a small change. If a full timeline with `--base` would undo a saved change, `--dry-run` shows the conflict and export stops before encoding. To change a specific field on purpose, use `--replace` with the current version. Without a base, a similar movie can trigger a review warning.

## Find an earlier edit

> 找到上次那条讲 “no meeting without a decision” 的横版，我想再加个片尾。

```sh
framx app --inspect --query "no meeting without a decision"
```

This searches saved movies by name, source, purpose, title and spoken words, without opening a browser. Compare the size and the date before you continue, since several sizes share a title.

## Deliver several sizes

```sh
framx deliver-versions v2.mp4 Social --size 9:16 --size 1:1
```

framx builds each size from the original footage, compares its sound with your movie, and writes the movies, `Comparison.jpg` and `Delivery.json` to the new folder.

- **Shots** fill the frame and follow their subject. People, titles, slides and products stay whole, with more of the picture where a crop would cut them.
- **Titles, logos and name plates** keep a readable size and move clear of captions, and in 9:16 of the parts where phone apps draw buttons.
- **A movie that framx did not make** is framed shot by shot, without its black bars. Text in the picture stays whole. A logo without words can be cut, so check it.
- **Sizes** are `9:16`, `1:1`, `4:5`, `16:9` or your own, such as `720x1280`. Use up to six.
- `--fit pad` adds bars, `blur` a soft background and `crop` always fills.

Read the sheet by column. Each column shows the same instant in every size. Timed findings come first. Name plates, titles and longer written lines help you spot overlaps even when a check passes. Use `--check full` to add local speech and framing checks. To choose your own times, repeat `--at` on the final export.

In JSON, `review_points` gives the time in seconds, zero-based output frame and reason for each column. Each point’s `targets` follows the order of `versions`. `finding_points` links timed reports to their row and finding, both counted from zero. Read each version’s `check.findings` for the complete list, including reports without times. Use the affected movie’s own `version` and `frame` with [frame notes](#mark-the-exact-frame) before revising just that movie.

To reopen the latest comparison in Studio, run `framx app --page clip/ID/export` with the saved master’s library ID. Add `--inspect --json` to read the review times, sizes and check scopes without opening the browser.

Look at the framing before you export, and change it where needed. Here the first shot follows a point of your choice in 9:16, and the first title moves to the top.

```sh
VERSION=$(framx prepare-edit v2.mp4 --json | python3 -c 'import json,sys; print(json.load(sys.stdin)["version"])')
framx deliver-versions v2.mp4 Social-2 --version "$VERSION" --size 9:16 --size 1:1 \
  --layouts '{"9:16":{"video":{"0":{"focus":[0.62,0.5]}},"overlays":{"0":{"position":"top"}}}}' \
  --dry-run --preview framing.jpg --at 1 --at 7
```

Drop the last line to deliver. If a size fails, the finished ones stay, and the result names what is missing.

### Correct one phrase in several versions

Suppose you moved a title by hand in `Phone.mp4`. Change the date in both saved versions while keeping each crop, title position and mix.

```sh
framx deliver-versions Wide.mp4 Updated --size 1280x720 --size 720x1280 \
  --sync-text '{"old":"May 14","new":"May 18","versions":{"720x1280":"Phone.mp4"}}'
```

Use the saved pixel sizes. Put every separately edited version under `versions`. The other sizes come from the master. Save drafts first. The frame count and rate must match. framx checks the wording in every version before creating the folder. If a phrase is missing, repeated or on a different track, correct that version separately. Check the new line lengths on `Comparison.jpg`.

## Fit a file limit

```sh
framx edit-video small.mp4 --video v2.mp4 --max-bytes 5000000
```

`--max-bytes` works for `deliver-versions` too. 1 MB is 1,000,000 bytes. framx keeps the size, the length and the sound, and encodes again from the original pictures only when it must. It never delivers a movie that is too large. Check small type and fast motion afterwards.

## Sound level and codec

- A plain cut of one recording keeps its level. A new timeline is set to −14 LUFS. Use `--loudness -16` for another target, or `--loudness false` to keep the level.
- framx lowers peaks that would distort, and the result says by how much.
- `--codec copy` keeps the original H.264 picture for a change of sound or a trim to one range. `--codec hevc` writes HEVC. The default H.264 plays almost everywhere.
- `--sidecars none` writes the movie alone, `srt` adds the subtitles, and `all` also adds word times.

## Read the result

| Result | Meaning |
| --- | --- |
| `planned` | Nothing was exported. |
| `decoded` | The file plays and has every frame. Watch it before you share it. |
| `ready` | The full check found nothing open. |
| `needs_review` | Something needs a look. The movie may already exist. |
| `partial` or `error` | Read `error`. Finished files stay. |

The checks depend on the edit.

- **Every export** is decoded, and its frames are counted.
- **Edits with speech, music, effects or layers** are also checked for distortion, long silences and words cut off at an edge.
- **Subtitles you supply** are read back from the picture, in every size.
- **`--check full`** transcribes the movie, compares it with the captions and looks for people cut off by a crop. It can take longer than the edit.

A plain cut by time gets the first check only, so listen to its ends. No check can tell whether a name is right or a joke lands.

`--json` prints the full result. `edit-video` exits with 2 for open findings, 3 for a failed rule and 4 when a rule could not be decided.

## Continue in another session

framx keeps the edit on this Mac and recognises the movie by its content. You can rename, copy or move the file. If another program changed only its sound or container, framx still finds the edit and says what is different. Once the picture is encoded again, the link is lost.

Keep the original footage. If framx does not find the edit you expect, check that both chats use the same library, set by `FRAMX_DATA` and `FRAMX_CACHE`.

For a new library, [back up the saved project](tools.md#back-up-and-restore-a-project) on the original Mac. Call `backup` with `movie` and a new `directory`. Move that folder and call `restore` with `backup` and another new `directory`. Preview each with `dry_run=true`. Continue with `prepare_edit` on the returned `movie` to get its new version. Both tools are available by name.
