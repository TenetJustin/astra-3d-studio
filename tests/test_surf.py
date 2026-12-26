"""Exercise the native render path and keep deliberate cache/pass mismatches detectable."""
from importlib.util import find_spec
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
READY = (shutil.which(os.getenv("RUSTC", "rustc")) and shutil.which(os.getenv("CXX", "c++"))
         and find_spec("numpy") and find_spec("PIL"))
if READY:
    import numpy as np
    sys.path.insert(0, str(SCRIPTS))
    from field_cache import Cache, key, sha
    from surf import audit


@unittest.skipUnless(READY, "Requires Rust 1.80+, C++17, numpy and Pillow")
class SurfTest(unittest.TestCase):
    @classmethod
    def call(cls, *args, error=None):
        run = subprocess.run([sys.executable, SCRIPTS / "surf.py", *args], cwd=cls.root,
                             capture_output=True, text=True, timeout=120)
        if error is None and run.returncode:
            raise AssertionError(run.stderr)
        if error and (not run.returncode or error not in run.stderr):
            raise AssertionError(f"Expected {error}, got {run.returncode} {run.stderr}")

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.root = Path(folder.name)
        cls.call("build", "--out", "bin")
        cls.call("solve", "--bin", "bin", "--out", "sea", "--grid", "72",
                 "--frames", "4", "--fps", "12", "--threads", "2")
        cls.cache = Cache(cls.root/"sea")
        cls.args = ("render", "--bin", "bin", "--cache", "sea", "--size", "144", "80")
        cls.call(*cls.args, "--diagnostics", "1", "3", "--out", "day", "--threads", "1")
        cls.day = cls.root/"day"
        cls.verify = ("verify", "--cache", "sea", "--render", "day", "--compare")

    def variant(self, name, camera=False):
        look = json.loads((ROOT/"assets/surf/look.json").read_text())
        if camera:
            look["camera"]["x"] += 0.5
        else:
            look["camera"]["yaw"] = float(look["camera"]["yaw"])
            look["sun"].update(elevation=17, power=0.65)
            look["water"].update(ior=1.4, absorption=[0.7, 0.42, 0.3])
        path = self.root / (name+".json")
        path.write_text(json.dumps(look))
        self.call(*self.args, "--look", path, "--out", name, "--threads", "3")

    def test_relight_reuses_geometry_and_events(self):
        sound = self.root/"sea/events.json"
        before = sha(sound)
        self.variant("gold")
        self.call(*self.verify, "gold")
        self.assertNotEqual(sha(self.day/"frame-000003.png"), sha(self.root/"gold/frame-000003.png"))
        self.assertEqual(before, sha(sound))
        self.assertEqual(json.loads(sound.read_text())["cache_id"], self.cache.id)
        self.assertEqual(Cache(self.root/"sea").id, self.cache.id)

    def test_camera_changes_projection_only(self):
        self.variant("orbit", camera=True)
        self.assertEqual(len(audit(self.root/"orbit", self.cache)), 4)
        self.call(*self.verify, "orbit", error="Geometry, camera or timeline differs")

    def test_selected_frame_matches_sequence_including_motion(self):
        self.call(*self.args, "--frames", "3", "--diagnostics", "3", "--out", "single")
        self.call(*self.verify, "single")
        self.call("verify", "--cache", "sea", "--render", "single", "--compare", "day",
                  error="Geometry, camera or timeline differs")
        self.assertEqual(sha(self.day/"raw-000003.npy"), sha(self.root/"single/raw-000003.npy"))
        self.assertFalse(np.load(self.day/"raw-000001.npy")[..., 8:].any())
        self.assertTrue(np.load(self.day/"raw-000003.npy")[..., 8:].any())

    def test_swapped_pass_even_with_refreshed_file_hash(self):
        dest = shutil.copytree(self.day, self.root/"swapped")
        path = dest/"Depth/frame-000003.png"
        shutil.copyfile(dest/"Depth/frame-000001.png", path)
        manifest = dest/"passes.json"
        report = json.loads(manifest.read_text())
        report.pop("id")
        report["records"][2]["files"]["Depth"] = sha(path)
        manifest.write_text(json.dumps(dict(**report, id=key(report))))
        with self.assertRaisesRegex(ValueError, "Wrong Depth samples"):
            audit(dest, self.cache)

    def test_corrupt_physics_and_changed_geometry(self):
        cloned = shutil.copytree(self.root/"sea", self.root/"corrupt")
        (cloned/"frame-000002.f32").write_bytes(b"")
        with self.assertRaisesRegex(ValueError, "Physics frame 2 changed"):
            audit(self.day, Cache(cloned))
        dest = shutil.copytree(self.day, self.root/"changed")
        path = dest/"raw-000003.npy"
        data = np.load(path)
        data[2, 2, 4] += 0.01
        np.save(path, data)
        manifest = dest/"passes.json"
        report = json.loads(manifest.read_text())
        report.pop("id")
        report["records"][2]["raw"] = sha(path)
        manifest.write_text(json.dumps(dict(**report, id=key(report))))
        with self.assertRaisesRegex(ValueError, "Geometry changed"):
            audit(dest, self.cache)

    def test_sound_bound_to_physics_and_shot(self):
        cloned = shutil.copytree(self.root/"sea", self.root/"retimed")
        path = cloned/"events.json"
        events = json.loads(path.read_text())
        events["events"].pop()
        path.write_text(json.dumps(events))
        with self.assertRaisesRegex(ValueError, "Sound events changed"):
            audit(self.day, Cache(cloned))
        events["fps"] *= 2
        path.write_text(json.dumps(events))
        with self.assertRaisesRegex(ValueError, "different simulation or timeline"):
            audit(self.day, Cache(cloned))

    def test_invalid_timeline_settings_and_no_overwrite(self):
        self.call(*self.args, "--out", "day", error="File exists")
        self.call(*self.args, "--out", "dup", "--frames", "2", "2", error="unique")
        self.call(*self.args, "--out", "bad", "--threads", "0", error="thread budget")
        self.call(*self.args, "--out", "miss", "--frames", "2", "--diagnostics", "3",
                  error="Diagnostics must be rendered frames")
        self.assertEqual(len(audit(self.day, self.cache)), 4)


if __name__ == "__main__":
    unittest.main()
