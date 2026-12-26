"""A real camera, approval failure, preview, damaged checkpoint and final movie."""
import copy
import csv
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import take
from preflight import blender_path
sys.path.pop(0)

PLAN = take.read(SCRIPTS.parent / "assets/take.json")
BLENDER = shutil.which(blender_path())
MOVIE = shutil.which("ffmpeg") and shutil.which("ffprobe")


class PlanTest(unittest.TestCase):
    def test_budget(self):
        take.validate(PLAN)
        result = take.estimate(PLAN, [], 8, 900, 0, 0)
        self.assertEqual(result["budget_s_per_frame"], 24)
        self.assertNotIn("fits_time", result)
        rows = [dict(frame=n, fingerprint="f", requested="METAL", fps=60, bytes=8,
                     seconds=100 if n in (1, 430) else 10 if n < 430 else 40)
                for n in take.targets(PLAN)]
        stats = take.pilot_stats(PLAN, rows)
        result = take.estimate(PLAN, stats, 8, 900, 2**30, 8)
        self.assertEqual(result["weighted_s_per_frame"], 19)
        self.assertEqual(result["estimate_s"], 81 + 900 * 19)
        self.assertTrue(result["slow_risk"] and result["fits_time"])
        self.assertFalse(result["fits_disk"])
        self.assertFalse(take.estimate(PLAN, stats, 4, 900, 0, 8)["fits_time"])
        for override in [dict(requested="CPU"), dict(seconds=float("nan")), dict(fps=30),
                         dict(fingerprint="other"), dict(frame=17)]:
            with self.assertRaises(ValueError):
                take.pilot_stats(PLAN, [{**rows[0], **override}, *rows[1:]])

    def test_plan_schema(self):
        for override in [dict(reserve=1), dict(device="auto"), dict(start=2),
                         dict(end=432), dict(extra_gib=-1), dict(fps=True), dict(baked="yes"),
                         dict(windows=[dict(start=1, count=3, weight=1)]),
                         dict(windows=[dict(start=1, count=4, weight=0.4)]),
                         dict(windows=[dict(start=1, count=4, weight=0.5)] * 2)]:
            with self.assertRaises(ValueError):
                take.validate({**PLAN, **override})

    def test_preflight_no_device(self):
        command = [sys.executable, SCRIPTS / "preflight.py", "--blender", "absent-blender-test"]
        proc = subprocess.run(command + ["--require-metal"], capture_output=True, text=True)
        self.assertNotEqual(proc.returncode, 0)
        result = json.loads(proc.stdout)
        self.assertFalse(result["metal_detected"])
        self.assertIn("blender", result["missing_on_this_host"])


SCENE = """
import bpy,os
s=bpy.context.scene
s.render.engine="CYCLES"
s.cycles.samples=1
s.cycles.use_denoising=False
s.render.fps=60
s.render.resolution_x=s.render.resolution_y=48
s.render.resolution_percentage=100
s.frame_end=12
bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath("shot.blend"))
"""


@unittest.skipUnless(BLENDER and MOVIE, "Needs Blender, FFmpeg, ffprobe")
class TakeTest(unittest.TestCase):
    def test_pipeline(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)

        def call(args, ok=True):
            proc = subprocess.run(args, cwd=root, capture_output=True, text=True, timeout=120,
                                  env={**os.environ, "PWD": str(root), "BLENDER": BLENDER})
            self.assertEqual(proc.returncode == 0, ok, (proc.stdout+proc.stderr)[-1700:])
            return proc.stdout

        call([BLENDER, "-b", "--factory-startup", "--disable-autoexec",
              "--python-exit-code", "1", "--python-expr", SCENE])
        cfg = copy.deepcopy(PLAN)
        cfg.update(device="CPU", end=12, motion="motion.json", extra_gib=0,
                   windows=[dict(start=1, count=4, weight=1)])
        take.save(root / "p.json", cfg)
        take.save(root / "motion.json", {"checks": [dict(id="prop", target=dict(object="Cube"),
                                                       start=1, end=12, max_drift=0.01)]})

        def stage(mode, ok=True, hours="1", extra=()):
            return call([sys.executable, SCRIPTS / "take.py", mode, "p.json",
                         "--out", "out", "--hours", hours, *extra], ok)

        stage("pilot")
        folder = root / "out/frames"
        shot = root / "out"
        proof = take.read(shot / "proof.json")
        self.assertEqual(4, len(proof["samples"]))
        self.assertTrue(take.read(shot / "motion.json")["ok"])
        stage("render", False)
        stage("pilot", False, extra=("--resume-pilot",))
        self.assertEqual(len(list(folder.glob("*.png"))), 4)
        review = shot / "review.csv"
        with review.open(newline="", encoding="utf8") as f:
            header, row = list(csv.reader(f))
        row[1:5] = ["通过", "通过", "test fixture", "synthetic decision for regression only"]
        with review.open("w", newline="", encoding="utf8") as f:
            csv.writer(f).writerows([header, row])
        stage("render", False, hours="0.00000001")
        stage("preview")
        # Last summary was lost. Per-frame records must suffice.
        (folder / "timings.json").unlink()
        self.assertEqual(json.loads(stage("estimate"))["frames_left"], 4)
        movie = [sys.executable, SCRIPTS / "movie.py", folder]
        args = ["--fps", "30", "--count", "6", "--step", "2"]
        self.assertEqual(int(json.loads(call([*movie, "half.mp4", *args]))["nb_read_frames"]), 6)
        stage("render")
        self.assertEqual(json.loads(stage("estimate"))["frames_left"], 0)
        call([*movie, "full.mp4", "--srgb", "--fps", "60", "--count", "12"])
        record = folder / "records/000002.json"
        record.rename(folder / "interrupted")
        stage("render", False)
        (folder / "interrupted").rename(record)
        (folder / "frame-000002.png").write_bytes(b"corrupted")
        stage("render", False)
        call([*movie, "bad.mp4", "--step", "0", "--count", "1"], False)


if __name__ == "__main__":
    unittest.main()
