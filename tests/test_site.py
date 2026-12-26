"""Exercise the legacy plan and site tools without touching the starter data."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]


class SiteTests(unittest.TestCase):
    def test_error_threshold(self):
        for threshold, code in [("1", 0), ("0.3", 1)]:
            result = subprocess.run([sys.executable, ROOT / 'scripts/fit_plan.py',
                                     ROOT / 'assets/anchors.csv', '--max-error', threshold],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, code, result.stderr)
            report = json.loads(result.stdout)
            self.assertAlmostEqual(report['check']['max'], 0.5)
            self.assertEqual(report['within_limit'], code == 0)

    def test_starter(self):
        args = [sys.executable, ROOT / 'scripts/check_site.py', ROOT / 'assets/starter/site.json']
        if importlib.util.find_spec("shapely"):
            args.append("--geometry")
        report = json.loads(subprocess.check_output(args, text=True))
        self.assertEqual((report['footprints'], report['trees']), (4, 33))
        if "--geometry" in args:
            self.assertTrue(report["topology"])
            self.assertFalse(report["review"])


if __name__ == '__main__':
    unittest.main()
