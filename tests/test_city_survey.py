"""Round trips for synthetic, metric survey fixtures. No point-cloud dependency."""
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / 'scripts/city_survey.py'


def las(path, points, fmt):
    # Build small LAS 1.2 format 3 and LAS 1.4 format 6 examples. Different flag offsets.
    size, stride = (227, 34) if fmt == 3 else (375, 30)
    header = bytearray(size)
    header[:4] = b'LASF'
    header[24:26] = bytes([1, 2 if fmt == 3 else 4])
    struct.pack_into('<HI', header, 94, size, size)
    struct.pack_into('<BH', header, 104, fmt, stride)
    struct.pack_into('<I' if fmt == 3 else '<Q', header, 107 if fmt == 3 else 247, len(points))
    struct.pack_into('<6d', header, 131, .01, .01, .01, 1000., 2000., 40.)
    with path.open('wb') as stream:
        stream.write(header)
        for x, z, h, cls, flag in points:
            record = bytearray(stride)
            struct.pack_into('<iii', record, 0, round(x*100), round(-z*100), round(h*100))
            record[15] = cls
            if fmt == 3:
                record[15] |= flag << 5
            else:
                record[14] = flag
            stream.write(record)


class SurveyTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.site = self.root/'site.json'
        self.out = self.root/'new.json'
        poly = dict(outer=[[0,0],[10,0],[10,10],[0,10]], holes=[])
        self.data = dict(title='synthetic', unit='m', sources=[], boundary=[poly], trees=[], roads=[],
                         water=[], buildings=[dict(**poly, id='a', name='house', note='fixture',
                             height=10, level='待核', sourceIds=[], evidence={'height':{'method':'estimate'}})])
        self.grid = self.root/'dem.json'
        self.grid.write_text(json.dumps(dict(cols=2, rows=2, step=10, x0=0, z0=0, values=[2]*4)))
        self.xyz = self.root/'scan.xyz'

    def check(self, *argv, fail=False):
        self.site.write_text(json.dumps(self.data))
        cmd = [sys.executable, CLI, self.site, '--out', self.out, *argv]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
        self.assertEqual(r.returncode == 0, not fail, r.stderr)
        self.assertEqual(json.loads(self.site.read_text()), self.data)
        if fail:
            self.assertNotIn('Traceback', r.stderr)
            return r.stderr
        data = json.loads(self.out.read_text())
        self.assertEqual(json.loads(r.stdout), data['survey'])
        self.out.unlink()
        return data

    def test_las_offsets_and_flags(self):
        path = self.root/'survey.las'
        pts = [(i, -1, 2, 2, 0) for i in range(1, 8)]
        pts += [(i, 1, 12.5, 6, 0) for i in range(1, 8)]
        pts += [(3, 2, 34, 6, 0), (9, 1, 70, 6, 1), (9, 2, 71, 6, 4), (9, 3, 56, 5, 0)]
        for fmt in (3, 6):
            las(path, pts, fmt)
            data = self.check('--points',path,'--origin','1000','2000','40','--apply')
            b = data['buildings'][0]
            self.assertEqual((b['height'], b['ground'], b['level']), (10.5, 2, '待核'))
            self.assertEqual(b['survey']['samples']['roof']['support'], 7)
            self.assertEqual(data['survey']['pointClasses'], {'2':7, '6':8, '5':1})
            self.assertEqual(data['sources'][0]['id'], b['evidence']['height']['sourceIds'][0])
            self.assertNotIn('terrain', data)
        path.write_bytes(path.read_bytes()[:-1])
        self.assertIn('truncated', self.check('--points', path, fail=True))

    def test_asc_axes_and_no_extrapolation(self):
        path = self.root/'drainage.asc'
        # First cell centre is ENU (1000,2000,40) = local origin. Last cell is (10,10,6).
        path.write_text('ncols 2\nnrows 2\nxllcorner 995\nyllcorner 1985\ncellsize 10\n'
                        'NODATA_value -9999\n40 42\n44 46\n')
        data = self.check('--dem', path, '--origin', '1000', '2000', '40', '--apply')
        self.assertEqual(data['terrain'], dict(cols=2, rows=2, step=10, x0=0, z0=0, values=[0,2,4,6]))
        self.assertEqual(data['buildings'][0]['ground'], 3)
        far = self.check('--dem', path, '--apply')['buildings'][0]
        self.assertNotIn('ground', far)
        self.assertIn('no_ground', far['survey']['review'])
        path.write_text(path.read_text().replace('44', '-9999'))
        self.assertIn('NoData', self.check('--dem', path, fail=True))

    def test_courtyard_inset_and_conflict(self):
        self.data['buildings'][0]['holes'] = [[[3,3],[3,7],[7,7],[7,3]]]
        cloud = self.root/'data.csv'
        cloud.write_text('east,north,height,class\n' +
                         ''.join(f'{x},-2,22,6\n' for x in range(1, 9)) +
                         '0.1,-2,32,6\n4,-4,3,6\n4,-2.8,15,6\n')
        args = ('--dem', self.grid, '--points', cloud)
        first = self.check(*args)['buildings'][0]
        self.assertNotIn('ground', first)
        self.assertEqual(first['survey']['samples']['roof']['hits'], 8)
        self.assertEqual(first['survey']['proposedHeight'], 20)
        self.assertEqual(first['survey']['review'], ['height_conflict'])
        self.assertNotEqual(first['survey']['probe'], [5,5])
        retained = self.check(*args, '--apply')['buildings'][0]
        self.assertEqual(retained['height'], 10)
        self.assertEqual(retained['ground'], 2)
        accepted = self.check(*args, '--apply', '--accept', 'a')['buildings'][0]
        self.assertEqual(accepted['height'], 20)
        self.assertEqual(accepted['survey']['originalEvidence']['height']['method'], 'estimate')
        self.assertEqual(len(accepted['sourceIds']), 2)

    def test_repeated_points_do_not_imply_support(self):
        self.xyz.write_text('1 -1 13 6\n'*1000)
        args = ('--dem', self.grid, '--points', self.xyz, '--apply')
        row = self.check(*args)['buildings'][0]
        self.assertEqual(row['height'], 10)
        self.assertEqual(row['survey']['samples']['roof']['cells'], 1)
        self.assertIn('weak_roof_support', row['survey']['review'])
        self.check(*args, '--accept', 'a', fail=True)
        self.xyz.write_text(''.join(f'{x/2} {-z/2} 13\n' for x in range(2,19) for z in range(2,19)))
        row = self.check(*args)['buildings'][0]
        self.assertEqual(row['height'], 10)
        self.assertEqual(row['survey']['samples']['unknown']['cells'], 96)
        self.assertIn('unclassified_surface', row['survey']['review'])

    def test_overlap_does_not_reuse_roof_evidence(self):
        self.data['buildings'].append(dict(self.data['buildings'][0], id='b'))
        self.xyz.write_text(''.join(f'{i} -1 11 6\n' for i in range(1,9)))
        result = self.check('--dem', self.grid, '--points', self.xyz, '--apply')
        for b in result['buildings']:
            self.assertEqual(b['height'], 10)
            self.assertEqual(b['survey']['ambiguousSkipped'], 8)
            self.assertIn('weak_roof_support', b['survey']['review'])

    def test_sectioned_landmark_needs_an_independent_edit(self):
        self.data['buildings'][0]['sections'] = [dict(self.data['boundary'][0], top=10, bottom=0)]
        self.xyz.write_text(''.join(f'{i} -1 11 6\n' for i in range(1,9)))
        args = ('--dem', self.grid, '--points', self.xyz, '--apply')
        row = self.check(*args)['buildings'][0]
        self.assertEqual((row['height'], row['survey']['proposedHeight']), (10,9))
        self.assertIn('section_geometry', row['survey']['review'])
        self.check(*args, '--accept', 'a', fail=True)

    def test_ground_conflict_and_wrong_input(self):
        self.xyz.write_text(''.join(f'{i} 1 10 2\n{i} -1 20 6\n' for i in range(1,9)))
        args = ('--dem', self.grid, '--points', self.xyz, '--apply')
        row = self.check(*args)['buildings'][0]
        self.assertNotIn('ground', row)
        self.assertIn('terrain_ground_conflict', row['survey']['review'])
        self.check(*args, '--accept', 'a', fail=True)
        self.xyz.write_text('0 0 NaN 2')
        self.check(*args, fail=True)
        self.assertFalse(self.out.exists())
        self.out.write_text('saved')
        self.assertIn('new output', self.check(*args, fail=True))
        self.assertEqual(self.out.read_text(), 'saved')


if __name__ == '__main__':
    unittest.main()
