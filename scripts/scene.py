"""Blender background utility. See references/commands.md."""
import argparse, json, math, sys, time
from pathlib import Path
import bpy

parser = argparse.ArgumentParser()
parser.add_argument("--out", required=True, type=Path)
parser.add_argument("--patch", type=Path)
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
    bpy.context.view_layer.update()
    objects={}
    for o in s.objects:
        if o.name in objects:
            raise ValueError("Ambiguous object name: "+o.name)
        objects[o.name]=dict(type=o.type, parent=o.parent.name if o.parent else None,
           dimensions=list(o.dimensions), world=[list(row) for row in o.matrix_world],
           data=o.data.name if o.data else None, data_users=o.data.users if o.data else 0,
           materials=[m.material.name if m.material else None for m in o.material_slots],
           modifiers=[m.type for m in o.modifiers], polygons=len(o.data.polygons) if o.type=='MESH' else None)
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
def vec(v,n,low=None,high=None):
    if not isinstance(v,list) or len(v)!=n or any(type(x) not in [int,float] or not math.isfinite(x)
        or (low is not None and x<low) or (high is not None and x>high) for x in v):
        raise ValueError("Invalid vector or value range")
    return v

if args.patch:
    edits=json.loads(args.patch.read_text(encoding='utf8'))
    if not isinstance(edits,dict) or not edits:
        raise ValueError('Expected an object-name map')
    for name,edit in edits.items():
        o=s.objects[name]
        if o.library or not isinstance(edit,dict) or not edit or set(edit)-{'location','scale','material'}:
            raise ValueError("Check editable object and patch keys: "+name)
        if 'location' in edit: o.location=vec(edit['location'],3)
        if 'scale' in edit: o.scale=vec(edit['scale'],3,0.000001)
        if 'material' in edit:
            x=edit['material']
            if o.type!='MESH' or not isinstance(x,dict) or not set(x).intersection({'color','roughness','metallic'}) or set(x)-{'slot','color','roughness','metallic'}:
                raise ValueError("Expected simple mesh material")
            i=x.get('slot',0)
            if type(i)!=int or not 0<=i<len(o.material_slots): raise ValueError('Invalid slot')
            slot=o.material_slots[i]
            if not slot.material or not slot.material.use_nodes: raise ValueError('Expected a node material')
            mat=slot.material.copy()
            sinks=[n for n in mat.node_tree.nodes if n.type=='OUTPUT_MATERIAL' and n.is_active_output]
            if len(sinks)!=1 or not sinks[0].inputs['Surface'].is_linked:
                raise ValueError('Check material outputs')
            bsdf=sinks[0].inputs['Surface'].links[0].from_node
            if bsdf.type!='BSDF_PRINCIPLED': raise ValueError('Inspect shader graph manually')
            for key,socket in [('color','Base Color'),('roughness','Roughness'),('metallic','Metallic')]:
                if key not in x: continue
                inp=bsdf.inputs[socket]
                if inp.is_linked: raise ValueError('Linked input, edit upstream node explicitly')
                if key=='color': inp.default_value=vec(x[key],3,0,1)+[inp.default_value[3]]
                else: inp.default_value=vec([x[key]],1,0,1)[0]
            slot.link='OBJECT'
            slot.material=mat
    after=describe()
    delta=[k for k in before if before[k]!=after[k]]
    write('changes.json',dict(requested=edits,observed=delta,unrequested=[k for k in delta if k not in edits],after=after))
    if set(delta)-set(edits): raise ValueError("Unrequested transform or binding changes; review changes.json")
    if 'FINISHED' not in bpy.ops.wm.save_as_mainfile(filepath=str(out/'revision.blend'),copy=True,relative_remap=True):
        raise RuntimeError("Could not save copy")

if args.frames:
    if getattr(s,"use_nodes",False) and getattr(s,"node_tree",None) and any(n.type=="OUTPUT_FILE" for n in s.node_tree.nodes): raise ValueError("Review compositor file outputs before rendering")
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
    # Isolate per-object overrides in memory, after saving the editable source.
    for o in list(s.objects):
        if o.type=='MESH' and any(m.link=='OBJECT' for m in o.material_slots):
            materials=[m.material for m in o.material_slots]
            o.data=o.data.copy()
            for i,mat in enumerate(materials):
                o.material_slots[i].link='DATA'
                o.data.materials[i]=mat
    bpy.context.view_layer.update()
    path=out/'scene.glb'
    if 'FINISHED' not in bpy.ops.export_scene.gltf(filepath=str(path),export_format='GLB',use_active_scene=True,export_apply=True,export_extras=True):
        raise RuntimeError("GLB export failed")
    bpy.ops.wm.read_factory_settings(use_empty=True)
    if 'FINISHED' not in bpy.ops.import_scene.gltf(filepath=str(path)): raise RuntimeError("GLB import failed")
    s=bpy.context.scene
    restored=describe()
    write("roundtrip.json",restored)
    if not any(o.type=='MESH' and len(o.data.polygons) for o in s.objects):
        raise RuntimeError("Empty mesh export")
