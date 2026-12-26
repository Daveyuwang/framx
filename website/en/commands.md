# CLI and MCP

Use framx from a terminal, or look up the tool that your agent calls. All times are in seconds.

## Edit from the terminal {#direct}

Give every result a new file name. Here framx finds a passage, cuts it with captions, adds a title and then changes the title.

```bash
framx prepare-edit talk.mp4 --query meetings
framx edit-video rule.mp4 --video talk.mp4 --captions \
  --cuts '[[6.84,19.11]]'
framx edit-video titled.mp4 --video rule.mp4 \
  --add-text '{"text":"One rule","position":"top-left","end":2}'
framx edit-video final.mp4 --video titled.mp4 \
  --replace-text 'One rule' 'Meeting notes'
```

When `--video` is a movie that framx made, it opens the saved edit. Times then count in that movie, and whatever you do not mention stays. Keep the original footage where it is.

## Options you will use most {#options}

Add these to `framx edit-video OUTPUT --video INPUT`.

| To | Add |
| --- | --- |
| Keep everything between two phrases | `--quote-range "When we arrived" "we packed up"` |
| Cut out seconds | `--remove '[[2,4]]'` |
| Cut every um and uh | `--remove fillers` |
| Shorten long pauses | `--max-pause 0.5` |
| Mute words or a moment | `--mute-parts '["big shot",[12.3,12.8]]'` |
| Blur every face | `--hide-faces` |
| Blur an area for a while | `--hide-areas '[{"box":[0.6,0.05,0.35,0.06],"start":3,"end":8}]'` |
| Slow down smoothly | `--speed 0.5 --smooth` |
| Put music under the voice | `--audio '{"source":"/work/song.wav","role":"music","under":18}'` |
| Mark each spoken word | `--captions --caption-style '{"preset":"karaoke-highlight","size":1.3}'` |
| Add subtitles viewers can switch on | `--subtitle-tracks '[{"source":"/work/en.srt","language":"en"}]'` |
| Draw subtitles on the picture | `--subtitles /work/en.srt` |
| Change the shape | `--size 9:16` |
| Set a limit | `--max-duration 15` or `--max-bytes 5000000` |
| Look before you export | `--dry-run --at 0 --at 2 --sheet preview.jpg` |

