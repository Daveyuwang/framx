"""Overhead Paris. Build in standalone Blender Python 4.5.17 with Metal."""

import bpy, sys, random, json
import numpy as np
from math import pi, cos, sin, radians, hypot, atan2
from pathlib import Path

d = Path(sys.argv[1]).resolve()
w, samples = map(int, sys.argv[2:4])
d.mkdir(exist_ok=True, parents=True)
rnd = random.Random(643)
U = rnd.uniform
C = rnd.choice
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
sc.render.engine = "CYCLES"
prefs = bpy.context.preferences.addons["cycles"].preferences
if sys.platform == "darwin":
    prefs.compute_device_type = "METAL"
    prefs.get_devices_for_type("METAL")
    for dev in prefs.devices:
        dev.use = dev.type == "METAL"
    sc.cycles.device = "GPU"
sc.cycles.samples = samples
sc.cycles.seed = 18
sc.cycles.max_bounces = 1
sc.cycles.use_denoising = True
sc.cycles.denoising_use_gpu = sys.platform == "darwin"
sc.cycles.denoising_prefilter = "FAST"
sc.cycles.denoising_quality = "BALANCED"
sc.render.use_persistent_data = True
sc.render.fps = 24
sc.render.fps_base = 1.001
sc.frame_start, sc.frame_end = 0, 281
sc.render.resolution_x = w
sc.render.resolution_y = w * 5 // 12
sc.render.resolution_percentage = 100
sc.render.image_settings.file_format = "PNG"
sc.view_settings.view_transform = "AgX"
sc.view_settings.look = "AgX - Medium High Contrast"
sc.world = bpy.data.worlds.new("Northern light")
sc.world.use_nodes = True
sc.world.node_tree.nodes["Background"].inputs[0].default_value = (0.54, 0.68, 0.91, 1)
sc.world.node_tree.nodes["Background"].inputs[1].default_value = 0.69


def obj(name, data, at=(0, 0, 0)):
    o = bpy.data.objects.new(name, data)
    sc.collection.objects.link(o)
    o.location = at
    return o


cam = obj("35mm / reference gate", bpy.data.cameras.new("35mm"))
sc.camera = cam
cam.data.lens = 30
cam.data.clip_end = 1200
fold = obj("Paris | overhead district", None)
sun = obj("Sun", bpy.data.lights.new("Sun", "SUN"))
sun.parent = fold
sun.data.angle = 0.17
sun.data.color = (1, 0.84, 0.7)
sun.rotation_euler = (0.78, 0.49, 0.12)


def paint(name, color, noise=False):
    m = bpy.data.materials.new(name)
    m.diffuse_color = (*color, 1)
    m.use_nodes = True
    tree = m.node_tree
    bs = tree.nodes["Principled BSDF"]
    bs.inputs[0].default_value = (*color, 1)
    bs.inputs["Roughness"].default_value = 0.72
    if noise:
        tex = tree.nodes.new("ShaderNodeTexNoise")
        tex.inputs["Scale"].default_value = 0.65
        tex.inputs["Detail"].default_value = 4
        tree.links.new(tree.nodes.new("ShaderNodeTexCoord").outputs["Object"], tex.inputs[0])
        mix = tree.nodes.new("ShaderNodeMixRGB")
        mix.inputs[1].default_value = (*(x * 0.28 for x in color), 1)
        mix.inputs[2].default_value = (*(x * 1.72 for x in color), 1)
        tree.links.new(tex.outputs[0], mix.inputs[0])
        tree.links.new(mix.outputs[0], bs.inputs[0])
    return m


slates = [
    paint("Zinc", (0.81 * x, 0.93 * x, x), True) for x in (0.13, 0.19, 0.29, 0.22, 0.18, 0.24, 0.15, 0.115)
]
walls = [paint("Stone", (x, 0.8 * x, 0.6 * x), True) for x in (0.30, 0.48, 0.42, 0.60, 0.36)]
trim = paint("Limestone", (0.62, 0.57, 0.48))
flash = paint("Flashing", (0.4, 0.48, 0.55))
brick = paint("Brick", (0.29, 0.126, 0.08), True)
iron = paint("Ironwork", (0.031, 0.027, 0.025))
glass = paint("Window", (0.016, 0.031, 0.05))
wood = paint("Shutter", (0.12, 0.118, 0.108))
occl = paint("Gutter", (0.042, 0.045, 0.056))
road = paint("Asphalt", (0.041, 0.045, 0.046), True)
stripe = paint("Crossing", (0.24, 0.246, 0.24), True)
trees = paint("Linden", (0.034, 0.072, 0.014), True)
sidewalk = paint("Kerb", (0.151, 0.15, 0.14), True)
cars = [glass, glass, wood, iron, iron, occl, slates[0], brick, trim, slates[1]]
vs, fs, ms = [], [], []


