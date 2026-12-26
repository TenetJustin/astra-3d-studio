"""Blender background utility. See references/commands.md."""
import argparse, json, sys, time
from pathlib import Path
import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
import astra_edits
from astra_export import describe as inventory, export_glb

parser = argparse.ArgumentParser()
parser.add_argument("--out", required=True, type=Path)
parser.add_argument("--patch", type=Path)
parser.add_argument("--shared-scenes", action="store_true", help="Edit objects shared by multiple scenes")
parser.add_argument("--by-id", action="store_true", help="Resolve patch and affected keys using unique astra_id strings")
parser.add_argument("--allow-affected", action="append", default=[], metavar="OBJECT",
                    help="Allow a named dependent to move/deform. Repeat for more.")
parser.add_argument("--glb", action="store_true")
parser.add_argument("--frames", type=int, nargs="+")
parser.add_argument("--device", choices=["CPU","METAL","OPTIX","CUDA","HIP","ONEAPI"], default="CPU")
parser.add_argument("--samples", type=int)
parser.add_argument("--size", type=int, nargs=2)
parser.add_argument("--no-denoise", action="store_true")
parser.add_argument("--cycles-preview", action="store_true", help="Allow previewing other engines in Cycles")
args = parser.parse_args(sys.argv[sys.argv.index("--")+1:])
if not bpy.app.background or not bpy.data.filepath:
    parser.error("Open a .blend file in background mode")
source_engine=bpy.context.scene.render.engine
if args.frames and source_engine!="CYCLES" and not args.cycles_preview:
    parser.error(f"Source uses {source_engine}. Use its native pipeline or explicitly pass --cycles-preview.")
out=args.out.resolve()
out.mkdir(parents=True,exist_ok=False)
s=bpy.context.scene
def write(name,data):
    (out/name).write_text(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf8")

def describe():
    objects = inventory(s)
    depsgraph = bpy.context.evaluated_depsgraph_get() if args.patch else None
    for o in s.objects:
        objects[o.name].update(astra_id=astra_edits.identifier(o), controls=astra_edits.controls(o))
        if depsgraph and o.type == 'MESH':
            objects[o.name]['evaluated_geometry'] = astra_edits.geometry_digest(o, depsgraph)
    return objects

before=describe()
prefs=bpy.context.preferences.addons.get("cycles")
devices=[]
if prefs:
    prefs=prefs.preferences
    prefs.refresh_devices()
    devices=[(d.name,d.type) for d in prefs.devices]
write("inventory.json",dict(blender=bpy.app.version_string,source_version=list(bpy.data.version),
    scene=s.name,units=s.unit_settings.system,unit_scale=s.unit_settings.scale_length,
    engine=s.render.engine,devices=devices,camera=s.camera.name if s.camera else None,
    external_paths=sorted(set(bpy.utils.blend_paths(absolute=True,packed=False))),
    objects=before))

if args.patch:
    edits, allowed = astra_edits.resolve(s, args.patch, args.by_id, args.allow_affected)
    for name, edit in edits.items():
        astra_edits.apply(s.objects[name], edit, args.shared_scenes)
    s.frame_set(s.frame_current, subframe=s.frame_subframe)
    after = describe()
    for name, edit in edits.items():
        astra_edits.verify_applied(s.objects[name], edit)
    delta = [k for k in before if before[k] != after[k]]
    unexpected = sorted(set(delta) - set(edits) - allowed)
    write('changes.json', dict(requested=edits, observed=delta, unrequested=unexpected,
          allowed_dependents=sorted(allowed), after=after,
          scenes={k: sorted(scene.name for scene in s.objects[k].users_scene) for k in edits},
          changed_fields={k: [f for f in before[k] if before[k][f] != after[k][f]] for k in delta}))
    if unexpected:
        raise ValueError("Unrequested transform, geometry or binding changes; review changes.json")
    if 'FINISHED' not in bpy.ops.wm.save_as_mainfile(filepath=str(out/'revision.blend'),copy=True,relative_remap=True):
        raise RuntimeError("Could not save copy")
elif args.by_id or args.allow_affected or args.shared_scenes:
    parser.error("Edit flags require --patch")


def has_file_outputs(scene):
    stack = [getattr(scene, "compositing_node_group", None), getattr(scene, "node_tree", None)]
    visited = set()
    while stack:
        tree = stack.pop()
        if tree is None or tree.as_pointer() in visited:
            continue
        visited.add(tree.as_pointer())
        for node in tree.nodes:
            if node.type == "OUTPUT_FILE":
                return True
            if node.type == "GROUP":
                stack.append(node.node_tree)
    return False


if args.frames:
    if has_file_outputs(s):
        raise ValueError("Review compositor file outputs before rendering")
    if s.render.use_multiview: raise ValueError("Use a separate multi-view render task")
    s.render.engine='CYCLES'
    if args.device!='CPU':
        if not prefs or not any(kind==args.device for _,kind in devices): raise ValueError('Backend unavailable')
        prefs.compute_device_type=args.device
        prefs.refresh_devices()
        for d in prefs.devices: d.use=d.type==args.device
        if not any(d.use and d.type==args.device for d in prefs.devices): raise ValueError("No GPU enabled")
    s.cycles.device='CPU' if args.device=='CPU' else 'GPU'
    if args.no_denoise: s.cycles.use_denoising=False
    if args.samples is not None:
        if args.samples<1: raise ValueError("Expected samples >= 1")
        s.cycles.samples=args.samples
    if args.size:
        if min(args.size)<4: raise ValueError("Invalid resolution")
        s.render.resolution_x,s.render.resolution_y=args.size
        s.render.resolution_percentage=100
    s.render.image_settings.file_format='PNG'
    s.render.use_file_extension=True
    s.render.use_overwrite=True
    records=[]
    start_frame=s.frame_current
    for f in args.frames:
        s.frame_set(f)
        path=out/f"frame-{f:06d}.png"
        s.render.filepath=str(path)
        t=time.perf_counter()
        status=bpy.ops.render.render(write_still=True)
        if 'FINISHED' not in status or not path.is_file(): raise RuntimeError("Missing output")
        records.append(dict(frame=f,seconds=round(time.perf_counter()-t,4),bytes=path.stat().st_size,
          source_engine=source_engine,engine=s.render.engine,requested=args.device,
          samples=s.cycles.samples,denoise=s.cycles.use_denoising))
        write("timings.json",records)
    s.frame_set(start_frame)
if args.glb:
    export_glb(out)
