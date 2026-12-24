# CLI and MCP tools

[Editing guide](README.md) · [Connect an MCP client](setup.md#connect-an-agent) · [Timeline reference](timelines.md)

## Finish an edit from chat or the terminal

[Select a passage, protect the sound on a revision and export several sizes](agent-workflow.md). For a timed cut the source and requested times are enough.

```bash
framx edit-video cut.mp4 --video talk.mp4 --cuts '[[0,3.36]]' --json
```

Add `--captions` to transcribe and caption the selection. Use `--max-duration` for seconds or [`--max-bytes`](agent-workflow.md#fit-a-file-limit) for the size of the movie. Use `--check full` for a slower local review of speech, captions and framing. With `--dry-run`, framx plans the edit. Add `--at 0 --at 2.5 --sheet preview.jpg` to see two proposed frames without exporting. Use `--preview-times '[0,2.5]'` or MCP `preview_times=[0,2.5]` for the same selection. Use up to six times within the edit. Omit `--dry-run` for frames from the actual export. Shot sizing accepts `cover` for `crop` and `contain` for `pad`. Set `--loudness false` to keep the level, or give a target between −40 and −5 LUFS. Use [sentence numbers](agent-workflow.md#choose-a-specific-take) for repeated lines, [word numbers](agent-workflow.md#cut-out-a-take-or-a-word) with `--remove` to cut out one occurrence, [motion titles](timelines.md#motion-titles) for an original opening, or [draft frames](agent-workflow.md#deliver-several-sizes) to choose framing before export. For more control over selection, use the individual steps below.

### Revise without rebuilding the timeline

Pass a saved movie as `--video` to keep its original shots, titles and mix editable. Supply a fresh destination. With no changes this makes an independent copy. A title revision can copy the encoded music, and a sound edit can reuse the original pictures.

```bash
framx edit-video intro.mp4 --video cut.mp4 --add-text '{"text":"Day one","position":"top-left","end":2}'
framx edit-video revised.mp4 --video intro.mp4 --replace-text 'Day one' 'Day two'
framx edit-video music.mp4 --video revised.mp4 --audio '{"source":"/absolute/path/song.wav","under":18,"fade_out":1}'
```

Use `--overlays` to add pictures or video. A layer can fade in and out independently with `"fade":[0.3,0.5]`. To keep the original H.264 picture packets of a constant-rate MP4, add `--codec copy` to a sound change or to a trim that leaves one range, such as `--cuts '[[2,8]]'`. A range has to start on a keyframe. If yours does not, the call stops and names the nearest times that work. `--codec hevc` saves an H.265 version. Use `--codec h264` for wider playback support.

## Cut a recording from the terminal

Use a local recording in place of `talk.mp4`. First find the passage and read its source times.

```bash
framx index talk.mp4 --names "Ada Lovelace" "Analytical Engine"
framx search talk.mp4 "the engine could compose music"
framx transcript talk.mp4 --start 60 --end 85 --words
```

Give `plan` rough source ranges in the order they should play. It moves the edges into pauses and reports adjusted ranges. Use the ranges from your report in `render`. The numbers below illustrate a two-passage cut.

```bash
framx plan talk.mp4 '[[62.5, 80], [140.2, 151]]' --target 30
framx render talk.mp4 '[[62.31, 80.12], [140.05, 151.4]]' clip.mp4 \
  --size 1080x1920 --focus follow --purpose "LinkedIn reel"
framx check clip.mp4
framx review clip.mp4
```

Read the check’s findings, correct the source words or edit, and render again if needed. For several files, music, transitions or graphics, use `framx timeline`. [Build a timeline](timelines.md)

## Find the part worth cutting

Ordinary `search` lists the sentences and shots that match a query. With `ranges` 1 to 3 (`--ranges N`), it returns instead up to that many distinct source ranges worth cutting, best first, and one contact sheet. Use ranges when you know what you want to show, such as an action, a reaction or a short line, and need its in and out points. Use ordinary search to read the matching passages with their context, as when you plan a longer cut of speech.

```bash
framx search trip.mp4 "the raft drops into the rapid" --ranges 3 --out sheets
framx search footage/ "a quiet harbour" --ranges 2 --hold --json
```

Each candidate gives its source range and what found it, its decisive time (the moment that best shows the query) and what chose it, and the footage left before and after it in its shot. It also describes the camera, the action and the speech inside the range, and ends with up to two similar takes and a clip to paste into a timeline. The sheet has one row per candidate with its opening, decisive and ending pictures. The CLI saves the sheet as `<video>-ranges.jpg`, or `<folder>-ranges.jpg` for a folder, in the current folder or in `--out`, and `--json` prints the candidates as data. Both options go with `--ranges`.

A sentence that matches sets its own range: the whole sentence when it fits in 10 s, otherwise the words that matched, opening and ending in the pauses around them. For other matches, the range follows the action in the shot from where it rises to where it settles, with 0.7 s on each side, 2 to 10 s long. An edge that would cut into a word moves into a pause, and ranges in one file never overlap. `hold` (`--hold`) instead takes the steadiest 3 to 6 s of each shot that matches, for a quiet picture under narration or a title.

The optional `visual` extra adds a picture model, which finds the shots that look like the query. For a match that no sentence found, it also scores two pictures a second around the match, so the decisive time becomes the picture that looks most like the query during the strongest action. A candidate that only the picture model found is marked a weak match when it scores under 0.10 or under half of the best candidate's score. Without the extra, a query that matches no word, label or text on screen finds nothing in a folder, and one video offers its strongest action instead.

The decisive time is a clue: check its picture on the sheet, or larger with `frames`, before you cut. The times are good to about 0.1 s. A range stays clear of hard cuts the index missed but can cross a dissolve or a fade. A camera moving forward or back reads as a zoom, and labels belong to a whole shot. `framx skill --ref moments` shows how to check, choose and trim a candidate.

## Create material from a description

Run `framx creative-tools "a photorealistic Paris street"` for a short list of tools and references. `framx doctor --creative --json` includes the full optional inventory. Missing creative tools do not affect the ordinary doctor verdict. Set `FRAMX_BLENDER` or `FRAMX_HYTHON` to a specific executable to override discovery. The report distinguishes a missing or blocked executable, an available path and an unverified module or resource. Verify the selected interpreter, licence and cost before use. Discovery does not launch Blender or Houdini or fetch remote material.

Tool discovery can include one example. Omit it with `framx creative-tools --no-examples "Paris street"` or MCP `creative_tools(examples=false)`.

## Video Prompts

Look up a way to stage a new shot. framx searches on this Mac without a network request, generator key, model call or render. The app searches when you open **Video Prompts** while starting from a description. You can copy a draft. A preview stays out of the clip request unless you enter it in the description.

```bash
framx video-prompts "A rainy city street after dark"
framx video-prompts "A rainy city street after dark" --pick cyberpunk-city
framx video-prompts "巴黎街景，固定机位，不要配乐" --length 8 --shape 9:16 --timing --prompt
```

| What you need | CLI | Optional MCP tool |
| --- | --- | --- |
| Up to two short ideas and IDs | `video-prompts "…"` | `brief` |
| One idea with its source and visual check | `--pick ID` | `pick` |
| All matches with sources and checks | `--details` | Select an ID for each detail request |
| A draft with your original words first | `--prompt` | `prompt_only=true` |
| Optional three-part timing | `--timing` | `timing=true` |
| Structured results without repeating your input | `--json` | Use the CLI |

Use `--length` for 1 to 600 seconds and `--shape` for 16:9, 9:16, 4:5 or 1:1. Pass `--purpose` to include confirmed rules for an audience. MCP uses `length`, `shape` and `purpose`. A recognised timing cue takes priority over the suggested schedule. `--pick off --prompt` prints the original description. Review any draft for constraints the matcher missed.

**MCP access.** In an interactive client that supports MCP prompts, invoke the `video_prompts` prompt to preview suggestions. For agent-initiated requests, add `--video-prompts` to the server command, as in `framx mcp --video-prompts`. The read-only tool stays out of the default tool list. `FRAMX_DISABLED_TOOLS=video_prompts` disables both MCP entry points.

Search requires a relevant subject or form. Actions and visual details refine the ranking. A supplied reference, a request to skip examples or a correction to existing footage can leave you with no suggestions. For ordinary tool discovery, `creative_tools` retains the three earlier built-in examples and never queries this index.

The local library contains three framx studies, 22 [short film templates](https://github.com/jnMetaCode/ai-shortfilm-prompts) and 52 [advertising examples](https://github.com/LichAmnesia/awesome-ad-video-prompts), adapted into shot decisions and checks. [Credits and licences](../src/framx/prompts/NOTICE.txt) and [pinned source entries](../src/framx/prompts/sources.json) ship with the package. A link opens the specific revision. The search never uploads the brief or reads an external prompt at runtime.

## Self-review

Start with a full-quality MP4 rendered by framx. Keep the render record and sources available. The app can also compare against a private render of your unsaved draft.

```bash
framx self-review clip.mp4 --agent codex --out option.mp4 \
  --goal "Save the brand name for the final second." --json
```

Use `--brief` instead of `--goal` to review the original request without adding a direction.

```bash
framx self-review clip.mp4 --agent codex --out option.mp4 \
  --brief "A quiet winter opener called Snowfall." --json
```

Both modes use your selected `codex` or `claude` model and effort. Supply up to 800 characters. Calls can count against your usage limits. Audio and source files stay local.

- **`--brief`** screens one short picture edit locally. It supports cuts up to 20 seconds with at most six shots and one text layer. Dialogue, captions, transitions, overlapping graphics and custom filters can cause a skip. One call at most sends the request and up to five matched moments from the original and one or two alternatives in random order. The model has 30 seconds. A repeat in the same process can reuse the decision for ten minutes. The final render still goes through verification.
- **`--goal`** sends a specific direction, shot and title details and up to 12 frames. A second session can compare up to six pairs of frames in random order. Both calls share a 90-second inference budget.

A named title can change size, position, fade or hold time. The reviewer leaves an unboxed title with deliberate timing alone when the only gain would be larger type. A narrow crop can shift to keep the action in view. Review copies with titles may be larger because framx reserves more bits for picture detail. Compare the whole movie before adopting a change.

An [experiment on one or two shots](../eval/results/0.9.3/README.md) adds title trims, wider framing and earlier cuts when the usual search finds nothing. It increased review time and produced the same final cuts in the pilot. It stays off unless you set `FRAMX_REVIEW_ALTERNATIVES=1` for that command.

The separate [camera experiment](../eval/results/0.9.3/camera/README.md) can start a pan or tilt from a tighter crop while keeping the ending fixed. It runs on a single 3 to 10 second shot without text when the original brief names the direction and the footage moves that way. It stays off by default. To try it, use the original brief for your own clip.

```bash
FRAMX_REVIEW_ALTERNATIVES=camera framx self-review clip.mp4 --agent codex \
  --brief "Pan right from the ravine to the bright ridge." --out option.mp4 --json
```

| Result | What to do |
| --- | --- |
| `kept` | The agent saw no clear need for a change, or there was no suitable shot or title. Keep the original. |
| `blocked` | A local check ruled out the edit. Read `message`. |
| `declined` | The visual comparison found no clear, low-risk advantage at a changed frame. |
| `proposed` | Inspect `at` in the original and `checked_at` in the candidate, in seconds. Play both in full, then run `framx check`. |

Only `proposed` writes a copy. Give it a fresh path, including the associated render record and sidecars. Invalid responses, stale material, timeouts and setup failures return an error. The original stays in place.

The agent can reframe one shot, exchange adjacent muted shots, retime their cut within 25% of each length, or adjust the position or timing of existing title text. It cannot add sources, rewrite words or change the mix. framx compares decoded frame times and stereo audio and checks for visible differences outside the edit. H.264 encoding can affect untouched frames. If their checksums change, the minimum full-resolution SSIM outside the edit span must reach 0.99. A title move spans its old and new times. framx also checks for visible changes in the gap. Subtle differences can pass these checks. Watch the entire movie.

Start `framx mcp --self-review` to expose `self_review`. Supply absolute paths in `video` and `output`. With the user’s permission to send sample frames, pass their original request in `goal`, the selected `agent` and `original_brief: true`. Omit the flag for a new direction. The tool stays hidden in unattended app runs.

## Compare two deliveries

Keep the approved movie and the new render at separate paths. These commands work without indexing, a cloud listener or a render record.

```bash
framx inspect original.mp4 --json
framx diff original.mp4 revised.mp4
framx diff original.mp4 revised.mp4 --rules request.yaml --json
framx diff original.mp4 revised.mp4 --rules '{"version":1,"preserve":[{"track":"mix"}]}' --json
framx diff original.mp4 revised.mp4 --focus topics.json --ab review.mp4
```

For a review about sound and an ending, put `[{"track":"mix","at":3.25,"label":"Room sound"},{"track":"picture","at":13,"label":"Ending"}]` in `topics.json`. The same list is optional as `focus` on `diff_video`. Give times in seconds on the revised movie. A hint must land on a detected change in that track. Without a hint, framx samples sustained changes.

The report includes up to three paired `highlights`. Each side lasts at most 2.5 seconds. The optional MP4 needs a new path. Failed or uncertain protections, edits without a common clock and one-sided changes keep the full review path and skip the highlight export. Use the full report for acceptance. The highlights can omit other changes.

When re-rendering an MP4, framx can copy one unchanged stream from a matching full-quality render. It verifies the previous file digest and compares source identities and settings. This also works for a movie from an earlier framx, as long as no file in it was touched after the export. Adopted files, draft encodes and old records without a digest need a fresh encode. Waveform graphics depend on the sound and disable picture reuse. A changed stream is encoded in full.

For a title revision between 8 and 12 seconds that must leave the mix untouched and stay under 60 seconds, save this as `request.yaml`.

```yaml
version: 1
preserve:
  - {id: sound, track: mix}
require:
  - {id: short, op: duration_under, seconds: 60}
  - {id: title, op: change_within, track: picture, window_s: [8, 12]}
```

The same object works as inline `rules` for MCP `diff_video`. Rule IDs are optional and unique. The first implementation accepts the following checks.

| Rule | What the result covers |
| --- | --- |
| `preserve` with `track: mix` | The rendered stereo mix within the reported tolerances. Independent music and narration checks return `unknown`. |
| `preserve` with `track: picture` | The composite. A visible change fails. Unmatched decoded checksums without a localised change give `unknown`. |
| `scope: retained` on a preservation rule | Compare only what both movies still have, whatever was cut or added. The default `absolute` also protects placement. |
| `require` with `op: change_within` | Detect at least one change on `picture` or `mix`. Every detected change on that track must fit in `window_s: [start, end]` on both clocks. Include the full frames or 20 ms audio blocks that may change. |
| `require` with `op: move_region` | Measure a distinctive patch at one zero-based output `frame`. Supply the original `region` and the requested displacement `by` in frame fractions. |
| `require` with `op: duration_under` or `op: trim_head` | Supply positive `seconds`. The duration limit is strict. A head trim needs a distinctive retained picture sequence and allows one frame of rounding. |

For example, this rule asks for a logo to move up by 4% of the picture height in frame 324. Choose the rectangle in the **original** picture, around the logo with little background. Use `[left, top, width, height]` and `[dx, dy]`, with positive values to the right and down.

```json
{"version":1,"require":[{"op":"move_region","frame":324,"region":[0.07,0.30,0.26,0.32],"by":[0,-0.04]}]}
```

The result reports the expected and observed shifts in pixels in `rules[].measurement`. Integer `tolerance_px` can be 0 to 8 and defaults to 1 per axis. A requested move of at least one rounded pixel cannot pass with zero shift. Select up to eight checks on movies with identical frame size and constant timing.

framx uses [OpenCV template matching](https://docs.opencv.org/4.x/df/dfb/group__imgproc__object.html) on decoded grayscale frames. It needs at least 12 pixels per edge and a grayscale standard deviation of 6. A normalized correlation below 0.96 or an alternative peak within 0.05 outside the two-pixel neighbourhood gives `unknown`. Flat, repeated, rescaled or obscured features can be inconclusive. Check the images for colour and composition. Each rule measures only that frame. Use a separate rule for timing.

Use one change window per track. Protect the other track separately. The window rule needs a common clock and gives `unknown` when the length changed. A missing edit fails the rule. A passing result cannot tell you whether the wording is correct or whether a subtle change fell below the detector's thresholds.

Start at `first_review` in JSON or the suggested time in the text report. A failed rule moves its evidence ahead of unrelated changes, even when that evidence falls on another MCP page. The object includes the playback side, both intervals, the number of changes in this excerpt and up to twelve IDs. A deletion plays on the original. Missing evidence or an uncertain clock can require both movies in full.

The JSON report separates observed `changes`, clock `alignment`, measurement `coverage`, individual `rules` and overall `verification`. Read `review.before_s` and `review.after_s` for playback windows with a second of context on each side. A missing side has a null interval and a seek anchor. Times and frame ranges exclude their end. MCP returns up to 100 changes per page with `offset`, `limit` and `total_changes`. The verdict covers every change.

Exit 0 means comparison completed without rules or all rules passed. Exit 1 means an operational error, 2 invalid arguments or rules, 3 a failed rule and 4 inconclusive verification. Failure takes precedence over uncertainty. Without rules the verdict is `not_requested`.

Audio uses 20 ms blocks. With AAC on the same clock, a weak isolated difference needs a neighbouring change on the same channel or evidence of a clean gain adjustment. After a trim changes AAC frame boundaries, or when another encoder made one of the two files, small differences need support over 200 ms. Large changes still count in a single block. Short, subtle changes can escape these checks. A consistent, distinctive delay of up to half a second can be reported separately. Brief codec differences can still produce extra findings. A cut can change the loudness of a movie, and with it the level of the whole mix. This is one change of kind `level`, and the sound is compared beside it.

For two current framx movies, the saved timelines say which shots stayed, moved or went. A cut in the middle is listed on its own, and each part that stayed is compared at its new place. For other files, framx recognises a cut at the start or the end. Timing changes in the middle, repeated scenes and mixed frame rates in those files can require a full watch. So can independent stems. Small edits can escape the RGB grid. A protected mix cannot establish that a particular title changed. Inspect the title separately and run `framx check` for technical issues.

## Choose a tool

Pass a saved MP4 as `video` with a fresh `output` to save an editable copy. Append image, video and music layers with `--overlays` and `--audio`. A layer can have independent fade times, such as `"fade":[0.4,0]`. `--codec hevc` selects H.265. `--codec copy` keeps the original picture packets for a sound edit or a trim to one range. Unsupported inputs fail before publication. [Edit arguments and recipes](../src/framx/skills/framx/references/edits.md)

Chat clients initially see `prepare_edit`, `edit_video`, `deliver_versions`, `diff_video`, `check_video`, `frames`, `review` and `app`. For project interchange or a preference, request `export` or `remember` by name. A configured generator adds `generate`. The review card has a private action. Additional tools remain callable by name through MCP `tools/call`. To list them at startup, set `FRAMX_MCP_FULL=1` in the server environment and reconnect. `FRAMX_DISABLED_TOOLS` blocks registration and execution in either mode. The editor's private agent sessions use the extended catalog for in-place renders and review history.

If your chat client only calls advertised tools, use the same MCP arguments in a terminal. `framx call` reads help and flags from the registered tool signature. JSON objects can come from the command line, a file or standard input with `-`. Media blocks point to private temporary files. Paths must be absolute.

```bash
framx tools
framx tools render
framx call prepare_edit --help
framx call prepare_edit --video "$PWD/talk.mp4" --mode shots --no-pictures
framx call edit_video --video "$PWD/talk.mp4" --output "$PWD/cut.mp4" --preview-times '[0,1]' --dry-run
```

The shorter human commands such as `framx edit-video cut.mp4 --video talk.mp4` also accept relative paths. They save editing sidecars by default. `framx call edit_video` uses the chat default of SRT for captioned movies.

## Tool reference

The first column gives the MCP name. Prefix entries in the CLI column with `framx`. MCP calls take absolute file paths.

### Read the material

| MCP tool | CLI | Returns |
| --- | --- | --- |
| `prepare_edit` | `prepare-edit` | Numbered lines, transcript ID, context and samples with offsets, sampled shots or the saved timeline. Speech queries rank phrases before keywords. Use `listen_from="match"` or `--listen hit.wav` for audio near the best hit. For [pinned frames](agent-workflow.md#mark-the-exact-frame), pass `marks` or `--marks`. |
| `video_prompts` (opt-in) | `video-prompts` | [Look up a shot idea, source and check](#video-prompts). |
| `creative_tools` | `creative-tools` | Local creation tools and optional reference leads for a brief. |
| `media` | `media` | File type, duration, dimensions, frame rate and index status, or a folder’s media files. |
| `index_video` | `index` | Cached word times, quiet cut points, tagged shots, each shot's measurements and, with the optional `visual` extra, the shots' picture vectors for `search`. `index_video` returns once the words and tagged shots are ready. The measurements and vectors follow; `shots` and `search` wait for them, and `framx index` exits once they are done. Use `--no-speech` for B-roll or `--language` to override detection. |
| `transcript` | `transcript` | Sentences or words with source times, pauses and shot changes. Uncertain words are marked `(?)`. |
| `search` | `search` | Matching passages, shot labels and text visible on screen. With the optional `visual` extra, also the shots that look like a description in English or Chinese, each at its closest frame. Given a folder, it searches every indexed video in it and ranks those shots across them in one list. With `ranges` 1 to 3 (`--ranges N`), it returns instead up to that many [source ranges worth cutting](#find-the-part-worth-cutting) and one contact sheet, and with `hold` (`--hold`) the steadiest stretch of each shot that matches. |
| `shots` | `shots` | Labeled contact sheets, by shot or at regular intervals. For an indexed video, the shot list gives each shot's camera shake and pan, and sharpness or exposure that stands out among its shots. |
| `frames` | `frames` | Pictures at selected times, including from a rendered clip. `region` (`--region X Y W H`) shows only that part of the picture, given in the fractions of an overlay `box` and never wider than its own pixels, so small text reads at up to full resolution without a large picture. `grid` (`--grid`) labels a line every 0.1 of the width and height, in the fractions `box`, `position` and `focus` use, and on a region keeps the whole picture's fractions. `instagram-reels` also outlines Meta's safe zone for Reels ads; on a region, the result says whether the region lies inside, outside or across the edge of the zone, with its bounds. `framx frames --region` adds the region to each file name, such as `clip-12.00-region-0.25-0.1-0.5-0.5.jpg`. In place of a picture identical to an earlier one in the same call, the MCP tool returns a line that names the earlier time. |
| `music` | `music` | Tempo, beats, bars, repeated sections and ending. Supply a target length for a phrase-aligned arrangement. |

### Build and check the edit

| MCP tool | CLI | Use |
| --- | --- | --- |
| `edit_video` | `edit-video` | A new movie from times, exact words, sentence numbers with a transcript ID, a timeline, a [split screen](agent-workflow.md#show-two-cameras-at-once) or a versioned edit. Includes decoding, optional full checks, protected-track comparisons and links to the result. |
| `deliver_versions` | `deliver-versions` | Per-size framing and draft frames. Separate editable exports with mix comparisons, a contact sheet and delivery list. |
| `plan_cuts` | `plan` | Move speech cuts clear of spoken words, fit the target length, and report an opening that points back to something said before the clip (English and Chinese). |
| `snap` | `snap` | Move times to a beat, bar, shot change or pause. |
| `fix_words` | `fix-words` | Correct the transcript used by captions and search. |
| `narrate` | `narrate` | Create local WAV, sentence times and a provenance record. [Voice settings](setup.md#narration) cover macOS, local Piper and explicit paid speech. |
| `generate` | `generate` | Make a picture or short shot with a [configured generation service](setup.md#image-and-video-generation). `references` (`--references`) keeps the subject or look of other pictures, `image` and `last_image` (`--image`, `--last-image`) set a shot's first and last frames, and `audio` (`--audio`) gives a shot sound made with it. |
| `render` | `render` or `timeline` | Assemble a single source from a cut list or render a full JSON timeline. A dry run reports what would play, and `preview_frames` renders a range of output frames (`framx timeline --dry-run` and `--preview-frames`). A render or dry run to a file framx rendered before names the frames that may differ from it. |
| `diff_video` | `diff` | Compare two local movies and optionally verify explicit rules. |
| `check_video` | `check` | Read captions from the picture, compare them with speech, and check cut edges, framing, sound, music timing, and frames or transparency lost in a change after the render. Measure stretches of one colour, exposure jumps at cuts, flicker, text contrast and text in AI-generated pictures. |
| `ask_to_accept` | `ask-to-accept` | Ask the user to accept a problem that you leave as it is, by its number in your latest `check_video` report, with your reason in up to 300 characters. The report names the problems you can ask about. If the user accepted that problem, or the video was checked again since, it asks you to run `check_video` again. The problem stays until the user accepts it in the app. |
| `adopt` | `adopt` | Register an in-place external change, such as a color grade, so checks and review use the existing timeline. |
| `export` | `export` | Write a project for Final Cut Pro, DaVinci Resolve and Premiere Pro, with available captions. Use `--format jianying` or MCP `format="jianying"` for an experimental local draft. [Export details](README.md#export-to-another-editor) |

An adopted render must keep its dimensions and stay within 0.15 s of its original length. The next render rebuilds from the timeline, so encode lasting changes into that timeline.

Only the user accepts a problem, in the app's **Checks** tab. `check_video` lists an accepted problem as accepted, not fixed, and says READY when nothing else is left. A problem accepted for one clip stops applying after a new render or `adopt`. Missing frames, lost transparency, distorted sound and wrong, unreadable or mistimed captions cannot be accepted. [Leave a problem as it is](README.md#leave-a-problem-as-it-is)

### Review and remember

| MCP tool | CLI | Use |
| --- | --- | --- |
| `settings` | `settings` | Read local preferences or save a partial update for new runs. |
| `app`, `review` | `app`, `review` | Open the application or a specific rendered clip. In a chat that supports MCP Apps, `review` also shows a [review card](README.md#review-from-a-chat). |
| `feedback` | `feedback` | Read every change, proposal instructions and edit cost for one clip or recent reviews, with any choice repeated in two videos. |
| `learn_rules` | `learn-rules` | Inspect past reviews for one purpose. Save detected or agent-inferred editing rules with supporting review IDs. |
| `profile` | `profile` | Read saved settings, rules, spellings, references and accepted problems for the clip’s purpose. |
| `remember`, `forget` | `remember`, `forget`, `reference` | Keep or remove preferences. `forget` also removes a problem the user accepted, but not an ask to accept one or the user's answer to it. The CLI’s `reference` command pins a finished cut, with the rhythm of its cuts to music. |

```bash
framx feedback clip.mp4
framx learn-rules --purpose "LinkedIn reel"
framx learn-rules --purpose "LinkedIn reel" --save
framx learn-rules --purpose "LinkedIn reel" --rule "Keep the audience reaction after a joke." --reviews e3 e7 --save
framx profile --purpose "LinkedIn reel"
framx reference clip.mp4 --purpose "LinkedIn reel" --note "Keep the worked example"
framx lessons
```

Call `learn_rules` with a nonempty `purpose` to preview the repeated opening cuts, tentative rules and recent review excerpts for that purpose. It reads saved changes even after `feedback` has delivered them. Excerpts cover up to eight distinct sources. Treat them as evidence only. The scan leaves unread feedback intact.

Set `save=true` to update the opening rule. For another reusable editorial choice, pass `rule` and `reviews` with the IDs that support it. Replace the sample IDs above with actual review IDs. framx validates the reviews and purpose. The agent judges what those reviews mean. A single source gives a tentative rule. Two different sources activate it. For edits without a source recording, each output path counts as one source. Clips with no purpose stay outside this workflow.

The result reports whether a write occurred (`saved`). A preview reports the projected status. Repeating the same call keeps the same rule ID and evidence. A later scan can withdraw the detected opening rule if the supporting openings were restored. Removing or rewriting a rule blocks automatic replay of the same wording for that purpose. Manual confirmation remains available. Render settings, target length and approved references have separate controls.

`lessons` lists recurring issues from previous checks, and how often users accepted each kind. A finding left unresolved on at least two videos and in at least half the videos where it appeared becomes a lesson for future edits.

### What a run costs

```bash
framx usage --since 7
framx usage --static --without export,adopt
framx usage --log run.jsonl
```

For each tool call, the MCP server adds one line to `usage.jsonl` in framx's data folder (`~/Library/Application Support/framx`, or `FRAMX_DATA`). The line holds the tool, the client and the client's id for the call, how long the call took, the stages it reported, and how many characters and pictures it sent back. Arguments are kept as sizes: numbers and switches as given, the `video`, `output` and `path` arguments as the paths given, and anything else as its length. Prompts, transcripts, scripts, queries, caption text and pictures are not written. The file stays on this Mac. Set `FRAMX_USAGE_LOG=0` to stop recording.

- `framx usage` summarizes the log by tool: calls, errors, wall time, the slowest stages, and an estimate of the tokens sent back (text characters / 3, and ceil(w/28) × ceil(h/28) + 39 per picture, as Sonnet 5.5 reads pictures). `--since DAYS` keeps the recent calls, and `--run ID` the calls of a server started with `FRAMX_RUN=ID`.
- `--static` lists each tool definition as Claude Code sends it to the API, in characters and estimated tokens, with the instructions and the skill. It flags text past Claude Code's limits: 4,096 characters of instructions, and of a tool description when tools load upfront, or 16,384 through tool search. `--without a,b` gives the total with those tools hidden, as `FRAMX_DISABLED_TOOLS=a,b` hides them. The rows count the chosen catalog even when this shell sets `FRAMX_DISABLED_TOOLS`, and a line names the tools it hides.
- `--log FILE` reads a Claude Code stream-json log (`claude -p --output-format stream-json --verbose`): its API calls, input tokens and price at list prices. It splits what each call adds to the context between the agent's own output and the tool results, to show which tool's results later calls read again and what that cost. It separates the model's time from the tools' time, and adds framx's own time for the calls found in `usage.jsonl`.
- `--json` prints any of them as JSON.

## App settings and navigation

Use one `settings` call to read or change the requested fields. Pass `agent` to scope a read, list choices or select a model. Pass `default_agent` to change the default for new clips. Agent IDs are `claude`, `codex`, `dsh` and `opencode`. The tool returns the saved result. Change permissions only at the user’s request. Editing runs cannot call this tool.

```sh
framx settings --language zh
framx settings --agent claude --choices
framx settings --agent claude --model claude-opus-5-5 --effort xhigh
framx settings --agent codex --model auto --effort auto
framx app --page settings/agents/claude
framx app --page library --inspect
framx app --inspect --query "Turn it up" --json
```

For MCP use `settings(agent="claude", choices=true)`. Set `model` to a preset or a new ID, `effort` to a listed level or `auto`, and `remove` to a saved custom ID to forget it. Use `appearance` (system/light/dark), `language` (system/en/zh for Studio), `access` (own/full) or `clips` (absolute output folder) for other settings. Cloud services report configuration only. Keep keys in the local environment.

The CLI already prints JSON for `app --inspect`. Add `--json` to get structured errors too. Add `query` to search the library by a clip name, purpose, source name or phrase in the saved movie. The result gives matching file paths, sizes, dates and up to three short excerpts per movie in output seconds. `at` is the start time of the matching line. A visual match can also include a zero-based `frame` for the editor and `prepare_edit` marks. This can be later than `at` when the text fades in or starts between frames. Check `current` and the version before using those times. See [how to find an edit](agent-workflow.md#find-an-earlier-edit).

Use `app(page="library", action="inspect")` for saved state without opening a browser. Pass the returned `next` as `offset` to continue. Omit `action` to open that page. The result leaves out unsaved changes in the editor.

| Page | Available sections |
| --- | --- |
| `library`, `new`, `run/ID`, `review/ID` | Find clip and run IDs in the library. |
| `clip/ID` | Append `/assistant`, `/settings` or `/checks`. |
| `settings` | Append `/appearance`, `/agents`, `/agents/claude` (or another agent ID), `/cloud` or `/storage`. Inspect an agent page only if you need a sign-in check. |
| `memory` | Append `/saved`, `/suggestions`, `/references` or `/activity`. |

When the user asks, pass the inspected `version` and `item` (rule ID for `pause` or `resume`, suggestion key for `dismiss` or `restore`) to `app` with the same page and the desired action. If the item has changed, inspect again. Use `learn_rules` for inferences. Only the user confirms preferences and accepts review findings.

## Local files and help

Indexes, render records and unsaved Studio changes live in `~/.cache/framx`. Set `FRAMX_CACHE` to move them. An index uses file path, size and modification time, so moving or editing the source requires a new index. A speech render writes its timed words to `clip.words.json` for `clip.mp4`. A dry run also writes word timings. Captions are available as an SRT beside the render when present.

Run `framx --help` or `framx <command> --help` for arguments. `framx skill --list` lists bundled editing guides, `framx skill --ref captions` reads one, and `framx skill --install DIR` installs the skill for another client.
