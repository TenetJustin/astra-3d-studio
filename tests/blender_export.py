"""Run in a clean background Blender instance. See references/export.md."""

import copy
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import bpy
from mathutils.kdtree import KDTree

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from astra_export import export_glb, _validate


def reset():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def head():
    bpy.ops.mesh.primitive_uv_sphere_add(segments=24, ring_count=12)
    obj = bpy.context.object
    obj.name = "Head"
    obj.shape_key_add(name="Basis")
    for name, index in (("Smile", 2), ("Widen", 0)):
        key = obj.shape_key_add(name=name, from_mix=False)
        for pt in key.data:
            x, y, z = pt.co
            if y < 0 and z < 0:
                pt.co[index] += 0.22 * x * x
    return obj


def sample(obj):
    """World-space samples on the original, then on the actual imported GLB."""
    keys = obj.data.shape_keys.key_blocks
    result = []
    for smile, widen in ((0., 0.), (0.5, 0.), (1., 0.), (0., 1.), (0.3, 0.7)):
        keys['Smile'].value = smile
        keys['Widen'].value = widen
        bpy.context.view_layer.update()
        current = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
        result.append([current.matrix_world @ v.co for v in current.data.vertices])
    return result


def max_error(a, b):
    tree = KDTree(len(b))
    for i, v in enumerate(b):
        tree.insert(v, i)
    tree.balance()
    return max(tree.find(v)[2] for v in a)


def run(name):
    path = root / name
    path.mkdir()
    export_glb(path)
    report = json.loads((path / 'glb-validation.json').read_text('utf8'))
    assert report['passed'] and not report['errors']
    assert (path / 'scene.glb').stat().st_size
    assert (path / 'roundtrip.json').is_file()
    return report


def expect_failure(name, marker):
    try:
        run(name)
    except ValueError as exc:
        assert marker in str(exc), exc
    else:
        raise AssertionError(f'{name} unexpectedly accepted')
    path = root / name
    assert not (path / 'scene.glb').exists()
    report = json.loads((path / 'glb-validation.json').read_text('utf8'))
    assert not report['passed'] and report['errors']


def test_subsurf():
    reset()
    obj = head()
    obj.modifiers.new("Smooth", "SUBSURF")
    material = bpy.data.materials.new("Skin")
    material.use_nodes = True
    obj.data.materials.append(material)
    bpy.ops.mesh.primitive_cube_add(size=.3, location=(0, 0, 1.1))
    cap = bpy.context.object
    cap.name = "Cap"
    cap.data.materials.append(material)
    slot = cap.material_slots[0]
    slot.link = 'OBJECT'
    slot.material = material.copy()
    slot.material.name = 'Brass'
    reference = sample(obj)
    report = run('subsurf')
    assert report['baked_subdivision'] == ['Head']
    assert report['restored']['meshes']['Cap']['materials'] == ['Brass']
    assert report['restored']['meshes']['Head']['materials'] == ['Skin']
    actual = sample(bpy.data.objects['Head'])
    errors = [max(max_error(a, b), max_error(b, a)) for a, b in zip(reference, actual)]
    assert max(errors) < 1e-5, errors
    print("Subsurf+Smile/Widen round-trip vertex errors:", errors)

    # Prove the gate catches silent losses even if a second mesh survives.
    for prop in ('dimensions', 'triangles', 'materials', 'bones', 'shapes', 'object'):
        bad = copy.deepcopy(report['restored'])
        mesh = bad['meshes']['Head']
        if prop == 'object':
            del bad['meshes']['Head']
        elif prop == 'shapes':
            del mesh[prop]['Smile']
        elif prop == 'dimensions':
            mesh[prop][0] += 1
        elif prop == 'triangles':
            mesh[prop] -= 1
        else:
            mesh[prop] = ['Wrong']
        assert _validate(report['source'], bad, []), prop


def test_armature():
    reset()
    mesh = head()
    bpy.ops.object.armature_add()
    arm = bpy.context.object
    arm.name = 'Rig'
    arm.data.bones[0].name = 'Root'
    mesh.parent = arm
    mesh.modifiers.new("Rig", 'ARMATURE').object = arm
    group = mesh.vertex_groups.new(name='Root')
    group.add(list(range(len(mesh.data.vertices))), 1., 'REPLACE')
    bone = arm.pose.bones['Root']
    for frame, x in ((1, 0.), (8, 1.)):
        bone.location.x = x
        bone.keyframe_insert(data_path='location', frame=frame)
    arm.animation_data.action.name = 'Leap'
    report = run('rig')
    assert report['restored']['meshes']['Head']['bones'] == ['Root']
    assert report['clips'] == ['Leap']
    assert _validate(report['source'], report['restored'], [])


