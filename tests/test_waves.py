"""Exercise the actual std-only Rust solver. No GPU, render engine or NumPy needed."""
import math
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest

SOURCE = Path(__file__).resolve().parents[1] / "assets" / "surf" / "waves.rs"
RUSTC = shutil.which(os.environ.get("RUSTC", "rustc"))


@unittest.skipUnless(RUSTC, "Requires rustc 1.80+ (set RUSTC to the compiler path)")
class WavesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.root = Path(folder.name)
        cls.binary = cls.root / ("waves.exe" if os.name == "nt" else "waves")
        subprocess.run([RUSTC, "-O", SOURCE, "-o", cls.binary], check=True, timeout=120)

    def solve(self, name, count, threads, seed=42):
        dest = self.root / name
        dest.mkdir()
        subprocess.run([self.binary, dest, "64", str(count), "2", str(threads), str(seed)],
                       check=True, timeout=60)
        files = sorted(dest.iterdir())
        self.assertEqual([p.name for p in files], [f"frame-{f:06d}.f32" for f in range(1, count+1)])
        return [p.read_bytes() for p in files]

    def test_fields(self):
        fields = []
        for data in self.solve("study", 9, 1):
            self.assertEqual(len(data), 64*64*28)
            channels = list(zip(*struct.iter_unpack("<7f", data)))
            self.assertTrue(all(math.isfinite(x) for channel in channels for x in channel))
            bed, surface, foam, wet, vx, vy, rock = channels
            for channel in (foam, wet, rock):
                self.assertTrue(0 <= min(channel) <= max(channel) <= 1)
            self.assertTrue(any(b > s for b, s in zip(bed, surface)))
            self.assertGreater(bed[14*64+20], 0.7)  # main rock
            self.assertGreater(rock[14*64+20], 0.8)
            self.assertLess(bed[-1], -3)
            self.assertGreater(max(foam), 0.1)
            self.assertLess(min(vy), -0.2)
            self.assertGreater(max(vy), 0.2)
            self.assertTrue(all(f == 0 for b, s, f in zip(bed, surface, foam) if b >= s))
            fields.append(channels)
        first, last = fields[0], fields[-1]
        for i in (0, 6):
            self.assertEqual(first[i], last[i])
        for i in (1, 2, 3, 4, 5):
            self.assertNotEqual(first[i], last[i])
        self.assertTrue(any((a > z) != (b > z) for a,b,z in zip(first[1], last[1], first[0])))

    def test_row_partition_and_seed(self):
        a = self.solve("one", 2, 1)
        self.assertEqual(a, self.solve("two", 2, 2))
        self.assertNotEqual(a, self.solve("other-seed", 2, 1, 43))

    def test_reject_existing_or_invalid(self):
        work = self.root / "invalid"
        work.mkdir()
        for args in (("0","1","24","1","0"), ("32","1","0","1","1"), ("32","1","24","0","0")):
            proc = subprocess.run([self.binary, work, *args], capture_output=True)
            self.assertNotEqual(proc.returncode, 0)
        self.assertFalse(list(work.iterdir()))
        file = work / "frame-000001.f32"
        file.write_bytes(b"keep")
        proc = subprocess.run([self.binary, work, "32","1","24","1","0"], capture_output=True)
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(file.read_bytes(), b"keep")


if __name__ == "__main__":
    unittest.main()
