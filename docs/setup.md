# Setup

[Project home](../README.md) | [Edit in Studio](README.md) | [Edit in chat](agent-workflow.md) | [For agents: install framx](../AGENT_SETUP.md)

## Install on a Mac

framx needs a Mac with Apple silicon, [uv](https://docs.astral.sh/uv/getting-started/installation/) and the Xcode Command Line Tools (`xcode-select --install`). It runs on Python 3.12 or later, which uv installs if you do not have it. FFmpeg is included.

```bash
uv tool install framx
framx init
framx doctor
```

`framx init` connects your agents, and `framx doctor` checks the result and says how to fix what is missing. If the shell cannot find `framx`, run `uv tool update-shell` and open a new terminal.

**Update** with `uv tool upgrade framx`, then run `framx init` again so that your agents read the new instructions.

**Models.** The first recording with speech downloads Whisper large-v3-turbo, about 1.6 GB. After that, transcription, rendering and checks work offline. To prevent any download, set `HF_HUB_OFFLINE=1` where your agent starts.

### Search by what a shot shows

```bash
uv tool install 'framx[visual]'
```

This adds Google’s SigLIP 2, about 1.5 GB, on first use. It finds shots that look like your words, in English or Chinese. Indexing ten minutes of 1080p takes up to half a minute longer.

### Run a checkout

```bash
git clone https://github.com/Daveyuwang/framx && cd framx
uv run framx app
uv run framx init --harness codex
```

Keep the folder and its `.venv` in place while an agent is connected to it. If your terminal and your chat seem to run different versions, `framx doctor` compares them under `shell CLI`.

## Connect an agent

```bash
framx init --dry-run
framx init --harness codex
```

Without `--harness`, `init` connects every agent it finds. It copies a config file before it changes it, and leaves a registration of your own alone.

| Agent | Where framx is registered | Ready in |
| --- | --- | --- |
| Claude Code | User MCP servers | The next chat |
| Codex | `~/.codex/config.toml` | The next chat |
| OpenCode | `opencode.json` | At once |
| Antigravity | `~/.gemini/config/plugins/framx` | At once |
| DeepSeek Harness | `~/.dsh/cordis.patch.yml` | The next chat |
| Any other MCP client | `framx init --harness generic --json` prints the entry | Depends on the client |

Then ask for an edit in your own words. Your agent decides when to use framx. In Codex, `$framx` at the start of a request makes the choice.

> 剪出访谈里最有用的建议，保留例子，15 秒内，加字幕

### Install the plugin instead

The plugin brings the editing instructions and starts the installed framx.

| Client | Install | Update |
| --- | --- | --- |
| Claude Code | `claude plugin marketplace add Daveyuwang/framx`<br>`claude plugin install framx@framx` | `claude plugin marketplace update framx`<br>`claude plugin update framx@framx` |
| Codex | `codex plugin marketplace add Daveyuwang/framx`<br>`codex plugin add framx@framx` | `codex plugin marketplace upgrade framx`, or `codex plugin add framx@framx` for a local marketplace |

A plugin has its own copy of the instructions. Update it whenever you update framx. `framx doctor` tells you when the one in Codex differs. In Claude Code, `/framx` opens the app or takes a brief, such as `/framx a 45-second LinkedIn reel from ~/Movies/talk.mp4`.

### Write the entry yourself

For Claude Code, run `claude mcp add --scope user framx -- framx mcp`. For Codex, add this to `~/.codex/config.toml`. The long timeout leaves room for indexing.

```toml
[mcp_servers.framx]
command = "framx"
args = ["mcp"]
tool_timeout_sec = 1800
```

For OpenCode 2, add this to `~/.config/opencode/opencode.json`.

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

If a desktop client cannot find `framx`, use the path that `command -v framx` prints. A client that runs without anyone to ask may block tools that need approval. framx never changes those settings.

`framx mcp` speaks stdio. For Streamable HTTP, run `framx mcp --http` and connect to `http://127.0.0.1:8765/mcp` with the bearer token in `~/.config/framx/http-token`.

## Optional services

Each service is off until you set its variables where the MCP server starts. Keep keys out of config files. If your client drops them, as DeepSeek Harness does, write an executable `~/.config/framx/launch` that sets them and runs framx with `"$@"`, then run `framx init`.

### Cloud listener

A full check flags caption lines that do not match the sound. On macOS 26, Apple’s speech model listens to them again on your Mac. A cloud listener takes over that job if you set one up, and also helps with English transcripts.

Set `FRAMX_CLOUD_BASE_URL`, `FRAMX_CLOUD_API_KEY` and `FRAMX_CLOUD_MODEL` for an OpenAI-compatible endpoint that accepts audio. While framx indexes an English recording, the listener receives the parts where two local transcriptions disagree, uncertain words and the names you gave. In a full check it receives every flagged caption line. Each excerpt has a second on either side. In our tests that was 0 to 4% of a talk, and 16% of a panel where people talked over each other. `FRAMX_CLOUD_EXTRA` takes further request options as JSON.

### Image and video generation

Set `FRAMX_GEN_API_KEY` to give your agent the `generate` tool. It makes pictures and short shots from a prompt, and can use your pictures as references or as the first and last frame.

| Variable | Default |
| --- | --- |
| `FRAMX_GEN_PROVIDER` | `ark` (Volcengine Ark), or `openai`, `vertex` |
| `FRAMX_GEN_BASE_URL` | `https://ark.cn-beijing.volces.com/api/v3` |
| `FRAMX_GEN_IMAGE_MODEL` | `doubao-seedream-5-5-261028` |
| `FRAMX_GEN_VIDEO_MODEL` | `doubao-seedance-2-5-260628` |
| `FRAMX_GEN_LIMIT` | `images=8,video_seconds=15,voice_chars=1800,daily_images=30,daily_video_seconds=60,daily_voice_chars=6000` |
| `FRAMX_GEN_EXTRA` | JSON with further `image` and `video` options |

**Limits** count per material folder and per day. Drafts count. framx refuses a request that a known Ark model cannot take before it sends anything.

**Unanswered requests** stay counted, because the provider may have charged for them. For a shot on Ark, framx first looks for the task in Ark’s list and takes it over. If none appears within ten minutes, the seconds come back. A shot that takes longer than five minutes returns a task ID to fetch later.

**Records.** Each result has a `.made.json` file with its prompt, model, input pictures and usage. The editor shows where material came from, and exports list what was generated.

| Other provider | What it takes |
| --- | --- |
| `openai` | A prompt, for the [Image API](https://developers.openai.com/api/docs/guides/image-generation). The default is `gpt-image-2.5-flare`. Sizes are auto, square 1024, 1536×1024 and 1024×1536. |
| `vertex` | An access token as the key, and `FRAMX_GEN_PROJECT`. `FRAMX_GEN_REGION` defaults to `us-central1`. [Imagen](https://docs.cloud.google.com/vertex-ai/generative-ai/docs/image/generate-images) takes a prompt and a shape. [Veo](https://docs.cloud.google.com/gemini/platform/models/video/generate-videos-from-an-image) takes a prompt and an optional first frame, in 16:9 or 9:16, for 4, 6 or 8 seconds. 1080p needs 8. The defaults are `imagen-4.0-generate-001` and `veo-3.1-generate-001`. |

Before you switch, replace the key and clear the model, URL and options, or the old key goes to the new provider. Read its terms and prices first. Ark is tested with real requests. The other two are tested offline only. [Generation benchmark](../eval/runs/EDITING.md#with-a-generator-for-pictures-and-shots)

### Narration

```sh
framx narrate 'The first line. Then a pause.' voice.wav
```

This uses a voice of your Mac. `voice.wav.made.json` records the voice, the script and the time of each sentence. Tell your audience when a voice is synthetic.

- **[Piper](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/CLI.md)** runs locally. Point `FRAMX_VOICE_MODEL` to an `.onnx` file with its `.onnx.json`, and add `--provider piper`. `FRAMX_PIPER_BIN` names the program if it is not on your PATH.
- **[ElevenLabs](https://elevenlabs.io/docs/api-reference/text-to-speech/convert)** receives each sentence and charges for it. Set `FRAMX_VOICE_PROVIDER=elevenlabs`, `FRAMX_VOICE_API_KEY` and `FRAMX_VOICE_ID`, and add `--provider elevenlabs` to the request. The characters count toward `FRAMX_GEN_LIMIT`.

The Mac voices are tested on a real machine, Piper and ElevenLabs with simulated replies.
