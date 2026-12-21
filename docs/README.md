# Editing with framx

[Documentation](https://daveyuwang.github.io/framx/en/) | [中文文档](https://daveyuwang.github.io/framx/zh/) | [Setup](setup.md) | [CLI and MCP tools](tools.md) | [Timeline reference](timelines.md)

[New clip](#start-from-a-description) | [Agent settings](#model-and-reasoning-effort) | [Review card](#review-from-a-chat) | [Editor](#review-the-timeline) | [Memory](#keep-preferences-for-later-edits)

## Make your first cut

Open [framx](setup.md#install-on-a-mac) with `framx app`. Sign in to your agent’s CLI before starting an edit.

1. Open **New clip → Choose a file…**. For a talk, choose **What is said** and name one claim and the example that supports it. For a montage, choose **The pictures** and say where the pace should change.
2. Set the length and shape. To get different cuts from one recording, set **How many clips** to a number from one to five.
3. Choose your agent and click **Make the clip** for one cut. Open the result in **Library**. New clips go to `~/Movies/framx` by default.

To return to a saved render, run `framx review "/path/to/clip.mp4"`.

### Start from a description

In **New clip**, choose **Start from a description**. Describe one change on screen and the last frame you want. New scenes start at 12 seconds and use your saved shape or 16:9.

> Start at street level after the rain. As the camera tilts up, another street folds over the rooftops. End on a reflection in a puddle. Use Blender and show me a low-resolution preview.

To compare approaches before rendering, select **Show me a plan before making anything** and click **Ask for a plan**. Reply in **Assistant** or return to **Library → Waiting for your reply**.

![A 12-second scene brief with planning enabled, a saved rule for short films and Codex selected](new-clip.png)

Open **Video Prompts** below your description to preview up to two shot ideas. Turn on **Include suggested timing** to see a three-part plan. **Copy prompt** copies a draft. Browsing and copying leave your clip request unchanged. You can start without waiting for search. [Search from the terminal or an MCP client](tools.md#video-prompts).

![A 12-second plan for following a light across a rainy street, with a source link and a check for reflections.](video-prompts.png)

Planning and private review turns restrict framx tools and omit automatic full-access flags. The host controls the agent’s other tools and network access. See [available methods and tools](https://daveyuwang.github.io/framx/en/create/#method).

Keep a previous delivery as a separate file if you want to [compare two versions](tools.md#compare-two-deliveries). The comparison runs locally.

### Appearance

Open **Settings → Appearance** and choose **System**, **Light** or **Dark**. System follows your Mac by default. framx keeps your choice on this Mac. Local reviews follow the app and chat cards follow their host. Changing the theme leaves the picture and your draft untouched.

### Model and reasoning effort

In **Settings → Agents**, expand an agent under **Agent status**. Set **Model** and **Reasoning effort** separately. The change applies to new runs on this Mac. Existing conversations keep their choices.

![Codex expanded under Agent status, with separate model and reasoning controls. Tool access is set to Agent permissions.](agent-settings.png)

- **Model** offers presets and saved IDs. Choose **Add model…**, enter the exact ID and click **Add and use**. For OpenCode use `provider/model`. Select a custom ID to remove it. Your provider checks access at launch.
- **Auto** under Model uses the opening session’s model when available, then the agent’s own setting. Open **Connection details** to check the ID, account, version and executable.
- **Reasoning effort** defaults to `xhigh` for Claude Code and Codex. Choose **Auto** to let the agent decide. OpenCode uses the selected effort as its variant.

Agents can also [read or change app settings](tools.md#app-settings-and-navigation).

### Agent access

The app runs Claude Code, Codex, OpenCode or DeepSeek Harness through its installed CLI and sign-in. By default, an unattended run can use the agent’s shell, downloads and connected accounts. To restrict access, open **Settings → Agents** and set **Tool access** to **Agent permissions**. Actions that need approval are blocked. The agent can save additional material beside the clip and record its source and license.

The app serves the review page on the Mac’s loopback address. With no agent connected you can still open existing renders for review. To edit from a chat or terminal, see the [setup guide](setup.md) and [command reference](tools.md).

### Review from a chat

Choose **Review** on a clip in **Library**. Chats that support MCP Apps can also show a card when your agent calls `review`. The local card previews the rendered video. Chat cards show sampled frames.

<img src="review-card.png" width="638" alt="The local review card for Paris after rain with 3.3 seconds selected on the filmstrip.">

1. Click the filmstrip or a finding with a timestamp to pin a moment. Click the same finding again to clear it. With the filmstrip focused, use the arrow keys to move between samples and Escape to clear the pin.
2. Choose **Open in editor** or press Enter on the filmstrip. You can open the editor again after closing it. If your browser creates a second tab, unsaved changes stay in the original tab.
3. If framx can’t confirm the editor opened, use **Open in browser** or copy the address into a browser on the same Mac. The link contains a private session key.

**Done reviewing** returns you to the library in the app. In chat, it tells the agent you’ve finished.

## Review the timeline

![At 7.7 seconds in Paris after rain, the third shot plays at 1.4× above the score. Keep audio mix is selected in Assistant.](editor.png)

In *Paris after rain*, vertical lines mark the beats of the 132 BPM score. The orange playhead crosses the third of four shots. To zoom in on the final reflection without changing the soundtrack, open **Assistant → Protect**, select **Keep the audio mix** and send the request.

[Compare revisions](#review-a-proposed-edit) | [View the editor in light mode](editor-light.png)

Drag the ruler to seek or press `[` and `]` to jump between cuts. Press F to focus on the picture and timeline, then Escape to bring the panels back. For cuts without speech, select a video clip to open **Inspector**. Adjust **Timing** or **Framing**, or use the **…** menu beside the filename to move or remove it. **Whole video** groups settings such as format and sound.

| To change | In the editor |
| --- | --- |
| Spoken words | Click a word to trim, omit or correct it. In **Source transcript**, click a sentence’s time to hear it, then **+** to add it. **Edit here** opens the controls for the word at the playhead. |
| Shots and timing | Add, trim, reorder or drop clips. Change speed, transitions, crop focus and framing, or hold the frame at the playhead. |
| Graphics and audio | Add text or a picture at the playhead. Adjust its position and timing. Add music and set its fade, level under speech and ducking. Use a timeline for custom overlay placement, video overlays and fades. |
| A larger revision | Describe the change in the assistant panel. Inspect the proposal and accept or discard it. |

**Preview changes** plays the draft. **Undo** and **Redo** cover trims, text changes and slider adjustments. **Save and render** writes the edit to the same output path.

## Review a creative goal

For a single visual clip up to 20 seconds, select **Review the first cut against my brief** in **New clip**. Choose Codex or Claude Code. Your original request is enough. Play the first cut while framx checks possible changes to framing, timing or a title. If there’s a useful comparison, one call sends the brief and sampled pictures to your agent. Open **Assistant → Compare cuts** to see the result. Audio stays local.

Use the same **Assistant** field for feedback and edits. “Does the title spoil the reveal?” asks for an observation with a timestamp. “Move the title to the last second” requests an edit. You can also ask the agent to compare the cut with the original brief and suggest a change if needed.

The selected agent reads your request and timeline. For a visual review, Codex or Claude Code can receive sampled frames in up to two additional calls. A feedback-only review leaves the cut unchanged.

Click the **Original** and **Result** timestamps to inspect the two frames. Use **Play A/B** for the change and **Full video** for context. Choose **Use this cut** to save the result or keep your original. [Request a visual comparison from an agent or terminal](tools.md#self-review).

## Review a proposed edit

For an edit request in **Assistant**, framx compares the proposal with the saved movie. If you have unsaved edits, it renders your draft privately and uses that as the starting point. **Allow trims at either end** limits the comparison to the retained portion.

1. Switch between **Before** and **After** at the same timecode. A deletion starts on the old side.
2. If there are highlights, choose **Play A/B** to watch both versions in sequence. **All changes** lists the excerpts. **Full video** lets you check the rest of the movie.
3. If a protection fails or framx can’t verify it, **Use this cut** stays unavailable. **Request a repair** sends the findings, your original request and the protections back to the agent.
4. Choose **Use this cut** to accept and record the review. **Keep preference** confirms a preference immediately. Closing the proposal leaves your draft and undo history in place.

An approximate picture match can miss small edits. Listen through uncertain sound changes and check names on screen. [Comparison limits](tools.md#compare-two-deliveries)

## Resolve a failed check

1. In **Library**, select **Needs review** for clips with findings or **Unchecked** for clips awaiting a check.
2. In **Checks**, select a timestamp to jump there. The play button beside it plays up to eight seconds of context. **Resume** continues a paused passage to the same endpoint.
3. Expand the issue. **Show clip** opens the affected clip, with a choice of sides at a cut. **Show audio track** opens the controls for a named track.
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
- **Suggestions** shows repeated choices and proposed rules. Expand the review count to see the evidence. A setting needs agreement from at least two source videos and a strict majority of sources that changed that setting. The latest choice per source counts. Choose **Keep** to save it, or **Dismiss** to hide it. Expand **Dismissed** to restore a suggestion while its evidence still holds.
- **References** holds approved cuts and revision examples. Add a note about what the agent should learn from the example.
- **Activity** shows recent manual reviews, recurring check findings and exceptions you accepted. Forgetting a preference leaves the underlying review log in place.

In **New clip**, enter the purpose and expand the saved rules below it. These are the confirmed rules included directly in the agent brief. The agent can consult its profile tool for other preferences, inferred rules and examples. Your current instructions take priority.

### How preferences apply

- **Platform defaults.** A LinkedIn review can set the aspect ratio, caption style, music level, end card or target length for the next LinkedIn clip. Purposes without a platform match by their wording.
- **Editorial preferences.** The agent can use [`learn_rules`](tools.md#review-and-remember) after review or when starting another edit for the same purpose. A rule inferred from one video stays in **Suggestions**. It moves to **Saved** when a second source supports it or you choose **Keep**. Repeated saves of one recording count once. For the opening rule, a new scan also checks whether you restored the opening. The agent can infer other choices from your notes and changes. Check those interpretations in **Memory**.
- **Reference cuts.** Choose **Use as reference** under **Settings** for a saved edit, or import a finished clip with `framx reference`. Include a reason so the next agent knows which part to emulate.

Each save records the word-level edit distance between the old and new cuts, plus changes to settings, captions, clips, sound and text. This *edit cost*, adapted from PRELUDE, measures how much revision a cut needed. [PRELUDE](https://arxiv.org/abs/2404.15269) | [Memory evaluation](../eval/README.md#review-memory)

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

Read the export notes and compare the imported timeline with the movie. Check framing, blends and retiming. Transitions become cross dissolves, text overlays become markers, subject-following crops become centered crops and a clip's camera becomes position and scale keyframes. In FCPXML, J and L cuts export as split clip audio without their 5 ms crossfades, and pinned cues connect to their clip (or to the clip playing at their start when a lead-in begins earlier). OTIO keeps both in `framx` metadata, and both formats omit lost cues. The final loudness pass and waveform overlays stay in the rendered video.

<details>
<summary>Which imports have been tested?</summary>

DaVinci Resolve 21.2.1 (free, macOS) imported two FCPXML and two OTIO timelines. The larger edit retained the source in-points, dissolve, held frame and title. Importing its SRT separately preserved caption text and timing in both formats. A smaller FCPXML timeline showed Media Offline. Native import into Final Cut Pro and Premiere Pro remains unverified. Mixed-frame-rate coverage is limited. [Frame, audio and subtitle results](renderer-notes.md#davinci-resolve-import)

</details>
