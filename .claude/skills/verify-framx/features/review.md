# Review a clip in the app

The app shows a rendered clip as passages of words. The user takes a passage out, renders again to the same file, and sees what changed and what it cost. An agent later reads the same change with `feedback`.

## Sub-features

- `node tests/timeline_browser.cjs` trims V1, T1, ST and M1 on real media. Check **Snap**, **Split**, **Fit**, cancellation and independent frame count after saving.
- `review-open` shows the clip's passages, each with a `Remove` button.
- `review-save` renders the changed clip to the same file.
- `review-log` lists the change under `What changed` with an edit cost, and `framx feedback` reports it.
- `review-checks` finds a flagged render on Home, previews the issue and checks the edited version.

## How to get to it (user POV)

- Open the app, then a clip on the home page (`#/clip/<id>`).
- Run `framx review <clip.mp4>` in a terminal.
- An agent calls the MCP tool `review` after a render.

## Driving it with a browser tool and vv

Preconditions: `vv doctor` passes, and [clip](clip.md) rendered `$D/clips/clip.mp4` with two passages. Set `E=$D/evidence/review; mkdir -p $E`.

- **Open.** Open the address `vv up` prints, then `#/clip/<id>` with the id from `vv api home` (`clips[0].id`). Two buttons named `Remove` and one named `Save and render` appear.
- **Edit.** Click the second `Remove`. Its name becomes `Restore`.
- **Preview (from a fresh clip in a separate tab).** Move the second passage up and click **Preview changes**. The draft should start with that passage. Close the preview and play the second row. Check that it starts at the cut, with the first passage from the original. Before saving, reopen the clip in another tab and confirm it still plays in the original order.
- **Language.** Run `node tests/locale_browser.cjs` and the stage and timeline suites. Switch languages on a second port. Check an English title in a Chinese interface, preserve unsaved text on another tab and copy a protected edit to chat.
- **Assets.** With a visual cut, drop an image in Assets. Import a second camera angle. Preview it and drag it onto the picture. Add the logo at the playhead. Insert another shot, undo and check the original files in the saved timeline. Verify the buttons repeat the workflow on a phone with `node tests/assets_browser.cjs`.
- **Mark a detail.** Press M. Use the existing picture and scrub one frame at a time in the strip underneath. Escape restores the playhead. Editing the file after opening the strip must block attachment and reopening. Run `node tests/frame_notes_browser.cjs` to verify both checks.
- **Live draft.** Run `node tests/stage_browser.cjs`. Edit a supplied subtitle while paused and check the main picture updates before a render. Drag a title and logo, resize them, move the subtitle and crop the source. Check undo, safe guides and playback on a phone. Save, read the timeline in a fresh client and compare the actual picture and mix.
- **Edit from playback.** Add a spoken sentence from **Source transcript**. Preview the draft, pause on a word in that sentence and choose **Edit here**. The word menu should open on that word in the added row. Choose **End the passage here**, save, and compare the last spoken word and the exported subtitle with that cut.
- **Listen before adding.** On a clean clip, open **Source transcript** and play a sentence by its time. Switch to a second sentence while the first plays. Its original audio should stop at its own cut, with **Save and render** still disabled. Add the sentence while listening, then undo. The clip should return to its saved state.
- **Save.** Find `Save and render` again and click it. After about 5 s a heading `What changed` appears, with two `dropped "…"` lines and `Edit cost 12`. Take a screenshot into `$E`.
- **Second view.** `vv x feedback $D/clips/clip.mp4 | tee $E/feedback.txt` starts `review e1 of clip.mp4` and lists the same two dropped sentences. `vv x media $D/clips/clip.mp4 | tee $E/media.txt` says about `4.70 s`, down from 9.53 s.

To verify the checks flow, start with a fresh sample before indexing it. Render a timeline at 30 fps with captions off. Use 0–2 s of the sample, a 3 s colour clip, then 4–7 s of the sample. Run `vv x check` on the output. On Home choose **Needs review** and open the clip.

