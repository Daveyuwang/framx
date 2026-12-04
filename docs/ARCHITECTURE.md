# How framx is built

framx splits video editing between an agent and a bench. The agent (Claude Code, Codex or any MCP client) makes every editorial choice: which words play, which shots, where the music sits. framx does the parts an agent would otherwise script for itself on every edit, and gets wrong in ways it cannot hear: it shows the material, renders an edit exactly, and measures the result. A person reviews the result, and framx keeps what they choose to remember for the next edit.

```mermaid
flowchart LR
    U([User: material and a brief]) --> A[Agent<br/>Claude Code or Codex]

    subgraph bench [framx on the Mac]
        direction TB
        P["Perceive<br/>index.py: Whisper on MLX, word sound edges, quiet points,<br/>shots + Apple Vision tags; sound.py: music beats and bars"]
        PL["Plan<br/>edit.py: cuts into pauses, fit a length<br/>snap: beats, bars, shots"]
        R["Render<br/>timeline.py: one JSON edit, frame-exact<br/>render.py: ffmpeg graph; sound.py: 48 kHz mix, R128"]
        C{"Check<br/>capcheck.py: Vision OCR vs Whisper vs Apple speech<br/>framing, clipped words, loudness, beats"}
        P --> PL --> R --> C
    end

    A <-->|MCP tools| bench
    C -- NOT READY: what to fix --> A
    C -- READY --> V[Review in the app<br/>clips, words, music, text]
    V --> F["Memory<br/>feedback.py: edit cost, typed defaults,<br/>rules, reference cuts, spellings"]
    F -- profile for the next brief --> A
    C -. problems agents keep leaving .-> L[lessons.py]
```

## Where things run

