# Mono M01

This offline sample uses the fictional speaker and original score from the
[framx showcase](../../../eval/showcase/README.md). The four shots come from
`eval/showcase/mono.py`, the score from `eval/showcase/sound.py` and the
transparent wordmark from `eval/showcase/cuts.py`. No third-party footage,
fonts or music files are bundled.

To rebuild the two assets after making the showcase, run these commands
from the repository root.

```sh
F=$(python -c 'from framx.media import ffmpeg; print(ffmpeg())')
M=.plans/milestone-2/material
"$F" -i "$M/dial.mp4" -i "$M/mono.wav" -c:v libx264 -preset slow -crf 23 \
  -vf scale=960:540:flags=lanczos -pix_fmt yuv420p -c:a aac -b:a 128k \
  -movflags +faststart -map_metadata -1 src/framx/sample/mono.mp4
cp "$M/mono.png" src/framx/sample/wordmark.png
```

The preview plays the source. **Edit sample** copies it and the wordmark
to a new project folder, splits the picture into four shots, places the
score on its own track and adds the wordmark on the last shot.
