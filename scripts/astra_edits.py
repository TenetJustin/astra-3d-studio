"""Declarative Blender edits. No evaluation of user-supplied RNA paths or expressions."""
from array import array
import hashlib
import json
import math

import bpy


# Keep the bounds small enough for interactive edits. Heavier jobs need their own budget.
MODIFIERS = {
    "BEVEL": {"width": (float, 0, None), "segments": (int, 1, 64),
              "profile": (float, 0, 1)},
    "SUBSURF": {"levels": (int, 0, 6), "render_levels": (int, 0, 6)},
    "SOLIDIFY": {"thickness": (float, None, None), "offset": (float, -1, 1)},
    "ARRAY": {"count": (int, 1, 10000)},
    "SMOOTH": {"factor": (float, -10, 10), "iterations": (int, 1, 100)},
    "DISPLACE": {"strength": (float, None, None), "mid_level": (float, 0, 1)},
}
DATA = {
    "CAMERA": {"lens": (float, 1, 5000), "ortho_scale": (float, 0.0001, None)},
    "LIGHT": {"energy": (float, 0, None)},
    "CURVE": {"bevel_depth": (float, 0, None), "bevel_resolution": (int, 0, 16),
              "extrude": (float, 0, None), "resolution_u": (int, 1, 1024)},
}


def mapping(value, label):
    if not isinstance(value, dict) or not value or not all(k.strip() for k in value):
        raise ValueError(f"Expected nonempty {label} map")
    return value


