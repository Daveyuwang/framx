# Start from a brief

Describe a shot, set its length and choose how much freedom to give your agent. You can start without a recording.

## Describe the action {#idea}

Choose **New clip → Start from a description**. Name what changes on screen, what stays fixed and how the shot ends.

> After the rain, a Paris street folds over the rooftops. Hold the camera at street level until the sky disappears. End on the courtyard reflected in a puddle.

New scenes start at 12 seconds. Choose a shape or use your saved preference. Without a preference, framx uses 16:9. To see an approach before rendering, select **Show me a plan before making anything**.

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
