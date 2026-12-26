"""Read-only tool and device inventory for the machine running this command."""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys

SOURCES = {
    "blender": "https://www.blender.org/download/",
    "ffmpeg": "https://ffmpeg.org/download.html",
    "ffprobe": "https://ffmpeg.org/download.html",
    "PIL": "https://pypi.org/project/pillow/",
    "numpy": "https://pypi.org/project/numpy/",
    "cv2": "https://pypi.org/project/opencv-python-headless/",
    "scipy": "https://pypi.org/project/scipy/",
}

PROBE = """
import bpy, json, importlib.util, sys
p = bpy.context.preferences.addons.get('cycles')
if p:
    p.preferences.refresh_devices()
print('ASTRA_PROBE=' + json.dumps(dict(
    version=bpy.app.version_string, python=sys.version.split()[0],
    numpy=importlib.util.find_spec('numpy') is not None,
    cycles=bool(p), devices=[(d.type, d.name) for d in p.preferences.devices] if p else [])))
"""


def blender_path():
    return os.getenv("BLENDER") or shutil.which("blender") or "/Applications/Blender.app/Contents/MacOS/Blender"


def check(blender, target):
    tools = {k: shutil.which(k) for k in ("ffmpeg", "ffprobe")}
    tools["blender"] = shutil.which(blender)
    modules = {m: importlib.util.find_spec(m) is not None for m in ("PIL", "numpy", "cv2", "scipy")}
    results = dict(platform=platform.system(), arch=platform.machine(),
                   disk_free_bytes=shutil.disk_usage(target).free, python=sys.version.split()[0],
                   tools=tools, python_modules=modules, metal_detected=False)
    if sys.platform == "darwin":
        # System-wide counters only. No memory or performance inference from one snapshot.
        for name in ("machdep.cpu.brand_string", "hw.memsize", "vm.swapusage"):
            info = subprocess.run(["/usr/sbin/sysctl", "-n", name], capture_output=True, text=True)
            results[name] = info.stdout.strip() if not info.returncode else None
    if tools["blender"]:
        try:
            proc = subprocess.run([tools["blender"], "-b", "--factory-startup", "--disable-autoexec",
                                   "--python-exit-code", "1", "--python-expr", PROBE],
                                  capture_output=True, text=True, check=True, timeout=90)
            line = next(s for s in proc.stdout.splitlines() if s.startswith("ASTRA_PROBE="))
            info = results["blender"] = json.loads(line.split("=", 1)[1])
            results["metal_detected"] = any(k == 'METAL' for k, _ in info["devices"])
        except (OSError, subprocess.SubprocessError, StopIteration, ValueError) as exc:
            results["blender_error"] = type(exc).__name__
    results["missing_on_this_host"] = {k: SOURCES[k] for k, value in {**tools, **modules}.items() if not value}
    return results


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--blender", default=blender_path())
    p.add_argument("--disk-at", type=Path, default=Path.cwd())
    p.add_argument("--require-metal", action="store_true", help="Fail if Cycles does not enumerate Metal")
    args = p.parse_args()
    result = check(args.blender, args.disk_at)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if args.require_metal and not result["metal_detected"]:
        sys.exit("Metal not detected here. Do not use this host as a Mac benchmark.")
