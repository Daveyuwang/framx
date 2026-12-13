# Export a project

Use the rendered movie for delivery. Export the timeline if someone needs to keep editing in another app.

## Write the project files {#files}

Open a saved clip and select **Settings → Export project**. Or run the command below from the folder containing the movie. Replace `clip.mp4` with the name of your render.

```bash
framx export clip.mp4
```

Look for `clip project/` beside the movie. The project points back to the originals, so keep your source files in place. Share those files too when moving to another Mac.

## Choose a format {#format}

| File | Where to use it |
| --- | --- |
| `clip.fcpxml` | Final Cut Pro or DaVinci Resolve. Includes crop, overlays, levels and fades. |
| `clip.otio` | Premiere Pro 26+ or DaVinci Resolve. Uses OpenTimelineIO. |
| `clip.srt` | Import captions or subtitles as a separate track when present. |

Keep any `stills/` and `sequences/` folders with the project.

## Check the import {#check}

Read the export notes. Compare the new timeline with the movie at transitions, text overlays and moving crops. Transitions become cross dissolves, text overlays become markers and subject tracking becomes a centered crop. Final loudness processing stays in the render.

The project has tested imports in DaVinci Resolve. Native import in Final Cut Pro and Premiere Pro remains unverified.
