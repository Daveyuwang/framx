# vidx

vidx lets an AI agent edit a video by what is said in it. It transcribes the video on your Mac with word timing and finds its shots and the quiet points between words. The agent then reads the transcript, looks at frames, plans cuts that never land inside a word, renders them with captions and an optional end card, and checks the captions in the result against its sound. You review the result in the vidx app, change it word by word, and vidx keeps what you choose to remember for the next edit. vidx runs as a local app that drives Claude Code or Codex for you, as an MCP server for those and other MCP clients, and as a command line tool.

## Requirements

- A Mac with Apple silicon. Speech recognition runs on the GPU through MLX.
- Python 3.12 or later, and [uv](https://docs.astral.sh/uv/).
- For `check_video`: the Xcode command line tools (`xcode-select --install`). They provide the Swift compiler that builds the Apple Vision OCR helper on first use.

vidx downloads its speech model, `mlx-community/whisper-large-v3-turbo` (about 1.6 GB), the first time it indexes a video, and works offline after that. ffmpeg comes with the `imageio-ffmpeg` package, so nothing else needs installing.

## Install

From a clone of this repository:

```bash
uv tool install .
```

Or without a clone:

```bash
uv tool install git+https://github.com/Daveyuwang/vidx
```

## Use it as a plugin

This repository is a plugin marketplace for Claude Code and for Codex. The plugin starts vidx's MCP server and adds a `vidx` skill. It runs the `vidx` command, so install vidx first.

In Claude Code:

```bash
claude plugin marketplace add Daveyuwang/vidx
```

```bash
claude plugin install vidx@vidx
```

Then type `/vidx` to open the vidx app, or `/vidx a 45-second LinkedIn reel from ~/Movies/talk.mp4` to have the session make the clip with the vidx tools and open it for review. Clips you start in an app opened this way run on the session's model; an app started with `vidx app` uses your Claude Code or Codex model setting.

In Codex:

```bash
codex plugin marketplace add Daveyuwang/vidx
```

```bash
codex plugin add vidx@vidx
```

Then ask Codex for a clip or for the vidx app; it loads the vidx skill when the request fits.

To run your own build of vidx, or to give it environment variables such as the cloud listener's settings, make an executable `~/.config/vidx/launch` that runs vidx with the arguments it gets. The plugin runs it in place of the `vidx` command.

## The vidx app

```bash
vidx app
```

This opens vidx in your browser. Choose a recording, say what the clip is for and how long it should be, and pick Claude Code or Codex. vidx indexes the recording on your Mac, then runs the agent's own command line tool on your subscription, headless, with only vidx's tools allowed: it cannot run shell commands or touch other files. You watch the passages it picks light up in the transcript and land on the timeline. When the clip is rendered you can play it, change it word by word, ask the agent for more changes in the same conversation, check its captions, and see and forget what vidx remembers.

The app needs Claude Code or Codex installed and signed in (`claude`, or `codex login`); Settings shows what vidx found. It serves pages on 127.0.0.1 only, and only to the browser that opened the address `vidx app` printed. New clips go to `~/Movies/vidx`.

## Use with Claude Code

```bash
claude mcp add --scope user vidx -- vidx mcp
```

Then ask for an edit, for example: "Make a 40-second vertical clip of the strongest argument in ~/Movies/talk.mp4, with captions." The agent indexes the file, reads or searches the transcript, plans and renders the cuts, and checks the result.

| Tool | What it does |
|---|---|
| `index_video` | Transcribes the video with word timing, finds shots and the quiet points between words. Once per file; later calls return the cached index. Pass `names` to fix the spelling of people and products. |
| `transcript` | What is said, sentence by sentence or word by word, with times, shot changes and long pauses. Words Whisper was unsure of are marked `(?)`. |
| `search` | Sentences that match keywords or a phrase. |
| `frames` | Pictures of a video at given times, so the agent can see who is on screen in a shot, where to keep the focus of a crop, and how a rendered video looks. |
| `plan_cuts` | Takes rough `[start, end]` pairs. Moves every edge into the pause next to it, clear of the words' sound, widens cuts to whole sentences, fits a target length inside the pauses, and lists what is still wrong, including cuts that run over twice the length you keep for the video's `purpose`. |
| `render` | Plays the cuts back to back into a new file, optionally at a new size such as 1080x1920, cropped around a focus point or padded, with captions burned in from the transcript. A caption never runs past its cut. It can close on a title card over the blurred last picture, and with `length` the card takes whatever the cuts leave of an exact total. An `.srt` copy is written next to the video. Warns about edges that clip a word. Size, fit and captions left out come from your preferences for the video's `purpose`, and it refuses cuts over twice the length you keep for that purpose unless `length` is given. It replaces an existing file only if vidx rendered it. |
| `check_video` | Reads the burned-in captions with OCR and compares them with the speech. Reports wrong words, captions that stay on screen past a cut, and, for videos vidx rendered, edges that clip a word. |
| `app` | Opens the vidx app in your browser. With `model`, clips started there run on that model. |
| `review` | Opens a rendered video in the vidx app in your browser. |
| `feedback` | Tells the agent what you changed in the app: passages dropped, added or trimmed, caption words corrected, settings, your note, and the edit cost. |
| `profile` | Your preferences: setting defaults, rules and spellings, the ones related to the video's purpose first. |
| `remember`, `forget` | Add a rule, merge rules or replace one, or remove a preference by its id. A rule the agent infers from one review stays tentative until a review of another video supports it, or you ask outright to remember it. |

## Use with Codex and opencode

Codex reads MCP servers from `~/.codex/config.toml`. Its default tool timeout of 60 s is too short for indexing and caption checks, and in `codex exec` a tool that needs approval is refused, so raise the one and approve vidx's tools:

```toml
[mcp_servers.vidx]
command = "vidx"
args = ["mcp"]
tool_timeout_sec = 1800
default_tools_approval_mode = "approve"
```

opencode 2 reads `~/.config/opencode/opencode.json`:

```json
{
  "$schema": "https://opencode.ai/config.json",
  "mcp": {"servers": {"vidx": {"type": "local", "command": ["vidx", "mcp"],
          "timeout": {"startup": 30000, "catalog": 30000, "execution": 1800000}}}}
}
```

## Review and preferences

Open a clip in the app, or after a render let the agent call `review`, or run `vidx review clip.mp4`. The editor plays the video and lists its passages as text. Click a word to start or end a passage there, leave it out, or correct its spelling; drop or reorder passages, or add sentences from the source transcript; change the shape, crop focus (drawn on a frame of the source), captions, end card and length; leave a note. Save and render writes the new version to the same file.

Each save is logged with what changed, the length before and after, and its edit cost: the word-level edit distance between the speech the two versions play, plus one per changed setting and one per corrected caption word, after PRELUDE ([Gao et al., NeurIPS 2024](https://arxiv.org/abs/2404.15269)). A falling cost over many videos means the edits need less fixing. The app then offers what to remember: a changed size, fit, captions or end card as a default, the length of your version, a corrected name as a spelling for every video, and your note as a rule. Nothing is kept without your tick.

Preferences are kept by platform. "LinkedIn reel for managers" and "LinkedIn post for team leads" share what was learned for LinkedIn clips, while "TikTok post" never borrows from "LinkedIn post"; a purpose without a platform matches by its words. The length you keep is the middle of the lengths of your reviewed clips for that platform.

The agent reads your changes with `feedback` and turns what they show about content, tone and pacing into rules with `remember`. A rule from one review stays tentative: it is used once a review of another video shows the same, when the agent restates it with `replaces`, or when you ask outright to remember it or keep it in the app. Before the next edit the agent calls `profile` with the video's purpose and gets the typed defaults, the length, and at most five rules for that platform; it merges rules when there are more. `render` applies the setting defaults, and `index_video` applies the spellings, also to videos indexed before.

These rules come from a simulated-user evaluation in [`eval/`](eval/): typed defaults stopped repeated settings edits after one review, while rules inferred from single edits piled up, often specific to one talk.

Preferences and the review log stay on your Mac in `~/Library/Application Support/vidx` (set `VIDX_DATA` to move them). The agent sees only what these tools return.

## Command line

The same tools as commands:

```bash
vidx app
vidx index talk.mp4 --names "Ada Lovelace" "Analytical Engine"
vidx search talk.mp4 "the engine could compose music"
vidx frames talk.mp4 62.5 140.2 --out stills
vidx plan talk.mp4 '[[62.5, 80], [140.2, 151]]' --target 30
vidx render talk.mp4 '[[62.31, 80.12], [140.05, 151.4]]' clip.mp4 --size 1080x1920 --focus 0.4 0.5 \
  --end-card "Ada Lovelace" "Notes on the Analytical Engine" --length 31 --purpose "LinkedIn reel"
vidx check clip.mp4
vidx review clip.mp4
vidx feedback clip.mp4
vidx profile --purpose "LinkedIn reel"
vidx remember "Keep the audience's laughter after a punchline" --purpose "LinkedIn reel"
vidx forget r3
```

Indexes and render records are kept in `~/.cache/vidx` (set `VIDX_CACHE` to move them). An index belongs to one file path, size and modification time; editing or moving the video makes vidx index it again.

## Optional cloud check

Local transcription gets most words right but sometimes mishears a term both times it listens, and a caption then shows the wrong word. vidx can ask a cloud speech model about the doubtful stretches only. Point it at any OpenAI-compatible chat endpoint whose model accepts audio input:

```bash
claude mcp add --env VIDX_CLOUD_BASE_URL=https://api.example.com/v1 \
  --env VIDX_CLOUD_API_KEY=your-key --env VIDX_CLOUD_MODEL=your-audio-model \
  --transport stdio --scope user vidx -- vidx mcp
```

With these set, `index_video` runs a second local transcription with shifted chunks and no word timing. Where the two transcriptions disagree, it sends that stretch with a second of context to the cloud model and keeps the version the cloud model hears. Words Whisper was unsure of that are not dictionary words get a listen too. The names you pass go with each clip as a spelling hint. Nothing else leaves the Mac, and `index_video` reports how many seconds of audio it sent. In our tests that was 0 to 4% of a talk's audio, and 16% of a panel with several speakers. `check_video` uses the same model for a second opinion on each caption it flags. `VIDX_CLOUD_EXTRA` takes JSON to merge into every request, for provider-specific options.

## How it works

- **Transcription.** Whisper large-v3-turbo on MLX, in 60-second chunks that end at the quietest point nearby, with greedy decoding that does not condition on the previous text. Against the human transcripts of two TED talks (14 and 20 minutes), word error rate was 3.4% and 5.3%. Whisper's default decoding, which conditions on earlier text and retries at higher temperature, gave 4.9% and 13.9% because of repeated-phrase loops, and took about three times as long. On an M5 Mac, a 5-minute talk indexes in 30 seconds and a 14-minute talk in 72 seconds with the second transcription. Shot detection runs on the CPU at the same time.
- **Cut points.** Whisper's word times often end before the sound does. On three talks a word's sound ran on past Whisper's end by a median of 0.09 to 0.17 s, and by 0.22 to 0.30 s for one word in ten, so a cut placed at Whisper's word end clips the word ("capacities" plays as "capacity"). vidx reads from the sound level where each word's sound starts and ends, and stores the quietest 10 ms point of every gap between words. `plan_cuts` keeps edges outside the words' sound and never past those quiet points, also when it trims pauses to fit a target length, and `render` and `check_video` report any edge that still clips a word.
- **Captions.** Cues come from the word timings of each cut and break at sentence ends, pauses and 3 seconds of speech. Each cut is rendered as a whole number of frames, so sound and picture stay together across the joins.
- **Caption check.** Apple Vision reads the lower part of the picture ten times a second, and Whisper transcribes the rendered file's own sound. A line is flagged when its words differ from the speech while it is on screen, or when it stays past a visual cut after its words have ended. With the cloud check on, each flagged line gets a second listen, and a vote among OCR, Whisper and the cloud model separates caption errors from OCR misreads.

## Limitations

- English speech only.
- Apple silicon only.
- Straight cuts only: no transitions, music or speaker labels yet, and titles only as an end card.

## License

Apache-2.0
