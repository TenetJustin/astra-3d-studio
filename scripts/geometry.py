"""Build a closed, UV-mapped surface of revolution from a millimetre profile."""
import argparse
import json
import math
import sys
from pathlib import Path

import bpy
from mathutils import Vector


def number(value, lo, hi):
    return type(value) in (int, float) and lo <= value <= hi


def check_profile(profile):
    if not isinstance(profile, list) or not 2 <= len(profile) <= 256:
        raise ValueError("Expected 2 to 256 profile points")
    for p in profile:
        if not (isinstance(p, list) and len(p) == 2 and
                number(p[0], 0.001, 1e6) and number(p[1], -1e6, 1e6)):
            raise ValueError("Expected [positive radius, height] in mm")
    if profile[0][1] >= profile[-1][1]:
        raise ValueError("Finish above the start for outward-facing caps")

    # Include the two end caps and the axis in the cross-section test.
    pts = [(0, profile[0][1]), *profile, (0, profile[-1][1])]
    segments = list(zip(pts, pts[1:] + pts[:1]))

    def side(a, b, c):
        return (b[0]-a[0])*(c[1]-a[1]) - (b[1]-a[1])*(c[0]-a[0])

    for i, (a, b) in enumerate(segments):
        if math.dist(a, b) < 1e-6:
            raise ValueError(f"Coincident profile points at segment {i}")
        p = pts[i-1]
        if side(p, a, b) == 0 and sum((p[k]-a[k])*(b[k]-a[k]) for k in (0, 1)) > 0:
            raise ValueError(f"Backtracking profile at {i}")
        for j in range(i+2, len(segments)):
            if i == 0 and j == len(segments)-1:
                continue
            c, d = segments[j]
            if any(max(a[k], b[k]) < min(c[k], d[k]) or
                   max(c[k], d[k]) < min(a[k], b[k]) for k in (0, 1)):
                continue
            if side(a,b,c)*side(a,b,d) <= 0 and side(c,d,a)*side(c,d,b) <= 0:
                raise ValueError(f"Profile self-intersection at segments {i}, {j}")


def validate(config):
    if not isinstance(config, dict) or set(config) != {
            "name", "id", "segments", "subdivision", "profile_mm", "materials", "bands"}:
        raise ValueError("Use the fields in assets/geometry.json")
    for field in ("name", "id"):
        if not isinstance(config[field], str) or not config[field].strip() or len(config[field].encode()) > 63:
            raise ValueError(f"Invalid {field}")
    for field, low, high in (("segments", 8, 512), ("subdivision", 0, 3)):
        if type(config[field]) is not int or not low <= config[field] <= high:
            raise ValueError(f"Expected {field} in [{low}, {high}]")
    check_profile(config["profile_mm"])
    mats = config["materials"]
    if not isinstance(mats, list) or not mats:
        raise ValueError("Supply one or more materials")
    for mat in mats:
        if (not isinstance(mat, dict) or set(mat) != {"name", "color", "roughness", "metallic"}
                or not isinstance(mat["name"], str) or not mat["name"].strip()
                or not isinstance(mat["color"], list) or len(mat["color"]) != 3
                or not all(number(v, 0, 1) for v in [*mat["color"], mat["roughness"], mat["metallic"]])):
            raise ValueError("Invalid material, use linear RGB and roughness/metallic in [0, 1]")
    if not isinstance(config["bands"], list):
        raise ValueError("Expected a list of profile bands")
    slots = [0] * (len(config["profile_mm"])-1)
    for band in config["bands"]:
        if not (isinstance(band, list) and len(band) == 3 and all(type(x) is int for x in band)):
            raise ValueError("Expected band [start ring, end ring, slot]")
        start, end, slot = band
        if not (0 <= start < end <= len(slots) and 0 <= slot < len(mats)):
            raise ValueError("Band outside profile or material range")
        slots[start:end] = [slot] * (end-start)
    return slots


def material(settings):
    mat = bpy.data.materials.new(settings["name"])
    mat.use_nodes = True
    bsdf = next(node for node in mat.node_tree.nodes if node.type == 'BSDF_PRINCIPLED')
    mat.diffuse_color = (*settings["color"], 1)
    bsdf.inputs["Base Color"].default_value = mat.diffuse_color
    bsdf.inputs["Roughness"].default_value = settings["roughness"]
    bsdf.inputs["Metallic"].default_value = settings["metallic"]
    return mat


