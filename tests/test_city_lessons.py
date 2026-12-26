"""End-to-end evidence recording against the real pack compiler and verifier."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT/'scripts/city_lessons.py'


class LessonTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.library = self.root/'library'
        self.pack = self.root/'pack'
        self.build(self.pack)

    def build(self, pack, collision=False):
        route = ROOT/'assets/city/park-route.json'
        if collision:
            route = self.root/'collision.json'
            route.write_text(json.dumps(dict(keys=[dict(time=0, eye=[27,2,31], target=[40,2,31])])))
        subprocess.run([sys.executable, ROOT/'scripts/city.py', 'build', ROOT/'assets/starter/site.json',
                        '--route', route, '--out', pack], capture_output=True, check=True)

    def invoke(self, *argv, ok=True, library=None):
        result = subprocess.run([sys.executable, TOOL, *argv, '--library', library or self.library],
                                text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode == 0, ok, result.stderr)
        return json.loads(result.stdout) if ok else result.stderr

    def test_search_and_retest(self):
        note = self.invoke('record',self.pack,'--tag','滨水','--tag','Park','--issue','桥下净空',
                           '--preference','低机位','--pending','检查反光')['lesson']
        self.assertEqual(note['authorNotes']['result'], 'unverified')
        self.assertIn('检查反光', note['pending'])
        self.assertGreater(note['budget']['memoryMiB'], 0)
        self.assertEqual(note['plan']['collisions'], 0)
        self.assertEqual(len(note['checksSha256']), 64)
        bad = self.root/'second'
        self.build(bad, True)
        second = self.invoke('record', bad, '--tag','滨水','--retest','穿过外墙','--result','fail')['lesson']
        self.assertIn('collision', second['tags'])
        self.assertEqual(second['plan']['firstCollisions'][0]['id'], 'court')
        self.assertEqual(self.invoke('search','--limit','1')[0]['lesson'], second)
        found = self.invoke('search','--tag','滨水','--tag','PARK','--query','净空')
        self.assertEqual([f['lesson'] for f in found], [note])
        self.assertEqual(self.invoke('search','--tag','collision','--query','桥下净空'), [])

    def test_no_execution_or_private_library_inside_skill(self):
        self.invoke('record', self.pack, library=ROOT/'tests', ok=False)
        self.invoke('record', self.pack, library=self.pack, ok=False)
        self.invoke('record', self.pack, '--result','pass', ok=False)
        self.assertFalse(self.library.exists())
        marker = self.root/'never'
        row = self.invoke('record', self.pack, '--fix',f'$(touch {marker})')
        self.assertEqual(self.invoke('search')[0], row)
        self.assertFalse(marker.exists())
        path = self.library/row['file']
        path.write_bytes(path.read_bytes() + b' ')
        self.assertIn('Changed', self.invoke('search',ok=False))

    def test_reject_changed_pack(self):
        for path in [next((self.pack/'tiles').glob('*.json')), self.pack/'plan.json', self.pack/'checks.json']:
            old = path.read_bytes()
            path.write_bytes(b'{}')
            self.invoke('record', self.pack, ok=False)
            self.assertFalse(self.library.exists())
            path.write_bytes(old)


if __name__ == '__main__':
    unittest.main()
