"""Top-down water optics preview. Metal results are checked against NumPy before publication."""
import argparse
import json
import math
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import numpy as np
from PIL import Image

from field_cache import Cache, check, key, read, write
from surf import FIELDS, SOURCE, settings

ATOL, RTOL = 2e-5, 2e-5


def parameters(look):
    settings(look)  # Validate against the production shader's material schema.
    sun, water = look['sun'], look['water']
    cos_air = math.sin(math.radians(sun['elevation']))
    ior = water['ior']
    cos_water = math.sqrt(1 - (1 - cos_air ** 2) / ior ** 2)
    # Refracted light down to the bed, then a vertical return path.
    return np.array([*water['absorption'], 1 + 1 / max(0.01, cos_water), cos_air * sun['power'],
                     ((ior - 1) / (ior + 1)) ** 2, water['foam'], look['exposure']], dtype='<f4')


def reference(cells, p):
    bed, surface, foam, wet, vx, vy, rock = np.split(cells, 7, axis=2)
    h = np.maximum(0, surface - bed)
    direct, sky, sand, stone, shoal, deep = np.array([
        [1, .814, .56], [.22, .32, .46], [.56, .375, .215], [.118, .090, .055],
        [.004, .155, .19], [.001, .027, .058]], dtype='<f4')
    bottom = (sand + (stone - sand) * rock) * (1 - .48 * wet)
    bottom *= direct * p[4] + sky * (.4 + .65 * rock)
    trans = np.exp(-p[:3] * (h * p[3]))
    scatter = (shoal + (deep - shoal) * np.clip(h / 1.85, 0, 1)) * (.52 + .86 * p[4])
    sea = (scatter + (bottom - scatter) * trans) * (1 - p[5]) + sky * p[5]
    milk = direct * (.18 + .8 * p[4]) + sky * 1.15
    cover = np.clip(foam * p[6] * (.88 + .04 * np.minimum(3, np.hypot(vx, vy))), 0, 1)
    rgb = bottom + (sea + (milk - sea) * cover - bottom) * np.clip(h / .025, 0, 1)
    return np.concatenate((rgb * p[7], h), axis=-1)


def metal(path, params, shape):
    check(sys.platform == 'darwin', 'Metal requires macOS')
    swiftc = shutil.which('swiftc')
    check(swiftc, 'Metal requires swiftc with Apple SDK')
    with tempfile.TemporaryDirectory() as tmp:
        binary, config, raw = (Path(tmp) / n for n in ('optics', 'params.f32', 'samples.f32'))
        params.tofile(config)
        subprocess.run([swiftc, '-O', SOURCE / 'optics.swift', '-o', binary], check=True)
        name = subprocess.check_output([binary, path, config, raw], text=True).strip()
        check(name and raw.stat().st_size == math.prod(shape) * 4, 'Missing device or short Metal output')
        return np.fromfile(raw, dtype='<f4').reshape(shape), name


def evaluate(data, p, gpu=None):
    shape = (*data.shape[:2], 4)
    output = np.empty(shape, dtype='<f4') if gpu is None else gpu
    check(output.shape == shape, 'Incorrect output dimensions')
    error = 0.
    for y in range(0, len(data), 128):
        block = slice(y, y + 128)
        expected = reference(data[block], p)
        check(np.isfinite(expected).all(), 'Non-finite optics')
        if gpu is None:
            output[block] = expected
        else:
            check(np.allclose(output[block], expected, atol=ATOL, rtol=RTOL),
                  f'Metal differs from NumPy near row {y}')
            error = max(error, float(np.max(np.abs(expected - output[block]))))
    return output, error if gpu is not None else None


def preview(args):
    cache = Cache(args.cache)
    check(cache.spec["fields"] == FIELDS and max(cache.spec["width"], cache.spec["height"]) <= 2048,
          "Expected a seven-channel surf cache up to 2048 per side")
    check(not args.out.exists() and not args.out.is_symlink(), 'Use a new output directory')
    data = cache.data(args.frame)
    for i in (2, 3, 6):
        check(0 <= data[..., i].min() and data[..., i].max() <= 1, f"Invalid {FIELDS[i]}")
    look = json.loads(read(args.look))
    p = parameters(look)
    gpu = name = None
    if args.device == 'metal':
        gpu, name = metal(cache.frame(args.frame), p, (*data.shape[:2], 4))
    pixels, error = evaluate(data, p, gpu)
    rgb, depth = pixels[::-1, :, :3], pixels[::-1, :, 3]  # World +Y up.
    rgb = np.maximum(0, rgb)
    x = np.clip((rgb * (2.51 * rgb + .03)) / (rgb * (2.43 * rgb + .59) + .14), 0, 1)
    color = np.where(x <= .0031308, 12.92 * x, 1.055 * x ** (1 / 2.4) - .055)
    args.out.mkdir(parents=True)
    Image.fromarray(np.rint(color * 255).astype('uint8')).save(args.out / "color.png")
    Image.fromarray(np.rint(np.clip(depth / 5, 0, 1) * 255).astype('uint8')).save(args.out / "depth.png")
    np.save(args.out / 'depth.npy', depth, allow_pickle=False)
    report = dict(schema="astra-optics/1", cache=cache.id, frame=args.frame, look=key(look),
                  device=args.device, metal_device=name, max_depth_m=float(depth.max()),
                  checked_pixels=int(depth.size) if gpu is not None else 0,
                  max_abs_error=error, atol=ATOL, rtol=RTOL)
    write(args.out / 'optics.json', report)
    print(json.dumps(report, allow_nan=False))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--cache", required=True, type=Path)
    parser.add_argument("--frame", type=int, default=1)
    parser.add_argument("--look", type=Path, default=SOURCE / 'look.json')
    parser.add_argument("--device", choices=("cpu", "metal"), default="cpu")
    parser.add_argument("--out", required=True, type=Path)
    try:
        preview(parser.parse_args())
    except (ValueError, KeyError, TypeError, OSError, OverflowError, subprocess.CalledProcessError) as err:
        parser.error(str(err))