def unique(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("Duplicate patch key: " + key)
        obj[key] = value
    return obj


def number(value, kind=float, low=None, high=None):
    types = (int, float) if kind is float else (kind,)
    if (type(value) not in types or not math.isfinite(value)
            or low is not None and value < low or high is not None and value > high):
        raise ValueError(f"Expected finite {kind.__name__} in [{low}, {high}], got {value!r}")
    return kind(value)


def vector(value, low=None, high=None):
    if not isinstance(value, list) or len(value) != 3:
        raise ValueError("Expected three numbers")
    return [number(x, float, low, high) for x in value]


def identifier(obj):
    uid = obj.get("astra_id")
    return uid if isinstance(uid, str) and uid.strip() else None


def resolve(scene, path, by_id, allowed):
    data = mapping(json.loads(path.read_text(encoding="utf-8-sig"),
                              object_pairs_hook=unique), "object")
    index = {}
    for obj in scene.objects:
        key = identifier(obj) if by_id else obj.name
        if key is not None:
            if key in index:
                raise ValueError(f"Ambiguous object identifier: {key}")
            index[key] = obj.name
    unknown = (set(data) | set(allowed)) - index.keys()
    if unknown:
        raise ValueError(f"Unknown object identifiers: {sorted(unknown)}")
    return {index[k]: v for k, v in data.items()}, {index[k] for k in allowed}


def sockets(mod):
    if mod.type != "NODES" or not mod.node_group:
        return {}
    group = mod.node_group
    if not hasattr(group, "interface"):
        return {}
    return {item.identifier: item for item in group.interface.items_tree
            if item.item_type == 'SOCKET' and item.in_out == 'INPUT'
            and item.socket_type in {'NodeSocketFloat', 'NodeSocketInt', 'NodeSocketBool'}
            and item.identifier in mod}


def controls(obj):
    """Only expose editable fields. Names are informational, socket identifiers are stable."""
    result = {}
    for mod in obj.modifiers:
        if mod.type in MODIFIERS:
            result.setdefault("modifiers", {})[mod.name] = {
                key: getattr(mod, key) for key in MODIFIERS[mod.type]}
        inputs = sockets(mod)
        if inputs:
            result.setdefault("nodes", {})[mod.name] = {
                key: dict(name=item.name, value=mod[key], type=item.socket_type)
                for key, item in inputs.items()}
    if obj.type in DATA:
        result["data"] = {key: getattr(obj.data, key) for key in DATA[obj.type]}
    if obj.type == 'LIGHT':
        result["data"]["color"] = list(obj.data.color)
    keys = getattr(obj.data, "shape_keys", None)
    if keys:
        result["shape_keys"] = {k.name: k.value for k in keys.key_blocks[1:]}
    if obj.type == "ARMATURE" and obj.pose:
        result["pose"] = {b.name: [list(row) for row in b.matrix_basis] for b in obj.pose.bones}
    return result


def geometry_digest(obj, depsgraph):
    """Include evaluated vertex motion even if bounds and polygon counts don't change."""
    evaluated = obj.evaluated_get(depsgraph)
    mesh = evaluated.data
    if not isinstance(mesh, bpy.types.Mesh):
        return None
    digest = hashlib.sha256()
    for seq, prop, width, code in ((mesh.vertices, 'co', 3, 'f'),
                                   (mesh.loops, 'vertex_index', 1, 'i'),
                                   (mesh.polygons, 'loop_start', 1, 'i'),
                                   (mesh.polygons, 'material_index', 1, 'i')):
        buf = array(code, [0]) * (len(seq) * width)
        seq.foreach_get(prop, buf)
        digest.update(len(seq).to_bytes(8, 'little'))
        digest.update(buf)
    return digest.hexdigest()


def write_properties(target, values, limits):
    for name, value in mapping(values, "parameter").items():
        if name not in limits:
            raise ValueError(f"Unsupported parameter: {name}")
        checked = number(value, *limits[name])
        setattr(target, name, checked)
        if not math.isclose(getattr(target, name), checked, rel_tol=1e-6, abs_tol=1e-8):
            raise ValueError(f"Blender clamped {name} to {getattr(target, name)}")


def edit_nodes(obj, edits):
    for mod_name, values in mapping(edits, "nodes").items():
        mod = obj.modifiers[mod_name]
        editable = sockets(mod)
        for key, raw in mapping(values, "socket").items():
            item = editable.get(key)
            if not item or mod.get(key + "_use_attribute"):
                raise ValueError("Expected direct numeric/boolean socket identifier: " + key)
            kind = {"NodeSocketBool": bool, "NodeSocketFloat": float,
                    "NodeSocketInt": int}[item.socket_type]
            mod[key] = number(raw, kind, getattr(item, "min_value", None),
                              getattr(item, "max_value", None))
    obj.update_tag()


def edit_material(obj, values):
    names = {"color": "Base Color", "roughness": "Roughness", "metallic": "Metallic"}
    keys = mapping(values, "material").keys()
    if obj.type != 'MESH' or not keys & names.keys() or keys - names.keys() - {'slot'}:
        raise ValueError("Expected simple mesh material")
    index = number(values.get('slot', 0), int, 0, len(obj.material_slots)-1)
    slot = obj.material_slots[index]
    if not slot.material or not slot.material.use_nodes:
        raise ValueError("Expected a node material")
    mat = slot.material.copy()
    sinks = [n for n in mat.node_tree.nodes if n.type == 'OUTPUT_MATERIAL' and n.is_active_output]
    if len(sinks) != 1 or not sinks[0].inputs['Surface'].is_linked:
        raise ValueError("Check material outputs")
    bsdf = sinks[0].inputs['Surface'].links[0].from_node
    if bsdf.type != 'BSDF_PRINCIPLED':
        raise ValueError("Inspect shader graph manually")
    for key in keys & names.keys():
        inp = bsdf.inputs[names[key]]
        if inp.is_linked:
            raise ValueError("Linked input, edit upstream node explicitly")
        if key == 'color':
            inp.default_value = vector(values[key], 0, 1) + [inp.default_value[3]]
        else:
            inp.default_value = number(values[key], float, 0, 1)
    slot.link = 'OBJECT'
    slot.material = mat


def transform(target, fields):
    if 'location' in fields:
        target.location = vector(fields['location'])
    if 'scale' in fields:
        target.scale = vector(fields['scale'], 0.000001)
    if 'rotation_deg' in fields:
        if target.rotation_mode in {'QUATERNION', 'AXIS_ANGLE'}:
            raise ValueError("Set Euler angles only for a target in Euler rotation mode")
        target.rotation_euler = [math.radians(v) for v in vector(fields['rotation_deg'])]


def apply(obj, edit, shared_scenes=False):
    transforms = {"location", "scale", "rotation_deg"}
    supported = transforms | {"material", "data", "modifiers", "shape_keys", "nodes", "pose"}
    if obj.library or set(mapping(edit, "edit")) - supported:
        raise ValueError("Check editable object and patch keys: " + obj.name)
    if not shared_scenes and len(obj.users_scene) > 1:
        raise ValueError(f"{obj.name} belongs to multiple scenes, isolate it or confirm --shared-scenes")
    transform(obj, edit)
    if "material" in edit:
        edit_material(obj, edit["material"])
    if "modifiers" in edit:
        for name, values in mapping(edit["modifiers"], "modifiers").items():
            mod = obj.modifiers[name]
            write_properties(mod, values, MODIFIERS.get(mod.type, {}))
    if "nodes" in edit:
        edit_nodes(obj, edit["nodes"])
    if "pose" in edit:
        for name, values in mapping(edit["pose"], "pose").items():
            if not obj.pose or set(mapping(values, "bone")) - transforms:
                raise ValueError("Expected pose bone transforms")
            transform(obj.pose.bones[name], values)
    if "shape_keys" in edit or "data" in edit:
        if not obj.data or obj.data.library or obj.data.users > 1:
            raise ValueError("Shared or linked data, isolate the intended instance first")
    if "shape_keys" in edit:
        keys = getattr(obj.data, "shape_keys", None)
        if not keys or not keys.use_relative:
            raise ValueError("Expected relative shape keys")
        for name, value in mapping(edit["shape_keys"], "shape keys").items():
            block = keys.key_blocks[name]
            if block == keys.reference_key or block.mute:
                raise ValueError("Cannot set the basis or a muted shape key")
            block.value = number(value, float, block.slider_min, block.slider_max)
    if "data" in edit:
        values = mapping(edit["data"], "data").copy()
        if obj.type == "LIGHT" and "color" in values:
            obj.data.color = vector(values.pop("color"), 0, 1)
        if values:
            write_properties(obj.data, values, DATA.get(obj.type, {}))


def verify_applied(obj, edit):
    """Read back after a frame refresh. Animated properties may undo assignments."""
    def check(label, actual, expected):
        if isinstance(expected, (tuple, list)):
            if len(expected) != len(actual):
                raise ValueError(f"{obj.name}: wrong size for {label}")
            for a, b in zip(actual, expected):
                check(label, a, b)
        elif not math.isclose(actual, expected, rel_tol=1e-6, abs_tol=1e-7):
            raise ValueError(f"{obj.name}: {label} reset to {actual}, expected {expected}. "
                             "Inspect actions, drivers and limits before saving.")

    def transforms(target, fields):
        for attr in ("location", "scale"):
            if attr in fields:
                check(attr, getattr(target, attr), fields[attr])
        if "rotation_deg" in fields:
            check("rotation_deg", target.rotation_euler, list(map(math.radians, fields["rotation_deg"])))

    transforms(obj, edit)
    for name, values in edit.get("pose", {}).items():
        transforms(obj.pose.bones[name], values)
    for name, value in edit.get("shape_keys", {}).items():
        check(name, obj.data.shape_keys.key_blocks[name].value, value)
    for key, value in edit.get("data", {}).items():
        check(key, getattr(obj.data, key), value)
    for name, values in edit.get("modifiers", {}).items():
        for key, value in values.items():
            check(name + "." + key, getattr(obj.modifiers[name], key), value)
    for name, values in edit.get("nodes", {}).items():
        for key, value in values.items():
            check(name + "." + key, obj.modifiers[name][key], value)
    if "material" in edit:
        values = edit["material"]
        mat = obj.material_slots[values.get("slot", 0)].material
        sink = next(n for n in mat.node_tree.nodes if n.type == "OUTPUT_MATERIAL" and n.is_active_output)
        bsdf = sink.inputs["Surface"].links[0].from_node
        for key, socket in (("color", "Base Color"), ("roughness", "Roughness"), ("metallic", "Metallic")):
            if key in values:
                actual = bsdf.inputs[socket].default_value
                check(key, actual[:3] if key == "color" else actual, values[key])
