"""Exercise the command boundary, resource accounting and paired quality evidence."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "benchmark.py"
TRIAL = """
import sys
from pathlib import Path
cache = Path("cache")
cache.mkdir(exist_ok=True)
(cache/"data").write_bytes(b"x" * int(sys.argv[1]))
Path(sys.argv[2]).write_text(sys.argv[3])
"""
LITERAL = "a b $(echo hello) ; * --route ignored"


class BenchmarkTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "spec.txt").write_text("fixed camera, 128x128")

    def invoke(self, *args, code=0):
        result = subprocess.run([sys.executable, SCRIPT, *args], cwd=self.root,
                                text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        out = self.root / args[args.index("--out") + 1]
        if out.is_file():
            return json.loads(out.read_text(encoding="utf8"))

    def trial(self, route, *options, stage="build", size=17, code=0):
        return self.invoke("run", "--case", "smoke", "--route", route, "--stage", stage,
                           "--out", route + ".json", "--cache", "cache", "--spec", "spec.txt",
                           "--input", SCRIPT, "--artifact", route + ".txt", *options,
                           "--", sys.executable, "-c", TRIAL, str(size), route + ".txt", LITERAL, code=code)

    def test_literal_and_incremental(self):
        a = self.trial("a")
        self.assertEqual((self.root / "a.txt").read_text(), LITERAL)
        self.assertEqual(a["command"][-1], LITERAL)
        self.assertGreater(a["wall_s"], 0)
        self.assertEqual(a["cache_before_bytes"], 0)
        self.assertEqual(a["cache_after_bytes"], 17)
        self.assertEqual(len(a["inputs"][0]["sha256"]), 64)
        if hasattr(os, "wait4") and sys.platform in ("darwin", "linux"):
            self.assertGreater(a["peak_rss_bytes"], 0)
            self.assertIn("KiB" if sys.platform == "linux" else "bytes", a["rss_source"])
        if os.name == "posix":
            (self.root / "cache" / "external").symlink_to(self.root / "spec.txt")
        b = self.trial("b", stage="edit", size=5)
        self.assertEqual(b["cache_before_bytes"], 17)
        self.assertEqual(b["cache_delta_bytes"], -12)
        self.invoke("compare", "a.json", "b.json", "--out", "diff.json", code=2)
        self.trial("a", size=89, code=2)
        self.assertEqual((self.root / "cache" / "data").stat().st_size, 5)

    def test_no_implicit_command_or_failed_baseline(self):
        cmd = ["run", "--case", "test", "--stage", "build", "--route", "b", "--out", "fail.json"]
        self.invoke(*cmd, code=2)
        self.invoke(*cmd, sys.executable, "-c", "pass", code=2)
        self.assertFalse((self.root / "fail.json").exists())
        failed = self.invoke(*cmd, "--", sys.executable, "-c", "raise SystemExit(9)", code=9)
        self.assertEqual(failed["status"], "failed")
        self.assertIsNone(failed["cache_after_bytes"])
        self.invoke("compare", "fail.json", "fail.json", "--out", "bad.json", code=2)

    def test_quality_and_evidence(self):
        for label, value in (("X", 4), ("Y", 3)):
            q = dict(protocol="edge-v1", metrics=dict(error_px=value / 2),
                     blind=[dict(judge="J1", label=label, score=value)])
            (self.root / (label + ".json")).write_text(json.dumps(q))
        a = self.trial("a")
        b = self.trial("b", "--quality", "Y.json")
        assessed = self.invoke("assess", "a.json", "--quality", "X.json", "--out", "review.json")
        self.assertEqual(assessed["wall_s"], a["wall_s"])
        diff = self.invoke("compare", "review.json", "b.json", "--out", "results.json")
        self.assertEqual(diff["costs"]["wall_s"]["b_minus_a"], b["wall_s"] - a["wall_s"])
        self.assertEqual(diff["quality"]["metrics"]["error_px"]["b_minus_a"], -0.5)
        self.assertEqual(diff["quality"]["blind"]["J1"]["b_minus_a"], -1)
        self.invoke("compare", "a.json", "review.json", "--out", "same.json", code=2)
        (self.root / "a.txt").write_text("changed")
        self.invoke("assess", "a.json", "--quality", "X.json", "--out", "stale.json", code=2)

    def test_mismatched_workload_and_invalid_metrics(self):
        self.trial("a")
        (self.root / "spec.txt").write_text("different camera")
        self.trial("b")
        self.invoke("compare", "a.json", "b.json", "--out", "bad.json", code=2)
        (self.root / "quality.json").write_text('{"protocol":"v1","metrics":{"error":true}}')
        result = self.trial("c", "--quality", "quality.json", code=1)
        self.assertEqual(result["returncode"], 0)
        self.assertEqual(result["status"], "incomplete")


if __name__ == "__main__":
    unittest.main()
