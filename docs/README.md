# Editing with framx

[Documentation](https://daveyuwang.github.io/framx/en/) | [中文文档](https://daveyuwang.github.io/framx/zh/) | [Setup](setup.md) | [CLI and MCP tools](tools.md) | [Timeline reference](timelines.md)

[Work entirely in chat](agent-workflow.md) | [New clip](#start-from-a-description) | [Agent settings](#model-and-reasoning-effort) | [Review card](#review-from-a-chat) | [Editor](#review-the-timeline) | [Memory](#keep-preferences-for-later-edits)

## Make your first cut

Open [framx](setup.md#install-on-a-mac) with `framx app`. On your first visit, play the Mono sample and try **Edit sample**. You get your own four-shot edit with a score and a wordmark. Changes stay in your copy. You can also enter a brief or choose a file. Nothing runs on an agent until you ask.

To try the chat workflow without your own footage, run `framx sample` in an empty folder. It copies a 12-second product video and soundtrack to `Speaker.mp4`. Open a fresh chat in the same folder and ask for an edit. To use another filename, run `framx sample Another.mp4`. Existing files are kept.

### Cut by time without an agent

Choose a video in **New clip** or **Library** and click **Quick cut**. Drag the handles, set the start and end with I and O, or type seconds. Use the arrow keys on the playhead for one frame and S to split. Reorder the ranges, choose **Play cut**, then **Create cut**. This keeps the source intact and opens the new movie in the editor. It works without speech recognition.

### Cut by sentence

In **Quick cut**, choose **Select by text** for a recording with sound. Start a local transcription or reuse the one on this Mac. The first transcription can download about 1.6 GB. You can close the picker and return while the app is running.

1. Search for a phrase. Use Enter and Shift+Enter to step through matches in context. Play a sentence to hear it in the original recording. Check spellings marked as uncertain.
2. Use **+** to keep each sentence in playback order. Shift-click the end of a range to include the intervening lines. On a phone, tap the selected count to reorder or remove lines.
3. Choose **Play selection** to hear the joins. Adjacent lines keep the pause between them. **Use selection** brings the ranges into Quick cut. You can then trim by hand, toggle **Add captions and SRT**, or undo.
4. Choose **Create cut** or **Copy for agent**. A copied selection carries the source path, version, transcript ID and sentence numbers. After a manual trim, the copy uses your updated times instead.

To cut out a retake, switch **Keep** to **Remove** and mark its lines. **Play joins** auditions the edges. **Remove selection** replaces the current ranges with the rest of the original recording. Undo restores your previous ranges. To remove a single word, use [the chat workflow](agent-workflow.md#cut-out-a-take-or-a-word) or click the word in the saved clip’s script.

### Work with an agent

For chat, choose **Copy for agent** and paste the brief into a trusted conversation. The text includes any selected file paths. To start a run in the app, sign in to your agent’s CLI first.

1. Choose a file on Home or in **New clip**. Write what you want to keep or change.
2. Check the summary. Open **Edit options** to adjust the length, shape, number of cuts or agent, or to switch between **What is said** and **The pictures**.
3. Read the access notice and click **Make the clip**. Open the result in **Library**. New clips go to `~/Movies/framx` by default.

To return to a saved render, run `framx review "/path/to/clip.mp4"`.

### Start from a description

Type a brief on Home or in **New clip**. If a video is selected, remove it or choose **Start from a description**. Describe one change on screen and the last frame you want. New scenes start at 12 seconds and use your saved shape or 16:9.

> Start at street level after the rain. As the camera tilts up, another street folds over the rooftops. End on a reflection in a puddle. Use Blender and show me a low-resolution preview.

To compare approaches before rendering, open **Edit options**, select **Show me a plan before making anything** and click **Ask for a plan**. Reply in **Assistant** or return to **Library → Waiting for your reply**.

![A 12-second scene brief with Edit options expanded, planning enabled and Copy for agent available](new-clip.png)

Open **Video Prompts** below your description to preview up to two shot ideas. Turn on **Include suggested timing** to see a three-part plan. **Copy prompt** copies a draft. Browsing and copying leave your clip request unchanged. You can start without waiting for search. [Search from the terminal or an MCP client](tools.md#video-prompts).

![A 12-second plan for following a light across a rainy street, with a source link and a check for reflections.](video-prompts.png)

Planning and private review turns restrict framx tools and omit automatic full-access flags. The host controls the agent’s other tools and network access. See [available methods and tools](https://daveyuwang.github.io/framx/en/create/#method).

Keep a previous delivery as a separate file if you want to [compare two versions](tools.md#compare-two-deliveries). The comparison runs locally.

### Make a motion title

For a title without footage, choose **New clip → Start from a description → Motion title**. Enter a headline and supporting text. Try **Orbit**, **Wave**, **Stack**, **Marquee** or **Ripple**. **Create clip** makes a movie locally. The preview plays up to three seconds.

To animate a recording, choose **Wave → Add audio…** and select a sound file. The title starts at the beginning of the recording and takes its duration, up to 60 seconds. Shorten it with **Duration (s)**. **Play with sound** previews the animation against the music. Turn off **Move with the soundtrack** to use the regular wave while the audio continues. A title without a soundtrack stays silent.

In an existing edit, choose **Inspector → Text and pictures → Add motion title**. In **Shots**, select the new title to edit it or move it to the opening. The title stays editable when you save. See [motion titles](timelines.md#motion-titles) to create one from chat.

### Appearance

Open **Settings → Appearance** and choose **System**, **Light** or **Dark**. System follows your Mac by default. framx keeps your choice on this Mac. Local reviews follow the app and chat cards follow their host. Changing the theme leaves the picture and your draft untouched.

Under **Language**, choose **English**, **简体中文** or **System**. System follows the browser language, and the review card in chat follows the chat. Changing this setting reloads the settings page and applies to newly opened windows. Your words, titles, saved rules and file names stay as you wrote them. Agent replies and detailed check reports keep their original language.

### Model and reasoning effort

In **Settings → Agents**, expand an agent under **Agent status**. Set **Model** and **Reasoning effort** separately. The change applies to new runs on this Mac. Existing conversations keep their choices.

![Codex expanded under Agent status, with separate model and reasoning controls. Tool access is set to Agent permissions.](agent-settings.png)

- **Model** offers presets and saved IDs. Choose **Add model…**, enter the exact ID and click **Add and use**. For OpenCode use `provider/model`. Select a custom ID to remove it. Your provider checks access at launch.
- **Auto** under Model uses the opening session’s model when available, then the agent’s own setting. Open **Connection details** to check the ID, account, version and executable.
- **Reasoning effort** defaults to `xhigh` for Claude Code and Codex. Choose **Auto** to let the agent decide. OpenCode uses the selected effort as its variant.

Agents can also [read or change app settings](tools.md#app-settings-and-navigation).

### Agent access

The app runs Claude Code, Codex, OpenCode or DeepSeek Harness through its installed CLI and sign-in. New installations use **Agent permissions**. Actions that need approval are blocked. Check **Settings → Agents → Tool access** before you start. **Full access** allows unattended use of the shell, files, web and connected tools. Saved choices survive an upgrade. A run keeps its original permission limit even if another tab grants more access. The agent can save additional material beside the clip and record its source and license.

The app serves the review page on the Mac’s loopback address. With no agent connected you can still create local cuts, revise saved edits and export versions. To edit from a chat or terminal, see the [setup guide](setup.md) and [command reference](tools.md).

### Find a previous cut

In **Library**, search by clip or source name, purpose, title, text overlay or a phrase you remember. framx searches saved captions and available timed dialogue. A movie made without an index may have no recorded speech to search. Results show up to three moments in each movie. Select a time to open the matching frame. Use Back to return to the results. You can also [find the edit in a new chat](agent-workflow.md#find-an-earlier-edit).

You can rename a finished movie in Finder, and **Library** lists it under the new name. A copy or a file moved to another folder or disk keeps its edit too. Ask your agent to open or change it, and the clips, titles and sound are still editable.

### Review from a chat

Choose **Review** on a clip in **Library**. Chats that support MCP Apps can also show a card when your agent calls `review`. The local card previews the rendered video. Chat cards show sampled frames.

<img src="review-card.png" width="638" alt="The local review card for Paris after rain with 3.3 seconds selected on the filmstrip.">

1. Click the filmstrip or a finding with a timestamp to pin a moment. Click the same finding again to clear it. With the filmstrip focused, use the arrow keys to move between samples and Escape to clear the pin.
2. Choose **Open in editor** or press Enter on the filmstrip. You can open the editor again after closing it. If your browser creates a second tab, it shows the same unsaved changes. Continue in one of the two.
3. If framx can’t confirm the editor opened, use **Open in browser** or copy the address into a browser on the same Mac. The link contains a private session key.

**Done reviewing** returns you to the library in the app. In chat, it tells the agent you’ve finished.

## Review the timeline

![A title dragged above a jellyfish with text timing, position and size open in Inspector](editor.png)

In [the screen recording](examples/studio.mp4), dragging the title moves it across the picture. The title has its own strip on T1. The music stays on M1. Open **Inspector** to set an exact position. To ask an agent to reframe the shot, open **Assistant → Protect**, select **Keep the audio mix** and send the request.

[Compare revisions](#review-a-proposed-edit) | [View the editor in light mode](editor-light.png)

Drag the ruler to seek or press `[` and `]` to jump between cuts. A zoomed timeline comes along. Press F to focus on the picture and timeline, then Escape to bring the panels back. Press Delete to remove the shot, title, picture or sound you selected, and Cmd+S to save and render. For cuts without speech, select a video clip to open **Inspector**. Adjust **Timing** or **Framing**, or use the **…** menu beside the filename to move or remove it. **Whole video** groups settings such as format and sound.

| To change | In the editor |
| --- | --- |
| Spoken words | Click a word to trim, omit, mute or correct it. A muted word stays in the script with a line through it. In **Source transcript**, click a sentence’s time to hear it, then **+** to add it. **Edit here** opens the controls for the word at the playhead. |
| Shots and timing | Add, trim, reorder or drop clips. Change speed, transitions, crop focus and framing, or hold the frame at the playhead. Check **Smooth motion** on a slowed clip so that it moves in every frame. |
| Faces and private details | Select a clip and open **Blur** in **Inspector**. Check **Blur faces**, and choose **Apply to all clips** to hide them everywhere. To cover an address or a key on screen, choose **Add area** and drag the box over it. The player shows an area at once, and blurred faces after a preview or a save. |
| Subtitles | Click a line on the **ST** track to edit its text and times. **Preview subtitle** plays the draft with half a second of context on each side when available. To start a track, open **Inspector → Text and pictures → Add subtitle at playhead**. |
| Graphics and audio | Add text or a picture at the playhead. Adjust its position and timing. Set a title’s color, box and weight. Add music and set its fade, level under speech and ducking. Use a timeline for custom overlay placement, video overlays and fades. |
| A larger revision | Describe the change in the assistant panel. Inspect the proposal and accept or discard it. |

**Preview changes** plays the draft. **Undo** and **Redo** cover trims, text changes and slider adjustments. **Save and render** writes the edit to the same output path, and the player stays where it is.

framx stores unsaved changes while you work. Close the page or end the agent session and open the clip again to continue. **Library** marks clips that have them. **Undo** then shows the saved cut and **Discard** drops your changes. An agent you ask in chat sees them and can start its next version from them. If an agent makes a new version in the meantime, open it and choose **Add to this version**. Where you both changed the same thing, your value stays, and **Undo** shows the agent’s version alone. framx names any change that does not fit. It stays with the version you made it to, under **Inspector → Earlier versions**.

### Place media and edit the picture

Open **Assets** beside the script. **Import media** links to the original files. Dropping a file copies it into an **Assets** folder beside your new clips. Preview a file before choosing where to put it. Only media placed in the cut reopens with the project.

| Action | Where the material goes |
| --- | --- |
| Drag to V1 or choose **Insert** | A new shot after the drop target or current shot |
| Drag to the picture or choose **Overlay** | A layer at the playhead, with the original soundtrack intact |
| Choose **Audio** | A separate sound track at the playhead |

On the picture, drag titles, graphics or subtitles. Drag a corner to resize. Captions keep clear of text in the footage, such as a name plate, until you give them a place of your own. For precise adjustments, use **Inspector** or the arrow keys. **Crop on canvas** shows the source and its framing box. Choose **Safe area** to check approximate title or app boundaries. Guides never appear in your export.

**Live draft** updates locally while you edit. Titles, captions, transitions and the colors of each shot look as they will in the movie. Use **Preview changes** to see other effects and to hear the rendered audio. When the browser cannot play the source or represent an effect, Studio keeps the last saved video visible and labels it.

### Trim and split on the timeline

Drag a clip edge to trim or the middle to move it. V1 reorders shots. Text, subtitles and free audio use output time. For a pinned sound, choose **Keep at fixed time** first. **Snap** attracts edges to the playhead, other edits and beat markers. Hold Option to bypass it. Press S to split at a frame or the nearest boundary between words. The second part goes on with the shot’s zoom or camera move. When you trim a shot instead, its whole zoom plays in the new length.

When you remove, trim or reorder shots, the other tracks keep their times. **Inspector** then counts the items that no longer sit on their shots. Choose **Move with the shots** to put titles, pictures, subtitles and effects back in one step. What was on a removed shot leaves with it. Music and narration stay in place.

Zoom with the slider or Cmd/Ctrl + wheel, down to single frames in a cut of any length, and use **Fit** to see the entire cut. Focus a clip with Tab to nudge its start with comma or period. Add Shift for its end. Option + Left or Right moves it. One drag makes one Undo step. Escape abandons the drag.

### Review the shot order

Switch **Timeline** to **Shots**. The tiles use frames from the saved movie. Click one to inspect it or play the shot. Drag it, use its arrow buttons or press Option with Left or Right to move it. Remove a shot with Delete or its button and **Restore** it to compare orders. **Preview changes** renders the current draft with its graphics and audio.

Choose **Ask** on a shot to give **Assistant** its position and timing. You can send the request to a connected agent or save the edit and use **Copy for agent** to continue in chat. If you split or remove that shot, check the selection again.

### Mark a detail

Pause on a saved cut and press **M** or choose **Note**. Step by one frame or scrub. Click the logo, caption or face you mean, or leave the whole frame selected. With the picture focused, arrow keys move the point by 1% and Shift moves it by 5%. Type your request and choose **Attach note**.

Review up to eight notes in **Assistant**. Select a note to change its time, point or text. Add any overall direction and choose **Protect** to specify what to keep. **Send** shares the request with the connected agent, which can inspect those frames. **Copy for agent** puts the instructions and path on the clipboard. Unsent notes stay in this tab until you leave the editor. If the edit changes, undo the draft or mark the new saved version.

### Compare saved versions

**Inspector → Earlier versions** lists the last 20 saves of the open movie. Expand a row to see what that save changed, with old and new values. **Revert** brings a version back and adds the one it replaces to the list.

When a chat revision has its own file or a cut came from **Video versions**, open the new file and choose **Compare** in the top bar. The original file name opens the previous edit. Expand the change list to see the actual timeline changes, measured intervals and protection results. The player includes extra context for previewing a change. Use **Before** and **After** for playback, or **Play A/B** when highlights are available.

Choose **Compare frames** to play both videos together or step through the shared section one frame at a time. Choose **After audio**, **Before audio** or **Muted** as you watch. For two videos with the same shape, **Split view** lets you drag across them. Press Space on either slider to play or pause. Use the arrow keys on the time slider to step, then choose **Back to player** to stay at that point. The comparison never replaces either movie. If either file moved or changed, the earlier verdict is unavailable. Use [a new comparison](tools.md#compare-two-deliveries) on the files you now have.

### Export video versions

Save your changes, then choose **Inspector → Export → Video versions**. Pick the sizes. **Auto** fills each frame, in shots and in B-roll, and keeps people and titles in view. Titles, logos and name plates keep a readable size and move clear of the captions. The other choices blur the background, add bars or always crop. Open **Check framing** and scrub to a face, title or logo. Choose a size and shot. **Choose crop centre** lets you drag the frame over the source or set the horizontal and vertical position. For a picture overlay, choose how much to include and where to place it. Check the other sizes, apply the changes, then choose **Create versions**. A link in **Library** returns to an active export while this local app is running. Cancellation leaves completed versions available. Open each one to check titles, faces and captions. The mix verdict compares audio with the saved movie. For full editorial checks, use [the CLI](agent-workflow.md#deliver-several-sizes).

To change the shape of the saved edit itself, pick one in **Inspector → Format**. With **Fill** on **Auto**, shots, titles and pictures are laid out as above, and the player shows the result, usually within a second. A long video can take longer the first time. Move a title or picture if you like, then save. It stays where you put it, and the old shape keeps its own layout until you save.

For a file size limit, enter **Limit per video (MB)** before creating versions. Each movie is measured separately. Subtitle files are extra. Leave the field empty for normal encoding. Review any small text or busy movement when the limit is tight. See [how file limits work](agent-workflow.md#fit-a-file-limit).

## Review a creative goal

For a single visual clip up to 20 seconds, select **Review the first cut against my brief** in **New clip**. Choose Codex or Claude Code. Your original request is enough. Play the first cut while framx checks possible changes to framing, timing or a title. If there’s a useful comparison, one call sends the brief and sampled pictures to your agent. Open **Assistant → Compare cuts** to see the result. Audio stays local.

Use the same **Assistant** field for feedback and edits. “Does the title spoil the reveal?” asks for an observation with a timestamp. “Move the title to the last second” requests an edit. You can also ask the agent to compare the cut with the original brief and suggest a change if needed.

The selected agent reads your request and timeline. For a visual review, Codex or Claude Code can receive sampled frames in up to two additional calls. A feedback-only review leaves the cut unchanged.

Click the **Original** and **Result** timestamps to inspect the two frames. Use **Play A/B** for the change and **Full video** for context. Choose **Use this cut** to save the result or keep your original. [Request a visual comparison from an agent or terminal](tools.md#self-review).

## Review a proposed edit

For an edit request in **Assistant**, framx compares the proposal with the saved movie. If you have unsaved edits, it renders your draft privately and uses that as the starting point. With **Allow cuts**, a protection covers only what both versions still have.

1. Switch between **Before** and **After** at the same timecode. A deletion starts on the old side.
2. If there are highlights, choose **Play A/B** to watch both versions in sequence. **All changes** lists the excerpts. **Full video** lets you check the rest of the movie.
3. If a protection fails or framx can’t verify it, **Use this cut** stays unavailable. **Request a repair** sends the findings, your original request and the protections back to the agent.
4. Choose **Use this cut** to accept and record the review. **Keep preference** confirms a preference immediately. Closing the proposal leaves your draft and undo history in place.

An approximate picture match can miss small edits. Listen through uncertain sound changes and check names on screen. [Comparison limits](tools.md#compare-two-deliveries)

## Resolve a failed check

1. In **Library**, select **Needs review** for clips with findings or **Unchecked** for clips awaiting a check.
2. In **Checks**, select a timestamp to jump there. The play button beside it plays up to eight seconds of context. **Resume** continues a paused passage to the same endpoint.
3. Expand the issue to read what is wrong and what to do about it. **Show clip** opens the affected clip, with a choice of sides at a cut. **Show audio track** opens the controls for a named track.
4. Choose **Save and check** to render and check the revised version. **Library** shows the result, including checks run from a terminal or chat.

**NOT READY** means an issue is still open. Check the picture, sound, framing and captions at the marked times. Measurements such as exposure changes and flicker are advisory. Even a **READY** clip deserves a listen. In the [check evaluation](../eval/runs/CHECK.md), both speech models missed the same transcription error.

### Leave a problem as it is

If a finding is intentional, such as a still picture under narration, expand it and choose **Accept for this clip**. It moves to **Accepted by you**. A new render or `adopt` clears that clip-specific exception. Choose **Forget** there or in **Memory** to put the finding back.

For a still picture, **Accept for clips like this** also applies to future clips with a matching purpose. For example, “TikTok reading of a short story for kids” matches “TikTok reading of a short story”.

<details>
<summary>How purpose matching works</summary>

The new purpose must include every platform and significant word in the original. If the original names no platform, the new purpose must also omit platforms. Small words such as “of”, “a” and “for” drop out. “Not”, “no”, “under” and “over” count. A platform-only purpose such as “TikTok” covers clips naming the same platforms with no other words.

</details>

Only you can accept an issue. An agent can use `ask_to_accept` with a finding number from its latest `check_video` report. Review its reason and accept or decline. The agent can remove an accepted exception with `forget`. A declined request stays declined.

Missing frames, lost transparency, distorted audio and incorrect, unreadable or mistimed captions require a fix. This includes captions that linger past a cut or fall under a phone app’s controls when the purpose names TikTok, Instagram, Reels or Shorts.

## Keep preferences for later edits

Review and save your edits as usual. Your agent can learn editing rules from those reviews. For example, if you cut the greeting from two different recordings for LinkedIn, your agent can learn to open on the main point. Open **Memory** to see the evidence or change a rule. Use **Add rule** whenever you already know what you want.

![The expanded review count in Memory lists two recordings behind an interview opening rule. The clips and rules are examples.](memory.png)

- **Saved** groups rules, settings and spellings. Search by text or filter by purpose. Each group shows its matching count. Choose **Clear filters** if nothing matches. Pause a rule to stop using it on future requests. Resume brings it back. Editing the instruction or moving it to a different purpose clears the old supporting reviews for that rule.
- **Suggestions** shows repeated choices and proposed rules. Expand the review count to see the evidence. A setting needs agreement from at least two source videos and a strict majority of sources that changed that setting. The latest choice per source counts. Changes you save in Studio and changes your agent makes to a finished movie both count. A version in another shape does not. Close numbers agree, and size, position and color in a caption look count separately. Videos with no purpose suggest settings for every clip, except the aspect ratio and length. Your agent sees these settings too. It starts from them and asks once whether to keep them. Choose **Keep** to save one, or **Dismiss** to hide it. Expand **Dismissed** to restore a suggestion while its evidence still holds.
- **References** holds approved cuts and revision examples. Add a note about what the agent should learn from the example.
- **Activity** shows recent manual reviews, recurring check findings and exceptions you accepted. Forgetting a preference leaves the underlying review log in place.

In **New clip**, enter the purpose and expand the saved rules below it. These are the confirmed rules included directly in the agent brief. The agent can consult its profile tool for other preferences, inferred rules and examples. Your current instructions take priority.

### How preferences apply

- **Platform defaults.** A LinkedIn review can set the aspect ratio, captions and their style, title look, loudness, speech cleanup, fades, music level, end card or target length for the next LinkedIn clip. Purposes without a platform match by their wording.
- **First versions.** A new video starts from your saved settings, whether the agent cuts by time, removes a sentence or writes a whole timeline. The reply names the settings it used. Captions and speech cleanup apply where someone speaks. If you ask for one change to a whole recording and give no purpose, such as muting a word, its shape and sound stay as they are and framx adds no captions or fades.
- **Titles.** A saved title look sets the size, color, box and weight of a new title that gives none of them. Titles you add in the editor start with it too. A label in a corner keeps its own size.
- **Editorial preferences.** The agent can use [`learn_rules`](tools.md#review-and-remember) after review or when starting another edit for the same purpose. A rule inferred from one video stays in **Suggestions**. It moves to **Saved** when a second source supports it or you choose **Keep**. Repeated saves of one recording count once. For the opening rule, a new scan also checks whether you restored the opening. The agent can infer other choices from your notes and changes. Check those interpretations in **Memory**.
- **Reference cuts.** Choose **Use as reference** under **Inspector** for a saved edit, or import a finished clip with `framx reference`. Include a reason so the next agent knows which part to emulate. framx also keeps [how the film is cut to its music](agent-workflow.md#follow-the-rhythm-of-a-film).

Each save records what changed on the timeline. You see the list under **What changed**, and your agent reads the same one. The *edit cost* of a save, adapted from PRELUDE, measures how much revision a cut needed. It is the word-level edit distance between the old and new cuts, plus one for each changed setting, corrected caption word and changed clip, picture, title or sound. [PRELUDE](https://arxiv.org/abs/2404.15269) | [Memory evaluation](../eval/README.md#review-memory)

Preferences and review logs live in `~/Library/Application Support/framx`. Set `FRAMX_DATA` to move them.

## Export to another editor

Choose **Export project** under **Inspector** in the editor. From the terminal, use the rendered clip’s path.

```bash
framx export clip.mp4
```

The resulting `clip project/` folder points back to the original source files. Keep those files in place. A later export of the same movie updates that folder. If the folder is yours, holds the project of another movie such as `clip.mov`, or has a file that you saved there from Final Cut Pro, framx leaves it alone and writes `clip project 2/`.

| Output | Use |
| --- | --- |
| `clip.fcpxml` | Final Cut Pro. Keeps crops, moves, overlay placement, audio levels, fades and music ducking. |
| `clip.resolve.fcpxml` | The same project for DaVinci Resolve, which reads positions differently. |
| `clip.otio` | Premiere Pro 26+. Carries the cuts, speeds and layers in OpenTimelineIO format, without framing. |
| `clip.srt` | Import the captions and subtitles as a separate track when present. |
| `clip.en.srt` | One file for each subtitle track viewers switch on, named by its language. |
| `stills/` and `sequences/` | Created as needed for cards, held frames and ProRes 4444 renders of numbered image sequences. |

Read the export notes and compare the imported timeline with the movie. Check framing, blends and retiming. Both FCPXML files ask for Optical Flow where the movie has smooth slow motion. A crop that follows someone, a push-in, a camera and an overlay that moves become position and scale keyframes in both FCPXML files. Pictures are placed and scaled, never cropped, so where the movie shows part of one inside the frame, the rest appears beside it. The notes name those clips. Transitions become cross dissolves and text overlays become markers. In FCPXML, J and L cuts export as split clip audio without their 5 ms crossfades, and pinned cues connect to their clip (or to the clip playing at their start when a lead-in begins earlier). OTIO keeps both in `framx` metadata, and both formats omit lost cues. The final loudness pass and waveform overlays stay in the rendered video.

### 剪映 / Jianying draft (experimental)

```sh
framx export clip.mp4 --format jianying
```

Use the new folder as a separate project for tools that support plain [Jianying draft JSON](https://github.com/GuanYixuan/pyJianYingDraft). Each export writes `draft_content.json`, `draft_meta_info.json` and any generated media. Original pictures stay linked. The command leaves your desktop library alone. Keep the folder together with its linked files.

Text and subtitles remain editable. Picture sound is muted because the separate 48 kHz WAV tracks already contain the mix, including fades and ducking. Voice cleanup combines the speech tracks. Crops and moves of a picture become position and scale keyframes. Transitions become cuts at their midpoints. Check colours, motion, layer order and typography against the movie. Tests read both files, reconstruct the timeline and sum the WAV tracks. Opening in Jianying or CapCut remains unverified. This exporter targets the plain JSON layout only.

<details>
<summary>Which imports have been tested?</summary>

DaVinci Resolve 21.2.1 (free, macOS) imported two FCPXML and two OTIO timelines. The larger edit retained the source in-points, dissolve, held frame and title. Importing its SRT separately preserved caption text and timing in both formats. A smaller FCPXML timeline showed Media Offline. Native import into Final Cut Pro and Premiere Pro remains unverified. Mixed-frame-rate coverage is limited. Tests lay the source pictures where each project file puts them and compare the result with the movie’s frames. 118 project files from 59 edits are valid against Apple’s definition of FCPXML 1.9. The separate file for Resolve and the keyframes have not been opened in an editor yet. [Frame, audio and subtitle results](renderer-notes.md#davinci-resolve-import)

</details>
