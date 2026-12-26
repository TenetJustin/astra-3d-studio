"""Report the two 120-frame surf runs. No visual grade is inferred from hashes or cost."""
import argparse
from pathlib import Path
import hashlib
import json
import statistics
import subprocess

import numpy as np

from field_cache import Cache, check, key, read, sha, write
from surf import audit


def cost(path, manifest):
    data = json.loads(read(path))
    check(data["status"] == "recorded" and data["returncode"] == 0 and
          data["cache_delta_bytes"] == 0, "Unsuccessful measurement or cache size changed")
    check(any(obj["sha256"] == sha(manifest) for obj in data["artifacts"]),
          "Measurement belongs to a different pass manifest")
    return {k: data[k] for k in ("wall_s", "peak_rss_bytes", "host", "cache_before_bytes")}


def check_flicker(path, left, right):
    data = json.loads(read(path))
    check(data["mode"] == "flicker" and data["roi"] == [134, 211, 54, 44] and
          data["fps"] == 24 and data["count"] == 120, "Mismatched test regions")
    for label, rows in (("reference", left), ("render", right)):
        digest = hashlib.sha256()
        for row in rows:
            digest.update(bytes.fromhex(row["files"]["Beauty"]))
        check(digest.hexdigest() == data[label]["sequence_sha256"], "Stale flicker measurement")
    usable = [r for r in data["frames"] if r["status"] == "measured"]
    result = dict(status=data["status"], roi=data["roi"], units=data["units"], measured=len(usable),
                  unmeasured=data["unmeasured_frames"], opencv=data["opencv"])
    if usable:
        result.update(before_median_p95=statistics.median(x["reference_p95"] for x in usable),
                      candidate_median_p95=statistics.median(x["p95"] for x in usable),
                      common_coverage=statistics.mean(x["valid_fraction"] for x in usable))
    return result


def inspect(path):
    data = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-count_frames",
                      "-show_streams", "-of", "json", path]))
    video, audio = (next(s for s in data["streams"] if s["codec_type"] == t) for t in ("video", "audio"))
    check([video["width"], video["height"], video["avg_frame_rate"], video["nb_read_frames"]] ==
          [1024, 576, "24/1", "120"] and abs(float(video["duration"])-5) < .001 and
          abs(float(audio["duration"])-5) < .025, "Unexpected A/V timeline")
    pcm = subprocess.check_output(["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-i", path,
                                   "-map", "0:a:0", "-f", "s16le", "-"])
    return dict(rate=audio["sample_rate"], channels=audio["channels"], samples_bytes=len(pcm),
                pcm_sha256=hashlib.sha256(pcm).hexdigest())


def trace_grid(cache, out):
    """Measure fixed water columns, not trajectories of individual droplets."""
    n = cache.spec["width"]
    spacing = 40.0 / (n-1)
    tracks = {"rock": [], "breaker": [], "beach": [], "approach": []}
    sites = [(-7.2, 4.2), (-.2, 5.0), (3.3, .6), (6.8, 8.5)]
    previous = None
    jumps = []
    for i in range(cache.spec["frames"]):
        data = cache.data(i+1)
        surface = np.maximum(data[..., 1], data[..., 0])
        if previous is not None:
            delta = abs(surface-previous)
            y, x = np.unravel_index(delta.argmax(), delta.shape)
            jumps.append(dict(frame=i+1, max_abs_dz=float(delta[y, x]), cell=[int(x), int(y)]))
        previous = surface
        for name, (x, y) in zip(tracks, sites):
            col, row = round((x+20)/spacing), round((y+5)/spacing)
            tracks[name].append([i, col*spacing-20, row*spacing-5, float(surface[row, col])])
    trace = dict(sourceSha256=sha(cache.root / "cache.json"), fps=cache.spec["fps"], tracks=tracks)
    write(out/"trace.json", trace)
    write(out/"grid-deltas.json", jumps)
    return dict(columns=n*n, pairs=len(jumps), peak=max(jumps, key=lambda row: row["max_abs_dz"]),
                units="Vertical change in metres at a fixed grid position per frame, all cells.",
                trace_sha256=sha(out/"trace.json"), deltas_sha256=sha(out/"grid-deltas.json"))


def compare(base, out):
    cache = Cache(base / "cache")
    check(cache.spec["frames"] == 120 and cache.spec["fps"] == 24, "Use the 5 second demo")
    signatures = []
    reports = []
    for folder in (base / "day", out / "new", out / "stabilized"):
        signatures.append(audit(folder, cache))
        doc = json.loads(read(folder / "passes.json"))
        check(doc["frames"] == list(range(1, 121)) and doc["diagnostics"] == [1, 41, 80, 120],
              "Expected the complete demo and diagnostic frames")
        reports.append(doc)
    a, b, c = reports
    check(a["id"] == b["baseline"] and b["id"] == c["temporal"]["parent"]
          and a["look"] == b["look"] == c["look"] and signatures[0] == signatures[1] == signatures[2],
          "Mismatched geometry, lighting or source revision")
    for name, path in (("before.mp4", base/"surf.mp4"), ("before.png", base/"day/frame-000080.png"),
                       ("after.png", out/"stabilized/frame-000080.png"),
                       ("holdout-before.png", base/"day/frame-000109.png"),
                       ("holdout.png", out/"stabilized/frame-000109.png")):
        check(sha(out/name) == sha(path), "Wrong comparison asset: "+name)
    audio = inspect(out/"before.mp4")
    check(audio == inspect(out/"after.mp4"), "Audio differs after decoding")
    info = dict(schema="astra-surf-comparison/1", story="Rocky coastal shallows",
                baseline="Astra 3.1 original demo, unchanged in 3.2", size=a["size"], fps=24, frames=120,
                example=80, holdout=109, look=a["look"], cache=cache.id, events=a["events"],
                signatures=key(signatures[0]), matching_geometry=len(signatures[0]),
                diagnostics=a["diagnostics"], audio=audio, before=cost(base/"render.json", base/"day/passes.json"),
                motion=trace_grid(cache, out),
                relight=cost(out/"relight.json", out/"new/passes.json"), temporal=cost(out/"temporal.json", out/"stabilized/passes.json"),
                flow_before_filter=check_flicker(out/"check/report.json", a["records"], b["records"]),
                flow_after_filter=check_flicker(out/"stable-check/report.json", a["records"], c["records"]),
                files={name: sha(out/name) for name in ("before.png", "after.png", "holdout.png",
                                                        "holdout-before.png", "before.mp4", "after.mp4")},
                limitations=["Filtered camera-stationary detail is tested on one small partially covered rock.",
                             "The crest remains a shallow-water height field. No true spray or overturning.",
                             "The relight timing includes one original raster pass and input and output audit.",
                             "Peak process RSS values are per command. Encoding and motion QA are separate.",
                             "Measurements are local runs under varying host load, not a device comparison."])
    write(out/"metrics.json", info)
    print(json.dumps(info["flow_after_filter"], ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    compare(args.base, args.out)
