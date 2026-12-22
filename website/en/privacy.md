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

To blur faces, framx looks for them on this Mac. The finished video hides them. Your recording, and a project you export for another editor, still show every face.

**Assistant** sends your request, timeline and available transcript to the selected agent. For [visual feedback or a suggested fix](../review/#self-review), Codex or Claude Code can receive up to 12 sampled frames. A proposed fix can also send shot and title details and up to six frame pairs for comparison. These checks take up to two extra calls. The frame checks attach no source files or audio.

Automatic first-cut review is off by default. A check against your original brief can send the brief and one sheet of up to five moments from the original and up to two alternatives. The app can reuse that decision for ten minutes in the same process.

[Video Prompts](../create/#prompts) searches on this Mac. Opening a source link takes you to GitHub. **Copy prompt** writes a draft to your clipboard. Starting a run sends the description you entered to the agent and saves it in local history. Previewed ideas stay out of that request unless you put them in the description. A search requested through a chat client is visible to that client.

## Check disputed speech {#speech}

On macOS 26, framx can use Apple’s speech model for a second listen. An optional cloud listener can receive disputed audio, surrounding context and spelling hints. Configure `FRAMX_CLOUD_BASE_URL`, `FRAMX_CLOUD_API_KEY` and `FRAMX_CLOUD_MODEL` for an audio-capable endpoint.

## Generate images or shots {#generate}

Set `FRAMX_GEN_API_KEY` in the environment that launches framx to enable the generator. The default provider is Volcengine Ark. Requests can send prompts and reference images and may incur charges.

Set `FRAMX_GEN_LIMIT` to cap image counts and video seconds per material folder and per day. The default is `images=8,video_seconds=15,daily_images=30,daily_video_seconds=60`. Drafts also count. A `.made.json` file beside generated material records the model, prompt and input images.
