# Timelines, Framing, Overlays and Sound

Use `video` and `cuts` (with optional `audio`) for parts of one recording back to back. Use a `timeline` object for everything else: clips from several files, stills, held frames, title cards, speed changes, transitions, overlays, music and sound mixing.

## Framing and backgrounds

- **Following the subject:** When wide footage of people has to fill a tall frame, give the clip `"focus": "follow"` so the crop tracks the subject shot by shot (and widens onto `background` when action is too wide).
- **Two-person splits:** For two people apart (such as a panel), pass two points `"focus": [[x1, y1], [x2, y2]]` to stack two crops in a tall or square frame, or place them side by side in a wide frame. Use `zoom` to tighten each crop.
- **Custom backgrounds:** Give a clip (or the whole timeline) `"background"` as `#RRGGBB`, `"blur"`, or the path of a card image you made. It fills the frame around `"fit": "pad"` or a follow crop that widened (black by default).
- **Looks and filters:** Put colour grading in a clip's `look` or `filters`. A clip's `filters` run on its own picture before fitting to the output frame.

## Speech without moving video

- Speech with no picture of its own (a reading, a podcast, a voice over a plain card) still needs something to watch, and `check_video` flags a still picture under voice.
- Draw the voice as it plays with `{"waveform": "voices", "box": [0.1, 0.52, 0.8, 0.14]}`. Keep the waveform clear of captions.

## Overlays and audio

Image, video and waveform overlays use `"box": [x, y, width, height]`. Measure from the top left. Divide pixel x and width by the output width, and pixel y and height by the output height. The example above starts 10% from the left and 52% from the top and covers 80% of the output width and 14% of its height.

- **Transparent graphics:** For overlays that need transparency, use PNG, GIF, or a ProRes 4444 or QuickTime Animation `.mov` (not `.webm`). Look at a frame of any graphic you generate before putting it in the timeline.
- **Keep text clear of captions:** `render` reports text overlays or waveforms that cover captions.
- **Music levels:** You cannot hear the audio, so set music by `"under"` (dB under the voices: 18 is a quiet bed, 10 is present) and `"duck": true` to let it rise between spoken passages.
- **Beat snapping:** Set `"snap": "beats"` or `"bars"` on the timeline so framx places every cut cleanly on the first music track's grid; use the `snap` tool to align individual timestamps such as overlay starts.
- **Multiple candidates:** When the user asks for several options from one recording, render each candidate to its own file from a different part of the video and run `check_video` on each.
- **Dry run:** Call `render` with `dry_run=true` to verify exact frame counts, timings and warnings before encoding.
