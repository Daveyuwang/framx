# Data and services

framx edits, transcribes and checks on your Mac. This page lists what your agent and the optional services can receive.

## What your agent’s provider receives {#agent}

| When | What is sent |
| --- | --- |
| You ask for an edit, in chat or with **Make the clip** | Your request, and the transcripts, frames, results and sound excerpts of up to 20 seconds that your agent asks for |
| You ask in **Assistant** | Your request, the timeline and the transcript. The agent can also ask for frames and sound. |
| You ask for a visual review | Up to 12 frames, then up to 6 pairs of frames if there is a change to compare |
| **Review the first cut against my brief** is on | Your brief and one sheet with up to 5 moments |

The visual reviews send no sound and no source files, and make at most two extra calls. The review of the first cut is off unless you turn it on.

A link to the editor holds a private key. Do not share it.

framx finds faces on your Mac and blurs them in the finished movie. It can miss one, so watch the movie before you share it. Your recording and an exported project still show them.

## Where files live {#files}

| Folder | Contents |
| --- | --- |
| `~/Movies/framx` | New clips. **Settings → Storage** shows the folder, and `framx settings --clips /new/folder` changes it. |
| `~/Library/Application Support/framx` | Preferences, review history and the usage log. `FRAMX_DATA` moves it. |
| `~/.cache/framx` | Transcripts, thumbnails and edit records. `FRAMX_CACHE` moves it. |

[Project backups](../export/#backup) go to the folder you choose. Before sharing one, review the full recordings and earlier cuts it contains. Even without the original files, the backup can include transcripts and corrections for the whole recording. Your preferences, review history and usage log stay in this library.

The usage log holds file paths, times and sizes, and never your words or pictures. Set `FRAMX_USAGE_LOG=0` where the MCP server starts to turn it off.

## What framx downloads {#speech}

The first recording with speech downloads a speech model of about 1.6 GB. After that, transcription works offline. To prevent any model download, set `HF_HUB_OFFLINE=1`.

You can add a cloud service that listens again where the transcript is in doubt. It receives those seconds of sound, some context and the names you supplied, and in a full check every caption line that was flagged. Set `FRAMX_CLOUD_BASE_URL`, `FRAMX_CLOUD_API_KEY` and `FRAMX_CLOUD_MODEL`.

A voice-over from a Mac voice or Piper stays on your Mac. With ElevenLabs, the service receives your script.

## Generated pictures and shots {#generate}

Generation is off until you set `FRAMX_GEN_API_KEY`. The provider, by default Volcengine Ark, receives your prompts and reference pictures and may charge for them.

`FRAMX_GEN_LIMIT` caps the use. By default that is 8 pictures and 15 seconds of video for each material folder, and 30 pictures and 60 seconds a day. Drafts count. A `.made.json` file beside each result records the model, the prompt and the pictures used. [Set up a provider](https://github.com/Daveyuwang/framx/blob/main/docs/setup.md#optional-services)
