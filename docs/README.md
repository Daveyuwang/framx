# Editing with framx

[Documentation](https://daveyuwang.github.io/framx/en/) | [中文文档](https://daveyuwang.github.io/framx/zh/) | [Setup](setup.md) | [CLI and MCP tools](tools.md) | [Timeline reference](timelines.md)

## Make your first cut

1. Run `framx app` and choose **New clip**. Select a recording or **Start from a description**. You can add images, footage and music in either case.
2. Describe the audience, the length, and what to keep. For a talk, name the argument and the example you want to hear. For a montage, describe the action and where the pace should change. For an explainer, give the figures and what the viewer should take away. The agent can draw graphics with code, add a narrator with a Mac voice, find music, and make pictures and short shots with a [generation service](setup.md#image-and-video-generation).
3. Pick a signed-in agent and start the edit. Follow its choices in the transcript and timeline. Ask for up to five candidates to get cuts from different parts of the recording.
4. Open the result in the editor. New clips are saved in `~/Movies/framx`. To return to a particular render, run `framx review /path/to/clip.mp4`.

**Watch a complete edit.** In the [webinar demo](demo.gif), Claude Code turns a three-minute recording into a 45-second LinkedIn clip. The run took 3 minutes 28 seconds with the recording already indexed. The webinar uses slides and two synthesized Mac voices.

### Start from a description

Give the agent a short brief such as “Make a rainy Paris street open like a book to reveal a glass garden.” State any constraints in the same box, including required tools, local paths, approved links, style or budget. New scenes start at 12 seconds and use your saved shape or 16:9. Change either in the form.

Choose **Show me a plan before making anything** to compare approaches first. Reply in **Assistant** or reopen the conversation under **Waiting for your reply** on Home. Otherwise the agent can choose tools and start a preview. Planning and private review turns limit framx tools and omit automatic full-access flags. The host still controls the agent’s other tools and network access.

Keep a previous delivery as a separate file if you want to [compare two versions](tools.md#compare-two-deliveries). The comparison runs locally.

### Appearance

Open **Settings → Appearance** and choose **System**, **Light** or **Dark**. System follows your Mac by default. framx keeps your choice on this Mac. Local reviews follow the app and chat cards follow their host. Changing the theme leaves the picture and your draft untouched.

### Model and reasoning effort

In **Settings → Agents**, expand an agent under **Agent status**. Choose a preset or select **Add model…**, paste the exact ID and choose **Add and use**. Select a saved custom ID to remove it. Claude presets show their version. Codex lists local models when available. Open **Connection details** for the account, exact model ID, version and executable. Your provider checks access when the run starts.

**Auto** under Model uses the opening session’s model when available, then the agent’s own setting. Claude Code and Codex start with `xhigh` reasoning. **Auto** under Reasoning effort lets the agent decide. OpenCode takes a provider/model ID and uses the selected effort as its variant. Choose a variant the provider supports.

These choices apply to new runs on this Mac. Existing conversations keep their original choices. Agents can also [read or change app settings](tools.md#app-settings-and-navigation).

### Agent access

The app runs Claude Code, Codex, OpenCode or DeepSeek Harness through its installed CLI and sign-in. By default, an unattended run can use the agent’s shell, downloads and connected accounts. To restrict access, open **Settings → Agents** and set **Tool access** to **Agent permissions**. The agent can save additional material beside the clip and record its source and license.

The app serves the review page on the Mac’s loopback address. With no agent connected you can still open existing renders for review. To edit from a chat or terminal, see the [setup guide](setup.md) and [command reference](tools.md).

### Review from a chat

When an agent calls `review`, framx opens the clip in the app. Chats with MCP Apps can also show a card. To review a clip yourself, search the library and choose **Review** on its thumbnail. The local card previews frames from the rendered video. In chat the card follows the host theme and shows sampled frames.

Click the filmstrip to pin a moment. With the strip focused, use the arrow keys to browse, Escape to clear the selection and Enter to open the editor. **Open in editor** takes you to the selected time. From chat, framx tries to bring the matching editor forward. Browsers can open a second tab instead. Unsaved changes stay in their original tab. If the window is closed, choose **Open in editor** again.

If framx cannot confirm the editor opened, choose **Open in browser** or copy the address into a browser on the same Mac. Keep that address private. **Done reviewing** returns a local review to the library. In a chat it tells the agent you are finished, through a chat message if the host blocks tool calls.

## Review the timeline

![A film cut from four files, open in the editor: the clips, an overlay drawn in code, captions, two voice tracks, and the music with beat markers and section letters](editor.png)

The timeline aligns the video, captions, titles, original audio, voice-overs and music. Waveforms show the tracks as mixed. Beat markers and section letters show where a cut falls in the song.

Drag the ruler to seek or press `[` and `]` to jump between cuts. Press F to focus on the picture and timeline, then Escape to bring the panels back. Select a clip to reveal its timing controls.

| To change | In the editor |
| --- | --- |
| Spoken words | Click a word to trim, omit or correct it. In **Source transcript**, click a sentence’s time to hear it, then **+** to add it. **Edit here** opens the controls for the word at the playhead. |
| Shots and timing | Add, trim, reorder or drop clips. Change speed, transitions, crop focus and framing, or hold the frame at the playhead. |
| Graphics and audio | Add text or a picture at the playhead. Adjust its position and timing. Add music and set its fade, level under speech and ducking. Use a timeline for custom overlay placement, video overlays and fades. |
| A larger revision | Describe the change in the assistant panel. Inspect the proposal and accept or discard it. |

**Preview changes** plays the draft. **Undo** and **Redo** cover trims, text changes and slider adjustments. **Save and render** writes the edit to the same output path.

## Resolve a failed check

1. On Home, open **Needs review** for clips with findings or **Unchecked** for clips awaiting a check.
2. In **Checks**, select a timestamp to jump there. The play button beside it plays up to eight seconds of context. **Resume** continues a paused passage to the same endpoint.
3. Expand the issue. **Show clip** opens the affected clip, with a choice of sides at a cut. **Show audio track** opens the controls for a named track.
4. Choose **Save and check** to render and check the revised version. Home shows that result, including checks run from a terminal or chat.

The check reports **READY** or **NOT READY** with findings about caption text and timing, clipped words, framing, still pictures, music joins, distortion, dead air, and frames or transparency lost in a change after the render. Its measurements, which do not hold a video back, point at stretches of one colour, exposure jumps at cuts, flicker, hard-to-read text and text inside AI-generated pictures. A disputed caption may need a human listen. The [check evaluation](../eval/runs/CHECK.md) includes a real transcription error that both speech models missed.

### Leave a problem as it is

Some findings are what the clip should have, such as a still title card under a narrated post. Expand the issue and choose **Accept for this clip**. For a still picture, **Accept for clips like this** also covers later clips whose purpose is like this clip's: it names every platform this clip's purpose names, or no platform when this clip's names none, and contains every other word of this clip's purpose, in any language, except small words such as "of", "a" and "for". Words such as "not", "no", "under" and "over" count. A purpose that names only platforms, such as "TikTok", covers only clips whose purpose names those platforms and no other words. "TikTok reading of a short story for kids" is like "TikTok reading of a short story". The check then lists the problem under **Accepted by you** as accepted, not fixed, and says **READY** when nothing else is left. A new render or `adopt` of the clip brings back a problem accepted for that clip.

An agent that leaves a problem can ask you to accept it with `ask_to_accept`, naming it by its number in the agent's latest `check_video` report; if you accept it before the agent asks, the agent is told to check again. Its reason appears under the issue, marked as the agent's, beside the accept buttons and **Decline**. The agent can only ask: the problem stays until you accept it. The agent's `forget` removes only problems you accepted, never its own ask or your **Decline**. **Forget** under **Accepted by you** or on **Memory** puts the problem back on the list.

Missing frames, lost transparency, distorted sound, and captions that are wrong, unreadable, mistimed or left on screen past a cut cannot be accepted. Captions under a phone app's buttons cannot be accepted when the clip's purpose names TikTok, Instagram, Reels or Shorts anywhere, even beside another platform. Accepted problems are kept in `exceptions.json` in framx's data folder, apart from `profile.json`, so going back to framx 0.4 on the same folder neither breaks it nor erases them.

## Keep preferences for later edits

Review and save your edits as usual. Your agent can learn editing rules from those reviews. For example, if you cut the greeting from two different recordings for LinkedIn, your agent can learn to open on the main point. Open **Memory** to see the evidence or change a rule. Use **Add rule** whenever you already know what you want.

- **Saved** groups rules, settings and spellings. Search by text or filter by purpose. Each group shows its matching count. Choose **Clear filters** if nothing matches. Pause a rule to stop using it on future requests. Resume brings it back. Editing the instruction or moving it to a different purpose clears the old supporting reviews for that rule.
- **Suggestions** shows repeated choices and proposed rules. Expand the review count to see the evidence. A setting needs agreement from at least two source videos and a strict majority of sources that changed that setting. The latest choice per source counts. Choose **Keep** to save it, or **Dismiss** to hide it. Expand **Dismissed** to restore a suggestion while its evidence still holds.
- **References** holds approved cuts and revision examples. Add a note about what the agent should learn from the example.
- **Activity** shows recent manual reviews, recurring check findings and exceptions you accepted. Forgetting a preference leaves the underlying review log in place.

In **New clip**, enter the purpose and expand the saved rules below it. These are the confirmed rules included directly in the agent brief. The agent can consult its profile tool for other preferences, inferred rules and examples. Your current instructions take priority.

### How preferences apply

- **Platform defaults.** A LinkedIn review can set the aspect ratio, caption style, music level, end card or target length for the next LinkedIn clip. Purposes without a platform match by their wording.
- **Editorial preferences.** The agent can use [`learn_rules`](tools.md#review-and-remember) after review or when starting another edit for the same purpose. A rule inferred from one video stays in **Suggestions**. It moves to **Saved** when a second source supports it or you choose **Keep**. Repeated saves of one recording count once. For the opening rule, a new scan also checks whether you restored the opening. The agent can infer other choices from your notes and changes. Check those interpretations in **Memory**.
- **Reference cuts.** Choose **Use as reference** under **Settings** for a saved edit, or import a finished clip with `framx reference`. Include a reason so the next agent knows which part to emulate.

Each save records the word-level edit distance between the old and new cuts, plus changes to settings, captions, clips, sound and text. This *edit cost*, adapted from PRELUDE, measures how much revision a cut needed. [PRELUDE](https://arxiv.org/abs/2404.15269) · [Memory evaluation](../eval/README.md#review-memory)

Preferences and review logs live in `~/Library/Application Support/framx`. Set `FRAMX_DATA` to move them.

## Export to another editor

Choose **Export project** under **Settings** in the editor. From the terminal, use the rendered clip’s path.

```bash
framx export clip.mp4
```

The resulting `clip project/` folder points back to the original source files. Keep those files in place.

| Output | Use |
| --- | --- |
| `clip.fcpxml` | Final Cut Pro or DaVinci Resolve. Keeps crop focus, overlay placement, audio levels, fades and music ducking. |
| `clip.otio` | Premiere Pro 26+ or DaVinci Resolve. Carries the timeline in OpenTimelineIO format. |
| `clip.srt` | Import the captions and subtitles as a separate track when present. |
| `stills/` and `sequences/` | Created as needed for cards, held frames and ProRes 4444 renders of numbered image sequences. |

Read the export notes for the current edit. For example, transitions become cross dissolves, text overlays become markers and subject-following crops become centered crops. The final loudness pass and waveform overlays stay in the rendered video. DaVinci Resolve 21.2.1 (free, macOS) imported two FCPXML and two OTIO timelines. The larger edit retained the source in-points, dissolve, held frame and title. Importing its SRT separately preserved the caption text and timing in both formats. Check framing, blends and retiming against the render. A smaller FCPXML timeline showed Media Offline. Native import into Final Cut Pro and Premiere Pro remains unverified. Mixed-frame-rate coverage is limited. [Frame, audio and subtitle results](renderer-notes.md#davinci-resolve-import)

## Review a proposed edit

Ask for changes in **Assistant**. A saved cut uses the movie on disk. With unsaved edits, framx renders your draft privately and compares the proposal with that version. Open **Protect parts of the edit** to preserve the audio mix or picture. Select **Allow trims at either end** to compare just the retained part.

Use **Before** and **After** to check the same moment. A deletion starts on the old side. When highlights are available, choose a topic or use **Play A/B** to play the original and revision in sequence. Use **All changes** for the entire list of excerpts or **Full video** for context. Choose **Keep preference** to confirm a preference immediately. Accepting a cut records the review. Your agent can later use that review as evidence for an inferred rule. A failed or uncertain protection blocks **Use this cut**. **Request a repair** sends the findings back with the original request and protections. You decide when to try again. Closing the proposal leaves your draft and undo history in place.

An approximate picture match can miss small edits. Listen through uncertain sound changes and check names on screen. [Comparison limits](tools.md#compare-two-deliveries)