def test_animated_shapes():
    reset()
    obj = head()
    obj.modifiers.new("Smooth", "SUBSURF")
    key = obj.data.shape_keys.key_blocks['Smile']
    for frame, value in ((1, 0.), (5, 1.)):
        key.value = value
        key.keyframe_insert(data_path='value', frame=frame)
    obj.data.shape_keys.animation_data.action.name = 'Emotion'
    report = run('expression')
    assert report['clips'] == ['Emotion']
    keys = bpy.data.objects['Head'].data.shape_keys.key_blocks
    for frame, value in ((1, 0.), (5, 1.)):
        bpy.context.scene.frame_set(frame)
        assert abs(keys['Smile'].value - value) < 1e-5


def test_ordinary_and_animations():
    reset()
    bpy.ops.mesh.primitive_cube_add()
    obj = bpy.context.object
    obj.modifiers.new("Rounded", "BEVEL")
    for frame, value in ((1, 0.), (5, 0.5)):
        obj.location.x = value
        obj.keyframe_insert(data_path='location', frame=frame)
    obj.animation_data.action.name = "Move"
    report = run("bevel")
    assert report['restored']['meshes']['Cube']['triangles'] > 12
    assert report['clips'] == ['Move']


def test_uv_material_and_pose():
    reset()
    bpy.ops.object.empty_add(location=(1, 2, 3))
    parent = bpy.context.object
    parent.scale = (0.5, 2.3, 3.2)
    parent.rotation_euler = (0.2, 0.3, 0.7)
    bpy.ops.mesh.primitive_cube_add(location=(1, 0, 0))
    obj = bpy.context.object
    obj.parent = parent
    obj.rotation_euler = (0.6, 0.4, 0.9)
    obj['astra_id'] = 'test.box'
    mat = bpy.data.materials.new("Paint")
    mat.use_nodes = True
    obj.data.materials.append(mat)
    obj.data.materials.append(None)
    obj.data.materials.append(bpy.data.materials.new("Unused"))
    obj.data.polygons[0].material_index = 1
    bsdf = next(n for n in mat.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    bsdf.inputs['Roughness'].default_value = 0.23
    tex = mat.node_tree.nodes.new("ShaderNodeTexImage")
    tex.image = bpy.data.images.new("PaintTex", width=16, height=32)
    tex.image.pack()
    mat.node_tree.links.new(tex.outputs['Color'], bsdf.inputs['Base Color'])
    report = run("product")
    data = report['restored']
    box = data['meshes']['Cube']
    assert box['uv_layers'] == 1 and box['materials'] == ['Paint'] and box['unassigned'] == 2
    assert data['pbr']['Paint']['image_size'] == [16, 32]
    for key, change in (('uv_layers', 0), ('astra_id', 'changed'), ('unassigned', 3)):
        bad = copy.deepcopy(data)
        bad['meshes']['Cube'][key] = change
        assert _validate(report['source'], bad, [])
    bad = copy.deepcopy(data)
    bad['meshes']['Cube']['world'][0][3] += 1
    assert _validate(report['source'], bad, [])
    del data['pbr']['Paint']['image_size']
    assert _validate(report['source'], data, [])


def test_refusals():
    reset()
    expect_failure('empty', 'Empty mesh')
    reset()
    obj = head()
    obj.modifiers.new("Boolean", 'BOOLEAN')
    expect_failure('unsupported', 'dedicated bake')
    reset()
    obj = head()
    obj.data.shape_keys.key_blocks["Smile"].driver_add('value')
    expect_failure('driver', 'shape-key bake')


with TemporaryDirectory() as tmp:
    root = Path(tmp)
    test_subsurf()
    test_armature()
    test_animated_shapes()
    test_ordinary_and_animations()
    test_uv_material_and_pose()
    test_refusals()
    print("PASS GLB geometry, material, shape keys, rig, animation and rejection cases")
