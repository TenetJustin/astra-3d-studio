"""Reject nonstationary patches and integrate up to four drift-aligned surf samples."""
import argparse
import json
import math
import os
from pathlib import Path
import subprocess
import tempfile

import numpy as np
from PIL import Image

from field_cache import Cache, check, key, pass_path, publish, read, sha, write
from surf import audit, context
from surf_finish import select

SOURCE = Path(__file__).resolve().parents[1] / "assets/benchmarks/surf_temporal.cpp"


def offset(look, width, fps):
    """Projection of a fixed world point under the orthographic drift camera."""
    camera = look["camera"]
    step = -camera["drift_x"] * width / (camera["width"] * fps)
    yaw = math.radians(camera["yaw"])
    return step * math.cos(yaw), step * math.sin(yaw) * math.cos(math.radians(camera["tilt"]))


def integrate(source, scratch, program, size, shift, n, total, window):
    w, h = size
    first, last = max(-2, 1-n), min(2, total-n)
    window.pop(n-3, None)
    stack, image = scratch / "stack.bin", scratch / "rgb.bin"
    with stack.open("wb") as output:
        for j in range(n+first, n+last+1):
            if j not in window:
                with Image.open(pass_path(source, j, "Beauty")) as frame:
                    check(frame.mode == "RGB" and frame.size == (w, h), "Bad RGB source")
                    window[j] = frame.tobytes()
            output.write(window[j])
    subprocess.run([program, *map(str, (w, h, *shift, first, last)), stack, image], check=True)
    return np.fromfile(image, dtype=np.uint8).reshape(h, w, 3)


def temporal(args):
    cache = Cache(args.cache)
    src, sig, frames = select(args.source, cache, None)
    total = cache.spec["frames"]
    check(frames == list(range(1, total+1)) and total >= 3, "Need a complete clip")
    check("temporal" not in src, "Use original frames, not an earlier temporal edit")
    w, h = src["size"]
    shift = offset(src["look"], w, cache.spec["fps"])
    args.out.mkdir(parents=True)
    with tempfile.TemporaryDirectory(dir=args.out) as tmp:
        scratch = Path(tmp)
        program = scratch / "temporal"
        subprocess.run([os.getenv("CXX", "c++"), "-O3", "-std=c++17", SOURCE, "-o", program], check=True)
        report = {k: v for k, v in src.items() if k not in ("records", "id")}
        report["temporal"] = dict(source=sha(SOURCE), program=sha(program), shift=shift, parent=src["id"])
        report["records"] = []
        window = {}
        for n in frames:
            rgb = integrate(args.source, scratch, program, (w, h), shift, n, total, window)
            info = context(cache, src["look"]["camera"], w, h, n)
            if n in src["diagnostics"]:
                data = np.load(args.source / f"raw-{n:06d}.npy", mmap_mode="c", allow_pickle=False)
                data[..., :3] = rgb.astype(np.float32) / 255
                record = publish(args.out, data, info, True)
                del data
                check(record["geometry"] == sig[n], "Temporal edit changed geometry")
            else:
                # Only Beauty changes. This frame inherits the verified input
                # geometry signature and parent digest, including the shutter time.
                out = pass_path(args.out, n, "Beauty")
                with out.open("xb") as output:
                    Image.fromarray(rgb).save(output, format="PNG", compress_level=2)
                record = dict(context=info, geometry=sig[n], files=dict(Beauty=sha(out)))
            report["records"].append(record)
    write(args.out / "passes.json", dict(**report, id=key(report)))
    check(audit(args.out, cache) == sig, "Inconsistent timeline or changed geometry")
    print(f"{total} temporal samples bound to {src['id']}. Check motion separately.")


def main():
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    for name in ("source", "cache", "out"):
        p.add_argument("--" + name, type=Path, required=True)
    try:
        temporal(p.parse_args())
    except (OSError, TypeError, KeyError, IndexError, ValueError, OverflowError, subprocess.CalledProcessError) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    main()
