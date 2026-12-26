"""Build one editable city shot in a clean background Blender. See references/city-blender.md."""
import argparse
import hashlib
import json
from math import atan2, ceil, cos, floor, hypot, isfinite, pi, radians, sin, tan
import os
from pathlib import Path
import re
import sys
import tempfile

import bpy
from mathutils import Vector
from mathutils.geometry import delaunay_2d_cdt, tessellate_polygon


def check(value, message):
    if not value:
        raise ValueError(message)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def read(path):
    check(not path.is_symlink() and path.is_file(), f"Missing or linked file: {path}")
    return path.read_bytes()


def shot(root, index):
    check(not (root/"tiles").is_symlink(), "Expected a local tiles directory")
    raw = read(root / "city.json")
    path = root / "checks.json"
    plan_raw = read(root / "plan.json")
    if path.exists() or path.is_symlink():
        hashes = json.loads(read(path))
        check(hashes["plan.json"] == digest(plan_raw) and hashes["city.json"] == digest(raw)
              and hashes["route.json"] == digest(read(root / "route.json")), "Pack metadata changed")
    plan = json.loads(plan_raw)
    city = json.loads(raw)
    check(city["schema"] == "astra-city/1" and plan["schema"] == "astra-flight/1", "Unsupported pack")
    check(digest(raw) == plan["citySha256"], "Plan belongs to another city")
    check(0 <= index < len(plan["steps"]), "Step outside plan")
    step = plan["steps"][index]
    check(.05 <= plan["aspect"] <= 10 and 0 < step["fov"] < 179, "Invalid camera")
    tiles = {t["id"]: t for t in city["tiles"]}
    check(len(tiles) == len(city["tiles"]), "Repeated tile in city")
    jobs = []
    used = set()
    for item in step["visible"]:
        key, lod = item["id"], item["lod"]
        check(re.fullmatch(r"-?[0-9]+_-?[0-9]+", key) and key not in used and key in tiles,
              f"Invalid or repeated tile {key}")
        check(type(lod) is int and 0 <= lod <= 4, "Invalid detail level")
        jobs.append((tiles[key], lod))
        used.add(key)
    check(jobs, "No visible tiles at this step")
    return city, plan["citySha256"], plan["aspect"], step, jobs


def load_tile(root, record):
    name = record["id"]
    raw = read(root / "tiles" / (name + ".json"))
    check(digest(raw) == record["sha256"], "Tile checksum mismatch " + name)
    tile = json.loads(raw)
    check(tile["id"] == name, "Tile name mismatch")
    return tile


def xyz(point):
    x, y, z = point
    check(all(map(isfinite, point)), "Non-finite camera coordinates")
    return Vector((x, -z, y))


def area2(points):
    u, v = points[0]
    return sum((x-u)*(b-v)-(a-u)*(y-v) for (x, y), (a, b) in zip(points, points[1:]+points[:1]))


def polygon(poly, cx=0, cy=0):
    """Blender XY in metres, outer CCW, holes CW. Retain input order within each edge."""
    rings = []
    for i, loop in enumerate([poly["outer"], *poly.get("holes", [])]):
        points = [(x-cx, -z-cy) for x, z in loop]
        signed = area2(points)
        # Overlaying measured sections can create sub-micron sliver holes lost in float32.
        if i and abs(signed) < 2e-8:
            scene = bpy.context.scene
            scene["astra_ignored_slivers"] = scene.get("astra_ignored_slivers", 0) + 1
            continue
        check(abs(signed) > 0 and isfinite(signed), "Degenerate ring")
        if (signed < 0) == (i == 0):
            points.reverse()
        rings.append(points)
    return rings


