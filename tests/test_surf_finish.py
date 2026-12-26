"""Run the two native passes, including stale provenance and motion regression cases."""
from importlib.util import find_spec
from pathlib import Path
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
CXX = shutil.which(os.getenv("CXX", "c++"))
READY = CXX and find_spec("numpy") and find_spec("PIL")
if READY:
    import numpy as np
    sys.path.insert(0, str(SCRIPTS))
    from field_cache import Cache, grid_file, key, seal, sha, write
    from surf import BOUNDS, FIELDS, audit


@unittest.skipUnless(READY, "Requires C++17, NumPy and Pillow")
class FinishSurf(unittest.TestCase):
    @classmethod
    def run_script(cls, *argv, reject=None):
        result = subprocess.run([sys.executable, SCRIPTS / "surf_finish.py",
                                 "--cache", "sea", "--bin", "bin", *argv],
                                cwd=cls.root, text=True, capture_output=True, timeout=120)
        if reject is None and result.returncode:
            raise AssertionError(result.stderr)
        if reject and (not result.returncode or reject not in result.stderr):
            raise AssertionError((reject, result.stderr))

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.root = Path(folder.name)
        frames = cls.root / "sea"
        frames.mkdir()
        (cls.root / "bin").mkdir()
        subprocess.run([CXX, "-O2", "-pthread", "-std=c++17", ROOT / "assets/surf/shade.cpp",
                        "-o", cls.root / "bin/shade"], check=True, timeout=120)
        spec = dict(schema="astra-grid/1", width=48, height=48, fields=FIELDS, dtype="<f4",
                    bounds=BOUNDS, fps=24, frames=3)
        y, x = np.indices((48, 48))
        grid = np.zeros((48, 48, len(FIELDS)), dtype="<f4")
        grid[..., 0] = np.where((x-18)**2+(y-10)**2 < 10, .7, -.3)
        grid[..., 2] = np.clip(1-abs(y-10)*.42, 0, 1)
        grid[..., 3] = 1
        grid[..., 4] = .2
        grid[..., 5] = -.3
        grid[..., 6] = grid[..., 0] > 0
        for i in (1, 2, 3):
            grid[..., 1] = .09*np.sin(y-i*.15)
            grid.tofile(grid_file(frames, i))
        seal(frames, spec)
        cls.cache = Cache(frames)
        write(frames / "events.json", dict(fps=24, frames=3, cache_id=cls.cache.id, events=[]))
        subprocess.run([sys.executable, SCRIPTS / "surf.py", "render", "--bin", "bin",
                        "--cache", "sea", "--size", "96", "60", "--threads", "1",
                        "--diagnostics", "1", "3", "--out", "day"], check=True, cwd=cls.root)
        cls.events_sha = sha(frames / "events.json")
        cls.run_script("--baseline", "day", "--out", "new", "--threads", "2")

    def test_geometry_stays_put(self):
        old, new = self.root / "day", self.root / "new"
        self.assertEqual(audit(old, self.cache), audit(new, self.cache))
        self.assertEqual(self.events_sha, sha(self.root / "sea/events.json"))
        a = np.load(old / "raw-000003.npy", allow_pickle=False)
        b = np.load(new / "raw-000003.npy", allow_pickle=False)
        self.assertTrue(np.array_equal(a[..., 3:], b[..., 3:]))
        self.assertTrue(np.any(b[..., 8:]))
        self.assertGreater(float(np.mean(abs(a[..., :3] - b[..., :3]))), .001)
        self.assertTrue(np.isfinite(b).all())

    def test_single_relight_retains_time_and_motion(self):
        self.run_script("--baseline", "day", "--out", "only", "--threads", "1", "--frames", "3")
        self.assertEqual(sha(self.root / "only/raw-000003.npy"), sha(self.root / "new/raw-000003.npy"))

    def test_temporal_preserves_geometry_and_refuses_feedback(self):
        from surf_finish_temporal import offset
        w = 96
        motion = np.load(self.root / "new/raw-000003.npy")[..., 8:10]
        look = json.loads((self.root / "new/passes.json").read_text())["look"]
        # A dry stationary rock remains on a constant orthographic trajectory.
        self.assertTrue(np.min(np.linalg.norm(motion-offset(look, w, 24), axis=2)) < 1e-4)
        command = [sys.executable, SCRIPTS / "surf_finish_temporal.py", "--cache", "sea"]
        subprocess.run([*command, "--source", "new", "--out", "stable"], cwd=self.root,
                       check=True, timeout=120)
        self.assertEqual(audit(self.root / "new", self.cache), audit(self.root / "stable", self.cache))
        result = subprocess.run([*command, "--source", "stable", "--out", "feedback"], cwd=self.root,
                                capture_output=True, text=True, timeout=120)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("earlier temporal", result.stderr)
        self.assertFalse((self.root / "feedback").exists())

    def test_reject_camera_change_with_new_manifest(self):
        copied = shutil.copytree(self.root / "day", self.root / "moved")
        path = copied / "passes.json"
        report = json.loads(path.read_text())
        report.pop("id")
        report["look"]["camera"]["x"] -= 1
        path.write_text(json.dumps(dict(**report, id=key(report))))
        self.run_script("--baseline", "moved", "--out", "unbound", reject="Wrong frame")

    def test_reject_old_shader_and_reused_destination(self):
        self.run_script("--baseline", "day", "--out", "new", reject="new output")
        self.run_script("--baseline", "new", "--out", "twice", reject="exact rasterizer")
        self.run_script("--baseline", "day", "--out", "bad", "--frames", "2", "2", reject="unique")
        self.run_script("--baseline", "day", "--out", "bad", "--threads", "0", reject="threads")


if __name__ == "__main__":
    unittest.main()
