"""Build the original Paris courtyard. Run with Blender's Python (see README)."""

import argparse
import json
import random
import sys
from math import cos, pi, radians, sin
from pathlib import Path

import bpy
from mathutils import Vector

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("folder", type=Path)
parser.add_argument("--start", type=int, default=72)
parser.add_argument("--end", type=int, default=216)
parser.add_argument("--width", type=int, default=640)
parser.add_argument("--samples", type=int, default=6)
parser.add_argument("--frames", nargs="+", type=int)
parser.add_argument("--base", type=Path)
parser.add_argument("--metal", action="store_true")
parser.add_argument("--clay", action="store_true")
args = parser.parse_args(sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else None)
if not 0 <= args.start < args.end < 288:
    raise ValueError(f"Expected 0 <= start < end < 288, got start={args.start}, end={args.end}")


def base_timing(base_path: Path) -> tuple[int, int]:
    """Read (fold_start, open) from a base take folder or .made.json record."""
    p = base_path.resolve()
    if p.is_file():
        rec = json.loads(p.read_text())
    elif (p / "material" / "street-%04d.png.made.json").is_file():
        rec = json.loads((p / "material" / "street-%04d.png.made.json").read_text())
    elif (p / "settings.json").is_file():
        rec = {"settings": json.loads((p / "settings.json").read_text())}
    else:
        raise FileNotFoundError(f"No shot record or settings.json under {p}")
    shot = rec.get("shot") if isinstance(rec.get("shot"), dict) else {}
    timing = shot.get("timing") if isinstance(shot.get("timing"), dict) else {}
    params = shot.get("params") if isinstance(shot.get("params"), dict) else {}
    settings = rec.get("settings") if isinstance(rec.get("settings"), dict) else {}
    old_start = timing.get("fold_start", params.get("start", settings.get("start")))
    old_end = timing.get("open", params.get("end", settings.get("end")))
    if old_start is None or old_end is None:
        raise ValueError(f"Base record at {p} has no fold timing")
    return int(old_start), int(old_end)


def render_window(start: int, end: int, base: Path | None) -> tuple[int, int]:
    """Half-open [first, last) frame window to render for this take."""
    if base is not None:
        old_start, old_end = base_timing(base)
        return min(old_start, start), max(old_end, end)
    return 0, 288


render_start, render_end = (0, 288) if args.frames else render_window(args.start, args.end, args.base)
out = args.folder.resolve()
out.mkdir(exist_ok=True, parents=True)
rng = random.Random(147)
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.render.engine = "CYCLES"
if args.metal:
    prefs = bpy.context.preferences.addons["cycles"].preferences
    prefs.compute_device_type = "METAL"
    prefs.get_devices_for_type("METAL")
    for device in prefs.devices:
        device.use = device.type == "METAL"
    scene.cycles.device = "GPU"
scene.cycles.samples = args.samples
scene.cycles.use_adaptive_sampling = False
scene.cycles.use_denoising = True
scene.cycles.denoising_use_gpu = args.metal
scene.cycles.denoising_prefilter = "FAST"
scene.cycles.denoising_quality = "BALANCED"
scene.cycles.max_bounces = 3
scene.cycles.diffuse_bounces = 1
scene.cycles.glossy_bounces = 2
scene.cycles.sample_clamp_indirect = 2
scene.cycles.seed = 23
scene.render.use_persistent_data = True
scene.render.fps = 24
scene.frame_start, scene.frame_end = 0, 287
scene.render.resolution_x, scene.render.resolution_y = args.width, args.width * 9 // 16
scene.render.resolution_percentage = 100
scene.render.image_settings.file_format = "PNG"
scene.render.image_settings.color_mode = "RGB"
scene.render.image_settings.compression = 12
scene.view_settings.view_transform = "AgX"
scene.view_settings.look = "AgX - Medium High Contrast"
scene.view_settings.exposure = 0.5
world = bpy.data.worlds.new("After the storm")
scene.world = world
world.use_nodes = True
world.node_tree.nodes["Background"].inputs[0].default_value = (0.43, 0.57, 0.82, 1)
world.node_tree.nodes["Background"].inputs[1].default_value = 0.65


