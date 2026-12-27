# Edit in Studio

[Documentation](https://daveyuwang.github.io/framx/en/) | [中文文档](https://daveyuwang.github.io/framx/zh/) | [Setup](setup.md) | [Edit in chat](agent-workflow.md) | [CLI and MCP tools](tools.md) | [Timelines](timelines.md)

Studio opens the same edits as your agent. Start it with `framx app`, or open one movie with `framx review clip.mp4`. It runs on this Mac and needs no agent for editing by hand.

<picture>
  <source media="(prefers-color-scheme: light)" srcset="editor-light.png">
  <img src="editor.png" alt="Studio with a title being placed on the picture. The shots, the title and the music sit on three tracks below.">
</picture>

## Make a first cut

Choose **Edit sample**, on Home at first and later at the top of **New clip**. You get your own copy of a four-shot edit with music and a wordmark.

To practise in chat instead, run `framx sample` in an empty folder. It writes a 12-second video called `Speaker.mp4`. Start a new chat in that folder and ask for a change.

### Cut by time

1. Choose a video in **New clip** or **Library**, then **Quick cut**.
2. Set the start and end with I and O, or type seconds. The arrow keys move one frame, and S splits.
3. Put the ranges in order. **Play cut** previews them and **Create cut** opens the result in the editor.

### Cut by sentence

In **Quick cut**, choose **Select by text**. The first transcription downloads a speech model of about 1.6 GB.

1. Search for a phrase. Enter and Shift+Enter step through the matches. Click a sentence to hear it.
2. Choose **+** to keep a sentence. Shift-click takes everything up to it.
3. **Play selection** lets you hear the joins. **Use selection** brings the ranges back, where you can trim them and add captions.

To cut out a retake, switch **Keep** to **Remove**, mark its lines and choose **Remove selection**. **Copy for agent** hands the selection to a chat.

### Start from a description

In **New clip**, choose **Start from a description** and write a brief. Say what changes on screen and what the last frame shows. New scenes start at 12 seconds.

> Start at street level after the rain. As the camera tilts up, another street folds over the rooftops. End on a reflection in a puddle. Use Blender and show me a low-resolution preview.

<img src="new-clip.png" width="458" alt="A scene brief with Edit options expanded and planning turned on">

- **Show me a plan before making anything** asks for an approach first. The conversation waits under **Library → Waiting for your reply**.
- **Video Prompts** shows up to two ways to stage the shot. Your clip uses only what you write yourself.
- **Copy for agent** takes the brief to a chat. To run it here, sign in to your agent’s command line and choose **Make the clip**.

### Make a motion title

Choose **New clip → Start from a description → Motion title**, type a headline and pick a design. framx renders it without an agent. With **Wave → Add audio…** the lines move with a recording, up to 60 seconds.

In an open edit, use **Inspector → Text and pictures → Add motion title**. The words stay editable. [Write one as JSON](timelines.md#motion-titles)

## Edit on the timeline

| To change | Do this |
| --- | --- |
| Order | Drag a shot on V1, or switch to **Shots** and drag its tile. |
| Length | Drag the edge of a clip. Hold Option to ignore **Snap**. S splits at the playhead. |
| Spoken words | Click a word to trim, omit, mute or correct it. **Source transcript** brings back what was cut. |
| Speed, crop, transition | Select the clip and use **Timing** or **Framing** in **Inspector**. Check **Smooth motion** on a slowed clip. |
| Faces and private details | **Inspector → Blur**. Use **Blur faces**, or **Add area** and drag the box. |
| Titles, logos, subtitles | Drag them on the picture, and drag a corner to resize. Click a line on **ST** to edit its words and times. |
| Music and sound | **Inspector → Sound** sets the level, the fade-out and how far music drops under speech. |

- Titles, pictures, subtitles and sound effects on a single shot follow it. Music, narration and items across cuts keep their time. After a trim or deletion, **Restore item** brings back one missing item. **Undo** brings back the cut.
- When a shot has word timings, the words you cut also leave its written subtitle. Undo the cut to bring them back. Check translations, lines over narration and wording you changed on **ST** yourself. Those stay as written.
- **Live draft** shows most changes at once. **Preview changes** renders the rest, including the sound.
- **Save and render** updates the movie at the same path.
- Space plays, `[` and `]` go to the previous or next cut, and F shows only the picture and the timeline.
- On the timeline, Left and Right move one second. Hold Shift to move one frame. S splits at the playhead, using a word boundary for a spoken passage.

Unsaved changes survive a closed page, and your agent sees them too. If the agent makes a new version meanwhile, open it and choose **Add to this version**. Where you both changed the same thing, yours stays.

### Add media

**Assets → Import media** links files where they are. Dropping a file copies it into an **Assets** folder beside your clips.

| Action | Result |
| --- | --- |
| Drag to V1, or **Insert** | A new shot |
| Drag to the picture, or **Overlay** | A layer over the shot. The sound underneath stays. |
| **Audio** | A sound track at the playhead |

Only media on the timeline reopens with the edit.

### Mark a detail

1. Pause on the saved cut and press **M**, or choose **Note**.
2. Click the spot, or leave the whole frame selected.
3. Say what to change and choose **Attach note**.

You can collect up to eight notes in **Assistant**. **Send** gives them to the agent in the app, and **Copy for agent** takes them to a chat. The copy contains local paths, so paste it only into a chat you trust.

## Export video versions

Save first. Then open **Inspector → Export → Video versions** and pick the sizes.

- **Auto** fills each frame and keeps people and titles in view. The other choices add a blurred background or bars, or always crop.
- **Check framing** shows every size. Choose a shot and drag its crop or its titles where you want them.
- **Limit per video (MB)** sets a hard limit for each file.
- **Run full checks on this Mac** adds speech and framing checks. By default, framx decodes the files, compares the sound and checks written subtitles.
- **Create versions** starts the export. You can leave the page and come back to it from **Library**.

After export, choose a time to see that frame in every size. **Compare sizes** enlarges the pictures. Use **Play around this frame** to see the motion. Check results list every reported problem. A name plate, title or long subtitle is just a suggestion for where to look.

If a name plate covers a face in the vertical cut, click that picture. Studio opens the vertical movie with the name plate selected. Move it, then **Save and render**. **Compare frames** shows the original export beside the new save at the same instant while this editor stays open. Only the vertical movie changes.

To hand off the saved frame, use **Copy for agent** above the player. The message includes the file path, saved version and frame number. Resolve pending drafts first. If another edit has replaced the file, choose a fresh frame.

To change the shape of the edit itself, use **Inspector → Format**.

## Work with an agent

In **Assistant**, describe a change. framx compares the proposal with your saved cut, or with your draft if you have one.

### Review a proposed edit

1. Switch between **Before** and **After**, or choose **Play A/B** to hear both.
2. **All changes** lists the excerpts. **Full video** shows the rest.
3. Choose **Use this cut** to accept.

Open **Protect** before you send a request to keep the picture or the mix as it is. If something protected changed, or framx cannot tell, **Use this cut** stays off and **Request a repair** sends the findings back. Small changes can slip through, so listen to the sound and check names. [How the comparison works](tools.md#compare-two-deliveries)

### Get a second look

For a visual clip of up to 20 seconds, turn on **Review the first cut against my brief** in **New clip**. framx tries small changes to framing, timing or title on your Mac. If one looks better, it sends your brief and some frames to Codex or Claude Code, once. You decide under **Compare cuts**.

You can also ask in **Assistant**. “Does the title spoil the reveal?” gets an answer, and “Move the title to the last second” gets an edit. A visual question can send frames in up to two calls.

### Model and reasoning effort

Under **Settings → Agents**, expand an agent and set **Model** and **Reasoning effort** for new runs. **Auto** uses the model of the chat that opened the app, then the agent’s own setting. **Add model…** accepts any ID your provider offers.

![Codex expanded under Agent status, with separate controls for model and reasoning effort.](agent-settings.png)

### Agent access

**Tool access** starts at **Agent permissions**. A run has nobody to ask, so any action that needs approval is blocked. **Full access** allows the shell, files, the web and connected tools without asking.

## Review from a chat

Chats that support MCP Apps show a card when your agent opens a review.

<img src="review-card.png" width="638" alt="The review card of a movie with 3.3 seconds selected on the filmstrip.">

Click the filmstrip or a finding to pin a moment, then choose **Open in editor**. If nothing opens, choose **Open in browser** or copy the address into a browser on this Mac. The address contains a private key. **Done reviewing** tells your agent that you have finished.

## Find and compare

### Find a previous cut

Search **Library** by name, purpose, title or a phrase someone says. Click a time to open that frame. A movie you renamed, moved or copied keeps its edit.

### Compare saved versions

**Inspector → Earlier versions** lists the last 20 saves, what each one changed, and **Revert**.

If a movie was made from an earlier one, open it and choose **Compare**. For any other pair, use [`framx diff`](tools.md#compare-two-deliveries). **Compare frames** plays both together or steps through them frame by frame. With the same shape, **Split view** lets you drag across them.

## Resolve a failed check

1. In **Library**, choose **Needs review** or **Unchecked**.
2. In **Checks**, select a time to play the seconds around it. Expand the problem to see what is wrong and what helps.
3. Fix it and choose **Save and check**.

Measurements such as flicker are advice. A clean check can still miss an error that both speech models make, as [one of our tests showed](../eval/runs/CHECK.md), so watch the whole clip.

### Leave a problem as it is

If something is intended, such as a still picture under narration, choose **Accept for this clip**. For still pictures, **Accept for clips like this** also covers future clips whose purpose has the same platform and words. Only you can accept, and your agent can only ask. **Forget** takes it back. A new render clears it for that clip.

Missing frames, lost transparency, distorted sound and wrong or unreadable captions cannot be accepted.

## Keep preferences for later edits

framx learns from what you change. If you cut the greeting from two interviews, your agent can learn to open on the main point.

![Memory with two recordings behind a rule about how interviews open. The clips and rules are examples.](memory.png)

- **Saved** holds the rules, settings and spellings in use. You can pause, edit or forget each one.
- **Suggestions** holds what framx has noticed. A rule moves to **Saved** when a second recording supports it, or when you choose **Keep**. A setting needs at least two videos and a clear majority.
- **References** holds cuts to learn from. Add one under **Inspector → For next time → Use as reference** and say what is good about it.
- **Activity** shows recent reviews and problems that keep coming back.

A preference applies to clips with a matching purpose, such as “LinkedIn” or “Interviews”. The first version of a new video starts from your saved settings, and the reply names those it used. What you ask for now always comes first.

Preferences live in `~/Library/Application Support/framx`. Set `FRAMX_DATA` to move them. Each save also gets an *edit cost*, the amount of revision a cut needed, adapted from [PRELUDE](https://arxiv.org/abs/2404.15269). [How memory is tested](../eval/README.md#review-memory)

## Appearance and language

**Settings → Appearance** offers System, Light and Dark, and **English** or **简体中文**. Your own words, titles and file names stay as you wrote them.

## Continue on another Mac

1. Save the edit. In **Inspector → Export → framx backup**, leave **Include original files** on for a self-contained copy. Choose where to put the backup, check the file list and click **Create backup**.
2. Take the whole folder to the other Mac. On Home, choose **Restore backup…** and select the folder containing `framx.json`. If you left out the originals, also choose their folder.
3. Pick where to work. Check the preview and click **Restore project**. Studio opens a new editable copy. Keep any separate originals connected.

The backup can include complete recordings and transcripts, including unused sections. See [what travels and how to take several versions](tools.md#back-up-and-restore-a-project).

## Export to another editor

Choose **Inspector → Export → Export project**, or run:

```bash
framx export clip.mp4
```

This writes `clip project/` beside the movie. The project points to your original files, so keep them in place. framx never overwrites a folder of yours. It writes `clip project 2/` instead.

| File | Use |
| --- | --- |
| `clip.fcpxml` | Final Cut Pro, with crops, moves, layers, levels, fades and ducking |
| `clip.resolve.fcpxml` | The same project for DaVinci Resolve, which reads positions differently |
| `clip.otio` | Premiere Pro 26 or later, with cuts, speeds and layers but no framing |
| `clip.srt`, `clip.en.srt` | Captions, and one file for each subtitle track that viewers switch on |
| `stills/`, `sequences/` | Cards, held frames and rendered graphics |

What changes on the way:

- Followed crops, push-ins, camera moves and moving layers become keyframes.
- Transitions become cross dissolves, and text layers become markers.
- A picture that the movie crops inside the frame appears whole. The export notes name those clips.
- J and L cuts lose their 5 ms crossfades. Waveform graphics and the final loudness pass stay in the movie.

**Tested so far.** DaVinci Resolve 21.2.1 (free, macOS) imported two FCPXML and two OTIO timelines, one of them with media offline. All 118 test projects are valid FCPXML 1.9. Final Cut Pro, Premiere Pro, the separate Resolve file and the keyframes have not been opened in an editor yet. [Results](renderer-notes.md#davinci-resolve-import)

### 剪映 / Jianying draft (experimental)

```sh
framx export clip.mp4 --format jianying
```

This writes a plain [Jianying draft](https://github.com/GuanYixuan/pyJianYingDraft) folder with editable text and subtitles. The sound arrives as finished WAV tracks, transitions become cuts, and crops become keyframes. We have not opened it in Jianying or CapCut yet.
