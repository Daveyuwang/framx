# Connect an agent

framx works with Claude Code, Codex, OpenCode, Antigravity and DeepSeek Harness. Sign in to the agent in its own app or command line first.

## Connect and check {#connect}

```bash
framx init
framx doctor
```

`framx init` registers framx with every agent it finds. To choose one, add `--harness codex`, `claude`, `opencode`, `antigravity` or `dsh`. For another MCP client, `framx init --harness generic --json` prints the entry to add.

Start a new chat afterwards. Ask for an edit in your own words, or start with `$framx` in Codex to choose framx yourself.

If the tools are missing, `framx doctor` says what to fix. In the app, open **Settings → Agents**, choose **Check again** and expand **Connection details** to see the account and the program in use.

## Choose a model and effort {#model}

These settings apply to runs that you start in the app. A chat keeps its own model.

1. Open **Settings → Agents** and expand an agent.
2. Choose a **Model**. If yours is not listed, choose **Add model…** and enter its exact ID. OpenCode expects `provider/model`.
3. Choose a **Reasoning effort**. Claude Code and Codex start at `xhigh`.

**Auto** takes the model of the chat that opened the app, then the agent’s own setting. Changes apply to new runs.

## Do the same from a terminal {#settings}

```bash
framx settings --agent codex --choices
framx settings --agent codex --model auto --effort auto
```

The first command lists the choices, the second goes back to automatic.

## Decide what the agent may do {#access}

Under **Tool access**, **Agent permissions** follows the agent’s own rules. A run in the app has nobody to ask, so any step that needs approval is blocked. **Full access** lets a run use the shell, downloads and connected tools without asking.

Before you use private footage, read [what leaves your Mac](../privacy/).
