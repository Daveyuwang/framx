# Brief an agent in the app

The user picks a video or starts from a description. The app runs the selected agent on the user's own subscription. The agent's steps show live, and the finished clip opens in the editor.

## Sub-features

- `run-brief` starts a run from the New clip form.
- `run-steps` shows each tool the agent calls while it works.
- `run-result` ends with a rendered clip that `check` calls `READY`.

## How to get to it (user POV)

- Use **Choose a file…**, type and submit on a first visit. From an existing library, open **New clip** (`#/new`). Verify the summary under **Edit options**, your permissions and any frame sharing before sending.
- In **Assistant**, use the same field to ask for feedback or describe a change. Check the selected agent and frame disclosure before sending.

## Driving it with a browser tool and vv

The recording route can be verified with one live run on the synthetic sample. Use the browser fixtures for the remaining interactions without spending more subscription calls.

Preconditions: `vv doctor` passes and its last line names an agent. The sample is in the library: `vv api videos "{\"path\": \"$D/sample/talk.mp4\"}"`, since a browser tool cannot drive the Mac's file dialog behind `Choose a file…`. Set `E=$D/evidence/agent-run; mkdir -p $E`.

- **Brief.** Open `#/new`. The **Starting point** group shows `talk.mp4`. Type `the rule about meetings and what it changed` in the box under `What should the clip say?` and expand **Edit options**. Type `LinkedIn reel for managers` under `Who is it for, and where will it go?`. Click `Make the clip`. The address becomes `#/run/<id>`.
- **Video Prompts.** Start from a description. Type “A rainy city at night”. Check that no search runs before you open **Video Prompts**. Try both ideas. Select **Include suggested timing** and **Copy prompt**. Check the copied text and source link. The description and clip count stay unchanged. Close the preview and keep typing. No more searches run. Repeat with a failed search and check that you can still submit the original description.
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
