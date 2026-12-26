"""Integration tests of the lossless sparse cache CLI."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zlib


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
try:
    import numpy as np
    from field_cache import Cache, grid_file, seal
except ImportError:
    np = None


@unittest.skipUnless(np is not None, "Requires NumPy")
class SparseGridTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.src = self.root / "source"
        self.src.mkdir()
        # 3 x 2 tiles, including partial blocks. The first delta changes only the sign of zero.
        grid = np.zeros((7, 11, 2), dtype="<f4")
        for n in range(1, 6):
            if n == 2:
                grid[6, 10, 1] = -0.0
            if n == 4:
                grid[0, 0, 0] = 0.25
            if n == 5:
                grid[3, 3, :] = 0.3
                grid[4, 4, :] = 1.5
            grid.tofile(grid_file(self.src, n))
        seal(self.src, dict(schema="astra-grid/1", width=11, height=7, dtype="<f4",
                            fields=["z", "v"], fps=24, frames=5))
        self.packed = self.root / "packed"
        self.restored = self.root / "restored"

    def cli(self, op, *flags, fail=False):
        src, out = ((self.src, self.packed) if op == "pack" else (self.packed, self.restored))
        run = subprocess.run([sys.executable, SCRIPTS / "sparse_grid.py", op, src, "--out", out, *flags],
                             capture_output=True, text=True, timeout=30)
        self.assertEqual(run.returncode == 0, not fail, run.stderr)
        self.assertNotIn("Traceback", run.stderr)
        if fail:
            self.assertFalse(out.exists())
            return run.stderr
        return json.loads(run.stdout)

    def test_counter_and_bit_exact_recovery(self):
        events = dict(cache_id=Cache(self.src).id, events=[], note="拍岸")
        (self.src / "events.json").write_text(json.dumps(events, ensure_ascii=False), encoding="utf8")
        (self.src / "unrelated.txt").write_text("skip", encoding="utf8")
        packed = self.cli("pack", "--tile", "4", "--key-every", "3")
        self.assertFalse((self.packed / "unrelated.txt").exists())
        self.assertEqual(packed["active_tiles"], 3)
        self.assertEqual(packed["delta_tiles"], 18)
        self.assertEqual(packed["keyframes"], 2)
        self.assertLess(packed["packed_bytes"], packed["raw_bytes"])
        recovered = self.cli("unpack")
        self.assertEqual(packed["active_ratio"], recovered["active_ratio"])
        self.assertEqual(Cache(self.restored).id, Cache(self.src).id)
        self.assertEqual(sorted(p.name for p in self.restored.iterdir()),
                         sorted(p.name for p in self.src.iterdir() if p.suffix != ".txt"))
        for f in self.restored.iterdir():
            self.assertEqual(f.read_bytes(), (self.src/f.name).read_bytes())

    def test_missing_and_corrupt_packets(self):
        self.cli("pack", "--tile", "4")
        packet = self.packed / "frame-000002.sgz"
        raw = packet.read_bytes()
        packet.unlink()
        self.cli("unpack", fail=True)
        packet.write_bytes(raw + b"extra")
        self.cli("unpack", fail=True)
        packet.write_bytes(zlib.compress(b"\x00"))  # valid all-unchanged delta, wrong source hash
        self.assertIn("Restored frame 2", self.cli("unpack", fail=True))
        packet.write_bytes(zlib.compress(bytes(1024000)))
        self.cli("unpack", fail=True)

    def test_reject_source_change_and_bad_parameters(self):
        self.cli("pack", "--tile", "0", fail=True)
        self.cli("pack", "--key-every", "0", fail=True)
        damaged = grid_file(self.src, 5)
        damaged.write_bytes(b"changed")
        self.cli("pack", fail=True)
        damaged.unlink()
        self.cli("pack", fail=True)

    def test_only_keyframes_without_events(self):
        packed = self.cli("pack", "--key-every", "1")
        self.assertIsNone(packed["active_ratio"])
        self.cli("unpack")
        self.assertFalse((self.restored/"events.json").exists())

    def test_event_mismatch(self):
        events = self.src / "events.json"
        events.write_text('{"cache_id":"other"}')
        self.cli("pack", fail=True)
        events.write_text('{"events":[]}')
        self.cli("pack")
        (self.packed / "events.json").write_text('{"events":[1]}')
        self.cli("unpack", fail=True)


if __name__ == "__main__":
    unittest.main()
