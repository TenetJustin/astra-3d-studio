"""Checked GLB export for the last step of a disposable Blender background run."""

import json
import math
import struct
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

import bpy
import numpy as np


def describe(scene):
    """Keep the original inventory / roundtrip.json interface."""
    bpy.context.view_layer.update()
    objects = {}
    for obj in scene.objects:
        if obj.name in objects:
            raise ValueError("Ambiguous object name: " + obj.name)
        objects[obj.name] = dict(
            type=obj.type, parent=obj.parent.name if obj.parent else None,
            dimensions=list(obj.dimensions), world=[list(row) for row in obj.matrix_world],
            data=obj.data.name if obj.data else None, data_users=obj.data.users if obj.data else 0,
            materials=[slot.material.name if slot.material else None for slot in obj.material_slots],
            modifiers=[mod.type for mod in obj.modifiers],
            polygons=len(obj.data.polygons) if obj.type == 'MESH' else None,
        )
    return objects


def _coords(vertices):
    points = np.empty(len(vertices) * 3, dtype=np.float32)
    vertices.foreach_get("co", points)
    if not np.isfinite(points).all():
        raise ValueError("Non-finite vertex coordinates")
    return points.reshape(-1, 3)


def _same_topology(a, b):
    if len(a.vertices) != len(b.vertices) or len(a.polygons) != len(b.polygons):
        return False
    if len(a.loops) != len(b.loops):
        return False
    for collection, key in (("polygons", "loop_start"), ("loops", "vertex_index")):
        left = np.empty(len(getattr(a, collection)), dtype=np.int32)
        right = np.empty_like(left)
        getattr(a, collection).foreach_get(key, left)
        getattr(b, collection).foreach_get(key, right)
        if not np.array_equal(left, right):
            return False
    return True


def _bake_subdivision(obj):
    """Subdivide each independent target in exactly the same vertex domain."""
    keys = obj.data.shape_keys
    targets = list(keys.key_blocks)[1:]
    anim = keys.animation_data
    action = anim.action if anim else None
    if obj.show_only_shape_key or obj.data.users != 1:
        raise ValueError(f"{obj.name}: pinned or shared shape keys need a dedicated bake")
    if anim and (anim.nla_tracks or len(getattr(action, 'slots', ())) > 1
                 or anim.action_blend_type != 'REPLACE' or anim.action_influence != 1):
        raise ValueError(f"{obj.name}: layered morph animation needs a dedicated bake")
    if any(k.slider_min > 0 or k.slider_max < 1 for k in targets):
        raise ValueError(f"{obj.name}: target range must cover 0 and 1 for a subdivision bake")

    def evaluated():
        bpy.context.view_layer.update()
        graph = bpy.context.evaluated_depsgraph_get()
        return bpy.data.meshes.new_from_object(
            obj.evaluated_get(graph), preserve_all_data_layers=True, depsgraph=graph)

    settings = [(k.name, k.value, k.slider_min, k.slider_max) for k in targets]
    if action:
        anim.action = None  # Don't let the time cursor drive our one-hot samples.
    for key in targets:
        key.value = 0
    basis = evaluated()
    points = []
    for key in targets:
        key.value = 1
        target = evaluated()
        try:
            if not _same_topology(basis, target):
                raise ValueError(f"{obj.name}/{key.name}: subdivision changed target topology")
            points.append(_coords(target.vertices))
        finally:
            bpy.data.meshes.remove(target)
            key.value = 0

    # Only the export copy is replaced. The .blend keeps its editable modifier.
    ref_name = keys.reference_key.name
    obj.modifiers.clear()
    obj.data = basis
    obj.shape_key_add(name=ref_name, from_mix=False)
    for (name, value, low, high), xyz in zip(settings, points):
        key = obj.shape_key_add(name=name, from_mix=False)
        key.data.foreach_set("co", xyz.ravel())
        key.slider_min, key.slider_max = low, high
        key.value = value
    if action:
        obj.data.shape_keys.animation_data_create().action = action
        scene = bpy.context.scene
        scene.frame_set(scene.frame_current, subframe=scene.frame_subframe)
    obj.data.update()


