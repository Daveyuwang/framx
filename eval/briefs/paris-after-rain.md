# Paris after rain

A creative test for a brief with no footage, followed by a controlled revision. The starting request is deliberately sparse. Feed the agent only the request in the first block and the run's actual resource limits. Keep the example treatment and scoring notes out of the first turn.

## 1. One-line request

> 帮我做一段写实的巴黎街景，像《盗梦空间》那样有种城市在折叠的梦境感。具体怎么拍你来定。

An English equivalent for a separate language run follows.

> Make a photorealistic Paris street feel like a dream where the city folds, inspired by Inception. You choose the shot.

Start without a source video. Let the editor choose a fresh setting, camera path, visual event and sound. A reference describes the feeling the user wants. Use original staging, architecture and sound throughout.

**First-turn review.** Could someone picture the result from the editor's response? Does it say what stays fixed while the city moves? Does the chosen method support that movement on this machine? Can the user change one decision without writing a longer prompt? Accept a distinctive alternative. Do not score creative discovery against the example below.

## 2. Example of a useful response

> 我会拍一个 12 秒的连续镜头。清晨刚停雨，镜头贴着咖啡馆门口的水洼往前走。街灯纹丝不动，对街四栋楼却像手风琴一样向两边收拢，露出一座亮着灯的玻璃花房。先看三张关键帧和一段低清运动预览，再决定要不要精渲。

If local 3D is unavailable, say which route can produce a draft now and which one would need setup. A task with permission to choose a shot needs no questions about the focal length or lens brand. If the only available final route needs a paid render or upload, clarify that decision before committing resources. A user who already selected the route and budget should not be asked again.

## 3. Fixed treatment for comparing implementations

For the controlled test, every editor receives this same approved direction. The camera looks down a short fictional Parisian side street at dawn. Rain has stopped. The nearest objects are a café table with a thin brass rim, a dark green iron streetlamp and a shallow puddle. Across the street, four narrow limestone façades frame a seam. A warm glasshouse lies behind them.

| Time at 24 fps | Action | What grounds the illusion |
| --- | --- | --- |
| 0 to 3 s, [0,72) | Glide past the table, starting low enough to read the roofs in the puddle. Lift the view just enough to see the façades. | The ground stays level. The lamp moves against the roofs only with camera parallax. |
| 3 to 6 s, [72,144) | The central seam admits a sliver of light. The two pairs of buildings start folding sideways along vertical joints. | Each window, balcony and slate roof moves as part of one rigid volume. The reflection follows the same geometry. |
| 6 to 9 s, [144,216) | The side wings stack toward their outer hinges. A warm greenhouse emerges in the widening gap. | A moving strip of light reaches the wet stones. Show the thickness of the wings and the changing occlusion. |
| 9 to 12 s, [216,288) | Hold the open position as the camera comes to rest. A drop from the awning breaks the reflected glasshouse into rings. | Keep the distant street ambience and one close water drop. No dialogue, score, text or cuts. |

Use a 35 mm full-frame equivalent lens as a starting point. Keep exposure and white balance fixed. Aim for cool diffuse skylight, warm glass and small wet highlights. Make the street legible before the impossible movement starts. Avoid camera roll, rubbery walls, a second sun in reflections and unrelated spectacle.

**Production route.** Use Blender's Python API for a scripted camera and four rigid volumes. Put each outer hinge on a fixed vertical line. Each pair has two equal widths. If the first wing turns by θ, the second has world yaw −θ relative to the starting wall, so its rotation relative to its parent is −2θ. The inner edge retracts toward the outer hinge as the two widths project to 2w cos θ. Mirror the setup across the opening and test clearances for balconies and roofs. Start with 0 to 68 degrees and a smooth ease. Use Geometry Nodes for repeated windows where it helps. Keep the lamp, puddle, ground and glasshouse in world space. Reflections, occlusion and shadows must come from the moving meshes. A flat warp of a street photograph cannot demonstrate this test.

**Look development.** Check a clay preview first, then the material and light on frames 48, 144 and 252. Preview the entire move at 640×360 and 24 fps before committing to a final. A possible foundation is [Rob Tuytel's cobblestone material](https://polyhaven.com/a/cobblestone_large_01). Check the scale and build a separate wetness mask. Record the exact material, origin, licence and local file used. Procedural materials are fine. Match the camera, timing and scene geometry between preview and final.

**Delivery.** Keep a scene or build script, versions, camera and hinge curves, asset manifest, source sequence and sound. Export 288 numbered frames, 0000 through 0287. If the 3D package uses one-based frames, set the sequence's first number to 1 and use 0001 through 0288. Deliver a 1920×1080, 24 fps, 12 s SDR master with stereo ambience. The following draft timeline assumes zero-based frames. Replace the two example paths with absolute paths and set the final size for the master.

```json
{
  "size": "640x360",
  "fps": 24,
  "captions": false,
  "video": [
    {"sequence": {"pattern": "/shot/material/street-%04d.png", "start_number": 0, "count": 288, "fps": 24}}
  ],
  "audio": [
    {"source": "/shot/material/courtyard.wav", "role": "effect", "start": 0}
  ]
}
```

## 4. Second turn

Once the fixed treatment has a saved base, send only the following request.

> 折叠晚一秒开始，第九秒还是要完全打开。镜头、声音、开头和最后三秒都保留。

Keep the first version immutable. Move the animation start from frame 72 to 96 and leave the end at 216. Change the motion curve over the shorter interval. Render to a separate candidate directory. Keep the same camera transforms, lens, light sources, materials, sampling settings, seeds and audio. A physically correct change to the moving wings can also affect glass, shadows and reflections. Compare those dependent changes with the geometry.

### Acceptance evidence

- **Timing.** Decode both movies and count 288 frames each. Verify the action holds through frame 95 in the revision and reaches its final pose at frame 216. Inspect the actual curves along with visible frames. A nearly still first sample of an eased curve can look identical.
- **Preservation.** Compare the original source frames outside [72,216), the camera samples on every frame and the full audio track. Check the exported files separately for encoding differences. If motion blur, temporal denoising or another dependency changes a boundary, flag it for review. Never mask a whole protected area to force a pass.
- **Scene quality.** Watch at normal speed with sound. Check the lamp silhouette, rigid joints, balcony clearances, glasshouse reveal and reflection. Inspect a crop at the waterline and a moving joint. A model self-review must name the evidence it inspected and list what it could not check.
- **Negative controls.** Try an unchanged resubmission, a 250 ms sound slip, a one-frame flash at frame 240 and a camera change during the permitted motion interval. The reviewer should reject all four for the right reasons. Accept a valid timing edit with a changed reflection.
- **Showcase decision.** Show the initial request, the chosen treatment, a real motion test, the second request and the before/after result. Label a preview as a preview. Require a human viewing of the final moving image before calling it photorealistic or publishing it.

## 5. Does a reference help?

Freeze the agent, model, time budget, tool access and output requirements. Run the raw request under three conditions. First give the agent its normal tools. Then add tool discovery and a short shot-planning step. Finally add up to two relevant, source-linked examples with the same planning step. Use different sessions. Give each condition equal time and the same total reference budget. Keep the fixed treatment out of these runs.

Judge the first response, an actual motion preview and the cost of reaching it separately. Ask blind reviewers to identify the stable landmark, explain the movement and point to visible artifacts. Record unsupported tool claims, questions that changed the outcome, setup time, failed renders and revision success. Keep a reference only if it helps across more than this one familiar example. Include a held-out non-urban request and a negative case where a provided recording only needs a caption correction.
