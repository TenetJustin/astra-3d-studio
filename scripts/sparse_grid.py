"""Lossless keyframes and changed-tile XOR deltas for Astra float32 simulation grids."""
import argparse
import json
from pathlib import Path
import tempfile
import time
import zlib

import numpy as np

from field_cache import Cache, check, grid_file, read, sha, write


SCHEMA = "astra-sparse/1"


def regular(path):
    check(path.is_file() and not path.is_symlink(), f"Expected a regular file: {path.name}")
    return path


def sidecars(src, dest, cache):
    meta = {"cache": sha(regular(src / "cache.json")), "events": None}
    events = src / "events.json"
    if events.exists() or events.is_symlink():
        doc = json.loads(read(regular(events)))
        if isinstance(doc, dict) and "cache_id" in doc:
            check(doc["cache_id"] == cache.id, "Events belong to another simulation")
        meta["events"] = sha(events)
    for stem, digest in meta.items():
        if digest:
            path = dest / (stem + ".json")
            path.write_bytes((src / path.name).read_bytes())
            check(sha(path) == digest, f"Metadata changed: {stem}")
    return meta


def tiles(shape, tile):
    for y in range(0, shape[0], tile):
        for x in range(0, shape[1], tile):
            yield slice(y, y+tile), slice(x, x+tile)


def encode(current, previous, tile, mask_bytes):
    if previous is None:
        return zlib.compress(current.tobytes(), 1), 0
    buf = bytearray(mask_bytes)
    count = 0
    for i, area in enumerate(tiles(current.shape, tile)):
        delta = np.bitwise_xor(current[area], previous[area])
        if delta.any():
            count += 1
            buf[i // 8] |= 1 << (i % 8)
            buf.extend(delta.tobytes())
    return zlib.compress(buf, 1), count


def decode(path, previous, shape, tile, mask_bytes, capacity):
    # Bound both the compressed input and decompressed data, even for a forged index.
    check(path.stat().st_size <= 2*capacity+128, f"Oversize packet: {path.name}")
    stream = zlib.decompressobj()
    data = stream.decompress(path.read_bytes(), capacity+1)
    check(stream.eof and not stream.unused_data and len(data) <= capacity,
          f"Invalid or truncated packet: {path.name}")
    if previous is None:
        check(len(data) == capacity, f"Bad keyframe length: {path.name}")
        return np.frombuffer(data, dtype="<u4").reshape(shape).copy(), 0
    pos, count = mask_bytes, 0
    check(len(data) >= pos, f"Missing tile mask: {path.name}")
    for i, area in enumerate(tiles(shape, tile)):
        if data[i // 8] & (1 << (i % 8)):
            block = previous[area]
            check(pos + block.nbytes <= len(data), f"Incomplete tile {i}: {path.name}")
            delta = np.frombuffer(data, dtype="<u4", count=block.size, offset=pos).reshape(block.shape)
            check(delta.any(), f"Empty changed tile {i}: {path.name}")
            np.bitwise_xor(block, delta, out=block)
            pos += block.nbytes
            count += 1
    check(pos == len(data) and data[mask_bytes-1] >> (i%8 + 1) == 0, f"Bad delta length or mask: {path.name}")
    return previous, count


def transcode(src, dest, packing, tile, key_every):
    start = time.perf_counter()
    regular(src / "cache.json")
    cache = Cache(src)
    spec = cache.spec
    shape = (spec["height"], spec["width"], len(spec["fields"]))
    size = 4*shape[0]*shape[1]*shape[2]
    check(size <= 512*1024**2, "A single raw frame may not exceed 512 MiB")
    meta = sidecars(src, dest, cache)
    check(Cache(dest).id == cache.id, "Cache changed during copy")
    if not packing:
        index = json.loads(read(regular(src / "sparse.json")))
        check(index["schema"] == SCHEMA and index["metadata"] == meta, "Invalid schema or changed metadata")
        tile, key_every = index["tile"], index["key_every"]
    check(type(tile) is int and 1 <= tile <= 2048, "Invalid tile size (1..2048)")
    check(type(key_every) is int and key_every > 0, "Invalid keyframe interval")
    total = ((shape[0]+tile-1)//tile)*((shape[1]+tile-1)//tile)
    mask_bytes = (total+7)//8
    previous = None
    active = delta_frames = packed_bytes = 0
    for n in range(1, spec["frames"]+1):
        if (n-1) % key_every == 0:
            previous = None
        else:
            delta_frames += 1
        name = f"frame-{n:06d}.sgz"
        if packing:
            regular(grid_file(src, n))
            current = cache.data(n).view("<u4")
            packet, count = encode(current, previous, tile, mask_bytes)
            packed_bytes += (dest / name).write_bytes(packet)
            previous = current
        else:
            path = regular(src / name)
            packed_bytes += path.stat().st_size
            limit = size + (0 if previous is None else mask_bytes)
            previous, count = decode(path, previous, shape, tile, mask_bytes, limit)
            target = grid_file(dest, n)
            previous.tofile(target)
            check(target.stat().st_size == size and sha(target) == cache.checksums[n-1],
                  f"Restored frame {n} does not match the original")
            check(np.isfinite(previous.view("<f4")).all(), f"Non-finite values in frame {n}")
        active += count
    stats = dict(seconds=round(time.perf_counter()-start, 6), raw_bytes=size*spec["frames"],
                 packed_bytes=packed_bytes, frames=spec["frames"], keyframes=spec["frames"]-delta_frames,
                 delta_tiles=total*delta_frames, active_tiles=active,
                 active_ratio=active/(total*delta_frames) if delta_frames else None)
    if packing:
        write(dest / "sparse.json", dict(schema=SCHEMA, tile=tile, key_every=key_every, metadata=meta, stats=stats))
    return stats


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(dest="command", required=True)
    for op in ("pack", "unpack"):
        cmd = commands.add_parser(op)
        cmd.add_argument("src", type=Path)
        cmd.add_argument("--out", type=Path, required=True)
        if op == "pack":
            cmd.add_argument("--tile", type=int, default=32)
            cmd.add_argument("--key-every", type=int, default=24)
    args = cli.parse_args()
    src, out = args.src.resolve(), args.out.resolve()
    if args.out.is_symlink() or out.exists() or src in out.parents:
        cli.error("Choose a new output directory outside the source")
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
            dest = Path(tmp) / "result"
            dest.mkdir()
            stats = transcode(src, dest, args.command == "pack",
                              getattr(args, "tile", None), getattr(args, "key_every", None))
            dest.rename(out)
        print(json.dumps(stats, allow_nan=False))
    except (ValueError, TypeError, KeyError, OSError, zlib.error, AttributeError, OverflowError) as exc:
        cli.error(str(exc))


if __name__ == "__main__":
    main()
