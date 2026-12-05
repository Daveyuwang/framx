# Graphics Made with Code

Draw graphics with any tool you have, such as a script with Pillow, Cairo or matplotlib, a page in a headless browser, or an animation library. framx reads the frames you write, places and times them on the timeline, composites them with the footage, text and captions, and checks the result. It adds no look of its own.

## Writing the frames

- **Naming:** One still image per frame, PNG or WebP, numbered without gaps: `chart-0000.png`, `chart-0001.png` and on, read through the pattern `/absolute/path/chart-%04d.png` (`%d` or a zero-padded `%04d`, with no other `%` in the path). Every number from `start_number` to `start_number + count - 1` must exist, and every frame needs the size and pixel format of the first.
- **Size:** Write a full-frame graphic at the output size, and an overlay's frames at the size its box has in pixels (box width times output width, box height times output height).
- **Rate:** At the timeline's `fps`, frame k of the sequence lands on output frame k. Other rates from 1 to 120 fps work: `render` holds or drops frames to reach the timeline's rate. Give a fractional rate as a string, such as `"30000/1001"`.
- **Transparency:** Keep an alpha channel (RGBA PNG or WebP, or a PNG with a transparent colour) where the picture below should show. PNG and lossless WebP keep every pixel exactly. A graphic rendered as a video file keeps its alpha as VP8 or VP9 WebM, or as ProRes 4444 or QuickTime Animation MOV. H.264 has no alpha.
- **Timing to sound:** Frame k of a sequence placed at output time `start`, from its first frame at speed 1, shows at `start + k / fps`. Beat and bar times from `music` and sentence times from `narrate` are times in their own file: add the audio track's `start` and subtract its `in`. The word times in the `.words.json` that `render` and `dry_run` write beside the output are already in output seconds. All of them convert to frame numbers this way. A dry run of the timeline with its sound gives you the word times before you draw.
- **Record:** Frames saved in a `material` folder need one record named after the pattern, such as `chart-%04d.png.made.json`, with the fields in [material.md](material.md).

## Placing them

- **On the video track:** `{"sequence": {"pattern": "/abs/chart-%04d.png", "start_number": 0, "count": 360, "fps": 30}}` plays the frames as a clip. `start_number` defaults to 0. `in` and `out` select seconds of the sequence, and `speed` and `reverse` work as on a video clip. Transparent pixels show the clip's `background`: black unless you give a colour, `"blur"` or a picture. A timeline without `size` takes the size from the user's profile or from its first sequence or video clip, and one without `fps` takes that clip's rate.
- **As an overlay:** The same `"sequence"` in an overlay with `start`, `end` and a `box` (`[0, 0, 1, 1]` covers the frame). It ends at its last frame unless it loops, and `in` starts it that many seconds into the sequence. `fit`, `opacity`, `fade`, `blend` and `filters` work as on any media overlay ([timelines.md](timelines.md)).
- **Moving and resizing:** `"box": {"from": [0.05, 0.7, 0.3, 0.2], "to": [0.6, 0.1, 0.3, 0.2], "ease": "ease_out", "during": [2, 3.5]}` on an image, video or sequence overlay. The overlay stays at `from` until `during` starts, is at `to` from its end on, and is placed frame by frame between them. `ease` is `"linear"` (the default), `"ease_out"` or `"ease_in_out"`. `during` is in output seconds, lasts at least two frames and defaults to the overlay's span. With `"fit": "cover"`, `from` and `to` need the same size. A path with more than two points, a rotation or animated text goes into the frames themselves, or into several overlays back to back.
- **Loop and speed:** `"loop": true` plays a video or sequence overlay again from its `in` until the overlay ends, and `"speed"` from `0.25` to `4` retimes it. Such an overlay must stay muted, as overlays are unless they set `"mute": false`: put its sound on an audio track, which takes `loop` and `speed` too. A video looped from a later `in` keeps one pass in memory, so a long pass of a large video is refused: cut that part into its own file and loop it from its start.
- **Above the captions:** `"above_captions": true` draws an image, video or sequence overlay over the text overlays, the captions and the `caption_file`. List order stacks the overlays within each group.
- **On the beat:** `snap` moves a single time, such as a graphic's start, to the nearest beat or bar.

## Checking them

- **Positions:** `frames` with `grid: true` labels a line every 0.1 of the width and height, in the fractions `box`, `position` and `focus` use. Read where things sit in a source, a draft or a preview instead of guessing. On a 9:16 video, `grid: "instagram-reels"` also outlines the safe zone Meta publishes for Reels ads.
- **Timing:** A `dry_run` lists every clip and overlay at its output time, to the frame, without encoding.
- **A changed part:** After you redraw frames or change fields inside part of the edit, render `preview_frames: [start, end]` (output frames, end excluded) to a new file and look at it with `frames` before rendering the whole edit. A render or dry run to a file framx rendered before says which frames changed since then.
- **The result:** `check_video` on the full render, then `frames` or `shots` on the stretches the graphics carry.

`export` writes each sequence as a ProRes 4444 MOV with alpha for the editing app and keys a moving box on every frame of its move. Its notes name what an editing app shows differently, such as an overlay drawn above the captions.
