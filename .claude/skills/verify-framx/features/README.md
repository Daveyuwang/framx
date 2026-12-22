# framx verification map

The maintained source for verifying what a framx user can do. `vv` is `.claude/skills/verify-framx/vv`, and `D` is `${VV_DIR:-/tmp/framx-verify}`.

## Baseline

- `vv up`, then `vv doctor` with no `FAIL` line. Never drive an instance this helper did not start.
- The sample `$D/sample/talk.mp4` has one speaker and 13 sentences, two of them with the word "meetings".
- Renders go to `$D/clips/`. Proof goes to `$D/evidence/<feature>/`.

## Proof

- Capture the action and the resulting state, then confirm the state a second way.
- CLI proof is the command, its stdout and the exit code. App proof is a screenshot that shows the result, plus the same fact from `vv x` or `vv api`.
- Report an entry point you could not drive, with what you tried and what was missing. It is not verified through another path.

## Feature files

Each has `Sub-features`, `How to get to it (user POV)`, `Driving it with <harness>` and `Gotchas`. Some add sections for one panel or check.

## Features

- [Edit in chat and deliver versions](headless.md) covers selection, evidence, protection and continuing in the app.

- [Cut a clip from a talk](clip.md): index, search, plan, render with captions, check.
- [Review a clip in the app](review.md): change a clip by its passages, render again, see what changed.
- [Brief an agent in the app](agent-run.md): New clip, a run on the user's subscription, the result.
