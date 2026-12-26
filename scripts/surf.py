"""Build, solve once, relight and verify the Astra coastal shot. All operations are local."""
import argparse
import json
import math
import os
import platform
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import numpy as np

from field_cache import Cache, check, key, publish, read, seal, sha, verify, write

SOURCE = Path(__file__).resolve().parents[1] / 'assets/surf'
FIELDS = ['bed', 'surface', 'foam', 'wet', 'vx', 'vy', 'rock']
BOUNDS = [-20, 20, -5, 35]


def compile_tools(args):
    args.out.mkdir(parents=True)
    for tool, flags, name, suffix in [
        (os.getenv("RUSTC", "rustc"), ["-O"], "waves", ".rs"),
        (os.getenv("CXX", "c++"), ["-O3", "-std=c++17", "-pthread"], "shade", ".cpp"),
    ]:
        if args.native:
            if name == "waves":
                flags += ["-C", "target-cpu=native"]
            else:
                arm = platform.machine().lower() in ("arm64", "aarch64")
                flags.append("-mcpu=native" if arm else "-march=native")
        subprocess.run([tool, *flags, SOURCE/(name+suffix), "-o", args.out/name], check=True)


def extract(n, data, events, last_hit, fps):
    # Fixed listening position. Foam area proxies aeration, not an actual particle count.
    size = len(data)
    check(np.all((data[..., [2, 3, 6]] >= 0) & (data[..., [2, 3, 6]] <= 1)),
          "Out-of-range foam/wet/rock")
    for i, strip in enumerate(np.array_split(data[:size//3, size//4:3*size//4], 3, axis=1)):
        foam = strip[..., 2]
        speed = np.hypot(strip[..., 4], strip[..., 5])
        mass = float(foam.sum())
        v = float((foam*speed).sum())/max(1, mass)
        intensity = float((foam*speed**2).mean())
        source = dict(frame=n, particles=round(mass/foam.size*4000), speed=v,
                      distance=5.0+2*abs(i-1), pan=.62*(i-1))
        events.append(dict(**source, kind="surf", impact=min(1., 3.4*intensity)))
        # Detect the onset of a pulse of foam flux at rock cells, with a cooldown.
        drive = float((foam*speed*strip[..., 6]).mean())
        if drive > .006 and drive > last_hit[i][0]*1.08 and n-last_hit[i][1] >= fps*.38:
            events.append(dict(**source, kind="impact", impact=min(.8, 9*drive)))
            last_hit[i][1] = n
        last_hit[i][0] = drive


def solve(args):
    n = args.grid
    check(32 <= n <= 2048 and 1 <= args.frames <= 999999 and
          1 <= args.fps <= 240 and 0 <= args.seed < 2**32, "Invalid simulation dimensions, fps or seed")
    args.out.mkdir(parents=True)
    check(shutil.disk_usage(args.out).free > n*n*28*args.frames, "Insufficient free space for grid")
    solver = args.bin / "waves"
    spec = dict(schema="astra-grid/1", width=n, height=n, fields=FIELDS, dtype="<f4",
                bounds=BOUNDS, fps=args.fps, frames=args.frames, seed=args.seed, solver=sha(solver))
    subprocess.run([solver, args.out, *map(str, (n, args.frames, args.fps, args.threads, args.seed))],
                   check=True)
    events, last = [], [[math.inf, -args.fps] for _ in range(3)]
    seal(args.out, spec, lambda frame, data: extract(frame, data, events, last, args.fps))
    cache = Cache(args.out)
    write(args.out/'events.json', dict(fps=args.fps, frames=args.frames, cache_id=cache.id, events=events))
    print(f"{args.frames} states, {len(events)} sound events, cache {cache.id}")


def settings(look):
    cam, sun, water = (look[k] for k in ("camera", "sun", "water"))
    check(set(look) == {"camera", "sun", "water", "exposure"}
          and set(cam) == {"x", "y", "width", "yaw", "tilt", "drift_x"}
          and set(sun) == {"azimuth", "elevation", "power"}
          and set(water) == {"absorption", "ior", "foam"} and len(water["absorption"]) == 3,
          "Use the fields in assets/surf/look.json")
    params = [cam[k] for k in ("x", "y", "width", "yaw", "tilt", "drift_x")]
    params += [sun[k] for k in ("azimuth", "elevation", "power")]
    params += [*water["absorption"], water["ior"], water["foam"], look["exposure"]]
    check(all(type(v) in (int, float) and math.isfinite(v) and abs(v) <= 1000 for v in params)
          and 1 <= cam["width"] <= 40 and 0 <= cam["tilt"] <= 75 and 0 < sun["elevation"] <= 90
          and water["ior"] >= 1 and min(params[8:]) >= 0, "Invalid camera or material")
    return list(map(str, params))


def context(cache, camera, width, height, frame):
    # JSON 10 and 10.0 describe the same camera.
    camera = {k: int(v) if int(v) == v else v for k, v in camera.items()}
    return dict(frame=frame, cache=cache.id, fps=cache.spec['fps'], camera=camera,
                width=width, height=height, projection="orthographic/1")


def event_key(cache):
    doc = json.loads(read(cache.root/"events.json"))
    check(doc["cache_id"] == cache.id and doc["fps"] == cache.spec["fps"]
          and doc["frames"] == cache.spec["frames"] and isinstance(doc["events"], list),
          "Sound events belong to a different simulation or timeline")
    return key(doc)


def render(args):
    cache = Cache(args.cache)
    spec = cache.spec
    check(spec["fields"] == FIELDS and spec["bounds"] == BOUNDS and spec["width"] == spec["height"],
          "Expected a square surf grid")
    look = json.loads(read(args.look))
    params = settings(look)
    frames = args.frames or list(range(1, spec["frames"]+1))
    check(frames == sorted(set(frames)) and 1 <= frames[0] <= frames[-1] <= spec["frames"],
          "Use unique, ordered frame numbers in the cache")
    check(len(set(args.diagnostics)) == len(args.diagnostics) and set(args.diagnostics) <= set(frames), "Diagnostics must be rendered frames")
    w, h = args.size
    check(all(16 <= d <= 8192 and d%2 == 0 for d in (w, h)), "Choose even dimensions 16..8192")
    args.out.mkdir(parents=True)
    program = args.bin / "shade"
    report = dict(schema="astra-surf/1", cache=cache.id, events=event_key(cache),
                  shader=sha(program), look=look,
                  size=[w, h], frames=frames, diagnostics=args.diagnostics, records=[])
    with tempfile.TemporaryDirectory(dir=args.out) as work:
        scratch = Path(work)/'raster.bin'
        for n in frames:
            first = n == 1
            current = cache.frame(n)
            previous = current if first else cache.frame(n-1)
            info = context(cache, look["camera"], w, h, n)
            time = (n-1)/spec["fps"]
            # Render the requested moment directly, including previous state for motion.
            numbers = [spec["width"], w, h, args.threads, time, 0 if first else 1/spec["fps"]]
            subprocess.run([program, current, previous, scratch, *map(str, numbers), *params], check=True)
            check(scratch.stat().st_size == w*h*40, "Truncated raster")
            raster = np.memmap(scratch, dtype="<f4", mode="r", shape=(h, w, 10))
            record = publish(args.out, raster, info, n in args.diagnostics)
            del raster
            report['records'].append(record)
    write(args.out/'passes.json', dict(**report, id=key(report)))
    print(f"{len(frames)} beauty frames, {len(args.diagnostics)} full pass sets. Cache {cache.id}")


def audit(root, cache):
    report = json.loads(read(root/'passes.json'))
    check(report.pop("id") == key(report), "Pass manifest changed")
    check(report["schema"] == "astra-surf/1" and report['cache'] == cache.id, "Wrong simulation")
    check(report['events'] == event_key(cache), 'Sound events changed')
    settings(report['look'])
    frames = report['frames']
    check(frames and frames == sorted(set(frames)) and len(frames) == len(report['records'])
          and set(report['diagnostics']) <= set(frames), "Inconsistent timeline")
    for n, record in zip(frames, report['records']):
        cache.frame(n)
        if n > 1:
            cache.frame(n-1)
        info = context(cache, report['look']['camera'], *report['size'], n)
        verify(root, record, info, n in report['diagnostics'])
    return {r['context']['frame']: r['geometry'] for r in report['records']}


def verify_job(args):
    cache = Cache(args.cache)
    signatures = audit(args.render, cache)
    if args.compare:
        other = audit(args.compare, cache)
        check(other == {n: signatures.get(n) for n in other},
              "Geometry, camera or timeline differs across versions")
        print(f"{len(other)} comparison frames matched the baseline geometry.")
    print(f"{len(signatures)} frames verified. Technical integrity only.")


def main():
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    tasks = p.add_subparsers(dest="mode", required=True)
    build = tasks.add_parser("build")
    build.add_argument("--native", action="store_true", help="Target only the build CPU")
    sim = tasks.add_parser("solve")
    sim.add_argument("--grid", type=int, default=256)
    sim.add_argument("--frames", type=int, default=48)
    sim.add_argument("--fps", type=int, default=24)
    sim.add_argument("--seed", type=int, default=42)
    picture = tasks.add_parser("render")
    picture.add_argument("--look", type=Path, default=SOURCE/"look.json")
    picture.add_argument("--frames", type=int, nargs="+", help="Specific frame numbers, default all")
    picture.add_argument("--size", type=int, nargs=2, default=[768, 432])
    picture.add_argument("--diagnostics", type=int, nargs="+", default=[])
    verify_task = tasks.add_parser("verify")
    verify_task.add_argument("--render", type=Path, required=True)
    verify_task.add_argument("--compare", type=Path, help="Compare every frame of this edit to the baseline")
    for sub in (build, sim, picture):
        sub.add_argument("--out", type=Path, required=True)
    for sub in (sim, picture):
        sub.add_argument("--bin", type=Path, required=True)
        sub.add_argument("--threads", type=int, default=4)
    for sub in (picture, verify_task):
        sub.add_argument("--cache", type=Path, required=True)
    args = p.parse_args()
    try:
        check(sys.byteorder == "little", "Use a little-endian host")
        if hasattr(args, 'threads'):
            check(1 <= args.threads <= 128, "Invalid thread budget")
            args.bin = args.bin.resolve()
        {"build": compile_tools, "solve": solve, "render": render, "verify": verify_job}[args.mode](args)
    except (KeyError, IndexError, ValueError, OSError, TypeError, OverflowError, subprocess.CalledProcessError) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    main()
