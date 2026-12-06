# CLI and MCP tools

[Editing guide](README.md) · [Connect an MCP client](setup.md#connect-an-agent) · [Timeline reference](timelines.md)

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

## Tool reference

The first column gives the MCP name. Prefix entries in the CLI column with `framx`. MCP calls take absolute file paths.

### Read the material

| MCP tool | CLI | Returns |
| --- | --- | --- |
| `media` | `media` | File type, duration, dimensions, frame rate and index status, or a folder’s media files. |
| `index_video` | `index` | Cached word times, quiet cut points, tagged shots, each shot's measurements and, with the optional `visual` extra, the shots' picture vectors for `search`. Use `--no-speech` for B-roll or `--language` to override detection. |
| `transcript` | `transcript` | Sentences or words with source times, pauses and shot changes. Uncertain words are marked `(?)`. |
| `search` | `search` | Matching passages, shot labels and text visible on screen. With the optional `visual` extra, also the shots that look like a description in English or Chinese, each at its closest frame. Given a folder, it searches every indexed video in it and ranks those shots across them in one list. |
| `shots` | `shots` | Labeled contact sheets, by shot or at regular intervals. For an indexed video, the shot list gives each shot's camera shake and pan, and sharpness or exposure that stands out among its shots. |
| `frames` | `frames` | Full pictures at selected times, including from a rendered clip. `grid` (`--grid`) labels a line every 0.1 of the width and height, in the fractions `box`, `position` and `focus` use. `instagram-reels` also outlines Meta's safe zone for Reels ads. |
| `music` | `music` | Tempo, beats, bars, repeated sections and ending. Supply a target length for a phrase-aligned arrangement. |

### Build and check the edit

| MCP tool | CLI | Use |
| --- | --- | --- |
| `plan_cuts` | `plan` | Move speech cuts clear of spoken words, fit the target length, and report an opening that points back to something said before the clip (English and Chinese). |
| `snap` | `snap` | Move times to a beat, bar, shot change or pause. |
| `fix_words` | `fix-words` | Correct the transcript used by captions and search. |
| `narrate` | `narrate` | Speak a script using a Mac voice and return sentence times. |
| `generate` | `generate` | Make a picture or short shot with a [configured generation service](setup.md#image-and-video-generation). `references` (`--references`) keeps the subject or look of other pictures, `image` and `last_image` (`--image`, `--last-image`) set a shot's first and last frames, and `audio` (`--audio`) gives a shot sound made with it. |
| `render` | `render` or `timeline` | Assemble a single source from a cut list or render a full JSON timeline. A dry run reports what would play, and `preview_frames` renders a range of output frames (`framx timeline --dry-run` and `--preview-frames`). A render or dry run to a file framx rendered before names the frames that may differ from it. |
| `check_video` | `check` | Read captions from the picture, compare them with speech, and check cut edges, framing, sound, music timing, and frames or transparency lost in a change after the render. Measure stretches of one colour, exposure jumps at cuts, flicker, text contrast and text in AI-generated pictures. |
| `ask_to_accept` | None | Ask the user to accept a problem from the latest `check_video` report that you leave as it is, with your reason in up to 300 characters. The problem stays until the user accepts it in the app. |
| `adopt` | `adopt` | Register an in-place external change, such as a color grade, so checks and review use the existing timeline. |
| `export` | `export` | Write FCPXML, OTIO and available captions. [Export details](README.md#export-to-another-editor) |

An adopted render must keep its dimensions and stay within 0.15 s of its original length. The next render rebuilds from the timeline, so encode lasting changes into that timeline.

Only the user accepts a problem, in the app's **Checks** tab. `check_video` lists an accepted problem as accepted, not fixed, and says READY when nothing else is left. A problem accepted for one clip stops applying after a new render or `adopt`. Missing frames, lost transparency, distorted sound and wrong, unreadable or mistimed captions cannot be accepted. [Leave a problem as it is](README.md#leave-a-problem-as-it-is)

### Review and remember

| MCP tool | CLI | Use |
| --- | --- | --- |
| `app`, `review` | `app`, `review` | Open the application or a specific rendered clip. |
| `feedback` | `feedback` | Read changes, proposal instructions and edit cost for one clip or recent reviews. |
| `profile` | `profile` | Read saved settings, rules, spellings, references and accepted problems for the clip’s purpose. |
| `remember`, `forget` | `remember`, `forget`, `reference` | Keep or remove preferences. The CLI’s `reference` command pins a finished cut. |

```bash
framx feedback clip.mp4
framx profile --purpose "LinkedIn reel"
framx reference clip.mp4 --purpose "LinkedIn reel" --note "Keep the worked example"
framx lessons
```

`lessons` lists recurring issues from previous checks, and how often users accepted each kind. A finding left unresolved on at least two videos and in at least half the videos where it appeared becomes a lesson for future edits.

## Local files and help

Indexes and render records live in `~/.cache/framx`. Set `FRAMX_CACHE` to move them. An index uses file path, size and modification time, so moving or editing the source requires a new index. A speech render writes its timed words to `clip.words.json` for `clip.mp4`. A dry run also writes word timings. Captions are available as an SRT beside the render when present.

Run `framx --help` or `framx <command> --help` for arguments. `framx skill --list` lists bundled editing guides, `framx skill --ref captions` reads one, and `framx skill --install DIR` installs the skill for another client.