def _prepare(scene, baked):
    with_skin_and_targets = False
    for obj in list(scene.objects):
        if obj.type != 'MESH':
            continue
        if any(m.link == 'OBJECT' for m in obj.material_slots):
            # Blender's modifier path reads material bindings from the mesh.
            materials = [m.material for m in obj.material_slots]
            obj.data = obj.data.copy()
            for i, mat in enumerate(materials):
                obj.material_slots[i].link = 'DATA'
                obj.data.materials[i] = mat
        keys = obj.data.shape_keys
        if not keys or len(keys.key_blocks) < 2:
            continue
        targets = list(keys.key_blocks)[1:]
        if not keys.use_relative or any(
            k.relative_key != keys.reference_key or k.vertex_group or k.mute for k in targets
        ) or (keys.animation_data and keys.animation_data.drivers):
            raise ValueError(f"{obj.name}: use unmasked relative keys or a dedicated shape-key bake")
        modifiers = [m.type for m in obj.modifiers]
        if not modifiers:
            continue
        if modifiers == ['ARMATURE']:
            # Evaluating an armature as mesh geometry destroys the shape keys.
            with_skin_and_targets = True
        elif modifiers == ['SUBSURF'] and obj.modifiers[0].show_viewport:
            _bake_subdivision(obj)
            baked.append(obj.name)
        else:
            raise ValueError(f"{obj.name}: shape keys with {modifiers} require a dedicated bake")
    if with_skin_and_targets:
        for obj in scene.objects:
            if any(m.type != 'ARMATURE' for m in obj.modifiers):
                raise ValueError(f"{obj.name}: bake other modifiers before mixing with a morph skin")
    bpy.context.view_layer.update()
    return not with_skin_and_targets


def _clips(owner):
    anim = owner.animation_data if owner else None
    if not anim:
        return []
    clips = {anim.action.name} if anim.action else set()
    if anim.use_nla:
        for track in anim.nla_tracks:
            if not track.mute:
                clips.update(s.action.name for s in track.strips if s.action and not s.mute)
    return sorted(clips)


def _shape_deltas(mesh):
    """Maximum displacement ignores vertex splits at UV seams."""
    keys = mesh.shape_keys
    if not keys:
        return {}
    base = _coords(keys.reference_key.data)
    return {k.name: float(np.linalg.norm(_coords(k.data) - base, axis=1).max())
            for k in list(keys.key_blocks)[1:]}


def _simple_pbr(material):
    """Only direct Principled inputs have a portable meaning here."""
    if not material.use_nodes:
        return {}
    surface = next((n.inputs['Surface'] for n in material.node_tree.nodes
                    if n.type == 'OUTPUT_MATERIAL' and n.is_active_output), None)
    if not surface or not surface.is_linked:
        return {}
    bsdf = surface.links[0].from_node
    if bsdf.type != 'BSDF_PRINCIPLED':
        return {}
    props = {}
    for name in ('Base Color', 'Metallic', 'Roughness'):
        inp = bsdf.inputs[name]
        if not inp.is_linked:
            value = inp.default_value
            props[name] = list(value[:3]) if name == 'Base Color' else [value]
        elif name == 'Base Color':
            node = inp.links[0].from_node
            if node.type == 'TEX_IMAGE':
                if not node.image or min(node.image.size) < 1:
                    raise ValueError(f"{material.name}: missing base color image")
                props['image_size'] = list(node.image.size)
    return props


def _dynamic(obj):
    while obj:
        if obj.animation_data or obj.constraints or obj.parent_type == 'BONE':
            return True
        obj = obj.parent
    return False


def _inventory(scene):
    bpy.context.view_layer.update()
    graph = bpy.context.evaluated_depsgraph_get()
    meshes, actions, pbr = {}, {}, {}
    for obj in scene.objects:
        if obj.type not in ('MESH', 'EMPTY', 'ARMATURE'):
            continue
        if _clips(obj):
            actions[obj.name] = _clips(obj)
        if obj.type != 'MESH':
            continue
        evaluated = obj.evaluated_get(graph)
        mesh = evaluated.data
        if not len(mesh.polygons):
            continue
        arm = next((m.object for m in obj.modifiers if m.type == 'ARMATURE' and m.object), None)
        if _clips(obj.data.shape_keys):
            actions[obj.name + '/morph'] = _clips(obj.data.shape_keys)
        mesh.calc_loop_triangles()
        # Ignore unused slots, but preserve triangles which had no material.
        counts = Counter(t.material_index for t in mesh.loop_triangles)
        assigned = Counter()
        for i, slot in enumerate(evaluated.material_slots):
            if counts[i] and slot.material:
                name = slot.material.name
                assigned[name] += counts.pop(i)
                if name not in pbr:
                    pbr[name] = _simple_pbr(slot.material)
        meshes[obj.name] = dict(
            dimensions=list(evaluated.dimensions),
            world=[list(row) for row in evaluated.matrix_world],
            dynamic=bool(arm or _dynamic(obj) or _clips(obj.data.shape_keys)),
            astra_id=obj.get('astra_id') if isinstance(obj.get('astra_id'), str) else None,
            triangles=len(mesh.loop_triangles),
            uv_layers=len(mesh.uv_layers),
            materials=sorted(assigned), material_triangles=dict(assigned), unassigned=sum(counts.values()),
            shapes=_shape_deltas(obj.data),
            bones=sorted(b.name for b in arm.data.bones) if arm else [],
        )
    return dict(meshes=meshes, actions=actions, pbr=pbr)


