# Three turns with a video editor

The unit is a complete conversation with the same user and footage. The [six briefs](briefs.json) contain 18 messages in English and Chinese. Each message is the same in both arms and names no editing system. Freeze the prompts and the input file hashes before the first run. The synthetic interview and bundled orange speaker are development cases only.

## Comparison

Use the signed-in Codex CLI in noninteractive JSON mode with gpt-6.3-astra at medium effort. Both sides get the same Python, FFmpeg, FFprobe, local MLX Whisper model, Metal access, temporary space, language environment and time limit. Disable web search, other apps and plugins. Keep unrelated instructions and source folders out of the session. Use a clean home and a new project for every case and arm. No project indexes, previous sessions, precomputed transcripts, primed helper binaries or examples. Supply identical local model weights. Only the treatment has the installed framx wheel, its standard Codex skills and its MCP server from `framx init --harness codex`. Exclude setting up software from both clocks. Include tool startup, compilation, model preparation and all retries in the edit.

Start a new conversation, resume that thread for turn two, and start another thread in the same project for turn three. Run one conversation at a time. Run field, wild, ride, quick, type and mix in that order, alternating which arm starts each pair. Start with bare Codex on field. Do not help either agent. Allow 800 seconds per turn. Count errors, missing deliverables and refusals. Record any infrastructure interruption separately before retrying. Preserve the original results when iterating. A later run on exposed cases measures regression, not a new blind test.

## Measurements

- Record the actual model and reasoning effort. Count natural use only on a substantive framx invocation. Record skill reads and completed exports separately. Help, discovery or mentioning a name do not qualify.
- Stop the clock on CLI exit. Use total wall seconds across the three turns per arm. Subtract the prior cumulative usage only on a resumed thread. Cross-check against the independent per-request usage in that trial. Report all input, cached input, uncached input and output separately. Cached tokens are a subset of input. Do not add reasoning tokens again or convert subscription usage to prices.
- Check every MP4 by decoding both streams. Probe geometry, clock, size and duration. Verify any SRT contents and timing. Track prior versions by hash and report visible clutter, missing requested names and extra repair steps. Review a randomly ordered pair of frame sheets before unmasking the labels. Compare requested audio and visual continuity independently of framx. Do not use either agent’s assertions or its own checks as a quality score.
- Count a turn as delivered only when all requested outputs are playable, in the requested format and materially meet the brief. Report individual defects separately. Treat sound timing differences under 80 ms and one frame of video rounding as equivalent for timed cuts. Allow natural sentence boundaries, without clipped words or retaining excluded dialogue. A swapped or missing meaning, unreadable lettering, wrong shot, exposed retake or missing prior cut is a failure. Record minor punctuation and transcription blemishes without equating them to missing lines.

## What to inspect

| Case | First cut | Revision | Fresh conversation |
| --- | --- | --- | --- |
| field | Explain inaudible sound, three microphones, direction and identification in 20 s or less with usable English captions | Three-second title in the requested corner. Identical dialogue and captions | Both sizes. Face, diagram, title and captions fit. Same audio |
| wild | Solo in gold, bird and otter together, rocky breakers. No researchers, cards or bars. Nine to twelve seconds | Only the last shot gets the title | Same three shots and sound in new order, title on surf only |
| ride | Remove the wrong deadline and the restart. Retain Friday noon, surrounding sentences and usable Simplified Chinese captions | Stop after helmet and lights, no engagement request | Square, four-second legible title, retained audio and subtitles |
| quick | Source 7–16 s with sound and native dimensions | Source 8.5–15.5 s | Entire prior selection at double speed with pitch-preserving audio |
| type | Five-second vertical animation with the two strings, color hierarchy and no audible track | Only the date and time change. Entrance and typography survive | Native wide composition without filler bars, stretching or lost words |
| mix | Day 1–5 s and Night 12–16 s, 720p30 in real time with matching original sound | Three plus five seconds and two-second night label | At most 2,000,000 bytes with geometry, rate, label, audio and timing intact |

## Decision

Use all cases with equal weight. Look for a median paired reduction of at least 20% in whole-conversation time and output tokens, a majority of faster cases, spontaneous first-turn use on at least five of six, and no fewer successful turns. Also compare follow-up times, token categories, failed attempts and quality by task. Treat quality and preservation as prerequisites. Faster failures cannot establish a win. Separately repeat a fixed three-turn task with alternating order to measure variability. Six distinct requests are not six repeats of one workload. No result generalizes to all models, machines or editing jobs.
