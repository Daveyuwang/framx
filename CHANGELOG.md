# Changelog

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
