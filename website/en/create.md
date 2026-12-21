# Start from a brief

Describe a shot, set its length and choose how much freedom to give your agent. You can start without a recording.

## Describe the action {#idea}

Choose **New clip → Start from a description**. Name what changes on screen, what stays fixed and how the shot ends.

> After the rain, a Paris street folds over the rooftops. Hold the camera at street level until the sky disappears. End on the courtyard reflected in a puddle.

New scenes start at 12 seconds. Choose a shape or use your saved preference. Without a preference, framx uses 16:9. To see an approach before rendering, select **Show me a plan before making anything**.

## Animate a title or a recording {#motion}

Choose **New clip → Start from a description → Motion title**. Type the headline and a second line. Try **Marquee** for a show opening or **Ripple** for a quieter card. **Create clip** renders locally.

For an audio clip, choose **Wave → Add audio…**. Pick a file and click **Play with sound** to hear up to three seconds. The animation follows the recording. Uncheck **Move with the soundtrack** for a regular wave with the same audio. Use **Duration (s)** to keep a shorter section from the beginning, up to 60 seconds.

To change the text later, select the title in **Shots** and choose **Edit motion title**. You can also send the saved MP4’s path to your agent and ask it to change just the date.

## Preview a shot idea {#prompts}

In **New clip**, start from a description. Try “A city street after dark. Rain in the puddles. No music.” Open **Video Prompts** to see up to two ways to stage the shot.

1. Select a title. Read the idea, follow its source or see what to check in the finished shot.
2. For a three-part plan, turn on **Include suggested timing**. The beats can fit a single take. If framx recognises timing in your description, it leaves those cues alone.
3. **Copy prompt** puts your description and the idea on the clipboard. To use a detail, put it in the description yourself. For example, add “Let one passing light travel across the puddle.”

**Make the clip** uses the description in the text box. Browsing ideas never starts a render, changes the clip count or adds the preview to the agent’s instructions. You can start while the search is still running.

### Search from a terminal

```bash
framx video-prompts "a rainy street after dark"
framx video-prompts "a rainy street after dark" --pick cyberpunk-city --length 8 --timing --prompt
```

The first command shows short ideas and IDs. The second prints a draft for one idea. Add `--details` to a search to see sources and checks. See [commands and MCP tools](../commands/#tools) for agent access.

## Choose a method {#method}

Click **Ask for a plan**. Review the proposed tools, cost and first preview. Reply in **Assistant** or find the conversation in **Library → Waiting for your reply**.

| Material | Approach |
| --- | --- |
| Screenshots and diagrams | Supply the files, then ask for timed labels and a voice-over. |
| A moving 3D scene | Ask for a low-resolution Blender preview. Check camera motion and scale first. |
| Generated shots | [Configure a provider](../privacy/#generate), specify a budget and choose the images the agent may send. |

## Check available tools {#tools}

```bash
framx creative-tools "a Paris street folding overhead in Blender"
framx doctor --creative
```

Discovery lists tools and possible sources without launching Blender or downloading assets. Use `FRAMX_BLENDER` or `FRAMX_HYTHON` to point to a specific executable. Confirm the licence before using someone else’s material.

## Review the preview {#preview}

Watch the first and last frames, then the moment of fastest motion. If a rooftop jumps between frames, give the agent the time and describe what should stay still. [Compare revisions](../review/#compare) before accepting.

Try scrubbing this 12-second illustration. Find the moment the sailboat passes under the sun, then play through it to check the timing.