def cap(rings):
    points = [v for ring in rings for v in ring]
    triangles = tessellate_polygon([[Vector(v) for v in ring] for ring in rings])
    covered = 0.
    faces = []
    for tri in triangles:
        signed = area2([points[i] for i in tri])
        if signed:
            faces.append(tri if signed > 0 else tri[::-1])
            covered += abs(signed)
    expected = sum(area2(ring) for ring in rings)
    if not faces or abs(covered - expected) > 1e-5*expected:
        # A courtyard may touch the outer loop at a corner. A constrained triangulation
        # can share that corner, then discard triangles tagged with any courtyard ID.
        constraints, k = [], 0
        for ring in rings:
            ids = list(range(k, k+len(ring)))
            constraints.append(ids[::-1] if k else ids)
            k += len(ring)
        _, _, tris, src, _, mask = delaunay_2d_cdt([Vector(p) for p in points], [], constraints, 1, 1e-6)
        check(all(src), "Intersecting polygon constraints")
        faces = [tuple(src[i][0] for i in tri) for tri, ids in zip(tris, mask) if ids == [0]]
        areas = [area2([points[k] for k in tri]) for tri in faces]
        check(areas and min(areas) > 0 and abs(sum(areas)-expected) <= 1e-5*expected,
              "Triangulation changed polygon area")
    return points, faces


class Surface:
    """Build meshes directly, without per-feature operators or dependency graph updates."""
    def __init__(self):
        self.vertices, self.faces, self.slot, self.materials = [], [], [], {}

    def face(self, face, mat):
        self.faces.append(face)
        self.slot.append(self.materials.setdefault(mat, len(self.materials)))

    def box(self, lo, hi, mat):
        x, y, z = lo
        u, v, w = hi
        start = len(self.vertices)
        self.vertices.extend((a, b, h) for h in (z, w) for a, b in ((x,y), (u,y), (u,v), (x,v)))
        for indices in ((3,2,1,0), (4,5,6,7), (0,1,5,4), (1,2,6,5), (2,3,7,6), (3,0,4,7)):
            self.face(tuple(start+i for i in indices), mat)

    def shell(self, rings, bottom, top, wall, roof, gable):
        check(isfinite(bottom) and isfinite(top) and top > bottom, "Invalid building heights")
        # Only simple rectangles get a gable. Never bridge a courtyard with a roof.
        gable = gable and len(rings) == 1 and len(rings[0]) == 4
        if gable:
            r = rings[0]
            edges = [Vector(b)-Vector(a) for a, b in zip(r, r[1:]+r[:1])]
            gable = all(abs(e.normalized().dot(edges[i-1].normalized())) < .01 for i, e in enumerate(edges))
            if gable and edges[0].length > edges[1].length:
                rings = [r[1:] + r[:1]]
        points, faces = cap(rings)
        n, start = len(points), len(self.vertices)
        eave = top
        if gable:
            eave -= min(2.4, .19*(top-bottom), .26*(Vector(points[1])-Vector(points[0])).length)
        self.vertices.extend((x,y,z) for z in (bottom, eave) for x,y in points)
        for tri in faces:
            self.face(tuple(start+i for i in reversed(tri)), wall)
            if not gable:
                self.face(tuple(start+n+i for i in tri), roof)
        if gable:
            a = start + n
            for i in (0, 2):
                x, y = (Vector(points[i]) + Vector(points[i+1]))*.5
                self.face((a+i, a+i+1, len(self.vertices)), wall)
                self.vertices.append((x, y, top))
            for patch in ((1, 2, 5, 4), (3, 0, 4, 5)):
                self.face(tuple(a+i for i in patch), roof)
        for ring in rings:
            for k in range(len(ring)):
                i, j = start+k, start+(k+1) % len(ring)
                self.face((i, j, j+n, i+n), wall)
            start += len(ring)
        return eave

    def mesh(self, name):
        mesh = bpy.data.meshes.new(name)
        mesh.from_pydata(self.vertices, [], self.faces)
        for material in self.materials:
            mesh.materials.append(material)
        mesh.polygons.foreach_set("material_index", self.slot)
        mesh.update()
        return mesh


