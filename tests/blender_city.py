"""Run in a clean background Blender. See references/city-blender.md."""
import hashlib
import json
import math
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"scripts"))
from city_blender import build, cap, load_tile, polygon, shot


def store(path, value):
    raw = json.dumps(value).encode()
    path.write_bytes(raw)
    return hashlib.sha256(raw).hexdigest()


def rect(x, y, width, depth):
    return dict(outer=[[x,y], [x+width,y], [x+width,y+depth], [x,y+depth]], holes=[])


def write_pack(folder):
    (folder/"tiles").mkdir()
    source = dict(id="record", ref="Synthetic fixture")
    data = dict(name="Test", level="文字", sourceIds=["record"], note="Test only", height=8, ground=2)
    block = dict(id="hall", **data, **rect(0,0,12,12))
    block["holes"] = [rect(4,4,4,4)["outer"]]
    arch = dict(id="arch", **data, **rect(14,0,10,12), clearance=3, landmark=True,
                base=[rect(14,0,2,12), rect(22,0,2,12)], roof="gable", facade=dict(balconies=True))
    slots = []
    view = []
    for lod in range(5):
        uid = f"{lod-1}_0"
        house = dict(id=f"tower{lod}", **data, **rect(lod*10,18,8,8), sections=[
            dict(**rect(lod*10,18,8,8), bottom=0, top=4),
            dict(**rect(lod*10+1,19,6,6), bottom=4, top=8, wall="#ffffff")])
        tile = dict(id=uid, buildings=[house], trees=[], roads=[], water=[])
        if lod == 3:
            tile["buildings"].extend([block, arch])
            tile["roads"].append(rect(17,0,4,12))
            tile["water"].append(rect(30,0,10,4))
            tile["water"].append(dict(rect(30,6,5,3), elevation=0.))
            tile["trees"].extend(dict(x=x, z=12, height=4) for x in (28,31))
        sha = store(folder/"tiles"/(uid+".json"), tile)
        slots.append(dict(id=uid, sha256=sha, bounds=[0,0,48,30]))
        view.append(dict(id=uid, lod=lod))
    # The prefetch block deliberately has no file on disk.
    slots.append(dict(id="9_9", sha256="0"*64, bounds=[80,80,90,90]))
    ground = dict(x0=0, z0=0, step=10, cols=6, rows=4, values=[2.]*24)
    ground["values"][4] = 3
    city = dict(schema="astra-city/1", title="Synthetic", sources=[source], tiles=slots,
                boundary=[rect(0,0,50,30)], terrain=ground)
    step = dict(eye=[19,3.5,16], target=[19,3.5,2], fov=52, time=1.25, visible=view,
                prefetch=[dict(id="9_9", lod=4)])
    meta = store(folder/"city.json", city)
    plan = dict(schema="astra-flight/1", aspect=16/9, steps=[step], citySha256=meta)
    store(folder/"plan.json", plan)
    return city, plan


def expect_fail(callback, message):
    try:
        callback()
    except ValueError as error:
        assert message in str(error), str(error)
    else:
        raise AssertionError("Unexpected success " + message)


