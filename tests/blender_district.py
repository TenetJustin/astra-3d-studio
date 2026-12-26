"""blender -b --factory-startup --disable-autoexec --python-exit-code 1 -P tests/blender_district.py"""
from pathlib import Path
import sys

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'scripts'))
from district_finish import finish, context, proximity, backdrop, ferries, lobby

s = bpy.context.scene
s['astra_city_sha256'] = 'fixture'
hero = bpy.data.objects['Cube']
hero.name = 'Facade test'
hero['astra_id'] = 'hero'
hero.scale = (16,16,20)
hero.location.z = 20
bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
mat = bpy.data.materials.new('Unfinished')
for name,size in (('Ground',125),('Water',20),('Roads',8)):
    bpy.ops.mesh.primitive_plane_add(size=size,location=(0,0,.08 if name=='Water' else .12 if name=='Roads' else 0))
    bpy.context.object.name = name
    bpy.context.object.data.materials.append(mat)
bpy.context.view_layer.update()
s.world.use_nodes = True
camera = s.camera.matrix_world.copy()
for spec in ({'unknown':1},{'hero':-1},{None:0},{'hero':False}):
    try:
        finish(s, spec)
        raise AssertionError('Invalid treatment accepted')
    except ValueError:
        pass
group,report = finish(s, {'hero':0})
assert report['featured']=={'hero':0}
assert report['detailFaces'] > 8
assert s.camera.matrix_world == camera
assert s.get('astra_finish') and len(hero.data.materials)==2
assert all(n.type!='UNDEFINED' for m in hero.data.materials for n in m.node_tree.nodes)
h = proximity(s,hero.location,85)
assert h((0,0))[1]=='Building' and h((18,18))[1]=='Ground'
data = dict(decks=[[6,24,24,16,70,24,16],[1,24,24,16,70,24,16]],
            posts=[[34,24,16,0,6]],green=[[30,30,66,30,66,70,30,70]],
            land=[[-60,-60,-60,60,60,60,60,-60]])
stats = context(s,group,data,(0,0,0),radius=100,tree_limit=3)
assert stats['green']==1 and 0<stats['trees']<=3
assert stats['decks']==1 and stats['posts']==1 and stats['seawall']==4
assert ferries(group, [(35,45,0,1)]) == 1
assert lobby(group,hero,3,34)>500
for fn in (lambda:finish(s,{}),lambda:backdrop(group,Path('.'),[],0,0),
           lambda:lobby(group,hero,20,16),lambda:ferries(group,[(1,2,0,0)]),
           lambda:context(s,group,data,(0,0,0),tree_limit=-1)):
    try:
        fn()
        raise AssertionError('Expected rejection')
    except ValueError:
        pass
print('PASS city profile, curtain details, protected camera, street context, missing terrain and rerun checks')