- **Resume a preview.** Play the silence from its issue row. Pause with the player near 2 s. Choose **Check again**, then activate **Resume** with Enter. Playback should continue from the paused position and stop at 6.5 s. Press Play in the player to continue to the end of the file at 8 s.
- **Replay a preview.** Start the same preview and pause it again. The replay button next to **Resume** should start at 0.5 s and stop at 6.5 s.
- **Find the edit.** In a narrow window, expand the silence finding and activate **Show clip 2** with Enter. Clips should open with keyboard focus on the colour clip and the saved video paused at 2 s. Return to Checks. The finding should still be expanded. For a gap covering two colour clips with a fade between them, open each clip from the same finding.
- **Find an audio track.** For a music track that ends between bars on an end card, expand the finding and choose **Show audio track 1**. Add a fade out in the focused track, then **Save and check**. The music finding should clear.
- **Undo a trim.** In Clips, change the colour clip's length from 3 s to 1.5 s. Click **Undo** directly from the field. Its length should return to 3 s and **Save and render** should be disabled. **Redo** should restore 1.5 s and a draft total of 6.5 s. Undo again before the next step.
- **Check an edit.** Remove the colour clip and choose **Save and check** in Checks. Confirm **Checks passed**, then reopen the clip from the **Checks passed** filter. Its API state should show a 5 s duration, an empty `check.findings` list and one new history entry.

## The card in a chat

In a host that supports MCP Apps, `review` also returns a card ([`review-card.html`](../../../../src/framx/ui/review-card.html)). Check it in a real host: ask an agent there to call `review` on a rendered clip, and restart the agent's framx server first, since the server keeps the card it started with. In Claude's desktop app, check a changed card in a new session: the app keeps the card's page for the whole session.

- **A host that passes the card's requests on.** Moving over the picture or the strip steps through the clip with a time label, **Open in editor** opens the app and confirms that the requested editor loaded, and **Done reviewing** ends with "Review sent back to your agent."
- With the project environment active, Playwright and Chrome available, run `node tests/review_card.cjs` and `node tests/editor_browser.cjs`. Cover silent, refused and acknowledged links, repeat clicks, a closed tab and an unsaved draft. With a fallback address visible, select a timed issue, change it and clear with Escape. Verify that the link and copy field follow the selection, including zero seconds.
- From Home search for a clip and use **Review**. Check that the local card follows the app theme and stays sharp as you seek. Test both themes in the simulated chat host. Hover, pin, leave the strip and clear with Escape. Press End and Enter to open near the last sample. Drag the ruler, move between cuts with `[` and `]`, toggle focus view with F and leave it with Escape. Verify the first frame is sharp on a fresh open.
- **Claude's desktop app, Code tab (seen 2026-12-06).** It draws the card but passes none of its requests to a local server such as framx (they fail with "IPC not available for MCP tool call"), and opens `https` links only. The strip is a still map of the cut, **Open in editor** shows a direct link and the address to copy, and **Done reviewing** sends "I'm done reviewing <name>." to the chat. The editor still opens once, in the browser, from the `review` call itself.

## Gotchas

- Open the full address with `?k=` once: it sets a cookie. A bare `http://127.0.0.1:PORT/` answers 403.
- The page redraws after each change, so a handle found before a click is stale. Find `Save and render` again after `Remove`.
- A row shows `Play from here`, `Move up`, `Move down` and `Remove` on hover, keyboard focus or selection. They stay in the page, so find them by name. Click a row to select it and see its timing, transition and speed.
- Settings groups its controls into sections that open and close. **Show audio track** and **Show end card** open the section they need.
- While an agent waits on the review and nothing is edited, the top bar shows `Done reviewing` in place of `Save and render`.
- `feedback` shows a review once. A second call says `no new review`, so capture the first.
- Removing the only passage fails with "keep at least one clip".

## Edit a visual cut

