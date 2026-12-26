"""Fast in-process tests for edit guards, Geometry Nodes, curves and pose transforms."""
import math
from pathlib import Path
import sys

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import astra_edits as edits


def must_refuse(fn, *args):
    try:
        fn(*args)
    except ValueError:
        return
    raise AssertionError(f"Expected invalid edit to fail: {args}")


if not bpy.app.background or bpy.data.filepath:
    raise RuntimeError("Use a fresh Blender background process")
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.mesh.primitive_cube_add()
obj = bpy.context.object
modifier = obj.modifiers.new('Pattern', 'NODES')
group = modifier.node_group = bpy.data.node_groups.new("Pattern", "GeometryNodeTree")
group.interface.new_socket(name='Geometry', in_out='INPUT', socket_type='NodeSocketGeometry')
group.interface.new_socket(name='Geometry', in_out='OUTPUT', socket_type='NodeSocketGeometry')
socket = group.interface.new_socket(name='Amount', in_out='INPUT', socket_type='NodeSocketFloat')
socket.min_value, socket.max_value = 0, 5
start, end = group.nodes.new('NodeGroupInput'), group.nodes.new('NodeGroupOutput')
group.links.new(start.outputs['Geometry'], end.inputs['Geometry'])
key = socket.identifier
modifier[key] = 0.1
edits.apply(obj, {"nodes": {"Pattern": {key: 1.75}}})
assert edits.controls(obj)['nodes']['Pattern'][key]['value'] == 1.75
must_refuse(edits.apply, obj, {"nodes": {"Pattern": {key: 6}}})
must_refuse(edits.apply, obj, {"nodes": {"Pattern": {'missing': 1}}})
must_refuse(edits.apply, obj, {"modifiers": {"Pattern": {"show_viewport": 0}}})
must_refuse(edits.apply, obj, {"location": [True, 0, 1]})
must_refuse(edits.apply, obj, {"scale": [1, 1, -1]})
must_refuse(edits.apply, obj, {"rotation_deg": [float("nan"), 0, 0]})
must_refuse(edits.unique, [('same', 1), ('same', 2)])

obj.shape_key_add(name='Basis')
obj.shape_key_add(name='Raise')
other = obj.copy()
bpy.context.collection.objects.link(other)
must_refuse(edits.apply, obj, {"shape_keys": {"Raise": 0.5}})
assert obj.data.shape_keys.key_blocks['Raise'].value == 0

bpy.ops.curve.primitive_bezier_curve_add()
curve = bpy.context.object
edits.apply(curve, {"data": {"bevel_depth": 0.25, "resolution_u": 12}})
assert curve.data.bevel_depth == 0.25
bpy.ops.object.armature_add()
rig = bpy.context.object
bone = rig.pose.bones[0]
bone.rotation_mode = 'XYZ'
edits.apply(rig, {"pose": {bone.name: {"rotation_deg": [0, 90, 0]}}})
assert math.isclose(bone.rotation_euler.y, math.pi / 2, rel_tol=1e-6)
extra_scene = bpy.data.scenes.new("Alternate")
extra_scene.collection.objects.link(obj)
must_refuse(edits.apply, obj, {"location": [0, 2, 0]})
edits.apply(obj, {"location": [0, 2, 0]}, shared_scenes=True)
assert extra_scene.objects[obj.name].location.y == 2
print("PASS editable sockets, shapes, bones, curves and invalid inputs")
