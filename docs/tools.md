# CLI and MCP tools

[Edit in chat](agent-workflow.md) | [Edit in Studio](README.md) | [Setup](setup.md) | [Timelines](timelines.md)

This page is for looking things up. [Edit in chat](agent-workflow.md) shows complete edits with their commands.

- Commands use hyphens, MCP tools underscores. `framx edit-video` is `edit_video`. Four commands are shorter: `index`, `check`, `diff` and `plan`.
- Times are in seconds. MCP needs absolute paths.
- `framx COMMAND --help` lists every option.

## Choose a tool

A chat first sees `prepare_edit`, `edit_video`, `deliver_versions`, `diff_video`, `check_video`, `frames`, `review` and `app`. A configured generator adds `generate`. All other tools work when they are called by name.

If your client only calls tools it can see, use the terminal. It takes the same arguments.

```bash
framx tools
framx tools render
framx call prepare_edit --video "$PWD/talk.mp4" --mode shots --no-pictures
```

`FRAMX_MCP_FULL=1` lists every tool in the chat. `FRAMX_DISABLED_TOOLS=a,b` removes tools completely.

### Read the material

| MCP tool | Returns |
| --- | --- |
| `prepare_edit` | Passages, shots or a saved edit, with the version and the numbers that `edit_video` takes. `marks` returns [pinned frames](agent-workflow.md#mark-the-exact-frame). |
| `media` | Type, length, size and frame rate of a file, or the media in a folder. |
| `index_video` | Word times, cut points and labelled shots, kept for later. `framx index --no-speech` skips the words. |
| `transcript` | Sentences or words with their times. `(?)` marks an uncertain word. |
| `search` | Passages, shots and text on screen that match, in a video or a folder. [Ranges worth cutting](#find-the-part-worth-cutting) |
| `shots` | Contact sheets, with notes on shake, sharpness and exposure. |
| `frames` | Pictures at chosen times. `region` enlarges one part, and `grid` adds coordinates for `box` and `focus`. |
| `music` | Tempo, beats, bars, sections and the ending. |

### Make and check an edit

| MCP tool | Use |
| --- | --- |
| `edit_video` | Make a movie from times, words, a timeline or a saved edit. |
| `deliver_versions` | Make [several sizes](agent-workflow.md#deliver-several-sizes) of one edit. Inspect matching frames at `review_points`. Use `sync_text` to change wording across saved layouts. |
| `diff_video` | [Compare two movies](#compare-two-deliveries), with rules if you like. |
| `check_video` | Check captions, cut edges, framing and sound of a finished movie. |
| `plan_cuts` | Move cuts clear of words and fit a length. In the terminal: `framx plan`. |
| `snap` | Move times to a beat, a bar, a shot change or a pause. |
| `fix_words` | Correct the transcript that captions and search use. |
| `render` | Render a list of cuts or a timeline. In the terminal: `framx render` and `framx timeline`. |
| `narrate` | Record a voice-over with [a Mac voice or a service](setup.md#narration). |
| `generate` | Make a picture or a shot with [a generation service](setup.md#image-and-video-generation). |
| `creative_tools` | Find [programs and references](#create-material-from-a-description) for a shot. |
| `adopt` | Keep a change made in another program, such as a colour grade. The size must stay, and the length within 0.15 s. The next render starts from the timeline again. |
| `ask_to_accept` | Ask the user to [accept a finding](README.md#leave-a-problem-as-it-is), with a reason. |
| `export` | Write [a project for another editor](README.md#export-to-another-editor). |
| `backup`, `restore` | [Move an editable project](#back-up-and-restore-a-project) between framx libraries. |

### Review and remember

| MCP tool | Use |
| --- | --- |
| `app`, `review` | Open the app or one movie. |
| `settings` | Read or change [app settings](#app-settings-and-navigation). |
| `feedback` | See what the user changed in one movie or in recent ones. |
| `learn_rules` | Find rules in past reviews for one purpose. |
| `profile` | Read the saved settings, rules, spellings and examples for a purpose. |
| `remember`, `forget` | Save or remove a preference. |

```bash
framx learn-rules --purpose "LinkedIn reel"
framx learn-rules --purpose "LinkedIn reel" --rule "Keep the audience reaction after a joke." --reviews e3 e7 --save
framx reference clip.mp4 --purpose "LinkedIn reel" --note "Keep the worked example"
framx lessons
```

`learn-rules` only shows what it found until you add `--save`. A rule from one source stays tentative, and a second source activates it. Replace `e3` and `e7` with review IDs from the first command. `lessons` lists problems that keep coming back.

## Back up and restore a project

Start on the Mac with the saved edit. Save or discard pending Studio changes first. Give each command a **new** folder in an existing directory. Use `--dry-run` to check the file list, sizes and conflicts before copying. Add `--json` for the paths and manifest digest.

```bash
framx backup Wide.mp4 "Field trip" --also Phone.mp4 --dry-run
framx backup Wide.mp4 "Field trip" --also Phone.mp4
```

Copy the whole **Field trip** folder, including `framx.json`, to the other Mac. There, run the following commands in its parent folder.

```bash
framx restore "Field trip" "Field trip restored" --dry-run
framx restore "Field trip" "Field trip restored"
framx prepare-edit "Field trip restored/Wide.mp4" --mode timeline
```

The selected movies keep their bytes and names. Repeat `--also` to add more versions. Shared sources travel once. The backup includes the saved timelines, earlier saves and the exact earlier movies used in comparisons. Keep those movies available when backing up. Other cuts in your library, preferences, review logs, models and unrelated footage stay behind. Keep separate copies of delivery files such as exported SRT and `.words.json` files.

**Before sharing**, check the list. A source file travels in full, even for a one-second cut. A recording's transcript and corrections can include words outside the cut. They travel even when you leave out the originals. Restore only backups you trust. SHA-256 checks detect changed files and metadata, but cannot identify the sender.

### Keep the originals on another drive

```bash
framx backup Wide.mp4 "Travel light" --no-media
framx restore "Travel light" "New edit" --media "/Volumes/Work/Footage" --dry-run
framx restore "Travel light" "New edit" --media "/Volumes/Work/Footage"
```

framx searches the folder and its subfolders for exactly one byte-for-byte match per original. Renames are fine. For duplicates, choose a narrower folder. These files stay in place, so keep the drive connected. A full restore instead copies the originals into the new project. You can put the backup away after either kind of restore.

Use saved MP4, MOV or M4V edits with ordinary video, audio, images, `.cube` tables and `.ass` scripts. For an older edit missing fingerprints, run `framx relink MOVIE --remember` while the originals are available. Linked shot projects, numbered image sequences, alternative takes, custom filters and edits adopted from another program need a new cut using ordinary files first.

## Reconnect moved originals

If you moved or renamed source files, give the terminal the exported movie and the folder where the originals now live. Run this on the Mac with the saved edit.

```bash
framx relink "Talk cut.mp4" "/Volumes/Work/Recordings" --dry-run
framx relink "Talk cut.mp4" "/Volumes/Work/Recordings"
```

The first command previews the matches. The second updates the local edit, its matching versions, drafts and transcripts. Reopen the movie in Studio or continue it in chat. The movie and source files stay untouched. Add `--json` to either command for a machine-readable result.

framx searches subfolders and checks the bytes of each missing video, audio file, still image, background, overlay, `.cube` table and `.ass` script. File names and dates can change. If any original is missing, has changed in place or matches several copies, the edit stays as it was. Pick a narrower folder for duplicates. Restore numbered frame sequences and linked shot projects at their original paths.

Full exports now save source fingerprints automatically. For an older edit, confirm the originals are still in place and run `framx relink "Talk cut.mp4" --remember` **before** moving them. If you already moved them, put them back first.

## Cut in single steps

`edit-video` does all of this in one call. The steps help when you want to look in between.

```bash
framx index talk.mp4 --names "Ada Lovelace" "Analytical Engine"
framx search talk.mp4 "the engine could compose music"
framx plan talk.mp4 '[[62.5, 80], [140.2, 151]]' --target 30
framx render talk.mp4 '[[62.31, 80.12], [140.05, 151.4]]' clip.mp4 \
  --size 1080x1920 --focus follow --purpose "LinkedIn reel"
framx check clip.mp4
```

`plan` moves rough times into pauses and prints the times for `render`.

## Find the part worth cutting

Ordinary search lists what matches. With `--ranges`, it suggests up to three in and out points instead, best first, with a contact sheet.

```bash
framx index trip.mp4
framx search trip.mp4 "the raft drops into the rapid" --ranges 3 --out sheets
framx search footage/ "a quiet harbour" --ranges 2 --hold --json
```

- A spoken match gives the sentence. Any other match gives the action from start to rest, 2 to 10 seconds long.
- `--hold` takes the steadiest 3 to 6 seconds, for a picture under narration or a title.
- Each suggestion names its best moment, the camera, the footage left on both sides, and a clip to paste into a timeline.
- With the [`visual` extra](setup.md#search-by-what-a-shot-shows), a query can describe the picture. Weak matches are marked.

Look at the suggested moment before you cut. The times are good to about 0.1 seconds. `framx skill --ref moments` explains how to choose.

## Create material from a description

```bash
framx creative-tools "a photorealistic Paris street"
framx doctor --creative
```

The first command lists programs on this Mac and references that suit the shot. The second lists everything it knows about. Neither starts a program or downloads anything. `FRAMX_BLENDER` and `FRAMX_HYTHON` name a program in an unusual place. Check the licence of outside material before you use it.

## Video Prompts

```bash
framx video-prompts "A rainy city street after dark"
framx video-prompts "A rainy city street after dark" --pick cyberpunk-city --length 8 --timing --prompt
```

| You want | Add |
| --- | --- |
| Two short ideas with IDs | Nothing |
| One idea with its source and a check | `--pick ID` |
| Every match with its source | `--details` |
| A draft that starts with your own words | `--prompt` |
| Three-part timing | `--timing`, `--length`, `--shape` |

The search runs on this Mac. The library holds 3 studies of our own, 22 [short film templates](https://github.com/jnMetaCode/ai-shortfilm-prompts) and 52 [advertising examples](https://github.com/LichAmnesia/awesome-ad-video-prompts), rewritten as decisions about a shot. [Credits](../src/framx/prompts/NOTICE.txt)

Agents get the tool only when you start the server with `framx mcp --video-prompts`. In a client that supports MCP prompts, you can also use the `video_prompts` prompt yourself.

## Self-review

```bash
framx self-review clip.mp4 --agent codex --out option.mp4 \
  --brief "A quiet winter opener called Snowfall."
framx self-review clip.mp4 --agent codex --out option.mp4 \
  --goal "Save the brand name for the final second."
```

An agent looks at frames of a finished framx movie and may try one change to its framing, timing or title. It cannot add footage, rewrite words or touch the sound. The calls use your allowance.

| | `--brief` | `--goal` |
| --- | --- | --- |
| You give | The original request | One change you want |
| Suits | Up to 20 seconds, six shots and one text layer | Any framx movie |
| Sends | Up to 5 moments, in one call | Up to 12 frames, then up to 6 pairs |
| Waits | 30 seconds | 90 seconds |

| Result | Meaning |
| --- | --- |
| `proposed` | A new movie was written. Compare both, then run `framx check`. |
| `kept` | No change is needed, or nothing could be changed. |
| `declined` | The change was not clearly better. |
| `blocked` | A local check ruled it out. Read `message`. |

framx checks that the picture outside the change looks the same and that the sound is untouched. Subtle differences can pass, so watch the whole movie. In MCP, `framx mcp --self-review` adds the tool. Set `original_brief: true` to pass the original request as `goal`.

Two experiments are off by default: [more alternatives](../eval/results/0.9.3/README.md) with `FRAMX_REVIEW_ALTERNATIVES=1`, and [camera moves](../eval/results/0.9.3/camera/README.md) with `FRAMX_REVIEW_ALTERNATIVES=camera`.

## Compare two deliveries

```bash
framx diff original.mp4 revised.mp4
framx diff original.mp4 revised.mp4 --rules request.yaml --json
framx diff original.mp4 revised.mp4 --ab review.mp4
```

This works for any two local movies. It compares the decoded picture and sound, and lists what changed and when. `--ab` writes a short movie with up to three excerpts, each before and after. It leaves out other changes, and is not written when a rule fails or the length changed.

For two framx movies, it uses their timelines to say which shots stayed, moved or went. For other files, it recognises a cut at the start or the end. Watch both in full after cuts in the middle.

### Rules

Say what has to stay and what may change. This request allows a new title between seconds 8 and 12, keeps the sound and limits the length.

```yaml
version: 1
preserve:
  - {id: sound, track: mix}
require:
  - {id: short, op: duration_under, seconds: 60}
  - {id: title, op: change_within, track: picture, window_s: [8, 12]}
```

| Rule | It passes when |
| --- | --- |
| `preserve`, `track: mix` | The sound is the same. |
| `preserve`, `track: picture` | The picture is the same. |
| with `scope: retained` | Whatever both movies still have is the same, after a cut too. |
| `op: change_within` | `track` changes, and only inside `window_s`. |
| `op: duration_under` | The movie is shorter than `seconds`. |
| `op: trim_head` | `seconds` were cut from the start, to within one frame. |
| `op: move_region` | The patch in `region` moved by `by` at `frame`. |

`move_region` finds a logo or another distinct detail in one frame and measures how far it moved. Give fractions of the frame, positive to the right and down. `tolerance_px` is 1 unless you set 0 to 8.

```json
{"version":1,"require":[{"op":"move_region","frame":324,"region":[0.07,0.30,0.26,0.32],"by":[0,-0.04]}]}
```

A rule that framx cannot decide returns `unknown`, for instance when the detail repeats or fades into the background, or when the length changed under a time window. The exit code is 0 when all rules pass, 3 when one fails, 4 when one is undecided, 2 for a wrong rule and 1 for an error.

### What it can miss

- Small changes in the picture and very short, quiet changes in the sound.
- Whether new words are right, or a new title looks good.
- Music and narration as separate tracks. The comparison hears the final mix.

[How the measurements work](renderer-notes.md#comparing-two-deliveries)

## App settings and navigation

Agents change settings only when you ask. A run inside the app cannot change them.

```sh
framx settings --language zh
framx settings --agent claude --choices
framx settings --agent claude --model claude-opus-5-5 --effort xhigh
framx app --page settings/agents/claude
framx app --inspect --query "Turn it up"
```

`settings` also takes `appearance` (`system`, `light`, `dark`), `access` (`own`, `full`), `default_agent` and `clips`, the folder for new clips.

`app` opens a page, or with `--inspect` returns what it would show. `--query` searches the library for a name, a purpose or a spoken phrase, and gives paths, dates and times.

| Page | Sections |
| --- | --- |
| `library`, `new`, `run/ID`, `review/ID` | |
| `clip/ID` | `/assistant`, `/settings`, `/checks` |
| `settings` | `/appearance`, `/agents`, `/agents/claude`, `/cloud`, `/storage` |
| `memory` | `/saved`, `/suggestions`, `/references`, `/activity` |

## Time and tokens

```bash
framx usage --since 7
framx usage --static
framx usage --log run.jsonl
```

- The first command sums up framx’s tool calls by time and size.
- `--static` measures the tool definitions and instructions that every chat carries. `--without a,b` leaves tools out of the count.
- `--log` reads a Claude Code log written with `claude -p --output-format stream-json --verbose`, and splits its time, tokens and price between the agent and its tools.

The log holds the tool, the client, times, sizes and the paths of videos. It never holds your words or pictures, and it stays on this Mac. `FRAMX_USAGE_LOG=0` turns it off.

## Files on this Mac

| Folder | Contents | Move it with |
| --- | --- | --- |
| `~/.cache/framx` | Transcripts, edit records and unsaved changes | `FRAMX_CACHE` |
| `~/Library/Application Support/framx` | Preferences, reviews and the usage log | `FRAMX_DATA` |

If you move or edit a source file, framx indexes it again. `framx skill --list` names the guides written for agents, and `framx skill --ref captions` prints one.
