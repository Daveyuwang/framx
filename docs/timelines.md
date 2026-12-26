# Timelines

[Edit in chat](agent-workflow.md) | [Edit in Studio](README.md) | [CLI and MCP tools](tools.md)

A timeline is one edit written as JSON. Clips in `video` play in order, `overlays` lie on top, and `audio` adds music, narration and effects.

Two clocks matter. `in` and `out` count in the **source file**. `start` and `end` count in the **finished movie**. framx rounds every cut to a frame.

## Render a first timeline

Save this as `edit.json`. It needs no footage.

```json
{
  "size": "1280x720",
  "fps": 30,
  "video": [
    {"title": ["Notes on the Analytical Engine"], "duration": 2, "background": "#252040"}
  ]
}
```

```bash
framx timeline edit.json card.mp4 --dry-run
framx timeline edit.json card.mp4
```

The dry run prints what plays when, without rendering. In MCP, pass the object as `timeline` to `edit_video`.

## A complete example

This edit cuts from a speaker to a silent close-up, holds a chart and ends on a title. The music rises when nobody speaks.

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

## Clips

Each item in `video` shows one of these.

| Kind | Fields |
| --- | --- |
| Footage | `source`, `in`, `out` |
| Held frame | `source`, `at`, `duration` |
| Picture | `image`, `duration`. HEIC works too. |
| Title or plain colour | `title` (up to 4 lines) or `color`, with `duration` |
| Image sequence | `sequence`: `{"pattern": "/graphics/frame-%04d.png", "start_number": 0, "count": 360, "fps": "30000/1001"}` |

### Timing and sound

