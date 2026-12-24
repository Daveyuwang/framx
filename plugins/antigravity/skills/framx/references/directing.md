# Direct a short video from a brief

Use the audience and destination to choose the frame, reading distance, runtime and ending. Check available material and permissions. Infer reversible choices. Ask only when a missing fact changes the outcome. If asked for a proposal, wait before making assets.

For animated lettering, compose the headline and details as editable [motion titles](graphics.md). Match the visual idea to the material. To drive a blue wave with the full sound of a track, use the exact duration and colors of the brief in a timeline like this.

```json
{"size":"1280x720","loudness":false,
 "video":[{"title":["ON AIR","New episode"],"duration":6,"background":"#F5F4EE",
           "motion":{"style":"wave","sync":"mix","accent":"#315BCD"}}],
 "audio":[{"source":"/path/to/program.wav"}]}
```

For custom animation keep the source project and its dependencies. Separate text from the artwork when the wording could change.

## Pick shots that do different work

For a product film, an opening detail can establish the action. Let a wider second shot explain what moved and a final hold reveal the product. For a tutorial, show the outcome first, demonstrate the one action that produces it, then leave the result legible. For a talk, connect a claim to its evidence and consequence. Avoid repeating the opening line as a closing summary.

Give each shot a short `story` identifying its purpose. Keep the timeline's `story` in viewing order. Use the shot list as the basis for review. If one shot fails, change that shot and inspect the join on either side. Keep the other sources and timing stable.

| Product example | Picture and movement | Sound to place | Evidence to inspect |
| --- | --- | --- | --- |
| 0 to 2.5 s | Finger turns the dial in close-up | Mechanical click at the stop | First frame, visible contact, direction |
| 2.5 to 4.5 s | Raking light reveals the grille | First note or pulse | Exposure and material texture |
| 4.5 to 8 s | Camera opens to show the whole speaker | Phrase resolves | Silhouette and direction across cuts |
| 8 to 12 s | Product holds beside an editable name | Decay and short tail | Last legible frame, clear edges, no clipped tail |

These are possible beats. Match the available pictures, voice and measured music. For movement, specify what stays fixed, where each move lands and which action motivates the cut. A screen recording needs legible type and an unobstructed pointer. A demonstration needs the state before and after a change. Product geometry and lighting should persist through an angle change.

## Follow a film the user likes

Read it with `prepare_edit(film,mode="shots")`. If it is cut to music, the page says how: its tempo, how many cuts fall on a beat or start a bar, and each shot's length in beats. Then read the new song with `framx call music`. Start it on one of its bars, give your shots the same lengths in its beats (60 / tempo seconds each) and set `"snap":"beats"`. Keep the lengths as uneven as they are in the film, and put the strongest moments on the cuts that start a bar. A film kept as a reference shows its rhythm in `profile`.

## Finish the film

- Build a short test of the risky movement or effect. Inspect a start, a decisive frame and the landing at delivery size. Use `frames` with a region for small UI text. Check the transition itself in playback.
- Time speech first when it carries the message. Use music cues for punctuation. Keep narration understandable and leave enough natural sound to make actions feel connected. Listen to joins if the host supports audio. State what you measured when listening is unavailable.
- Save editable layers, input files, code and creation records. For a generated shot, keep recurring subjects and scale consistent with reference frames. See [material](material.md) and [graphics](graphics.md).
- Look at real frames of the finished file, then evaluate the brief separately from the technical checks. Check spelling, crop, motion, timing, source attribution and the intended final impression. Report any unverified detail.