def _clip_names(path):
    # Read just the GLB 2.0 JSON chunk. Do not load the texture/binary chunk.
    with path.open("rb") as src:
        magic, version, size, length, kind = struct.unpack("<4sIII4s", src.read(20))
        if (magic, version, size, kind) != (b'glTF', 2, path.stat().st_size, b'JSON') or length > size - 20:
            raise ValueError("Invalid GLB header")
        doc = json.loads(src.read(length))
    return [clip.get('name', '') for clip in doc.get('animations', []) if clip.get('channels')]


def _validate(source, restored, clips):
    errors = []
    if not restored['meshes']:
        errors.append("Empty mesh export")
    for name, original in source['meshes'].items():
        actual = restored['meshes'].get(name)
        if not actual:
            errors.append(f"{name}: missing mesh")
            continue
        for key in ('triangles', 'materials', 'material_triangles', 'unassigned', 'bones', 'astra_id'):
            if original[key] != actual[key]:
                errors.append(f"{name}: {key} differ")
        if actual['uv_layers'] < original['uv_layers']:
            errors.append(f"{name}: missing UV sets")
        # Animated poses and skins may be reset or expressed in armature space.
        if not original['dynamic']:
            for key in ('dimensions', 'world'):
                if not np.allclose(original[key], actual[key], rtol=1e-5, atol=1e-5):
                    errors.append(f"{name}: {key} differ")
        for key, displacement in original['shapes'].items():
            if key not in actual['shapes']:
                errors.append(f"{name}: missing shape {key}")
            elif not original['bones'] and not math.isclose(
                displacement, actual['shapes'][key], rel_tol=1e-4, abs_tol=1e-5
            ):
                errors.append(f"{name}: displacement differs for {key}")
    for material, inputs in source['pbr'].items():
        actual = restored['pbr'].get(material, {})
        for prop, values in inputs.items():
            if prop not in actual or not np.allclose(values, actual[prop], rtol=1e-5, atol=1e-5):
                errors.append(f"{material}: {prop} differs or missing")
    for owner, names in source['actions'].items():
        for name in names:
            if name not in clips:
                errors.append(f"{owner}: missing GLB clip {name}")
        if not restored['actions'].get(owner):
            errors.append(f"{owner}: animation not restored")
    return errors


def export_glb(out):
    """Run last. Reimport clears Blender's in-memory scene, never the saved project."""
    if not bpy.app.background:
        raise RuntimeError("Use a disposable Blender background process")
    final = out / 'scene.glb'
    if final.exists():
        raise FileExistsError(final)
    report = dict(passed=False, baked_subdivision=[], errors=[])

    def write(filename, value):
        (out / filename).write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False),
                                    encoding='utf8')

    try:
        scene = bpy.context.scene
        apply = _prepare(scene, report['baked_subdivision'])
        report['source'] = _inventory(scene)
        with TemporaryDirectory(dir=out) as tmp:
            path = Path(tmp) / final.name
            result = bpy.ops.export_scene.gltf(
                filepath=str(path), export_format='GLB', use_active_scene=True,
                export_apply=apply, export_extras=True, export_morph=True, export_skins=True,
                export_animations=True)
            if 'FINISHED' not in result:
                raise RuntimeError("GLB export failed")
            report['clips'] = _clip_names(path)
            bpy.ops.wm.read_factory_settings(use_empty=True)
            if 'FINISHED' not in bpy.ops.import_scene.gltf(filepath=str(path)):
                raise RuntimeError("GLB import failed")
            scene = bpy.context.scene
            write('roundtrip.json', describe(scene))
            report['restored'] = _inventory(scene)
            report['errors'] = _validate(report['source'], report['restored'], report['clips'])
            if report['errors']:
                raise ValueError("; ".join(report['errors']))
            path.rename(final)
            report['passed'] = True
    except Exception as exc:
        if not report['errors']:
            report['errors'].append(str(exc))
        raise
    finally:
        write('glb-validation.json', report)
