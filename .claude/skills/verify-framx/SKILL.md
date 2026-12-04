---
name: verify-framx
description: Launch an isolated framx (the video editing bench for agents on a Mac: local web app, CLI and MCP tools), drive it as a user would and capture proof. Use to verify a framx change end to end, or before saying a framx feature works.
---

# Verify framx

Run from the repo root. `vv` is `.claude/skills/verify-framx/vv`. Everything it makes lives in `$VV_DIR` (default `/tmp/framx-verify`): data, cache, port, sample and clips. The user's profile, clips and running app are never touched, and a second instance needs only another `VV_DIR`.

## Launch

`vv up` makes a 30 s synthetic talk (`sample/talk.mp4`, a Mac voice reading a fixed script), starts `framx app` on a free port and prints its address, `http://127.0.0.1:PORT/?k=KEY`, once the app answers. Run again, it prints the same address. About 10 s.

It needs macOS on Apple silicon, the repo's `.venv` (`uv venv && uv pip install -e .`) and the Whisper model. The first index on a Mac downloads 1.6 GB: ask the user before that.

## Doctor

`vv doctor` is read-only and exits non-zero on a `FAIL` line, which names the fix. It checks that the app this helper started is running, serves this data folder, started after the last change under `src/`, and that the sample exists. Its last line lists the agents that are logged in.

## Drive

- Terminal: `vv x <args>` runs `framx <args>` on this instance, the same code the MCP tools run.
- App: open the address from `vv up` with your browser tool, then find controls by name: `Remove`, `Save and render`, `Make the clip`, heading `What changed`.
- State: `vv api <path> [json]` calls the app's API with its key, such as `vv api home`.

Recipes are in [features/README.md](features/README.md). Drive the feature your change touches, by every entry point its file lists.

## Evidence

Save proof in `$VV_DIR/evidence/<feature>/`: the command or click, its output, and the result seen a second way (`check`, `feedback`, `media`, a frame). Render into `$VV_DIR/clips/` and copy what proves the point. Go through a real path (CLI, app, agent); never write framx's data files yourself.

## Cleanup

`vv down` stops the app it started (by pid) and removes data, cache, sample and clips. `evidence/` stays.
