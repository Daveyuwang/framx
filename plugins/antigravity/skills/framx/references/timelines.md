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

Code-rendered graphics can go straight on the video track or in an overlay. Use `"sequence": {"pattern": "/absolute/chart-%04d.png", "start_number": 0, "count": 360, "fps": 30}`. Use PNG or WebP with consistent dimensions and pixel format. The count includes the first frame. For fractional rates use a string such as `"30000/1001"`. Transparent pixels show the layer underneath. Export includes a ProRes 4444 MOV with alpha for the editing app.

To inspect a change in a long edit, give `render` a fresh output path and `preview_frames: [start, end]` in output frames. Start is inclusive and end is exclusive. For example, `[180, 240]` at 30 fps previews seconds 6 through 8. The preview uses the timeline's caption, transition and audio clocks. A first preview with sound can require the full mix. Use MP4 for playback in QuickTime or the review app. Use MOV for FFmpeg comparisons of lossless frames and float PCM. Use a full render for delivery.

Image, video and waveform overlays use `"box": [x, y, width, height]`. Measure from the top left. Divide pixel x and width by the output width, and pixel y and height by the output height. The example above starts 10% from the left and 52% from the top and covers 80% of the output width and 14% of its height.

- **Reading positions:** Call `frames` with `grid: true` to see a line every 0.1 of the width and height, labelled in these fractions. On a 9:16 video, `grid: "instagram-reels"` also outlines the safe zone Meta publishes for Reels ads.
- **Transparent graphics:** PNG, GIF, VP8/VP9 WebM with alpha, and ProRes 4444 or QuickTime Animation MOV retain transparency over the clips below.
- **Media overlays:** The default `"fit": "contain"` fits the whole graphic inside its box. Use `"fit": "cover"` for a centered crop that fills the box. Apply an FFmpeg filter chain to the original overlay picture before fitting, for example `"filters": "colorkey=0x00ff00:0.15:0.05"` for a green screen.
- Use `"blend": "multiply"` on an image, video or sequence overlay to darken the picture below, or `"blend": "screen"` to lighten it. Use `"blend": "add"` for light effects. It adds each SDR colour channel and clips at its maximum before applying opacity. The default is `"normal"`. Source alpha, `opacity` and `fade` control the strength.
- **Moving overlays:** To move or resize a media overlay, give `"box": {"from": [0.05, 0.7, 0.3, 0.2], "to": [0.6, 0.1, 0.3, 0.2], "ease": "ease_out", "during": [2, 3.5]}`. It stays at `from` until `during` starts, is at `to` from its end on, and eases between them frame by frame. `ease` is `"linear"` (the default), `"ease_out"` or `"ease_in_out"`. `during` is in output seconds and defaults to the overlay's span. With `"fit": "cover"`, give `from` and `to` the same size.
- **Above the captions:** `"above_captions": true` draws an image, video or sequence overlay over text overlays, captions and the `caption_file`. List order still stacks the overlays within each group.
- **Loop and speed:** A video or sequence overlay takes `"loop": true` to play again from its `in` until the overlay ends, and `"speed"` from `0.25` to `4`. Either needs `"mute": true`: put its sound on an audio track, which takes `speed` and `loop` too. A video looped from a later `in` keeps one pass in memory, so a long pass of a large video is refused: cut that part into its own file and loop it from its start.
- **Keep text clear of captions:** `render` reports text overlays or waveforms that cover captions.
- **Audio effects:** Each audio track takes a playback speed from `0.25` to `4`. Its `filters` chain runs over the sped-up or looped sound before gain and ducking, for example `"filters": "highpass=f=80"`. The track ends at its timeline boundary.
- Use `start`, `in` and `speed` to retime indexed speech or snap cuts to retimed music. Simple chains of `volume`, `pan`, `afade`, `acompressor`, `anull` and EQ (`highpass`, `lowpass`, `equalizer`, `bass`, `treble` with default block size) keep source word and beat times. For other chains, apply the filters to a new file and use that file as the source. Index it for word times or use it as the first music track for beat snapping.
- **Music levels:** You cannot hear the audio, so set music by `"under"` (dB under the voices: 18 is a quiet bed, 10 is present) and `"duck": true` to let it rise between spoken passages.
- **Beat snapping:** Set `"snap": "beats"` or `"bars"` on the timeline so framx places every cut cleanly on the first music track's grid; use the `snap` tool to align individual timestamps such as overlay starts.
- **Cutting on action:** `snap` with `to: "action"` moves a time to the nearest action peak of an indexed video, the moment things move most. The `shots` list gives each shot's strongest peak.
- **Multiple candidates:** When the user asks for several options from one recording, render each candidate to its own file from a different part of the video and run `check_video` on each.
- **Dry run:** Call `render` with `dry_run=true` to verify exact frame counts, timings and warnings before encoding.
