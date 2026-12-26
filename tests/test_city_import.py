"""Local, synthetic geodata only. No public data, keys or network required."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
HAS_SHAPELY = importlib.util.find_spec("shapely")
if HAS_SHAPELY:
    import shapely
    from shapely.geometry import Point, Polygon

SQUARE = [[0, 0], [.001, 0], [.001, .001], [0, .001], [0, 0]]
HOLE = [[.0002, .0002], [.0004, .0002], [.0004, .0004], [.0002, .0002]]


def feature(uid, geometry, points, **tags):
    return dict(id=uid, type="Feature", properties=tags, geometry=dict(type=geometry, coordinates=points))


def area(row):
    return Polygon(row["outer"], row["holes"])


@unittest.skipUnless(HAS_SHAPELY and hasattr(shapely, "remove_repeated_points"), "needs Shapely 2")
class CityImportTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.out = self.root/"new-site.json"

    def write(self, name, doc):
        dest = self.root/name
        dest.write_text(doc if isinstance(doc, str) else json.dumps(doc), encoding="utf8")
        return dest

    def convert(self, src, *args, fail=False):
        r = subprocess.run([sys.executable, SCRIPTS/"city_import.py", src, "--out", self.out, *args],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode != 0, fail, r.stderr)
        if fail:
            self.assertNotIn("Traceback", r.stderr)
            return
        subprocess.run([sys.executable, SCRIPTS/"check_site.py", self.out, "--geometry"],
                       check=True, capture_output=True)
        return json.loads(self.out.read_text(encoding="utf8"))

    def test_geojson_height_units_courtyard_and_clip(self):
        road = [[-.001, -.001], [.002, -.001]]
        feats = [
            feature("hall", "Polygon", [SQUARE, HOLE], kind="building", height="40 ft", floors=3),
            feature("lane", "LineString", road, highway="path", width="4 m"),
            feature("oak", "Point", [0, .0006], natural="tree", height=8),
            feature("far", "Point", [0, 2], natural="tree", height=12),
            feature("park", "Polygon", [SQUARE], landuse="grass")]
        src = self.write("local.geojson", dict(type="FeatureCollection", features=feats))
        site = self.convert(src, "--bounds", "-10", "-90", "100", "130", "--license", "CC0")
        self.assertEqual(site["origin"], [0, 0])
        hall, = site["buildings"]
        self.assertEqual(hall["id"], "hall")
        self.assertEqual(hall["evidence"]["height"]["method"], "record")
        self.assertEqual(len(hall["holes"]), 1)
        self.assertAlmostEqual(hall["height"], 12.192)
        self.assertAlmostEqual(area(hall).bounds[2], 111.32)
        self.assertAlmostEqual(area(hall).bounds[1], -111.32)
        self.assertAlmostEqual(area(site["roads"][0]).area, 4*110)
        self.assertEqual(len(site["trees"]), 1)
        self.assertEqual(site["sources"][0]["license"], "CC0")
        self.assertEqual(site["importReport"]["counts"]["ignoredFeatures"], 1)

    def test_osm_fragmented_relation_and_no_duplicate_way(self):
        pts = SQUARE[:4] + HOLE[:3]
        nodes = ''.join(f'<node id="{i}" lon="{x}" lat="{y}"/>' for i, (x, y) in enumerate(pts))
        def way(uid, ids):
            nds = ''.join(f'<nd ref="{n}"/>' for n in ids)
            return f'<way id="{uid}">{nds}<tag k="building" v="yes"/></way>'
        xml = ('<osm>' + nodes + way(1, "012") + way(2, "032") + way(3, "4564") +
               '<relation id="5"><member type="way" ref="1" role="outer"/>'
               '<member type="way" ref="2" role="outer"/><member type="way" ref="3" role="inner"/>'
               '<tag k="type" v="multipolygon"/><tag k="building" v="school"/>'
               '<tag k="building:levels" v="4"/></relation></osm>')
        src = self.write("map.osm", xml)
        site = self.convert(src, "--floor-height", "3.5")
        hall, = site["buildings"]
        self.assertEqual((hall["id"], hall["height"], hall["floors"], len(hall["holes"])), ("r5", 14, 4, 1))
        self.assertEqual(hall["evidence"]["height"]["method"], "floors")
        self.assertEqual(site["sources"][0]["license"], "ODbL-1.0")

    def test_opencities_half_units_and_sea(self):
        self.write("place.json", dict(name="Example", center=[22, 113]))
        self.write("scene.json", dict(
            reach=50, buildings=[["w1", 20, 2, 0, 2, 4, 6, 4, 6, 0]],
            parts=[[46, 20, 0, 0, 0, 0, "#aabbcc", "", 1, "w1", 2, 0, 2, 4, 6, 4, 6, 0]],
            land=[[0, -100, 100, -100, 100, 100, 0, 100]],
            islands=[[-12, -12, -8, -12, -8, -8, -12, -8]],
            piers=[[-20, 20, 0, 20, 0, 28, -20, 28]],
            roads=[[3, 2, 6, 24, 6]]))
        self.write("facts.json", {"w1": {"name": "Tower"}})
        site = self.convert(self.root)
        self.assertEqual(site["origin"], [113, 22])
        tower, = site["buildings"]
        self.assertEqual((tower["id"], tower["name"], tower["height"]), ("w1", "Tower", 23))
        self.assertEqual(area(tower).bounds, (1., -2., 3., 0.))
        self.assertEqual(len(tower["sections"]), 2)
        self.assertAlmostEqual(area(site["roads"][0]).area, 33)
        water = area(site["water"][0])
        self.assertTrue(water.covers(Point(-3, 0)))
        for x, z in [(-5, 5), (-2, -11), (1, 0)]:
            self.assertFalse(water.covers(Point(x, z)))

    def test_terrain_deltas_north_to_south_and_triangle_interpolation(self):
        self.write("place.json", dict(name="Example", center=[22, 113]))
        hills = dict(half=10, across=2, low=300, steps=[10, 20, 20, 100])
        # Local NW, NE, SW, SE = 1, 3, 5, 15. low is already accounted for by source.
        self.write("scene.json", dict(reach=10, hills=hills,
                   buildings=[["w1", 20, -10, 10, 0, 10, 0, 0, -10, 0],
                              ["w2", 20, 10, -10, 20, -10, 20, -20, 10, -20]]))
        site = self.convert(self.root, "--terrain")
        g = site["terrain"]
        self.assertEqual((g["x0"], g["z0"], g["step"]), (-10., -10., 20.))
        self.assertEqual(g["values"], [1., 3., 5., 15.])
        self.assertEqual([b["ground"] for b in site["buildings"]], [2.5, 9.5])
        self.assertEqual(site["importReport"]["terrain"]["zeroMeters"], 300)
        self.assertNotIn("hills", site["importReport"]["omitted"])

    def test_coast_has_fixed_sea_level_while_lake_follows_terrain(self):
        self.write("place.json", dict(name="Example", center=[22, 113]))
        hills = dict(half=10, across=2, low=0, steps=[0, 30, -30, 40])
        self.write("scene.json", dict(reach=10, hills=hills, buildings=[],
                   land=[[0, -20, 20, -20, 20, 20, 0, 20]],
                   water=[[4, 4, 8, 4, 8, 8, 4, 8]]))
        coast, lake = self.convert(self.root, "--terrain")["water"]
        self.assertEqual(coast["elevation"], 0)
        self.assertTrue(area(coast).covers(Point(-5, 0)))
        self.assertNotIn("elevation", lake)
        self.assertTrue(area(lake).covers(Point(3, -3)))

    def test_visual_shoreline_retains_raw_evidence_and_cliffs(self):
        self.write("place.json", dict(name="Example", center=[22,113]))
        self.write("scene.json", dict(reach=10, buildings=[],
                   hills=dict(half=10, across=2, low=0, steps=[10, 120, -115, 120]),
                   land=[[0,-20,20,-20,20,20,0,20]]))
        doc = self.convert(self.root, "--terrain", "--shoreline", "4")
        self.assertEqual(doc["terrain"]["values"], [0.,13.,0.,13.5])
        self.assertEqual(doc["originalShoreSamples"], [[0,1.],[2,1.5]])

    def test_terrain_reject_truncation_and_pad_edges(self):
        self.write("place.json", dict(name="Example", center=[22, 113]))
        hills = dict(half=10, across=2, steps=[10, 20, 20])
        scene = dict(reach=10, hills=hills, buildings=[],
                     roads=[[4, -20, 0, 22, 0]])
        self.write("scene.json", scene)
        self.convert(self.root, "--terrain", fail=True)
        hills["steps"].append(100)
        self.write("scene.json", scene)
        site = self.convert(self.root, "--terrain")
        self.assertEqual(site["importReport"]["terrain"]["edgeReplicated"], 2)
        self.assertEqual(site["terrain"]["values"], [1., 3., 3., 5., 15., 15.])

    def test_landmark_replaces_simple_geometry_and_uses_lat_lon(self):
        self.write("place.json", dict(name="Local", center=[22, 113]))
        self.write("scene.json", dict(reach=500, buildings=[["w1", 20, 2, 0, 2, 4, 6, 4]]))
        pts = [[22, 113], [22, 113.001], [22.002, 113]]
        landmark = self.write("landmark.json", dict(
            id="w1", name="Gate", shapeSources=["test drawing"],
            sections=[dict(outline=pts, top=5), dict(outline=pts, base=5, top=11)]))
        site = self.convert(self.root, "--landmark", landmark)
        b, = site["buildings"]
        self.assertEqual((b["height"], b["sections"][1]["bottom"]), (11, 5))
        self.assertAlmostEqual(area(b).bounds[1], -222.64)
        self.assertEqual(site["sources"][-1]["ref"], "test drawing")

    def test_submillimetre_hole_rejected_before_float32_render(self):
        speck = [[.0001, .0001], [.00010000001, .0001], [.0001, .00010000001], [.0001, .0001]]
        hall = feature("test", "Polygon", [SQUARE, HOLE, speck], building="yes")
        site = self.convert(self.write("tiny.json", hall))
        self.assertEqual(len(site["buildings"][0]["holes"]), 1)
        self.assertEqual(site["importReport"]["counts"]["submillimetreHolesDropped"], 1)

    def test_reject_invalid_sources_and_keep_existing_file(self):
        bad = [feature("a", "Polygon", [SQUARE[:-1]], building="yes"),
               feature("b", "Polygon", [[[200, 98]]*4], building="yes"),
               dict(feature("c", "Polygon", [SQUARE], building="yes"), crs={"name": "EPSG:3857"})]
        for row in bad:
            self.convert(self.write("bad.json", row), fail=True)
            self.assertFalse(self.out.exists())
        xml = '<osm><way id="10"><nd ref="5"/><tag k="building" v="yes"/></way></osm>'
        self.convert(self.write("bad.osm", xml), fail=True)
        self.out.write_text("do not replace")
        self.convert(self.write("good.json", feature("d", "Polygon", [SQUARE], building="yes")), fail=True)
        self.assertEqual(self.out.read_text(), "do not replace")


if __name__ == "__main__":
    unittest.main()
