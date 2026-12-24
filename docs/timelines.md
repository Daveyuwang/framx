# Timeline reference

[Editing guide](README.md) · [CLI and MCP tools](tools.md) · [Export to another editor](README.md#export-to-another-editor)

A timeline describes one edit as JSON. The `video` array plays in order. Source trims use seconds in the original file, and pinned audio cues follow source moments as well. Overlay times, music and unpinned narration use seconds in the output, whereas camera moves count seconds from the start of their clip. framx rounds each clip boundary to an output frame and places the audio at the corresponding sample.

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

## Motion titles

Give a title a `motion` design for a silent opening, chapter card or end frame. This example needs no source file. Save it as `opening.json` and run `framx edit-video opening.mp4 --timeline opening.json --json`.

```json
{
  "size": "1280x720",
  "fps": 30,
  "video": [
    {
      "title": ["Sound in orbit", "A pocket speaker"],
      "duration": 3,
      "background": "#111214",
      "motion": {"style": "orbit", "accent": "#FF602D", "label": "MONO / 01"}
    }
  ]
}
```

Choose `orbit` for turning rings, `wave` for a field of moving lines or `stack` for rotating layers. For an audio-reactive wave, add `"sync":"mix"` inside `motion` and supply a soundtrack. The shape responds to 24 frequency bands from both channels. Preview, MP4 and project export use the same frame clock. The ordinary wave stays animated on a silent title. For a plot of the waveform, see [overlays](#overlays-and-captions). The first title line is the headline. Up to three more lines support it. Keep the optional label within 64 characters and use solid `#RRGGBB` colours for the background and accent. The title adapts to the output shape. Check the first frame, line breaks and reading time.

The editor keeps title text, label, colours, duration and style editable. To revise one line from chat, use `/video/0/title/0` for the headline above with a [versioned edit](agent-workflow.md#revise-one-thing). Use a separate audio track for sound. Project export includes rendered ProRes clips in `titles`, title markers and motion settings in OTIO. The receiving editor can use the moving picture. To change the design, reopen the timeline in framx.

## Split screens

The [two-camera example](agent-workflow.md#show-two-cameras-at-once) uses `edit_video(panels=…)` to build a solid background, one muted media overlay per view and up to one independent audio track. Use `prepare_edit` on the exported movie to see the full structure. On an equal grid, a text overlay can set `"panel":0` to address the first cell. Its position and fractional type size then refer to that cell. A rearrangement can move those labels with their source. An ordinary title without `panel` remains relative to the whole canvas.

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
| `source`, `in`, `out` | Trim a source clip. Use `speed` (0.1 to 100), `reverse`, `gain` or `mute` on the clip. |
| `mute_at` | Silence parts of the sound, as `[[start, end]]` in seconds of the file. Trims, moves and speed changes take them along. Overlays with sound and audio tracks accept it too. The reply names other clips that play the same seconds with their sound on. |
| `at`, `duration` | Hold the source frame at `at`. Its framing is the one that framx chose for the shot it comes from, as it stands at that moment. Repeat what you set on that shot yourself, such as `fit`, `focus`, `zoom` or `filters`. A still uses `image` and `duration`. Photos from a phone work as they are, in HEIC too. A card uses `title` or `color` and `duration`. |
| `transition` | Apply a transition from the preceding clip with a type and a duration in seconds. |
| `fit`, `background` | Crop to fill, pad to show the whole frame, or add a blurred fill. `"auto"` fills a narrower frame and shows a slide or a product on a plain background whole. A padded, widened or transparent picture can sit on a color, still image or blurred background. |
| `focus`, `zoom` | Choose an `[x, y]` focus point, or use `"follow"` to track the subject, which is the default when the frame is much narrower than the footage. The crop fills the frame. It shows more of the picture on the `background` when it would cut one or two people, a title, a caption or a name plate, and leaves slides, pages of text and screen recordings whole. It stands to the side when that leaves the name on a product whole. In footage with several shots it jumps at each cut and halfway through a dissolve. A followed shot keeps its framing when you trim it or change something else. A shot with `stabilize` is planned again for the part that is left, so its subject can become larger or smaller. In another shape, a zoomed shot [shows the same part](agent-workflow.md#deliver-several-sizes) of its picture. Two points create stacked crops in a tall or square frame and side-by-side crops in a wide one. |
| `camera` | Move a window that fills the frame across a video, held frame, image or sequence clip: `{"from": [x, y, zoom], "to": [x, y, zoom], "start": s, "land": s, "ease": "ease_in_out"}`. `x` and `y` place the window's centre as shares of the clip's picture after its `filters`. Zoom 1 is the widest window with the frame's shape and zoom 4 the tightest. A window that would leave the picture is moved inside it. `start` and `land` count seconds from the clip's first frame (0 and the clip's end by default); the window holds before and after. Eases are `linear`, `ease_in`, `ease_out` and `ease_in_out`. A camera clip takes no `zoom`, `focus` or `fit` other than `crop`, and the timeline's `fit` and `focus` leave it alone. |
| `region` | Select a rectangle of the source after filters and before fitting or applying a camera. Give `[left, top, width, height]` as fractions from the top left. Each edge must be at least 1% of its axis. |
| `hide` | Blur what nobody should see. `"faces"` finds every face in the file with Apple Vision on this Mac and follows it. A list adds areas, such as `["faces", {"box": [0.6, 0.05, 0.35, 0.06], "in": 3, "out": 8}]`, with the box in fractions of the file's own picture and the times in its seconds. An area counts for every clip, held frame and overlay that shows those seconds, unless it has a `hide` of its own. The reply names clips that show other parts of the file with no area blurred. The blur comes before `filters`, `region` and the crop, so it stays in place through trims, zooms and other sizes. Media overlays take it too. On the timeline, `"hide": "faces"` covers every shot and media overlay, and `[]` on one of them shows it. Frame sequences take areas only. To name a place in a finished movie instead, use [`hide` with `video`](agent-workflow.md#blur-faces-or-part-of-the-screen). [What can be missed](agent-workflow.md#blur-faces-or-part-of-the-screen) |
| `stabilize` | Use `true` on moving footage to take out handheld shake. Pans and tilts keep their course. The correction runs before other filters and enlarges the picture just enough to hide the edges it moves: a few percent for light shake, up to about 25% for heavy shake. A frame held from the clip is corrected with it. Check anything near the edges in the rendered clip. |
| `smooth` | Use `true` to make slow motion [move in every frame](agent-workflow.md#slow-a-shot-down). It draws the pictures that slowed footage lacks and changes nothing when there are enough. Video overlays take it too. Stills, sequences, loops and transparent videos do not. |
| `look` | Set brightness, contrast, saturation or gamma. To apply a local 1D or 3D colour table after those adjustments, use `{"look":{"lut":"/path/to/film.cube"}}`. Keep the table with the footage. A revised render checks its contents. |
| `filters` | Run FFmpeg filters on the clip before fitting it to the frame. Excess frames are trimmed. Short output holds the final frame. DV, DVD and HDV footage has its true shape without a filter. Pixel numbers in a filter count in the size that the file stores. |
| `sequence` | Read numbered PNG or WebP files with a pattern, first number, count and frame rate. Export produces a ProRes 4444 MOV with alpha. |
| `story`, `alternative` | Label a clip's part in the story (up to 80 characters), and attach one backup picture clip to audition or swap in without moving cuts. |

For example, `"sequence": {"pattern": "/graphics/frame-%04d.png", "start_number": 0, "count": 360, "fps": "30000/1001"}` reads frames 0000 through 0359. Use consistent dimensions and pixel format. Image sequences can also serve as overlays.

### Camera moves

Give a video, held frame, image or sequence clip a `camera` object to move a window inside its picture:

```json
{
  "source": "/videos/ridge.mp4",
  "in": 4,
  "out": 10,
  "camera": {
    "from": [0.5, 0.78, 1.3],
    "to": [0.5, 0.32, 1.3],
    "start": 1.2,
    "land": 4.8,
    "ease": "ease_in_out"
  }
}
```

- **Windows.** `from` and `to` are `[x, y, zoom]`, where `x` and `y` place the window's centre as shares of the clip's picture after its `filters` (`[0, 0]` is the top left). Zoom `1` is the largest window with the output frame's shape that fits the picture, and zoom `4` is a quarter of that width. A window that extends past the picture is moved back inside it.
- **Timing and holds.** `start` and `land` count seconds from the clip's first output frame, after `speed`, including any transition into the clip. They default to `0` and the clip's end. The window holds `from` before `start` and holds `to` from `land` onward. A move must last at least two frames.
- **Easing.** `ease` accepts `ease_in_out` (default), `ease_in`, `ease_out` and `linear`. Window edges interpolate linearly in eased time, so the window stays inside the picture throughout. When a cut goes through a move, framx gives each piece a `part`, such as `[0, 0.4]` for the first 40% of its time, so the picture keeps its pace across the cut. Leave it out of a move you write yourself.
- **Compatibility.** A camera window fills the frame on its own, so a camera clip refuses `zoom`, `focus` and any `fit` other than `"crop"`. Timeline-level `fit` and `focus` leave camera clips alone. Title and colour clips do not take `camera`; move an overlay with its `box` instead.
- **Reports and checks.** Dry runs and render reports print each camera's start and landing regions (in the units `frames` accepts for `region`), output times, source-pixel magnification (noting enlargement above 1.5x), clamped centres, subjects cut by the start or landing windows, fast moves (2–4% of the frame width per second reads as calm) and the landing's distance to the nearest beat and bar of any music track playing there. `check_video` checks all four edges of the window at the start, move start, landing and end.
- **Worked example: push-in landing on a bar.** To push in on a raft from 1.0x to 1.4x and land on a bar at 4.00 s inside a 6-second clip starting at 0.00 s, set `"camera": {"from": [0.5, 0.55, 1.0], "to": [0.52, 0.48, 1.4], "start": 0.5, "land": 4.0, "ease": "ease_out"}`.

### Overlays and captions

On a moving clip, `"caption_safe":true` reserves space for captions below the full image. On wide scenic footage with text near the bottom, `"caption_safe":"lower_third"` can keep the full picture and put new captions just above the existing text. The automatic choice requires a clear band at the midpoint of every selected shot, with no people or slides detected. A different aspect ratio, a crowded subtitle block or manual positioning can require a separate strip. Check moving text throughout the clip.

An overlay’s `start` is inclusive and its `end` exclusive. For a media overlay, `box` gives fractional `[x, y, width, height]` measured from the output’s top-left corner. `"fit": "contain"` shows the whole image, and `"fit": "cover"` fills the box. The crop is centred, or around the point you give as `"focus": [x, y]`. For B-roll over the whole frame use `"fit": "auto"`. A clip then fills the frame with a crop around its subject. A slide, a photo or a screen recording stays whole on a background of its own, so the shot underneath never shows beside it. framx saves the crop it chose as `cover` with its `focus`. Use `region` on that overlay to crop its input after filters. For a full-frame transparent graphic with an empty top margin, `"region":[0,0.04,1,0.96]` and `"box":[0,0,1,0.96]` move the artwork up by 4% of the frame height without shrinking it. This assumes matching source and output sizes. Check the first and last frames for clipped artwork. Transparent assets, including VP8/VP9 WebM with alpha, retain their transparency.

- **Blend and opacity.** An image, video or sequence overlay supports `normal`, `multiply`, `screen` and `add`. Additive blending clips each summed SDR channel at its maximum. Source alpha, `opacity` and `fade` control the strength.
- **Moving boxes.** A media overlay's `box` can be `{"from": [x, y, width, height], "to": [x, y, width, height], "ease": "ease_out", "during": [2, 3.5]}`. The overlay stays at `from` until `during` starts, reaches `to` on the last frame of the move, and is placed frame by frame between them. `ease` is `linear` (the default), `ease_out` or `ease_in_out`. `during` is in output seconds and defaults to the overlay's span. With `"fit": "cover"`, `from` and `to` need the same size. Export writes the move as keyframes in both FCPXML files and keeps it in the OTIO clip's `framx` metadata.
- **Above the captions.** `"above_captions": true` draws an image, video or sequence overlay over text overlays, captions and the `caption_file`. Within each group, list order sets the stacking. Editing apps draw captions over every picture, so the export notes name such an overlay.
- **Silent graphics.** For a standalone motion title or numbered sequence with only text or sequence overlays, framx omits the audio stream unless you supply a soundtrack. Keep the frames alongside the project for revisions. Screen lettering in a sequence remains part of the picture. Use a text layer for copy you need to revise.
- **Loop and speed.** A video or sequence overlay can repeat from its `in` with `"loop": true` and play at a `speed` from 0.25 to 4. Either requires the overlay to stay muted, as overlays are unless they set `"mute": false`. Put the sound on an audio track, which also takes `loop` and `speed`. A video looped from a later `in` keeps one pass in memory, so framx refuses a pass of more than about 2 GB of frames. Cut that part into its own file and loop it from its start.
- **Another shape.** When you give a saved edit a new `size`, or use `deliver_versions`, framx [places small overlays anew](agent-workflow.md#deliver-several-sizes) so they stay readable. A `box` or `position` you change in the same request stays as you give it.
- **Text and waveforms.** Text at `bottom` sits above framx captions. A word wider than the picture is drawn smaller. Emoji are left out of the picture, so place one as an image. A `waveform` of `"voices"` draws the clips’ sound and narration, while `"mix"` includes music. Use a `box` to keep it clear of the captions.
- **Caption styling.** `caption_style` accepts `preset`, `font`, `size` (1 is the default of the preset), `color`, `background`, `position`, `area`, `keywords` and `highlight`. The default uses up to two rows. In a tall split screen it puts them between the two pictures. Lines that would cover text in the footage, such as a name plate, a score or burned-in subtitles, go above or below it, and the next ones return to the usual place. `position` puts every line in one place and turns this off. Highlight a few key phrases or set `highlight` to `false`.
- **Subtitles.** Use `subtitles` for lines you supply, including translations of dialogue outside the recording’s main language. Give each line `start`, `end` and `text` in output time. They keep those times after trims, unless you choose **Move with the shots** in Studio, and stay visible with `"captions": false`. Check the **ST** track in the app to adjust them. The movie and the exported project each include a matching SRT with the supplied lines and speech captions in time order. To draw the lines of a file, give the path of an `.srt`, `.vtt` or `.ass` instead of the list.
- **Tracks a viewer switches on.** `"subtitle_tracks": [{"source": "/work/en.srt", "language": "en"}, {"source": "/work/ja.srt", "language": "ja", "title": "日本語"}]` puts each file in the movie as a track that the player shows or hides. Nothing is drawn on the picture. A track starts hidden unless it has `"default": true`. The edit keeps the lines with the shots that play at their times. They move with later cuts, leave with a removed shot and come back with it. Use `"source": "speech"` for the words framx hears, or `"lines": [[0, 2, "Hello"]]` instead of a file. Bold, italics and underlining stay, and other styling is dropped. MP4 shows one text at a time, so lines that overlap appear together. In Studio, **Inspector → Subtitle tracks** lists them. A project export writes one SRT for each track.
- **Timed styles.** Choose `clean` for plain text, `bold-box` for a dark background, `karaoke-highlight` to colour the active word or `word-pop` to show one word at a time, twice as large. The latter two follow the speech. In `word-pop`, a word shorter than 0.1 s shares the screen with the word beside it. With `captions` off they play on the lines in `subtitles`, such as an SRT you hand over. A word starts when it is said. A line the sound does not say, such as a translation, spreads its words over its own time. For example, `framx edit-video cut.mp4 --video take.mp4 --captions --caption-style '{"preset":"word-pop"}'` creates animated captions and a phrase-level SRT. To reuse the word clock on the same cut, use `"caption_words":"cut.words.json"` on a timeline, or `"words_file":"cut.words.json"` inside the style. Each entry has `w`, `s`, `e` in output seconds. Choose a different output stem. The editor keeps the imported words inside the saved cut.
- **Two languages.** Use `bilingual-stack` with speech captions plus translated `subtitles`. Place a line break between languages if supplying both lines yourself. The lower line uses smaller type. Overlapping translations and speech share the same SRT cue. Supply your own translation.
- **Custom ASS captions.** For other effects you can write an ASS script from the timed `.words.json`. Set `caption_file` to an ASS script whose PlayResX and PlayResY match the output, using installed fonts. Lines in style `Caption` enter the SRT and speech check. Other styles are graphics. Colors are drawn as written unless the script names a `YCbCr Matrix`. Supplying the file disables automatic captions unless `captions` is explicitly true.

### Music and sound

Set `"voice_clean":true` on a timeline to high-pass at 75 Hz, reduce background noise and sibilance, and compress the dialogue bus before mixing music and effects. The default target for this mode is −16 LUFS. Override `loudness` for a delivery standard. All audio already mixed into a camera track receives the same treatment. In Studio, choose **Inspector → Sound → Clean up speech** and use **Preview changes** to hear it. See [acoustic cuts](agent-workflow.md) to remove quiet passages without a transcript.

Audio tracks follow two clocks depending on what they tie to. Music (`"role": "music"`, the default for unpinned tracks) and unpinned narration (`"role": "voice"`) use the output clock (`start` and `end` in output seconds), so trimming an earlier clip in a timeline leaves musical timing and voice-over placement intact. To cut a finished movie together with its narration, [use `remove` or `cuts`](agent-workflow.md#cut-a-finished-movie). In contrast, J and L cuts are clip properties and pinned sound cues (`pin`) follow a source moment, so both move with their picture when earlier clips change.

- **Levels, ducking and filters.** `under` sets a music track’s loudness in decibels below speech, 18 dB by default unless a saved preference applies, and `duck` lets music rise between voices. When no clip or narration plays, a talk in a split screen or an overlay counts as speech if its sound fills at least half of the video. Set `gain` for a manual level instead. Use `start`, `in` and `speed` (0.25 to 4) to place or retime tracks. FFmpeg audio `filters` run after speed and looping and before gain and ducking; therefore, for a timing-changing effect that needs new word times or beat positions, process the file first and index or analyze the result.
- **Beat snapping and loudness.** Set timeline `snap` to `"beats"` or `"bars"` to align cuts with the first unpinned music track. framx moves each cut by at most half a beat, and leaves a cut unsnapped if rolling it would break a J or L cut's handles, neighbour length or transition room. The final mix targets `loudness` (default −14 LUFS) and limits peaks before AAC encoding.
- **J and L cuts.** Set `j_cut` on a clip to start its own sound that many seconds before its picture cut, trimming the end of the preceding clip's sound to match. Conversely, set `l_cut` to carry a clip's own sound that many seconds under the next clip, delaying the next clip's sound to the same moved edge. framx places one 5 ms crossfade at each moved sound edge so levels hold steady. Because captions and `.words.json` follow the sound, words spoken during an overhang appear at their output times, while clipped-word and caption-carryover checks run at the moved sound edges rather than the picture cut.
- **J and L cut limits and refusals.** Each overhang must be above `0` and at most `5` seconds. framx refuses `j_cut` or `l_cut` on any clip that is not an unmuted video clip with an audio stream (such as a still, title, colour, sequence, held frame, muted clip or silent source), on a clip with `reverse` or a `speed` other than `1`, or when a sounding neighbour whose edge is trimmed uses `reverse` or a `speed` other than `1`. In addition, framx refuses `j_cut` on clip 1, `l_cut` on the last clip, a split on a cut that has a `transition`, both `l_cut` on clip `k` and `j_cut` on clip `k + 1` at the same cut, an overhang past the source's start (`in`) or end (after frame rounding), or an overhang that reaches or passes the neighbour's free room after any transition on the neighbour's far edge. If neighbours on both sides overhang a middle clip, their sum must stay shorter than a sounding middle clip and at most the length of a silent or muted middle clip.
- **Carrying a voice past 5 seconds.** To carry a clip's voice under a longer cutaway, mute or leave out its picture there and add the same file under `audio` with `"role": "voice"`. Start it where the clip's out point plays (the clip's start plus `(out - in) / speed`) or pin it to that `out` moment, with `in` set to the same out point, so the clip's sound crossfades into the track over 5 ms with no gap, nothing heard twice and no false clipped-word finding on a mid-word handoff.
- **Pinned sound cues.** Put `"pin": {"source": "/abs/video.mov", "at": 16.6}` on an audio track to attach a cue to a source moment instead of an output time. `source` must be an absolute path, and `at` counts seconds in that source file. Add `"sync": s` (seconds into the cue file, at or after the track's `in` and at most the cue file's duration) to align an impact or peak inside the cue instead of its start. Add `"until": s` (a later second in the same pinned source) to end the cue where that moment plays in the same clip. Pinned tracks default to `"role": "effect"`, also allow `"role": "voice"`, and refuse `"role": "music"`, `"start"` and `"end"`.
- **Pin resolution and clocks.** framx resolves pins after clip placement and beat snapping at 48 kHz sample precision, accounting for clip `speed` and `reverse`. If `sync` pulls the start before `0.00 s`, framx trims the cue's head so `sync` still lands on time, and if the source moment plays in more than one clip, the first clip wins with a note. Similarly, if `until` falls past the clip's end or inside a reversed clip, framx clamps the end to the clip's end with a note, and if a non-looping cue runs out sooner, framx clamps the end to the cue's end with a note (set `"loop": true` to repeat to `until`). Pinned tracks never act as the beat-snap reference and do not inherit profile music defaults.
- **Lost cues and dry-run sync checks.** If trimming or dropping a clip removes the pinned moment, or if no cue audio remains after clamping to `0.00 s` or the video's end, framx keeps the track's slot in `audio`, mutes it and raises a `cue_lost` finding in dry runs, render reports and `check_video` (`NOT READY`). Re-pin the cue to a moment still in the cut, remove the track or replace `pin` with `start` (in the app, you can also accept the finding for that clip). After trimming an earlier clip or enabling `snap`, run `--dry-run` (or `dry_run=true`) and check the audio lines: each active pinned track prints its resolved `start-end`, the clip and source moment it follows and `(sync at ...)` when the sync point differs from the track's start, whereas any lost cue prints `lost (...)` and appears at the top of the report.

This worked example combines an L-cut, a J-cut and a pinned splash cue with output-clock music and narration:

```json
{
  "size": "1920x1080",
  "fps": 30,
  "captions": true,
  "video": [
    {"source": "/videos/talk.mp4", "in": 2.0, "out": 6.0, "l_cut": 1.2},
    {"source": "/videos/stern.mov", "in": 14.0, "out": 19.0, "mute": true},
    {"source": "/videos/outro.mp4", "in": 3.0, "out": 7.0, "j_cut": 0.8}
  ],
  "audio": [
    {"source": "/sounds/splash.wav", "pin": {"source": "/videos/stern.mov", "at": 16.6, "sync": 0.05}},
    {"source": "/music/bed.mp3", "start": 0, "in": 8.0, "under": 18, "duck": true, "fade_out": 2},
    {"source": "/voice/vo.wav", "role": "voice", "start": 5.4, "in": 0, "end": 7.4}
  ]
}
```

In a dry run, clip 1 plays `0.00-4.00 s` with its L-cut extending sound to `5.20 s`, clip 3 plays `9.00-13.00 s` with its J-cut starting sound at `8.20 s`, and `splash.wav` starts at `6.55 s` (`sync at 6.60 s`, pinned to clip 2 at `16.60 s` of `stern.mov`). If you then trim clip 1's `out` from `6.0` to `5.6` (12 frames earlier), the dry run reports `splash.wav` starting at `6.15 s` (`sync at 6.20 s`), while `bed.mp3` still starts at `0.00 s` and `vo.wav` still plays `5.40-7.40 s`.

### Story and alternative shots

Add `story` labels to track an edit's beats and attach an `alternative` clip to test a backup take without moving cuts. Because framx strips `story` and `alternative` during normalization, timelines without them stay unchanged, and ordinary renders ignore `alternative` unless `audition` is set.

- **Clip and timeline `story`.** Set top-level `story` to a list of `1` to `12` non-empty beat strings, each up to `80` characters, naming the beats in order (such as `["arrival", "the problem", "payoff"]`). Give any video clip its own `story` string (up to `80` characters) to name the beat it covers; framx trims surrounding spaces and matches labels against the outline without case sensitivity. An `alternative` may carry its own `story` label too, though auditioning or swapping keeps the slot's existing `story` label if it has one.
- **Report checks and limits.** Whenever a timeline uses `story`, `alternative` or `audition`, dry runs, render reports and the `measurements` section of `check_video` report four checks. First, they list the story outline with the clips covering each beat, missing beats (`story missing beats`) and labels outside the outline (`story labels outside outline`), or the clip labels alone if no outline is set. Second, at each cut where consecutive clips advance to a later outline beat, they print the cut time (transition midpoint for transitions) and any cached `motion.json` action peak near the cut so you can inspect action and consequence with `frames`. Third, they flag repeated footage: overlapping ranges in one video or sequence, non-adjacent clips from the same indexed shot, and non-adjacent clips (or clips from different shots) whose cached SigLIP keyframes have cosine similarity at or above `0.94`, read without loading the model. Fourth, for each clip with an `alternative` (other than an auditioned clip), they report fit, any shortfall with source handles or other conflict, and the neighbour `preview_frames` window. Because these lines are measurements rather than findings, they never make `check_video` `NOT READY`. In contrast, framx does not judge pacing, story quality, whether a shot delivers its beat, whether a repeated shot is an intentional callback, or which take looks better.
- **One `alternative` per clip.** Each video clip accepts at most one `alternative` object, and nested `alternative` keys are refused. An `alternative` uses any of the six picture forms: video (`source` with `in`/`out`, optional `speed` `0.1` to `10` and `reverse`), held frame (`source` with `at` and optional `duration`), `image`, `sequence` (with optional `in`, `out`, `speed` and `reverse`), `title` (1 to 4 lines; `"background": "blur"` is refused on clip 1), or `color`. A title may include a `motion` design. A picture may also set `fit`, `focus`, `zoom`, `camera`, `look`, `filters`, `region` and `background`. An alternative may have its own `story`. However, it refuses slot keys (`transition`, `mute`, `gain`, `j_cut` and `l_cut`) because transitions, muting, clip gain and split cuts belong to the slot. Normalization validates structure and absolute paths without probing disk, so media is read only when reporting fit, auditioning or swapping.
- **Auditioning with a neighbour-window `preview_frames`.** Set top-level `"audition": k` (a 1-based video clip number) to render clip `k`'s alternative fitted to the slot's length: a video clip keeps `in` and trims `out` to `in + slot_length * speed`; a sequence picks an integer frame stop matching the slot's frame count; stills, titles and colour clips take the slot duration; and `camera` clamps `land` (and `start` if needed) to keep at least two frames inside the slot. Pair `"audition": k` with `preview_frames` over the neighbour window from the dry run (to a fresh output path, as in [Preview a frame range](#preview-a-frame-range)) to compare takes between neighbouring clips without encoding the whole edit; if blurred title cards immediately follow the slot, the window includes them because they hold its last frame. The report names both takes, prints the neighbour `preview_frames` range, and outputs paste-ready clip JSON (with the old take stored in `alternative`) to keep the new take after removing `"audition"`, plus any inferred `"size"` and `"fps"` to pin on the timeline. In addition, auditioning an unmuted clip with indexed speech warns that the alternative's sound replaces the spoken line and prints the `"role": "voice"` audio track and `"mute": true` needed to keep the voice. If the alternative breaks a `j_cut` or `l_cut` (or clashes with a neighbour's split cut), audition drops that split cut with a note; likewise, if `"snap"` rolls a cut using the alternative's handles, audition renders and reports the moved cuts.
- **Duration conflicts and fit limits.** If a video or sequence alternative runs shorter than the slot, auditioning or swapping raises `DurationConflict` naming both lengths, the shortfall, extra source needed when `speed` is not `1`, and handles before `in` and after `out`, so you can extend `in`/`out` or pick a longer shot. Auditioning and swapping also refuse missing or audio-only files, out-of-range `in`/`out`/`at` times, slow-motion clips needing under `0.02 s` of source, duration bounds (`0.5` to `60 s` for titles; `0.04` to `600 s` for held frames, images and colour clips), sequences whose native rate and speed cannot match the slot's frame count, a `camera` move on a slot under two frames, and any swap that would drop a `pin`-ed audio cue's source moment (even under `"snap"`).
- **Swapping without moving cuts.** To keep an auditioned take, paste the clip JSON from the report and remove `"audition"` (or call `timeline.swap(request, k)` in Python with 0-based `k`). The slot keeps its `transition`, `mute` (muted or silent video slots stay muted when swapped to a sounding clip), `gain` (on unmuted clips), compatible `j_cut`/`l_cut` and `story`, while the displaced take moves into `alternative` without slot keys so swapping twice restores the original cut. `timeline.swap` renormalizes before and after to verify that every clip's start and frame count, total frames, audio placement and unaffected clip sound spans stay unchanged; therefore, strict swapping refuses swaps that roll beat-snapped cuts or drop split cuts instead of shifting timing. `export` stores timeline `story`, clip `story` and an `alternative` summary in `.otio` `framx` metadata and writes `story: <beat>` markers in `.fcpxml`, without exporting alternatives as clips or assets. In the app backend, clip state exposes `story` and each `alternative`'s fit and neighbour window, edits can toggle a clip's take for preview or save, and splitting a clip keeps its `alternative` on the first half only.

This worked example labels four clips against a three-beat outline and attaches a backup take to clip 3:

```json
{
  "size": "1920x1080",
  "fps": 30,
  "captions": false,
  "story": ["arrival", "the problem", "payoff"],
  "video": [
    {"source": "/videos/dock.mp4", "in": 2.0, "out": 5.0, "mute": true, "story": "arrival"},
    {"source": "/videos/launch.mp4", "in": 0.0, "out": 3.0, "mute": true, "story": "arrival"},
    {"source": "/videos/rapid_wide.mp4", "in": 6.0, "out": 10.0, "mute": true, "story": "the problem",
     "alternative": {"source": "/videos/rapid_bow.mp4", "in": 1.5, "out": 7.0}},
    {"source": "/videos/calm.mp4", "in": 12.0, "out": 15.0, "mute": true, "story": "payoff"}
  ],
  "audio": [
    {"source": "/music/bed.mp3", "start": 0, "in": 4.0, "gain": -16, "fade_out": 1.5}
  ]
}
```

A dry run reports the outline (`"arrival"` on clips 1 and 2, `"the problem"` on clip 3, `"payoff"` on clip 4), flags advancing beat cuts at `6.00 s` and `10.00 s`, and notes that clip 3's alternative (`rapid_bow.mp4 [1.5-7]`, `5.50 s`) fits the `4.00 s` slot with neighbour preview `preview_frames: [90, 390]` (`3.00-13.00 s`, covering clips 2, 3 and 4). If `rapid_bow.mp4` ended at `out: 4.0` (`2.50 s`) instead, the dry run would report it short by `1.50 s` and list its `1.50 s` handle before `in` and remaining handle after `out`. To compare both takes in context without encoding clip 1, add `"audition": 3` and render the neighbour window to a new path:

```bash
framx timeline edit-audition.json preview-alt.mp4 --preview-frames 90 390
```

That preview trims `rapid_bow.mp4` to `in: 1.5` and `out: 5.5`, keeps `mute: true`, `story: "the problem"`, every cut frame (`90`, `180`, `300`), total length (`390` frames) and the music track unchanged, and prints the clip JSON to paste into clip 3 (after removing `"audition"`) if you decide to keep the new take.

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

### Linked shots

To link a 3D or code-rendered shot to the edit, add an optional `"shot"` block inside a sequence's `<pattern>.made.json` (or a rendered video's `<file>.made.json`). Because framx never launches Blender, Remotion or other scene renderers, your project scripts render the files and write the record, and framx reads those records to track takes, freshness and timing. In contrast, records without `"shot"` behave as ordinary provenance files.

```json
{
  "how": "code",
  "ai_generated": false,
  "tool": "Blender Cycles",
  "shot": {
    "id": "courtyard",
    "take": "revision",
    "stage": "final",
    "frames": [0, 288],
    "fps": "24",
    "size": [1920, 1080],
    "alpha": false,
    "project": "../street.blend",
    "inputs": {
      "../street.blend": [1048576, 1765900000000000000],
      "../settings.json": [192, 1765900000000000000]
    },
    "timing": {"fold_start": 96, "open": 216},
    "protect": [[0, 72], [216, 288]],
    "params": {"start": 96, "samples": 10},
    "base": {
      "take": "original",
      "pattern": "../../original/material/street-%04d.png",
      "rendered": [[72, 216]]
    },
    "rebuild": ["python", "build.py", "revision", "--rebuild"]
  }
}
```

- **Fields and validation.** Required keys are `id`, `take`, `stage` (`"preview"` or `"final"`), half-open nonnegative integer `frames` `[first, end)`, rational-string `fps` (`1` to `120` fps), target final pixel `size` `[width, height]` (each at least `16`) and boolean `alpha`. Optional keys are `project`, `inputs` (file paths mapped to `[size_bytes, mtime_ns]` integer pairs), `timing` (frame numbers inside `[first, end)`), `protect` (`[start, end)` integer frame ranges inside `[first, end)`), `params`, `base` (`take`, optional `pattern` and `rendered` ranges) and `rebuild` (command hint, never executed by framx); relative paths resolve against the `.made.json` folder. During normalization, framx rejects only contradictions that break timing or compositing, such as mismatched sequence `frames`, `fps`, `alpha`, `"final"` size, `"preview"` aspect ratio, or marks and ranges outside `frames`.
- **Preview swaps and partial re-renders.** A `"preview"` take may render smaller than `size` if its aspect ratio matches `size` to 1% or 2 px of even rounding. Moreover, if a timeline omits `size` (or sets `"size": "source"`) and its first video or sequence clip is a `"preview"` shot, framx adopts `shot.size` as the output size so swapping to `"final"` keeps identical dimensions and timing. In addition, if a revised sequence declares `base.take`, `base.pattern` and `base.rendered` and every played frame outside `base.rendered` matches the unchanged base take on disk, dry runs and renders narrow `changed.ranges` to the re-rendered output frames.
- **Reports, checks and export.** `media` groups numbered PNG or WebP frames into one sequence entry per pattern (leaving independent numbered stills separate) and prints shot id, take, stage and freshness (`fresh`, `incomplete` or `stale`) for sequences and linked movies. In turn, dry runs, `preview_frames` runs and full renders report mapped `timing` marks in output clock (`0:09.0`, or `outside clip`) and flag preview takes, disk frame changes, modified `inputs` (with `rebuild`), playback outside `frames`, trimmed `protect` ranges and moved marks. Likewise, `check_video` adds a `shots:` measurement line and raises `shot_stale` (tier `never`, cannot be accepted: files changed on disk after rendering), plus three clip-tier findings acceptable in the app: `shot_preview`, `shot_source_changed` (printing `rebuild`) and `shot_timing`, while `export` stores `id`, `take`, `stage`, optional `project` and `timing` in `.otio` clip `framx` metadata with warnings for preview, stale or timing issues. Finally, version history snapshots record sequence identities and shot marks so `revert` warns if files on disk changed after that version was saved.

## Preview a frame range

For two changed titles at seconds 1 and 58 of a 10 fps timeline, the Python render result can contain `changed.ranges = [[10, 20], [580, 590]]`. Each interval includes the first frame and excludes the end. The older `changed.frames` field still covers `[10, 590]`. These ranges predict where the timeline can affect the render. [Compare the deliveries](tools.md#compare-two-deliveries) to check the encoded result.

For an edit at least eight seconds long, use a fresh path to preview a local change. At 30 fps this renders seconds 6 through 8, including frame 180 and ending before frame 240.

```bash
framx timeline longer-edit.json preview.mp4 --preview-frames 180 240
```

An MCP `render` takes the same interval as `preview_frames: [180, 240]`. MP4 is suitable for playback. MOV stores lossless H.264 4:2:0 frames and 48 kHz float PCM for comparisons. Use a full render for delivery.

A render or dry run to a file framx rendered before names the output frames that may differ from that render, such as `frames [90, 105) of 120 (3.00-3.50 s) changed since the last render to this path`. If that render took 20 seconds or more and the change covers less than a fifth of the edit, the line ends with the `preview_frames` call for those frames. A dry run of an edit of 60 seconds or more to a new file says how to preview a part before the first full render.
