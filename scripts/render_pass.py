"""Render original Cycles shots to resumable PNG frames in one Blender process."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import sys
import tempfile
import time
import uuid

import bpy
import _cycles


def options(scene):
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--device", required=True, choices=["CPU", "METAL", "CUDA", "OPTIX", "HIP", "ONEAPI"])
    p.add_argument("--frames", nargs="+", type=int)
    p.add_argument("--start", type=int)
    p.add_argument("--end", type=int)
    p.add_argument("--step", type=int, default=1)
    p.add_argument("--order", choices=["sequential", "alternating"], default="sequential")
    p.add_argument("--size", nargs=2, type=int)
    p.add_argument("--samples", type=int)
    p.add_argument("--denoise", choices=["scene", "off", "oidn"], default="scene")
    p.add_argument("--oidn-device", choices=["scene", "cpu", "gpu"], default="scene")
    for flag in ("adaptive", "motion-blur"):
        p.add_argument("--" + flag, choices=["scene", "off", "on"], default="scene")
    p.add_argument("--shutter", type=float)
    p.add_argument("--resume", action="store_true")
    p.add_argument("--max-seconds", type=float)
    p.add_argument("--dependency", type=Path, action="append", default=[])
    p.add_argument("--baked", action="store_true")
    args = p.parse_args(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])
    if not bpy.app.background or not bpy.data.filepath or scene.render.engine != "CYCLES":
        p.error("Open a saved Cycles scene in a dedicated Blender background process")
    if args.out.is_symlink():
        p.error("Refusing symlink output")
    args.out = args.out.resolve()
    if args.start is not None or args.end is not None:
        if (args.frames or args.start is None or args.end is None
                or not 0 <= args.start <= args.end <= 999999 or args.step < 1):
            p.error("Use --start N --end M (inclusive), positive step, no --frames")
        args.frames = list(range(args.start, args.end + 1, args.step))
    elif args.step != 1:
        p.error("--step requires --start and --end")
    else:
        args.frames = sorted(args.frames or [scene.frame_current])
    if (len(args.frames) != len(set(args.frames)) or min(args.frames) < 0 or max(args.frames) > 999999):
        p.error("Use distinct frame numbers in 0..999999")
    if args.order == "alternating":
        args.frames = args.frames[::2] + args.frames[1::2]
    if args.max_seconds is not None and not 0 < args.max_seconds < math.inf:
        p.error("Expected positive finite --max-seconds")
    if (args.size and min(args.size) < 4) or (args.samples is not None and args.samples < 1):
        p.error("Expected width and height >= 4 and positive samples")
    return args


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def preflight(scene, args):
    render = scene.render
    editor = scene.sequence_editor
    if render.use_multiview or render.use_border or (editor and render.use_sequencer and
            (getattr(editor, 'strips', None) or getattr(editor, 'sequences', None))):
        raise ValueError("Use a dedicated job for multiview, borders or video strips")
    simulations = []
    caches = []
    if scene.rigidbody_world:
        simulations.append("rigid body")
        caches.append(scene.rigidbody_world.point_cache)
    for obj in scene.objects:
        for mod in obj.modifiers:
            if mod.show_render and mod.type in {'CLOTH', 'SOFT_BODY', 'FLUID', 'DYNAMIC_PAINT', 'PARTICLE_SYSTEM'}:
                simulations.append(obj.name + '/' + mod.type)
                cache = getattr(mod, 'point_cache', None)
                if cache:
                    caches.append(cache)
    trees = [getattr(scene, "node_tree", None), getattr(scene, "compositing_node_group", None)]
    trees.extend(m.node_group for o in scene.objects for m in o.modifiers if m.type == "NODES")
    seen = set()
    while trees:
        tree = trees.pop()
        if tree is None or tree.as_pointer() in seen:
            continue
        seen.add(tree.as_pointer())
        for node in tree.nodes:
            if node.type == 'OUTPUT_FILE':
                raise ValueError("Review compositor file outputs before rendering")
            if node.type == 'GROUP':
                trees.append(node.node_tree)
            if node.type == 'SIMULATION_OUTPUT':
                simulations.append(tree.name)
    if simulations and not args.baked:
        raise ValueError(f"Bake simulations before rendering, then pass --baked: {simulations}")
    if any(not c.is_baked for c in caches):
        raise ValueError("Unbaked point cache in source scene")
    if any(c.use_disk_cache or c.use_external for c in caches) and not args.dependency:
        raise ValueError("Include disk caches using --dependency DIR")
    return simulations


def assets(args):
    paths = {Path(bpy.data.filepath).resolve(), Path(__file__).resolve()}
    directories = []
    for dep in args.dependency:
        dep = dep.resolve(strict=True)
        if dep.is_dir():
            if args.out == dep or dep in args.out.parents:
                raise ValueError("Keep output outside dependency directories")
            directories.append(dep)
            paths.update(p.resolve() for p in dep.rglob('*') if p.is_file())
        else:
            paths.add(dep)
    for img in bpy.data.images:
        if img.source not in {"SEQUENCE", "TILED"} or img.packed_file:
            continue
        src = Path(bpy.path.abspath(img.filepath, library=img.library)).resolve()
        if not any(d in src.parents for d in directories):
            raise ValueError("Include sequence/UDIM directory with --dependency DIR")
        if img.source == "TILED":
            for tile in img.tiles:
                paths.add(Path(str(src).replace('<UDIM>', str(tile.number))))
    for filename in bpy.utils.blend_paths(absolute=True, packed=False):
        if filename and '<UDIM>' not in filename:
            path = Path(filename).resolve()
            if path not in directories:
                paths.add(path)
    if os.environ.get("OCIO"):
        paths.add(Path(os.environ["OCIO"]).resolve())
    result = {}
    for path in sorted(paths):
        if args.out in path.parents or not path.is_file():
            raise ValueError(f"Missing or unsafe dependency: {path}")
        result[str(path)] = digest(path)
    return result


def setup(scene, args):
    r, c = scene.render, scene.cycles
    prefs = bpy.context.preferences.addons["cycles"].preferences
    prefs.refresh_devices()
    backend = args.device
    if backend != 'CPU':
        if not any(d.type == backend for d in prefs.devices):
            raise RuntimeError(f"Cycles backend unavailable: {backend}")
        prefs.compute_device_type = backend
        prefs.refresh_devices()
    for device in prefs.devices:
        device.use = device.type == backend
    c.device = 'CPU' if backend == 'CPU' else 'GPU'
    enabled = sorted(d.name for d in prefs.devices if d.use and d.type == backend)
    # Same explicit device override as Blender's --cycles-device, no hybrid +CPU.
    if not enabled or not _cycles.set_device_override(backend):
        raise RuntimeError(f"Could not select Cycles backend: {backend}")
    if args.denoise == 'oidn':
        if not getattr(_cycles, "with_openimagedenoise", True):
            raise RuntimeError("OpenImageDenoise unavailable in this Blender build")
        c.use_denoising, c.denoiser = True, 'OPENIMAGEDENOISE'
        for layer in scene.view_layers:
            layer.cycles.use_denoising = True
    elif args.denoise == 'off':
        c.use_denoising = False
    if c.use_denoising and not c.denoiser:
        raise RuntimeError("Scene denoiser unavailable. Check the build or explicitly use --denoise off")
    oidn = c.use_denoising and c.denoiser == "OPENIMAGEDENOISE"
    if args.oidn_device != "scene":
        if not oidn:
            raise ValueError("--oidn-device needs OpenImageDenoise enabled")
        c.denoising_use_gpu = args.oidn_device == "gpu"
    if oidn and c.denoising_use_gpu and not getattr(prefs, "has_oidn_gpu_devices", lambda: False)():
        raise RuntimeError("No verified OIDN GPU. Check device settings or use --oidn-device cpu")
    if args.adaptive != 'scene':
        c.use_adaptive_sampling = args.adaptive == 'on'
    if args.motion_blur != 'scene':
        r.use_motion_blur = args.motion_blur == 'on'
    if args.shutter is not None:
        if not r.use_motion_blur or not 0 < args.shutter <= 100:
            raise ValueError("Shutter needs motion blur enabled and a value in (0, 100]")
        r.motion_blur_shutter = args.shutter
    if args.samples:
        c.samples = args.samples
        if c.samples != args.samples:
            raise ValueError("Samples outside Blender limits")
        for layer in scene.view_layers:
            layer.samples = 0
    if args.size:
        r.resolution_x, r.resolution_y = args.size
        r.resolution_percentage = 100
        if [r.resolution_x, r.resolution_y] != args.size:
            raise ValueError("Size outside Blender limits")
    r.image_settings.file_format = "PNG"
    r.use_file_extension = r.use_overwrite = True
    size = [value * r.resolution_percentage // 100 for value in (r.resolution_x, r.resolution_y)]
    return dict(blender=bpy.app.version_string, build=bpy.app.build_hash.decode(), scene=scene.name,
                camera=scene.camera.name if scene.camera else None, world=scene.world.name if scene.world else None,
                requested=backend, enabled=enabled, engine=r.engine, samples=c.samples,
                adaptive=c.use_adaptive_sampling, threshold=c.adaptive_threshold,
                denoise=c.denoiser if c.use_denoising else "off", oidn_gpu=oidn and c.denoising_use_gpu,
                motion_blur=r.use_motion_blur, shutter=r.motion_blur_shutter, seed=c.seed,
                size=size, fps=r.fps/r.fps_base, color=r.image_settings.color_management,
                view=scene.view_settings.view_transform, exposure=scene.view_settings.exposure,
                depth=r.image_settings.color_depth, mode=r.image_settings.color_mode, baked=args.baked)


def write(path, data):
    with tempfile.NamedTemporaryFile("w", encoding='utf8', dir=path.parent, delete=False) as stream:
        json.dump(data, stream, ensure_ascii=False, allow_nan=False)
    Path(stream.name).replace(path)


def decoded(path, size):
    if not path.is_file() or path.is_symlink() or path.stat().st_size < 45:
        return False
    with path.open('rb') as stream:
        stream.seek(-12, 2)
        if stream.read() != b'\x00\x00\x00\x00IEND\xaeB`\x82':
            return False
    try:
        img = bpy.data.images.load(str(path), check_existing=False)
    except RuntimeError:
        return False
    try:
        # Force Blender's image decoder to populate a fresh pixel buffer.
        return list(img.size) == size and len(img.pixels) > 0 and img.has_data
    finally:
        bpy.data.images.remove(img)


def render(scene, args, info, fingerprint, start):
    out, run_id = args.out, uuid.uuid4().hex
    metadata = out / 'records'
    if metadata.is_symlink():
        raise ValueError("Refusing symlink records")
    metadata.mkdir(exist_ok=True)
    rows = {}
    for path in metadata.glob("*.json"):
        row = json.loads(path.read_text(encoding='utf8'))
        frame = row['frame']
        if row['fingerprint'] != fingerprint or path.name != f"{frame:06d}.json":
            raise ValueError(f"Invalid record: {path}")
        rows[frame] = row
    rows = dict(sorted(rows.items(), key=lambda pair: pair[1]['order']))
    sequence = max((r['order'] for r in rows.values()), default=0)
    reused = rendered = 0
    try:
        with tempfile.TemporaryDirectory(dir=out) as tmp:
            for frame in args.frames:
                final = out / f"frame-{frame:06d}.png"
                if final.is_symlink():
                    raise ValueError(f"Refusing symlink: {final}")
                old = rows.get(frame)
                if final.exists() and (not old or not final.is_file()):
                    raise FileExistsError(f"Untracked output. Move it aside first: {final}")
                if (old and final.is_file() and final.stat().st_size == old['bytes']
                        and digest(final) == old['sha256'] and decoded(final, info['size'])):
                    reused += 1
                    continue
                if args.max_seconds and time.perf_counter() - start >= args.max_seconds:
                    raise TimeoutError(f"Time budget exhausted before frame {frame}. Continue with --resume")
                t0 = time.perf_counter()
                scene.frame_set(frame)
                if not scene.camera or scene.render.engine != 'CYCLES':
                    raise ValueError(f"Missing camera or changed engine at frame {frame}")
                temp = Path(tmp) / final.name
                scene.render.filepath = str(temp)
                status = bpy.ops.render.render(write_still=True)
                seconds = time.perf_counter() - t0
                if 'FINISHED' not in status or not decoded(temp, info['size']):
                    raise RuntimeError(f"Missing or undecodable frame {frame}")
                sequence += 1
                row = dict(frame=frame, seconds=seconds, bytes=temp.stat().st_size,
                           sha256=digest(temp), order=sequence, run_id=run_id, fingerprint=fingerprint,
                           requested=info['requested'], size=info['size'], fps=info['fps'],
                           samples=scene.cycles.samples, camera=scene.camera.name)
                if final.exists():
                    quarantine = out / f"unverified-{run_id}-{final.name}"
                    print(f"Preserving rejected frame as {quarantine.name}", flush=True)
                    final.rename(quarantine)
                # A crash before publication leaves a record with a missing PNG.
                write(metadata / f"{frame:06d}.json", row)
                temp.replace(final)
                rows.pop(frame, None)
                rows[frame] = row
                rendered += 1
    finally:
        write(out / 'timings.json', list(rows.values()))
        print(f"Astra pass: {rendered} rendered, {reused} verified and reused", flush=True)


def main():
    start = time.perf_counter()
    scene = bpy.context.scene
    args = options(scene)
    simulations = preflight(scene, args)
    info = setup(scene, args)
    overrides = {k: getattr(args, k) for k in (
        'size', 'samples', 'denoise', 'oidn_device', 'adaptive', 'motion_blur', 'shutter')}
    key = dict(schema="astra-pass/1", settings=info, overrides=overrides,
               simulations=simulations, assets=assets(args))
    fingerprint = hashlib.sha256(json.dumps(key, sort_keys=True, allow_nan=False).encode()).hexdigest()
    manifest = args.out / 'manifest.json'
    if not args.resume:
        args.out.mkdir(parents=True)
        write(manifest, dict(key, fingerprint=fingerprint))
    if not manifest.is_file() or manifest.is_symlink():
        raise ValueError("Need an existing Astra manifest for --resume")
    # Lock releases even if the render process is interrupted.
    with manifest.open("rb") as stream:
        if os.name == 'nt':
            import msvcrt
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if json.load(stream) != dict(key, fingerprint=fingerprint):
            raise ValueError("Render fingerprint mismatch. Use a new output directory")
        render(scene, args, info, fingerprint, start)


if __name__ == "__main__":
    main()