A `box` is left, top, width and height as fractions of the picture. In MCP the names use underscores, such as `mute` for `--mute-parts` and `hide` for the two blur options. [Every kind of edit, with its MCP form](https://github.com/Daveyuwang/framx/blob/main/docs/agent-workflow.md)

## Read the result {#result}

| Status | Meaning |
| --- | --- |
| `planned` | Nothing was exported. |
| `decoded` | The file plays and has every frame. Watch and listen before you share it. |
| `ready` | The full check, `--check full`, found nothing open. |
| `needs_review` | Something needs a look. The movie may already exist. |

## Choose a take or a word {#find}

When a line is said twice, choose it by number.

```bash
framx prepare-edit talk.mp4 --words --json
framx edit-video shorter.mp4 --video talk.mp4 --version VERSION \
  --remove '{"transcript":"ID","sentences":[2],"words":[32]}'
```

The first command lists numbered sentences and words, with the version and the transcript ID that the second one needs. `--selection` takes sentence numbers and keeps those sentences instead.

Name people before you index a recording, so their names are spelled right.

```bash
framx index talk.mp4 --names "Ada Lovelace"
```

## Put two views side by side {#panels}

```bash
framx edit-video Pair.mp4 --size 1920x540 --panels \
  '{"clips":[{"source":"Day.mp4","in":2,"out":8},
    {"source":"Night.mp4","in":12,"out":18}],"sound":1}'
framx edit-video Swap.mp4 --video Pair.mp4 --panels '{"order":[1,0]}'
```

Choose ranges of equal length. `sound` is the clip you hear, counted from 0, or `null` for silence. After a swap, the sound stays the same and labels follow their picture.

## Compare and protect {#automate}

```bash
framx diff original.mp4 revised.mp4
framx diff original.mp4 revised.mp4 \
  --rules '{"version":1,"preserve":[{"track":"mix"}]}'
```

The first command lists what changed in picture and sound. The second fails if the sound changed. `edit-video` takes the same `--rules` with `--base` and `--version`. [All rules](https://github.com/Daveyuwang/framx/blob/main/docs/tools.md#compare-two-deliveries)

## Ask for a second look {#self-review}

```bash
framx self-review clip.mp4 --agent codex --out option.mp4 \
  --brief "A quiet winter opener called Snowfall."
```

This sends your brief and some frames to the agent you name, and uses its allowance. Only the result `proposed` writes a new movie. With `--goal` instead of `--brief` you ask for a specific change.

## Find a tool {#tools}

Put `framx` before a command, and `--help` after it to see its options. An agent sees the most common tools first and can call the others by name. `framx tools` lists them all.

| CLI | MCP | Purpose |
| --- | --- | --- |
| `prepare-edit` | `prepare_edit` | Read passages, shots or a saved edit. |
| `edit-video` | `edit_video` | Make a cut or revise one. |
| `deliver-versions` | `deliver_versions` | Make several sizes of one edit. |
| `diff` | `diff_video` | Compare the picture and sound of two movies. |
| `check` | `check_video` | Check captions, picture and sound. |
| `frames` | `frames` | Save frames at chosen times. |
| `review` | `review` | Open a movie for review. |
| `app` | `app` | Open the app, or search the library. |
| `media` | `media` | Describe a file or list a folder. |
| `index` | `index_video` | Transcribe a video and find its shots. |
| `transcript` | `transcript` | Read sentences or words with their times. |
| `search` | `search` | Find speech, shots and text on screen. |
| `shots` | `shots` | Make a contact sheet. |
| `music` | `music` | Find beats, bars and sections. |
| `snap` | `snap` | Move times to a beat or a pause. |
| `plan` | `plan_cuts` | Move cuts into pauses and fit a length. |
| `fix-words` | `fix_words` | Correct the transcript. |
| `render` | `render` | Render a list of cuts. |
| `timeline` | `render` | Render a JSON timeline. |
| `narrate` | `narrate` | Record a voice-over. |
| `generate` | `generate` | Generate a picture or a shot. |
| `creative-tools` | `creative_tools` | Find tools for a shot. |
| `video-prompts` | `video_prompts` | Look up shot ideas. The MCP tool needs `framx mcp --video-prompts`. |
| `self-review` | `self_review` | Try one visual change. The MCP tool needs `framx mcp --self-review`. |
| `export` | `export` | Write a project for another editor. |
| `backup` | `backup` | Copy a saved framx project and its originals to a new folder. |
| `restore` | `restore` | Restore a backup as an editable copy in this library. |
| `adopt` | `adopt` | Keep a change made in another program. |
| `ask-to-accept` | `ask_to_accept` | Ask the user to accept a finding. |
| `settings` | `settings` | Read or change app settings. |
| `profile` | `profile` | Read saved preferences. |
| `feedback` | `feedback` | See what changed during review. |
| `learn-rules` | `learn_rules` | Find rules in past reviews. |
| `remember` | `remember` | Save a preference. |
| `forget` | `forget` | Remove a preference. |

## Only in the terminal {#local}

| Command | Purpose |
| --- | --- |
| `init` | Connect framx to your agents. |
| `doctor` | Check the installation. |
| `sample` | Copy the practice video. |
| `skill` | Print or install the editing instructions. |
| `tools` | List every MCP tool. |
| `call` | Call an MCP tool from the terminal. |
| `mcp` | Start the MCP server. |
| `inspect` | Show a movie’s streams and edit record. |
| `reference` | Save a finished clip as an example. |
| `lessons` | See problems that keep coming back. |
| `usage` | See how long tool calls took. |
