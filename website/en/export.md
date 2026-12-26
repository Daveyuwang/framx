# Export a project

Send the movie to viewers. Send the project to someone who will keep editing.

## Deliver several sizes {#versions}

> Give me a square and a vertical version of Teaser.mp4, under 20 MB each.

Each size is built again from the original footage. Shots follow their subject, and titles, logos and name plates keep a readable size. This also works for a movie that framx did not make. A logo without words can be cut off there, so check it.

In Studio, save, then open **Inspector → Export → Video versions**. Pick the sizes, look at each one in **Check framing** and choose **Create versions**. To change the shape of the edit itself, use **Inspector → Format**.

Choose **Run full checks on this Mac** before exporting to add speech and framing checks.

After export, choose a time to see the same frame in each size. **Compare sizes** opens larger pictures. **Play around this frame** shows the motion. A title or name plate is a suggestion for where to look. Reported problems appear under **Check results**.

If a name plate covers a face in the vertical cut, click that picture and move the selected name plate. **Save and render** changes just that cut. Click **Compare frames** to see the original and the new position at the same instant. To continue in chat, use **Copy for agent** above the player.

## Correct a title in two sizes {#sync}

If you moved a title in the vertical cut, name that file too. Use the exact dimensions of both saved edits. Each keeps its own layout and soundtrack. Save any drafts first. If the wording differs, framx stops before creating the folder.

```bash
framx deliver-versions Wide.mp4 Updated --size 1280x720 --size 720x1280 \
  --sync-text '{"old":"May 14","new":"May 18","versions":{"720x1280":"Phone.mp4"}}'
```

## Keep editing in framx on another Mac {#backup}

Save your changes. In **Inspector → Export → framx backup**, choose a location, check the file list and click **Create backup**. Take the whole folder to the other Mac. On Home, choose **Restore backup…**, select the folder containing `framx.json`, then choose a destination. **Restore project** opens a new editable copy.

Leave **Include original files** on for a self-contained project. If you turn it off, choose the folder of originals during restore. framx checks each file by content and uses it where it is. Keep that drive connected.

Before sharing, remember that an entire recording can travel with a short edit. Transcripts and corrections can travel even when originals stay behind. Only restore backups you trust.

To take several sizes together, add each saved movie with `--also`. Use `--dry-run` on either command to check the files first.

```bash
framx backup Wide.mp4 "Field trip" --also Phone.mp4
framx restore "Field trip" "New edit"
```

## Export the timeline {#files}

Choose **Inspector → Export → Export project**, or use the terminal.

```bash
framx export clip.mp4
```

framx writes `clip project/` beside the movie. It points to your original files, so keep them in place and send them along to another Mac.

## Pick the file for your editor {#format}

| File | Use it in |
| --- | --- |
| `clip.fcpxml` | Final Cut Pro |
| `clip.resolve.fcpxml` | DaVinci Resolve |
| `clip.otio` | Premiere Pro 26 or later. It leaves out the framing. |
| `clip.srt` | Any editor, as a caption track |
| `clip.en.srt` | Any editor, one file for each subtitle track that viewers switch on |

Keep the `stills/` and `sequences/` folders with the project if there are any.

## Check the import {#check}

Compare the imported timeline with the movie.

- Crops that follow someone, push-ins and moving pictures become keyframes.
- Transitions become cross dissolves, and text becomes markers.
- The final loudness pass stays in the movie.

The export notes name the clips that need a look. Earlier projects were opened in DaVinci Resolve. The keyframes, Final Cut Pro and Premiere Pro have not been tested yet.
