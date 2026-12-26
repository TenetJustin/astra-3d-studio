"""Smoke-test geometry generation and the audit CLI against real Blender files."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
BLENDER = shutil.which(os.environ.get("BLENDER", "blender"))
CONFIG = ROOT / "assets" / "geometry.json"
GENERATOR = ROOT / "scripts" / "geometry.py"
AUDIT = ROOT / "scripts" / "validate_mesh.py"
REQUIRE = ("--strict", "--require-uv", "--require-material", "--require-closed", "--welded")


@unittest.skipUnless(BLENDER, "Blender is required for mesh integration checks")
class GeometryTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def blender(self, *args, ok=True):
        run = subprocess.run([BLENDER, "-b", "--factory-startup", "--disable-autoexec",
                              "--python-exit-code", "1", "-t", "2", *args],
                             cwd=self.root, env={**os.environ, "PWD": str(self.root)}, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True, timeout=120)
        self.assertEqual(run.returncode == 0, ok, run.stdout)
        return run.stdout

    def report(self, scene, name, *args, ok=True):
        self.blender(self.root / scene, "-P", AUDIT, "--", "--out", name, *args, ok=ok)
        return json.loads((self.root / name).read_text(encoding="utf-8"))

    def test_vase(self):
        self.blender("-P", GENERATOR, "--", "--config", CONFIG, "--out", "vase.blend")
        for stage, flags in (("cage", []), ("smooth", ["--evaluated"])):
            report = self.report("vase.blend", stage+".json", *REQUIRE, *flags)
            self.assertTrue(report["ok"])
            mesh, = report["objects"]
            self.assertEqual((mesh["name"], mesh["id"]), ("Vase", "vase"))
            self.assertEqual(mesh["warnings"], [])
            self.assertEqual(len(mesh["materials"]["used_materials"]), 3)
            self.assertEqual(mesh["topology"]["boundary_edges"], 0)
            self.assertGreaterEqual(mesh["uv"][0]["stretch_p95"], 1)
            self.assertLess(mesh["uv"][0]["stretch_max"], 2)
            if stage == "cage":
                cage = mesh["vertices"]
            else:
                self.assertGreater(mesh["vertices"], cage)

    def test_bad_profile(self):
        recipe = json.loads(CONFIG.read_text(encoding="utf8"))
        recipe["profile_mm"] = [[20,0], [45,55], [44,0], [20,50]]
        (self.root / "bad.json").write_text(json.dumps(recipe), encoding="utf8")
        log = self.blender("-P", GENERATOR, "--", "--config", "bad.json", "--out", "bad.blend", ok=False)
        self.assertIn("self-intersection", log)
        self.assertFalse((self.root / "bad.blend").exists())

    def test_audit_catches_known_defects(self):
        self.blender("--python-expr", """
import bpy, os
bpy.ops.wm.read_factory_settings(use_empty=True)
def make(name, co, faces):
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(co, [], faces)
    mesh.update()
    bpy.context.scene.collection.objects.link(bpy.data.objects.new(name, mesh))
    return mesh
points = [(0,0,0), (1,0,0), (0,1,0), (1,1,0)]
make("Open", points, [(0,1,3,2)])
make("Flipped", points, [(0,1,2), (2,3,1)])
stretch = make("Stretched", points[:3], [(0,1,2)])
for loop, co in zip(stretch.uv_layers.new().data, [(0,0), (1,0), (0,0.25)]):
    loop.uv = co
broken = make("Degenerate", points+[points[0]], [(0,1,2), (0,2,4)])
for loop in broken.uv_layers.new().data:
    loop.uv = (0,0)
bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath("bad.blend"))
""")
        open_mesh = self.report("bad.blend", "open.json", "--strict", "--object", "Open")
        self.assertIn("boundary_edges", open_mesh["objects"][0]["warnings"])
        failed = self.report("bad.blend", "issues.json", *REQUIRE, "--max-stretch", "3", ok=False)
        self.assertFalse(failed["ok"])
        errors = {obj["name"]: obj["errors"] for obj in failed["objects"]}
        self.assertIn("inconsistent_winding", errors["Flipped"])
        self.assertTrue(any("stretch_max" in e for e in errors["Stretched"]))
        stretched = next(o for o in failed["objects"] if o["name"] == "Stretched")
        self.assertAlmostEqual(stretched["uv"][0]["stretch_max"], 4)
        self.assertIn("degenerate_faces", errors["Degenerate"])
        self.assertIn("near_vertices", errors["Degenerate"])
        self.assertTrue(any("collapsed_uv_triangles" in e for e in errors["Degenerate"]))
        self.assertTrue({"boundary_edges", "missing_uv", "missing_slots"} <= set(errors["Open"]))


if __name__ == "__main__":
    unittest.main()
