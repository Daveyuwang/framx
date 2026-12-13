# Timeline reference

[Editing guide](README.md) · [CLI and MCP tools](tools.md) · [Export to another editor](README.md#export-to-another-editor)

A timeline describes one edit as JSON. The `video` array plays in order. Source trims use seconds in the original file. Overlay times and audio placement use seconds in the output. framx rounds each clip boundary to an output frame and places the audio at the corresponding sample.

## Render a first timeline

Save this as `edit.json`. It makes a two-second opening card at 30 fps and needs no source files.

```json
{
  "size": "1280x720",
  "fps": 30,
  "captions": false,
  "video": [
    {"title": ["Notes on the Analytical Engine"], "duration": 2, "background": "#252040"}
  ]
}
```

```bash
framx timeline edit.json card.mp4 --dry-run
framx timeline edit.json card.mp4
```

The dry run reports the title at 0.00–2.00 seconds. The second command writes all 60 frames to `card.mp4`. Over MCP, pass the same object as the `timeline` argument to `render`.

## Combine footage, graphics and music

Replace the paths with your own files and index the spoken source for captions. This edit cuts from a speaker to a silent close-up, holds a diagram, then closes on a title. The music rises between spoken passages.

```json
{
  "size": "1080x1920",
  "fps": 30,
  "captions": true,
  "loudness": -14,
  "fade_out": 0.5,
  "video": [
    {"source": "/videos/talk.mp4", "in": 62.31, "out": 80.12},
    {"source": "/videos/broll.mp4", "in": 4, "out": 6.5, "mute": true,
     "zoom": [1, 1.15], "transition": {"type": "fade", "duration": 0.5}},
    {"image": "/pictures/chart.png", "duration": 3, "fit": "pad"},
    {"title": ["Ada Lovelace", "Notes on the Analytical Engine"], "duration": 2.5}
  ],
  "overlays": [
    {"text": "London, 1843", "start": 0.5, "end": 3, "position": "top"},
    {"image": "/pictures/logo.png", "start": 0, "end": 20, "box": [0.74, 0.04, 0.22, 0.12]}
  ],
  "audio": [
    {"source": "/music/bed.mp3", "in": 12.4, "under": 18, "duck": true, "fade_out": 2}
  ]
}
```

### Clips and framing

| Field | Behavior |
| --- | --- |
| `source`, `in`, `out` | Trim a source clip. Use `speed` (0.1 to 10), `reverse`, `gain` or `mute` on the clip. |
| `at`, `duration` | Hold the source frame at `at`. A still uses `image` and `duration`. A card uses `title` or `color` and `duration`. |
| `transition` | Apply a transition from the preceding clip with a type and a duration in seconds. |
| `fit`, `background` | Crop to fill, pad to show the whole frame, or add a blurred fill. A padded or widened picture can sit on a color, still image or blurred background. |
| `focus`, `zoom` | Choose an `[x, y]` focus point, or use `"follow"` to track the subject. Two points create stacked crops in a tall or square frame and side-by-side crops in a wide one. |
| `look`, `filters` | Adjust brightness, contrast, saturation or gamma, or run FFmpeg filters on the clip before fitting it to the frame. Excess frames are trimmed. Short output holds the final frame. |
| `sequence` | Read numbered PNG or WebP files with a pattern, first number, count and frame rate. Export produces a ProRes 4444 MOV with alpha. |

For example, `"sequence": {"pattern": "/graphics/frame-%04d.png", "start_number": 0, "count": 360, "fps": "30000/1001"}` reads frames 0000 through 0359. Use consistent dimensions and pixel format. Image sequences can also serve as overlays.

### Overlays and captions

An overlay’s `start` is inclusive and its `end` exclusive. For a media overlay, `box` gives fractional `[x, y, width, height]` measured from the output’s top-left corner. `"fit": "contain"` shows the whole image, and `"fit": "cover"` fills the box. Media filters run before scaling. Transparent assets, including VP8/VP9 WebM with alpha, retain their transparency.

- **Blend and opacity.** An image, video or sequence overlay supports `normal`, `multiply`, `screen` and `add`. Additive blending clips each summed SDR channel at its maximum. Source alpha, `opacity` and `fade` control the strength.
- **Moving boxes.** A media overlay's `box` can be `{"from": [x, y, width, height], "to": [x, y, width, height], "ease": "ease_out", "during": [2, 3.5]}`. The overlay stays at `from` until `during` starts, reaches `to` on the last frame of the move, and is placed frame by frame between them. `ease` is `linear` (the default), `ease_out` or `ease_in_out`. `during` is in output seconds and defaults to the overlay's span. With `"fit": "cover"`, `from` and `to` need the same size. Export keys the move on every frame in the FCPXML and keeps it in the OTIO clip's `framx` metadata.
- **Above the captions.** `"above_captions": true` draws an image, video or sequence overlay over text overlays, captions and the `caption_file`. Within each group, list order sets the stacking. Editing apps draw captions over every picture, so the export notes name such an overlay.
- **Loop and speed.** A video or sequence overlay can repeat from its `in` with `"loop": true` and play at a `speed` from 0.25 to 4. Either requires the overlay to stay muted, as overlays are unless they set `"mute": false`. Put the sound on an audio track, which also takes `loop` and `speed`. A video looped from a later `in` keeps one pass in memory, so framx refuses a pass of more than about 2 GB of frames. Cut that part into its own file and loop it from its start.
- **Text and waveforms.** Text at `bottom` sits above framx captions. A `waveform` of `"voices"` draws the clips’ sound and narration, while `"mix"` includes music. Use a `box` to keep it clear of the captions.
- **Caption styling.** `caption_style` accepts `font`, relative `size`, `color`, `background`, `position`, `area`, `keywords` and `highlight`. The default uses up to two rows. Highlight a few key phrases or set `highlight` to `false`.
- **Subtitles.** Use `subtitles` for lines you supply, including translations of dialogue outside the recording’s main language. Give each line `start`, `end` and `text` in output time.
- **Custom ASS captions.** Use the timed `.words.json` to author karaoke or bilingual captions. Set `caption_file` to an ASS script whose PlayResX and PlayResY match the output, using installed fonts. Lines in style `Caption` enter the SRT and speech check. Other styles are graphics. Supplying the file disables automatic captions unless `captions` is explicitly true.

### Music and sound

`under` sets a music track’s loudness in decibels below speech, 18 dB by default unless a saved preference applies. `duck` lets music rise between voices. Set `gain` for a manual level. To carry a voice across a cutaway, mute its picture clip and add its source as a separate audio track. Start the track where the clip's out point plays (the clip's start plus (out - in) / speed) with `in` at the out point: the clip's sound crossfades into the track over 5 ms, with no gap and nothing heard twice.

