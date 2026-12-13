# Data and services

framx can transcribe, render and check video locally after the speech model downloads. Your agent and optional cloud services have separate data flows.

## Find local files {#files}

| Default location | Contents |
| --- | --- |
| `~/Movies/framx` | New clips. Find the current folder in **Settings → Storage**. |
| `~/Library/Application Support/framx` | Preferences, review history and tool usage. Override with `FRAMX_DATA`. |
| `~/.cache/framx` | Indexes, thumbnails and render records. Override with `FRAMX_CACHE`. |

Tool usage logs can include paths, durations and result sizes. To disable new entries, set `FRAMX_USAGE_LOG=0` in the environment that starts the MCP server.

## Control what you share {#agent}

Your agent’s provider can receive transcripts, frames or other tool results. Review [tool access](../agents/#access) and your provider’s data terms before working with private footage. Keep local editor links private because they can contain a session key.

[Video Prompts](../create/#prompts) searches a bundled library locally. It does not send the brief to GitHub. A source link opens GitHub in your browser. Starting a run shares your brief and any selected idea with your agent and saves them in the local run history.

## Check disputed speech {#speech}

On macOS 26, framx can use Apple’s speech model for a second listen. An optional cloud listener can receive disputed audio, surrounding context and spelling hints. Configure `FRAMX_CLOUD_BASE_URL`, `FRAMX_CLOUD_API_KEY` and `FRAMX_CLOUD_MODEL` for an audio-capable endpoint.

## Generate images or shots {#generate}

Set `FRAMX_GEN_API_KEY` in the environment that launches framx to enable the generator. The default provider is Volcengine Ark. Requests can send prompts and reference images and may incur charges.

Set `FRAMX_GEN_LIMIT` to cap image counts and video seconds per material folder and per day. The default is `images=8,video_seconds=15,daily_images=30,daily_video_seconds=60`. Drafts also count. A `.made.json` file beside generated material records the model, prompt and input images.
