# Graphics Made with Code

Start with a motion title for animated type. Save each line as text so a wording or size change can rebuild the composition. For custom illustrations, draw graphics with any tool you have, such as a script with Pillow, Cairo or matplotlib, a page in a headless browser, or an animation library. framx reads the frames you write, places and times them on the timeline, composites them with the footage, text and captions, and checks the result.

## Motion titles

For a fast local animated opening, chapter break or closing title, send a timeline like this to `edit_video`. Without music or voice, a standalone motion title or graphic made from numbered frames has no audio stream. Keep sequences, scripts and other dependencies in a stable project directory. A temporary path can prevent later revisions. No external footage or extra software is needed. Use purpose and size deliberately.

```json
{
  "size": "1280x720",
  "fps": 30,
  "video": [
    {"title": ["Sound in orbit", "A pocket speaker"], "duration": 3,
     "motion": {"style": "orbit", "label": "MONO / 01", "accent": "#FF602D"},
     "background": "#111214", "story": "Introduce the dial"}
  ]
}
```

The first line is the headline. Up to three more lines are supporting text. Use a short phrase. For a single line, still pass an array so a revision can address `/video/0/title/0`. The optional small label is separate. Use a solid six-digit hex background. Check actual frames for glyph support, breaks and reading time. For a revision pass the MP4 as `video` and specify `replace_text=["Old","New"]` or a new `size`.

- `ripple` draws expanding water rings behind serif type. Use it for an invitation, a poster or a reflective title. Two to four Chinese characters stack vertically on tall posters. Keep the date and venue on separate lines so each can change independently.
- `marquee` reveals a star, skyline and headline on a theatre stage. Use it for shows and events. The stage changes layout with the frame.
- `orbit` rotates rings around a central opening. Try it as a match cut from a dial or a lens.
- `wave` moves a field of lines. Add `"sync":"mix"` to turn the soundtrack's measured frequency bands into motion. A waveform overlay can also plot the amplitude directly.

For an audio-reactive title, set the duration to the desired sound length. The text, picture and audio remain separate. Pass the resulting movie as `video` with `replace_text` or a new `size` for subsequent changes.

```json
{
  "size": "1080x1080",
  "video": [{"title": ["Night shift", "Live at 8"], "duration": 5,
             "background": "#141738", "motion": {"style": "wave", "accent": "#B0D9FF", "sync": "mix"}}],
  "audio": [{"source": "/path/intro.wav", "role": "music"}]
}
```
- `stack` separates and turns layers. Use it to introduce sections or steps.

Give the sound a separate audio track. Titles adjust layout per size and stay editable in **Shots**. For more complex changes, use `prepare_edit` on the saved film, then `edit_video` with a new output, `base`, exact version and a targeted replacement. The project export includes ProRes motion clips, title markers and the OTIO settings. For a product demo, real footage of the action should carry the story.

## A shot in 3D

Blender can run a Python scene script with its own `bpy`. Test one small frame before relying on it. Use Geometry Nodes or mesh instances for repeated windows and rails. A rigid hinge needs no simulation. For a shot that does, check the Houdini licence before starting `hython`. Other tools are fine if they meet the brief.

Save editable geometry, camera curves, timing parameters, seeds, dependency versions, frame range, colour settings and a rebuild command alongside the sequence. Estimate time and disk space from representative frames. Check an early, middle and late frame and a short motion preview for slipping contact points, occlusion and discontinuities. Change timing independently of camera and sound.

## Writing the frames

