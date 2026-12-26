"""Measure evaluated object or pose-bone motion over declared contact intervals."""
import argparse
import heapq
import itertools
import json
import math
from pathlib import Path
import sys

import bpy
from mathutils import Vector


LIMITS = ("max_drift", "max_distance", "max_speed", "max_velocity_jump")


def unique(pairs):
    result = {}
    for k, v in pairs:
        if k in result:
            raise ValueError(f"Duplicate field {k}")
        result[k] = v
    return result


def number(n):
    return type(n) in (int, float) and math.isfinite(n)


def anchor(spec):
    if not isinstance(spec, dict) or set(spec) - {"object", "bone", "point"}:
        raise ValueError("Expected object with optional bone and local point")
    objects = [o for o in bpy.context.view_layer.objects if o.name == spec.get("object")]
    if len(objects) != 1:
        raise ValueError(f"Missing or ambiguous object in active view layer: {spec.get('object')}")
    obj = objects[0]
    if "bone" in spec and (not isinstance(spec["bone"], str) or obj.type != 'ARMATURE'
                           or not obj.pose.bones.get(spec["bone"])):
        raise ValueError(f"Unknown pose bone on {obj.name}: {spec['bone']}")
    point = spec.get("point", [0, 0, 0])
    if not isinstance(point, list) or len(point) != 3 or not all(map(number, point)):
        raise ValueError("Expected three finite point coordinates")
    return obj, spec.get("bone"), Vector(point)


def transform(item, graph):
    obj, bone, _ = item
    evaluated = obj.evaluated_get(graph)
    matrix = evaluated.matrix_world
    return matrix @ evaluated.pose.bones[bone].matrix if bone else matrix


def prepare(spec, scene, substeps, trace):
    if not isinstance(spec, dict) or set(spec) - {"id", "start", "end", "target", "relative_to", *LIMITS}:
        raise ValueError("Unknown motion check field")
    name, start, end = spec.get("id"), spec.get("start"), spec.get("end")
    if not isinstance(name, str) or not name.strip():
        raise ValueError("Each check needs a nonempty id")
    if type(start) is not int or type(end) is not int or not scene.frame_start <= start < end <= scene.frame_end:
        raise ValueError(f"{name}: use an inclusive frame range inside the scene")
    if "max_velocity_jump" in spec and (end-start)*substeps < 2:
        raise ValueError(f"{name}: velocity jump requires at least three samples")
    limits = {k: spec[k] for k in LIMITS if k in spec}
    if not limits or not all(number(x) and x >= 0 for x in limits.values()):
        raise ValueError(f"{name}: set one or more finite nonnegative limits")
    target = anchor(spec.get("target"))
    ref = anchor(spec["relative_to"]) if "relative_to" in spec else None
    if ref and ref[:2] == target[:2]:
        raise ValueError(f"{name}: target and reference use the same transform")
    result = dict(id=name, rule=spec, ok=True, samples=0, peaks={}, violations=[])
    if trace:
        result["positions"] = []
    return dict(target=target, ref=ref, result=result)


def measure(track, graph, tick, substeps, fps):
    target, ref, result = track["target"], track["ref"], track["result"]
    frame = tick / substeps
    position = transform(target, graph) @ target[2]
    if ref:
        try:
            position = transform(ref, graph).inverted() @ position - ref[2]
        except ValueError as exc:
            raise ValueError(f"{result['id']} frame {frame}: singular reference transform") from exc
    if not all(map(math.isfinite, position)):
        raise ValueError(f"{result['id']} frame {frame}: invalid coordinates")
    initial = track.setdefault("initial", position)
    metrics = dict(max_drift=math.dist(position, initial), max_distance=math.hypot(*position))
    if "last" in track:
        velocity = tuple((a-b)*fps*substeps for a, b in zip(position, track["last"]))
        metrics["max_speed"] = math.hypot(*velocity)
        if "velocity" in track:
            metrics["max_velocity_jump"] = math.dist(velocity, track["velocity"])
        track["velocity"] = velocity
    track["last"] = position
    result["samples"] += 1
    if "positions" in result:
        result["positions"].append([frame, *position])
    for key, value in metrics.items():
        at = (tick-1)/substeps if key == "max_velocity_jump" else frame
        if key not in result["peaks"] or result["peaks"][key]["value"] < value:
            result["peaks"][key] = dict(frame=at, value=value)
        if key in result["rule"] and value > result["rule"][key]:
            result["ok"] = False
            result["violations"].append(dict(frame=at, metric=key, value=value, limit=result["rule"][key]))


def audit(config, trace):
    scene = bpy.context.scene
    if not isinstance(config, dict) or set(config) - {"checks", "substeps"}:
        raise ValueError("Expected checks and optional substeps")
    checks, substeps = config.get("checks"), config.get("substeps", 1)
    if not isinstance(checks, list) or not checks or type(substeps) is not int or not 1 <= substeps <= 16:
        raise ValueError("Expected nonempty checks and 1 to 16 substeps per frame")
    tracks = [prepare(spec, scene, substeps, trace) for spec in checks]
    if len({s["id"] for s in checks}) != len(checks):
        raise ValueError("Duplicate motion check id")
    fps = scene.render.fps / scene.render.fps_base
    original = scene.frame_current, scene.frame_subframe
    # Visit each requested time only once, even for overlapping checks.
    intervals = [zip(range(s["start"]*substeps, s["end"]*substeps+1), itertools.repeat(i))
                 for i, s in enumerate(checks)]
    try:
        for tick, active in itertools.groupby(heapq.merge(*intervals), key=lambda event: event[0]):
            frame, sub = divmod(tick, substeps)
            scene.frame_set(frame, subframe=sub/substeps)
            graph = bpy.context.evaluated_depsgraph_get()
            for _, index in active:
                measure(tracks[index], graph, tick, substeps, fps)
    finally:
        scene.frame_set(original[0], subframe=original[1])
    results = [t["result"] for t in tracks]
    return dict(ok=all(r["ok"] for r in results), source=Path(bpy.data.filepath).name,
                scene=scene.name, fps=fps, substeps=substeps, unit_scale=scene.unit_settings.scale_length,
                checks=results)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--strict", action="store_true", help="Exit with error on a measured violation")
    parser.add_argument("--trace", action="store_true", help="Include [frame,x,y,z] for each sampled anchor")
    args = parser.parse_args(sys.argv[sys.argv.index("--")+1:])
    if not bpy.app.background or not bpy.data.filepath:
        parser.error("Open a .blend file in background mode")
    config = json.loads(args.config.read_text(encoding="utf-8-sig"), object_pairs_hook=unique)
    report = audit(config, args.trace)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x", encoding="utf-8") as out:
        json.dump(report, out, ensure_ascii=False, indent=2, allow_nan=False)
    failed = [c["id"] for c in report["checks"] if not c["ok"]]
    print(f"Motion checks: {len(report['checks'])}, failed: {failed}, report: {args.out}")
    if args.strict and failed:
        raise RuntimeError(f"Motion limits exceeded: {failed}")


if __name__ == "__main__":
    main()
