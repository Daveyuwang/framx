# CLI and MCP

Use the CLI in a terminal or call the corresponding MCP tool from your agent. Times are in seconds. MCP file paths must be absolute.

## Edit without opening the app {#direct}

Use your recording’s own times in place of the example. When you already know the times, skip the search. Use a fresh output name.

```bash
framx prepare-edit talk.mp4 --query meetings --json
framx edit-video rule.mp4 --video talk.mp4 --cuts '[[6.84,19.11]]' \
  --max-duration 15 --captions --check full --sheet rule.jpg --json
framx prepare-edit rule.mp4 --json
```

For a follow-up, use the saved MP4 as `--video`. Times now refer to that movie. Keep the original media and local edit record. To change specific timeline fields, pass the saved file as `--base` with its `--version` string.

```bash
framx edit-video titled.mp4 --video rule.mp4 \
  --add-text '{"text":"One rule","position":"top-left","end":2}' --sidecars none
framx edit-video revised.mp4 --video titled.mp4 \
  --replace-text 'One rule' 'Meeting notes' --sidecars none --json
```

The last command changes one exact editable match. Check `text_change.path` and play the result. `--max-duration` keeps the natural pace. `decoded` verifies streams and frame count. `ready` means full checks found no open issues. Inspect `needs_review` before handing over the file. [More examples](https://github.com/Daveyuwang/framx/blob/main/docs/agent-workflow.md)

Search tries the whole phrase first, then keywords. Check `best_match`, `match_type` and the surrounding lines. Add `--listen hit.wav` to hear up to 20 seconds starting one second before the best speech match. In MCP, use `listen_from="match"`. When punctuation is missing, framx looks for pauses in long passages.

Use `--quote-range "When we arrived" "we packed up"` to keep everything from the first phrase through the last. In MCP use `quotes={"from":"When we arrived","through":"we packed up"}`. To keep the beginning, omit `from` or use `--quote-range "" "we packed up"`. On a saved edit, the search follows the clips and narration in playback order, and music plays on across the cut.

When a take repeats, use the 1-based sentence numbers from `prepare_edit`. Pass the same video, version and `selection` with the transcript ID and numbers in playback order. The CLI accepts `--selection pick.json`. Adjacent sentences preserve their pause. For a long recording, leave the query empty for sample lines and offsets. Re-read the transcript after a correction.

To remove a single take or word, read `framx prepare-edit INPUT --words --json`. Pass the original video and version with `--remove '{"transcript":"<ID>","sentences":[2],"words":[32]}'` using the numbers you found. With known times, use `--remove '[[2,4]]'`. Listen around each `at` time in `removed`. Add `--captions` if requested.

To cut every “um” and “uh”, use `--remove fillers`. framx also finds those the transcript leaves out, and listens to each cut so that the words around it stay whole. Add `--dry-run` to see the list first, and `--max-pause 0.5` to shorten long pauses as well. This works for English so far.

To silence words and keep the picture and timing, use `--mute-parts '["big shot",[12.3,12.8]]'`. It mutes the words each time they are said, and those seconds of the video.

To blur every face, use `--hide-faces`. The faces stay blurred when you cut, zoom or resize later. `--no-hide-faces` shows them again. For one clip, use [**Inspector → Blur**](../cut/#blur). Tiny, blurred or turned faces can be missed, so watch the video before you share it.

To blur an address or a key on screen, use `--hide-areas '[{"box":[0.6,0.05,0.35,0.06],"start":3,"end":8}]'`. The box gives left, top, width and height as fractions of the frame, and the times are seconds of the video. In chat, just say where it is.

For slow motion that moves in every frame, use `--speed 0.5 --smooth`. framx draws the pictures that the recording lacks. Watch fast movement in the result.

For subtitles that viewers switch on in their player, use `--subtitle-tracks '[{"source":"/work/en.srt","language":"en"},{"source":"/work/ja.srt","language":"ja"}]'`. The picture and sound stay as they are, and the lines follow later cuts. `--subtitles /work/en.srt` draws the lines on the picture instead.

Forgot the path of a previous export? Use `framx app --inspect --query "Turn it up"` or `app(action="inspect", query="Turn it up")` for clip names, saved titles and dialogue. Check the date, size and version before revising. In **Library**, click a matching time to open the edit there.

For a note from the editor, save the copied `marks` object as `marks.json`. Run `framx prepare-edit MOVIE --marks marks.json --sheet details.jpg --json`. Check the marked frames and active shots against your brief. A newer version needs fresh notes.

For a 5 MB file limit, add `--max-bytes 5000000` to `edit-video` or `deliver-versions`. Each movie keeps its frame size and duration. Read `media.bytes` or `versions[].bytes` and check detail after compression. In the editor use **Inspector → Export → Limit per video (MB)**.

## Two cameras, one soundtrack {#panels}

Select two equal-length ranges. Keep the second camera's sound and swap the pictures. The sound index starts at zero. Use `null` to make a silent video.

```bash
framx edit-video Pair.mp4 --panels \
  '{"clips":[{"source":"Day.mp4","in":2,"out":8},{"source":"Night.mp4","in":12,"out":18}],"sound":1}' \
  --size 1920x540 --fps 30 --sidecars none
framx edit-video Swap.mp4 --video Pair.mp4 --panels '{"order":[1,0]}' --sidecars none
framx edit-video Labels.mp4 --video Swap.mp4 --add-text \
  '[{"panel":0,"position":"top-left","text":"NIGHT","end":2},{"panel":1,"position":"top-left","text":"DAY","end":2}]' \
  --sidecars none --sheet auto
```

The label's `panel` is the current screen position, starting at zero. When you change the layout again, labels travel with their pictures. Panel labels default to white on a translucent dark background. Use `"background":"none"` to remove it. Check the contact sheet and `same_audio_packets` on each revision. Use `panels` with absolute paths over MCP.

## Find a passage {#find}

Replace `talk.mp4` with a recording. Give the indexer important names to help with spelling. Adjust the transcript range to match a search result.

```bash
framx index talk.mp4 --names "Ada Lovelace"
framx search talk.mp4 "music"
framx transcript talk.mp4 --start 60 --end 85 --words
```

## Make a cut {#render}

Use source times from your transcript. Each pair contains a start and end. The following times are examples. `plan` suggests cuts in pauses, so copy the adjusted times into `render`.

```bash
framx plan talk.mp4 '[[62.5, 80], [140.2, 151]]' --target 30
framx render talk.mp4 '[[62.31, 80.12], [140.05, 151.4]]' clip.mp4 --size 1080x1920 --focus follow
framx check clip.mp4
framx review clip.mp4
```

For several files, graphics or a soundtrack, use a [JSON timeline](../timeline/).

## Review a film against a goal {#self-review}

Pass the initial request as `--brief`. No additional instruction is needed.

```bash
framx self-review clip.mp4 --agent codex --out option.mp4 \
  --brief "A quiet winter opener called Snowfall." --json
```

Choose `codex` or `claude`. [Review with the original brief](../review/#self-review) sends the brief and sample frames at most once. For a new direction, replace `--brief` with `--goal`. This can send edit details and frames in up to two calls. Use one option and at most 800 characters.

Use a fresh filename. Only `proposed` creates an editable copy. If there’s no `candidate`, keep the original.

Start `framx mcp --self-review` to expose `self_review`. Pass absolute paths for `video` and `output`. With permission to share frames, use `original_brief: true` with the initial request in `goal` and the selected `agent`. Omit the flag for a new direction.

## Match a command to a tool {#tools}

To let an agent [search for shot ideas](../create/#prompts), start the server with `framx mcp --video-prompts`. This adds the read-only `video_prompts` tool. In clients that support MCP prompts, you can also open the `video_prompts` prompt yourself without enabling the tool.

Prefix the first column with `framx`. Append `--help` to see options for a command.

| CLI | MCP | Purpose |
| --- | --- | --- |
| `prepare-edit` | `prepare_edit` | Read passages, shots or a saved edit with its version. |
| `edit-video` | `edit_video` | Render, check and save a new cut or a revision. |
| `deliver-versions` | `deliver_versions` | Rebuild multiple sizes and compare the sound. |
| `media` | `media` | Inspect a file or list a folder’s media. |
| `index` | `index_video` | Index speech and shots. |
| `transcript` | `transcript` | Read timed sentences or words. |
| `search` | `search` | Find speech and on-screen text. |
| `shots` | `shots` | View a contact sheet. |
| `frames` | `frames` | Save frames at specific times. |
| `music` | `music` | Find beats and sections. |
| `snap` | `snap` | Align cuts to beats or pauses. |
| `plan` | `plan_cuts` | Adjust a cut list to fit a duration. |
| `fix-words` | `fix_words` | Correct the transcript. |
| `video-prompts` | `video_prompts` | Preview shot ideas. The MCP tool is optional. |
| `creative-tools` | `creative_tools` | Find tools for a shot. |
| `generate` | `generate` | Generate an image or a shot. |
| `narrate` | `narrate` | Record a voice-over with a Mac voice. |
| `render` | `render` | Render a cut list. |
| `timeline` | `render` | Render a JSON timeline. |
| `check` | `check_video` | Check captions and sound. |
| `diff` | `diff_video` | Compare picture and sound across two edits. |
| `ask-to-accept` | `ask_to_accept` | Request approval for a flagged issue. |
| `app` | `app` | Open the app or inspect its state. |
| `self-review` | `self_review` | Compare one visual revision. The MCP tool is optional. |
| `review` | `review` | Open a clip for review. |
| `adopt` | `adopt` | Register an external edit. |
| `export` | `export` | Export an editable project. |
| `settings` | `settings` | View or change app settings. |
| `profile` | `profile` | Read saved preferences. |
| `feedback` | `feedback` | See what changed during review. |
| `learn-rules` | `learn_rules` | Infer rules from reviews. |
| `remember` | `remember` | Save a preference. |
| `forget` | `forget` | Remove a saved preference. |

## CLI only {#local}

| Command | Purpose |
| --- | --- |
| `init` | Connect framx to your agents. |
| `doctor` | Check the installation and connections. |
| `skill` | Print or install the editing skill. |
| `mcp` | Start the MCP server. |
| `inspect` | Read stream details and render status. |
| `reference` | Save a finished clip as a reference. |
| `lessons` | See recurring issues across edits. |
| `usage` | Review tool calls and time spent. |

## Automate a review {#automate}

Keep the earlier movie at a separate path. Compare the files directly, then inspect saved app state without opening a browser.

```bash
framx diff original.mp4 revised.mp4
framx app --page library --inspect
framx learn-rules --purpose "Weekly product update"
```

The corresponding MCP calls are `diff_video`, `app` with `action="inspect"` and `learn_rules`. Rule discovery previews by default. To save an inference, supply the purpose, rule and supporting review IDs with `save=true`. [How evidence counts](../memory/#learn).
