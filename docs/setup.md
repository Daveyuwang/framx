# Setup and integrations

[Project home](../README.md) · [Agent-led installation](../AGENT_SETUP.md) · [Editing guide](README.md)

## Install on a Mac

framx uses Apple silicon, Python 3.12 or later and [uv](https://docs.astral.sh/uv/). Install the Xcode Command Line Tools with `xcode-select --install` if needed. framx compiles its Apple Vision helpers on first use and ships a copy of FFmpeg.

```bash
uv tool install framx
framx init
framx doctor
```

Use `uv tool upgrade framx` for an existing installation. To try the development version, use `uv tool install git+https://github.com/Daveyuwang/framx`, or `uv tool install .` from a clone. Some timeline features in the repository documentation are available first in the development version.

The first speech index downloads Whisper large-v3-turbo (about 1.6 GB). After that, local transcription, rendering and checks work offline. The agent’s model provider still receives the material you share through its tools, such as transcripts or frames. A second independent listen for disputed captions uses Apple’s speech model on macOS 26. On earlier macOS, disputed lines remain flagged unless you configure a [cloud listener](#cloud-listener).

## Connect an agent

`framx init` registers the MCP server and editing skill with the harnesses it finds. You can preview the changes or select a single harness.

```bash
framx init --dry-run
framx init --harness codex
```

| Harness | Registration | Tools available |
| --- | --- | --- |
| Claude Code | User-scoped MCP server | Next session |
| Codex | `~/.codex/config.toml` | Next session |
| OpenCode | `opencode.json`, using the installed version’s server layout | Immediately |
| Antigravity | Plugin in `~/.gemini/config/plugins/framx` | Immediately |
| DeepSeek Harness | `~/.dsh/cordis.patch.yml` | Next session |
| Other MCP clients | `framx init --harness generic --json` prints the entry to add | Depends on the client |

The installer backs up configs before editing, preserves custom registrations and points entries it manages at the current executable. It gives manual instructions for OpenCode configs with comments where an edit is needed. For help interpreting `framx doctor --json` or using the CLI before MCP loads, follow the [agent setup steps](../AGENT_SETUP.md).

### Marketplace plugins

The plugins bundle the editing skill and a launcher for the installed `framx` executable. Choose the commands for your client.

**Claude Code**

```bash
claude plugin marketplace add Daveyuwang/framx
claude plugin install framx@framx
```

Type `/framx` to open the app, or give it a brief such as `/framx a 45-second LinkedIn reel from ~/Movies/talk.mp4`. Clips started in the app opened this way use the session’s model.

**Codex**

```bash
codex plugin marketplace add Daveyuwang/framx
codex plugin add framx@framx
```

Ask Codex to cut a video or open the framx app. It loads the editing skill when the request calls for it.

### Manual MCP configuration

For Claude Code, run `claude mcp add --scope user framx -- framx mcp`. For Codex, add the following table to `~/.codex/config.toml`. Indexing and checks can take several minutes.

```toml
[mcp_servers.framx]
command = "framx"
args = ["mcp"]
tool_timeout_sec = 1800
```

For headless Codex runs where the tools should be preapproved, add `default_tools_approval_mode = "approve"` to that table. If a desktop client cannot find `framx`, use the absolute path printed by `command -v framx`.

For OpenCode 2 with servers under `mcp.servers`, merge this entry into `~/.config/opencode/opencode.json`.

```json
{
  "mcp": {
    "servers": {
      "framx": {
        "type": "local",
        "command": ["framx", "mcp"],
        "timeout": {"startup": 30000, "catalog": 30000, "execution": 1800000}
      }
    }
  }
}
```

`framx mcp` uses stdio. For a client that needs Streamable HTTP, run `framx mcp --http` and connect to `http://127.0.0.1:8765/mcp` with the bearer token in `~/.config/framx/http-token`. Clients can negotiate MCP Tasks, Elicitation, Skills resources and a review card. The editing references are available under `skill://framx/` and the preference profile at `framx://profile`.

## Optional services

Set these variables in the environment that launches the MCP server. If the client filters credentials (as DeepSeek Harness does), use an executable `~/.config/framx/launch` that loads your environment and runs the absolute path to framx with `"$@"`. Run `framx init` after creating the launcher. The marketplace plugins also use it when present.

### Cloud listener

Set `FRAMX_CLOUD_BASE_URL`, `FRAMX_CLOUD_API_KEY` and `FRAMX_CLOUD_MODEL` for an OpenAI-compatible chat endpoint that accepts audio. `FRAMX_CLOUD_EXTRA` accepts a JSON object of provider-specific request options.

During English indexing, two local transcriptions are compared. The listener receives the disputed audio with a second of context, uncertain non-dictionary words and any names supplied as spelling hints. The caption check can also send flagged lines for a second opinion. framx reports the seconds sent. In the project’s tests, that ranged from 0–4% of a talk to 16% of a panel with overlapping speakers.

### Image and video generation

Set `FRAMX_GEN_API_KEY` to enable the agent’s `generate` tool. The tested provider is Volcengine Ark. It can make still images and silent video shots, including shots based on a starting image.

| Variable | Default or purpose |
| --- | --- |
| `FRAMX_GEN_BASE_URL` | `https://ark.cn-beijing.volces.com/api/v3` |
| `FRAMX_GEN_IMAGE_MODEL` | `doubao-seedream-5-5-261028` |
| `FRAMX_GEN_VIDEO_MODEL` | `doubao-seedance-2-5-260628` |
| `FRAMX_GEN_LIMIT` | `images=8,video_seconds=15,daily_images=30,daily_video_seconds=60` |
| `FRAMX_GEN_EXTRA` | JSON with `image` and `video` request options |

The limits count pictures and video seconds per material folder and per day. Draft seconds count toward the same allowance. A shot still running after five minutes returns a task ID to fetch later. Draft-based final shots on Ark use 1080p.

Generated assets go in the clip’s material folder. Each has a `.made.json` record with its prompt, model, source image if used, usage and terms. The editor displays provenance and exports list AI-generated material. Proposal-only runs in the app have generation disabled. [Generation benchmark](../eval/runs/AGENTS.md#with-a-generator-for-pictures-and-shots)