def light(name, where, power, color, size, kind="POINT"):
    data = bpy.data.lights.new(name, kind)
    data.energy, data.color = power, color
    if kind == "SUN":
        data.angle = size
    else:
        data.shadow_soft_size = size
    obj = bpy.data.objects.new(name, data)
    scene.collection.objects.link(obj)
    obj.location = where
    if kind != "SUN":
        obj.visible_glossy = False
    return obj


sun = light("Morning", (0, 0, 20), 2.2, (1, 0.72, 0.44), 0.15, "SUN")
sun.rotation_euler = (radians(41), radians(-23), radians(-25))


def paint(name, color, rough=0.55, metal=0, glow=0, noise=0):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    surface = nodes["Principled BSDF"]
    p = surface.inputs
    p["Base Color"].default_value = (*color, 1)
    p["Roughness"].default_value = rough
    p["Metallic"].default_value = metal
    if glow:
        p["Emission Color"].default_value = (*color, 1)
        p["Emission Strength"].default_value = glow
        mat.cycles.emission_sampling = "NONE"
    if noise:
        tex = nodes.new("ShaderNodeTexNoise")
        tex.inputs["Scale"].default_value = noise
        tex.inputs["Detail"].default_value = 4
        links.new(nodes.new("ShaderNodeTexCoord").outputs["Object"], tex.inputs[0])
        bump = nodes.new("ShaderNodeBump")
        bump.inputs["Strength"].default_value = 0.35
        bump.inputs["Distance"].default_value = 0.012
        links.new(tex.outputs["Fac"], bump.inputs["Height"])
        links.new(bump.outputs[0], p["Normal"])
        mix = nodes.new("ShaderNodeMixRGB")
        mix.inputs[1].default_value = (*(c * 0.45 for c in color), 1)
        mix.inputs[2].default_value = (*(c * 1.38 for c in color), 1)
        links.new(tex.outputs[0], mix.inputs[0])
        links.new(mix.outputs[0], p["Base Color"])
    return mat


trim = paint("Cornices", (0.82, 0.72, 0.59), noise=10)
stone = [
    paint("Limestone", color, noise=7)
    for color in ((0.56, 0.49, 0.4), (0.68, 0.54, 0.36), (0.53, 0.46, 0.38), (0.67, 0.61, 0.52))
]
slate = paint("Zinc", (0.084, 0.105, 0.14), 0.4, 0.46, noise=9)
iron = paint("Cast iron", (0.018, 0.038, 0.035), 0.31, 0.58)
green = paint("Verdigris", (0.041, 0.143, 0.123), 0.32, 0.4, noise=15)
gold = paint("Brass", (0.64, 0.32, 0.08), 0.18, 0.81)
glass = paint("Blue glass", (0.028, 0.055, 0.087), 0.12, 0.45)
amber = paint("Lit apartments", (1, 0.48, 0.16), 0.24, glow=1.6)
fire = paint("Lantern", (1, 0.54, 0.18), 0.19, glow=9)
wine = paint("Café awning", (0.36, 0.033, 0.012), 0.72, noise=24)
ivory = paint("Canvas", (0.83, 0.67, 0.42), 0.69)
leaf = paint("Orange tree", (0.06, 0.17, 0.046), 0.49)
wood = paint("Trunks", (0.11, 0.044, 0.017), noise=13)
porcelain = paint("Porcelain", (0.9, 0.91, 0.89), 0.24)
mortar = paint("Wet mortar", (0.038, 0.045, 0.058), 0.4, noise=12)
pavers = [
    paint("Wet granite", (c, c * 0.96, c * 0.93), 0.18 + c * 0.72, 0.14, noise=13)
    for c in (0.09, 0.13, 0.165, 0.21, 0.24)
]
water = paint("Standing water", (0.018, 0.028, 0.04), 0.039, 0.44)
marble = paint("Table", (0.43, 0.4, 0.34), 0.17, noise=3)

