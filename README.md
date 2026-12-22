# framx

<!-- mcp-name: io.github.Daveyuwang/framx -->

**Cut a video in Codex or Claude Code. Keep editing it on your Mac.** Give your agent a recording and ask for a cut. You get a movie you can play, plus a local timeline you can reopen in a new chat or adjust by hand.

[**First edit**](#quickstart) · [Six edits](https://daveyuwang.github.io/framx/en/#examples) · [Editor](https://github.com/Daveyuwang/framx/blob/main/docs/README.md) · [中文](https://daveyuwang.github.io/framx/zh/)

| Watch | What we asked Codex |
| --- | --- |
| [<img width="224" alt="Gold jellyfish beside the title Afterglow" src="https://raw.githubusercontent.com/Daveyuwang/framx/main/docs/examples/afterglow.jpg">](https://daveyuwang.github.io/framx/en/#afterglow) | [**On the beat · 6s**](https://daveyuwang.github.io/framx/en/#afterglow)<br>Cut from the blue jellyfish to the gold one on the beat of Tide.wav, with “Afterglow” on the second shot. |
| [<img width="224" alt="Highlighted captions over the glow of a volcanic plume" src="https://raw.githubusercontent.com/Daveyuwang/framx/main/docs/examples/dawn.jpg">](https://daveyuwang.github.io/framx/en/#dawn) | [**Word timing · 4.6s**](https://daveyuwang.github.io/framx/en/#dawn)<br>Trim the long pause in Dawn.mp4 and highlight each word as I say it. |
| [<img width="224" alt="Night Watch in white text beside a lime spiral" src="https://raw.githubusercontent.com/Daveyuwang/framx/main/docs/examples/night-watch.jpg">](https://daveyuwang.github.io/framx/en/#night-watch) | [**Opening title · 7s**](https://daveyuwang.github.io/framx/en/#night-watch)<br>Open Aurora.mp4 with a two-second animated “Night Watch” card in lime and black, with Moon.wav playing throughout. |
| [<img width="224" alt="Zoom into a title moving across the editor" src="https://raw.githubusercontent.com/Daveyuwang/framx/main/docs/examples/studio.jpg">](https://daveyuwang.github.io/framx/en/#studio) | [**Screen recording · 6s**](https://daveyuwang.github.io/framx/en/#studio)<br>Zoom in as I drag the title in Studio.mp4, then pull back to show the whole editor. |
| [<img width="224" alt="Earth through the windows of the space station" src="https://raw.githubusercontent.com/Daveyuwang/framx/main/docs/examples/cupola.jpg">](https://daveyuwang.github.io/framx/en/#cupola) | [**Seamless loop · 6s**](https://daveyuwang.github.io/framx/en/#cupola)<br>Make a six-second seamless loop from Window.mp4 by playing it forward, then backward. |
| [<img width="224" alt="A wide view and a close shot of a lava fountain" src="https://raw.githubusercontent.com/Daveyuwang/framx/main/docs/examples/two-views.jpg">](https://daveyuwang.github.io/framx/en/#two-views) | [**Side by side · 5s**](https://daveyuwang.github.io/framx/en/#two-views)<br>Put Wide.mp4 and Close.mp4 side by side for five seconds, with the wide shot on the left. |

The caption preview is silent. [Watch the title change with the same mix](https://daveyuwang.github.io/framx/en/#afterglow) · [Files and credits](https://github.com/Daveyuwang/framx/blob/main/docs/examples/README.md)

## Quickstart

On an Apple silicon Mac with [uv](https://docs.astral.sh/uv/), Python 3.12+ and Xcode Command Line Tools, open an empty folder. These commands use the published release. To try 0.9.3 before release, [install the candidate](https://github.com/Daveyuwang/framx/blob/main/docs/setup.md#try-the-current-checkout) in the first step.

```bash
uv tool install framx
framx init
framx sample
```

Start a new chat in that folder.

> Turn Speaker.mp4 into an eight-second product teaser with the original music and the words “Mono M01” on the last two seconds, saved as Teaser.mp4.

Try “Change the closing words to ‘Take it anywhere’ and keep the rest.” Keep the source and the local edit record. Run `framx app` to drag a title, trim a shot or press **M** to mark a frame. **Edit sample** works without an agent.

[Setup](https://github.com/Daveyuwang/framx/blob/main/docs/setup.md) · [Chat workflow](https://github.com/Daveyuwang/framx/blob/main/docs/agent-workflow.md) · [CLI and MCP](https://github.com/Daveyuwang/framx/blob/main/docs/tools.md) · [Privacy](https://daveyuwang.github.io/framx/en/privacy/) · [Evidence](https://github.com/Daveyuwang/framx/blob/main/eval/README.md) · [License](https://github.com/Daveyuwang/framx/blob/main/LICENSE)
