# Paris, two short tests

The [brief](../briefs/paris-after-rain.md) asks for a Paris street that feels as if the city folds. Both shots use procedural geometry and synthetic audio. Neither build reads a movie or copies its soundtrack. No external textures or hosted services are needed.

## Overhead Paris, 11.76 seconds

A camera tilts past the lamps and slate roofs. A second city turns overhead until the camera looks straight into its courtyards. The street and the inverted district have independent cameras, lighting and meshes. The overhead transform follows a junction and the roof angle measured from a supplied reference. The two layers are composited through the foreground's alpha. Shadows and reflections do not travel between layers.

Use the repository environment for framx and a separate Blender interpreter for scene building. The run used standalone Blender 4.5.17, Python 3.11 and Metal. The ordinary framx install does not need Blender. Run from the checkout and choose a fresh output folder.

```sh
uv venv --python 3.11 /tmp/paris-bpy
B=/tmp/paris-bpy/bin/python
uv pip install --python "$B" bpy==4.5.17 numpy
D=$(mktemp -d)
P=eval/paris
"$B" "$P/scene.py" "$D/source" --frames 0 --metal
"$B" "$P/overhead/city.py" "$D/city" 1920 6
"$B" "$P/overhead/street.py" "$D/source/street.blend" "$D/street"
.venv/bin/python "$P/overhead/compose.py" "$D"
```

Open `city/Paris.blend` to change the animated district and `street/Street.blend` to change the foreground. The delivery check reads all 282 pictures, verifies the clock, tests the 15-second cap and checks for audio. The same-file comparison tests decoding and repeatability only.

## Courtyard, 12 seconds

The first move opens four joined façades at second three. The revision starts at second four. Both reveal a glasshouse at second nine. The ground, streetlamp and camera give the viewer fixed references. The source frames, settings, sampled poses, audio, material records and timeline stay in the shot folder.

```sh
"$B" "$P/scene.py" "$D/preview" --metal --width 640
.venv/bin/python "$P/build.py" "$D/preview"
"$B" "$P/scene.py" "$D/original" --metal --width 1920 --samples 10
.venv/bin/python "$P/build.py" "$D/original"
"$B" "$P/scene.py" "$D/revision" --metal --width 1920 --samples 10 --start 96
.venv/bin/python "$P/build.py" "$D/revision" --base "$D/original"
"$B" "$P/reopen.py" "$D/revision" --render "$D/check-144.png"
.venv/bin/python "$P/check.py" "$D/original" "$D/revision" --controls
.venv/bin/python "$P/stage.py" "$D/original" "$D/revision" "$D/approved.mp4"
```

The second render only computes frames 72 through 215. Reopen reads the saved transforms from Blender. The independent checks compare every source frame outside that range, all camera samples, both hinge pairs, both decoded mixes and resampled pictures against the intended sequence. Negative controls change the camera, keep the original timing, substitute an old movie, delay audio or flash one frame. The staging exercise supplies the durable new sequence to the app's private proposal path and verifies the saved history. It uses a scripted response and does not start an agent.

The examples test motion and editability. They have no independent viewer rating or measured advantage from reference retrieval.
