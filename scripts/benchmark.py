"""Record a local command, attach a quality review, or compare two saved measurements."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import shutil
import stat
import subprocess
import sys
import time

SCHEMA = "astra-benchmark/1"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def text(value):
    return isinstance(value, str) and value.strip() and value == value.strip()


def finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def file_info(path):
    require(path.is_file(), f"Expected a file: {path}")
    sha = hashlib.sha256()
    with path.open("rb") as stream:
        for data in iter(lambda: stream.read(1024 * 1024), b""):
            sha.update(data)
    return {"path": str(path.resolve()), "bytes": path.stat().st_size, "sha256": sha.hexdigest()}


def read_json(path):
    require(path.is_file(), f"Expected a JSON file: {path}")
    raw = path.read_bytes()
    record = dict(path=str(path.resolve()), bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest())
    return json.loads(raw.decode("utf-8-sig")), record


def cache_bytes(path):
    """Count regular files by path, skip symbolic links, include sparse holes."""
    if path is None:
        return None

    def count(item):
        info = item.lstat()
        if stat.S_ISREG(info.st_mode):
            return info.st_size
        if stat.S_ISDIR(info.st_mode):
            return sum(count(child) for child in item.iterdir())
        return 0

    require(not path.is_symlink(), "Choose the cache itself, not a symlink")
    return count(path) if path.exists() else 0


def host():
    info = dict(system=platform.system(), release=platform.release(),
                arch=platform.machine(), logical_cpus=os.cpu_count())
    if sys.platform.startswith("linux"):
        if hasattr(os, "sched_getaffinity"):
            info["available_cpus"] = len(os.sched_getaffinity(0))
        for name in ("cpu.max", "memory.max"):
            path = Path("/sys/fs/cgroup") / name
            if path.is_file():
                info[name] = path.read_text().strip()
    return info


def execute(argv):
    """Use wait4 on just this child, avoiding cumulative RUSAGE_CHILDREN from other calls."""
    rss, source = None, None
    started = time.perf_counter()
    with subprocess.Popen(argv, shell=False) as child:
        if hasattr(os, "wait4") and sys.platform in ("linux", "darwin"):
            _, status, usage = os.wait4(child.pid, 0)
            child.returncode = os.waitstatus_to_exitcode(status)
            factor = 1024 if sys.platform == "linux" else 1
            rss = usage.ru_maxrss * factor or None
            source = "wait4.ru_maxrss (KiB)" if factor == 1024 else "wait4.ru_maxrss (bytes)"
        else:
            child.wait()
    return dict(returncode=child.returncode, wall_s=time.perf_counter() - started,
                peak_rss_bytes=rss, rss_source=source)


def check_quality(q):
    require(isinstance(q, dict) and text(q.get("protocol")) and set(q) <= {"protocol", "metrics", "blind"},
            "Quality needs a protocol and metrics or blind reviews")
    metrics, reviews = q.get("metrics", {}), q.get("blind", [])
    require(isinstance(metrics, dict) and all(text(k) and finite(v) for k, v in metrics.items()),
            "Use named finite numeric metrics")
    require(isinstance(reviews, list) and (metrics or reviews), "No quality measurements")
    judges = set()
    for r in reviews:
        require(isinstance(r, dict) and set(r) <= {"judge", "label", "score", "note"}
                and all(text(r.get(k)) for k in ("judge", "label")) and r["judge"] not in judges
                and finite(r.get("score")) and 1 <= r["score"] <= 5
                and ("note" not in r or text(r["note"])), "Invalid blind review or repeated judge")
        judges.add(r["judge"])


def attach(data, path):
    quality, evidence = read_json(path)
    check_quality(quality)
    data.update(quality=quality, quality_file=evidence)


def run(args, argv):
    require(argv and argv[0], "Supply an explicit command after --")
    require(text(args.case) and text(args.route), "Expected nonempty case and route")
    data = dict(schema=SCHEMA, case=args.case, stage=args.stage, route=args.route,
                host=host(), cwd=str(Path.cwd()), command=argv, executable=shutil.which(argv[0]),
                python=platform.python_version(), wrapper_sha256=file_info(Path(__file__))["sha256"],
                inputs=[file_info(p) for p in args.input], artifacts=[], quality=None,
                spec=file_info(args.spec) if args.spec else None,
                thread_env={k: os.environ[k] for k in ("RAYON_NUM_THREADS", "OMP_NUM_THREADS",
                            "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "VECLIB_MAXIMUM_THREADS")
                            if k in os.environ})
    data["cache"] = str(args.cache.absolute()) if args.cache else None
    data["cache_before_bytes"] = cache_bytes(args.cache)
    data["started_utc"] = datetime.now(timezone.utc).isoformat()
    data.update(execute(argv))
    data["status"] = "failed" if data["returncode"] else "recorded"
    try:
        data["cache_after_bytes"] = cache_bytes(args.cache)
        data["cache_delta_bytes"] = (data["cache_after_bytes"] - data["cache_before_bytes"]
                                     if args.cache else None)
        if not data["returncode"]:
            data["artifacts"] = [file_info(p) for p in args.artifact]
            if args.quality:
                attach(data, args.quality)
    except (OSError, ValueError, OverflowError) as error:
        data.update(status="incomplete", error=str(error))
    return data


def record(path):
    data, evidence = read_json(path)
    require(isinstance(data, dict) and data.get("schema") == SCHEMA and data.get("status") == "recorded"
            and data["returncode"] == 0 and data["stage"] in ("build", "edit")
            and text(data["case"]) and text(data["route"]) and finite(data["wall_s"]) and data["wall_s"] > 0,
            f"Expected a complete, successful run: {path}")
    for field in ("peak_rss_bytes", "cache_before_bytes", "cache_after_bytes"):
        value = data[field]
        require(value is None or type(value) is int and value >= 0, f"Invalid {field}")
    before, after = data["cache_before_bytes"], data["cache_after_bytes"]
    require((before is None) == (after is None)
            and data["cache_delta_bytes"] == (after - before if before is not None else None),
            "Inconsistent cache totals")
    if data["quality"] is not None:
        check_quality(data["quality"])
    return data, evidence


def assess(args):
    data, evidence = record(args.run)
    require(data["artifacts"], "Record at least one --artifact to bind a later review")
    for artifact in data["artifacts"]:
        require(file_info(Path(artifact["path"])) == artifact, "Artifact changed since the measurement")
    data["assessment_of"] = evidence
    attach(data, args.quality)
    return data


def delta(a, b):
    return dict(a=a, b=b, b_minus_a=b - a if a is not None and b is not None else None)


def quality_comparison(a, b):
    if not a or not b:
        return {"status": "missing"}
    if a["protocol"] != b["protocol"]:
        return {"status": "protocol_mismatch"}
    x, y = a.get("metrics", {}), b.get("metrics", {})
    metrics = {k: delta(x.get(k), y.get(k)) for k in sorted(x.keys() | y.keys())}
    first, second = [{r["judge"]: r for r in q.get("blind", [])} for q in (a, b)]
    pairs = {}
    for judge in sorted(first.keys() | second.keys()):
        left, right = first.get(judge), second.get(judge)
        paired = left and right and left["label"] != right["label"]
        pairs[judge] = dict(a=left, b=right,
                            b_minus_a=right["score"] - left["score"] if paired else None)
    return dict(status="same_protocol", protocol=a["protocol"], metrics=metrics, blind=pairs)


def compare(args):
    a, src_a = record(args.a)
    b, src_b = record(args.b)
    require((a["started_utc"], a["command"], a["cwd"]) != (b["started_utc"], b["command"], b["cwd"]),
            "Provide two distinct runs")
    require(a["case"] == b["case"] and a["stage"] == b["stage"], "Case or stage mismatch")
    specs = [d["spec"]["sha256"] if d["spec"] else None for d in (a, b)]
    require(specs[0] == specs[1], "Common workload specification mismatch")
    fields = ("wall_s", "peak_rss_bytes", "cache_before_bytes", "cache_after_bytes", "cache_delta_bytes")
    return dict(schema="astra-comparison/1", case=a["case"], stage=a["stage"], spec_sha256=specs[0],
                a=dict(src_a, route=a["route"]), b=dict(src_b, route=b["route"]),
                host_metadata_equal=a["host"] == b["host"],
                wrapper_equal=a["wrapper_sha256"] == b["wrapper_sha256"],
                costs={k: delta(a[k], b[k]) for k in fields},
                quality=quality_comparison(a["quality"], b["quality"]))


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="mode", required=True)
    measure, review, diff = (commands.add_parser(k, allow_abbrev=False) for k in ("run", "assess", "compare"))
    for p in (measure, review, diff):
        p.add_argument("--out", type=Path, required=True, help="New JSON report")
    measure.add_argument("--case", required=True)
    measure.add_argument("--route", required=True)
    measure.add_argument("--stage", choices=("build", "edit"), required=True)
    measure.add_argument("--cache", type=Path)
    measure.add_argument("--spec", type=Path, help="Shared workload specification file")
    measure.add_argument("--input", type=Path, action="append", default=[])
    measure.add_argument("--artifact", type=Path, action="append", default=[])
    measure.add_argument("--quality", type=Path)
    review.add_argument("run", type=Path)
    review.add_argument("--quality", type=Path, required=True)
    diff.add_argument("a", type=Path)
    diff.add_argument("b", type=Path)
    sep = argv.index("--") if "--" in argv else len(argv)
    args = parser.parse_args(argv[:sep])
    try:
        require(args.mode == "run" or sep == len(argv), "Only run accepts a command")
        require(not args.out.exists() and not args.out.is_symlink(), "Use a new report path")
        args.out.parent.mkdir(parents=True, exist_ok=True)
        if args.mode == "run":
            result = run(args, argv[sep + 1:])
        else:
            result = assess(args) if args.mode == "assess" else compare(args)
        payload = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False)
        with args.out.open("x", encoding="utf8") as output:
            output.write(payload + "\n")
        if result.get("status") in ("failed", "incomplete"):
            print(result.get("error", f"Command exited with {result['returncode']}"), file=sys.stderr)
            return result["returncode"] if 0 < result["returncode"] <= 255 else 1
        print(args.out)
        return 0
    except (OSError, KeyError, TypeError, ValueError, OverflowError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