def check_geometry():
    scene = bpy.context.scene
    assert scene["astra_step"] == 0 and scene["astra_seconds"] == 1.25
    assert scene.render.engine == "CYCLES"
    assert scene.render.resolution_x == 1920 and scene.render.resolution_y == 1080
    assert tuple(scene.camera.location) == (19,-16,3.5)
    view = scene.camera.matrix_world.to_quaternion() @ Vector((0,0,-1))
    assert (view-Vector((0,1,0))).length < 1e-5
    assert abs(math.degrees(scene.camera.data.angle_y)-52) < .01
    assert scene["astra_windows"] > 10
    assert len(scene.collection.children) == 5
    assert "Synthetic fixture" in bpy.data.texts["Astra sources.json"].as_string()
    objs = {obj["astra_id"]: obj for obj in scene.objects if "astra_id" in obj}
    assert len(objs) == 7 and objs["arch"]["astra_lod"] == 4
    assert "record" in objs["hall"]["astra_evidence"]
    for i in range(5):
        tower = objs[f"tower{i}"]
        assert tower["astra_lod"] == i
        assert bool(tower.children) == (i >= 2)
    assert len(objs["tower0"].data.vertices) == 8 and len(objs["tower1"].data.vertices) == 16
    assert len({o.data for o in objs["hall"].children}) == 1
    assert len(objs["hall"].children) == 8
    assert any(m.type == "ARRAY" for o in objs["hall"].children for m in o.modifiers)
    assert len(objs["tower4"].children[0].data.vertices) > len(objs["tower3"].children[0].data.vertices)
    trees = [o for o in scene.objects if o.name.startswith("Tree")]
    assert len(trees) == 2 and trees[0].data == trees[1].data
    assert abs(max(v.co.z for v in bpy.data.objects["Water"].data.vertices) - 3.025) < 1e-5
    assert abs(min(v.co.z for v in bpy.data.objects["Water"].data.vertices) - .025) < 1e-5
    assert all(p.normal.z > .5 for p in bpy.data.objects["Ground"].data.polygons)

    def trace(obj, origin, direction=(0,0,-1)):
        return obj.ray_cast(obj.matrix_world.inverted() @ Vector(origin), Vector(direction))

    hall = objs["hall"]
    assert not trace(hall, (6,-6,15))[0]  # Clear sky above the courtyard.
    assert trace(hall, (2,-5,15))[2].z > .99
    assert trace(hall, (6,-6,6), (1,0,0))[2].x < -.99
    assert not trace(objs["arch"], (19,-14,3.5), (0,1,0))[0]
    assert trace(objs["arch"], (15,-14,3.5), (0,1,0))[0]
    assert trace(objs["arch"], (19,-14,6), (0,1,0))[0]
    assert abs(max(v.co.z for v in objs["arch"].data.vertices)-8) < 1e-5


with TemporaryDirectory() as temp:
    root = Path(temp)
    city, plan = write_pack(root)
    out = root/"result.blend"
    expect_fail(lambda: shot(root, -1), "Step outside")
    expect_fail(lambda: load_tile(root, dict(id="-1_0", sha256="bad")), "checksum")
    store(root/"plan.json", dict(plan, citySha256="stale"))
    expect_fail(lambda: shot(root, 0), "another city")
    store(root/"plan.json", plan)
    path = root/"plan.json"
    store(root/"checks.json", {"city.json":plan["citySha256"],
                               "plan.json":hashlib.sha256(path.read_bytes()).hexdigest(),
                               "route.json":store(root/"route.json", {})})
    store(path, dict(plan, aspect=1.0))
    expect_fail(lambda: shot(root, 0), "Pack metadata changed")
    store(path, plan)
    # A mapped courtyard can touch a corner. Verify the triangle area after conversion.
    corner = rect(0,0,10,10)
    corner["holes"].append([[0,0], [3,1], [1,3]])
    points, faces = cap(polygon(corner))
    area = 0.
    for a,b,c in faces:
        x, y, z = [Vector(points[i]) for i in (a,b,c)]
        area += .5*(y-x).cross(z-x)
    assert abs(area - 96) < .001
    for reverse in [False, True]:
        poly = rect(1,1,5,5)
        poly["holes"].append(rect(2,2,2,2)["outer"])
        if reverse:
            poly["outer"].reverse()
        assert len(cap(polygon(poly))[1]) == 8
    expect_fail(lambda: build(root, 0, out, 0), "Window budget")
    assert not out.exists()
    build(root, 0, out, 5000)
    expect_fail(lambda: build(root, 0, out, 5000), "new .blend")
    bpy.ops.wm.open_mainfile(filepath=str(out), load_ui=False, use_scripts=False)
    check_geometry()
    print("PASS city camera, selected tiles, DEM, section LOD, instances, courtyard and passage")
