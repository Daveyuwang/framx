# Review and revise

Check the rendered movie, ask for a focused change and compare the result before it replaces your cut.

## Open at a specific moment {#open}

Choose **Review** in **Library**, or open the card in a chat that supports MCP Apps. The local card previews the rendered movie. Chat cards show sampled frames.

1. Click the filmstrip or a timestamped finding to pin a moment. Click the same finding again to clear it.
2. Choose **Open in editor**. With the filmstrip focused, the arrow keys step between samples, Enter opens the editor and Escape clears the pin.
3. If you closed the editor, open it again from the card. If your browser opens a second tab, it shows the same unsaved changes. Continue in one of them. [Use the fallback link](../help/#browser) if no window appears.

## Change the shot order {#shots}

Switch from **Timeline** to **Shots**. Drag a shot or use Option with the arrow keys. Tiles show the saved movie. Use **Preview changes** to see the draft. Choose **Ask** to attach a shot’s position and time. To continue in another chat, save first, then choose **Copy for agent**. Paste only into a trusted chat because the text includes local paths.

## Mark a detail {#notes}

Open a saved cut and choose **Note** or press **M**. Step to a frame, click a detail or leave the whole frame selected. Describe the change and choose **Attach note**. Click the note in **Assistant** to adjust it. You can add up to eight before choosing **Send** or **Copy for agent**. Unsent notes stay in this editor tab. After saving another version, mark the new frame.

To check a requested move in chat, the agent can give `diff_video` a `move_region` rule. It reports the shift in pixels for a distinctive area on a selected frame. Repeated marks or a change in scale can make the measurement inconclusive.

## Compare two saved versions {#saved}

Open a revision saved as a new movie or a size from **Video versions**. Choose **Compare**. Expand the changes for the measured intervals and protection results. Use **Compare frames** to step through both files together. Drag the divider in **Split view** when the shapes match. To ask in chat, give the agent the later movie and ask what changed. `prepare_edit` verifies both files before returning the saved comparison.

## Check a flagged cut {#checks}

In **Checks**, select a timestamp and play the surrounding seconds. Listen for clipped words and compare the captions with the speaker. Correct the word or adjust the cut, then choose **Save and check**.

**NOT READY** means there are unresolved findings. Only you can accept an eligible exception. Some issues, including missing frames or incorrect captions, require a fix. A passing check can still miss a name or a subtle change in the picture.

## Review the visuals {#self-review}

**Use the original brief.** For one visual clip up to 20 seconds, select **Review the first cut against my brief** in **New clip**. Choose Codex or Claude Code and make the clip. You can watch it right away. If a local preview shows a possible improvement, your agent gets the brief and sample frames in one call.

For example, a film called *Snowfall* may open with a small title over the subject. The review can try larger type in an open part of the frame and let the picture take over after a few seconds. Check that the name stays readable and the subject stays in view.

**Ask about a cut or change it.** In **Assistant**, ask “Does the title spoil the reveal?” for feedback or say “Move the title to the last second” for an edit. To check the result against your initial request, ask the agent to compare it with the original brief and suggest a fix if needed. Codex and Claude Code can [review sampled frames](../privacy/#agent) in up to two extra calls.

**Decide what to keep.** A requested edit opens for comparison. For an automatic first-cut suggestion, open **Compare cuts** in Assistant. Click the **Original** and **Result** timestamps to inspect the frames. Use **Play A/B** to watch the change, then **Keep original** or **Use this cut**. The background suggestion expires after 30 minutes.

Use a full-quality framx MP4 or its current draft. Samples can miss a flash or a clipped word. Watch the full video with sound and run **Checks** before delivery.

## Keep part of the edit unchanged {#protect}

In **Assistant**, open **Protect** before sending your request.

| Request | Select |
| --- | --- |
| Remove the hiss without changing the image. | **Keep the picture** |
| Zoom in on the last reflection and keep the original sound. | **Keep the audio mix** |
| Also allow shortening the beginning or end. | **Allow trims at either end** to check the retained portion. |

If you’ve already made changes, framx compares the proposal with a private render of your draft.

## Compare and accept {#compare}

Switch between **Before** and **After** to check the same moment. If highlights are available, **Play A/B** plays both versions in sequence. Use **Full video** to catch changes outside the excerpts.

Choose **Use this cut** to accept. If a protection fails or can’t be verified, acceptance is blocked. For an edit you requested, choose **Request a repair** to send the findings back. Closing the proposal preserves the draft and its undo history.
