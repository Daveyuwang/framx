# Export a project

Use the rendered movie for delivery. Export the timeline if someone needs to keep editing in another app.

## Deliver several sizes {#versions}

Save the edit. Open **Inspector → Export → Video versions**. Select the sizes. **Auto** fills each frame with a crop that follows the shot, and frames B-roll the same way. Titles, logos and name plates keep a readable size and stay clear of the captions. Open **Check framing** to scrub each size and adjust the crop, picture or text position per shot. Apply the changes and click **Create versions**. Return to the active job from **Library**. Cancelling keeps finished movies. Open each one to check graphics, faces and subtitles.

To change the shape of the edit itself, pick one in **Inspector → Format**. **Fill** starts on **Auto**, which lays it out the same way, and the player shows the new layout, usually within a second. Move any title or picture you want elsewhere, then save. It stays where you put it.

A finished video that framx did not make works too. Ask your agent for the sizes. framx frames each shot on its own, removes black bars and keeps the text in the picture whole. A logo without words can be cut off, so check it.

From chat, use `deliver_versions` with the saved movie, its version, a new folder and the requested sizes. For a preview, use `dry_run` and up to three `preview_times`. Adjust `layouts` for each size. Omit the preview flags for delivery. Each cut uses the original sources. Check the mix verdict and open `Comparison.jpg` to inspect three frames per size.

## Write the project files {#files}

Open a saved clip and select **Settings → Export project**. Or run the command below from the folder containing the movie. Replace `clip.mp4` with the name of your render.

```bash
framx export clip.mp4
```

Look for `clip project/` beside the movie. If a folder of yours already has that name, framx leaves it alone and writes `clip project 2/`. The project points back to the originals, so keep your source files in place. Share those files too when moving to another Mac.

## Choose a format {#format}

| File | Where to use it |
| --- | --- |
| `clip.fcpxml` | Final Cut Pro. Includes crops, moves, overlays, levels and fades. |
| `clip.resolve.fcpxml` | The same project for DaVinci Resolve. |
| `clip.otio` | Premiere Pro 26+. Uses OpenTimelineIO and leaves out framing. |
| `clip.srt` | Import captions or subtitles as a separate track when present. |
| `clip.en.srt` | One file for each subtitle track viewers switch on, named by its language. |

Keep any `stills/` and `sequences/` folders with the project.

## Check the import {#check}

Read the export notes. Compare the new timeline with the movie at transitions, text overlays and moving crops. Crops that follow someone, push-ins and moving pictures become keyframes. Transitions become cross dissolves and text overlays become markers. Where the movie shows part of a picture, the project may show the rest beside it, and the notes name the clip. Final loudness processing stays in the render.

Earlier projects were imported in DaVinci Resolve. The keyframes and native import in Final Cut Pro and Premiere Pro remain unverified.