def material(color, roughness=.76, metal=0.):
    value = [int(color[i:i+2], 16)/255 for i in (1, 3, 5)]
    rgb = [v/12.92 if v <= .04045 else ((v+.055)/1.055)**2.4 for v in value]
    mat = bpy.data.materials.new(color)
    mat.use_nodes = True
    mat.diffuse_color = (*rgb, 1)
    node = mat.node_tree.nodes.get("Principled BSDF")
    node.inputs["Base Color"].default_value = mat.diffuse_color
    node.inputs["Roughness"].default_value = roughness
    node.inputs["Metallic"].default_value = metal
    return mat


def bands(mat):
    """Shader-only storey bands for LOD1, attenuated beyond the middle distance."""
    graph = mat.node_tree
    coords = graph.nodes.new("ShaderNodeTexCoord")
    split = graph.nodes.new("ShaderNodeSeparateXYZ")
    combine = graph.nodes.new("ShaderNodeCombineXYZ")
    brick = graph.nodes.new("ShaderNodeTexBrick")
    brick.offset = 0
    brick.inputs["Scale"].default_value = 1
    brick.inputs["Brick Width"].default_value = 3.5
    brick.inputs["Row Height"].default_value = 3.25
    brick.inputs["Mortar Size"].default_value = .51
    brick.inputs["Mortar Smooth"].default_value = .42
    fade = graph.nodes.new("ShaderNodeMapRange")
    for i, n in enumerate((300, 1100, .66, .05), 1):
        fade.inputs[i].default_value = n
    blend = graph.nodes.new("ShaderNodeMixRGB")
    brick.inputs["Mortar"].default_value = blend.inputs[1].default_value = mat.diffuse_color
    brick.inputs["Color1"].default_value = (.09, .18, .22, 1)
    brick.inputs["Color2"].default_value = (.17, .26, .29, 1)
    # X + Y lets both E-W and N-S facades inherit the same pattern.
    horiz = graph.nodes.new("ShaderNodeMath")
    horiz.operation = "ADD"
    graph.links.new(coords.outputs["Object"], split.inputs[0])
    graph.links.new(split.outputs["X"], horiz.inputs[0])
    graph.links.new(split.outputs["Y"], horiz.inputs[1])
    graph.links.new(horiz.outputs[0], combine.inputs["X"])
    graph.links.new(split.outputs["Z"], combine.inputs["Y"])
    graph.links.new(combine.outputs[0], brick.inputs["Vector"])
    graph.links.new(graph.nodes.new("ShaderNodeCameraData").outputs["View Distance"], fade.inputs[0])
    graph.links.new(fade.outputs[0], blend.inputs[0])
    graph.links.new(brick.outputs[0], blend.inputs[2])
    graph.links.new(blend.outputs[0], graph.nodes["Principled BSDF"].inputs["Base Color"])


def ripples(water):
    # World coordinates keep the bump continuous across separately stored water polygons.
    tree = water.node_tree
    noise = tree.nodes.new("ShaderNodeTexNoise")
    bump = tree.nodes.new("ShaderNodeBump")
    noise.inputs["Scale"].default_value = .92
    noise.inputs["Detail"].default_value = 3
    bump.inputs["Strength"].default_value = .28
    bump.inputs["Distance"].default_value = .075
    tree.links.new(tree.nodes.new("ShaderNodeNewGeometry").outputs["Position"], noise.inputs["Vector"])
    tree.links.new(noise.outputs["Fac"], bump.inputs["Height"])
    tree.links.new(bump.outputs["Normal"], tree.nodes["Principled BSDF"].inputs["Normal"])


