"""Reframe the original, entirely procedural city as a tilt up the street."""

import bpy, sys
from pathlib import Path
from math import radians
import numpy as np

bpy.ops.wm.open_mainfile(filepath=sys.argv[1])
d = Path(sys.argv[2])
d.mkdir(exist_ok=True, parents=True)
sc = bpy.context.scene
prefs = bpy.context.preferences.addons["cycles"].preferences
if sys.platform == "darwin":
    prefs.compute_device_type = "METAL"
    prefs.get_devices_for_type("METAL")
    for dev in prefs.devices:
        dev.use = dev.type == "METAL"
    sc.cycles.device = "GPU"
sc.cycles.samples = 3
sc.cycles.max_bounces = 1
sc.cycles.use_denoising = True
sc.render.resolution_x = 1152
sc.render.resolution_y = 480
sc.render.film_transparent = True
sc.render.image_settings.color_mode = "RGBA"
sc.render.fps_base = 1.001
sc.frame_start, sc.frame_end = 0, 281
sc.frame_set(0)
for ob in sc.objects:
    if ob.name.startswith("Wing"):
        ob.animation_data_clear()
    if ob.name.startswith("Arcade"):
        ob.scale.z = 1.21
        ob.location.x *= 0.91
cam = sc.camera
cam.animation_data_clear()
cam.data.lens = 24
sun = sc.objects["Morning"].data
for i in range(282):
    u = i / 281
    cam.location = (-3.4 + 2.8 * u, 0.6 + 8 * u, 1.62 + 0.4 * u)
    cam.rotation_euler = (
        radians(90 + 11.7 + 60.9 * (u * u * (3 - 2 * u) * 0.75 + 0.25 * u)),
        0,
        radians(-6 - 82 * u**1.65),
    )
    cam.keyframe_insert("location", frame=i)
    cam.keyframe_insert("rotation_euler", frame=i)
    sun.energy = float(np.interp(i, [0, 65, 152, 281], [2.3, 2.1, 0.09, 0.04]))
    sun.keyframe_insert("energy", frame=i)
sc.frame_set(0)
sc.render.filepath = "//front-####"
bpy.ops.wm.save_as_mainfile(filepath=str(d / "Street.blend"), compress=True)
if len(sys.argv) > 3:
    for f in map(int, sys.argv[3:]):
        sc.frame_set(f)
        sc.render.filepath = str(d / f"front-{f:04d}.png")
        bpy.ops.render.render(write_still=True)
else:
    sc.render.filepath = str(d / "front-####")
    bpy.ops.render.render(animation=True)
