# Connect an agent

The app uses the sign-in of Claude Code, Codex, OpenCode or DeepSeek Harness on your Mac. Sign in from the agent’s own command line first.

## Check the connection {#connect}

```bash
framx init --dry-run
framx init --harness codex
framx doctor
```

Replace `codex` with `claude`, `opencode` or `dsh` to register just that agent. To register every supported client installed on this Mac, omit `--harness codex`. Start a new session after registration.

In chat, try asking for an edit in your own words. Codex can discover the task skill `create-and-edit-video-with-framx`. Use `$framx` to choose it explicitly. If an older session lacks the tools, check `chat_editing` in `framx doctor --json` and open a new session. The check covers the local launcher. Your host controls skill selection.

In **Settings → Agents**, click **Check again**. Expand a row and open **Connection details** to verify the account, executable and model ID. For another MCP client, use `framx init --harness generic --json` to print the configuration.

## Pick a model and effort {#model}

1. Open **Settings → Agents** and expand an agent under **Agent status**.
2. Select a preset. For a new model, choose **Add model…**, enter its exact ID and select **Add and use**. OpenCode expects `provider/model`.
3. Choose a **Reasoning effort** supported by the model. Claude Code and Codex default to `xhigh`. With **Auto**, the agent decides the effort.

For **Model**, **Auto** uses the opening session’s model if available, then the agent’s own configuration. New runs use your changes. Existing conversations keep their choices. Your provider checks model access at launch.

## Inspect settings from a terminal {#settings}

The first command lists choices. The second restores automatic model and effort selection for new Codex runs.

```bash
framx settings --agent codex --choices
framx settings --agent codex --model auto --effort auto
```

An agent can also use the `settings` MCP tool from the parent conversation. Editing runs cannot change these settings.

## Set tool access {#access}

Under **Tool access**, **Full access** lets unattended runs use the shell, downloads and connected tools without approval. With **Agent permissions**, the agent’s own policy applies. Actions that require approval are blocked during an unattended run. Check [what leaves your Mac](../privacy/) before using private footage.
