"""Relight verified Astra surf frames without touching the original solver or camera."""
import argparse
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import time

import numpy as np

from field_cache import Cache, check, key, publish, read, sha, signature, write
from surf import BOUNDS, FIELDS, audit, context, event_key, settings

SOURCE = Path(__file__).resolve().parents[1] / "assets/benchmarks/surf_finish.cpp"


def compile_shader(path, native):
    flags = ["-O3", "-std=c++17", "-pthread"]
    if native:
        flags.append("-mcpu=native" if platform.machine().lower() in ("arm64", "aarch64")
                     else "-march=native")
    subprocess.run([os.getenv("CXX", "c++"), *flags, SOURCE, "-o", path], check=True)


def select(root, cache, requested):
    spec = cache.spec
    check(spec["fields"] == FIELDS and spec["bounds"] == BOUNDS and
          spec["width"] == spec["height"] and 32 <= spec["width"] <= 2048, "Need a surf cache")
    baseline = json.loads(read(root / "passes.json"))
    frames = requested or baseline["frames"]
    check(frames and frames == sorted(set(frames)) and set(frames) <= set(baseline["frames"]),
          "Use ordered, unique frame numbers from the original render")
    check(len(baseline["size"]) == 2 and all(type(v) is int and 16 <= v <= 8192 and not v % 2
          for v in baseline["size"]), "Bad render size")
    signatures = audit(root, cache)
    return baseline, signatures, frames


def finish(args):
    check(sys.byteorder == "little" and 1 <= args.threads <= 128, "Need little endian, 1..128 threads")
    check(not args.out.exists() and not args.out.is_symlink(), "Choose a new output path")
    cache = Cache(args.cache)
    src, signatures, frames = select(args.baseline, cache, args.frames)
    original = args.bin.resolve() / "shade"
    check(sha(original) == src["shader"], "Use the exact rasterizer that generated the baseline")
    spec = cache.spec
    w, h = src["size"]
    look = src["look"]
    params = settings(look)
    diagnostics = sorted(set(src["diagnostics"]) & set(frames))
    args.out.mkdir(parents=True)
    stats = []
    with tempfile.TemporaryDirectory(dir=args.out) as temp:
        work = Path(temp)
        program = work / "finish"
        compile_shader(program, args.native)
        raster, color = work / "raster.bin", work / "color.bin"
        report = dict(schema="astra-surf/1", cache=cache.id, events=event_key(cache),
                      shader=sha(program), rasterizer=sha(original), source=sha(SOURCE),
                      baseline=src["id"], look=look, size=[w, h],
                      frames=frames, diagnostics=diagnostics, records=[])
        for n in frames:
            now = time.perf_counter()
            current = cache.frame(n)
            previous = current if n == 1 else cache.frame(n - 1)
            info = context(cache, look["camera"], w, h, n)
            numbers = list(map(str, (spec["width"], w, h, args.threads, (n - 1) / spec["fps"])))
            dt = str(0 if n == 1 else 1 / spec["fps"])
            subprocess.run([original, current, previous, raster, *numbers, dt, *params], check=True)
            check(raster.stat().st_size == h*w*40, "Truncated raster")
            # Private copy-on-write mapping. Geometry and velocity are read-only inputs.
            samples = np.memmap(raster, dtype="<f4", mode="c", shape=(h, w, 10))
            check(signature(samples, info) == signatures[n], f"Geometry mismatch at frame {n}")
            shading = time.perf_counter()
            subprocess.run([program, current, raster, color, *numbers, *params], check=True)
            check(color.stat().st_size == h*w*12, "Truncated colour output")
            rgb = np.memmap(color, dtype="<f4", mode="r", shape=(h, w, 3))
            samples[..., :3] = rgb
            del rgb
            save = time.perf_counter()
            record = publish(args.out, samples, info, n in diagnostics)
            check(record["geometry"] == signatures[n], f"Relighting changed geometry at frame {n}")
            report["records"].append(record)
            del samples
            stats.append(dict(frame=n, raster_check_s=shading-now, relight_s=save-shading,
                              publish_s=time.perf_counter()-save))
            if len(stats) % 10 == 0:
                print(f"{len(stats)}/{len(frames)} frames", flush=True)
    write(args.out / "passes.json", dict(**report, id=key(report)))
    verified = audit(args.out, cache)
    check(verified == {n: signatures[n] for n in frames}, "Changed geometry or timeline")
    write(args.out / "timings.json", dict(threads=args.threads, frames=stats))
    print(f"{len(frames)} geometry signatures matched. Visual review is separate.")


def main():
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    for name in ("cache", "baseline", "bin", "out"):
        p.add_argument("--" + name, type=Path, required=True)
    p.add_argument("--frames", type=int, nargs="+")
    p.add_argument("--threads", type=int, default=2)
    p.add_argument("--native", action="store_true")
    try:
        finish(p.parse_args())
    except (OSError, TypeError, KeyError, IndexError, ValueError, OverflowError, subprocess.CalledProcessError) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    main()
