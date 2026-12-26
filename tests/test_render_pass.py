"""Integration checks for original-shot Cycles renders and safe restarts."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "render_pass.py"
BLENDER = shutil.which(os.environ.get("BLENDER", "blender"))


@unittest.skipUnless(BLENDER, "Requires Blender with Cycles")
class RenderPassTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        cls.source = cls.root / "shot.blend"
        cls.invoke("--python-expr", """
import bpy, os
s = bpy.context.scene
s.render.engine = "CYCLES"
s.render.fps = 60
s.render.resolution_x, s.render.resolution_y, s.render.resolution_percentage = 48, 32, 100
s.render.use_motion_blur = True
s.cycles.use_denoising = False
s.cycles.samples = 1
s.view_settings.exposure = 0.42
cube = bpy.data.objects["Cube"]
for f, x in [(1, 0.0), (5, 1.5)]:
    cube.location.x = x
    cube.keyframe_insert(data_path="location", frame=f)
img = bpy.data.images.new("Test", width=8, height=8)
img.filepath_raw = os.path.abspath("asset.png")
img.file_format = 'PNG'
img.save()
material = bpy.data.materials.new("Paint")
material.use_nodes = True
node = material.node_tree.nodes.new("ShaderNodeTexImage")
node.image = bpy.data.images.load(img.filepath_raw)
cube.data.materials.clear()
cube.data.materials.append(material)
camera = s.camera.copy()
camera.name = "Close"
s.collection.objects.link(camera)
camera.location.x -= 1.0
s.timeline_markers.new("Wide", frame=1).camera = s.camera
s.timeline_markers.new("Cut", frame=4).camera = camera
s.frame_set(1)
bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath("shot.blend"))
cube.modifiers.new("Cloth", "CLOTH")
bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath("sim.blend"))
""")

    @classmethod
    def invoke(cls, *args, ok=True):
        proc = subprocess.run(
            [BLENDER, "-b", "--factory-startup", "--disable-autoexec",
             "--python-exit-code", "1", "-t", "2", *args],
            cwd=cls.root, env={**os.environ, "PWD": str(cls.root)},
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=120)
        if (proc.returncode == 0) != ok:
            raise AssertionError(proc.stdout[-2500:])
        return proc.stdout

    def render(self, out, *args, src="shot.blend", device="CPU", ok=True):
        return self.invoke(self.root / src, "-P", SCRIPT, "--", "--out", out,
                           "--device", device, *args, ok=ok)

    def rows(self, name):
        return json.loads((self.root / name / "timings.json").read_text("utf8"))

    def test_trial_resume_and_repair(self):
        original = self.source.read_bytes()
        out = self.root / "shot"
        self.render(out, "--frames", "1", "3", "5")
        trial = self.rows("shot")
        self.assertEqual([r["frame"] for r in trial], [1, 3, 5])
        manifest = json.loads((out / "manifest.json").read_text("utf8"))
        self.assertTrue(manifest["settings"]["motion_blur"])
        self.assertAlmostEqual(manifest["settings"]["exposure"], .42)
        self.assertIn(str(self.root / "asset.png"), manifest["assets"])
        self.assertEqual(trial[-1]["camera"], "Close")
        self.assertIn("Time budget exhausted", self.render(
            out, "--resume", "--frames", "2", "--max-seconds", "1e-9", ok=False))
        self.assertEqual(self.rows("shot"), trial)
        self.render(out, "--resume", "--start", "1", "--end", "5")
        rows = self.rows("shot")
        self.assertEqual([r["frame"] for r in rows], [1, 3, 5, 2, 4])
        self.assertEqual(rows[:3], trial)
        self.assertEqual(len({r["run_id"] for r in rows}), 2)
        for row in rows:
            path = out / f"frame-{row['frame']:06d}.png"
            self.assertEqual(row["fps"], 60)
            self.assertEqual(row["size"], [48, 32])
            self.assertEqual(row["fingerprint"], manifest["fingerprint"])
            self.assertEqual(row["bytes"], path.stat().st_size)
            self.assertEqual(row["sha256"], hashlib.sha256(path.read_bytes()).hexdigest())
            self.assertGreater(row["seconds"], 0)

        # A forged matching digest for a broken PNG must not bypass decoding.
        path = out / "frame-000002.png"
        data = path.read_bytes()
        broken = data[:34] + data[-12:]
        path.write_bytes(broken)
        receipt = out / "records" / "000002.json"
        changed = dict(rows[3], bytes=len(broken), sha256=hashlib.sha256(broken).hexdigest())
        receipt.write_text(json.dumps(changed), "utf8")
        (out / "frame-000004.png").unlink()
        self.render(out, "--resume", "--start", "1", "--end", "5")
        repaired = self.rows("shot")
        self.assertEqual(repaired[:3], trial)
        self.assertGreater(path.stat().st_size, len(broken))
        self.assertEqual(len(list(out.glob("unverified-*"))), 1)
        self.assertTrue((out / "frame-000004.png").is_file())
        self.assertEqual(self.source.read_bytes(), original)

    def test_order_and_fingerprint(self):
        out = self.root / "alt"
        opts = ["--samples", "2", "--size", "32", "24", "--adaptive", "off",
                "--motion-blur", "on", "--shutter", "0.25"]
        self.render(out, "--order", "alternating", "--start", "1", "--end", "4", *opts)
        rows = self.rows("alt")
        self.assertEqual([r["frame"] for r in rows], [1, 3, 2, 4])
        self.assertEqual(rows[0]["size"], [32, 24])
        self.assertIn("fingerprint mismatch", self.render(out, "--resume", "--frames", "1", ok=False))
        tex = self.root / "asset.png"
        data = tex.read_bytes()
        try:
            tex.write_bytes(data + b"changed")
            self.assertIn("fingerprint mismatch", self.render(out, "--resume", "--frames", "1", *opts, ok=False))
        finally:
            tex.write_bytes(data)
        user_file = out / "frame-000005.png"
        user_file.write_bytes(b"untouched")
        self.assertIn("Untracked output", self.render(out, "--resume", "--frames", "5", *opts, ok=False))
        self.assertEqual(user_file.read_bytes(), b"untouched")
        self.assertEqual(self.rows("alt"), rows)

    def test_rejects_unsupported(self):
        if sys.platform != "darwin":
            self.assertIn("backend unavailable", self.render("metal", device="METAL", ok=False))
        self.assertIn("OpenImageDenoise", self.render(
            "oidn", "--oidn-device", "gpu", ok=False))
        self.assertIn("--baked", self.render("sim", src="sim.blend", ok=False))
        self.assertIn("Unbaked point cache", self.render("sim", "--baked", src="sim.blend", ok=False))


if __name__ == "__main__":
    unittest.main()
