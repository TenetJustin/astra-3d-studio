"""Small-object Cycles studio. Place area lights relative to an existing camera,
shade object-linked slots in physical units and preserve the original mesh.
"""
import argparse
import math
from pathlib import Path
import sys

import bpy
from mathutils import Vector


def surface(kind, color, metres=1.0):
    """Create an independent Principled graph. Coordinates are local Blender units."""
    if kind not in {"glaze", "metal", "stone"}:
        raise ValueError("Expected glaze, metal or stone")
    if not math.isfinite(metres) or metres <= 0 or len(color) != 3 or not all(0 <= c <= 1 for c in color):
        raise ValueError("Supply metres per local unit and linear RGB in [0,1]")
    mat = bpy.data.materials.new("Studio · " + kind)
    mat.diffuse_color = (*color, 1)
    mat.use_nodes = True
    tree = mat.node_tree
    nodes = tree.nodes
    link = tree.links.new
    shader = next(n for n in nodes if n.type == "BSDF_PRINCIPLED")
    shader.location = (420, 280)
    next(n for n in nodes if n.type == "OUTPUT_MATERIAL").location = (810, 280)
    inputs = shader.inputs

    def node(type_name, label, x, y):
        n = nodes.new("ShaderNode" + type_name)
        n.label, n.location = label, (x, y)
        return n

    coord = node("TexCoord", "Local frame", -1580, 280).outputs["Object"]

    def noise(name, y, mm, detail, direction=None):
        n = node("TexNoise", name, -1060, y)
        n.inputs["Scale"].default_value = metres*1000/mm
        n.inputs["Detail"].default_value = detail
        n.inputs["Roughness"].default_value = .59
        vector = coord
        if direction:
            stretch = node("VectorMath", "Flow direction", -1320, y)
            stretch.operation = "MULTIPLY"
            link(coord, stretch.inputs[0])
            stretch.inputs[1].default_value = direction
            vector = stretch.outputs[0]
        link(vector, n.inputs["Vector"])
        return n.outputs["Fac"]

    def ramp(name, x, y, factor, stops):
        n = node("ValToRGB", name, x, y)
        link(factor, n.inputs[0])
        r = n.color_ramp
        r.elements.remove(r.elements[1])
        for i, (at, value) in enumerate(stops):
            e = r.elements.new(at) if i else r.elements[0]
            e.position = at
            e.color = (*value, 1)
        return n.outputs["Color"]

    def scaled(*gains):
        return tuple(min(1, c * g) for c, g in zip(color, gains * 3 if len(gains) == 1 else gains))

    if kind == "glaze":
        flow = noise("Pigment flow · 12 mm", 680, 12, 4, (1, 1, .34))
        pigment = ramp("Pigment depth", -760, 700, flow, [
            (.23, scaled(.09, .11, .19)), (.43, scaled(.26, .41, .5)),
            (.57, scaled(.46, .83, .92)), (.78, scaled(1.4, 2.1, 1.5))])
        pores = noise("Mineral flecks · 1.6 mm", 230, 1.6, 1.5)
        flecks = ramp("Mineral blooms", -720, 300, pores, [
            (.32, (.03,)*3), (.66, (0,)*3), (.75, (.48,)*3), (.86, (.9,)*3)])
        mix = node("MixRGB", "Fired inclusions", -270, 580)
        link(flecks, mix.inputs[0])
        link(pigment, mix.inputs[1])
        mix.inputs[2].default_value = (*scaled(6, 4.5, 2), 1)
        link(mix.outputs[0], inputs["Base Color"])
        inputs["Coat Weight"].default_value = .94
        inputs["Coat IOR"].default_value = 1.49
        inputs["Roughness"].default_value = .38
        inputs["Specular IOR Level"].default_value = .14
        finish = inputs["Coat Roughness"]
        relief = noise("Thrown body · 4.5 mm", -180, 4.5, 2, (.08, .08, 1))
        mix_detail = node("MixRGB", "Surface before firing", -240, -270)
        mix_detail.inputs[0].default_value = .15
        link(relief, mix_detail.inputs[1])
        link(pores, mix_detail.inputs[2])
        relief = mix_detail.outputs[0]
        low, high, depth = .055, .145, .00036
    else:
        gold = kind == "metal"
        inputs["Metallic"].default_value = float(gold)
        flow = noise("Tonal variation", 650, 7 if gold else 32, 4)
        pigment = ramp("Pigment", -720, 620, flow, [(.26, scaled(.65)), (.74, scaled(1.22))])
        relief = noise("Grain", 200, .9 if gold else 1.6, 2, (.12, .12, 1) if gold else None)
        pores = relief
        if not gold:
            pitting = ramp("Porosity", -720, 260, pores, [
                (.19, (.86,)*3), (.34, (.1,)*3), (.71, (0,)*3)])
            mix = node("MixRGB", "Stone matrix", -270, 640)
            link(pitting, mix.inputs[0])
            link(pigment, mix.inputs[1])
            mix.inputs[2].default_value = (*scaled(.2), 1)
            pigment = mix.outputs[0]
        link(pigment, inputs["Base Color"])
        finish = inputs["Roughness"]
        low, high, depth = (.14, .33, .000016) if gold else (.54, .8, .00032)
    rough = ramp("Roughness variation", -700, -90, pores, [(.22, (low,)*3), (.78, (high,)*3)])
    link(rough, finish)
    bump = node("Bump", "Surface relief", 40, -240)
    bump.inputs["Distance"].default_value = depth/metres
    bump.inputs["Strength"].default_value = .48
    link(relief, bump.inputs["Height"])
    link(bump.outputs["Normal"], inputs["Normal"])
    if kind == "glaze":
        link(bump.outputs["Normal"], inputs["Coat Normal"])
    return mat


