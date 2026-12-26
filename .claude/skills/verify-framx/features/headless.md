# Edit in chat and deliver versions

The same recording, edit and version should work across CLI, MCP and the local editor. Use a synthetic source and fresh outputs. No app-driven agent call is needed.

## Sub-features

- A timed trim needs no speech model. Speech selection retains nearby context.
- A revision names a saved version and protects the mix.
- Multi-size export keeps sources editable, preserves timing and compares sound.
- A handoff from Shots names a saved version. A changed version must fail.
- In the editor press M and attach a frame note. Check that Copy for agent contains the matching frame, point and version. Use the copied marks in `prepare-edit --marks` with `--sheet` and verify the marked picture.
- For a marked title, label or written subtitle, check the original value and full path in `editable_text`. Try overlapping layers with an out-of-order subtitle beyond the first page. Replace one value, compare the saved request and SRT, and check both boundary frames. Run `python -m unittest tests.test_frame_notes tests.test_library_search`.

## How to get to it (user POV)

Ask an agent to pull the rule and result from `talk.mp4`, under 15 seconds, at natural speed with captions. Use [these commands](../../../../docs/agent-workflow.md) for a deterministic walk-through. The local app is optional.

## Driving it with vv x

Set `T="$D/sample/talk.mp4"` and `E=$(mktemp -d "$D/evidence/headless.XXXXXX")` after `vv up`. Record each command, exit status and stdout under `$E`.

1. `vv x prepare-edit "$T" --query meetings --json` should show both hits plus the rule between them. Choose the real times around the three ideas. Synthetic voice timing may vary by Mac.
2. `vv x edit-video "$E/rule.mp4" --video "$T" --cuts '[[6.84,19.11]]' --max-duration 15 --captions --sheet "$E/rule.jpg" --listen "$E/rule.wav" --check full --json`. Check the export length, speed 1, sheet, audio and subtitle text. The edit should keep the decision rule and outcome. Check again with `vv x check "$E/rule.mp4" --no-cloud --strict --json`.
3. `vv x prepare-edit "$E/rule.mp4" --json` should return a timeline and source times. Assign its string version to `VERSION`. Use `vv x deliver-versions "$E/rule.mp4" "$E/Social" --version "$VERSION" --size 9:16 --size 1:1 --check full --json`. Read each variant with `prepare-edit`. Verify matched mix, same frame count, original source paths and legible captions in Comparison.jpg.
4. Test title replacement and protection as in the [revision example](../../../../docs/agent-workflow.md#revise-one-thing). Repeat with a stale version and a new output. Confirm rejection and absence of that file.
5. Run `python -m unittest tests.test_headless tests.test_versions tests.test_version_review tests.test_mcp_protocol`. Run `node tests/start_browser.cjs`, `node tests/storyboard_browser.cjs` and `node tests/versions_browser.cjs` for UI to timeline, playback, handoff, reattachment and cancellation. Run `node tests/version_review_browser.cjs` for exported frame links and one-size repairs. For real footage, try a brief title between the usual samples, a moving subject at an edge and a two-view name plate. From a fresh Studio process, verify one click reaches the right layer without scrubbing. Compare the saved frame, audio packets, subtitles and untouched sibling hashes.
6. Compare `selection` with explicit source times using the [sentence example](../../../../docs/agent-workflow.md#choose-a-specific-take). Use numbers from the recording. Run `FRAMX_TEST_TALK="$T" node tests/speech_browser.cjs` to transcribe a fresh copy, audition the selection, adjust it, check the handoff and read the new captions.
7. Run `node tests/motion_title_browser.cjs`, `python -m unittest tests.test_kinetic` and the [local agent workflow](../../../../eval/README.md#check-the-chat-workflow). Read the framing proof before the final sheets. Compare the title interval and mix.

8. Run `node tests/comparison_browser.cjs` to compare saved files after a new session. Check the timeline fields against the measured interval. Confirm no writes to either file and no stale verdict after moving the earlier movie.

9. Search the saved library for a line that crosses a caption break. Check the path, shape and output times with `framx app --inspect --query "words from the cut"`. Use `node tests/library_browser.cjs` to open a matched title and return with Back.

10. Run `vv x backup "$E/rule.mp4" "$E/Project"`, then `FRAMX_CACHE="$E/cache" FRAMX_DATA="$E/data" framx restore "$E/Project" "$E/Restored"`. Move the backup away. Keep those overrides to check the restored movie, read its transcript and revise the cut. Run `python -m unittest tests.test_projects` for Studio changes followed by a fresh process, a second size, restore and text sync. Run `node tests/project_backup_browser.cjs` for the Studio path.

## Gotchas

- `decoded` verifies media integrity. `ready` requires the full check. Neither proves the film tells the right story.
- `check` can pass when the sentence between the two keyword hits is missing. Listen and inspect the text.
- Inspect partial deliveries before retrying. Each render needs a fresh path. Preserve evidence outside the disposable sample folder.
