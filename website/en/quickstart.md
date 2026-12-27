# Quickstart

Make a first cut in a few minutes, with the sample or with a video of your own.

## Install framx {#install}

You need a Mac with Apple silicon, [uv](https://docs.astral.sh/uv/getting-started/installation/) and the Xcode Command Line Tools. If the tools are missing, run `xcode-select --install`. Then open an empty folder in a terminal.

```bash
uv tool install framx
framx init
framx sample
```

- `framx init` connects the agents installed on this Mac. Add `--dry-run` to see what it would change.
- `framx sample` copies a 12-second product video to `Speaker.mp4`.

To update later, run `uv tool upgrade framx`, then `framx init` again so that your agents read the new instructions.

## Ask for a cut {#chat}

Start a new chat in the same folder. A chat that was already open does not have framx yet.

> Turn Speaker.mp4 into an eight-second product teaser with the original music and the words “Mono M01” on the last two seconds, saved as Teaser.mp4.

Then change one thing, in this chat or in a new one.

> In Teaser.mp4, change the closing words to “Take it anywhere” and keep the rest.

framx opens the saved edit, so the shots and the sound stay as they are. Keep the original footage where it is.

For your own recording, give the path, say what to keep and how long it may be.

> From /Users/me/Movies/talk.mp4, keep the rule for meetings and the example that proves it. Under 15 seconds, natural pace, with captions.

An agent can also cut a video with other tools, and then there is no saved edit to open later. Ask it to make the cut with framx. In Codex you can start the request with `$framx`. If the tools are missing, [check the connection](../agents/#connect).

## Try it without an agent {#local}

Run `framx app` and choose **Edit sample**. Rearrange the four shots, change the title and save. The original stays as it was.

For a video of your own, choose **New clip**, add the file and open **Quick cut**. [Cut by time or by sentence](../cut/#quick).

## Let the app run the agent {#app}

1. In **New clip**, choose a file and write what to keep. Name the first line if you know it.
2. Open **Edit options** to set the length, the shape and the agent.
3. Choose **Make the clip**. The first recording with speech downloads a speech model of about 1.6 GB.

> Start with the cost of the Monday meeting. Keep the example where the team replaced it with a written update. Cut the introductions and add captions.

New clips appear in **Library** and in `~/Movies/framx`. Before the first run, check what the agent may do under [tool access](../agents/#access).
