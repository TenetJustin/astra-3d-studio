"""Check physical material scale, per-instance edits, tabletop placement and recovery."""
import json
from pathlib import Path
import sys
import tempfile

import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import astra_edits
import finish
import geometry


def reject(func, *args):
    try:
        func(*args)
    except ValueError:
        return
    raise AssertionError(f"Expected rejection of {func.__name__}")


def lowest(obj):
    evaluated = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
    return min((evaluated.matrix_world @ v.co).z for v in evaluated.data.vertices)


def main():
    assert bpy.app.background and not bpy.data.filepath
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    profile = json.loads((ROOT / "assets/geometry.json").read_text())
    subject = geometry.build(profile)
    reject(finish.studio, scene, subject)
    geometry.studio(scene, profile["profile_mm"])
    other = subject.copy()
    scene.collection.objects.link(other)
    old = other.material_slots[0].material
    for params in (("clay", (0, 0, 0)), ("stone", (0, 0, 0), 0), ("metal", (.5, 1, 2))):
        reject(finish.surface, *params)
    reject(finish.set_surface, subject, -1, "glaze", (.1, .2, .3))
    subject.scale.z = 1.5
    bpy.context.view_layer.update()
    reject(finish.set_surface, subject, 0, "glaze", (.1, .2, .3))
    subject.scale = (2, 2, 2)
    subject.location.z = .15
    bpy.context.view_layer.update()
    original_view = scene.camera.matrix_world.copy()
    original = astra_edits.geometry_digest(subject, bpy.context.evaluated_depsgraph_get())
    finish.dress(scene, subject)
    reject(finish.studio, scene, subject)
    bpy.context.view_layer.update()
    assert scene.camera.matrix_world == original_view
    assert other.material_slots[0].material == old
    assert subject.material_slots[0].material != old
    assert subject.data == other.data
    assert len([o for o in scene.objects if o.type == "LIGHT" and not o.hide_render]) == 4
    assert abs(lowest(subject) - lowest(scene.objects["Sweep"])) < 1e-6
    assert astra_edits.geometry_digest(subject, bpy.context.evaluated_depsgraph_get()) == original
    with tempfile.TemporaryDirectory() as tmp:
        path = str(Path(tmp) / "product.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path, copy=True)
        bpy.ops.wm.open_mainfile(filepath=path, load_ui=False, use_scripts=False)
        scene = bpy.context.scene
        slots = scene.objects["Vase"].material_slots
        for i, slot in enumerate(slots):
            assert slot.link == "OBJECT"
            nodes = slot.material.node_tree.nodes
            bsdf = next(n for n in nodes if n.type == "BSDF_PRINCIPLED").inputs
            for key in ("Normal", "Base Color", "Roughness" if i else "Coat Roughness"):
                assert bsdf[key].is_linked
            if i == 0:
                assert bsdf["Coat Normal"].is_linked
                unit = next(n for n in nodes if n.label.startswith("Pigment flow"))
                assert abs(unit.inputs["Scale"].default_value - 2000/12) < .0001
    # Reproduce the exposed upper-right corner found in the oblique review shot.
    from mathutils import Vector
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene=bpy.context.scene
    vase=geometry.build(profile)
    geometry.studio(scene,profile['profile_mm'])
    bpy.context.view_layer.update()
    finish.dress(scene,vase)
    scene.camera.location=Vector((-.24,-.36,.27))
    scene.camera.rotation_euler=(Vector((0,0,.088))-scene.camera.location).to_track_quat('-Z','Y').to_euler()
    bpy.context.view_layer.update()
    finish.verify_backdrop(scene,scene.camera)
    scene.objects['Sweep'].hide_render=True
    bpy.context.view_layer.update()
    reject(finish.verify_backdrop,scene,scene.camera)
    print("PASS studio surface isolation, metric texture scale, contacts, camera, evaluated mesh and re-open")


if __name__ == "__main__":
    main()