| Field | What it does |
| --- | --- |
| `speed` | Plays from 0.1 to 100 times as fast. |
| `smooth` | Draws the pictures that slow footage lacks. |
| `reverse` | Plays backward. |
| `transition` | Blends from the clip before, as in `{"type": "fade", "duration": 0.5}`. |
| `mute`, `gain` | Silences the clip, or changes its level in decibels. |
| `mute_at` | Silences `[[start, end]]` in seconds of the file. It follows trims and speed changes. |
| `j_cut`, `l_cut` | Starts the clip’s sound before its picture, or carries it under the next one. [More](#sound-that-follows-the-picture) |

### Framing

| Field | What it does |
| --- | --- |
| `fit` | `crop` fills the frame, `pad` shows everything, `blur` adds a soft background. `auto` crops, but keeps slides and products on a plain background whole. |
| `background` | A colour, a picture or `blur`, behind anything that does not fill the frame. |
| `focus` | A point `[x, y]` to keep in view, or `"follow"` for the subject. Two points stack two crops. |
| `zoom` | From one size to another over the clip, as in `[1, 1.15]`. |
| `camera` | A planned move across the picture. [More](#camera-moves) |
| `region` | The part of the picture to use, as `[left, top, width, height]` fractions. |

In a frame much narrower than the footage, `follow` is the default. It keeps people, titles and name plates whole and shows more of the picture when a crop would cut them. In footage with several shots, it starts again at each cut.

### Picture

| Field | What it does |
| --- | --- |
| `hide` | Blurs `"faces"`, areas, or both. An area is `{"box": [0.6, 0.05, 0.35, 0.06], "in": 3, "out": 8}` in fractions and seconds of the file. On the timeline itself, `"hide": "faces"` covers every shot. [What can be missed](agent-workflow.md#blur-faces-or-part-of-the-screen) |
| `stabilize` | Steadies handheld footage. It enlarges the picture by a few percent, and up to about 25% for heavy shake. |
| `look` | Sets `brightness`, `contrast`, `saturation` and `gamma`, then applies a `lut` file. |
| `filters` | Runs FFmpeg filters before the clip is framed. |

Processing runs in this order: `hide`, `stabilize`, `filters`, `region`, then framing.

### Camera moves

```json
{
  "source": "/videos/ridge.mp4", "in": 4, "out": 10,
  "camera": {"from": [0.5, 0.78, 1.3], "to": [0.5, 0.32, 1.3], "start": 1.2, "land": 4.8, "ease": "ease_in_out"}
}
```

- `from` and `to` are `[x, y, zoom]`. `x` and `y` place the centre of the view in the picture. Zoom 1 is the largest view that fits, 4 the tightest. A view that would leave the picture is moved inside.
- `start` and `land` are seconds from the clip’s first frame. The view rests before and after.
- `ease` is `ease_in_out`, `ease_in`, `ease_out` or `linear`.
- A camera clip takes no `zoom`, `focus` or other `fit`. To move an overlay, move its `box`.

The dry run prints where the view starts and lands, how far the picture is enlarged, and how far the landing is from the next beat. A move of 2 to 4% of the frame width per second looks calm.

## Motion titles

A `motion` design turns a title into an animated opening, chapter card or end frame.

```json
{
  "title": ["Sound in orbit", "A pocket speaker"],
  "duration": 3,
  "background": "#111214",
  "motion": {"style": "orbit", "accent": "#FF602D", "label": "MONO / 01"}
}
```

| Style | Look |
| --- | --- |
| `orbit` | Turning rings |
| `wave` | A field of moving lines. `"sync": "mix"` makes it follow the soundtrack. |
| `bars` | A podcast title with a moving playhead and elapsed time. Add `"sync": "mix"` to draw the soundtrack’s waveform. |
| `stack` | Rotating layers |
| `marquee`, `ripple` | Moving type, or a quiet ripple |

The first line is the headline, and up to three more support it. Use solid `#RRGGBB` colours. The layout adapts to the frame, and the words stay editable in Studio.

For a podcast excerpt of up to 60 seconds, match the title duration to the excerpt. The coloured bars show the sound that has played. The grey bars show what comes next. Without `sync`, the bars move independently of the audio.

```json
{
  "video": [{
    "title": ["The Night Shift", "Maya Chen with Julian Park"],
    "duration": 30,
    "background": "#121823",
    "motion": {"style": "bars", "sync": "mix", "accent": "#BFF65A", "label": "FIELD NOTES / 07"}
  }],
  "audio": [{"source": "/work/interview.wav", "role": "voice"}]
}
```

## Overlays and captions

An overlay appears at `start` and is gone at `end`.

| Field | Applies to | What it does |
| --- | --- | --- |
| `text`, `position`, `size`, `color`, `background` | Text | Places a label, such as `"position": "top-left"`. |
| `style` | Text | `"lower-third"` puts a bold name above a smaller role on one dark box at bottom left. |
| `image`, `source`, `sequence` | Media | Adds a picture, a video or numbered frames. Transparency is kept. |
| `box` | Media | Places it as `[left, top, width, height]` fractions of the frame. |
| `fit` | Media | `contain` shows all of it, `cover` fills the box around `focus`. `auto` frames B-roll like a shot. |
| `region`, `filters`, `hide` | Media | Work as they do on a clip. |
| `fade`, `opacity` | Text, media | Fade in and out in seconds, and strength from 0 to 1. |
| `blend` | Media | `normal`, `multiply`, `screen` or `add`. |
| `loop`, `speed` | Muted video, sequences | Repeats from `in`, at 0.25 to 4 times the speed. |
| `mute` | Video | Video overlays are silent unless this is `false`. |
| `above_captions` | Media | Draws it over text and captions. |
| `waveform` | | Draws the sound of `"voices"` or of the whole `"mix"` in a `box`. |
| `panel` | Text | Ties a label to one view of a [split screen](agent-workflow.md#show-two-cameras-at-once). |

For a lower third, put the role on the next line or leave it out for a name alone. Both lines stay editable together in Studio. Set `position` to move them or `"background": "none"` to remove the box.

```json
{"text": "Naomi Reyes\nMarine biologist", "style": "lower-third", "start": 1, "end": 5}
```

To move an overlay, give `box` a start and an end. `ease` is `linear`, `ease_out` or `ease_in_out`.

```json
{"box": {"from": [0.05, 0.8, 0.5, 0.08], "to": [0.05, 0.62, 0.5, 0.08], "ease": "ease_out", "during": [5.5, 6.2]}}
```

When you give an edit another shape, framx [places small overlays anew](agent-workflow.md#deliver-several-sizes). An overlay whose `box` or `position` you set in the same request stays there. Emoji are not drawn in text, so add one as an image.

### Captions

`"captions": true` writes what is said. `caption_style` sets how it looks.

| Field | Values |
| --- | --- |
| `preset` | `clean`, `bold-box`, `karaoke-highlight`, `word-pop`, `bilingual-stack` |
| `font`, `size`, `color`, `background` | `size` 1 is the default of the preset. |
| `position` | One fixed height for all lines, as a fraction. Without it, captions move clear of names and scores in the picture. Stay at 0.73 or less to clear the buttons of phone apps. |
| `keywords`, `highlight` | Phrases to colour, and the colour, or `false` for none. |

- `karaoke-highlight` marks each word as it is said. `word-pop` shows one word at a time, twice as large. With `size` 1.3, `karaoke-highlight` suits TikTok and Reels.
- `bilingual-stack` puts a translation in `subtitles` below the spoken line.
- `"caption_safe": true` on a clip leaves room for captions under the whole picture.

### Subtitles

- **`subtitles`** draws lines you supply, as `{"start", "end", "text"}` items or as the path of an `.srt`, `.vtt` or `.ass` file.
- **`subtitle_tracks`** adds tracks that viewers switch on, such as `[{"source": "/work/en.srt", "language": "en"}]`. A track is hidden until `"default": true`. `"source": "speech"` uses what framx hears. The lines move with their shots.
- **`caption_file`** draws an ASS script of your own. Its `PlayResX` and `PlayResY` must match the movie. Lines in the style `Caption` count as captions and enter the SRT.

`"caption_words": "cut.words.json"` reuses the word times of an earlier render.

## Music and sound

| Field on a track | What it does |
| --- | --- |
| `role` | `music`, `voice` or `effect`. |
| `in`, `start`, `end` | Where to start in the file, and where to play in the movie. |
| `under` | Keeps the track this many decibels below speech. The default for music is 18. |
| `duck` | Lets music rise between voices. |
| `gain`, `fade_in`, `fade_out` | Sets the level by hand, and the fades. |
| `speed`, `loop`, `filters` | Retimes, repeats or processes the file. |
| `pin` | Ties an effect to a moment in the footage. |

| Field on the timeline | What it does |
| --- | --- |
| `loudness` | The target in LUFS, −14 by default. `false` keeps the levels. |
| `snap` | `"beats"` or `"bars"` moves each cut to the first music track, by half a beat at most. |
| `voice_clean` | Lowers background noise and evens out speech before the music is added. The target is then −16 LUFS. |

Music and narration keep their place in the movie when you trim a clip in the timeline. To cut a finished movie together with its music, [use `remove` or `cuts`](agent-workflow.md#cut-a-finished-movie).

### Sound that follows the picture

```json
{
  "size": "1920x1080",
  "fps": 30,
  "video": [
    {"source": "/videos/talk.mp4", "in": 2.0, "out": 6.0, "l_cut": 1.2},
    {"source": "/videos/stern.mov", "in": 14.0, "out": 19.0, "mute": true},
    {"source": "/videos/outro.mp4", "in": 3.0, "out": 7.0, "j_cut": 0.8}
  ],
  "audio": [
    {"source": "/sounds/splash.wav", "pin": {"source": "/videos/stern.mov", "at": 16.6, "sync": 0.05}},
    {"source": "/music/bed.mp3", "in": 8.0, "under": 18, "duck": true, "fade_out": 2}
  ]
}
```

- **`l_cut`** carries the first voice 1.2 seconds under the next picture. **`j_cut`** starts the last voice 0.8 seconds before its picture. Both take up to 5 seconds, on clips at normal speed.
- **`pin`** plays the splash when second 16.6 of `stern.mov` is on screen. `sync` is the moment inside the sound that should hit. `until` ends it at a later moment of the same clip.
- If you trim the first clip, the splash moves with its picture and the music stays.
- If a cut removes the pinned moment, the sound is muted and the check reports `cue_lost`.

The dry run prints where every sound plays. [Limits and refusals](../src/framx/skills/framx/references/timelines.md#jl-cuts-and-pinned-sound-cues)

## Story and alternative shots

Name the beats of a story and keep a second take next to the first.

```json
{
  "story": ["arrival", "the problem", "payoff"],
  "video": [
    {"source": "/videos/dock.mp4", "in": 2, "out": 5, "story": "arrival"},
    {"source": "/videos/rapid_wide.mp4", "in": 6, "out": 10, "story": "the problem",
     "alternative": {"source": "/videos/rapid_bow.mp4", "in": 1.5, "out": 7}},
    {"source": "/videos/calm.mp4", "in": 12, "out": 15, "story": "payoff"}
  ]
}
```

The dry run lists beats without a clip, footage that appears twice, and whether the second take is long enough. To see it in place, add `"audition": 2` and render only that part.

```bash
framx timeline edit.json preview-alt.mp4 --preview-frames 60 240
```

The take is trimmed to the length of the slot, so no cut moves. The report prints the clip to paste if you want to keep it. framx does not judge which take is better. [All rules](../src/framx/skills/framx/references/timelines.md#story-and-alternative-shots)

## Graphics rendered with code

Draw the frames with any tool and save them as numbered PNG or WebP files of one size. Keep the alpha channel where the picture should show through.

```json
{
  "size": "1080x1920",
  "fps": 30,
  "video": [
    {"sequence": {"pattern": "/graphics/chart-%04d.png", "count": 150, "fps": 30}},
    {"source": "/videos/talk.mp4", "in": 62.31, "out": 72.31}
  ],
  "overlays": [
    {"sequence": {"pattern": "/graphics/label-%04d.png", "count": 30, "fps": 30},
     "start": 5.5, "end": 15, "loop": true, "above_captions": true, "box": [0.05, 0.62, 0.5, 0.08]}
  ]
}
```

A missing frame stops the render and names the file. `framx frames clip.mp4 6 --grid` shows the fractions to use for `box`. Beside the frames, record how you made them in `chart-%04d.png.made.json`.

### Linked shots

If a script renders the shot, for instance in Blender, a `shot` block in that `.made.json` tells framx which take it is.

```json
{
  "how": "code",
  "ai_generated": false,
  "tool": "Blender Cycles",
  "shot": {
    "id": "courtyard", "take": "revision", "stage": "final",
    "frames": [0, 288], "fps": "24", "size": [1920, 1080], "alpha": false,
    "timing": {"fold_start": 96, "open": 216},
    "protect": [[0, 72], [216, 288]],
    "rebuild": ["python", "build.py", "revision", "--rebuild"]
  }
}
```

framx then warns when the movie still shows a `preview` take, when files changed after the render, or when a cut trims a protected range. It prints the `rebuild` command and never runs it. A preview may be smaller than the final if the shape is the same, so the cut does not change when you swap them. [All fields](../src/framx/skills/framx/references/graphics.md#linked-shots)

## Preview a frame range

```bash
framx timeline longer-edit.json preview.mp4 --preview-frames 180 240
```

This renders seconds 6 to 8 of a 30 fps edit, from frame 180 up to but not including 240. In MCP, pass `preview_frames` to `render`. Write the preview to its own file, and render in full to deliver.

When you render to the same file again, framx names the frames that may differ from last time. After a long render with a small change, it also suggests the range to preview. [Compare the two movies](tools.md#compare-two-deliveries) to see what did change.