def window(lod, balcony):
    """One shared bay in normalized X/Z. Y points into the building."""
    m = Surface()
    m.vertices.extend((x, -.045, z) for x, z in ((.12,.23), (.88,.23), (.88,.82), (.12,.82)))
    m.face((0,1,2,3), material("#44687b", .16, .75))
    if lod >= 3:
        trim = material("#ded8ca", .52)
        m.box((.1,-.16,.20), (.9,0,.235), trim)
        m.box((.1,-.10,.81), (.9,0,.845), trim)
        for x in (.1, .86):
            m.box((x,-.1,.23), (x+.04,0,.81), trim)
        if balcony:
            m.box((.055,-.97,.05), (.945,0,.1), trim)
            m.box((.08,-.94,.10), (.92,-.87,.38), material("#72898d", .3, .45))
            m.box((.065,-.96,.38), (.935,-.85,.405), trim)
    if lod == 4:
        metal = material("#576670", .3, .65)
        m.box((.49,-.088,.235), (.51,-.042,.81), metal)
        m.box((.14,-.085,.65), (.86,-.042,.67), metal)
        if balcony:
            for x in (.08,.91):
                m.box((x,-.87,.1), (x+.01,0,.4), metal)
            m.box((.13,-.25,.845), (.87,0,.87), trim)
    return m.mesh(f"Bay {lod} Balcony {balcony}")


def tree():
    m = Surface()
    m.box((-.025,-.025,0), (.025,.025,.55), material("#665141"))
    leaves = material("#507348")
    # Taper the crown above a clear trunk; the same mesh is linked at every planting point.
    base = len(m.vertices)
    for tier, (height, radius) in enumerate(((.3,.11), (.48,.27), (.77,.235), (1.,.054))):
        for i in range(8):
            a = i*pi/4 + tier*.16
            r = radius*(1+.09*sin(19*a))
            m.vertices.append((r*cos(a), r*sin(a), height))
            if tier:
                j = base+(tier-1)*8
                u, v = j+i, j+(i+1)%8
                m.face((u,v,v+8,u+8), leaves)
    m.face(tuple(base+i for i in reversed(range(8))), leaves)
    m.face(tuple(base+24+i for i in range(8)), leaves)
    return m.mesh("Grove")


def link(group, name, data, location=(0,0,0)):
    obj = bpy.data.objects.new(name, data)
    group.objects.link(obj)
    obj.location = location
    return obj


def slabs(polygon, coordinate):
    """Split a convex polygon at integer grid lines, retaining both sides of every cut."""
    lo, hi = min(map(coordinate, polygon)), max(map(coordinate, polygon))
    for k in range(floor(lo)+1, ceil(hi)):
        lower, upper = [], []
        a = polygon[-1]
        for b in polygon:
            da, db = coordinate(a)-k, coordinate(b)-k
            if da*db < 0:
                point = tuple(x + (y-x)*da/(da-db) for x, y in zip(a, b))
                lower.append(point)
                upper.append(point)
            if db <= 0:
                lower.append(b)
            if db >= 0:
                upper.append(b)
            a = b
        if len(lower) >= 3:
            yield lower
        polygon = upper
        if len(polygon) < 3:
            return
    yield polygon