1. Open a four-shot cut without speech or a conversation. Select shot two on V1. Check the thumbnail, filename, source range and speed in **Inspector**. Press **Play from here** on the thumbnail.
2. Open **Clip actions** with Enter. Move the clip earlier, then later. Reopen the menu and choose **Remove clip**. Focus should land on **Restore**. Select another shot, check its number against V1 and restore the removed shot. Check Undo and Redo.
3. Select the music track and verify **Sound** opens and the track is in view. Change volume and fade, save and reopen. Check both themes at 1440, 900 and 390px, including a long transition name.

## Review a proposed edit

1. In **Assistant**, open **Protect**, select **Keep the audio mix** and request two separated title changes. Test a saved clip and then a draft with an unsaved closing title.
2. With a planted level change, the first excerpt should contain the sustained audio violation. Check **Before** and **After**, **Next**, **Previous**, **Full video** and **Back to changes** by keyboard. On a comparable edit choose **Play A/B**. Confirm the same segment plays on both sides before advancing. Pick a topic and return to **All changes**. A deletion opens on **Before**. A missing common clock opens a full review.
3. **Use this cut** stays disabled when protections fail or are uncertain. Open **Request a repair** and try a failed reply, then a repair that restores the original audio. The earlier attempt survives a failed reply. Successful repair starts again from the original.
4. Choose **Keep my draft** and check Undo. Then accept a clean proposal, reopen the clip and check the movie, captions, words and history. A question needs only its answer. A suggested preference requires **Keep preference**.

## Review a visual goal

Type a question in **Assistant**, switch panels and return. The draft should survive and nothing should be sent. Lock the picture under **Protect**, ask whether the title spoils the reveal and check that the reply cites a timestamp with no save action. Unlock the picture. Use the same input for a direct edit and for a request to review the reveal and suggest a fix. Compare each proposal. Run `node tests/self_review_browser.cjs` and `node tests/brief_review_browser.cjs` for both entry points.

## Appearance and settings

Use a temporary profile. Run `node tests/appearance_browser.cjs` and `node tests/editor_browser.cjs` in the framx environment.

1. Open **Settings → Appearance**. Check System on both OS themes. Choose Light and Dark with arrow keys, then by tapping. Reload and try a different app port using the same profile.
2. Check the Home page, a local review and the editor. Switch the system theme during a review. Keep the player at the same time and leave unsaved changes intact.
3. Jump to **Agents**, set **Default agent** and **Tool access**, run **Check again**, and confirm that the choices persist. Open **Cloud services** and inspect setup instructions. Check wrapping of paths in **Storage**.
4. Try an invalid custom model. Correct it in place. Switch to a preset, reopen the custom field and verify the draft survived. Test keyboard focus after changing a permission.
5. Check both palettes at 1440, 900, 390 and 320px. Try a quick sequence of choices and a failed save. Check the selected label, the ring, keyboard focus, reduced motion and text contrast.

## Memory

Use a temporary profile. Run `node tests/memory_browser.cjs` with the framx environment active. Set `FRAMX_MEMORY_PROOF` to an existing local directory for development captures.

1. Open **Memory** and verify the empty view has no form. Choose **Add rule**, cancel with Escape and check focus. Open it again and write the first rule from an example. Save by keyboard. Pause, edit and resume it. Verify only the new wording appears under the right purpose on **New clip**.
2. In **Suggestions**, expand a review count. Check the underlying clip names. Dismiss a suggestion, restore it and keep it. On **Saved**, search and filter to find the result.
3. Open **References** and check the import form. In **Activity**, check the cost chart against the latest review. Confirm the layout at 1440, 900, 390 and 320px.
4. Try conflicting updates from two views. A stale version must fail. Cancel a removal with Escape and check focus. Start another removal and switch filters. Confirm the old confirmation is gone. With motion enabled, check that pausing a rule keeps the scroll position without replaying the page transition. Then confirm removal and reload. Check the stored result with `python -m unittest tests.test_memory tests.test_review_feedback tests.test_learning`.
5. On a temporary profile with two source recordings, run `framx learn-rules --purpose "LinkedIn" --save`. Reload **Saved**, expand the reviews for **Learned by your agent** and pause the rule. Repeat the command and confirm it stays paused.
