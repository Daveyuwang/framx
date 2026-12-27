# framx

<!-- mcp-name: io.github.Daveyuwang/framx -->

**Make and edit video in chat.** Give Codex or Claude Code a recording or an idea. You get a finished movie and the timeline behind it, so the next change can come from you or your agent.

[<img src="https://raw.githubusercontent.com/Daveyuwang/framx/main/docs/revision.webp" width="100%" alt="A request and a later change. The first cuts from a blue jellyfish to a gold one, with the title Afterglow. The second changes only the title to Drift. The shots and the music stay as they are on the timeline.">](https://daveyuwang.github.io/framx/en/)

[Documentation](https://daveyuwang.github.io/framx/en/) | [中文文档](https://daveyuwang.github.io/framx/zh/) | [Examples](https://daveyuwang.github.io/framx/en/#examples) | [Changelog](https://github.com/Daveyuwang/framx/blob/main/CHANGELOG.md)

## Quickstart

You need a Mac with Apple silicon, [uv](https://docs.astral.sh/uv/getting-started/installation/) and the Xcode Command Line Tools (`xcode-select --install`). Open an empty folder and run:

```bash
uv tool install framx
framx init     # connect the agents on this Mac
framx sample   # put a 12-second practice video in this folder
```

Start a new chat in that folder and ask:

> Turn Speaker.mp4 into an eight-second product teaser with the original music and the words “Mono M01” on the last two seconds, saved as Teaser.mp4.

Then change one thing:

> In Teaser.mp4, change the closing words to “Take it anywhere” and keep the rest.

To try it without an agent, run `framx app` and choose **Edit sample**.

## What you can ask for

| | Say it like this |
| --- | --- |
| **Cut a talk** | “Keep the rule about meetings and what came of it. Under 15 seconds.” |
| **Clean it up** | “Cut every um and uh, and mute the client’s name.” |
| **Add words** | “Caption it, and highlight each word as she says it.” |
| **Cut to music** | “Follow the rhythm of ref.mp4 with my skate clips and song.mp3.” |
| **Hide something** | “Blur every face, and the address on screen.” |
| **Fit every platform** | “Give me a square and a vertical version, under 20 MB each.” |

| [<img width="256" alt="Gold jellyfish beside the title Afterglow" src="https://raw.githubusercontent.com/Daveyuwang/framx/main/docs/examples/afterglow.jpg">](https://daveyuwang.github.io/framx/en/#afterglow) | [<img width="256" alt="Highlighted captions over the glow of a volcanic plume" src="https://raw.githubusercontent.com/Daveyuwang/framx/main/docs/examples/dawn.jpg">](https://daveyuwang.github.io/framx/en/#dawn) | [<img width="256" alt="Night Watch in white text beside a lime spiral" src="https://raw.githubusercontent.com/Daveyuwang/framx/main/docs/examples/night-watch.jpg">](https://daveyuwang.github.io/framx/en/#night-watch) |
| :---: | :---: | :---: |
| Cut on the beat | Captions by the word | Animated title |
| [<img width="256" alt="Zoom into a title moving across the editor" src="https://raw.githubusercontent.com/Daveyuwang/framx/main/docs/examples/studio.jpg">](https://daveyuwang.github.io/framx/en/#studio) | [<img width="256" alt="Earth through the windows of the space station" src="https://raw.githubusercontent.com/Daveyuwang/framx/main/docs/examples/cupola.jpg">](https://daveyuwang.github.io/framx/en/#cupola) | [<img width="256" alt="A wide view and a close shot of a lava fountain" src="https://raw.githubusercontent.com/Daveyuwang/framx/main/docs/examples/two-views.jpg">](https://daveyuwang.github.io/framx/en/#two-views) |
| Screen recording | Seamless loop | Side by side |

## How it works

- **The movie stays editable.** When your agent makes a movie with framx, the edit stays on your Mac. Hand the MP4 to a new chat next week, and its shots, titles and sound open as separate tracks. Keep the original footage where it is.
- **A small change stays small.** framx copies the pictures and sound you did not touch whenever it can, and lists what changed.
- **The finished file is checked.** framx looks for missing frames in every export, and for cut-off words, distortion and long silences in edits with speech or music. It reads subtitles you supply back from the picture.
- **You can take over.** `framx app` opens the same edit in Studio. Drag a title, trim a shot, or press **M** to mark the spot your agent should fix.
- **Editing runs on your Mac.** Your agent’s provider still receives the transcripts, frames and short sound excerpts that your agent asks for. [What leaves your Mac](https://daveyuwang.github.io/framx/en/privacy/)

<picture>
  <source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/Daveyuwang/framx/main/docs/editor-light.png">
  <img alt="Studio with a title being placed on the picture. The shots, the title and the music sit on three tracks below." src="https://raw.githubusercontent.com/Daveyuwang/framx/main/docs/editor.png">
</picture>

## Learn more

| Guide | Use it to |
| --- | --- |
| [Setup](https://github.com/Daveyuwang/framx/blob/main/docs/setup.md) | Connect an agent, add visual search, a voice or an image generator |
| [Edit in chat](https://github.com/Daveyuwang/framx/blob/main/docs/agent-workflow.md) | Find the request and the command for each kind of edit |
| [Edit in Studio](https://github.com/Daveyuwang/framx/blob/main/docs/README.md) | Trim, place, compare and export by hand |
| [Tools](https://github.com/Daveyuwang/framx/blob/main/docs/tools.md) and [timelines](https://github.com/Daveyuwang/framx/blob/main/docs/timelines.md) | Look up a command, an MCP tool or a timeline field |
| [Evidence](https://github.com/Daveyuwang/framx/blob/main/docs/evidence.md) | See what has been measured, including where an agent alone did as well or better |

[Apache 2.0](https://github.com/Daveyuwang/framx/blob/main/LICENSE)
