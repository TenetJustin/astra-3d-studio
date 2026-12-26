"""Run with python3 -m unittest discover -s tests -p 'test_views.py'."""
import hashlib
import json
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
BLENDER = shutil.which(os.environ.get("BLENDER", "blender"))


def call(*argv, fail=False):
    run = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         text=True, timeout=120)
    if (run.returncode == 0) == fail:
        raise AssertionError(run.stdout[-2000:])
    return run.stdout


@unittest.skipUnless(BLENDER, "Requires Blender with Cycles")
class ViewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        work = tempfile.TemporaryDirectory()
        cls.addClassCleanup(work.cleanup)
        cls.root = Path(work.name)
        cls.source = cls.root / "a.blend"
        revised = cls.root / "b.blend"
        cls.before = cls.root / "before"
        cls.after = cls.root / "after"
        startup = [BLENDER, "-b", "--factory-startup", "--disable-autoexec"]
        call(*startup, "--python-exit-code", "1", "--python-expr", f"""
import bpy
obj = bpy.data.objects["Cube"]
mat = bpy.data.materials.new("Paint")
mat.diffuse_color = (0.95, 0.05, 0.01, 1.0)
obj.data.materials.clear()
obj.data.materials.append(mat)
obj.modifiers.new("Smooth", "SUBSURF").render_levels = 1
bpy.context.scene.camera = None
bpy.ops.wm.save_as_mainfile(filepath={str(cls.source)!r})
obj.scale.z = 1.25
bpy.ops.wm.save_as_mainfile(filepath={str(revised)!r})
""")
        cls.original = cls.source.read_bytes()
        script = ["--python-exit-code", "1", "-P", SCRIPTS / "render_views.py", "--"]
        call(*startup, cls.source, *script, "--out", cls.before, "--size", "64",
             "--samples", "2", "--orbit", "4", "--focus", "Cube", "--frame", "2")
        call(*startup, revised, *script, "--out", cls.after,
             "--match", cls.before / "manifest.json")
        cls.a, cls.b = [json.loads((d / "manifest.json").read_text(encoding="utf8"))
                        for d in (cls.before, cls.after)]

    def test_fixed_views(self):
        self.assertEqual(self.original, self.source.read_bytes())
        self.assertEqual(self.a["camera"], self.b["camera"])
        self.assertNotEqual(self.a["current_bounds"], self.b["current_bounds"])
        self.assertEqual(self.a["settings"], self.b["settings"])
        self.assertEqual(self.a["settings"]["frame"], 2)
        self.assertEqual(self.a["wire_disabled_subdivision"], {"Cube": "Smooth"})
        self.assertEqual(len(self.a["files"]), 19)
        for key, entry in self.a["files"].items():
            self.assertEqual(entry["matrix"], self.b["files"][key]["matrix"])
            self.assertEqual(entry["sha256"], hashlib.sha256((self.before / key).read_bytes()).hexdigest())
        self.assertEqual(len({self.a["files"][m + "-front.png"]["sha256"]
                              for m in ["material", "clay", "wire"]}), 3)
        self.assertNotEqual(self.a["files"]["clay-front.png"]["sha256"],
                            self.b["files"]["clay-front.png"]["sha256"])

    def test_compare(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Requires Pillow")
        output = self.root / "review.png"
        compare = [sys.executable, SCRIPTS / "compare_views.py", self.before]
        call(*compare, self.after, "--out", output)
        with Image.open(output) as sheet:
            sheet.verify()
        call(*compare, self.after, "--out", output, fail=True)
        copy = self.root / "copy"
        shutil.copytree(self.after, copy)
        (copy / "clay-side.png").write_bytes(b"changed")
        error = call(*compare, copy, "--out", self.root / "broken.png", fail=True)
        self.assertIn("PNG has changed", error)
        data = dict(self.b, camera=dict(center=[0, 0, 0], scale=9))
        (copy / "manifest.json").write_text(json.dumps(data), encoding="utf8")
        error = call(*compare, copy, "--out", self.root / "wrong.png", fail=True)
        self.assertIn("Incompatible manifests", error)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "Requires FFmpeg")
    def test_orbit_movie(self):
        out = call(sys.executable, SCRIPTS / "movie.py", self.before / "orbit",
                   self.root / "orbit.mp4", "--count", "4", "--fps", "24")
        self.assertEqual(json.loads(out)["nb_read_frames"], "4")
