# Paris, two short tests

The [brief](../briefs/paris-after-rain.md) asks for a Paris street that feels as if the city folds. Both shots use procedural geometry and synthetic audio. Neither build reads a movie or copies its soundtrack. No external textures or hosted services are needed.

## Overhead Paris, 11.76 seconds

A camera tilts past the lamps and slate roofs. A second city turns overhead until the camera looks straight into its courtyards. The street and the inverted district have independent cameras, lighting and meshes. The overhead transform follows a junction and the roof angle measured from a supplied reference. The two layers are composited through the foreground's alpha. Shadows and reflections do not travel between layers.

Use the repository environment for framx and a separate Python 3.11 environment with `bpy==4.5.17` and `numpy` for scene building. The run used standalone Blender 4.5.17, Python 3.11 and Metal, whereas the ordinary framx install does not need Blender. Run from the checkout, export `BLENDER_PY` pointing at that Blender Python interpreter and choose a fresh output folder.

```sh
# Export BLENDER_PY to a Python 3.11 interpreter with bpy==4.5.17 and numpy installed, e.g.:
# export BLENDER_PY=/path/to/bpy-venv/bin/python
export BLENDER_PY
D=$(mktemp -d)
P=eval/paris
"$BLENDER_PY" "$P/scene.py" "$D/source" --frames 0 --metal
"$BLENDER_PY" "$P/overhead/city.py" "$D/city" 1920 6
"$BLENDER_PY" "$P/overhead/street.py" "$D/source/street.blend" "$D/street"
.venv/bin/python "$P/overhead/compose.py" "$D"
```

Open `city/Paris.blend` to change the animated district and `street/Street.blend` to change the foreground. The delivery check reads all 282 pictures, verifies the clock, tests the 15-second cap and checks for audio. The same-file comparison tests decoding and repeatability only.

## Courtyard, 12 seconds

The first move opens four joined façades at second three. The revision starts at second four. Both reveal a glasshouse at second nine. The ground, streetlamp and camera give the viewer fixed references. The source frames, settings, sampled poses, audio, material records and timeline stay in the shot folder.

```sh
"$BLENDER_PY" "$P/scene.py" "$D/preview" --metal --width 640
.venv/bin/python "$P/build.py" "$D/preview"
"$BLENDER_PY" "$P/scene.py" "$D/original" --metal --width 1920 --samples 10
.venv/bin/python "$P/build.py" "$D/original"
"$BLENDER_PY" "$P/scene.py" "$D/revision" --metal --width 1920 --samples 10 --start 96 --base "$D/original"
.venv/bin/python "$P/build.py" "$D/revision" --base "$D/original"
"$BLENDER_PY" "$P/reopen.py" "$D/revision" --render "$D/check-144.png"
.venv/bin/python "$P/check.py" "$D/original" "$D/revision" --controls
.venv/bin/python "$P/stage.py" "$D/original" "$D/revision" "$D/approved.mp4"
```

Each build writes a `shot` block into `material/street-%04d.png.made.json` with the take name, stage (`preview` or `final`), target final size, input stamps (`street.blend` and `settings.json`), timing marks (`fold_start` and `open`), protected ranges, scene parameters, base take metadata and a single-command `build.py --rebuild` entry that re-renders the scene, refreshes `material/` and rewrites the record. As a result, `scene.py` derives the revision's re-render window (frames 72 through 215) from the base take's record instead of a fixed range, and `check.py` reads the timing marks, protected ranges and target size from those records. Because the preview record declares the final size, a timeline that omits `size` keeps the final frame size while framx flags preview frames, changed project inputs or stale frames on disk.

Reopen reads the saved transforms from Blender. In addition, the independent checks compare every source frame inside the protected ranges, all camera samples, both hinge pairs, both decoded mixes and resampled pictures against the intended sequence. Negative controls change the camera, keep the original timing, substitute an old movie, delay audio or flash one frame. Finally, the staging exercise supplies the durable new sequence to the app's private proposal path and verifies the saved history, using a scripted response without starting an agent.

The examples test motion and editability. They have no independent viewer rating or measured advantage from reference retrieval.
