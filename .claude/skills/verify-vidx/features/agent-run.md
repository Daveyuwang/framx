# Brief an agent in the app

The user picks a video, says what the clip is for, and the app runs Claude Code or Codex on the user's own subscription. The agent's steps show live, and the finished clip opens in the editor.

## Sub-features

- `run-brief` starts a run from the New clip form.
- `run-steps` shows each tool the agent calls while it works.
- `run-result` ends with a rendered clip that `check` calls `READY`.

## How to get to it (user POV)

- Open the app, then `New clip` on the home page (`#/new`).
- Ask for a change on a finished clip, in the `Ask for changes…` box of its Assistant tab.

## Driving it with a browser tool and vv

Not yet driven end to end with this helper: the steps below come from the page's code. Fix them here after the first real run.

Preconditions: `vv doctor` passes and its last line names an agent. The sample is in the library: `vv api videos "{\"path\": \"$D/sample/talk.mp4\"}"`, since a browser tool cannot drive the Mac's file dialog behind `Choose a file…`. Set `E=$D/evidence/agent-run; mkdir -p $E`.

- **Brief.** Open `#/new`. The select named `Video` shows `talk.mp4`. Type `the rule about meetings and what it changed` in the box under `What should the clip say?` and `LinkedIn reel for managers` under `Who is it for, and where will it go?`. Click `Make the clip`. The address becomes `#/run/<id>`.
- **Steps.** Poll `vv api runs/<id>` until `status` is `done` (a few minutes; `failed` or `stopped` end the run too). Its `events` hold the agent's steps. Take a screenshot of the steps into `$E`.
- **Result.** `output` in the same answer is a file under `$D/clips/`. `vv x check <output> | tee $E/check.txt` starts with `READY`. Copy the file into `$E`.

## Gotchas

- A run spends the user's Claude or ChatGPT subscription and takes minutes. Do one, not a batch.
- Runs may use every tool the agent has unless Settings says otherwise, so keep the brief to the sample.
- End or cancel a run (`vv api runs/<id>/cancel '{}'`) before `vv down`, so no agent keeps working after the app is gone.
