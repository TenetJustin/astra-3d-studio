"""Read-only mesh audit of the current scene, in local mesh units."""
import argparse
import json
import math
import sys
from pathlib import Path

import bmesh
import bpy
from mathutils.kdtree import KDTree


def inspect_topology(mesh, tolerance):
    bm = bmesh.new()
    try:
        bm.from_mesh(mesh)
        bm.normal_update()
        stats = {
            "loose_vertices": sum(not v.link_edges for v in bm.verts),
            "loose_edges": sum(e.is_wire for e in bm.edges),
            "boundary_edges": sum(e.is_boundary for e in bm.edges),
            "branch_edges": sum(len(e.link_faces) > 2 for e in bm.edges),
            "non_manifold_vertices": sum(not v.is_manifold for v in bm.verts),
            "inconsistent_winding": sum(e.is_manifold and not e.is_contiguous for e in bm.edges),
            "short_edges": sum(e.calc_length() <= tolerance for e in bm.edges),
            "degenerate_faces": sum(f.calc_area() <= tolerance**2 or not f.normal.length for f in bm.faces),
        }
        if not stats["boundary_edges"] and not stats["branch_edges"] and not stats["inconsistent_winding"]:
            stats["negative_volume"] = bm.calc_volume(signed=True) < 0
    finally:
        bm.free()
    tree = KDTree(len(mesh.vertices))
    for v in mesh.vertices:
        tree.insert(v.co, v.index)
    tree.balance()
    stats["near_vertices"] = sum(
        any(i != v.index and d <= tolerance for _, i, d in tree.find_n(v.co, 2))
        for v in mesh.vertices)
    return stats


def inspect_uv(mesh, uv):
    invalid = sum(not all(map(math.isfinite, loop.uv)) for loop in uv.data)
    collapsed = mirrored = outside = 0
    ratios, worst_face, peak = [], None, 0.0
    if not invalid:
        outside = sum(any(c < 0 or c > 1 for c in loop.uv) for loop in uv.data)
        mesh.calc_loop_triangles()
        for tri in mesh.loop_triangles:
            a, b, c = (uv.data[i].uv for i in tri.loops)
            s, t = b-a, c-a
            det = s.x*t.y - t.x*s.y
            if abs(det) <= 1e-14:
                collapsed += 1
                continue
            mirrored += det < -1e-14
            # Condition number of the UV to local surface Jacobian.
            # For singular values a>=b, ||J||² / area_scale = a/b + b/a.
            p, q, r = (mesh.vertices[i].co for i in tri.vertices)
            x, y = q-p, r-p
            area = x.cross(y).length
            if not area:
                continue
            du, dv = x*t.y - y*s.y, y*s.x - x*t.x
            trace = (du.length_squared + dv.length_squared) / (abs(det)*area)
            ratio = 0.5*(trace + math.sqrt(max(0, trace*trace-4)))
            if math.isfinite(ratio):
                ratios.append(max(1, ratio))
                if ratio > peak:
                    peak, worst_face = ratio, tri.polygon_index
            else:
                invalid += 1
    ratios.sort()
    return dict(name=uv.name, invalid_uv=invalid, collapsed_uv_triangles=collapsed,
                mirrored_uv_triangles=mirrored, outside_tile_loops=outside,
                stretch_p95=ratios[math.ceil(0.95*len(ratios))-1] if ratios else None,
                stretch_max=ratios[-1] if ratios else None, worst_face=worst_face)


def inspect_materials(obj, mesh):
    missing, names, images = [], [], []
    for index in sorted({face.material_index for face in mesh.polygons}):
        mat = obj.material_slots[index].material if index < len(obj.material_slots) else None
        if not mat:
            missing.append(index)
            continue
        names.append(mat.name)
        if not mat.use_nodes:
            continue
        for node in mat.node_tree.nodes:
            if node.type != 'TEX_IMAGE':
                continue
            img = node.image
            if img is None:
                images.append(f"{mat.name}/{node.name}")
            elif img.source == 'FILE' and not img.packed_file:
                if not Path(bpy.path.abspath(img.filepath, library=img.library)).is_file():
                    images.append(img.name)
    return dict(used_materials=names, missing_slots=missing, missing_images=images)


