"""Render a reproducible studio contact set in an unsaved Blender session."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import sys
import time

import bpy
from mathutils import Vector

SCHEMA = "astra-views/1"
VIEWS = {"front": (0, -1, 0), "side": (1, 0, 0), "back": (0, 1, 0),
         "3quarter": (1, -1, 0.6), "top": (0, 0, 1)}
MODES = ("material", "clay", "wire")


def options(scene):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--match", type=Path, help="Reuse all settings and framing from manifest.json")
    p.add_argument("--views", choices=VIEWS, nargs="+")
    p.add_argument("--modes", choices=MODES, nargs="+")
    p.add_argument("--focus", help="Use the bounds of one named object without hiding its surroundings")
    for key in ("size", "samples", "frame", "orbit"):
        p.add_argument("--" + key, type=int)
    args = p.parse_args(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])
    if not bpy.app.background or not bpy.data.filepath:
        p.error("Open a .blend in a dedicated Blender background process")
    cfg = dict(views=list(VIEWS), modes=list(MODES), frame=scene.frame_current,
               focus=None, size=512, samples=8, orbit=0)
    changes = {k: getattr(args, k) for k in cfg if getattr(args, k) is not None}
    camera = None
    if args.match:
        if changes:
            p.error("--match takes all settings from the manifest. Only supply --out.")
        base = json.loads(args.match.read_text(encoding="utf8"))
        if base.get("schema") != SCHEMA or base.get("settings", {}).keys() != cfg.keys():
            p.error("Incompatible baseline manifest")
        cfg, camera = base["settings"], base["camera"]
        values = [*camera["center"], camera["scale"]]
        if (len(values) != 4 or any(type(v) not in (float, int) or not math.isfinite(v)
                                    for v in values) or camera["scale"] <= 0):
            p.error("Invalid baseline camera")
    else:
        cfg.update(changes)
    for k, names in (("views", VIEWS), ("modes", MODES)):
        items = cfg[k]
        if not isinstance(items, list) or not items or not set(items) <= set(names) or len(set(items)) != len(items):
            p.error(f"Invalid or duplicate {k}")
    if any(type(cfg[k]) is not int for k in ("frame", "size", "orbit", "samples")):
        p.error("Expected integer frame, size, orbit and samples")
    if cfg["size"] % 2 or not 16 <= cfg["size"] <= 8192 or not 1 <= cfg["samples"] <= 4096:
        p.error("Expected even size 16..8192, samples 1..4096")
    if cfg["orbit"] != 0 and not 2 <= cfg["orbit"] <= 3600:
        p.error("Orbit is 0 (disabled) or 2..3600 frames")
    return args.out.resolve(), cfg, camera


def bounds(focus):
    """Include evaluated instances in an axis-aligned world-space bounding box."""
    lo = [math.inf] * 3
    hi = [-math.inf] * 3
    for inst in bpy.context.evaluated_depsgraph_get().object_instances:
        obj = inst.object
        if not inst.show_self or obj.hide_render or obj.type not in {"MESH", "CURVE", "FONT", "SURFACE", "META"}:
            continue
        if focus is not None and obj.name != focus:
            continue
        for corner in obj.bound_box:
            point = inst.matrix_world @ Vector(corner)
            for i, val in enumerate(point):
                lo[i] = min(lo[i], val)
                hi[i] = max(hi[i], val)
    size = math.dist(lo, hi)
    if not math.isfinite(size) or size <= 0:
        raise ValueError(f"Missing or empty geometry for framing: {focus!r}")
    return dict(center=[(a + b) / 2 for a, b in zip(lo, hi)], scale=size * 1.08)


def setup(scene, layer, cfg, camera):
    # No save, source camera reuse, compositor outputs, timeline strips, or auxiliary views.
    render = scene.render
    render.engine = "CYCLES"
    render.use_compositing = render.use_sequencer = render.use_motion_blur = False
    render.use_border = render.use_multiview = render.use_stamp = render.use_freestyle = False
    render.film_transparent = render.use_simplify = False
    render.dither_intensity = 0
    render.resolution_x = render.resolution_y = cfg["size"]
    render.resolution_percentage = 100
    render.pixel_aspect_x = render.pixel_aspect_y = 1
    render.image_settings.file_format = "PNG"
    render.image_settings.color_mode = "RGB"
    render.image_settings.color_depth = "8"
    render.image_settings.color_management = "FOLLOW_SCENE"
    scene.display_settings.display_device = "sRGB"
    view = scene.view_settings
    view.view_transform, view.look, view.gamma, view.exposure = "AgX", "None", 1, 0
    view.use_curve_mapping = False
    if hasattr(view, "use_white_balance"):
        view.use_white_balance = False
    c = scene.cycles
    c.device, c.samples, c.seed = "CPU", cfg["samples"], 0
    c.use_denoising = c.use_adaptive_sampling = c.use_animated_seed = False
    c.time_limit = 0
    layer.use = layer.use_pass_combined = True
    layer.samples = 0
    layer.world_override = None
    for o in scene.objects:
        if o.type == "LIGHT":
            o.hide_render = True
    scene.world = bpy.data.worlds.new("Review World")
    scene.world.color = (0.05, 0.066, 0.095)
    for name, power, direction in (("Key", 3.2, (-3, -4, 5)), ("Rim", 2.0, (3, 2, 3)),
                                   ("Fill", 0.75, (4, -3, -2))):
        sun = bpy.data.lights.new(name, "SUN")
        sun.energy = power
        sun.angle = math.radians(12)
        light = bpy.data.objects.new(name, sun)
        scene.collection.objects.link(light)
        light.rotation_euler = (-Vector(direction)).to_track_quat("-Z", "Y").to_euler()
    data = bpy.data.cameras.new("Review Camera")
    data.type = "ORTHO"
    data.ortho_scale = camera["scale"]
    data.clip_start = max(1e-6, camera["scale"] * 0.001)
    data.clip_end = camera["scale"] * 10
    obj = bpy.data.objects.new("Review Camera", data)
    scene.collection.objects.link(obj)
    scene.camera = obj
    return obj


def override(mode):
    if mode == "material":
        return None
    mat = bpy.data.materials.new("Review " + mode)
    mat.use_nodes = True
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    bsdf = next(n for n in nodes if n.type == "BSDF_PRINCIPLED")
    bsdf.inputs["Base Color"].default_value = (0.64, 0.64, 0.64, 1)
    bsdf.inputs["Roughness"].default_value = 0.8
    if mode == "wire":
        wire = nodes.new("ShaderNodeWireframe")
        wire.use_pixel_size = True
        wire.inputs["Size"].default_value = 0.7
        mix = nodes.new("ShaderNodeMixRGB")
        mix.inputs[1].default_value = (0.83, 0.87, 0.95, 1)
        mix.inputs[2].default_value = (0.005, 0.012, 0.025, 1)
        links.new(wire.outputs[0], mix.inputs[0])
        links.new(mix.outputs[0], bsdf.inputs["Base Color"])
    return mat


def main():
    scene, layer = bpy.context.scene, bpy.context.view_layer
    out, cfg, baseline = options(scene)
    scene.frame_set(cfg["frame"])
    extent = bounds(cfg["focus"])
    camera = baseline or extent
    out.mkdir(parents=True, exist_ok=False)
    cam = setup(scene, layer, cfg, camera)
    records = {}
    wire_cages = {}
    center = Vector(camera["center"])

    def render(name, direction):
        delta = Vector(direction).normalized()
        cam.location = center + 2 * camera["scale"] * delta
        cam.rotation_euler = (0, 0, 0) if direction == VIEWS["top"] else (-delta).to_track_quat("-Z", "Y").to_euler()
        path = out / name
        scene.render.filepath = str(path)
        start = time.perf_counter()
        status = bpy.ops.render.render(write_still=True, layer=layer.name)
        if "FINISHED" not in status or not path.is_file():
            raise RuntimeError(f"Could not render {name}")
        records[name] = dict(seconds=round(time.perf_counter() - start, 4),
                             sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                             matrix=[list(row) for row in cam.matrix_world])

    for mode in cfg["modes"]:
        layer.material_override = override(mode)
        # Suppress only a terminal subdivision step. Downstream modifiers may rely on its topology.
        disabled = []
        try:
            if mode == "wire":
                for obj in layer.objects:
                    active = [m for m in obj.modifiers if m.show_render]
                    if obj.library or not active or active[-1].type != "SUBSURF":
                        continue
                    subd = active[-1]
                    wire_cages[obj.name] = subd.name
                    subd.show_render = False
                    disabled.append(subd)
            for view in cfg["views"]:
                render(f"{mode}-{view}.png", VIEWS[view])
        finally:
            for subd in disabled:
                subd.show_render = True
    if cfg["orbit"]:
        (out / "orbit").mkdir()
        layer.material_override = None
        for i in range(cfg["orbit"]):
            angle = math.tau * i / cfg["orbit"]
            render(f"orbit/frame-{i + 1:06d}.png", (math.sin(angle), -math.cos(angle), 0.35))
    manifest = dict(schema=SCHEMA, blender=bpy.app.version_string, source=Path(bpy.data.filepath).name,
                    scene=scene.name, layer=layer.name, settings=cfg, camera=camera,
                    current_bounds=extent, wire_disabled_subdivision=wire_cages, files=records)
    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2,
                                                   allow_nan=False), encoding="utf8")


if __name__ == "__main__":
    main()
