# Start from a brief

Describe a shot, set its length and choose how much freedom to give your agent. You can start without a recording.

## Describe the action {#idea}

Choose **New clip → Start from a description**. Name what changes on screen, what stays fixed and how the shot ends.

> Make a 12-second shot of a paper city unfolding on a desk. Keep the red tram in view as the buildings rise. End on the tram crossing a bridge. Use local tools only.

The starting length is 12 seconds. A saved shape can override the usual 16:9. Set the shape explicitly for a vertical clip.

## Choose a method {#method}

Select **Show me a plan before making anything** and click **Ask for a plan**. Compare the options before the agent starts. Reply in **Assistant** or reopen **Waiting for your reply** on Home.

| Material | Approach |
| --- | --- |
| Screenshots and diagrams | Supply the files, then ask for timed labels and a voice-over. |
| A moving 3D scene | Ask for a low-resolution Blender preview. Check camera motion and scale first. |
| Generated shots | [Configure a provider](../privacy/#generate), specify a budget and choose the images the agent may send. |

## Check available tools {#tools}

```bash
framx creative-tools "a miniature city in Blender"
framx doctor --creative
```

Discovery lists tools and possible sources without launching Blender or downloading assets. Use `FRAMX_BLENDER` or `FRAMX_HYTHON` to point to a specific executable. Confirm the licence before using someone else’s material.

## Review the preview {#preview}

Watch the first and last frames, then the moment of fastest motion. If a landmark drifts, name the time and ask for a correction. [Compare the next version](../review/#compare) before accepting it.
