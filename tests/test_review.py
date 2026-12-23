"""Small offline fixtures for the shot review contract."""
import csv
import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "review.py"


class ReviewTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.file = self.folder / "shot.txt"
        self.file.write_bytes(b"frame evidence")
        digest = hashlib.sha256(self.file.read_bytes()).hexdigest()
        self.rows = [[key, "通过", "通过", "reference", "F1 shadow", self.file.name, digest]
                     for key in ["A", "B"]]

    def check_rows(self, rows, ok=False, ids=("A", "B")):
        report = self.folder / "shots.csv"
        with report.open("w", encoding="utf-8-sig", newline="") as out:
            writer = csv.writer(out)
            writer.writerow("id,technical,visual,reference,note,file,sha256".split(","))
            writer.writerows(rows)
        result = subprocess.run([sys.executable, str(SCRIPT), str(report), *ids],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode == 0, ok, result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_complete(self):
        self.check_rows(self.rows, True)

    def test_coverage(self):
        self.check_rows(self.rows[:1])
        self.check_rows(self.rows + self.rows[:1])
        self.check_rows(self.rows, ids=("A", "C"))
        self.check_rows(self.rows, ids=("A", "A"))

    def test_verdict_and_evidence(self):
        for i, value in [(1, "未验证"), (2, "部分通过"), (3, " "), (4, ""),
                         (5, "absent"), (5, str(self.file)), (6, "wrong")]:
            with self.subTest(column=i, value=value):
                row = self.rows[1].copy()
                row[i] = value
                self.check_rows([self.rows[0], row])

    def test_modified_or_empty(self):
        self.file.write_bytes(b"changed")
        self.check_rows(self.rows)
        self.file.write_bytes(b"")
        self.check_rows(self.rows)


if __name__ == "__main__":
    unittest.main()