def set_surface(obj, slot, kind, color, metres=1.0):
    """Replace a material on one instance only. Retain all other data links."""
    if obj.type != "MESH" or not 0 <= slot < len(obj.material_slots) or obj.library:
        raise ValueError("Select a writable mesh slot")
    sizes = tuple(abs(s) for s in obj.matrix_world.to_scale())
    if not min(sizes) > 0 or max(sizes)/min(sizes) > 1.001:
        raise ValueError("Apply non-uniform scale on an editing copy before using metric texture sizes")
    mat = surface(kind, color, metres * sizes[0])
    material_slot = obj.material_slots[slot]
    material_slot.link = "OBJECT"
    material_slot.material = mat
    return mat


def studio(scene, obj):
    """Install an isolated tabletop set with an upright subject. One camera, no reframing."""
    if scene.camera is None or obj.type != "MESH" or scene.library:
        raise ValueError("A local scene with a camera and mesh is required")
    if scene.get("astra_studio"):
        raise ValueError("Studio already installed")
    ref = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
    corners = [ref.matrix_world @ Vector(c) for c in ref.bound_box]
    limits = list(zip(*corners))
    span = max(max(axis) - min(axis) for axis in limits)
    if not math.isfinite(span) or span <= 0:
        raise ValueError("Empty subject")
    center = Vector([(max(axis) + min(axis))/2 for axis in limits])
    up = Vector((0, 0, 1))
    back = center - scene.camera.matrix_world.translation
    back.z = 0
    if back.length < 1e-8:
        raise ValueError("Studio requires an oblique or horizontal viewpoint")
    back.normalize()
    right = back.cross(up)
    base = Vector((center.x, center.y, min((ref.matrix_world @ v.co).z
                                          for v in ref.data.vertices)))
    for light in scene.objects:
        if light.type == "LIGHT":
            light.hide_render = True
    group = bpy.data.collections.new("Studio")
    scene.collection.children.link(group)

    def add(block, location):
        item = bpy.data.objects.new(block.name, block)
        group.objects.link(item)
        item.location = location
        return item

    def light(label, x, y, z, width, height, strength, tone):
        bulb = bpy.data.lights.new(label, "AREA")
        bulb.shape = "RECTANGLE"
        bulb.size, bulb.size_y = width * span, height * span
        bulb.energy = strength * span**2
        bulb.color = tone
        item = add(bulb, center + span*(right*x + back*y + up*z))
        item.rotation_euler = (center-item.location).to_track_quat("-Z", "Y").to_euler()

    scene.world = bpy.data.worlds.new("Low ambient")
    scene.world.color = (.035, .04, .06)
    light("Window", -1.68, -.94, 1.1, .59, 1.84, 91, (1, .9, .82))
    light("Return", -1.22, -1.42, 1.06, .22, 1.77, 16, (1, .91, .83))
    light("Rim", 1.69, 1.33, 1.12, .21, 2.18, 105, (.73, .84, 1))
    light("Bounce", 1.58, -1.67, -.42, .21, 1.83, 4, (.75, .82, 1))

    # Smooth sweep behind the subject. Mesh vertices use physical Blender units.
    curve = [(-6, 0), (2.1, 0)]
    for j in range(1, 33):
        t = math.pi*j/64
        curve.append((2.1 + .86*math.sin(t), .86*(1-math.cos(t))))
    curve.append((2.96, 10))
    mesh = bpy.data.meshes.new("Sweep")
    mesh.from_pydata([span*(x*right + y*back + z*up) for y, z in curve for x in (-40, 40)], [],
                     [(i, i+1, i+3, i+2) for i in range(0, 2*len(curve)-2, 2)])
    for poly in mesh.polygons:
        poly.use_smooth = True
    mesh.materials.append(surface("stone", (.013, .012, .013), scene.unit_settings.scale_length))
    add(mesh, base)
    scene["astra_studio"] = obj.name
    return group


