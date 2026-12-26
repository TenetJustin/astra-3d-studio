"""Run inside Blender. Generate one proof in the original scene without saving over the project."""
import argparse
import json
from pathlib import Path
import sys
import math

import bpy
from mathutils import Vector

sys.path.insert(0,str(Path(__file__).resolve().parent))
import render_pass
from requirements import load, need
from workflow import read


def tracks(scene, spec, source, dest, args):
    m=spec['motion']
    need(args.anchor and len(set(args.anchor))==len(args.anchor),'Name distinct anchors')
    start=scene.frame_start if args.start is None else args.start
    need(abs(scene.render.fps/scene.render.fps_base-m['fps'])<.001,'Set scene fps first')
    need(scene.frame_start<=start and start+m['frames']-1<=scene.frame_end,'Range outside scene')
    samples={name:[] for name in args.anchor}
    for i in range(m['frames']):
        scene.frame_set(start+i)
        deps=bpy.context.evaluated_depsgraph_get()
        for name,rows in samples.items():
            position=scene.objects[name].evaluated_get(deps).matrix_world.translation
            rows.append([i,*position])
    with dest.open('x',encoding='utf8') as f:
        json.dump(dict(sourceSha256=render_pass.digest(source),fps=m['fps'],tracks=samples),
                  f,allow_nan=False)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('stage',choices=['layout','material','lighting','motion','output'])
    p.add_argument('--samples',type=int)
    p.add_argument('--device',choices=['CPU','METAL','HIP','CUDA','OPTIX','ONEAPI'],required=True)
    p.add_argument('--denoise',choices=['scene','oidn','off'],default='scene')
    p.add_argument('--alternate-camera')
    p.add_argument('--alternate-frame',type=int)
    p.add_argument('--start',type=int)
    p.add_argument('--anchor',action='append')
    p.add_argument('--baked',action='store_true')
    a=p.parse_args(sys.argv[sys.argv.index('--')+1:])
    root=Path.cwd()
    state=read(root)
    spec=state['contract']['brief']
    f=spec['files']
    scene=bpy.context.scene
    source=root/f['source']
    need(bpy.app.background and bpy.data.filepath and source.samefile(bpy.data.filepath),
         'Use the frozen source file in a separate background process')
    need(scene.camera and scene.render.engine=='CYCLES','Choose a saved camera and Cycles scene')
    scene.frame_set(scene.frame_current if a.start is None else a.start)
    a.dependency=[root/n for n in f['dependencies']]
    render_pass.preflight(scene,a)
    if a.stage=='motion':
        tracks(scene,spec,source,root/f['trace'],a)
        return
    if a.stage=='output':
        need('motion' not in spec,'Use take.py or a project renderer and decode the movie in output')
    if a.stage=='lighting':
        need(bool(a.alternate_camera) != (a.alternate_frame is not None),
             'Provide a reserve camera or a different frame')
    a.size=spec['size']
    a.adaptive=a.motion_blur='scene'
    a.shutter=None
    a.oidn_device='cpu' if a.denoise=='oidn' else 'scene'
    need(a.samples is None or a.samples>0,'Use positive samples')
    render_pass.setup(scene,a)
    def expose(role):
        if scene.get("astra_studio"):
            from finish import verify_backdrop
            bpy.context.view_layer.update()
            verify_backdrop(scene,scene.camera)
        dest=root/f[role]
        need(not dest.is_symlink() and not dest.exists() and dest.suffix.lower()=='.png','Need new PNG for '+role)
        need(root in dest.resolve().parents,'Unsafe output')
        dest.parent.mkdir(parents=True,exist_ok=True)
        scene.render.filepath=str(dest)
        need('FINISHED' in bpy.ops.render.render(write_still=True),'Render failed')
    if a.stage=='layout':
        clay=bpy.data.materials.new('Astra neutral')
        clay.diffuse_color=(.45,.45,.45,1)
        for layer in scene.view_layers:
            layer.material_override=clay
        expose('layout')
    elif a.stage=='material':
        for ob in scene.objects:
            if ob.type=='LIGHT':
                ob.hide_render=True
        world=bpy.data.worlds.new('Astra neutral environment')
        world.use_nodes=True
        world.node_tree.nodes.get('Background').inputs['Color'].default_value=(.38,.38,.38,1)
        scene.world=world
        light=bpy.data.lights.new('Raking light','SUN')
        light.energy,light.angle=2,math.radians(8)
        ob=bpy.data.objects.new('Raking light',light)
        scene.collection.objects.link(ob)
        ob.rotation_euler=Vector((.45,-.5,-.7)).to_track_quat('-Z','Y').to_euler()
        expose('neutral')
    elif a.stage=='lighting':
        expose('trial')
        if a.alternate_camera:
            alt=scene.objects[a.alternate_camera]
            need(alt.type=='CAMERA' and alt!=scene.camera,'Choose a different camera')
            scene.camera=alt
        else:
            need('motion' in spec and a.alternate_frame!=scene.frame_current and
                 scene.frame_start<=a.alternate_frame<=scene.frame_end,'Choose a different animation frame')
            scene.frame_set(a.alternate_frame)
        expose('holdout')
    else:
        expose('final')


if __name__=='__main__':
    main()
