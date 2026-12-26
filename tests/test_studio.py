"""End-to-end runs use temporary files, no network and no user startup script."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
BLENDER = shutil.which(os.environ.get("BLENDER", "blender"))
SCRIPTS = ROOT / "scripts"

FIXTURE = """
import bpy
from pathlib import Path
obj = bpy.context.scene.objects['Cube']
obj.name = 'Renamed'
obj['astra_id'] = 'hero'
obj.modifiers.new("Edge", "BEVEL")
mat = bpy.data.materials.new("Wall")
mat.use_nodes = True
obj.data.materials.clear()
obj.data.materials.append(mat)
bpy.ops.mesh.primitive_uv_sphere_add(segments=16, ring_count=8)
head = bpy.context.object
head.name = "Head"
head["astra_id"] = "face"
head.parent = obj
head.data.materials.append(mat)
head.shape_key_add(name='Basis')
smile = head.shape_key_add(name='Smile')
smile.data[8].co.y += 0.05
scene = bpy.context.scene
scene.render.engine = 'CYCLES'
scene.objects['Camera']['astra_id'] = 'cam'
scene.objects['Light']['astra_id'] = 'key'
bpy.ops.wm.save_as_mainfile(filepath=str(Path.cwd() / 'start.blend'))
"""


@unittest.skipUnless(BLENDER, "Needs Blender")
class StudioTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)

    def command(self, args, ok=True):
        result = subprocess.run(args, cwd=self.work, env={**os.environ, "PWD": str(self.work)},
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=180)
        self.assertEqual(result.returncode == 0, ok, result.stdout)
        return result.stdout

    def blender(self, *args, ok=True):
        return self.command([BLENDER, "-b", "--factory-startup", "--disable-autoexec",
                             "--python-exit-code", "1", "-t", "2", *args], ok)

    def read(self, path):
        return json.loads((self.work / path).read_text(encoding="utf-8"))

    def test_edit_by_id_and_legacy_patch(self):
        self.blender("--python-expr", FIXTURE)
        source = self.work / 'start.blend'
        original = hashlib.sha256(source.read_bytes()).digest()
        patch = dict(hero={"modifiers": {"Edge": {"width": 0.08, "segments": 3}},
                           "material": {"roughness": 0.21}},
                     face={"shape_keys": {"Smile": 0.6}}, cam={"data": {"lens": 43}},
                     key={"data": {"energy": 345, "color": [0.85, 0.82, 0.93]}})
        (self.work / 'input.json').write_text(json.dumps(patch))
        self.blender(source, '-P', SCRIPTS / 'scene.py', '--', '--out', 'v2', '--patch',
                     'input.json', '--by-id')
        result = self.read("v2/changes.json")
        self.assertEqual(set(result["observed"]), {"Head", "Renamed", "Camera", "Light"})
        self.assertEqual(result["unrequested"], [])
        self.assertIn('evaluated_geometry', result['changed_fields']['Head'])
        self.assertAlmostEqual(result['after']['Head']['controls']['shape_keys']['Smile'], 0.6)
        self.assertEqual(result['after']['Head']['materials'], ['Wall'])
        self.assertNotEqual(result['after']['Renamed']['materials'], ['Wall'])
        (self.work / 'old.json').write_text('{"Head":{"location":[1,2,3],"scale":[2,2,2]}}')
        self.blender('v2/revision.blend', '-P', SCRIPTS / 'scene.py', '--', '--out', 'legacy',
                     '--patch', 'old.json', '--frames', '1', '--size', '32', '32',
                     '--samples', '1', '--no-denoise')
        self.assertEqual(self.read("legacy/changes.json")["observed"], ["Head"])
        self.assertTrue((self.work / "legacy/frame-000001.png").is_file())
        self.assertEqual(hashlib.sha256(source.read_bytes()).digest(), original)

    def test_nested_output(self):
        self.blender("--python-expr", FIXTURE + """
if hasattr(scene, "compositing_node_group"):
    tree = bpy.data.node_groups.new("Compositor", "CompositorNodeTree")
    scene.compositing_node_group = tree
else:
    scene.use_nodes = True
    tree = scene.node_tree
group = tree.nodes.new("CompositorNodeGroup")
group.node_tree = bpy.data.node_groups.new("Nested", "CompositorNodeTree")
node = group.node_tree.nodes.new("CompositorNodeOutputFile")
bpy.ops.wm.save_as_mainfile(filepath=str(Path.cwd() / "comp.blend"))
""")
        log = self.blender("comp.blend", "-P", SCRIPTS / "scene.py", "--", "--out", "nested",
                           "--frames", "1", "--size", "32", "32", "--samples", "1", ok=False)
        self.assertIn("Review compositor file outputs", log)

    def test_keyframe_override(self):
        self.blender("--python-expr", FIXTURE + """
obj.keyframe_insert(data_path="location", frame=1)
obj.keyframe_insert(data_path="location", frame=40)
bpy.ops.wm.save_as_mainfile(filepath=str(Path.cwd() / "animated.blend"))
""")
        (self.work / "key.json").write_text('{"hero":{"location":[0,0,0.75]}}')
        log = self.blender("animated.blend", "-P", SCRIPTS / "scene.py", "--", "--out", "conflict",
                           "--by-id", "--patch", "key.json", ok=False)
        self.assertIn("location reset", log)
        self.assertFalse((self.work / "conflict/revision.blend").exists())

    def test_scoped_edits(self):
        self.blender("--python-expr", FIXTURE)
        (self.work / 'move.json').write_text('{"hero":{"rotation_deg":[0,0,30]}}')
        args = ['start.blend', '-P', SCRIPTS / 'scene.py', '--', '--patch', 'move.json',
                '--by-id', '--out']
        self.blender(*args, 'blocked', ok=False)
        self.assertEqual(self.read("blocked/changes.json")["unrequested"], ["Head"])
        self.assertFalse((self.work / "blocked/revision.blend").exists())
        self.blender(*args, 'approved', '--allow-affected', 'face')
        self.assertEqual(self.read("approved/changes.json")["allowed_dependents"], ["Head"])

    @unittest.skipUnless(importlib.util.find_spec("PIL"), "Needs Pillow")
    def test_pipeline(self):
        cmd = [sys.executable, SCRIPTS / "studio.py", ROOT / "assets/geometry.json",
               "--blender", BLENDER, "--out", "demo", "--patch", ROOT / "assets/vase-patch.json",
               "--by-id", "--glb", "--require-closed", "--require-uv", "--require-material",
               "--views", "front", "--modes", "material", "--samples", "1", "--size", "64"]
        self.command(cmd)
        report = self.read("demo/report.json")
        self.assertEqual(report['technical'], 'passed')
        self.assertEqual(report['visual'], 'unreviewed')
        self.assertEqual(self.read("demo/edit/changes.json")["observed"], ["Vase"])
        self.assertTrue(self.read("demo/export/glb-validation.json")["passed"])
        for file in ["views/material-front.png", "comparison.png", "export/scene.glb"]:
            self.assertGreater((self.work / "demo" / file).stat().st_size, 0)
        self.command(cmd, ok=False)
        self.assertEqual(self.read("demo/report.json"), report)


if __name__ == '__main__':
    unittest.main()
