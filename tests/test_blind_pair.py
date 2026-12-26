"""Test the public blind-pair CLI with real PNGs and deliberately invalid inputs."""
import csv
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

try:
    from PIL import Image, PngImagePlugin
except ImportError:
    Image = None


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "blind_pair.py"


@unittest.skipUnless(Image, "The blind review tool requires Pillow")
class BlindPairTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / "blind"
        self.sources = [self.root / "secret-old", self.root / "secret-new"]
        self.frames = [1, 4, 6]
        for idx, folder in enumerate(self.sources):
            folder.mkdir()
            tags = PngImagePlugin.PngInfo()
            tags.add_text("File", str(folder))
            tags.add_text("Author", "hidden-author", zip=True)
            tags.add(b"sRGB", b"\x00")
            for frame in self.frames:
                image = Image.new("RGBA", (7, 5), (idx*150, frame, 25, 255))
                image.save(folder / f"frame-{frame:06d}.png", pnginfo=tags, dpi=(96,96))
        self.last = self.sources[1] / "frame-000006.png"

    def invoke(self, ok, frames=None):
        proc = subprocess.run([sys.executable, SCRIPT, *self.sources, "--out", self.out, "--frames",
                               *map(str, frames or self.frames)], capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode == 0, ok, proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)
        return proc.stderr

    def test_reversal_mapping_and_no_metadata(self):
        self.invoke(True)
        key = json.loads((self.out/"director.json").read_text(encoding="utf8"))
        first, second = [key["mapping"][k] for k in ("review", "reverse")]
        self.assertEqual(set(first.values()), {"A", "B"})
        self.assertEqual(second, {"left": first["right"], "right": first["left"]})
        for pack, mapping in key["mapping"].items():
            folder = self.out / pack
            self.assertEqual({p.name for p in folder.iterdir()}, {"left", "right", "verdict.csv"})
            with (folder/"verdict.csv").open(encoding="utf-8-sig", newline="") as f:
                rows = list(csv.reader(f))
            self.assertIn("平手/都不合格", rows[0][1])
            self.assertEqual(rows[1:], [[str(n), "", "", ""] for n in self.frames])
            for side, label in mapping.items():
                for frame in self.frames:
                    name = f"frame-{frame:06d}.png"
                    output = folder / side / name
                    original = Path(key["sources"][label]) / name
                    with Image.open(output) as im, Image.open(original) as src:
                        self.assertEqual(im.info, {})
                        self.assertEqual(im.size, src.size)
                        self.assertEqual(im.tobytes(), src.convert("RGB").tobytes())
                    for path, field in ((output, "clean_sha256"), (original, "source_sha256")):
                        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(),
                                         key["frames"][name][label][field])
            for p in folder.rglob("*"):
                if p.is_file():
                    self.assertFalse(p.is_symlink())
                    self.assertNotIn(str(self.root).encode(), p.read_bytes())
                    self.assertNotIn(b"hidden-author", p.read_bytes())

    def test_bad_frames_leave_no_pack(self):
        for failure in ("missing", "damaged", "size", "alpha", "depth", "gamma", "profile"):
            with self.subTest(failure=failure):
                if failure == "missing":
                    self.last.unlink()
                elif failure == "damaged":
                    self.last.write_bytes(b"broken")
                elif failure == "size":
                    Image.new("RGB", (8,5)).save(self.last)
                elif failure == "alpha":
                    Image.new("RGBA", (7,5)).save(self.last)
                elif failure == "depth":
                    Image.new("I;16", (7,5)).save(self.last)
                elif failure == "gamma":
                    tags = PngImagePlugin.PngInfo()
                    tags.add(b"gAMA", (100000).to_bytes(4, "big"))
                    Image.new("RGB", (7,5)).save(self.last, pnginfo=tags)
                else:
                    Image.new("RGB", (7,5)).save(self.last, icc_profile=b"not standard")
                self.invoke(False)
                self.assertFalse(self.out.exists())

    def test_duplicate_frames_and_existing_output(self):
        self.invoke(False, [1, 1])
        self.assertFalse(self.out.exists())
        self.out.mkdir()
        self.invoke(False)
        self.assertEqual(list(self.out.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