def quad(a, b, c, e, m):
    fs.append(tuple(range(len(vs), len(vs) + 4)))
    vs.extend((a, b, c, e))
    ms.append(m)


def box(x, y, z, a, b, c, m, t=0):
    X, Y = cos(t) * a / 2, sin(t) * a / 2
    u, v = -sin(t) * b / 2, cos(t) * b / 2
    k = len(vs)
    for h in (z - c / 2, z + c / 2):
        vs.extend(
            [
                (x - X - u, y - Y - v, h),
                (x + X - u, y + Y - v, h),
                (x + X + u, y + Y + v, h),
                (x - X + u, y - Y + v, h),
            ]
        )
    fs.extend([(k + 3, k + 2, k + 1, k), (k + 4, k + 5, k + 6, k + 7)])
    for i in range(4):
        j = (i + 1) % 4
        fs.append((k + i, k + j, k + j + 4, k + i + 4))
    ms.extend([m] * 6)


def mesh(name):
    data = bpy.data.meshes.new(name)
    data.from_pydata(vs, [], fs)
    pal = dict.fromkeys(ms)
    for i, m in enumerate(pal):
        data.materials.append(m)
        pal[m] = i
    data.polygons.foreach_set("material_index", [pal[m] for m in ms])
    vs.clear()
    fs.clear()
    ms.clear()
    return data


def ring(inset, height):
    x, y = 29 - inset, 31 - inset
    t = 5.5 - 0.22 * inset
    return [
        (-x + t, -y, height),
        (x - t, -y, height),
        (x, -y + t, height),
        (x, y - t, height),
        (x - t, y, height),
        (-x + t, y, height),
        (-x, y - t, height),
        (-x, -y + t, height),
    ]


def pts(a, b, t):
    return tuple(i + t * (j - i) for i, j in zip(a, b))


def band(a, b, m):
    for i in range(8):
        j = (i + 1) % 8
        quad(a[i], a[j], b[j], b[i], m)


