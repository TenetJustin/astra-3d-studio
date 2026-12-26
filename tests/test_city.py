"""Shot scheduling, geospatial conventions, data integrity and continuous collisions."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'scripts'))
from city import building_cost, check_extra, split, verify
from city_plan import blocked, ground_hit, plan

DEMO = ROOT/'assets/city'
SITE = ROOT/'assets/starter/site.json'


def rect(x, z, w=4, d=4):
    return dict(outer=[[x,z],[x+w,z],[x+w,z+d],[x,z+d]], holes=[])


def tile(k, z):
    return dict(id=k, box=[-1, 0, z-2, 1, 15, z], triangles=[10,20,30,50,80], bytes=100)


def route(*positions, **params):
    return dict(keys=[dict(eye=[0,5,z], target=[0,4,z-5], time=i) for i,z in enumerate(positions)],
                hz=1, **params)


def flight(keys, tiles, buildings=None):
    return plan(keys, tiles, {t['id']: dict(buildings=buildings or []) for t in tiles}, 'city')


class PlannerTest(unittest.TestCase):
    def test_load_hold_drop_prefetch(self):
        tiles = [tile('a', 0),tile('b', -77),tile('c', 120)]
        shots = flight(route(40,49,58,30,lead=1,far=120), tiles)['steps']
        def levels(i, field):
            return {e['id']:e['lod'] for e in shots[i][field]}
        self.assertEqual([levels(i,'visible')['a'] for i in range(4)],[4,4,3,4])
        self.assertNotIn('c', levels(0,'visible'))
        self.assertIn('b', levels(0,'visible'))
        self.assertNotIn('b', levels(1,'visible'))
        self.assertIn('b', levels(2,'prefetch'))
        for step in shots:
            keys = [(x['id'],x['lod']) for x in step['visible']+step['prefetch']]
            self.assertEqual(len(set(keys)),len(keys))

    def test_reserve_visible_before_detail(self):
        tiles = [tile('far', -12), tile('near', 0)]
        shot = flight(route(10,triangles=90), tiles)
        s=shot['steps'][0]
        self.assertEqual([(x['id'],x['lod']) for x in s['visible']], [('near',4),('far',0)])
        self.assertEqual(shot['summary']['reduced'],1)
        with self.assertRaisesRegex(ValueError, 'LOD0'):
            flight(route(10,triangles=19), tiles)
        tiles[0]['bytes'] = 20000
        with self.assertRaisesRegex(ValueError, 'LOD0'):
            flight(route(10,memoryMiB=.05), tiles)

    def test_clearance_courtyard_and_continuous_motion(self):
        obj = dict(id='b',height=20,**rect(0,0,14,14))
        obj['holes'] = [rect(2,2,10,10)['outer']]
        self.assertFalse(blocked([3,1,4],[8,2,5],obj))
        self.assertTrue(blocked([-20,1,3],[30,1,3],obj))
        self.assertFalse(blocked([5,30,5],[5,1,5],obj))
        self.assertTrue(blocked([1,30,1],[1,1,1],obj))
        obj.update(base=[rect(0,0,1,1)],clearance=4)
        self.assertFalse(blocked([-20,1,3],[30,1,3],obj))
        self.assertTrue(blocked([-20,1,.5],[30,1,.5],obj))

    def test_coarse_envelope_and_section_height(self):
        b = dict(id='b',height=12, sections=[dict(**rect(-1,-2,2,2),bottom=7,top=12)],
                 **rect(-1,-2,2,2))
        shot=flight(route(1,-3,triangles=10),[tile('t',0)],[b])
        self.assertEqual(shot['summary']['collisions'][0]['reason'], 'LOD0 closes passage')
        b['height']=20
        with self.assertRaisesRegex(ValueError,'tallest'):
            check_extra(dict(sources=[],buildings=[b]))

    def test_terrain_peak_between_camera_keys(self):
        grid=dict(x0=0,z0=0,step=1,cols=3,rows=2,values=[0,20,0,0,20,0])
        self.assertTrue(ground_hit([0,10,.5],[2,10,.5],grid))
        self.assertFalse(ground_hit([0,21,.5],[2,21,.5],grid))

    def test_unique_ownership_and_cost(self):
        site=json.loads(SITE.read_text())
        chunks=split(site,8)
        self.assertEqual(sum(len(t['buildings']) for t in chunks.values()),len(site['buildings']))
        b=site['buildings'][0]
        self.assertGreater(building_cost(b,4),building_cost(b,0))


class PackTest(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.tmp = Path(td.name)

    def run_pack(self,name,*args,ok=True,site=SITE,route_file=DEMO/'park-route.json'):
        dest=self.tmp/name
        run=subprocess.run([sys.executable,ROOT/'scripts/city.py','build',site,'--route',route_file,
                            '--tile','32','--out',dest,*args],capture_output=True,text=True,timeout=30)
        self.assertEqual(run.returncode==0,ok,run.stderr)
        if not ok:
            self.assertNotIn('Traceback',run.stderr)
        return dest

    def test_route_patch_locality_and_damaged_tiles(self):
        original=self.run_pack('original','--strict')
        patched=self.run_pack('revision','--landmark',DEMO/'loft.json','--strict')
        city, flight=verify(patched)
        self.assertEqual(len(flight['steps']),91)
        self.assertTrue(any(step['prefetch'] for step in flight['steps']))
        files=list((patched/'tiles').glob('*.json'))
        changes=[p for p in files if p.read_bytes()!=(original/'tiles'/p.name).read_bytes()]
        self.assertEqual(len(changes),1)
        self.assertIn('loft',city['patches'])
        changes[0].write_bytes(b'{}')
        with self.assertRaisesRegex(ValueError,'changed'):
            verify(patched)

    def test_reject_invalid_plan_overwrite_and_collision(self):
        pack=self.run_pack('stable')
        self.run_pack('stable',ok=False)
        (pack/'plan.json').write_text('{}')
        with self.assertRaisesRegex(ValueError,'changed'):
            verify(pack)
        path=self.tmp/'walk.json'
        path.write_text(json.dumps(dict(hz=1,keys=[
            dict(eye=[70,2,30],target=[110,2,30],time=0),
            dict(eye=[101,2,30],target=[110,2,30],time=1)])))
        self.assertFalse(self.run_pack('blocked','--strict',route_file=path,ok=False).exists())

    def test_terrain_and_evidence_guards(self):
        src=self.tmp/'terrain.json'
        flat=json.loads(SITE.read_text())
        flat['terrain']=dict(x0=0,z0=0,step=1,cols=64,rows=64,values=[0]*4096)
        src.write_text(json.dumps(flat))
        q=self.tmp/'route.json'
        q.write_text(json.dumps(route(140,triangles=7900)))
        self.assertFalse(self.run_pack('large',site=src,route_file=q,ok=False).exists())
        bad=self.tmp/'invalid.json'
        bad.write_text(json.dumps(dict(id='loft',set=dict(height=42))))
        self.assertFalse(self.run_pack('bad','--landmark',bad,ok=False).exists())


if __name__=='__main__':
    unittest.main()