def verify_backdrop(scene, camera):
    """Catch a visible outer edge of a tabletop sweep, including alternate angles."""
    if not scene.get("astra_studio") or camera.data.type!="PERSP":
        return
    dg=bpy.context.evaluated_depsgraph_get()
    c=camera.evaluated_get(dg)
    for corner in c.data.view_frame(scene=scene):
        direction=c.matrix_world.normalized().to_3x3() @ corner
        hit,_,_,_,obj,_=scene.ray_cast(dg,c.matrix_world.translation,direction,
                                      distance=c.data.clip_end*direction.length/abs(corner.z))
        if not hit or obj.hide_render or not obj.visible_camera:
            raise ValueError(f"Uncovered studio corner in {camera.name}: {corner.x}, {corner.y}")


def dress(scene, obj):
    """Cobalt, warm clay and gilt assignment for Astra's three-slot demo."""
    if len(obj.material_slots) != 3:
        raise ValueError("Demo needs separate body, clay and gilt slots")
    studio(scene, obj)
    apply_demo_materials(scene, obj)


def apply_demo_materials(scene, obj):
    scale = scene.unit_settings.scale_length
    set_surface(obj, 0, "glaze", (.032, .072, .29), scale)
    set_surface(obj, 1, "stone", (.5, .3, .152), scale)
    set_surface(obj, 2, "metal", (.9, .51, .16), scale)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--object", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--studio", action="store_true")
    parser.add_argument("--kind", choices=["glaze", "metal", "stone"])
    parser.add_argument("--slot", type=int, default=0)
    parser.add_argument("--color", type=float, nargs=3)
    args = parser.parse_args(sys.argv[sys.argv.index("--")+1:])
    if not bpy.app.background or not bpy.data.filepath or not (args.studio or args.kind):
        parser.error("Use a dedicated Blender background process with --studio or --kind")
    if bool(args.kind) != bool(args.color):
        parser.error("Pair --kind with --color")
    if args.out.is_symlink() or args.out.exists() or args.out.suffix != ".blend":
        parser.error("Use a new .blend path")
    scene = bpy.context.scene
    obj = scene.objects[args.object]
    if args.kind:
        set_surface(obj, args.slot, args.kind, args.color, scene.unit_settings.scale_length)
    if args.studio:
        studio(scene, obj)
    if "FINISHED" not in bpy.ops.wm.save_as_mainfile(filepath=str(args.out.resolve()), copy=True):
        raise RuntimeError("Studio save failed")


if __name__ == "__main__":
    main()
