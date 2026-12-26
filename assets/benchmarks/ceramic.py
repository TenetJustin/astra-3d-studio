"""Paired Cycles benchmark using Astra's unchanged 3.2 vase, profile and lens."""
import argparse
import hashlib
import json
import platform
import sys
import time
from pathlib import Path

import bpy
from mathutils import Vector

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import astra_edits
import geometry


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def baseline(scene):
    profile = json.loads((ROOT / "assets/geometry.json").read_text())
    patch = json.loads((ROOT / "assets/vase-patch.json").read_text())
    obj = geometry.build(profile)
    geometry.studio(scene, profile["profile_mm"])
    astra_edits.apply(obj, patch["vase"])
    bpy.context.view_layer.update()
    astra_edits.verify_applied(obj, patch["vase"])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--size", type=int, default=960)
    p.add_argument("--samples", type=int, default=48)
    p.add_argument("--phase", choices=["before", "after", "both"], default="both")
    args = p.parse_args(sys.argv[sys.argv.index("--")+1:])
    if not bpy.app.background or not 64 <= args.size <= 4096 or not 1 <= args.samples <= 1024:
        p.error("Run in background. Size 64..4096, samples 1..1024.")
    out = args.out.resolve()
    out.mkdir(exist_ok=True, parents=True)
    manifest = out / "metrics.json"
    if args.phase == "after":
        log = json.loads(manifest.read_text())
        if (log["views"]["before"]["project"] != digest(out / "before.blend") or
                log["views"]["before"]["image"] != digest(out / "before.png")):
            p.error("Baseline changed")
        bpy.ops.wm.open_mainfile(filepath=str(out / "before.blend"), load_ui=False, use_scripts=False)
    else:
        if manifest.exists() or bpy.data.filepath:
            p.error("Use --factory-startup with no input, a fresh directory and --disable-autoexec")
        bpy.ops.wm.read_factory_settings(use_empty=True)
        baseline(bpy.context.scene)
        log = dict(schema="astra-ceramic/1", views={},
                   source={f: digest(ROOT / f) for f in ["assets/geometry.json", "assets/vase-patch.json",
                                                         "scripts/geometry.py", "scripts/astra_edits.py"]},
                   limits="Cycles CPU. Same native viewpoint, lens and geometry. Changes combine the set, "
                          "lighting and materials. No matched photo or measured glaze. Timings are single runs.")
    scene = bpy.context.scene
    cam = scene.camera
    obj = scene.objects["Vase"]

    def shoot(name, save):
        image, project = out / (name + ".png"), out / (name + ".blend")
        if any(path.exists() or path.is_symlink() for path in (image, project)):
            p.error("Use new output paths")
        bpy.context.view_layer.update()
        settings = dict(blender=bpy.app.version_string, device=scene.cycles.device, engine=scene.render.engine,
                        lens=cam.data.lens, matrix=[list(row) for row in cam.matrix_world],
                        resolution=[scene.render.resolution_x, scene.render.resolution_y],
                        transform=scene.view_settings.view_transform, look=scene.view_settings.look,
                        exposure=scene.view_settings.exposure, seed=scene.cycles.seed,
                        samples=scene.cycles.samples, adaptive=scene.cycles.use_adaptive_sampling,
                        denoiser=(scene.cycles.denoiser if scene.cycles.use_denoising else "disabled"),
                        frame=scene.frame_current,
                        geometry=astra_edits.geometry_digest(obj, bpy.context.evaluated_depsgraph_get()))
        if name in ("after", "material") and settings != log["views"]["before"]["settings"]:
            raise ValueError("Unmatched baseline camera, render or object")
        row = {"settings": settings, "host": platform.system() + " " + platform.machine()}
        if save:
            scene.render.filepath = "//" + image.name
            bpy.ops.wm.save_as_mainfile(filepath=str(project), copy=True, compress=True)
            row["project"] = digest(project)
        scene.render.filepath = str(image)
        t = time.perf_counter()
        bpy.ops.render.render(write_still=True)
        row.update(seconds=round(time.perf_counter() - t, 4), image=digest(image))
        log["views"][name] = row
        manifest.write_text(json.dumps(log, indent=2, allow_nan=False) + "\n", encoding="utf8")

    if args.phase != "after":
        scene.render.resolution_x = scene.render.resolution_y = args.size
        scene.render.resolution_percentage = 100
        scene.render.image_settings.file_format = "PNG"
        scene.cycles.samples = args.samples
        scene.render.threads_mode = "FIXED"
        scene.render.threads = 2
        scene.cycles.device = "CPU"
        scene.cycles.seed = 0
        scene.cycles.use_adaptive_sampling = False
        scene.cycles.use_denoising = True
        try:
            scene.cycles.denoiser = "OPENIMAGEDENOISE"
        except TypeError:  # Some distribution Blender builds do not include OIDN.
            scene.cycles.use_denoising = False
        shoot("before", True)
    if args.phase != "before":
        import finish
        log["finish"] = digest(ROOT / "scripts/finish.py")
        finish.dress(scene, obj)
        shoot("after", True)
        target = Vector((0, 0, .0875))
        cam.location = target + Vector((-.16, -.31, .237))
        cam.rotation_euler = (target - cam.location).to_track_quat("-Z", "Y").to_euler()
        shoot("holdout", False)
        bpy.ops.wm.open_mainfile(filepath=str(out / "before.blend"), load_ui=False, use_scripts=False)
        scene = bpy.context.scene
        cam, obj = scene.camera, scene.objects["Vase"]
        finish.apply_demo_materials(scene, obj)
        shoot("material", False)


if __name__ == "__main__":
    main()
