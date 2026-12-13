# Quickstart

Turn a recorded talk into a 45-second vertical clip. You’ll need an Apple silicon Mac, a recording and a signed-in coding agent such as Claude Code or Codex.

## Install framx {#install}

Install [uv](https://docs.astral.sh/uv/getting-started/installation/), Python 3.12 or later and the Xcode Command Line Tools. To install the command line tools, run `xcode-select --install`.

These guides follow the version on GitHub’s `main` branch. For the published package, use `uv tool install framx` in place of the first line.

```bash
uv tool install git+https://github.com/Daveyuwang/framx@main
framx init
framx doctor
framx app
```

`init` registers framx with installed agents. To see the changes first, run `framx init --dry-run`. To use framx in chat, start a new agent session after registration. [Check the connection](../agents/#connect) if your agent is missing.

## Choose a recording {#source}

Before your first run, check **Settings → Agents**. The default **Full access** allows unattended tool calls. With **Agent permissions**, actions that require approval are blocked. [Choose a model and reasoning effort](../agents/#model) for new runs.

Open **New clip**, click **Choose a file…** and pick a talk. Select **What is said**, **45 s** and **9:16**. If you have an idea but no footage, [start from a description](../create/) instead.

## Make the clip {#brief}

In **What should the clip say?**, tell the agent which idea to keep. For example, for a talk about meetings, try this.

> Start with the cost of the Monday meeting. Keep the example where the team replaced it with a written update. Cut the introductions and add captions.

Choose your agent and click **Make the clip**. The first transcription downloads a speech model of about 1.6 GB. Later edits can reuse the index.

## Find the result {#result}

Open **Library → Recent clips** and click the thumbnail to edit. Choose **Review** for a quick preview. By default, the movie is in `~/Movies/framx`. In **Checks**, select any flagged time and play it in context. You can [change the cut or ask for a revision](../review/) before sharing it.