# Batch the masonry and ironwork into one mesh per rigid part.
vertices, faces, colours = [], [], []


def finish(name, at=(0, 0, 0), angle=0, bevel=0):
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(vertices, [], faces)
    palette = dict.fromkeys(colours)
    for i, mat in enumerate(palette):
        mesh.materials.append(mat)
        palette[mat] = i
    mesh.polygons.foreach_set("material_index", [palette[m] for m in colours])
    obj = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(obj)
    obj.location = at
    obj.rotation_euler.z = angle
    if bevel:
        mod = obj.modifiers.new("Round the edges", "BEVEL")
        mod.width, mod.segments = bevel, 1
    vertices.clear()
    faces.clear()
    colours.clear()
    return obj


def prism(a, b, mat):
    n = len(vertices)
    count = len(a)
    vertices.extend(a)
    vertices.extend(b)
    faces.extend([tuple(reversed(range(n, n + count))), tuple(range(n + count, n + 2 * count))])
    for k in range(count):
        i, j = n + k, n + (k + 1) % count
        faces.append((i, j, j + count, i + count))
    colours.extend([mat] * (count + 2))


def box(x, y, z, w, d, h, mat, lean=0):
    a = [(x + i * w / 2, y + j * d / 2, z - h / 2) for i, j in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
    prism(a, [(u, v + lean, t + h) for u, v, t in a], mat)


def rod(a, b, r, mat, end=None, sides=8):
    axis = Vector(b) - Vector(a)
    u = axis.orthogonal().normalized()
    v = axis.normalized().cross(u)
    circle = [cos(i * 2 * pi / sides) * u + sin(i * 2 * pi / sides) * v for i in range(sides)]
    prism(
        [Vector(a) + p * r for p in circle],
        [Vector(b) + p * (end if end is not None else r) for p in circle],
        mat,
    )


def post(x, y, z, h, r, mat, end=None, sides=16):
    rod((x, y, z), (x, y, z + h), r, mat, end, sides)


def window(x, z, w, h, lit):
    box(x, -0.038, z, w + 0.15, 0.15, h + 0.22, trim)
    box(x, -0.126, z, w, 0.04, h, amber if lit else glass)
    for sign in (-1, 1):
        box(x + sign * w * 0.36, -0.148, z, 0.19, 0.018, h, ivory if lit else slate)
    for i in (-1, 0, 1):
        box(x + i * w * 0.47, -0.16, z, 0.05, 0.05, h, ivory)
    for j in (-1, -0.32, 0.32, 1):
        box(x, -0.16, z + j * h * 0.49, w, 0.055, 0.044, ivory)
    box(x, -0.17, z - h / 2 - 0.078, w + 0.29, 0.34, 0.1, trim)
    box(x, -0.125, z + h / 2 + 0.095, w + 0.25, 0.29, 0.12, trim)
    box(x, -0.15, z + h / 2 + 0.19, 0.18, 0.28, 0.23, trim)


def balcony(x, z, width):
    box(x, -0.3, z, width + 0.14, 0.8, 0.125, trim)
    for dz in (0.16, 0.76, 0.84):
        box(x, -0.66, z + dz, width, 0.046, 0.04, iron)
    for i in range(int(width * 9) + 1):
        xx = x - width / 2 + width * i / int(width * 9)
        box(xx, -0.66, z + 0.45, 0.02, 0.028, 0.78, iron)
        if i % 2 == 0:
            rod((xx - 0.088, -0.66, z + 0.42), (xx, -0.66, z + 0.68), 0.011, iron)
            rod((xx, -0.66, z + 0.68), (xx + 0.083, -0.66, z + 0.42), 0.011, iron)
    for sign in (-1, 1):
        xx = x + sign * width / 2
        box(xx, -0.37, z + 0.84, 0.04, 0.63, 0.04, iron)
        rod((xx, -0.04, z - 0.47), (xx, -0.52, z - 0.07), 0.066, trim)


W = 4.55
Y = 21


def facade(k, tall=0):
    wall = stone[k % 4]
    height = 7.72 + 2.43 * tall
    # Mitred edges leave room at the folded joint.
    base = [(-W / 2 + 0.012, 0, 0), (W / 2 - 0.012, 0, 0), (W / 2 - 1.02, 0.39, 0), (-W / 2 + 1.02, 0.39, 0)]
    prism(base, [(x, y, height) for x, y, z in base], wall)
    for j in range(int(height / 0.42)):
        box(0, -0.002, j * 0.42, W - 0.055, 0.016, 0.013, stone[(k + 1) % 4])
    for h, w, mat in (
        (0.25, 0.14, trim),
        (2.52, 0.19, trim),
        (2.65, 0.085, trim),
        (height - 0.21, 0.13, trim),
        (height, 0.21, trim),
    ):
        box(0, -0.048, h, W - 0.1, w + 0.15, w, mat)
    for x in (-2.04, 2.04):
        for j in range(17):
            box(x, -0.05, 0.24 + j * 0.435, 0.34, 0.19, 0.41, trim)
    for x in (-0.98, 0.98):
        for floor in range(2 + tall):
            z = 3.86 + floor * 2.43
            window(x, z, 1.12, 1.76, rng.random() < 0.22)
            if floor == 0 and k % 2:
                for s in (-1, 1):
                    for j in range(11):
                        box(x + s * 0.739, -0.105, z - 0.78 + j * 0.154, 0.242, 0.12, 0.133, green)
            if floor == 1:
                balcony(x, z - 0.99, 1.34)
    balcony(0, 2.84, 3.46)
    for x in (-0.98, 0.98):
        box(x, -0.38, 5.63, 0.89, 0.26, 0.22, wine)
        for j in range(24):
            pt = (x + rng.uniform(-0.49, 0.49), rng.uniform(-0.57, -0.35), rng.uniform(5.7, 6.01))
            rod((x, -0.42, 5.71), pt, 0.078, leaf, 0.04, 5)
            if j % 3 == 0:
                rod(pt, (pt[0] + 0.05, pt[1], pt[2] + 0.08), 0.06, wine, 0.034, 5)
    shop = (green, iron, wine)[k % 3]
    box(0, -0.075, 1.24, 3.77, 0.19, 2.42, shop)
    for i in range(5):
        x = (i - 2) * 0.695
        box(x, -0.19, 1.28, 0.612, 0.05, 1.87, amber if (k + i) % 5 in (1, 2) else glass)
        for z in (0.42, 1.81, 2.17):
            box(x, -0.24, z, 0.64, 0.06, 0.034, gold)
        box(x, -0.24, 1.27, 0.029, 0.05, 1.79, shop)
    for i in range(14):
        x = (i - 6.5) * 0.24
        fabric = ivory if i % 2 and k % 2 else shop
        box(x, -0.8, 2.16, 0.24, 0.115, 0.36, fabric, 0.62)
        box(x, -0.8, 1.94, 0.24, 0.09, 0.18, fabric)
    box(0, -0.09, height + 0.84, W - 0.12, 0.36, 1.68, slate, 0.5)
    box(0, 0.4, height + 1.71, W - 0.14, 0.47, 0.12, iron)
    for i in range(-4, 5):
        box(i * 0.49, -0.25, height + 0.82, 0.017, 0.064, 1.7, iron, 0.5)
    for x in (-0.99, 0.99):
        box(x, 0, height + 0.56, 1, 0.84, 1.12, slate)
        box(x, -0.44, height + 0.55, 0.76, 0.06, 0.9, ivory)
        box(x, -0.48, height + 0.55, 0.67, 0.04, 0.81, glass)
        box(x, -0.512, height + 0.55, 0.046, 0.04, 0.82, trim)
        box(x, -0.512, height + 0.56, 0.68, 0.04, 0.035, trim)
        box(x, -0.25, height + 1.16, 1.12, 0.58, 0.1, iron)
    x = (-1) ** k * 1.62
    box(x, 0.27, height + 1.75, 0.52, 0.61, 1.06, wall)
    for dx in (-0.13, 0.13):
        post(x + dx, 0.27, height + 2.25, 0.37, 0.09, wine)


wings = []
for k in range(4):
    facade(k)
    wings.append(finish("Wing " + str(k)))
for sign in (-1, 1):
    for k in range(6):
        facade(k + sign, 1 + k % 2)
        finish("Arcade", (sign * 10.38, Y - k * W, 0), -sign * pi / 2)
    for k in range(3):
        facade(k, 1)
        finish("Distant street", (sign * (2.14 + k * W), 34, 0))

# The glazed pavilion has a fanlight, wrought iron ribs, and two ranks of trees.
for i in range(23):
    x = (i - 11) * 0.44
    top = 5.05 + max(0, 9 - x * x) ** 0.5
    box(x, 27, top / 2, 0.45, 0.08, top, amber if i % 4 else fire)
    box(x, 24.5, top / 2, 0.044, 0.12, top, green)
    for h in range(1, int(top) + 1):
        box(x, 24.5, h, 0.45, 0.06, 0.046, green)
    if i % 2:
        rod((x, 24.5, top), (x, 27, top), 0.06, iron)
previous = None
for j in range(33):
    a = pi * j / 32
    edge = (3.08 * cos(a), 24.4, 5.05 + 3.08 * sin(a))
    if j:
        rod(previous, edge, 0.12, green)
    if j % 2 == 0:
        rod((0, 24.4, 5.05), edge, 0.027, iron)
    previous = edge
for r in (0.46, 1.36, 2.74):
    for j in range(33):
        a = pi * j / 32
        edge = (r * cos(a), 24.27, 5.05 + r * sin(a))
        if j:
            rod(previous, edge, 0.035, gold)
        previous = edge
for x in (-1.33, 0, 1.33):
    post(x, 24.18, 0, 3.32, 0.068, green)
for i in range(3):
    box(0, 23.55 + i * 0.27, 0.07 + i * 0.135, 4.86 - i * 0.3, 0.51, 0.14, trim)
for x in (-0.68, 0.68):
    box(x, 24.13, 0.94, 1.3, 0.105, 1.17, green)
    box(x, 24.07, 0.94, 1.1, 0.033, 0.94, iron)
    for z in (1.47, 2.82, 3.28):
        box(x, 24.12, z, 1.32, 0.13, 0.084, green)
    post(x * 0.28, 24, 1.39, 0.58, 0.026, gold)
for x in (-4.4, -3.07, 3.07, 4.4):
    post(x, 24.23, 0, 5.24, 0.102, iron)
    post(x, 24.23, 4.81, 0.26, 0.19, gold, 0.125)
for z in (0.24, 4.94, 5.13):
    box(0, 24.33, z, 10, 0.31, 0.12, green)
for i in (-1, 1):
    for y in (23.4, 25.5):
        x = i * (2.8 if y > 24 else 3.9)
        post(x, y, 0, 2.7, 0.096, wood, 0.04)
        for k in range(68):
            tip = (x + rng.uniform(-1.01, 1.01), y + rng.uniform(-0.74, 0.74), rng.uniform(2.6, 4.35))
            rod((x, y, 1.56), tip, 0.024, wood, 0.008)
            for j in range(5):
                point = Vector(tip) + Vector([rng.uniform(-0.34, 0.34) for _ in range(3)])
                rod(tip, point, 0.12, leaf, 0.02, 5)
        post(x, y, 0, 0.8, 0.37, wine, 0.5)
finish("Winter garden")
light("Courtyard", (0, 23.1, 2.1), 1050, (1, 0.4, 0.095), 1.25)

# Wet paving and the shallow pool. A dampened travelling wave reflects the actual meshes.
box(0, 12, -0.165, 26, 64, 0.24, mortar)
for j in range(-12, 100):
    for i in range(-21, 22):
        x, y = (i + 0.5 * (j % 2)) * 0.361, j * 0.242
        box(x, y, -0.057 + rng.uniform(-0.008, 0.006), 0.352, 0.234, 0.112, rng.choice(pavers))
for s in (-1, 1):
    for j in range(44):
        box(5.85 * s, j * 0.62, 0.05, 3.24, 0.61, 0.188, stone[j % 4])
finish("Wet street", bevel=0.012)


def pond(f):
    import numpy as np

    x = np.linspace(-3.6, 3.6, 300)
    y = np.linspace(0.6, 19.8, 520)
    x, y = np.meshgrid(x, y)
    r = np.hypot(x - 0.36, y - 8.26)
    delta = r - (f - 231) / 24 * 1.2
    z = 0.008 + 0.0045 * np.sin(40 * delta) * np.exp(-10 * delta**2 - 0.85 * r) * min(
        1, max(0, (f - 231) / 4)
    )
    z += 0.0004 * np.sin(x * 17 + y * 6) * np.cos(y * 31 + x * 3) - 0.00036 * ((x + 0.4 * np.sin(y * 2)) ** 2)
    return np.stack((x, y, z), axis=2).astype("f").ravel()


bpy.ops.mesh.primitive_grid_add(x_subdivisions=299, y_subdivisions=519)
pool = bpy.context.object
pool.name = "Puddle"
pool.data.materials.append(water)
pool.data.vertices.foreach_set("co", pond(0))
for polygon in pool.data.polygons:
    polygon.use_smooth = True
pool.data.update()


def lamp(x, y):
    post(x, y, 0, 0.45, 0.216, iron, 0.16)
    post(x, y, 0.44, 0.75, 0.142, green, 0.08)
    post(x, y, 1.18, 2.21, 0.071, green, 0.042)
    for h, r in ((0.31, 0.215), (0.56, 0.17), (1.14, 0.116), (1.24, 0.09), (3.15, 0.094), (3.36, 0.176)):
        post(x, y, h, 0.05, r, gold)
    post(x, y, 3.4, 0.11, 0.146, iron, 0.22, 6)
    post(x, y, 3.51, 0.51, 0.195, fire, 0.295, 6)
    post(x, y, 4.02, 0.2, 0.35, green, 0.046, 6)
    post(x, y, 4.22, 0.16, 0.066, iron, 0.012)
    for k in range(6):
        a = k * pi / 3
        rod(
            (x + 0.205 * cos(a), y + 0.205 * sin(a), 3.48),
            (x + 0.315 * cos(a), y + 0.315 * sin(a), 4.04),
            0.021,
            iron,
        )
    light("Lantern", (x, y - 0.35, 3.75), 46, (1, 0.48, 0.16), 0.28)


lamp(3.25, 6.69)
lamp(-4.2, 12.8)
lamp(4.6, 17.2)
for sign in (-1, 1):
    for i in range(8):
        x, y = sign * 4.09, 3 + i * 1.86
        post(x, y, 0, 0.75, 0.065, iron, 0.046)
        post(x, y, 0.69, 0.043, 0.076, gold)
for k in range(3):
    x, y = -1.14 - k * 2.13, -0.46 + 3.1 * k
    post(x, y, 0, 0.73, 0.061, iron)
    post(x, y, 0.701, 0.037, 0.49, gold, sides=64)
    post(x, y, 0.737, 0.005, 0.475, marble, sides=64)
    post(x + 0.2, y, 0.745, 0.014, 0.119, porcelain, sides=48)
    post(x + 0.2, y, 0.759, 0.088, 0.042, porcelain, 0.061, 48)
    post(x + 0.2, y, 0.847, 0.002, 0.052, wood, sides=48)
    for i in range(1, 11):
        a, b = -pi / 2 + pi * (i - 1) / 10, -pi / 2 + pi * i / 10
        rod(
            (x + 0.243 + 0.043 * cos(a), y, 0.805 + 0.033 * sin(a)),
            (x + 0.243 + 0.043 * cos(b), y, 0.805 + 0.033 * sin(b)),
            0.008,
            porcelain,
        )
finish("Café", bevel=0.003)

camera = bpy.data.objects.new("Dolly", bpy.data.cameras.new("35 mm"))
scene.collection.objects.link(camera)
scene.camera = camera
camera.data.lens = 31
camera.data.clip_end = 150
if args.clay:
    scene.view_layers[0].material_override = paint("Clay", (0.48, 0.48, 0.48))


def ease(t):
    t = min(1, max(0, t))
    return t * t * (3 - 2 * t)


poses = []
for frame in range(288):
    glide = ease(frame / 253)
    lift = ease(frame / 117)
    camera.location = (-0.35 + 0.78 * glide, -3.15 + 3.24 * glide, 0.91 + 0.72 * lift)
    camera.rotation_euler = (
        pi / 2 + 0.037 + 0.071 * lift - 0.059 * ease((frame - 190) / 83),
        0,
        -0.014 + 0.034 * glide,
    )
    angle = radians(68) * ease((frame - args.start) / (args.end - args.start))
    for k, obj in enumerate(wings):
        side = -1 if k < 2 else 1
        inner = k in (1, 2)
        offset = 1.5 if inner else 0.5
        obj.location = (side * (2 * W - offset * W * cos(angle)), Y - 0.5 * W * sin(angle), 0)
        obj.rotation_euler.z = (-side if inner else side) * angle
    for obj in [camera, *wings]:
        obj.keyframe_insert("location", frame=frame)
        obj.keyframe_insert("rotation_euler", frame=frame)
    poses.append(
        dict(
            camera=[*camera.location, *camera.rotation_euler, camera.data.lens],
            wings=[[*o.location, o.rotation_euler.z] for o in wings],
        )
    )
# Shape keys keep the water animation editable in the saved .blend.
basis = pool.shape_key_add(name="Still")
for f in range(231, 289, 3):
    key = pool.shape_key_add(name=f"Ripple {f}", from_mix=False)
    key.data.foreach_set("co", pond(f))
    for t, value in ((f - 3, 0), (f, 1), (f + 3, 0)):
        key.value = value
        key.keyframe_insert("value", frame=t)
scene.frame_set(0)
scene.render.filepath = "//street-####"
(out / "poses.json").write_text(json.dumps(poses))
settings = dict(
    blender=bpy.app.version_string,
    start=args.start,
    end=args.end,
    samples=args.samples,
    seed=23,
    width=args.width,
    device=scene.cycles.device,
    clay=args.clay,
)
if not args.frames:
    settings["rendered"] = [[render_start, render_end]]
(out / "settings.json").write_text(json.dumps(settings, indent=2))
bpy.ops.wm.save_as_mainfile(filepath=str(out / "street.blend"), compress=True)
scene.render.filepath = str(out / "street-####")
if args.frames:
    for f in args.frames:
        scene.frame_set(f)
        scene.render.filepath = str(out / f"street-{f:04d}.png")
        bpy.ops.render.render(write_still=True)
else:
    scene.frame_start, scene.frame_end = render_start, render_end - 1
    bpy.ops.render.render(animation=True)
