"""Synthetic controls with exact crop values, moving texture, one flash and lost tracking."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

try:
    import numpy as np
    from PIL import Image
except ImportError:
    Image = None

try:
    import cv2
except ImportError:
    cv2 = None

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "visual_check.py"


@unittest.skipUnless(Image, "Requires Pillow and NumPy")
class VisualCheckTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def check(self, *args, output="review", code=0):
        p = subprocess.run([sys.executable, SCRIPT, *args, "--out", output], cwd=self.root,
                           text=True, capture_output=True, timeout=30)
        self.assertEqual(p.returncode, code, p.stdout + p.stderr)
        if code in (0, 3):
            result = json.loads((self.root / output / "report.json").read_text(encoding="utf8"))
            self.assertEqual(result["visual"], "unreviewed")
            return result

    def test_crops_and_shadow_color(self):
        ref = Image.new("RGB", (64, 40), (250, 250, 250))
        ref.paste((64, 64, 64), (12, 8, 36, 24))
        ref.save(self.root / "ref.png")
        Image.new("RGB", (48, 64), (80, 64, 54)).save(self.root / "model.png")
        cmd = ("still", "ref.png", "model.png", "--roi", "2", "5", "24", "16")
        self.check(*cmd, code=2)
        result = self.check(*cmd, "--reference-roi", "12", "8", "24", "16", "--conditions", "灰墙")
        self.assertEqual(result["common_shadow_pixels"], 24 * 16)
        self.assertAlmostEqual(result["reference"]["metrics"]["Y_p50"], 0.05126946, places=6)
        self.assertEqual(result["render_minus_reference"]["shadow_R_minus_G"], 16)
        self.assertEqual(result["render_minus_reference"]["shadow_B_minus_G"], -10)
        self.assertEqual(result["conditions"], "灰墙")
        with Image.open(self.root / "review" / "pair.png") as pair:
            self.assertEqual(pair.size, (48, 16))
            self.assertEqual(pair.getpixel((23, 4)), (64, 64, 64))
            self.assertEqual(pair.getpixel((24, 4)), (80, 64, 54))
        self.check(*cmd, "--reference-roi", "12", "8", "24", "16", code=2)

    def test_missing_shadow_and_invalid_roi(self):
        Image.new("RGB", (48, 48), "white").save(self.root / "ref.jpg")
        cmd = ("still", "ref.jpg", "ref.jpg", "--roi", "0", "0", "48")
        self.check(*cmd, "49", code=2)
        result = self.check(*cmd, "48", code=3)
        self.assertEqual(result["shadows"], "insufficient")
        self.assertNotIn("shadow_B_minus_G", result["render"]["metrics"])

    def sequence(self, name, start=1, flash=0, flat=False, occlude=False):
        folder = self.root / name
        folder.mkdir()
        pixels = np.random.default_rng(112).integers(30, 177, (96, 112), dtype=np.uint8)
        for i in range(7):
            frame = np.roll(pixels, i, axis=1)
            if flat or (occlude and i == 3):
                frame[:] = 80
            if i == 3:
                frame += flash
            Image.fromarray(frame).save(folder / f"frame-{start+i:06d}.png")

    temporal = ("flicker", "test", "--count", "7", "--fps", "60", "--roi", "8", "8", "80", "80")

    @unittest.skipUnless(cv2, "Requires OpenCV")
    def test_aligned_flash(self):
        self.sequence("test", flash=30)
        self.sequence("ref", start=101)
        compare = (*self.temporal, "--reference", "ref", "--reference-start", "101")
        self.check(*compare, code=2)
        r = self.check(*compare, "--conditions", "identical pan and exposure")
        self.assertEqual(r["status"], "measured")
        hot = r["hot_frames"][0]
        self.assertEqual((hot["frame"], hot["reference_frame"]), (4, 104))
        self.assertAlmostEqual(hot["p95"], 30, delta=1)
        self.assertLess(hot["reference_p95"], 1)
        self.assertGreater(hot["p95_delta"], 29)
        self.assertGreater(hot["valid_fraction"], 0.5)
        self.assertLess(r["frames"][0]["p95"], 1)

    @unittest.skipUnless(cv2, "Requires OpenCV")
    def test_flat_and_occluded_regions(self):
        self.sequence("test", occlude=True)
        partial = self.check(*self.temporal, code=3)
        self.assertEqual(partial["status"], "partial")
        self.assertEqual(partial["unmeasured_frames"], [3, 4, 5])
        self.assertNotIn("p95", partial["frames"][2])
        self.sequence("blank", flat=True)
        missing = self.check("flicker", "blank", *self.temporal[2:], output="blank-result", code=3)
        self.assertEqual(missing["status"], "insufficient")
        self.assertEqual(missing["hot_frames"], [])
        self.check(*self.temporal, "--start", "2", output="missing-frame", code=2)