class Landscape:
    def __init__(self, grid):
        self.grid = grid
        if grid:
            self.x0, self.z0, self.step = grid["x0"], grid["z0"], grid["step"]
            self.w, self.h = grid["cols"], grid["rows"]
            self.values = grid["values"]
            check(self.step > 0 and min(self.w, self.h) >= 2 and
                  self.w*self.h == len(self.values), "Bad terrain dimensions")

    def uv(self, p):
        x, y = p
        u, v = (x-self.x0)/self.step, (-y-self.z0)/self.step
        check(-1e-6 <= u <= self.w-1+1e-6 and -1e-6 <= v <= self.h-1+1e-6,
              "Crop roads, water and trees to the elevation grid")
        return max(0, min(self.w-1, u)), max(0, min(self.h-1, v))

    def height(self, u, v):
        i, j = min(floor(u), self.w-2), min(floor(v), self.h-2)
        x, y = u-i, v-j
        k, row, data = i+j*self.w, self.w, self.values
        return (data[k]*max(0, 1-x-y) + data[k+1]*min(x, 1-y) +
                data[k+row]*min(y, 1-x) + data[k+row+1]*max(0, x+y-1))

    def land(self, group, city, jobs, mat):
        if not self.grid:
            self.layer(group, "Ground", city["boundary"], 0, mat)
            return
        # Only build DEM cells in the visible part's bounding rectangle, in strips.
        bounds = [t["bounds"] if "bounds" in t else [t["box"][i] for i in (0, 2, 3, 5)]
                  for t, _ in jobs]
        x1, z1, x2, z2 = [op(p[i] for p in bounds) for i, op in enumerate((min, min, max, max))]
        i0, j0 = max(0, floor((x1-self.x0)/self.step)-1), max(0, floor((z1-self.z0)/self.step)-1)
        i1 = min(self.w-1, ceil((x2-self.x0)/self.step)+1)
        j1 = min(self.h-1, ceil((z2-self.z0)/self.step)+1)
        check(i0 < i1 and j0 < j1, "No terrain below visible tiles")
        width = i1-i0+1
        for start in range(j0, j1, 64):
            m = Surface()
            for j in range(start, min(start+64, j1)+1):
                for i in range(i0, i1+1):
                    k = len(m.vertices)
                    m.vertices.append((self.x0+i*self.step, -self.z0-j*self.step, self.values[j*self.w+i]))
                    if j > start and i > i0:
                        m.face((k-width-1, k-1, k-width), mat)
                        m.face((k-width, k-1, k), mat)
            link(group, "Ground", m.mesh("DEM"))

    def layer(self, group, name, polygons, bias, mat):
        # Split at grid rows, columns and diagonals so long surfaces follow the terrain.
        m = Surface()
        for poly in polygons:
            points, tris = cap(polygon(poly))
            if not self.grid or "elevation" in poly:
                start = len(m.vertices)
                level = poly.get("elevation", 0.) + bias
                check(isfinite(level), "Invalid surface elevation")
                m.vertices.extend((x, y, level) for x, y in points)
                for tri in tris:
                    m.face(tuple(start+k for k in tri), mat)
                continue
            uv = list(map(self.uv, points))
            for tri in tris:
                pieces = ([uv[i] for i in tri],)
                for axis in (lambda p: p[0], lambda p: p[1], lambda p: p[0]+p[1]):
                    pieces = [piece for part in pieces for piece in slabs(part, axis)]
                for piece in pieces:
                    if abs(area2(piece)) < 1e-12:
                        continue
                    start = len(m.vertices)
                    m.vertices.extend((self.x0+x*self.step, -self.z0-y*self.step, self.height(x,y)+bias)
                                      for x,y in piece)
                    m.face(tuple(range(start, len(m.vertices))), mat)
        if m.faces:
            link(group, name, m.mesh(name))


