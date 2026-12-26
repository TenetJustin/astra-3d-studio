"""Render auditing, alternate views, direct coverage and real keyframes in background Blender."""
import json
from pathlib import Path
import sys
import tempfile
import os
import bpy

root=Path(__file__).resolve().parents[1]
tools=root/'scripts'
sys.path.insert(0,str(tools))
import blender_proof as proof
import workflow
import focus
from requirements import load
from evidence import motion, digest
import argparse


def exercise(p):
    brief=load(root/'assets/workflow/animation.json')
    brief['size']=[64,48]
    brief['motion'].update(frames=4,maxJump=.3)
    workflow.start(p,brief)
    scene=bpy.context.scene
    scene.render.engine='CYCLES'
    scene.render.fps=24
    scene.frame_end=4
    cube=scene.objects['Cube']
    cube['astra_id']='hero'
    cube.data.materials.clear()
    cube.data.materials.append(bpy.data.materials.new('Shell'))
    for frame in range(1,5):
        cube.location.x=frame*.2
        cube.keyframe_insert('location',frame=frame)
    scene.frame_set(1)
    project=p/'work.blend'
    bpy.ops.wm.save_as_mainfile(filepath=str(project))
    args=argparse.Namespace(root=p,include=[],frames=[1,4],width=48,chunk=5,hero=['hero'],
                            keep=[],out=p/'audit.json')
    focus.run(args)
    data=load(args.out)
    assert not data['errors'] and len(data['views'])==2
    assert all(v['rows'][0]['samples']>0 and v['rows'][0]['action']=='protect' for v in data['views'])
    for stage,flags in [('motion',['--anchor','Cube']),('layout',[]),('material',[]),
                        ('lighting',['--alternate-frame','4'])]:
        bpy.ops.wm.open_mainfile(filepath=str(project),load_ui=False,use_scripts=False)
        sys.argv=['proof','--',stage,'--device','CPU','--samples','1','--denoise','off',*flags]
        proof.main()
    assert len({digest(p/file) for file in ('layout.png','neutral.png','pilot.png','holdout.png')})==4
    result=motion(p/'trace.json',brief['motion'],digest(project))
    assert abs(result['peaks']['Cube'][0]-.2)<1e-5


if __name__=='__main__':
    old=Path.cwd()
    with tempfile.TemporaryDirectory() as tmp:
        try:
            os.chdir(tmp)
            exercise(Path.cwd())
        finally:
            os.chdir(old)
    print('PASS real Blender pilot, material, layout, holdout, motion and first-hit coverage')
