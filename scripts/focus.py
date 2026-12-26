"""Blender background audit of evaluated geometry, files and first visible surfaces."""
import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import sys

import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree


def sha(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for block in iter(lambda:f.read(1024*1024), b''):
            h.update(block)
    return h.hexdigest()


def grid(scene, width):
    camera=scene.camera
    if not camera or camera.data.type not in ('PERSP','ORTHO'):
        raise ValueError('Choose a perspective or orthographic camera')
    render=scene.render
    height=max(1,round(width*render.resolution_y/render.resolution_x))
    transform=camera.matrix_world.normalized()
    pos=transform.translation
    a,b,c,d=camera.data.view_frame(scene=scene)
    rays=[]
    for y in range(height):
        for x in range(width):
            u,v=(x+.5)/width,(y+.5)/height
            p=d.lerp(a,u).lerp(c.lerp(b,u),v)
            if camera.data.type=='PERSP':
                direction=(transform.to_3x3()@p).normalized()
                scale=p.length/abs(p.z)
                start=pos
            else:
                start=transform@Vector((p.x,p.y,0))
                direction=transform.to_3x3()@Vector((0,0,-1))
                scale=1
            rays.append((start+direction*(camera.data.clip_start*scale),direction,
                         (camera.data.clip_end-camera.data.clip_start)*scale))
    return rays,height


def audit_frame(scene,args,errors,warnings):
    graph=bpy.context.evaluated_depsgraph_get()
    rays,height=grid(scene,args.width)
    best=[r[2] for r in rays]
    hits=[None]*len(rays)
    verts,faces,names=[],[],[]
    counts=Counter()
    mats=set()
    protected=set(args.keep)
    def flush():
        if not faces:
            return
        tree=BVHTree.FromPolygons(verts,faces,all_triangles=True)
        for i,(origin,direction,_) in enumerate(rays):
            _,_,index,dist=tree.ray_cast(origin,direction,best[i])
            if index is not None and dist<best[i]:
                best[i]=dist
                hits[i]=names[index]
        verts.clear()
        faces.clear()
        names.clear()
    for inst in graph.object_instances:
        ob=inst.object
        if ob.hide_render or ob.type in ('CAMERA','LIGHT','EMPTY','SPEAKER','ARMATURE','LIGHT_PROBE'):
            continue
        if ob.type!='MESH':
            warnings.add('Excluded from first-hit mesh pass: '+ob.type)
            continue
        if not ob.visible_camera:
            warnings.add('Retain camera-invisible objects for indirect effects')
            continue
        m=ob.data
        if not m.polygons:
            warnings.add('No faces: '+ob.name)
            continue
        label=ob.name
        parent=ob
        while parent is not None:
            if parent.get('astra_id'):
                label=str(parent['astra_id'])
                break
            parent=parent.parent
        if ob.get('astra_keep'):
            protected.add(label)
        for slot in ob.material_slots:
            if slot.material:
                mats.add(slot.material.name)
        if not ob.material_slots or any(slot.material is None for slot in ob.material_slots):
            warnings.add('Review default or unassigned material: '+ob.name)
        mat=inst.matrix_world
        # Chunk by triangles to bound additional storage for instances and large meshes.
        idx={}
        for tri in m.loop_triangles:
            if len(faces)>=args.chunk:
                flush()
                idx.clear()
            face=[]
            for v in tri.vertices:
                if v not in idx:
                    pt=mat@m.vertices[v].co
                    if not all(math.isfinite(c) for c in pt):
                        raise ValueError('Non-finite vertex '+label)
                    idx[v]=len(verts)
                    verts.append(pt)
                face.append(idx[v])
            faces.append(tuple(face))
            names.append(label)
            counts[label]+=1
    flush()
    pixels=Counter(hits)
    if scene.get('astra_studio'):
        sys.path.insert(0,str(Path(__file__).resolve().parent))
        from finish import verify_backdrop
        verify_backdrop(scene,scene.camera)
    if not counts or not mats:
        errors.add('Need renderable geometry and materials')
    if not set(counts).intersection(pixels):
        errors.add('No visible mesh hits. Review the camera or increase --width')
    for name in args.hero:
        if not pixels[name]:
            errors.add('No direct sample for declared hero '+name)
    ranked=[]
    for name,n in counts.items():
        keep=name in protected or name in args.hero
        share=pixels[name]/len(hits)
        advice='protect' if keep else ('inspect' if share>=.01 else 'test_proxy')
        ranked.append(dict(id=name,triangles=n,samples=pixels[name],coverage=share,action=advice))
    ranked.sort(key=lambda r:(r['action']!='protect',-r['samples'],r['id']))
    camera=scene.camera
    return dict(frame=scene.frame_current,grid=[args.width,height],rows=ranked,
                triangles=sum(counts.values()),materials=len(mats),sky=pixels[None],
                camera=camera.name,matrix=[list(x) for x in camera.matrix_world],
                lens=camera.data.lens,exposure=scene.view_settings.exposure)


def run(args):
    scene=bpy.context.scene
    path=Path(bpy.data.filepath).resolve()
    root=args.root.resolve()
    paths={path,*[p.resolve() for p in args.include]}
    errors,warnings=set(),set()
    for img in bpy.data.images:
        if not img.users or img.packed_file or img.type in ('RENDER_RESULT','COMPOSITING'):
            continue
        if img.source in ('FILE','MOVIE'):
            p=Path(bpy.path.abspath(img.filepath,library=img.library)).resolve()
            if p not in paths or not p.is_file():
                errors.add('Missing or undeclared texture: '+img.name)
        elif img.source in ('TILED','SEQUENCE'):
            errors.add('Pack tiled/sequenced dependencies or use a dedicated auditor: '+img.name)
    for lib in bpy.data.libraries:
        if not lib.packed_file and Path(bpy.path.abspath(lib.filepath)).resolve() not in paths:
            errors.add('Undeclared library: '+lib.name)
    for material in bpy.data.materials:
        if material.users and material.node_tree:
            for node in material.node_tree.nodes:
                if node.type=='TEX_IMAGE' and not node.image:
                    errors.add('Unassigned image: '+material.name)
    inputs={p.relative_to(root).as_posix():sha(p) for p in paths}
    original=scene.frame_current
    reports=[]
    try:
        for f in args.frames or [original]:
            scene.frame_set(f)
            reports.append(audit_frame(scene,args,errors,warnings))
    finally:
        scene.frame_set(original)
    report=dict(tool='Astra focus / Blender '+bpy.app.version_string,inputs=inputs,
                errors=sorted(errors),warnings=sorted(warnings),views=reports,
                geometry=dict(peakTriangles=max(v['triangles'] for v in reports)),
                materials=dict(used=max(v['materials'] for v in reports)),
                camera=dict(views=len(reports)),scope='Viewport-evaluated mesh instances. '
                'First opaque geometry hit only. Keep shadow, reflection, refraction, small, moving '
                'and silhouette contributors unless a matched render verifies simplification.')
    with args.out.open('x',encoding='utf8') as f:
        json.dump(report,f,ensure_ascii=False,allow_nan=False)
    if errors:
        raise ValueError(sorted(errors))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root',type=Path,required=True)
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--include',type=Path,action='append',default=[])
    p.add_argument('--hero',action='append',default=[])
    p.add_argument('--keep',action='append',default=[])
    p.add_argument('--width',type=int,default=192)
    p.add_argument('--chunk',type=int,default=180000)
    p.add_argument('--frames',type=int,nargs='+')
    args=p.parse_args(sys.argv[sys.argv.index('--')+1:])
    if not bpy.app.background or not bpy.data.filepath or args.width<1 or args.chunk<1:
        p.error('Use a saved project and a positive sample width / chunk size')
    run(args)