def house(k):
    h = 18 + k * 0.83
    band(ring(-1.75, 0.21), ring(0, 0.21), sidewalk)
    band(ring(-1.75, 0), ring(-1.75, 0.21), sidewalk)
    box(0, 0, 0.07, 43, 49, 0.1, occl)
    for inset, sign in [(0, 1), (13, -1)]:
        edge = ring(inset, h)
        for i, A in enumerate(edge):
            B = edge[(i + 1) % 8]
            angle = atan2(B[1] - A[1], B[0] - A[0])
            X, Y = cos(angle), sin(angle)
            L = hypot(B[1] - A[1], B[0] - A[0])

            def P(u, v, z):
                return (A[0] + X * u - Y * v * sign, A[1] + Y * u + X * v * sign, z)

            def block(x, y, z, width, depth, height, m):
                box(*P(x, y, z), width, depth, height, m, angle)

            n = round(L / 2.9)
            stone = C(walls)
            for j in range(n):
                if j % 5 == 0:
                    stone = C(walls)
                a, b = j * L / n, (j + 1) * L / n
                u = (a + b) / 2
                quad(P(a, 0, 0), P(b, 0, 0), P(b, 0, h), P(a, 0, h), stone)
                for r in range(6):
                    z = h * (r + 0.54) / 6
                    q = 0.61 if r > 0 else 1.17
                    quad(
                        P(u - q, -0.06, z - 1.04),
                        P(u + q, -0.06, z - 1.04),
                        P(u + q, -0.06, z + 0.96),
                        P(u - q, -0.06, z + 0.96),
                        C([glass, glass, iron, wood]),
                    )
                    if j % 3 and r in (2, 3, 4):
                        block(u, -0.18, z - 0.94, 1.64, 0.44, 0.14, trim)
                        block(u, -0.42, z - 0.59, 1.6, 0.06, 0.39, iron)
                if j % 2 == 0:
                    block(u, 0.7, h + 1.1, 1.46, 1.23, 1.98, C(slates))
                    block(u, 0.02, h + 1.24, 0.94, 0.15, 1.19, glass)
                    block(u, 0.67, h + 2.14, 1.62, 1.48, 0.11, flash)
            for z, depth, m in [
                (3.3, 0.38, trim),
                (6.4, 0.57, trim),
                (6.8, 0.74, iron),
                (h - 3.2, 0.57, trim),
                (h - 2.77, 0.74, iron),
                (h - 0.4, 0.24, trim),
                (h, 0.61, trim),
                (h + 0.12, 0.43, occl),
            ]:
                block(L / 2, 0, z, L, depth, 0.17, m)
            rings = [ring(inset, h), ring(inset + sign * 1.6, h + 3.2), ring(inset + sign * 6.5, h + 4.1)]
            for first, last in zip(rings, rings[1:]):
                j = (i + 1) % 8
                sheets = round(L / 1.05)
                for q in range(sheets):
                    s, e = q / sheets, (q + 1) / sheets

                    def strip(t):
                        return pts(first[i], first[j], t), pts(last[i], last[j], t)

                    a, b = strip(s)
                    c, e = strip(e)
                    quad(a, c, e, b, C(slates))
                    v, u = strip(s + 0.06 / sheets)
                    quad(
                        (a[0], a[1], a[2] + 0.055),
                        (v[0], v[1], v[2] + 0.055),
                        (u[0], u[1], u[2] + 0.055),
                        (b[0], b[1], b[2] + 0.055),
                        flash,
                    )
            block(L / 2, 6.5, h + 4.1, L * 0.85, 0.17, 0.14, flash)
            for j in range(int(L / 5)):
                u = U(2, L - 2)
                block(u, 3.3, h + 3.6, 1.09, 1.54, 0.35, occl)
                block(u, 3.4, h + 3.81, 0.95, 1.27, 0.085, glass)
            for j in range(int(L / 14) + 1):
                u = (j + 0.41) * L / (int(L / 14) + 1)
                block(u, 4, h + 3.35, 0.72, 3.65, 3, C([brick, stone, stone]))
                block(u, 4, h + 4.86, 0.85, 3.84, 0.14, trim)
                for r in range(7):
                    block(u, 2.46 + r * 0.52, h + 5.2, 0.29, 0.29, U(0.69, 1.1), C((iron, brick, brick)))

    def wing(x, y, wd, depth, z):
        wall = C(walls)
        box(x, y, z / 2, wd, depth, z, wall)
        box(x, y, z, wd + 0.6, depth + 0.6, 0.36, occl)
        for i in range(int(wd)):
            box(x - wd / 2 + i + 0.5, y, z + 0.3, 1, depth + 0.35, 0.19, C(slates))
        box(x, y, z + 0.4, 0.29, depth, 0.12, flash)
        for sign in (-1, 1):
            for f in range(1, int(z / 3.1)):
                for i in range(int(wd / 2.5)):
                    box(x - wd / 2 + 1.7 + i * 2.5, y + sign * depth / 2, f * 3.1, 1.04, 0.12, 1.87, glass)
        for j in range(int(wd / 5)):
            xx = x + U(-wd / 2 + 1, wd / 2 - 1)
            box(xx, y, z + 0.59, 1.42, 1.88, 0.32, wood)
            box(xx, y, z + 0.82, 1.18, 1.65, 0.14, glass)
            box(xx, y - depth / 2 + 0.4, z + 0.88, 0.68, 1.26, 1.49, C([brick, wall]))

    wing(0, 11.8, 33, 9, U(14, 20))
    wing(-13, 1, 9, 24, U(13, 19))
    wing(2, -14, 29, 5, U(12, 18))
    if k != 1:
        wing(12, -2, 8, 24, U(11, 17))
    if k == 1:
        wing(-2, -5, 17, 7, 14)
    for j in range(16):
        x, y = C([-1, 1]) * U(12, 15), U(-15, 14)
        z = U(18, 24)
        box(x, y, z / 2, 1.6, 1.46, z, C(walls))
        box(x, y, z, 1.55, 1.26, 0.21, iron)
    for j in range(18):
        x, y = U(-10, 9), U(-12, 7)
        box(x, y, 0.26, U(1, 5), U(1, 4), 0.14, C([wood, road, iron, sidewalk]))
    if k == 0:
        wing(3, 0, 24, 4, 6)
    return mesh(f"Courtyard {k}")


