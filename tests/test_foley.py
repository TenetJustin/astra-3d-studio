"""Synthetic fixtures for timing, independent layers and acoustic direction."""
import importlib.util
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import wave

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts' / 'foley.py'
if importlib.util.find_spec("numpy"):
    import numpy as np
    spec = importlib.util.spec_from_file_location("foley", SCRIPT)
    foley = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(foley)


def event(frame, kind='surf', **kwargs):
    e = dict(frame=frame, kind=kind, distance=5, particles=550, speed=1.7, pan=0., impact=0.5)
    e.update(kwargs)
    return e


@unittest.skipUnless(importlib.util.find_spec("numpy"), "Requires NumPy")
class FoleyTest(unittest.TestCase):
    def test_timeline_and_file_safety(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / 'measurements.json'
            out = Path(tmp) / 'test.wav'
            events = [event(30, 'impact', distance=60), event(7, 'impact', distance=21.4375, pan=-0.8)]
            src.write_text(json.dumps(dict(fps='30000/1001', frames=30, events=events)), 'utf8')
            cmd = [sys.executable, SCRIPT, src, "--out", out, "--solo", "impact"]
            stats = json.loads(subprocess.check_output(cmd))
            self.assertEqual(stats['delayed_past_end'], 1)
            with wave.open(str(out)) as audio:
                self.assertEqual(audio.getparams()[:4], (2, 2, 48000, 48048))
                x = np.frombuffer(audio.readframes(48048), '<i2').reshape(-1, 2)
            onset = round(6 * 48000 * 1001 / 30000 + 3000)
            self.assertFalse(x[:onset].any())
            self.assertTrue(x[onset:onset+5].any())
            self.assertGreater(np.linalg.norm(x[:, 0]), 2 * np.linalg.norm(x[:, 1]))
            self.assertFalse(x[-1].any())
            original = out.read_bytes()
            self.assertNotEqual(subprocess.run(cmd, capture_output=True).returncode, 0)
            self.assertEqual(out.read_bytes(), original)

    def synth(self, measurements, listener=(0, 0), yaw=0, seed=31, solo=None):
        data = dict(fps=24, frames=24, events=measurements)
        fps, n, events, _ = foley.schedule(data, listener, yaw, solo)
        y = np.concatenate(list(foley.blocks(events, fps, n, seed, 0)))
        self.assertEqual(y.shape, (48000, 2))
        return y.astype(float)

    def test_surf(self):
        records = [event(n, pan=pan) for n in range(1, 25) for pan in (-0.55, 0, 0.55)]
        y = self.synth(records)
        self.assertTrue(np.array_equal(y, self.synth(records + [event(2, 'impact')], solo='surf')))
        self.assertFalse(np.array_equal(y, self.synth(records, seed=32)))
        self.assertGreater(np.linalg.norm(y), np.linalg.norm(self.synth([dict(e, distance=25) for e in records])))
        self.assertGreater(np.linalg.norm(y), np.linalg.norm(self.synth([dict(e, impact=0.05) for e in records])))
        self.assertLess(np.max(np.abs(y)), 28200)
        self.assertLess(abs(np.corrcoef(y.T)[0, 1]), 0.95)
        power = abs(np.fft.rfft(y[:, 0])) ** 2
        for lo, hi in ((30, 180), (180, 1400), (1400, 9000)):
            self.assertGreater(power[lo:hi].sum(), 0.02 * power.sum())
        delta = np.abs(np.diff(y, axis=0))
        self.assertLess(delta[foley.HOP-1::foley.HOP].mean(), 2 * delta.mean())

    def test_listener_and_silence(self):
        impacts = [event(1, 'impact', distance=8, pan=0)]
        left = self.synth(impacts, yaw=90)
        right = self.synth(impacts, listener=(-8, 0))
        self.assertGreater(np.linalg.norm(left[:, 0]), np.linalg.norm(left[:, 1]))
        self.assertLess(np.linalg.norm(right[:, 0]), np.linalg.norm(right[:, 1]))
        self.assertFalse(self.synth(impacts, solo='surf').any())
        self.assertLess(np.argmax(right[:, 1] != 0), np.argmax(self.synth(
            impacts, listener=(-16, 0))[:, 1] != 0))
        self.assertEqual(next(foley.blocks([], 24, 10**9, 3, 0)).shape, (foley.HOP, 2))

    def test_invalid_inputs(self):
        for bad in (event(0), event(25), event(1, "other"), event(1, distance=-1), event(1, pan=1.2),
                    event(1, particles=1.2), event(1, speed=math.nan), event(1, impact=1.1)):
            with self.subTest(event=bad), self.assertRaises(ValueError):
                self.synth([bad])
        with self.assertRaises(ValueError):
            foley.schedule(dict(fps=1, frames=10**8, events=[]), (0, 0), 0, None)