def build(config):
    """Add the asset to the current collection. Does not replace existing objects."""
    slots = validate(config)
    if any(o.get("astra_id") == config["id"] for o in bpy.context.scene.objects):
        raise ValueError("Duplicate astra_id")
    n = config["segments"]
    profile = config["profile_mm"]
    angles = [2*math.pi*i/n + math.pi/2 for i in range(n)]
    circle = [(math.cos(a), math.sin(a)) for a in angles]
    vertices = [(x*r/1000, y*r/1000, z/1000) for r,z in profile for x,y in circle]
    # Scale each strip by its circumference to limit stretch at narrow necks.
    height = [0.0]
    for a, b in zip(profile, profile[1:]):
        height.append(height[-1] + math.dist(a, b)/(math.pi*(a[0]+b[0])))
    # Include any planar support strip with its cap. Keeping the UV seam off
    # the large end ngon avoids pinching around the foot after subdivision.
    lo = 1 if profile[0][1] == profile[1][1] else 0
    hi = len(profile) - (2 if profile[-1][1] == profile[-2][1] else 1)
    width = min(0.72, 0.98/(height[hi]-height[lo]))

    # Reuse the seam vertices. UVs split only the loops along the back.
    faces = []
    for i in range(len(profile)-1):
        for j in range(n):
            a, b = i*n+j, i*n+(j+1)%n
            faces.append((a, b, b+n, a+n))
    faces.extend([tuple(reversed(range(n))), tuple(range(len(vertices)-n, len(vertices)))])
    mesh = bpy.data.meshes.new(config["name"])
    mesh.from_pydata(vertices, [], faces)
    mesh.update()
    if mesh.validate():
        raise ValueError("Mesh construction required a repair")
    for settings in config["materials"]:
        mesh.materials.append(material(settings))
    uv = mesh.uv_layers.new(name="UVMap")
    for face in mesh.polygons:
        i, j = divmod(face.index, n)
        face.use_smooth = True
        if face.index < len(faces)-2:
            face.material_index = slots[i]
        else:
            face.material_index = slots[0 if face.index == len(faces)-2 else -1]
        if lo <= i < hi:
            for loop, dx, dz in zip(face.loop_indices, (0,1,1,0), (0,0,1,1)):
                uv.data[loop].uv = (0.01+width*(j+dx)/n, 0.01+width*(height[i+dz]-height[lo]))
        else:
            bottom = i < lo or face.index == len(faces)-2
            scale = 100 / profile[lo if bottom else hi][0]
            for loop in face.loop_indices:
                x, y, _ = vertices[mesh.loops[loop].vertex_index]
                uv.data[loop].uv = (0.86+scale*x, (0.25-scale*y if bottom else 0.75+scale*y))
    for edge in mesh.edges:
        a, b = sorted(edge.vertices)
        edge.use_seam = ((a%n == b%n == 0 and lo <= a//n < hi) or
                         (a//n == b//n and a//n in (lo, hi)))
    obj = bpy.data.objects.new(config["name"], mesh)
    bpy.context.collection.objects.link(obj)
    obj["astra_id"] = config["id"]
    obj["astra_profile"] = json.dumps(config, ensure_ascii=False)
    smooth = obj.modifiers.new("Subdivision", 'SUBSURF')
    smooth.levels = smooth.render_levels = config["subdivision"]
    smooth.uv_smooth = 'PRESERVE_CORNERS'
    return obj


def studio(scene, profile):
    heights = [z/1000 for _, z in profile]
    span = max(max(heights)-min(heights), max(r for r, _ in profile)/500)
    center = Vector((0, 0, (max(heights)+min(heights))/2))

    def place(data, offset):
        obj = bpy.data.objects.new(data.name, data)
        scene.collection.objects.link(obj)
        obj.location = center + span * Vector(offset)
        obj.rotation_euler = (center-obj.location).to_track_quat('-Z','Y').to_euler()
        return obj

    camera = bpy.data.cameras.new("Camera")
    camera.clip_start, camera.clip_end = max(0.00001, span*0.01), span*100
    scene.camera = place(camera, (0.9, -2.25, 0.85))
    for name, offset, energy in [("Softbox", (-1.6,-1.25,2), 215), ("Rim", (1.3,0.8,1.1), 120)]:
        light = bpy.data.lights.new(name, 'AREA')
        light.energy, light.size = span**2*energy, span*1.3
        place(light, offset)
    scene.world = bpy.data.worlds.new("Studio")
    scene.world.color = (0.35, 0.35, 0.35)
    scene.render.engine = 'CYCLES'
    scene.render.resolution_x = scene.render.resolution_y = 768
    scene.cycles.samples = 32


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--config", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args(sys.argv[sys.argv.index("--")+1:])
    if not bpy.app.background or bpy.data.filepath:
        ap.error("Start with --factory-startup without a source file")
    out = args.out.resolve()
    if out.suffix != ".blend" or out.exists() or args.out.is_symlink():
        ap.error("Use a new .blend path")
    config = json.loads(args.config.read_text(encoding="utf-8-sig"))
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.unit_settings.system = 'METRIC'
    obj = build(config)
    studio(scene, config["profile_mm"])
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    out.parent.mkdir(parents=True, exist_ok=True)
    if 'FINISHED' not in bpy.ops.wm.save_as_mainfile(filepath=str(out)):
        raise RuntimeError("Could not save asset")


if __name__ == "__main__":
    main()