def street():
    box(0, 0, -0.18, 76, 80, 0.35, road)
    for i in range(4):
        a = i * pi / 2

        def roadbox(x, y, z, w, l, h, mat):
            box(x * cos(a) - y * sin(a), x * sin(a) + y * cos(a), z, w, l, h, mat, a)

        for j in range(-6, 7):
            roadbox(j, 10, 0.025, 0.53, 3.8, 0.04, stripe)
        for j in range(5):
            y = 15 + 5.6 * j
            roadbox(0.05, y, 0.02, 0.13, 2, 0.026, stripe)
            for k in (-1, 1):
                if rnd.random() > 0.81:
                    continue
                x = k * 6
                m = C(cars)
                roadbox(x, y, 0.53, 1.82, 4.2, 0.9, m)
                roadbox(x, y, 1.06, 1.68, 2.96, 0.52, glass)
                roadbox(x, y, 1.38, 1.56, 1.86, 0.16, m)
                roadbox(x, y + 2, 0.8, 1.46, 0.22, 0.1, flash)
    return mesh("Junction")


blocks = [house(k) for k in range(3)]
roads = [street() for _ in range(3)]


def place(name, data, x, y, angle=0):
    o = obj(name, data, (x, y, 0))
    o.rotation_euler[2] = angle
    o.parent = fold


for i in range(-3, 5):
    for j in range(-3, 6):
        place("Crossing", C(roads), 76 * i, 80 * j)
        place("Block", C(blocks), 76 * i + 38, 80 * j + 40, C((0, pi)))
        sc.objects[-1].scale = (U(1.00, 1.035), U(1.00, 1.027), U(0.88, 1.19))
for i in range(48):
    a = i * pi / 24
    box(3.6 * cos(a), 3.6 * sin(a), 0.23, 0.54, 0.31, 0.49, trim, a + pi / 2)
box(0, 0, 0.62, 2.1, 2.1, 1.24, iron)
box(0, 0, 2, 1.1, 1.1, 2.6, trim)
place("Fountain", mesh("Fountain"), 0, 0)
# Translation tracks the fountain in a 480 by 200 gate. Tilt and heading follow the roof line.
controls = np.array(
    [
        [0, 211, 153, 1.43, 36, 4, 4],
        [48, 203, 157, 1.53, 32, 6, 2.3],
        [84, 191, 158, 1.66, 27, 9, 1.42],
        [108, 178, 156, 1.76, 22, 12, 1.11],
        [132, 157, 148, 1.83, 17, 17, 0.84],
        [156, 124, 129, 1.91, 13, 23, 0.77],
        [180, 98, 101, 1.99, 8, 30, 0.74],
        [192, 82, 83, 2.04, 5, 36, 0.74],
        [204, 70, 76, 2.08, 2, 41, 0.74],
        [216, 61, 70, 2.21, 0, 46, 0.74],
        [240, 57, 53, 2.36, -3, 55, 0.73],
        [264, 69, 37, 2.55, -5, 63, 0.73],
        [281, 86, 26, 2.70, -6, 69, 0.74],
    ]
)


def sample(t):
    weights = np.exp(-0.5 * ((np.arange(-10, 11)) / 5) ** 2)
    return [
        np.average(np.interp(t + np.arange(-10, 11), controls[:, 0], c), weights=weights)
        for c in controls.T[1:]
    ]


poses = []
for i in range(282):
    x, y, scale, tilt, yaw, power = map(float, sample(i))
    fold.location = ((x - 240) / scale, (100 - y) / scale, -400 / scale)
    fold.rotation_euler = (-radians(tilt), 0, -radians(yaw))
    fold.keyframe_insert("location", frame=i)
    fold.keyframe_insert("rotation_euler", frame=i)
    sun.data.energy = power
    sun.data.keyframe_insert("energy", frame=i)
    poses.append([x, y, scale, tilt, yaw, power])
(d / "poses.json").write_text(json.dumps(poses))
sc.frame_set(0)
sc.render.filepath = "//city-####"
bpy.ops.wm.save_as_mainfile(filepath=str(d / "Paris.blend"), compress=True)
if len(sys.argv) > 4:
    for n in map(int, sys.argv[4:]):
        sc.frame_set(n)
        sc.render.filepath = str(d / f"city-{n:04d}.png")
        bpy.ops.render.render(write_still=True)
else:
    sc.render.filepath = str(d / "city-####")
    bpy.ops.render.render(animation=True)