- **Naming:** One still image per frame, PNG or WebP, numbered without gaps: `chart-0000.png`, `chart-0001.png` and on, read through the pattern `/absolute/path/chart-%04d.png` (`%d` or a zero-padded `%04d`, with no other `%` in the path). Every number from `start_number` to `start_number + count - 1` must exist, and every frame needs the size and pixel format of the first.
- **Size:** Write a full-frame graphic at the output size, and an overlay's frames at the size its box has in pixels (box width times output width, box height times output height).
- **Rate:** At the timeline's `fps`, frame k of the sequence lands on output frame k. Other rates from 1 to 120 fps work: `render` holds or drops frames to reach the timeline's rate. Give a fractional rate as a string, such as `"30000/1001"`.
- **Transparency:** Keep an alpha channel (RGBA PNG or WebP, or a PNG with a transparent colour) where the picture below should show. PNG and lossless WebP keep every visible pixel exactly. A graphic rendered as a video file keeps its alpha as VP8 or VP9 WebM, or as ProRes 4444 or QuickTime Animation MOV. H.264 has no alpha.
- **Timing to sound:** Frame k of a sequence drawn at the timeline's rate shows at `start + k / fps` when the sequence starts on an output frame and plays from its first frame at speed 1. At another rate, frames are held or dropped. Beat and bar times from `music` and sentence times from `narrate` are times in their own file; on the output they fall at the audio track's `start + (time - in) / speed`. The `.words.json` that `render` and `dry_run` write beside the output gives the words of indexed speech in output seconds (index a narration with `index_video` first). To read those times before you draw, dry-run the timeline with its sound and without the graphics: a sequence whose frames do not exist yet stops the dry run.
- **Record:** Frames saved in a `material` folder need one record named after the pattern, such as `chart-%04d.png.made.json`, with the fields in [material.md](material.md).

## Placing them

- **On the video track:** `{"sequence": {"pattern": "/abs/chart-%04d.png", "start_number": 0, "count": 360, "fps": 30}}` plays the frames as a clip. `start_number` defaults to 0. `in` and `out` select seconds of the sequence, rounded up to whole frames, and `speed` and `reverse` work as on a video clip. Transparent pixels show the clip's `background`: black unless you give a colour, `"blur"` or a picture (with `"fit": "blur"`, always the blurred picture). A timeline without `size` takes the size from the user's profile or from its first sequence or video clip, and one without `fps` takes that clip's rate (30 without one).
- **As an overlay:** The same `"sequence"` in an overlay with `start`, `end` and a `box` (`[0, 0, 1, 1]` covers the frame). It ends at its last frame unless it loops, and `in` starts it that many seconds into the sequence, rounded up to a whole frame. `fit`, `opacity`, `fade`, `blend` and `filters` work as on any media overlay ([timelines.md](timelines.md)).
- **Moving and resizing:** `"box": {"from": [0.05, 0.7, 0.3, 0.2], "to": [0.6, 0.1, 0.3, 0.2], "ease": "ease_out", "during": [2, 3.5]}` on an image, video or sequence overlay. The overlay stays at `from` until `during` starts, is at `to` from its end on, and is placed frame by frame between them. `ease` is `"linear"` (the default), `"ease_out"` or `"ease_in_out"`. `during` is in output seconds, lasts at least two frames and defaults to the overlay's span. With `"fit": "cover"`, `from` and `to` need the same size. A path with more than two points, a rotation or animated text goes into the frames themselves, or into several overlays back to back.
- **Loop and speed:** `"loop": true` plays a video or sequence overlay again from its `in` until the overlay ends, and `"speed"` from `0.25` to `4` retimes it. Such an overlay must stay muted, as overlays are unless they set `"mute": false`: put its sound on an audio track, which takes `loop` and `speed` too. A video looped from a later `in` keeps one pass in memory, so a long pass of a large video is refused: cut that part into its own file and loop it from its start. A slowed video that plays once also takes `"smooth": true`.
- **Above the captions:** `"above_captions": true` draws an image, video or sequence overlay over the text overlays, the captions and the `caption_file`. List order stacks the overlays within each group.
- **On the beat:** `snap` moves a single time, such as a graphic's start, to the nearest beat or bar.

## Checking them

- **Positions:** `frames` with `grid: true` labels a line every 0.1 of the width and height, in the fractions `box`, `position` and `focus` use. Read where things sit in a source, a draft or a preview instead of guessing. Add `region` to look at part of the picture at up to full resolution; the grid keeps the whole picture's fractions. On a 9:16 video, `grid: "instagram-reels"` also outlines the safe zone Meta publishes for Reels ads; with `region`, the result text says whether that part lies inside, outside or across the edge of the zone.
- **Timing:** A `dry_run` lists every clip and overlay with its output times in seconds, without encoding.
- **A changed part:** After you redraw frames or change fields inside part of the edit, render `preview_frames: [start, end]` (output frames, end excluded) to a new file and look at it with `frames` before rendering the whole edit. A render or dry run to a file framx rendered before says which frames changed since then.
- **The result:** `check_video` on the full render, then `frames` or `shots` on the stretches the graphics carry. Its measurements give the contrast of each text overlay against the picture under it and name an opaque overlay on a flat ground, often a picture that lost its alpha. After `adopt`, it also reports an overlay whose transparent parts the change drew opaque.

