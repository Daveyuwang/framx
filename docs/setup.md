# Setup and integrations

[Project home](../README.md) | [Agent-led installation](../AGENT_SETUP.md) | [Editing guide](README.md)

## Install on a Mac

framx uses Apple silicon, Python 3.12 or later and [uv](https://docs.astral.sh/uv/). Install the Xcode Command Line Tools with `xcode-select --install` if needed. framx compiles its Apple Vision helpers on first use and ships a copy of FFmpeg.

Install a release from PyPI. Quick cut and the included sample work without signing in. For edits in the app with an agent, sign in to its CLI.

```bash
uv tool install framx
framx init
framx doctor
framx app
```

Update a PyPI install with `uv tool upgrade framx`, then run `framx init` to give your agents the new instructions. For the development version, use `uv tool install git+https://github.com/Daveyuwang/framx@main`. To run your checkout, install with `uv tool install .` from its root. Use `framx --version` to check which version you’re running.

### Try the current checkout

To try changes that are not released yet, replace the first quickstart command with `uv tool install .` from the repository root. Then run `framx init` and `framx sample` in an empty folder. The second command copies the bundled movie to `Speaker.mp4`. Start a new chat there. If the shell can't find the installed command, check the user tool directory reported by `uv tool dir --bin`.

Run `uv run framx app` from the repository for the local editor. Use `uv run framx edit-video --help` to check for the [chat workflow](agent-workflow.md). If it is missing in a release, use these checkout commands. To register this checkout with Codex, use `uv run framx init --harness codex`, then `uv run framx doctor`. Keep the checkout and its virtual environment in place while registered.

### Optional visual search

To find shots by what they show, install the `visual` extra. Use this command in place of the first install command above.

```bash
uv tool install 'framx[visual]'
```

The first visual search or index downloads Google’s SigLIP 2 model (about 1.5 GB). Run `framx doctor` to check whether the model is ready.

Indexing samples several frames per shot. Allow up to half a minute extra for ten minutes of 1080p H.264, and longer for AV1. For previously indexed videos, the first visual search fills in the missing frames.

### Speech and privacy

The first speech index downloads Whisper large-v3-turbo (about 1.6 GB). After that, local transcription, rendering and checks work offline. The agent’s model provider still receives the material you share through its tools, such as transcripts or frames. A second independent listen for disputed captions uses Apple’s speech model on macOS 26. On earlier macOS, disputed lines remain flagged unless you configure a [cloud listener](#cloud-listener).

To prevent Hugging Face model downloads, set `HF_HUB_OFFLINE=1` before launching Codex or Studio. Run `framx init` again on an older installation and restart the client so its server inherits the setting. Speech and visual search then require cached models. An agent may still contact its provider.

## Connect an agent

`framx init` registers the MCP server and editing skills with the harnesses it finds. You can preview the changes or select a single harness.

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

### Ask in your own words

Try “剪出访谈里最有用的建议，保留例子，15 秒内，加字幕” with a local file. The installed `create-and-edit-video-with-framx` skill covers ordinary video requests. `framx` covers explicit requests, the editor and project controls. Your host decides when to load a skill. In Codex use `$framx` to specify the route. If a session predates installation, the [CLI](agent-workflow.md) works immediately.

In the source checkout, Codex can discover both skills from `.agents/skills`. If an older installation offers the same name, pick the entry from the checkout or invoke `$create-and-edit-video-with-framx` for an edit. To use framx from any folder, run `uv run framx init --harness codex --dry-run` in the checkout to inspect the changes. Run it without `--dry-run` to apply them. Codex reads the shared skills beside the ones in a registered plugin. `init` updates the shared ones and tells you which command updates a plugin that differs. It leaves the plugin cache alone.

Check `uv run framx doctor --json` for the launcher and `chat_editing`. A working local launcher and the skills or tools in an already open chat can differ. Start a new chat to refresh them. [Check discovery without starting a model turn](../eval/README.md#check-the-chat-workflow).

If a terminal rejects `edit-video` while the chat tools work, run `.venv/bin/framx doctor --json` from the checkout in that terminal. The `shell CLI` check compares the active installation to the executable your shell finds. The `command` field names the MCP launcher. Custom launchers can point elsewhere. The check leaves both paths alone and shows an explicit command for the current installation.

### Marketplace plugins

The plugins bundle both skills and a launcher for the installed `framx` executable. Choose the commands for your client.

**Claude Code**

```bash
claude plugin marketplace add Daveyuwang/framx
claude plugin install framx@framx
```

Type `/framx` to open the app, or give it a brief such as `/framx a 45-second LinkedIn reel from ~/Movies/talk.mp4`. With the model set to Auto in Settings, clips started this way use the session’s model when available.

**Codex**

```bash
codex plugin marketplace add Daveyuwang/framx
codex plugin add framx@framx
```

Ask Codex to cut a video or open the framx app. Skill selection depends on the host and the request.

A plugin has its own copy of the editing instructions, so update it when you update framx. In Claude Code, run `claude plugin marketplace update framx` and then `claude plugin update framx@framx`. In Codex, run `codex plugin marketplace upgrade framx`, or `codex plugin add framx@framx` if you added the marketplace from a local folder. `framx doctor` warns you when the plugin in Codex differs from framx.

### Manual MCP configuration

For Claude Code, run `claude mcp add --scope user framx -- framx mcp`. For Codex, add the following table to `~/.codex/config.toml`. Indexing and checks can take several minutes.

```toml
[mcp_servers.framx]
command = "framx"
args = ["mcp"]
tool_timeout_sec = 1800
```

`framx init` leaves your approval settings in place. A noninteractive client can block tools that need confirmation. Review your agent’s permissions or run the request interactively if that happens. If a desktop client cannot find `framx`, use the absolute path printed by `command -v framx`.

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

Set `FRAMX_GEN_API_KEY` to enable the agent’s `generate` tool. The tested provider is Volcengine Ark. It makes still images and video shots from a prompt. Input pictures can set a shot’s first and last frames, or serve as references whose subject or look a picture or shot keeps. A shot has sound only when the agent asks for it.

| Variable | Default or purpose |
| --- | --- |
| `FRAMX_GEN_PROVIDER` | `ark` by default. Also accepts `openai` or `vertex`. |
| `FRAMX_GEN_BASE_URL` | `https://ark.cn-beijing.volces.com/api/v3` |
| `FRAMX_GEN_IMAGE_MODEL` | `doubao-seedream-5-5-261028` |
| `FRAMX_GEN_VIDEO_MODEL` | `doubao-seedance-2-5-260628` |
| `FRAMX_GEN_LIMIT` | `images=8,video_seconds=15,voice_chars=1800,daily_images=30,daily_video_seconds=60,daily_voice_chars=6000` |
| `FRAMX_GEN_EXTRA` | JSON with further `image` and `video` request options, not the fields `generate` sets itself |

**Other providers.** Clear any previous model, base URL, key and extra options before switching. Use a dedicated key or bearer token for the selected service. `FRAMX_GEN_BASE_URL` and `FRAMX_GEN_EXTRA` are specific to the Ark adapter. Changing provider keeps the same local and daily counters. Check the provider's terms and pricing before sending any prompts or frames.

| Provider | Supported input and output |
| --- | --- |
| `openai` | [Image API](https://developers.openai.com/api/docs/guides/image-generation) with a text prompt. Defaults to `gpt-image-2.5-flare`. Choose auto, square 1024, 1536×1024 or 1024×1536. Supports transparent PNG. |
| `vertex` | Set `FRAMX_GEN_PROJECT` and use a Google Cloud access token in `FRAMX_GEN_API_KEY`. `FRAMX_GEN_REGION` defaults to `us-central1`. [Imagen](https://docs.cloud.google.com/vertex-ai/generative-ai/docs/image/generate-images) takes a prompt and an aspect ratio as `size`. [Veo](https://docs.cloud.google.com/gemini/platform/models/video/generate-videos-from-an-image) takes a prompt and optional PNG or JPEG first frame. Choose 16:9 or 9:16 and 4, 6 or 8 seconds. Use 8 seconds for 1080p. |

The Vertex defaults are `imagen-4.0-generate-001` and `veo-3.1-generate-001`. To resume a submitted shot, keep the same folder, project and region. Pass the full operation name to `--task`. An interrupted submission without an operation name stays counted. Reconcile it with the provider before making further requests. The OpenAI and Vertex adapters have offline contract tests only.

framx knows what each current Ark picture and video model takes, such as the number of references, the sizes, lengths and resolutions, and drafts. It refuses a request the model cannot take before counting or sending anything. A model it does not know gets the request as asked, with a note that framx could not check it.

The limits count pictures and video seconds per material folder and per day. Draft seconds count toward the same allowance. A shot still running after five minutes returns a task ID to fetch later. Draft-based final shots on Ark use 1080p or 4K. Drafts are made without sound, because no test has yet shown that a final shot keeps a draft’s sound.

Ark offers no way to send a request twice safely, so a shot request that gets no reply stays counted. Before framx sends another shot for that folder, it looks in Ark’s free task list for a task it did not start, from around that time and with the same length, resolution, sound and shape (for a final shot, made from the same draft). It takes over a single match and names several for the agent to choose from. If none appears within ten minutes, the seconds come back. A picture request that gets no reply also stays counted, since Ark may have charged for it.

Generated assets go in the clip’s material folder. Each has a `.made.json` record with its prompt, model, input pictures and their roles, usage and terms, and for a shot whether it has sound. The editor displays provenance and exports list AI-generated material. Proposal-only runs in the app have generation disabled. [Generation benchmark](../eval/runs/EDITING.md#with-a-generator-for-pictures-and-shots)

### Narration

```sh
framx narrate 'The first line. Then a pause.' voice.wav
```

The default voice runs on macOS with `say`. The WAV and `voice.wav.made.json` include the audio and a local record with voice, model, sentence times and script. Keep the record with your assets. Disclose synthetic speech on delivery.

- For [Piper](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/CLI.md), point `FRAMX_VOICE_MODEL` to an installed `.onnx` file with its adjacent `.onnx.json`. Select `--provider piper` or set `FRAMX_VOICE_PROVIDER=piper`. Set `FRAMX_PIPER_BIN` if the command is outside your PATH. Use `--voice` for a numeric speaker ID. framx downloads nothing.
- [ElevenLabs](https://elevenlabs.io/docs/api-reference/text-to-speech/convert) charges for speech and receives each sentence. Configure `FRAMX_VOICE_PROVIDER=elevenlabs`, `FRAMX_VOICE_API_KEY` and `FRAMX_VOICE_ID`. The model defaults to `eleven_multilingual_v2`. Select `--provider elevenlabs` or MCP `provider="elevenlabs"` on the specific request. Other requests stay local.
- The cloud ledger reserves the characters of the whole script first. Unsent lines and known rejections return to the allowance. An ambiguous timeout keeps the attempted line counted. The provider determines the actual cost. Inspect usage before retrying.

macOS narration was tested on a local machine. Tests for Piper and ElevenLabs use a simulated command and intercepted HTTP replies respectively.
