"""Create or revise a Blender asset, inspect geometry, render evidence and verify delivery."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys


SCRIPTS = Path(__file__).resolve().parent


def options():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source", type=Path, help="Editable .blend file or a geometry.py profile (.json)")
    p.add_argument("--out", required=True, type=Path, help="New directory")
    p.add_argument("--blender", default=os.environ.get("BLENDER", "blender"))
    p.add_argument("--patch", type=Path)
    p.add_argument("--shared-scenes", action="store_true")
    p.add_argument("--by-id", action="store_true")
    p.add_argument("--allow-affected", action="append", default=[])
    p.add_argument("--glb", action="store_true", help="Verify GLB by reimport after mesh audit")
    p.add_argument("--size", type=int, default=384)
    p.add_argument("--samples", type=int, default=4)
    p.add_argument("--views", nargs="+", choices=["front", "side", "back", "3quarter", "top"])
    p.add_argument("--modes", nargs="+", choices=["material", "clay", "wire"])
    p.add_argument("--focus")
    p.add_argument("--require-uv", action="store_true")
    p.add_argument("--require-material", action="store_true")
    p.add_argument("--require-closed", action="store_true")
    p.add_argument("--welded", action="store_true")
    p.add_argument("--max-stretch", type=float)
    args = p.parse_args()
    if not args.source.is_file() or args.source.suffix.lower() not in {'.blend', '.json'}:
        p.error("Pass an existing .blend or geometry profile .json")
    if args.out.exists() or args.out.is_symlink():
        p.error("Output must be a new directory")
    if (args.by_id or args.allow_affected or args.shared_scenes) and not args.patch:
        p.error("Edit flags require --patch")
    if not shutil.which(args.blender):
        p.error("Blender not found, pass --blender PATH")
    if args.patch:
        if not args.patch.is_file():
            p.error("Cannot find patch")
        try:
            import PIL.Image  # noqa: F401
        except ImportError:
            p.error("Before/after comparison needs Pillow in the Python running studio.py")
    return args


def run(args):
    out = args.out.resolve()
    out.mkdir(parents=True)
    summary = dict(version="2.0.0", source=args.source.name, steps=[], technical="pending",
                   visual="unreviewed", mesh_warnings={})

    def record():
        (out / "report.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2),
                                         encoding="utf-8")

    def call(step, command):
        item = dict(step=step, log=step + ".log", status="running")
        summary["steps"].append(item)
        record()
        print(step, flush=True)
        with (out / item["log"]).open("xb") as stream:
            result = subprocess.run(command, stdout=stream, stderr=subprocess.STDOUT)
        item["status"] = "failed" if result.returncode else "ok"
        if result.returncode:
            raise RuntimeError(f"{step} failed. See {out / item['log']}")

    def blender(step, script, source, flags):
        command = [args.blender, "-b", "--factory-startup", "--disable-autoexec"]
        if source:
            command.append(source)
        call(step, command + ["--python-exit-code", "1", "-P", SCRIPTS / script, "--", *flags])

    try:
        source = args.source.resolve()
        if source.suffix.lower() == '.json':
            shutil.copyfile(source, out / "profile.json")
            source = out / "model.blend"
            blender("build", "geometry.py", None, ["--config", out / "profile.json", "--out", source])
        target = source
        views = ["--size", str(args.size), "--samples", str(args.samples)]
        if args.views:
            views.extend(["--views", *args.views])
        if args.modes:
            views.extend(["--modes", *args.modes])
        if args.focus:
            views.extend(["--focus", args.focus])
        if args.patch:
            shutil.copyfile(args.patch, out / "patch.json")
            edit = ["--out", out / "edit", "--patch", out / "patch.json"]
            if args.shared_scenes:
                edit.append("--shared-scenes")
            if args.by_id:
                edit.append("--by-id")
            for name in args.allow_affected:
                edit.extend(["--allow-affected", name])
            blender("edit", "scene.py", source, edit)
            target = out / "edit" / "revision.blend"
        flags = ["--out", out / "mesh.json", "--evaluated", "--strict"]
        for option in ("require_uv", "require_material", "require_closed", "welded"):
            if getattr(args, option):
                flags.append("--" + option.replace("_", "-"))
        if args.max_stretch is not None:
            flags.extend(["--max-stretch", str(args.max_stretch)])
        blender("mesh", "validate_mesh.py", target, flags)
        mesh = json.loads((out / "mesh.json").read_text(encoding="utf-8"))
        summary["mesh_warnings"] = {o["name"]: o["warnings"] for o in mesh["objects"] if o["warnings"]}
        if args.patch:
            blender("baseline", "render_views.py", source, ["--out", out / "before", *views])
            views = ["--match", out / "before" / "manifest.json"]
        blender("views", "render_views.py", target, ["--out", out / "views", *views])
        if args.patch:
            call("comparison", [sys.executable, SCRIPTS / "compare_views.py", out / "before",
                                out / "views", "--out", out / "comparison.png"])
        if args.glb:
            blender("export", "scene.py", target, ["--out", out / "export", "--glb"])
        summary["technical"] = "passed"
    except Exception as error:
        summary.update(technical="failed", error=str(error))
        raise
    finally:
        record()
    print(f"Technical checks passed. Review images before delivery. Report: {out / 'report.json'}")


if __name__ == "__main__":
    run(options())