| Part | What it is | Runs on |
|---|---|---|
| Index, plan, render, check, memory (`src/framx/*.py`, about 14,600 lines) | Python 3.12, numpy, PyYAML, the static ffmpeg from imageio-ffmpeg, PySceneDetect | the Mac's CPU |
| Speech recognition (`index.py`) | Whisper large-v3-turbo at 8 bit on MLX (one Mac-wide lock across processes) | the Mac's GPU |
| Helpers in Swift (`*.swift`) | OCR, shot tags, subject tracking, a second listener (Apple's SpeechTranscriber) and word breaks for Chinese and Japanese captions, compiled on first use | Apple Vision, Speech and NaturalLanguage frameworks, macOS 26 |
| MCP server (`server.py`, `mcp_*.py`, `jobs.py`, `interact.py`) and CLI (`cli.py`, `init.py`, `doctor.py`) | the same 21 tools (22 with the generator), over stdio or loopback Streamable HTTP, with capability-negotiated MCP Tasks, Elicitation, Skills resources and a review card | local |
| The app (`app.py`, `runs.py`, `review.py`, `ui/`) | a web server on 127.0.0.1 and static pages with no build step; it runs Claude Code, Codex, OpenCode or DeepSeek Harness headless and streams its steps | local, in the browser |
| Plugins (`plugins/`) | a modular `framx` skill (`SKILL.md` + `references/*.md`) and MCP launcher for Claude Code, Codex and Antigravity | the agent |
| Optional generator (`generate.py`) | a generation API over plain HTTP (tested: Volcengine Ark's Seedream and Seedance), sent the agent's prompt and, for a shot, the picture to start from; results saved with a `.made.json` record, within limits in pictures and seconds | off by default |
| Optional cloud listener (`cloud.py`) | any OpenAI-compatible endpoint with audio input, sent only short clips: where two local transcriptions disagree, unsure words not in the dictionary, and captions the check flags, with the names given to `index_video` | off by default |

framx itself sends nothing off the Mac unless the user sets up the cloud listener or the generator, and `index_video` and `check_video` report how many seconds of audio they sent. What its tools return, such as transcripts and frames, goes to the agent's model provider like any other tool result.

## Decisions and the evidence behind them

### The agent writes a timeline; framx renders it

An agent can write ffmpeg commands, but it cannot hear the result, so it has to get frame rounding, word ends and music levels right by arithmetic: a cut placed at Whisper's word end clips the word, since on three talks Whisper's word ends ran early by a median of 0.09 to 0.17 s. So the agent writes one declarative timeline (clips, stills, titles, transitions, overlays, music with `under` in dB below the voices) and framx turns it into a single ffmpeg filter graph for the picture while mixing all sound itself at 48 kHz. Every clip is a whole number of frames, each ends on the frame nearest its exact running time so rounding never accumulates, and its sound starts on the matching sample. Clips that pick up the same file where the one before stopped, as when a passage is split to frame each part, are mixed as one stretch of sound, so the seam is inaudible.

`dry_run` checks a timeline and reports what would play, to the frame, before anything renders. In the agent benchmark ([`eval/runs/AGENTS.md`](../eval/runs/AGENTS.md)), Claude Code without framx also cut a montage on the beat, and the check found no clipped word in its clips (it flagged one in 2 of 8 framx clips in each round), but it left a caption on screen past a cut 4 times and its spoken clips ranged from -13.9 to -16.4 LUFS, against none and -14.0 to -14.6 with framx.

### Whisper at 8 bit with the encoder reused, and no batching

The audio encoder is most of the work: 26 of 40 seconds in a profile of a 14-minute talk, half of it because mlx-whisper encodes each 30-second window twice (once to decode, once to align word times). framx keeps the last encoding and reuses it: 27 s of transcription instead of 37 s on that talk, with the same words and times. 8-bit weights keep the accuracy of 16 bit (3.40% and 5.28% WER on the two TED talks, against 3.40% and 5.22%) and its word times (0.4% move over 50 ms) and cut peak memory from 2.1 GB to 1.5 GB; with both, indexing the 14-minute talk took 37 s instead of 56 s. Batching eight windows saved 12% on the 20-minute talk for 900 MB more memory, so framx does not batch. Details: [`eval/runs/ASR.md`](../eval/runs/ASR.md). Greedy decoding without the previous text avoided Whisper's repeated-phrase loops: 5.3% WER on the harder talk against 13.9% with mlx-whisper's default decoding, at a third of the time, measured before these reports (noted in `index.py`).

### Captions are checked by a vote of three different readers, not by a model judge

`check_video` reads the burned-in captions with Apple Vision OCR, transcribes the file's own sound with Whisper, and when a caption's words differ plays that stretch to a model of another family (Apple's SpeechTranscriber on the Mac, or the cloud listener). The vote separates real caption errors from OCR misreads and near spellings. On 12 clean edits of real recordings, NOT READY verdicts fell from 8 to 3 once the second listener voted, and each of the 3 holds a real error in framx's own transcript ([`eval/runs/CHECK.md`](../eval/runs/CHECK.md)). Alongside the vote, timing, sound and language checks took the check from 12 to 30 of 30 defects put into made clips, 13 of them in captions, with no false alarm on 10 clean clips; those thresholds were set on the same cases.

In an AgenticVBench pilot, the benchmark's own multimodal LLM judges missed most caption errors: of about 11 outputs with verified wrong caption words, the judge penalised 2, and re-judging the same file did not always repeat the verdict ([`eval/runs/AGENTS.md`](../eval/runs/AGENTS.md#earlier-agenticvbench-pilot)). A check that decides by fixed rules over three transcriptions, and that an agent can act on finding by finding, is what makes "hand over only when READY" workable. Its limits show in the agent benchmark: false framing and seam flags failed 14 of the framx arm's 24 checks and left 3 of 8 runs at NOT READY until they were fixed, and an agent can pass disputed words to `index_video` as names, which the check then accepts as written without listening again.

### Memory is typed, needs evidence, and asks once

Rules inferred as free text from every review piled up to 29 to 36 and contradicted each other, and a free-text baseline (CIPHER) once planned a 27-minute "clip". framx keeps settings and the length as typed defaults per platform, holds a rule inferred from one review as tentative until another video supports it, and asks the user once per platform what clips should keep and how long they should be. Typed defaults and rules that need a second video cut a simulated user's total edit cost by 37% against no memory over two task orders; asking once brought planned lengths to 12% off the target on average after each platform's first round, in one task order, but did not cut edit cost further. Two attempts to infer content taste from edits (sentence types, rule scoring) did no better, each taught the planner a rule opposite to the user's taste, and both were removed. The simulated user: [`eval/simusers.py`](../eval/simusers.py).

### framx picks no passage

Nothing in the bench picks a passage; the skill and the tool descriptions tell the agent what each measurement means and when a clip is ready. framx does set defaults the agent can override: cuts widen to whole sentences, music sits 18 dB under the voices, and captions are heavy white type in up to two rows with the spoken word in yellow, placed clear of the platforms' buttons in a 9:16 frame. Agents lean on what the tools show them, so these choices shape the result: in the first benchmark round, 5 of 7 captioned clips copied the boxed caption from the `render` tool's example, and after the example changed, none used a box and 5 of 7 kept the default look. That default, one light style for every word, then lost most of the visual reviews to agents that styled their own captions, so the default became the look that won, and the `render` tool now describes what `caption_style` can change and suggests key words instead of telling the agent to leave the look alone.

## Reading the code

| File | Lines | Start here for |
|---|---|---|
| `server.py`, `mcp_*.py`, `jobs.py`, `interact.py` | 1951 | the MCP tool surface, Tasks, Elicitation, Skills and review card |
| `init.py`, `doctor.py`, `skill.py` | 1100 | multi-harness setup, verification and skill bundling |
| `timeline.py` | 810 | what a timeline may say, how times become frames, which clips play their sound on |
| `render.py` | 1305 | the filter graph, captions, flash-frame checks, render records |
| `sound.py` | 573 | the mix, ducking, loudness, beats, bars and song parts |
| `index.py` | 1044 | transcription, sound edges, shots, other languages |
| `edit.py` | 689 | sentences, search, `plan_cuts`, caption lines |
| `capcheck.py` | 1075 | the release check |
| `export.py` | 489 | the edit as a Final Cut Pro, Resolve or Premiere project |
| `feedback.py` | 1542 | edit cost, preferences, rules, references |
| `runs.py`, `app.py`, `review.py` | 2227 | the app: agent runs, HTTP, review saves |
| `ui/` | about 4,300 with CSS and HTML | the editor, no build step |
