"""Original industrial design study, rendered as four camera takes with Blender Python."""

import argparse
import math
import sys
from math import cos, sin, pi
from pathlib import Path

import bpy
from mathutils import Vector

p = argparse.ArgumentParser(description=__doc__)
p.add_argument("directory", type=Path)
p.add_argument("--frames", type=int, nargs="+")
p.add_argument("--width", type=int, default=640)
args = p.parse_args()
root = args.directory.resolve()
root.mkdir(parents=True, exist_ok=True)
bpy.ops.wm.read_factory_settings(use_empty=True)
s = bpy.context.scene
s.render.engine = "CYCLES"
s.cycles.max_bounces = 3
s.cycles.samples = 6 if args.frames else 10
s.cycles.use_denoising = True
s.cycles.denoising_prefilter = "FAST"
if sys.platform == "darwin":
    prefs = bpy.context.preferences.addons["cycles"].preferences
    prefs.compute_device_type = "METAL"
    prefs.get_devices_for_type("METAL")
    if any(d.type == "METAL" for d in prefs.devices):
        for d in prefs.devices:
            d.use = d.type == "METAL"
        s.cycles.device = "GPU"
        s.cycles.denoising_use_gpu = True
s.render.use_persistent_data = True
s.render.resolution_x = args.width
s.render.resolution_y = args.width * 9 // 16
s.render.resolution_percentage = 100
s.render.fps = 24
s.frame_start, s.frame_end = 0, 287
s.view_settings.look = "AgX - Medium High Contrast"
s.world = bpy.data.worlds.new("Softbox")
s.world.use_nodes = True
s.world.node_tree.nodes["Background"].inputs[0].default_value = (0.31, 0.34, 0.39, 1)
s.world.node_tree.nodes["Background"].inputs[1].default_value = 0.53


