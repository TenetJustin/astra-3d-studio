"""Small real cache. On macOS also compile Swift and compare the Metal result."""
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
DEPS = all(importlib.util.find_spec(n) for n in ("numpy", "PIL"))
if DEPS:
    import numpy as np
    from PIL import Image
    sys.path.insert(0, str(SCRIPTS))
    import field_cache
    import optics


@unittest.skipUnless(DEPS, "Requires NumPy and Pillow")
class OpticsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cache = self.root / 'cache'
        self.cache.mkdir()
        # Deliberately not a multiple of the GPU workgroup width.
        self.a = np.random.default_rng(42).random((17, 19, 7)).astype('<f4')
        self.a[..., 0] = -3 * self.a[..., 0]
        self.a[0, :5] = [
            [0, -1, 0, 0, 0, 0, 0], [0, 0, 0, 1, 0, 0, 0],
            [0, 3, 0, 1, 0, 0, 0], [0, 3, 1, 1, 0, 0, 0], [0, 1, 0, 0, 0, 0, 0]]
        self.a.tofile(field_cache.grid_file(self.cache, 1))
        field_cache.seal(self.cache, dict(schema='astra-grid/1', dtype='<f4', width=19, height=17,
                                         frames=1, fps=24, fields=optics.FIELDS))

    def run_cli(self, target, device, ok=True):
        proc = subprocess.run([sys.executable, SCRIPTS / 'optics.py', '--cache', self.cache,
                               '--device', device, '--out', self.root / target],
                              capture_output=True, text=True, timeout=180)
        self.assertEqual(proc.returncode == 0, ok, proc.stderr)
        return json.loads(proc.stdout) if ok else proc.stderr

    def test_cpu(self):
        result = self.run_cli('preview', 'cpu')
        self.assertIsNone(result['max_abs_error'])
        out = self.root / 'preview'
        depth = np.load(out / 'depth.npy', allow_pickle=False)
        np.testing.assert_array_equal(depth[::-1], np.maximum(0, self.a[..., 1] - self.a[..., 0]))
        with Image.open(out / 'color.png') as im:
            colors = np.asarray(im)[-1]
            self.assertGreater(colors[0].mean(), colors[1].mean())  # dry vs wet sand
            self.assertGreater(colors[2, 2], colors[2, 0])           # deep water
            self.assertGreater(colors[3].mean(), colors[2].mean())  # foam
        with Image.open(out / 'depth.png') as im:
            self.assertEqual(im.getpixel((2, 16)), 153)
        self.assertIn('new output', self.run_cli('preview', 'cpu', False))
        field_cache.grid_file(self.cache, 1).write_bytes(b'changed')
        self.assertIn('changed', self.run_cli('bad', 'cpu', False))

    def test_absorption_and_guard(self):
        # Normal incidence. Subtracting the opaque case isolates bed transmission.
        p = np.array([1., .5, 0., 2., 1., 0., 0., 1.], dtype='<f4')
        cell = self.a[:1, 4:5]
        transparent = optics.reference(cell, np.array([0., 0., 0., *p[3:]]))
        opaque = optics.reference(cell, np.array([100., 100., 100., *p[3:]]))
        rgbd, _ = optics.evaluate(cell, p)
        ratio = (rgbd[..., :3] - opaque[..., :3]) / (transparent[..., :3] - opaque[..., :3])
        np.testing.assert_allclose(ratio[0, 0], np.exp(-2 * p[:3]), atol=2e-5)
        rgbd[0, 0, 0] += 0.01
        with self.assertRaisesRegex(ValueError, 'differs'):
            optics.evaluate(cell, p, rgbd)

    @unittest.skipIf(sys.platform == 'darwin', "Only applies outside macOS")
    def test_no_silent_cpu_fallback(self):
        self.assertIn("requires macOS", self.run_cli("bad", "metal", False))
        self.assertFalse((self.root / "bad").exists())

    @unittest.skipUnless(sys.platform == 'darwin' and shutil.which('swiftc'),
                         "Requires macOS, swiftc, Apple SDK and Metal hardware")
    def test_metal(self):
        report = self.run_cli('gpu', 'metal')
        self.assertTrue(report['metal_device'])
        self.assertEqual(report['checked_pixels'], self.a.shape[0] * self.a.shape[1])
        self.assertIsNotNone(report['max_abs_error'])
        self.run_cli('cpu', 'cpu')
        for name in ('color.png', 'depth.png'):
            with Image.open(self.root / 'cpu' / name) as a, Image.open(self.root / 'gpu' / name) as b:
                np.testing.assert_allclose(np.asarray(a), np.asarray(b), atol=1, rtol=0)
