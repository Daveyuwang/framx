"""Verify the archived Blender project independently of its build process."""

import argparse
import json
from pathlib import Path

import bpy
import numpy as np

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("folder", type=Path)
parser.add_argument("--render", type=Path, help="Optional test render of frame 144")
args = parser.parse_args()
folder = args.folder.resolve()
bpy.ops.wm.open_mainfile(filepath=str(folder / "street.blend"))
scene = bpy.context.scene
poses = json.loads((folder / "poses.json").read_text())
if len(poses) != 288 or (scene.frame_start, scene.frame_end) != (0, 287):
    raise ValueError("Incomplete scene clock")
if any(i.source == "FILE" and not i.packed_file for i in bpy.data.images):
    raise ValueError("Unpacked textures")
for i, pose in enumerate(poses):
    scene.frame_set(i)
    camera = scene.camera
    np.testing.assert_allclose(
        [*camera.location, *camera.rotation_euler, camera.data.lens], pose["camera"], atol=1e-6
    )
    for k, expected in enumerate(pose["wings"]):
        wing = scene.objects[f"Wing {k}"]
        np.testing.assert_allclose([*wing.location, wing.rotation_euler.z], expected, atol=1e-6)
if args.render:
    if args.render.exists():
        raise ValueError("Choose a fresh output path")
    scene.frame_set(144)
    scene.render.filepath = str(args.render.resolve())
    bpy.ops.render.render(write_still=True)
print("Reopened all 288 samples and four wings with no external textures")