`export` writes each sequence as a ProRes 4444 MOV with alpha for the editing app. Both `.fcpxml` files have keyframes for a moving box, and the `.otio` keeps the move only in framx's metadata. Its notes name what an editing app shows differently, such as an overlay drawn above the captions.

## Linked shots

Connect a 3D or code-rendered shot to the edit by adding an optional `"shot"` block inside the sequence's `<pattern>.made.json` (or a rendered movie's `<file>.made.json`). Because framx never launches Blender, Remotion or other scene renderers, your project scripts render the files and write the record, and framx exchanges state through those records alone. In contrast, a `.made.json` file without `"shot"` behaves as an ordinary provenance record.

- **Required fields and units:** `id` (non-empty shot name shared by takes of one shot), `take` (non-empty take label), `stage` (`"preview"` or `"final"`), `frames` (`[first, end)` half-open nonnegative integer frame numbers, covering `first` through `end - 1`), `fps` (rational string from `1` to `120` fps, such as `"24"` or `"30000/1001"`, not a bare number or decimal), `size` (`[width, height]` final target pixels, each at least `16`) and `alpha` (`true` or `false`). During normalization, framx rejects only contradictions that break timing or compositing: unknown keys, bad types, `frames` mismatching a sequence's `[start_number, end_number)`, `fps` or `alpha` disagreeing with the media, `"final"` dimensions differing from `size`, `"preview"` aspect ratios diverging from `size`, or marks and ranges outside `frames`.
- **Optional fields:** `project` (scene or script path), `inputs` (object mapping source file paths to `[size_bytes, mtime_ns]` nonnegative integer pairs from `stat`), `timing` (mark names mapped to integer or float frame numbers inside `[first, end)`), `protect` (list of `[start, end)` integer frame ranges inside `[first, end)`), `params` (JSON object of scene settings), `base` (`{"take": str, "pattern": path, "rendered": [[start, end), ...]}` for a partial re-render; `pattern` and `rendered` are optional) and `rebuild` (non-empty list of command strings printed as a hint, never executed by framx). Relative paths in `project`, `inputs` and `base.pattern` resolve against the `.made.json` folder.
- **Preview vs final:** A `"final"` take must match `size` exactly, whereas a `"preview"` take may render smaller (or full-resolution clay) if its aspect ratio matches `size` to 1% or 2 px of even rounding. In addition, if a timeline omits `size` (or sets `"size": "source"`) and its first video or sequence clip is a `"preview"` shot, framx adopts `shot.size` as the output size; therefore, swapping preview frames for final frames preserves output size, framing and timing.
- **Protected ranges, timing marks and partial re-renders:** List spans that the cut should keep whole in `protect` and key beats in `timing`. During rendering, framx maps marks onto output times (`0:09.0`, or `outside clip` if trimmed away), placing integer marks on exact output frames under `speed`, rate conversion and `reverse`. Furthermore, if a revised sequence declares `base.take`, `base.pattern` and `base.rendered` and every played frame outside `base.rendered` matches the unchanged base take on disk, dry runs and renders narrow `changed.ranges` to the re-rendered output frames so `preview_frames` can target that window.
- **Checks and reports:** `media` groups numbered PNG or WebP sequences into one entry per pattern (keeping independent numbered stills separate), shows missing frame counts on gaps, and appends shot id, take, stage and freshness (`fresh`, `incomplete` or `stale`) for sequences and linked movies. In turn, dry runs, `preview_frames` runs and full renders print marks and next-step notes for preview takes, frames changed on disk, modified `inputs` (with `rebuild`), playback outside `frames`, trimmed `protect` ranges and `timing` marks that shifted from the previous render; however, a full render clears `frames_changed` once it encodes the current files on disk. Similarly, `check_video` adds a `shots:` measurement line and raises `shot_stale` (tier `never`, cannot be accepted: files changed on disk after rendering), plus three clip-tier findings acceptable in the app: `shot_preview`, `shot_source_changed` (printing `rebuild`) and `shot_timing`. Finally, `export` stores `id`, `take`, `stage`, optional `project` and `timing` in `.otio` clip `framx` metadata with warnings for preview, stale or timing issues, whereas version history saves sequence identities and shot marks so `revert` warns if files on disk changed.
