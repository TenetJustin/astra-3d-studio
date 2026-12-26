"""Motion diagnostics using a moving platform, a constrained grip and a slipping hand."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


BLENDER = shutil.which(os.environ.get("BLENDER", "blender"))
SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "motion_check.py"
SCENE = """
import bpy, math, os
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.render.fps, scene.render.fps_base = 24, 1.001
scene.frame_start, scene.frame_end = 1, 7

def empty(name):
    obj = bpy.data.objects.new(name, None)
    scene.collection.objects.link(obj)
    return obj

platform, cup, link, spike = map(empty, ("Platform", "Cup", "Link", "Spike"))
cup.constraints.new("COPY_TRANSFORMS").target = platform
bpy.ops.object.armature_add(location=(0.2, 0.1, 0))
rig = bpy.context.object
rig.name = "Rig"
rig.parent = platform
hand = rig.pose.bones[0]
hand.name = "Hand.R"
for frame, x in enumerate((0, 4, 8, 12, 10, 8, 6), 1):
    platform.location.x = 3*frame
    platform.rotation_euler.z = frame*math.pi/6
    platform.keyframe_insert("location", frame=frame)
    platform.keyframe_insert("rotation_euler", frame=frame)
    hand.location.x = 0.02 if frame == 5 else 0
    hand.keyframe_insert("location", frame=frame)
    link.location.x = x
    link.keyframe_insert("location", frame=frame)
for frame, x in [(2,0), (2.5,1), (3,0)]:
    spike.location.x = x
    spike.keyframe_insert("location", frame=frame)
bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath('shot.blend'))
"""

GRIP = dict(id="grip", target=dict(object="Rig", bone="Hand.R", point=[0, 0.15, 0]),
            relative_to=dict(object="Cup", point=[0.2, 0.1, 0.15]),
            start=1, end=4, max_drift=0.002, max_distance=0.002)
LINK = dict(id="link", target=dict(object="Link"), start=1, end=4, max_velocity_jump=1.0)


@unittest.skipUnless(BLENDER, "Blender is required for animation checks")
class MotionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.root = Path(folder.name)
        cls.command = [BLENDER, "-b", "--factory-startup", "--disable-autoexec",
                       "--python-exit-code", "1", "-t", "2"]
        cls.options = dict(cwd=cls.root, env={**os.environ, "PWD": str(cls.root)},
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=90)
        run = subprocess.run([*cls.command, "--python-expr", SCENE], **cls.options)
        if run.returncode:
            raise RuntimeError(run.stdout)

    def check(self, specs, *, steps=1, ok=True, strict=True):
        config = self.root / "motion.json"
        config.write_text(json.dumps(dict(checks=specs, substeps=steps)), encoding="utf-8")
        output = self.root / (self._testMethodName+".json")
        run = subprocess.run([*self.command, self.root/"shot.blend", "-P", SCRIPT, "--", "--config", config,
                              "--out", output, "--trace", *(["--strict"] if strict else [])], **self.options)
        self.assertEqual(run.returncode == 0, ok, run.stdout)
        return json.loads(output.read_text(encoding="utf-8")) if output.exists() else run.stdout

    def test_moving_grip_and_fast_uniform_motion(self):
        report = self.check([GRIP, LINK])
        self.assertTrue(report["ok"])
        grip, link = report["checks"]
        self.assertLess(grip["peaks"]["max_distance"]["value"], 0.00001)
        self.assertEqual(link["positions"][-1], [4, 12, 0, 0])
        self.assertAlmostEqual(link["peaks"]["max_speed"]["value"], 4*24/1.001, places=4)
        self.assertAlmostEqual(link["peaks"]["max_velocity_jump"]["value"], 0)

    def test_slip_and_reversal(self):
        report = self.check([dict(GRIP, end=6), dict(LINK, end=7)], ok=False)
        self.assertFalse(report["ok"])
        grip, link = report["checks"]
        self.assertEqual({v["frame"] for v in grip["violations"]}, {5})
        self.assertAlmostEqual(grip["peaks"]["max_drift"]["value"], 0.02, places=5)
        self.assertEqual([v["frame"] for v in link["violations"]], [4])
        self.assertAlmostEqual(link["peaks"]["max_velocity_jump"]["value"], 6*24/1.001, places=4)

    def test_subframe_and_report_only_mode(self):
        report = self.check([dict(id="blink", target=dict(object="Spike"), start=2, end=3,
                                  max_drift=0.1)], steps=2, strict=False)
        self.assertFalse(report["ok"])
        check, = report["checks"]
        self.assertEqual(check["samples"], 3)
        self.assertEqual(check["violations"][0]["frame"], 2.5)

    def test_missing_bone_is_never_a_pass(self):
        log = self.check([dict(GRIP, target=dict(object="Rig", bone="Missing"))], ok=False, strict=False)
        self.assertIn("Unknown pose bone", log)

    def test_short_interval_cannot_skip_velocity_check(self):
        log = self.check([dict(LINK, end=2)], ok=False)
        self.assertIn("requires at least three samples", log)


if __name__ == "__main__":
    unittest.main()
