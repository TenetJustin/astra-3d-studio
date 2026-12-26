"""Small, original, procedural camera and mechanism test. Use Blender --factory-startup."""
import argparse
import json
import math
from pathlib import Path
import sys

import bpy
import _cycles
from mathutils import Vector


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--out", required=True, type=Path)
parser.add_argument("--device", choices=["METAL", "CPU"], required=True)
parser.add_argument("--key", choices=["side", "front"], default="side")
parser.add_argument("--samples", type=int, default=12)
args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
if not bpy.app.background or bpy.data.filepath or "--factory-startup" not in sys.argv or args.samples < 1:
    parser.error("Use a fresh background factory session only, with positive samples")
out = args.out.resolve()
out.mkdir(parents=True)
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
r = scene.render
r.engine = "CYCLES"
r.resolution_x, r.resolution_y, r.resolution_percentage = 512, 288, 100
r.fps, scene.frame_end = 24, 48
r.use_motion_blur, r.motion_blur_shutter = True, 0.45
r.image_settings.file_format = "PNG"
r.image_settings.color_mode = "RGB"
r.image_settings.color_depth = "8"
scene.cycles.samples = args.samples
# A small portable fixture, including builds without a denoiser.
scene.cycles.use_denoising = bool(getattr(_cycles, "with_openimagedenoise", False))
if scene.cycles.use_denoising:
    scene.cycles.denoiser = "OPENIMAGEDENOISE"
    scene.cycles.denoising_use_gpu = False
scene.cycles.sample_clamp_indirect = 4
scene.cycles.seed = 7
scene.world = bpy.data.worlds.new("Evening")
scene.world.color = (0.075, 0.112, 0.17)
scene.view_settings.view_transform = "AgX"


def material(name, color, metal, roughness):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    surface = next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    for k, value in [("Base Color", (*color, 1)), ("Metallic", metal), ("Roughness", roughness)]:
        surface.inputs[k].default_value = value
    return m


def finish(name, paint, parent=None):
    o = bpy.context.object
    o.name, o.parent = name, parent
    o.data.materials.append(paint)
    return o


def cylinder(name, xyz, radius, height, paint, parent=None):
    bpy.ops.mesh.primitive_cylinder_add(vertices=96, radius=radius, depth=height, location=xyz)
    o = finish(name, paint, parent)
    mod = o.modifiers.new("Rolled edge", "BEVEL")
    mod.width, mod.segments = min(height * 0.22, radius * 0.2, 0.025), 3
    return o


def ring(name, center, radius, wire, paint, parent=None):
    bpy.ops.mesh.primitive_torus_add(major_radius=radius, minor_radius=wire, major_segments=128,
                                    minor_segments=16, location=center)
    o = finish(name, paint, parent)
    bpy.ops.object.shade_smooth()
    return o


def globe(name, center, radius, paint, parent=None):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=96, ring_count=48, radius=radius, location=center)
    o = finish(name, paint, parent)
    bpy.ops.object.shade_smooth()
    return o


def aim(o, target):
    o.rotation_euler = (Vector(target) - o.location).to_track_quat("-Z", "Y").to_euler()


def softbox(name, position, size, power, color):
    bpy.ops.object.light_add(type="AREA", location=position)
    light = bpy.context.object
    light.name = name
    light.data.shape = "DISK"
    light.data.size, light.data.energy, light.data.color = size, power, color
    aim(light, (0, 0, 0.35))


gold = material("Brass", (0.86, 0.49, 0.16), 0.92, 0.22)
ink = material("Midnight lacquer", (0.012, 0.05, 0.08), 0.36, 0.24)
slate = material("Desk", (0.012, 0.025, 0.043), 0.15, 0.51)
ivory = material("Porcelain", (0.91, 0.76, 0.55), 0.06, 0.28)
jade = material("Malachite", (0.012, 0.29, 0.29), 0.38, 0.22)

bpy.ops.mesh.primitive_plane_add(size=200)
finish("Table", slate)
cylinder("Foot", (0, 0, 0.06), 1.19, 0.12, ink)
cylinder("Rim", (0, 0, 0.125), 1.20, 0.04, gold)
cylinder("Dial", (0, 0, 0.16), 1.17, 0.05, ink)
for radius in (0.34, 0.83, 1.0, 1.135):
    ring("Inlay", (0, 0, 0.185), radius, 0.005, gold)
for n in range(60):
    a = math.tau*n/60
    bpy.ops.mesh.primitive_cube_add(size=1, location=(1.068*math.cos(a), 1.068*math.sin(a), 0.186))
    tick = finish("Index", gold)
    tick.scale = (0.09, 0.018, 0.004) if n % 5 == 0 else (0.04, 0.008, 0.004)
    tick.rotation_euler.z = a
cylinder("Hub", (0, 0, 0.235), 0.21, 0.1, gold)
cylinder("Axle", (0, 0, 0.49), 0.07, 0.49, gold)
globe("Sun", (0, 0, 0.86), 0.31, ivory)
ring("Meridian", (0, 0, 0.86), 0.35, 0.012, gold).rotation_euler = (1.23, 0.25, -0.35)
ring("Equator", (0, 0, 0.86), 0.31, 0.008, gold).rotation_euler.y = -0.27
bpy.ops.object.empty_add()
gear = bpy.context.object
gear.name = "Turntable"
arm = cylinder("Arm", (0.415, 0, 0.365), 0.031, 0.83, gold, gear)
arm.rotation_euler.y = math.pi / 2
cylinder("Pin", (0.83, 0, 0.53), 0.025, 0.38, gold, gear)
globe("Planet", (0.83, 0, 0.72), 0.18, jade, gear)
ring("Saturn", (0.83, 0, 0.72), 0.25, 0.017, gold, gear).rotation_euler.x = -0.42
for frame in range(0, scene.frame_end + 2):
    seconds = (frame - 1) / r.fps
    gear.rotation_euler.z = -0.40 + seconds * 0.72
    gear.keyframe_insert("rotation_euler", index=2, frame=frame)

softbox("Key", (-3, -1, 3.4) if args.key == "side" else (2, -4, 3.2), 2.6, 420, (1, .76, .48))
softbox("Rim", (1.1, 2.4, 2.8), 1.8, 370, (.52, .79, 1))
softbox("Bounce", (2, -3, 1.5), 3.5, 85, (.83, .9, 1))
bpy.ops.object.camera_add(location=(1.95, -4.65, 2.55))
scene.camera = bpy.context.object
scene.camera.data.lens = 48
aim(scene.camera, (0, 0, 0.435))
scene.frame_set(1)
bpy.ops.wm.save_as_mainfile(filepath=str(out / "shot.blend"))

plan = dict(id="Dial", blend="shot.blend", device=args.device, start=1, end=48, fps=24,
            windows=[dict(start=1, count=5, weight=.6), dict(start=29, count=5, weight=.4)],
            reserve=.25, extra_gib=.1, baked=False, dependencies=[], motion="motion.json")
motion = dict(checks=[dict(id="pin", target=dict(object="Planet"),
                           relative_to=dict(object="Pin", point=[0, 0, .19]),
                           start=1, end=48, max_distance=.0001)])
for filename, data in [("take.json", plan), ("motion.json", motion)]:
    (out / filename).write_text(json.dumps(data, indent=2), encoding="utf8")
