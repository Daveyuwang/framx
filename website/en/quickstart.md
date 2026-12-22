# Quickstart

On an Apple silicon Mac you can edit a sample, trim your own footage or ask an agent like Claude Code or Codex to cut a talk.

## Install framx {#install}

Install [uv](https://docs.astral.sh/uv/getting-started/installation/), Python 3.12 or later and the Xcode Command Line Tools. To install the command line tools, run `xcode-select --install`.

For an existing PyPI installation managed by uv, replace the first command with `uv tool upgrade framx`.

```bash
uv tool install framx
framx init
framx sample
```

`init` registers framx with installed agents. To see the changes first, run `framx init --dry-run`. To use framx in chat, start a new agent session after registration. [Check the connection](../agents/#connect) if your agent is missing.

The sample command copies `Speaker.mp4` into the current folder. It needs version 0.9.3 or later. Before release, use the [candidate installation](https://github.com/Daveyuwang/framx/blob/main/docs/setup.md#try-the-current-checkout) for step one. Run `framx doctor` to check the installation or `framx app` to open the editor.

## Start in chat {#chat}

Start a new chat in that folder and try the sample.

> Turn Speaker.mp4 into an eight-second product teaser with the original music and the words “Mono M01” on the last two seconds, saved as Teaser.mp4.

For your own recording, give your agent a local path and ask for the video. If your host needs a hint, start with `$framx` in Codex.

> From /Users/me/Movies/talk.mp4, keep the rule for meetings and the example that proves it. Under 15 seconds, natural pace, with captions.

Then ask “Add a small title that says One rule in the top left for the first two seconds. Keep the sound and subtitles. Save it as Rule.mp4.”

In a new chat on the same Mac, give the agent the path to Rule.mp4. Try “Change One rule to Meeting notes and send me [a square and a vertical version](../export/#versions).” Keep the original footage and saved edit in place so the title can reopen as text. You can also [edit in the terminal](../commands/#direct).

## Try it without an agent {#local}

On first launch, choose **Edit sample**. Open **Shots** to rearrange four shots and play the result. For your own recording choose **New clip → Choose a file… → Quick cut**. Set the range with I and O, split with S and use **Create cut** to save an editable movie.

For a talk, open **Select by text**. Transcribe locally or use the existing transcript. Find a phrase and use Enter or Shift+Enter to step through matches in the transcript. Click a line to hear it and press **+** to keep it. Shift-click to add a range. Use **Play selection** to check the order, then **Use selection** to adjust the edges. Captions include an SRT file. **Copy for agent** hands the current selection to a chat you choose.

To cut out a retake, switch **Keep** to **Remove**, mark the lines and choose **Play joins**. **Remove selection** replaces your ranges with the rest of the original recording. Use Undo to go back.

Without footage, use **Motion title** in the composer. Set the title and play the preview. [Try the same title in a timeline](../timeline/#motion).

## Choose a recording {#source}

Before your first run, check **Settings → Agents**. New installations use **Agent permissions**. Actions requiring approval are blocked in unattended runs. **Full access** allows unattended tool calls. Upgrading preserves a saved choice. [Choose a model and reasoning effort](../agents/#model) for new runs.

Choose a file on Home or in **New clip**. Describe what you want. To change the defaults, open **Edit options** and choose **What is said**, **45 s** and **9:16**. If you have an idea but no footage, [start from a description](../create/) instead.

## Make the clip {#brief}

In **What should the clip say?**, tell the agent which idea to keep. For example, for a talk about meetings, try this.

> Start with the cost of the Monday meeting. Keep the example where the team replaced it with a written update. Cut the introductions and add captions.

Choose your agent and click **Make the clip**. The first transcription downloads a speech model of about 1.6 GB. Later edits can reuse the index.

## Find the result {#result}

Open **Library → Recent clips** and click the thumbnail to edit. Choose **Review** for a quick preview. By default, the movie is in `~/Movies/framx`. In **Checks**, select any flagged time and play it in context. You can [change the cut or ask for a revision](../review/) before sharing it.
