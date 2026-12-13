# Start from a brief

Describe a shot, set its length and choose how much freedom to give your agent. You can start without a recording.

## Describe the action {#idea}

Choose **New clip → Start from a description**. Name what changes on screen, what stays fixed and how the shot ends.

> After the rain, a Paris street folds over the rooftops. Hold the camera at street level until the sky disappears. End on the courtyard reflected in a puddle.

New scenes start at 12 seconds. Choose a shape or use your saved preference. Without a preference, framx uses 16:9. To see an approach before rendering, select **Show me a plan before making anything**.

## Try a shot idea {#prompts}

Open **Video Prompts** below your description. Try “A city street after dark. Rain in the puddles. No music.” You can follow the light across a reflection or keep a landmark in view as the street changes.

1. Preview a suggestion. Each has a source and a check for the finished clip. Select **Include suggested timing** to add a three-part plan. All three actions can happen in one continuous shot.
2. Choose **Use this idea** to send it alongside your words. **Copy prompt** copies a draft for use elsewhere. **Use original brief** removes the suggestion.
3. For a comparison, choose **2** under **How many clips** and tick the option to keep A on your original brief. Switch between **A Brief** and **B Idea** in the editor. A second clip takes extra render time.

If you already specified when something should happen, keep your own timing. For example, if a watch should catch the light in the last second, check the highlight actually lands there.

Search works on this Mac. If nothing fits, your brief stays as written. More detail about the subject or movement can narrow the search.

```bash
framx video-prompts "a rainy street after dark" --length 8 --shape 9:16 --timing
```

Agents can call `video_prompts` with the same brief, length and shape. Set `pick` to a returned ID to try the alternative. Set `timing=true` to add the optional plan. Use `prompt_only=true` to get the draft without source links. See [commands](../commands/#tools).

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
