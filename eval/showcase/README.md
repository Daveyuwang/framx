# Three short edits

The source render is one ingredient. The framx timelines in [cuts.py](cuts.py) set the cuts, crop, speed, title timing and mix. Each revision has a specific request. Keep the stereo mix and the rest of the edit intact.

| Cut | Revision | Duration | Frames with a detected change, end exclusive |
| --- | --- | ---: | --- |
| Paris street | Delay the courtyard fold by one second. Keep the camera, overhead move and sound. | 14.5 s | 86–102 |
| Mono M01 | Add “Pocket speaker” to the model name after the product reveal. | 12 s | 197–285 |
| Framx Trim | Remove the delay while the draft loads. Change the second caption and keep the save action in sync. | 11 s | 82–194 |

The current Paris cut ends on ripples in the reflection. The only audio is the instrumental score. The [0.7 pilot](../results/0.7.0/README.md) used the earlier mix with rain and wind. To reproduce that version, use the showcase scripts at `b66cf9b` in a separate checkout. The recorded results refer to those earlier inputs.

These are development fixtures. The observed spans depend on encoder and detection thresholds. In the local run, all three final exports passed `framx check --no-cloud`. The decoded stereo PCM hashes matched within each pair. All 288 sampled camera poses of the original and revised courtyard matched. The first visible movement begins after frame 72 and 96 respectively. The film cuts away at frame 102. The street layers in the overhead shot lack cross-layer shadows. The ad features a fictional speaker. The recording shows a manual edit in a real local app session. All three use synthesized instrumental audio without dialogue. Local speech recognition sometimes reported spurious words over the music.

## Sources

Work from the repository root with the framx environment, the macOS system font Helvetica Neue, and a separate Blender Python interpreter `B`. Keep locally generated files out of Git.

1. Follow the [Paris recipe](../paris/README.md) for both takes. Place the two courtyard folders under `.plans/paris-after-rain/{original,revision}` and the overhead movie at `showcase/Overhead-Paris.mp4`. The models and sounds are original. The films contain no excerpts from the movie used for visual reference.
2. Generate the four speaker takes with the commands below. The Blender script writes the scene as well as its frames.
3. For the tutorial, use an 11 s, 1440 × 900, 24 fps screen capture at `.plans/milestone-2/material/demo.mp4`. The original capture used Chrome with a private framx data directory and the four takes in order. Remove shot two at 1.88 s, preview at 4.06 s, close at 8.25 s and save at 9.06 s. Capture timing depends on the machine. Adjust the source edits and sound cues for a new recording. The footage itself stays local.

```sh
D="$PWD/.plans/milestone-2/material"
F=$(.venv/bin/python -c 'from framx import media;print(media.ffmpeg())')
"$B" eval/showcase/mono.py "$D/mono" --width 1280
"$F" -framerate 24 -i "$D/mono/mono-%04d.png" -c:v libx264 -crf 13 -pix_fmt yuv420p -movflags +faststart "$D/dial.mp4"
```

## Rebuild and check

Index each source MP4 with `framx index --no-speech --no-cloud`. The script uses fixed render settings and performs a dry run first. Run one case at a time if only its footage is available.

```sh
for item in paris mono demo; do
  .venv/bin/python eval/showcase/cuts.py "$item" --first
  .venv/bin/python eval/showcase/cuts.py "$item"
done
.venv/bin/python eval/showcase/check.py
for movie in "$PWD"/showcase/milestone-2/*.mp4; do
  .venv/bin/framx check --no-cloud "$movie"
  .venv/bin/framx export "$movie"
done
```

The first cuts live under `.plans/milestone-2/first`. The editable timelines and final movies live under `showcase/milestone-2`. FCPXML and OTIO link to the local sources. Use the framx timeline to reproduce grading, fades, animated framing and loudness mastering.

[check.py](check.py) decodes both versions through OpenCV, checks their length and looks for strong differences outside each allowed interval on a 192 × 96 grid. It compares FFmpeg PCM independently of the framx verdict. It then requires framx to locate a picture change inside the edit and pass mix and duration checks. This catches missing edits and gross drift. Check exact copy, subtle motion, sound design and artistic quality by watching the result.
