# Editing with framx

[Project home](../README.md) · [Setup](setup.md) · [CLI and MCP tools](tools.md) · [Timeline reference](timelines.md)

## Make your first cut

1. Run `framx app` and choose a recording. Add other footage or a music track if the edit needs them.
2. Describe the audience, the length, and what to keep. For a talk, name the argument and the example you want to hear. For a montage, describe the action and where the pace should change. For an explainer, give the figures and what the viewer should take away. The agent can draw graphics with code, add a narrator with a Mac voice, find music, and make pictures and short shots with a [generation service](setup.md#image-and-video-generation).
3. Pick a signed-in agent and start the edit. Follow its choices in the transcript and timeline. Ask for up to five candidates to get cuts from different parts of the recording.
4. Open the result in the editor. New clips are saved in `~/Movies/framx`. To return to a particular render, run `framx review /path/to/clip.mp4`.

**Watch a complete edit.** In the [webinar demo](demo.gif), Claude Code turns a three-minute recording into a 45-second LinkedIn clip. The run took 3 minutes 28 seconds with the recording already indexed. The webinar uses slides and two synthesized Mac voices.

### Agent access

The app runs Claude Code, Codex, OpenCode or DeepSeek Harness through its installed CLI and sign-in. By default, an unattended run can use the agent’s shell, downloads and connected accounts. Choose your agent’s own permission settings in **Settings** to restrict its access. The agent can save additional material beside the clip and record its source and license.

The app serves the review page on the Mac’s loopback address. With no agent connected you can still open existing renders for review. To edit from a chat or terminal, see the [setup guide](setup.md) and [command reference](tools.md).

### Review from a chat

When an agent in a chat calls `review`, it opens the clip in the app. A chat that supports MCP Apps also shows a card with a frame of the clip, its length and shape, and the check result. **Open in editor** opens the clip in the app, and **Done reviewing** tells the agent you are finished. Claude’s desktop app does not pass the card’s requests to framx, so there **Done reviewing** posts “I’m done reviewing” and the clip’s name as a chat message.

## Review the timeline

![A film cut from four files, open in the editor: the clips, an overlay drawn in code, captions, two voice tracks, and the music with beat markers and section letters](editor.png)

The timeline aligns the video, captions, titles, original audio, voice-overs and music. Waveforms show the tracks as mixed. Beat markers and section letters show where a cut falls in the song.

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

An agent that leaves a problem can ask you to accept it with `ask_to_accept`, naming it by its number in the agent's latest `check_video` report; if you accept it before the agent asks, the agent is told to check again. Its reason appears under the issue, marked as the agent's, beside the accept buttons and **Decline**. The agent can only ask: the problem stays until you accept it. The agent's `forget` removes only problems you accepted, never its own ask or your **Decline**. **Forget** under **Accepted by you** or on **What framx remembers** puts the problem back on the list.

Missing frames, lost transparency, distorted sound, and captions that are wrong, unreadable, mistimed or left on screen past a cut cannot be accepted. Captions under a phone app's buttons cannot be accepted when the clip's purpose names TikTok, Instagram, Reels or Shorts anywhere, even beside another platform. Accepted problems are kept in `exceptions.json` in framx's data folder, apart from `profile.json`, so going back to framx 0.4 on the same folder neither breaks it nor erases them.

## Keep preferences for later edits

After a save, choose which changes to remember. **What framx remembers** lists saved settings, spelling corrections, rules, reference cuts and revision examples. You can forget individual entries there.

- **Platform defaults.** A LinkedIn review can set the aspect ratio, caption style, music level, end card or target length for the next LinkedIn clip. Purposes without a platform match by their wording.
- **Editorial preferences.** The agent reads review changes through `feedback`. A rule it infers stays tentative until a second video supports it or you confirm it. framx can also ask what a platform’s clips should keep and how long they should be.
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