def audit(obj, mesh, options):
    issues, warnings = [], []

    def flag(name, required):
        (issues if required else warnings).append(name)

    report = dict(name=obj.name, id=str(obj.get("astra_id", "")), vertices=len(mesh.vertices),
                  faces=len(mesh.polygons), errors=issues, warnings=warnings)
    if not mesh.polygons:
        issues.append("empty_mesh")
        return report
    if any(not all(map(math.isfinite, v.co)) for v in mesh.vertices):
        issues.append("nonfinite_coordinates")
        return report
    diagonal = math.sqrt(sum((max(v.co[k] for v in mesh.vertices)-min(v.co[k] for v in mesh.vertices))**2
                             for k in range(3)))
    tolerance = options.epsilon if options.epsilon is not None else diagonal*1e-7
    report["epsilon"] = tolerance
    topology = report["topology"] = inspect_topology(mesh, tolerance)
    for field, value in topology.items():
        if value:
            flag(field, {"boundary_edges": options.require_closed, "near_vertices": options.welded}.get(field, True))
    det = obj.matrix_world.to_3x3().determinant()
    if det == 0 or not math.isfinite(det):
        issues.append("invalid_transform")
    elif det < 0:
        warnings.append("negative_scale")
    if not mesh.uv_layers:
        flag("missing_uv", options.require_uv)
    report["uv"] = [inspect_uv(mesh, layer) for layer in mesh.uv_layers]
    for uv in report["uv"]:
        if options.max_stretch and uv["stretch_max"] and uv["stretch_max"] > options.max_stretch:
            issues.append(uv["name"]+"/stretch_max")
        for field in ("invalid_uv", "collapsed_uv_triangles", "mirrored_uv_triangles", "outside_tile_loops"):
            if uv[field]:
                flag(uv["name"]+"/"+field, field == "invalid_uv" or
                     (field == "collapsed_uv_triangles" and options.require_uv))
    mats = report["materials"] = inspect_materials(obj, mesh)
    for field in ("missing_slots", "missing_images"):
        if mats[field]:
            flag(field, options.require_material)
    return report


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--object", action="append", default=[], help="Limit to a named mesh, repeatable")
    ap.add_argument("--epsilon", type=float, help="Local distance threshold, default 1e-7 of mesh diagonal")
    ap.add_argument("--evaluated", action="store_true", help="Audit viewport geometry at the current frame")
    ap.add_argument("--strict", action="store_true", help="Exit with an error after writing a failed report")
    ap.add_argument("--require-closed", action="store_true")
    ap.add_argument("--require-uv", action="store_true")
    ap.add_argument("--max-stretch", type=float, help="Require UVs and limit triangle anisotropy (>=1)")
    ap.add_argument("--require-material", action="store_true")
    ap.add_argument("--welded", action="store_true", help="Treat nearby vertices as errors")
    options = ap.parse_args(sys.argv[sys.argv.index("--")+1:])
    if not bpy.app.background or not bpy.data.filepath:
        ap.error("Open a .blend file in background mode")
    if options.epsilon is not None and not (math.isfinite(options.epsilon) and options.epsilon >= 0):
        ap.error("Use a nonnegative finite epsilon")
    if options.max_stretch is not None:
        if not math.isfinite(options.max_stretch) or options.max_stretch < 1:
            ap.error("Expected a finite stretch limit >= 1")
        options.require_uv = True
    scene = bpy.context.scene
    graph = bpy.context.evaluated_depsgraph_get()
    objects, errors = [], []
    for obj in scene.objects:
        if obj.type != 'MESH' or (options.object and obj.name not in options.object):
            continue
        if options.evaluated:
            obj = obj.evaluated_get(graph)
        objects.append(audit(obj, obj.data, options))
    for name in sorted(set(options.object)-{o["name"] for o in objects}):
        errors.append("missing_mesh/" + name)
    if not objects:
        errors.append("no_meshes")
    ok = not errors and not any(o["errors"] for o in objects)
    rules = {k: v for k, v in vars(options).items() if k != "out"}
    report = dict(ok=ok, source=Path(bpy.data.filepath).name, frame=scene.frame_current,
                  rules=rules, evaluated=options.evaluated, errors=errors, objects=objects)
    options.out.parent.mkdir(parents=True, exist_ok=True)
    with options.out.open("x", encoding="utf-8") as f:
        json.dump(report, f, indent=2, ensure_ascii=False, allow_nan=False)
    print(f"{len(objects)} mesh audits, ok={ok}, report={options.out}")
    if options.strict and not ok:
        raise RuntimeError("Mesh audit failed. See " + str(options.out))


if __name__ == "__main__":
    main()