class District:
    def __init__(self, city, jobs, max_windows):
        self.count, self.limit = 0, max_windows
        self.ids, self.modules, self.palette = set(), {}, {}
        self.roof = material("#827b70")
        self.water, self.road = material("#468486", .21, .24), material("#777a7b", .85)
        ripples(self.water)
        self.plant = tree()
        self.landscape = Landscape(city.get("terrain"))
        self.landscape.land(bpy.context.scene.collection, city, jobs, material("#9ea97a", .87))

    def tint(self, color, striped=False):
        key = color, striped
        if key not in self.palette:
            check(re.fullmatch("#[0-9a-fA-F]{6}", color), "Expected #rrggbb")
            self.palette[key] = material(color)
            if striped:
                bands(self.palette[key])
        return self.palette[key]

    def windows(self, group, parent, ring, low, high, levels, lod, style):
        bay = style.get("bay", 3.5)
        check(isfinite(bay) and bay > 0, "Bad facade bay")
        for (x,y), (u,v) in zip(ring, ring[1:]+ring[:1]):
            length = hypot(u-x, v-y)
            if length < 2:
                continue
            cols = 1 if lod == 2 else max(1, int(length/bay))
            self.count += levels * cols
            check(self.count <= self.limit,
                  "Window budget exceeded. Reduce visible detail or review --max-windows.")
            key = (lod, bool(style.get("balconies")) and lod >= 3)
            if key not in self.modules:
                self.modules[key] = window(*key)
            facade = link(group, "Facade " + parent.name, self.modules[key], (x,y,low))
            facade.parent = parent
            facade.rotation_euler.z = atan2(v-y,u-x)
            facade.scale = (length/cols, 1, (high-low)/levels)
            for label, n, offset in (("Bays", cols, (1,0,0)), ("Floors", levels, (0,0,1))):
                if n > 1:
                    mod = facade.modifiers.new(label, "ARRAY")
                    mod.use_relative_offset = False
                    mod.use_constant_offset = True
                    mod.constant_offset_displace = offset
                    mod.count = n
                    check(mod.count == n, "Array exceeds Blender limits")

    def building(self, group, data, lod):
        uid = data["id"]
        check(uid not in self.ids, "Repeated building " + uid)
        self.ids.add(uid)
        if data.get("landmark"):
            lod = min(4, lod+1)
        x, z = zip(*data["outer"])
        cx, cy = .5*(min(x)+max(x)), -.5*(min(z)+max(z))
        body = Surface()
        style = data.get("facade", {})
        # Repeatable placeholders for buildings with no documented colour.
        tones = ("#dbcfbc", "#c1bcb1", "#ced2ce", "#e3dccc", "#afb3ac", "#d9bdab", "#dee2dc")
        wall = data.get("color", tones[int(digest(uid.encode())[:4], 16) % len(tones)])
        total = data["height"]
        floors = data.get("floors") or max(1, round(total/3.25))
        sections = data.get("sections") if lod >= 1 else None
        if not sections:
            low = data.get("clearance", 0)
            for base in data.get("base", []):
                body.shell(polygon(base, cx, cy), 0, low, self.tint(wall), self.roof, False)
            sections = [dict(data, bottom=low, top=total)]
        faces = []
        for part in sections:
            rings = polygon(part, cx, cy)
            low = part["bottom"]
            color = self.tint(part.get("wall", wall), lod == 1)
            roof = part.get("roof", data.get("roof", "flat"))
            cover = self.tint(roof) if roof.startswith("#") else self.roof
            high = body.shell(rings, low, part["top"], color, cover if lod else color,
                              lod > 0 and roof == "gable")
            if lod >= 2 and high-low >= 2:
                levels = max(1, round(floors * (high-low)/total))
                faces.extend((ring,low,high,levels) for ring in rings)
        shell = link(group, data["name"], body.mesh(uid), (cx, cy, data.get("ground", 0)))
        shell["astra_id"] = uid
        shell["astra_lod"] = lod
        shell["astra_evidence"] = json.dumps({k:data[k] for k in ("level", "note", "sourceIds", "evidence")
                                               if k in data}, ensure_ascii=False)
        for ring, low, high, levels in faces:
            self.windows(group, shell, ring, low, high, levels, lod, style)

    def tile(self, tile, lod):
        group = bpy.data.collections.new("Tile " + tile["id"])
        bpy.context.scene.collection.children.link(group)
        self.landscape.layer(group, "Water", tile["water"], .025, self.water)
        self.landscape.layer(group, "Roads", tile["roads"], .06, self.road)
        for b in tile["buildings"]:
            self.building(group, b, lod)
        for i, t in enumerate(tile["trees"]):
            x, y = t["x"], -t["z"]
            height = self.landscape.height(*self.landscape.uv((x,y))) if self.landscape.grid else 0
            obj = link(group, "Tree", self.plant, (x, y, height))
            obj.scale = (t["height"],)*3
            obj.rotation_euler.z = i * 2.39996323


