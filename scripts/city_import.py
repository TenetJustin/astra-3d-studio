#!/usr/bin/env python3
"""Convert a local GeoJSON, OSM XML or OpenCities extract into Astra's metric site.json."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sys
import tempfile
import xml.etree.ElementTree as ET

from check_site import audit, require, unique_pairs

try:
    from shapely import make_valid, remove_repeated_points
    from shapely.errors import GEOSException
    from shapely.geometry import LineString, Point, Polygon, box
    from shapely.ops import polygonize_full, unary_union
except ImportError:
    sys.exit("city_import.py 需要 Shapely 2.x")

OSM = "https://www.openstreetmap.org/copyright"
OC = "https://github.com/william-wei-zhu/opencities"
DEGREE = 111320.0


def read(path):
    with path.open(encoding="utf-8-sig") as f:
        return json.load(f, object_pairs_hook=unique_pairs,
                         parse_constant=lambda s: require(False, f"无效数值 {s}"))


def numeric(x):
    require(type(x) in (int, float) and math.isfinite(x), "坐标或尺寸必须为有限数值")
    return float(x)


def coord(xy):
    x, y = map(numeric, xy[:2])
    require(abs(x) <= 180 and abs(y) <= 85, f"需要局部 WGS84 经度纬度，收到 {xy}")
    return x, y


def length(value):
    match = re.fullmatch(r"\s*([0-9]+(?:\.[0-9]+)?)\s*(m|ft|')?\s*", str(value), re.I)
    if not match:
        return None
    v = numeric(float(match[1]))
    return (v * .3048 if (match[2] or "").lower() in ("ft", "'") else v) or None


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024*1024), b""):
            h.update(block)
    return dict(name=path.name, sha256=h.hexdigest())


def stable(value):
    return hashlib.sha256(json.dumps(value, separators=(',', ':')).encode()).hexdigest()[:20]


def polygons(geom):
    if geom.is_empty:
        return
    if geom.geom_type == "Polygon":
        if geom.area > 0:
            yield geom
    elif hasattr(geom, "geoms"):
        for sub in geom.geoms:
            yield from polygons(sub)


def rings(p, stats):
    def ring(r):
        return [[x, z] for x, z in list(r.coords)[:-1]]
    # Overlay can leave machine-epsilon slivers that collapse to lines in float32.
    holes = []
    for h in p.interiors:
        if Polygon(h).area <= 1e-8:
            stats["submillimetreHolesDropped"] += 1
        else:
            holes.append(ring(h))
    return dict(outer=ring(p.exterior), holes=holes)


def kind(tags):
    k = str(tags.get("kind") or tags.get("layer") or "").lower()
    if tags.get("building") not in (None, False, "no") or k in ("building", "buildings"):
        return "buildings"
    if tags.get("natural") == "water" or k == "water" or tags.get("waterway") == "riverbank":
        return "water"
    if tags.get("highway") or k in ("road", "roads"):
        return "roads"
    if tags.get("natural") == "tree" or k in ("tree", "trees"):
        return "trees"
    return None


class City:
    def __init__(self, args, origin, name, mode):
        self.args = args
        self.origin = coord(args.origin or origin)
        self.scale = DEGREE * math.cos(math.radians(self.origin[1]))
        self.stats = Counter()
        self.clip = box(*args.bounds) if args.bounds else None
        self.extent = list(args.bounds) if args.bounds else None
        self.data = dict(title=args.title or name, unit="m", origin=list(self.origin),
                         buildings=[], boundary=[], water=[], roads=[], trees=[], sources=[],
                         importReport=dict(format=mode, projection="local-equirectangular",
                                           metersPerDegree=[self.scale, DEGREE],
                                           requestedBounds=args.bounds, counts=self.stats))
        self.refs = []
        self.ids = set()
        if mode in ("osm", "opencities"):
            self.refs.append(self.credit("© OpenStreetMap contributors", OSM, "ODbL-1.0"))
        if mode == "opencities":
            self.refs.append(self.credit("OpenCities", OC, "ODbL-1.0"))
        self.refs.append(self.credit(name, args.source or args.input.resolve().name,
                                     args.license or ("unknown" if mode == "geojson" else "ODbL-1.0")))

    def credit(self, name, ref, license_):
        key = "src-" + stable([name, ref, license_])
        if not any(row["id"] == key for row in self.data["sources"]):
            self.data["sources"].append(dict(id=key, name=name, ref=ref, license=license_))
        return key

    def project(self, pos):
        lon, lat = coord(pos)
        require(abs(lon - self.origin[0]) <= 180, "跨日期变更线时请先拆分并预投影")
        return (lon - self.origin[0])*self.scale, (self.origin[1] - lat)*DEGREE

    def include(self, obj):
        a, b, c, d = obj.bounds
        if self.extent:
            x, z, u, v = self.extent
            self.extent = [min(x, a), min(z, b), max(u, c), max(v, d)]
        else:
            self.extent = [a, b, c, d]

    def clean(self, obj):
        if not obj.is_valid:
            require(self.args.repair or self.data["importReport"]["format"] == "opencities",
                    "无效多边形，请修复或使用 --repair 并复核拆分结果")
            self.stats["repaired"] += 1
            obj = make_valid(obj)
        result = [remove_repeated_points(p) for p in polygons(obj)]
        if not result:
            self.stats["collapsed"] += 1
        return result

    def surface(self, layer, geom, **metadata):
        if self.clip:
            geom = geom.intersection(self.clip)
        for p in polygons(geom):
            self.include(p)
            self.data[layer].append({**rings(remove_repeated_points(p), self.stats), **metadata})

    def road(self, line, tags):
        width = length(tags.get("width"))
        if not width:
            width = 2 if tags.get("highway") in ("path", "footway", "steps") else self.args.road_width
            self.stats["assumedRoadWidths"] += 1
        if not self.clip or line.distance(self.clip) <= width/2:
            self.surface("roads", line.buffer(width/2, cap_style=2, join_style=3))

    def tree(self, pos, tags):
        p = Point(self.project(pos))
        if not self.clip or self.clip.covers(p):
            height = length(tags.get("height"))
            if not height:
                self.stats["assumedTreeHeights"] += 1
            self.data["trees"].append(dict(x=p.x, z=p.y, height=height or 6))
            self.include(p)

    def build(self, uid, geom, tags, refs=None, sections=None):
        refs = refs or self.refs
        shapes = sorted(polygons(geom), key=lambda p: (-p.area, p.bounds))
        for i, shape in enumerate(shapes):
            if self.clip and not self.clip.intersects(shape):
                continue
            key = uid if i == 0 else f"{uid}~{i+1}"
            require(key and key not in self.ids, f"建筑编号不唯一 {key}")
            self.ids.add(key)
            entry = rings(shape, self.stats)
            floors = tags.get("building:levels", tags.get("floors"))
            if re.fullmatch(r"[0-9]+", str(floors)) and 0 < int(floors) <= 500:
                entry["floors"] = int(floors)
            recorded = length(tags.get("height"))
            if sections:
                selected = [(p, row) for p, row in sections if shape.covers(p.representative_point())]
                require(selected, "分段投影失败")
                entry["sections"] = [dict(**rings(p, self.stats), **row) for p, row in selected]
                height = max(row['top'] for _, row in selected)
                method = "sections"
            elif recorded:
                height, method = recorded, "record"
            elif tags.get("_sceneHeight"):
                height, method = tags["_sceneHeight"], "scene"
            elif "floors" in entry:
                height, method = entry["floors"] * self.args.floor_height, "floors"
            else:
                height, method = self.args.default_height, "estimate"
            note = {"record": "资料标高，未实测", "sections": "分段顶高，分段可能含估计",
                    "scene": "场景高度，原始精度未确认", "floors": f"层数乘 {self.args.floor_height} 米",
                    "estimate": "缺少高度，使用默认值"}[method]
            if tags.get("notes"):
                note += "。"+str(tags["notes"])
            self.stats[method] += 1
            entry.update(id=key, name=str(tags.get("name") or key), height=height, note=note,
                         sourceIds=refs, level="文字" if method == "record" else "待核",
                         evidence=dict(height=dict(method=method, sourceIds=refs),
                                       outline=dict(method="map", sourceIds=refs)))
            if sections:
                entry["evidence"]["sections"] = dict(method="sections", sourceIds=refs)
            if "floors" in entry:
                entry["evidence"]["floors"] = dict(method="record", sourceIds=refs)
            if tags.get("_landmark") is True:
                entry["landmark"] = True
            self.include(shape)
            self.data["buildings"].append(entry)

    def feature(self, uid, layer, tags, geom):
        if layer == "buildings":
            self.build(uid, geom, tags)
        else:
            self.surface(layer, geom)

    def finish(self):
        require(self.extent and any(self.data[k] for k in ("buildings", "trees", "water", "roads")),
                "没有可导入的要素，请检查范围、类型和坐标")
        region = box(*self.extent)
        if not self.clip or not region.area:
            region = region.buffer(5, join_style=2)
        self.data['boundary'] = [rings(region, self.stats)]
        self.data['buildings'].sort(key=lambda b: b["id"])
        audit(self.data)
        return self.data


def geojson(args, doc):
    require(doc.get("type") in ("FeatureCollection", "Feature"), "需要 GeoJSON Feature 或 FeatureCollection")
    features = doc['features'] if doc['type'] == 'FeatureCollection' else [doc]
    require(not doc.get("crs"), "请先转为 RFC 7946 WGS84 GeoJSON，删除旧 CRS 标签")
    items = []
    for feat in features:
        require(feat["type"] == "Feature" and not feat.get("crs"), "无效 Feature 或坐标系")
        tags = feat.get("properties") or {}
        geom = feat.get("geometry")
        layer = kind(tags)
        if not layer and geom and geom["type"] in ("Polygon", "MultiPolygon") and not any(
                k in tags for k in ("kind", "layer", "landuse", "natural", "building")):
            layer = "buildings" if args.buildings_only else None
        if not layer or not geom:
            continue
        require(not geom.get("crs"), "请移除旧 CRS 并转换至 WGS84")
        uid = feat.get("id", tags.get("id"))
        items.append((str(uid) if uid is not None else "g-" + stable(geom["coordinates"]), layer, tags, geom))
    require(items, "未找到支持的要素，纯建筑文件可加 --buildings-only")
    first = items[0][-1]["coordinates"]
    while isinstance(first[0], list):
        first = first[0]
    city = City(args, first, args.input.stem, "geojson")
    city.stats["ignoredFeatures"] = len(features)-len(items)
    for uid, layer, tags, geom in items:
        t, points = geom["type"], geom["coordinates"]
        if layer == "trees" and t == "Point":
            city.tree(points, tags)
        elif layer == "roads" and t in ("LineString", "MultiLineString"):
            for line in [points] if t == "LineString" else points:
                city.road(LineString(map(city.project, line)), tags)
        else:
            require(t in ("Polygon", "MultiPolygon") and layer != "trees", f"不支持 {layer} 的几何 {t}")
            shapes = []
            for rings_ in [points] if t == "Polygon" else points:
                require(all(len(r) >= 4 and r[0] == r[-1] for r in rings_), f"{uid} 有未闭合的环")
                shell, *holes = [[city.project(p) for p in r] for r in rings_]
                shapes.extend(city.clean(Polygon(shell, holes)))
            city.feature(uid, layer, tags, unary_union(shapes))
    return city


def xml_rows(path, wanted):
    # Three bounded passes. Do not hold the XML tree or unrelated node records.
    with path.open("rb") as f:
        parser = ET.iterparse(f, events=("start", "end"))
        _, root = next(parser)
        require(root.tag == "osm", "需要普通 OSM XML")
        for event, obj in parser:
            if event == "end" and obj.tag in ("node", "way", "relation"):
                if obj.tag == wanted:
                    tags = {t.attrib["k"]: t.attrib["v"] for t in obj.findall("tag")}
                    yield obj.attrib["id"], obj, tags
                root.clear()


def osm(args):
    relations, members, ways, needed = [], set(), {}, set()
    for uid, obj, tags in xml_rows(args.input, "relation"):
        if tags.get("type") != "multipolygon" or kind(tags) not in ("water", "buildings", "roads"):
            continue
        rings_ = defaultdict(list)
        for m in obj.findall("member"):
            role = m.get("role") or "outer"
            if role in ("outer", "inner"):
                require(m.get("type") == "way", "不支持嵌套关系，请先展开")
                rings_[role].append(m.attrib["ref"])
                members.add(m.attrib["ref"])
        relations.append(("r"+uid, rings_, tags))
    for uid, obj, tags in xml_rows(args.input, "way"):
        if uid in members or kind(tags) in ("buildings", "water", "roads"):
            nodes = [n.attrib["ref"] for n in obj.findall("nd")]
            needed.update(nodes)
            ways[uid] = (nodes, tags)
    city = None
    points = {}
    for uid, obj, tags in xml_rows(args.input, "node"):
        if uid not in needed and kind(tags) != "trees":
            continue
        pos = (float(obj.attrib["lon"]), float(obj.attrib["lat"]))
        if city is None:
            city = City(args, pos, args.input.stem, "osm")
        if uid in needed:
            points[uid] = city.project(pos)
        if kind(tags) == "trees":
            city.tree(pos, tags)
    require(city is not None and members <= ways.keys() and needed <= points.keys(),
            "OSM 要素为空或缺失成员，请保留完整 way 和 relation")
    for uid, (ids, tags) in ways.items():
        if uid in members:
            continue
        path = [points[n] for n in ids]
        if kind(tags) == "roads" and tags.get("area") != "yes":
            city.road(LineString(path), tags)
        else:
            require(len(ids) >= 4 and ids[0] == ids[-1], f"w{uid} 没有闭合")
            city.feature("w"+uid, kind(tags), tags, unary_union(city.clean(Polygon(path))))
    for uid, groups, tags in relations:
        def joined(role):
            paths = [[points[n] for n in ways[w][0]] for w in groups[role]]
            if not paths:
                return Polygon()
            pieces, cuts, loose, invalid = polygonize_full(paths)
            require(all(g.is_empty for g in (cuts, loose, invalid)), f"{uid} 的 {role} 不闭合或无效")
            return unary_union(pieces)
        shell, holes = joined("outer"), joined("inner")
        require(not shell.is_empty and (holes.is_empty or shell.covers(holes)), f"{uid} 内外环不匹配")
        city.feature(uid, kind(tags), tags, shell.difference(holes))
    return city


def section(shape, top, bottom=0, wall=None, roof=None):
    require(0 <= bottom < top, "分段顶高必须大于底高，底高不能为负")
    row = dict(top=top, bottom=bottom)
    if wall and re.fullmatch("#[A-Fa-f0-9]{6}", str(wall)):
        row["wall"] = wall
    if roof:
        row["roof"] = str(roof)
    return shape, row


def landmark(city, doc):
    uid = str(doc["id"])
    refs = city.refs.copy()
    for url in doc.get("shapeSources", []):
        refs.append(city.credit("shapeSource", url, "see source"))
    f = doc.get("facts", {})
    record = f.get("height", {})
    if record.get("source"):
        refs.append(city.credit("height", record["source"], "see source"))
    sections = []
    for row in doc["sections"]:
        points = [city.project([lon, lat]) for lat, lon in row["outline"]]
        for p in city.clean(Polygon(points)):
            sections.append(section(p, numeric(row["top"]), numeric(row.get("base", 0)),
                                    row.get("wall"), row.get("roof")))
    require(sections, f"地标 {uid} 缺少分段")
    tags = dict(name=doc.get("name"), notes=doc.get("notes"),
                floors=f.get("floors", {}).get("value"), _landmark=True)
    city.build(uid, unary_union([p for p, _ in sections]), tags, refs, sections)


def ground_at(grid, x, z):
    """Same NE–SW triangle diagonal as the source renderer, in east/south metres."""
    w, h = grid["cols"], grid["rows"]
    c = min(w-1, max(0, (x-grid["x0"])/grid["step"]))
    r = min(h-1, max(0, (z-grid["z0"])/grid["step"]))
    i, j = min(w-2, int(c)), min(h-2, int(r))
    u, v = c-i, r-j
    k, samples = i+j*w, grid["values"]
    b, d = samples[k+1], samples[k+w]
    if u+v <= 1:
        return (1-u-v)*samples[k]+u*b+v*d
    return (u+v-1)*samples[k+w+1]+(1-v)*b+(1-u)*d


def open_terrain(city, hills, dx, dz, ratio, sources):
    require(isinstance(hills, dict), "地点缺少 hills 高程数据")
    n, half = hills["across"], numeric(hills["half"])
    deltas = hills["steps"]
    require(type(n) is int and n >= 2 and half > 0 and len(deltas) == n*n,
            "OpenCities hills 格网尺寸无效")
    # Row-major deltas continue across rows. low describes scene zero, not an
    # offset to add to each point. Reuse the parsed list to limit peak memory.
    cumulative = 0
    for i, delta in enumerate(deltas):
        require(type(delta) is int, "hills.steps 须为整数分米差分")
        cumulative += delta
        deltas[i] = cumulative / 10
    step = 2*half/(n-1)
    xmin, zmin, xmax, zmax = city.extent
    # Keep the grid aligned to the original samples. One guard cell for crops,
    # with explicit edge replication where features extend beyond the source.
    pad = 1 if city.clip else 0
    west, north = dx-half*ratio, dz-half
    i0 = math.floor((xmin-west)/step)-pad
    j0 = math.floor((zmin-north)/step)-pad
    i1 = math.ceil((xmax-west)/step)+pad
    j1 = math.ceil((zmax-north)/step)+pad
    cols, rows = i1-i0+1, j1-j0+1
    require(cols*rows <= 4_194_304, "高程输出超过 4194304 点，请缩小 --bounds")
    cols_src = [max(0, min(n-1, i/ratio)) for i in range(i0, i1+1)]
    values = []
    outside = 0
    inside_cols = sum(0 <= i/ratio <= n-1 for i in range(i0, i1+1))
    for j in range(j0, j1+1):
        offset = max(0, min(n-1, j))*n
        outside += cols - (inside_cols if 0 <= j < n else 0)
        for c in cols_src:
            left = min(n-2, int(c))
            frac = c-left
            a, b = deltas[offset+left], deltas[offset+left+1]
            values.append(a + frac*(b-a))
    require(outside < cols*rows, "当前场地与已知地形没有重叠")
    grid = city.data["terrain"] = dict(x0=west+i0*step, z0=north+j0*step, step=step,
                                       cols=cols, rows=rows, values=values)
    city.data["importReport"]["terrain"] = dict(
        source="OpenCities hills", across=n, half=half, zeroMeters=numeric(hills.get("low", 0)),
        edgeReplicated=outside, sourceIds=sources, resampledX=ratio != 1,
        omitted=[k for k in ("pits", "tunnels") if hills.get(k)])
    if city.args.shoreline:
        # Optional visual correction for low-resolution land samples protruding through the sea.
        # Save the original values and leave cliffs, high ground and inland water alone.
        from shapely import contains_xy, prepare
        covers = [Polygon(p["outer"], p["holes"]) for p in city.data["water"] if "elevation" in p]
        require(covers, "No zero-level sea polygon to constrain the terrain")
        zone = unary_union(covers).buffer(step)
        prepare(zone)
        xs = [grid['x0'] + i*step for i in range(cols)]
        changed = []
        for j in range(rows):
            mask = contains_xy(zone, xs, grid['z0'] + j*step)
            for i, inside in enumerate(mask):
                k = j*cols+i
                if inside and 0 < values[k] <= city.args.shoreline:
                    changed.append([k, values[k]])
                    values[k] = 0.
        city.data["importReport"]["terrain"]["shoreline"] = dict(
            method="visual sea mask", bufferM=step, ceilingM=city.args.shoreline,
            affected=len(changed))
        city.data['originalShoreSamples'] = changed
    for b in city.data["buildings"]:
        heights = [ground_at(grid, x, z) for x, z in b["outer"]]
        b["ground"] = min(heights)
        b["evidence"]["ground"] = dict(method=("visual-shore-min" if city.args.shoreline else "terrain-outline-min"), sourceIds=sources,
                                       rangeM=max(heights)-b["ground"])


def open_city(args):
    root = args.input if args.input.is_dir() else args.input.parent
    place = read(root/"place.json")
    scene = read(root/"scene.json")
    facts = read(root/"facts.json") if (root/"facts.json").is_file() else {}
    lon0, lat0 = coord(place["center"][::-1])
    city = City(args, (lon0, lat0), place["name"], "opencities")
    terrain_refs = city.refs.copy()
    for src in place.get("sources", []):
        ref = city.credit(src['name'], src.get('url') or src['name'], src.get('license') or "unknown")
        if re.search(r"terrain|ground|elevation|dem|lidar", str(src.get("used", "")), re.I):
            terrain_refs.append(ref)
    city.data["importReport"]["place"] = place.get("id")
    edits = [read(p) for p in args.landmark]
    skip = {str(ed["id"]) for ed in edits}
    require(len(skip) == len(edits), "重复地标编号")
    # OpenCities' flat arrays are half metres east and north. Widths are metres.
    dx, dz = city.project((lon0, lat0))
    ratio = city.scale / (DEGREE * math.cos(math.radians(lat0)))
    reach = numeric(scene["reach"])
    require(reach > 0, "无效地点半径")
    coverage = box(dx-reach*ratio, dz-reach, dx+reach*ratio, dz+reach)
    if not city.clip:
        city.extent = list(coverage.bounds)

    def local(flat, pad=0):
        require(len(flat) % 2 == 0, "OpenCities 顶点缺少坐标")
        points = [(dx+numeric(x)*ratio*.5, dz-numeric(z)*.5) for x, z in zip(flat[::2], flat[1::2])]
        if args.bounds:
            a, b, c, d = args.bounds
            if (all(x < a-pad for x, _ in points) or all(x > c+pad for x, _ in points)
                    or all(z < b-pad for _, z in points) or all(z > d+pad for _, z in points)):
                return []
        return points

    def mask(name):
        pieces = []
        for flat in scene.get(name, []):
            points = local(flat)
            if points:
                pieces.extend(city.clean(Polygon(points)))
        return unary_union(pieces)

    water = mask('water')
    islands = mask("islands")
    piers = mask("piers")
    if scene.get("land") and not scene.get("inland"):
        # Unmapped area outside reach must never turn into invented sea.
        window = coverage.intersection(city.clip) if city.clip else coverage
        sea = window.difference(mask('land'))
        if args.terrain and (scene.get("hills") or {}).get("low", 0) == 0:
            city.surface("water", sea.difference(islands).difference(piers), elevation=0.0)
            water = water.difference(sea)
        else:
            water = water.union(sea)
    city.surface("water", water.difference(islands).difference(piers))
    for width, *flat in scene.get("roads", []):
        require(numeric(width) > 0, "道路宽度无效")
        points = local(flat, width/2)
        if points:
            city.road(LineString(points), {"width":width})

    # A podium can be in buildings and its towers in parts with the same id.
    grouped = defaultdict(list)
    roofs = ["flat", "pointed", "dome", "gable", "slope", "mansard"]
    for top, bottom, roof, _, _, _, wall, _, group, oid, *flat in scene.get("parts", []):
        uid = str(oid or ("part-"+str(group)))
        if uid in skip:
            continue
        points = local(flat)
        if points:
            style = roofs[roof] if roof in range(len(roofs)) else None
            for p in city.clean(Polygon(points)):
                grouped[uid].append(section(p, numeric(top)/2, numeric(bottom)/2, wall, style))
    for oid, h, *flat in scene["buildings"]:
        uid = str(oid or ("block-"+stable(flat)))
        if uid in skip:
            continue
        points = local(flat)
        if not points:
            continue
        pieces = city.clean(Polygon(points))
        top = numeric(h)/2
        require(top > 0, f"{uid} 高度无效")
        if uid in grouped:
            grouped[uid].extend(section(p, top) for p in pieces)
        else:
            info = facts.get(uid, {})
            tags = dict(name=info.get("name"), height=info.get("height"), _sceneHeight=top)
            city.build(uid, unary_union(pieces), tags)
    for uid, sections in grouped.items():
        if sections:
            city.build(uid, unary_union([p for p, _ in sections]),
                       {"name": facts.get(uid, {}).get("name")}, sections=sections)
    for ed in edits:
        landmark(city, ed)
    if args.terrain:
        open_terrain(city, scene.get("hills"), dx, dz, ratio, terrain_refs)
    city.data["importReport"]["omitted"] = [
        k for k in ("hills", "green", "fields", "decks", "posts", "stadiums", "models",
                    "tapers", "beams", "falls", "peaks", "beyond")
        if scene.get(k) and not (k == "hills" and args.terrain)]
    return city


def convert(args):
    if args.input.is_dir() or args.input.name == "scene.json":
        city = open_city(args)
        folder = args.input if args.input.is_dir() else args.input.parent
        files = [folder/"place.json", folder/"scene.json", *args.landmark]
        if (folder/"facts.json").is_file():
            files.append(folder/"facts.json")
    else:
        files = [args.input]
        require(not args.landmark and not args.terrain, "--landmark 和 --terrain 只适用于 OpenCities 地点")
        if args.input.suffix.lower() in (".osm", ".xml"):
            city = osm(args)
        else:
            doc = read(args.input)
            if "sections" in doc:
                origin = doc["sections"][0]["outline"][0][::-1]
                city = City(args, origin, doc.get("name") or args.input.stem, "opencities")
                landmark(city, doc)
            else:
                city = geojson(args, doc)
    city.data["importReport"]["inputs"] = [digest(path) for path in files]
    return city.finish()


def main():
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    p.add_argument("input", type=Path)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--title")
    p.add_argument("--origin", nargs=2, type=float, metavar=("LON", "LAT"))
    p.add_argument("--bounds", nargs=4, type=float, metavar=("XMIN", "ZMIN", "XMAX", "ZMAX"))
    p.add_argument("--landmark", action="append", type=Path, default=[])
    p.add_argument("--terrain", action="store_true", help="Decode OpenCities hills and estimate ground")
    p.add_argument("--shoreline", type=float, default=0, metavar="MAX_M",
                   help="Optional visual coast correction up to MAX_M above sea level, requires --terrain")
    p.add_argument("--source")
    p.add_argument("--license")
    p.add_argument("--buildings-only", action="store_true", help="Treat unclassified GeoJSON polygons as buildings")
    p.add_argument("--repair", action="store_true", help="Try to repair invalid polygon topology")
    p.add_argument("--floor-height", type=float, default=3.2)
    p.add_argument("--default-height", type=float, default=9)
    p.add_argument("--road-width", type=float, default=6)
    args = p.parse_args()
    try:
        require(0 <= numeric(args.shoreline) <= 20 and (not args.shoreline or args.terrain),
                "Use --terrain and a shoreline ceiling of 0..20 m")
        if args.bounds:
            a, b, c, d = map(numeric, args.bounds)
            require(a < c and b < d, "需要有效局部范围")
        require(all(numeric(v) > 0 for v in (args.floor_height, args.default_height, args.road_width)),
                "尺寸必须为正")
        require(not args.out.exists() and not args.out.is_symlink(), "请指定新输出文件")
        result = convert(args)
        with tempfile.TemporaryDirectory(dir=args.out.parent) as temp:
            output = Path(temp)/"site.json"
            with output.open("x", encoding="utf-8") as f:
                json.dump(result, f, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
            os.link(output, args.out)
        print(json.dumps(dict(buildings=len(result["buildings"]), roads=len(result["roads"]),
                              water=len(result["water"]), trees=len(result["trees"]),
                              **result["importReport"]), ensure_ascii=False))
    except (OSError, ValueError, KeyError, AttributeError, TypeError, IndexError, OverflowError,
            StopIteration, ET.ParseError, GEOSException) as e:
        p.error(str(e))


if __name__ == "__main__":
    main()
