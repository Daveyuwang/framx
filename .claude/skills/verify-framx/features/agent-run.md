# Brief an agent in the app

The user picks a video or starts from a description. The app runs the selected agent on the user's own subscription. The agent's steps show live, and the finished clip opens in the editor.

## Sub-features

- `run-brief` starts a run from the New clip form.
- `run-steps` shows each tool the agent calls while it works.
- `run-result` ends with a rendered clip that `check` calls `READY`.

## How to get to it (user POV)

- Open the app, then `New clip` on the home page (`#/new`).
- Ask for a change on a finished clip, in the `Ask for changes…` box of its Assistant tab.

## Driving it with a browser tool and vv

The steps below come from the page's code and have not been checked against a real run with this helper.

Preconditions: `vv doctor` passes and its last line names an agent. The sample is in the library: `vv api videos "{\"path\": \"$D/sample/talk.mp4\"}"`, since a browser tool cannot drive the Mac's file dialog behind `Choose a file…`. Set `E=$D/evidence/agent-run; mkdir -p $E`.

- **Brief.** Open `#/new`. The **Starting point** group shows `talk.mp4`. Type `the rule about meetings and what it changed` in the box under `What should the clip say?` and `LinkedIn reel for managers` under `Who is it for, and where will it go?`. Click `Make the clip`. The address becomes `#/run/<id>`.
- **Video Prompts.** Start from a description. Type “A rainy city at night”. Expand Video Prompts. Preview both ideas. Verify the brief stays unchanged. Use one. Check that timing is off. Select **Include suggested timing**, change the duration and inspect its last beat. Choose two clips. The comparison option should appear without changing the count. Check it, switch to one clip and verify it resets. Choose **Use original brief**. Confirm the original text remains. Switching to a recording hides the entire section.
- **Description.** Select **Start from a description** with the keyboard. Check that **Edit by** and **Source** disappear and that a blank brief disables submission. Type a one-line scene. Select **Show me a plan before making anything**, then **Ask for a plan**. Check that no indexing step appears. Verify the reply box is visible at 390, 900 and 1440 px. Return Home, reopen the waiting run and reply. Switch back to a video in a fresh form and verify the speech and shape controls return.
- **Steps.** Poll `vv api runs/<id>` until `status` is `done` (a few minutes; `failed` or `stopped` end the run too). Its `events` hold the agent's steps. Take a screenshot of the steps into `$E`.
- **Result.** `output` in the same answer is a file under `$D/clips/`. `vv x check <output> | tee $E/check.txt` starts with `READY`. Copy the file into `$E`.

## Gotchas

- A run spends the user's Claude or ChatGPT subscription and takes minutes. Do one, not a batch.
- Runs may use every tool the agent has unless Settings says otherwise, so keep the brief to the sample.
- End or cancel a run (`vv api runs/<id>/cancel '{}'`) before `vv down`, so no agent keeps working after the app is gone.

## Model and effort

- Open **Settings → Agents**. Check model and reasoning effort before opening a row. Open the row and check that the selectors replace the summary. Verify that **Connection details** holds the exact model ID, account, version and executable when available. Reverse a transition with a second click. Check immediate expansion with reduced motion. Choose a versioned Claude preset, add a custom ID, switch away, reload and choose it again. Remove it and verify Auto. Repeat with the keyboard and touch.
- In an isolated profile, compare the same choices through `framx settings --agent claude` and the MCP settings tool. Change one field while a different row has an unfinished custom ID. Verify that the text survives. Check that a resumed run keeps its original model and effort.
- Run `node tests/appearance_browser.cjs` and `python -m unittest tests.test_app_http tests.test_mcp_protocol`. Inspect the saved library, editor panels and Memory from MCP without launching a browser. A stale Memory version must fail.