Use audio `start`, `in` and `speed` (0.25 to 4) to place or retime tracks. FFmpeg audio `filters` run after speed and looping and before gain and ducking. For a timing-changing effect that needs new word times or beat positions, process the file first and index or analyze the result.

Set timeline `snap` to `"beats"` or `"bars"` to align cuts with the first music track. framx moves a cut by at most half a beat. The final mix targets `loudness` (default −14 LUFS) and limits peaks before AAC encoding.

## Add graphics rendered with code

Draw the frames with any tool and save them as numbered PNG or WebP files, one still image per frame, all with the same size and pixel format. Frames drawn at the timeline’s rate map one to one onto output frames. Keep an alpha channel where the picture underneath should show. This timeline opens on a full-frame chart, then cuts to the speaker. A transparent label slides up over the footage, repeats its 30 frames until it ends and sits above the captions, which come from the talk’s index.

```json
{
  "size": "1080x1920",
  "fps": 30,
  "captions": true,
  "video": [
    {"sequence": {"pattern": "/graphics/chart-%04d.png", "count": 150, "fps": 30}},
    {"source": "/videos/talk.mp4", "in": 62.31, "out": 72.31}
  ],
  "overlays": [
    {"sequence": {"pattern": "/graphics/label-%04d.png", "count": 30, "fps": 30},
     "start": 5.5, "end": 15, "loop": true, "above_captions": true,
     "box": {"from": [0.05, 0.8, 0.5, 0.08], "to": [0.05, 0.62, 0.5, 0.08], "ease": "ease_out", "during": [5.5, 6.2]}}
  ]
}
```

framx reads every numbered frame before it renders, so a missing file stops the render and names its path. Read where a graphic sits with `framx frames clip.mp4 6 --grid`, which labels a line every 0.1 of the width and height in the fractions `box` uses. In a `material` folder, record how the frames were made in one file named after the pattern, such as `chart-%04d.png.made.json`.

## Preview a frame range

For two changed titles at seconds 1 and 58 of a 10 fps timeline, the Python render result can contain `changed.ranges = [[10, 20], [580, 590]]`. Each interval includes the first frame and excludes the end. The older `changed.frames` field still covers `[10, 590]`. These ranges predict where the timeline can affect the render. [Compare the deliveries](tools.md#compare-two-deliveries) to check the encoded result.

For an edit at least eight seconds long, use a fresh path to preview a local change. At 30 fps this renders seconds 6 through 8, including frame 180 and ending before frame 240.

```bash
framx timeline longer-edit.json preview.mp4 --preview-frames 180 240
```

An MCP `render` takes the same interval as `preview_frames: [180, 240]`. MP4 is suitable for playback. MOV stores lossless H.264 4:2:0 frames and 48 kHz float PCM for comparisons. Use a full render for delivery.

A render or dry run to a file framx rendered before names the output frames that may differ from that render, such as `frames [90, 105) of 120 (3.00-3.50 s) changed since the last render to this path`. If that render took 20 seconds or more and the change covers less than a fifth of the edit, the line ends with the `preview_frames` call for those frames. A dry run of an edit of 60 seconds or more to a new file says how to preview a part before the first full render.