def setup_camera(scene, step, aspect):
    eye, aim = xyz(step["eye"]), xyz(step["target"])
    check((aim-eye).length > 0, "Camera cannot target itself")
    camera = bpy.data.cameras.new("City camera")
    camera.sensor_fit = "VERTICAL"
    camera.lens = camera.sensor_height/(2*tan(radians(step["fov"])*.5))
    camera.clip_start, camera.clip_end = .08, 100000.
    scene.camera = link(scene.collection, "City camera", camera, eye)
    scene.camera.rotation_euler = (aim-eye).to_track_quat('-Z', 'Y').to_euler()
    scene.render.resolution_x, scene.render.resolution_y = 2*round(540*aspect), 1080
    scene.render.resolution_percentage = 100
    scene.render.engine = "CYCLES"
    scene.cycles.samples = 48
    scene.cycles.use_denoising = False
    scene.world = bpy.data.worlds.new("Cool sky")
    scene.world.use_nodes = True
    sky = scene.world.node_tree.nodes.get("Background")
    # Bright horizon with a cooler zenith, including reflected light in the glazing.
    graph = scene.world.node_tree
    direction = graph.nodes.new("ShaderNodeTexCoord")
    split = graph.nodes.new("ShaderNodeSeparateXYZ")
    ramp = graph.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].color = (.95, .94, .92, 1.)
    ramp.color_ramp.elements[1].color = (.23, .54, .92, 1.)
    ramp.color_ramp.elements[1].position = .24
    graph.links.new(direction.outputs["Generated"], split.inputs[0])
    graph.links.new(split.outputs["Z"], ramp.inputs["Fac"])
    graph.links.new(ramp.outputs[0], sky.inputs["Color"])
    sky.inputs["Strength"].default_value = .68
    sun = bpy.data.lights.new("Side light", "SUN")
    sun.energy, sun.angle, sun.color = 3.4, radians(2.6), (1,.83,.63)
    light = link(scene.collection, "Side light", sun, (0,0,200))
    light.rotation_euler = Vector((.7,.5,-.52)).to_track_quat('-Z','Y').to_euler()


def build(root, index, out, max_windows):
    check(bpy.app.background and not bpy.data.filepath, "Use --factory-startup in a new background process")
    check(out.suffix.lower() == ".blend" and not out.exists() and not out.is_symlink(),
          "Use a new .blend destination")
    check(max_windows >= 0, "Window limit must be nonnegative")
    city, signature, aspect, step, jobs = shot(root, index)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.unit_settings.system = "METRIC"
    scene["astra_step"], scene["astra_seconds"] = index, step["time"]
    scene["astra_city_sha256"] = signature
    record = dict(title=city["title"], sources=city["sources"], citySha256=signature,
                  tiles=[meta["id"] for meta, _ in jobs], step=index, view=step)
    bpy.data.texts.new("Astra sources.json").write(json.dumps(record, ensure_ascii=False, indent=2))
    setup_camera(scene, step, aspect)
    area = District(city, jobs, max_windows)
    for meta, lod in jobs:
        area.tile(load_tile(root, meta), lod)
    scene["astra_windows"] = area.count
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as folder:
        path = Path(folder) / "city.blend"
        result = bpy.ops.wm.save_as_mainfile(filepath=str(path), copy=True, compress=True)
        check("FINISHED" in result, "Blender could not save the scene")
        os.link(path, out)
    print(json.dumps(dict(step=index, tiles=len(jobs), buildings=len(area.ids),
                          windows=area.count, bytes=out.stat().st_size)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("pack", type=Path)
    parser.add_argument("--step", type=int, default=0)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--max-windows", type=int, default=100000)
    args = parser.parse_args(sys.argv[sys.argv.index("--")+1:] if "--" in sys.argv else [])
    build(args.pack, args.step, args.out, args.max_windows)