def mat(name, color, rough=0.48, metal=0, glow=0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    a = m.node_tree.nodes["Principled BSDF"].inputs
    a["Base Color"].default_value = (*color, 1)
    a["Roughness"].default_value = rough
    a["Metallic"].default_value = metal
    if glow:
        a["Emission Color"].default_value = (*color, 1)
        a["Emission Strength"].default_value = glow
    return m


orange = mat("Vermilion", (0.94, 0.076, 0.009), 0.31, 0.29)
edge = mat("Seam", (0.087, 0.007, 0.002))
black = mat("Charcoal", (0.009, 0.01, 0.012), 0.31, 0.23)
mesh = mat("Grille", (0.041, 0.046, 0.054), 0.43, 0.64)
dark = mat("Ports", (0.001, 0.001, 0.001), 0.95)
white = mat("Printed", (1, 0.89, 0.73))
metal = mat("Aluminium", (0.68, 0.66, 0.61), 0.26, 0.84)
knurl = mat("Rim", (0.20, 0.187, 0.16), 0.39, 0.82)
led = mat("Indicator", (1, 0.77, 0.34), 0.35, 0, 4)
floor = mat("Cyclorama", (0.56, 0.55, 0.51), 0.65)


def finish(name, m, r=0):
    o = bpy.context.object
    o.name = name
    o.data.materials.append(m)
    if r:
        tool = o.modifiers.new("Milled edge", "BEVEL")
        tool.width = r
        tool.segments = 7
        tool.harden_normals = True
        o.modifiers.new("Normals", "WEIGHTED_NORMAL")
    return o


def box(name, at, dims, color, r=0):
    bpy.ops.mesh.primitive_cube_add(size=1, location=at)
    bpy.context.object.dimensions = dims
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    return finish(name, color, r)


def disc(name, x, y, z, r, h, m, bevel=0):
    bpy.ops.mesh.primitive_cylinder_add(
        vertices=128, radius=r, depth=h, location=(x, y, z), rotation=(pi / 2, 0, 0)
    )
    return finish(name, m, bevel)


def label(text, x, z, size, m, y=-0.565):
    f = bpy.data.curves.new(text, "FONT")
    f.body = text
    f.size = size
    f.space_character = 1.13
    f.align_y = "CENTER"
    o = bpy.data.objects.new(text, f)
    s.collection.objects.link(o)
    o.location = (x, y, z)
    o.rotation_euler.x = pi / 2
    f.materials.append(m)


box("Ground", (0, 0, -0.1), (200, 200, 0.2), floor)
for x in (-1.21, 1.21):
    box("Foot", (x, 0, 0.055), (0.53, 0.69, 0.11), black, 0.05)
box("Case", (0, 0, 1.28), (3.92, 1.12, 2.40), orange, 0.26)
box("Back", (0, 0.25, 1.28), (3.925, 0.47, 2.405), edge, 0.196)
box("Cap", (0, 0.288, 1.28), (3.93, 0.502, 2.41), orange, 0.20)
disc("Suspension", -0.721, -0.565, 1.29, 1.035, 0.066, black, 0.024)
disc("Edge", -0.721, -0.602, 1.29, 1.002, 0.041, knurl, 0.018)
disc("Face", -0.721, -0.622, 1.29, 0.972, 0.049, mesh, 0.020)
verts, faces = [], []
for j in range(-18, 19):
    for i in range(-16, 17):
        x, z = (i + 0.5 * (j % 2)) * 0.062, j * 0.05369
        if math.hypot(x, z) > 0.919:
            continue
        faces.append(tuple(range(len(verts), len(verts) + 12)))
        verts.extend(
            (x - 0.721 + 0.022 * cos(a * pi / 6), -0.647, z + 1.29 + 0.022 * sin(a * pi / 6))
            for a in range(12)
        )
gr = bpy.data.meshes.new("Hexagonal grid")
gr.from_pydata(verts, [], faces)
gr.materials.append(dark)
s.collection.objects.link(bpy.data.objects.new("Acoustic ports", gr))
disc("Bezel", 1.08, -0.571, 1.62, 0.458, 0.076, edge, 0.03)
disc("Sleeve", 1.08, -0.684, 1.62, 0.399, 0.21, knurl, 0.018)
for i in range(88):
    a = 2 * pi * i / 88
    box(
        "Flute", (1.08 + 0.398 * cos(a), -0.69, 1.62 + 0.398 * sin(a)), (0.015, 0.171, 0.018), metal, 0.004
    ).rotation_euler.y = -a
disc("Dial", 1.08, -0.789, 1.62, 0.395, 0.067, metal, 0.024)
disc("Centre", 1.08, -0.824, 1.62, 0.328, 0.006, metal, 0.002)
tick = box("Indicator", (1.08, -0.831, 1.62), (0.025, 0.009, 0.136), black, 0.004)
for i in range(23):
    a = (-0.27 + i * 0.07) * pi
    box(
        "Mark",
        (1.08 + 0.512 * cos(a), -0.564, 1.62 + 0.512 * sin(a)),
        (0.058 if i % 2 == 0 else 0.029, 0.004, 0.009),
        white,
    ).rotation_euler.y = -a
label("mono", 0.61, 0.74, 0.263, white)
label("M  0 1", 0.62, 0.475, 0.102, white)
disc("Lamp", 1.503, -0.567, 0.744, 0.05, 0.018, black, 0.004)
disc("Light", 1.503, -0.583, 0.744, 0.031, 0.02, led, 0.005)
for x in (0.79, 1.09, 1.39):
    box("Key", (x, 0, 2.49), (0.236, 0.285, 0.075), black, 0.03)
for i in range(8):
    box("Side vent", (1.96, -0.272, 1.05 + i * 0.073), (0.008, 0.294, 0.035), edge, 0.003)


def aim(o, point):
    o.rotation_euler = (Vector(point) - o.location).to_track_quat("-Z", "Y").to_euler()


def softbox(at, power, width, height, color):
    bpy.ops.object.light_add(type="AREA", location=at)
    light = bpy.context.object
    light.data.shape = "RECTANGLE"
    light.data.size = width
    light.data.size_y = height
    light.data.color = color
    light.data.energy = power
    aim(light, (0, 0, 1))


softbox((-4, -3, 7), 680, 4, 3, (1, 0.91, 0.81))
softbox((4, 1.5, 4.4), 710, 1.2, 4, (0.85, 0.94, 1))
softbox((0, 2, 5), 450, 4, 1, (1, 0.94, 0.8))
softbox((1, -5, 2), 90, 2, 4, (0.95, 0.96, 1))
bpy.ops.object.camera_add()
cam = bpy.context.object
s.camera = cam
cam.data.lens = 58
cam.data.dof.use_dof = True
# The dial turns on the first sound. Three short details lead to the lockup.
for start, end, a, b, target, aperture in [
    (0, 59, (3.2, -3.15, 2.62), (1.53, -3.54, 1.76), (0.975, -0.73, 1.475), 2.6),
    (60, 113, (-3.54, -3.81, 1.02), (-1.5, -4.2, 2.33), (-0.63, -0.637, 1.36), 3.7),
    (114, 191, (6.3, -4.1, 4.01), (1.32, -7.56, 3.72), (0, 0, 1.23), 6.3),
    (192, 287, (3.07, -12.59, 4.93), (2.06, -11.79, 4.32), (-1.24, -0.38, 1.24), 7.1),
]:
    for f in range(start, end + 1):
        u = (f - start) / (end - start)
        v = 0.34 * u + 0.66 * u * u * (3 - 2 * u)
        cam.location = Vector(a).lerp(Vector(b), v)
        aim(cam, target)
        cam.data.dof.focus_distance = (cam.location - Vector(target)).length
        cam.data.dof.aperture_fstop = aperture
        for key in ("location", "rotation_euler"):
            cam.keyframe_insert(key, frame=f)
        for key in ("focus_distance", "aperture_fstop"):
            cam.data.dof.keyframe_insert(key, frame=f)
        t = max(0, min(1, (f - 10) / 38))
        theta = 1.3 - 2 * t * t * (3 - 2 * t)
        tick.location = (1.08 + 0.298 * sin(theta), -0.831, 1.62 + 0.298 * cos(theta))
        tick.rotation_euler.y = theta
        for key in ("location", "rotation_euler"):
            tick.keyframe_insert(key, frame=f)
s.frame_set(0)
s.render.filepath = "//mono-####"
bpy.ops.wm.save_as_mainfile(filepath=str(root / "mono.blend"), compress=True)
if args.frames:
    for f in args.frames:
        s.frame_set(f)
        s.render.filepath = str(root / f"mono-{f:04d}.png")
        bpy.ops.render.render(write_still=True)
else:
    s.render.filepath = str(root / "mono-####")
    bpy.ops.render.render(animation=True)
