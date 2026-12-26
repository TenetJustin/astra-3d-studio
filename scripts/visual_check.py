"""Measure corresponding still crops or flag temporal outliers. Never grade or change footage."""
import argparse
import hashlib
import io
import json
import math
from pathlib import Path

try:
    import numpy as np
    from PIL import Image, ImageOps
except ImportError:
    raise SystemExit("visual_check.py requires Pillow and NumPy")

WEIGHTS = np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)
FLOW = dict(max_motion_px=12, max_roundtrip_error_px=1, window=9,
            min_std=3, min_correlation=0.6, min_coverage=0.35)


def read_crop(path, roi):
    raw = path.read_bytes()
    with Image.open(io.BytesIO(raw), formats=["JPEG", "PNG"]) as im:
        if (im.format == "PNG" and raw[24] != 8) or im.mode not in ("RGB", "RGBA", "L"):
            raise ValueError(f"Use 8-bit SDR RGB or grayscale: {path}")
        if getattr(im, "is_animated", False) or im.info.get("transparency") is not None:
            raise ValueError(f"Use opaque still images: {path}")
        im = ImageOps.exif_transpose(im)
        x, y, w, h = roi
        if min(x, y) < 0 or min(w, h) <= 0 or x + w > im.width or y + h > im.height:
            raise ValueError(f"ROI outside oriented image: {path}")
        crop = im.crop((x, y, x + w, y + h))
        if crop.mode == "RGBA" and crop.getextrema()[3][0] != 255:
            raise ValueError(f"Composite transparency onto a common background first: {path}")
        profile = im.info.get("icc_profile")
        if profile:
            from PIL import ImageCms
            try:
                crop = ImageCms.profileToProfile(crop, io.BytesIO(profile), ImageCms.createProfile("sRGB"),
                                                outputMode="RGB")
            except ImageCms.PyCMSError as error:
                raise ValueError(f"Convert unsupported profile to sRGB first: {path}") from error
        elif abs(im.info.get("gamma", 0.45455) - 0.45455) > 0.01:
            raise ValueError(f"Convert non-sRGB PNG before measuring: {path}")
        info = dict(file=path.name, size=list(im.size), sha256=hashlib.sha256(raw).hexdigest(),
                    color="ICC to sRGB" if profile else "assumed sRGB")
        return np.asarray(crop.convert("RGB")), info


def luminance(pixels):
    x = pixels.astype(np.float32) / 255
    return np.where(x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4) @ WEIGHTS


def still(args):
    ref, ref_info = read_crop(args.photo, args.reference_roi or args.roi)
    test, test_info = read_crop(args.render, args.roi)
    if ref.shape != test.shape or (not args.reference_roi and ref_info["size"] != test_info["size"]):
        raise ValueError("Use matching sizes or explicitly supply an equal-size --reference-roi")
    a, b = luminance(ref), luminance(test)
    shadows = (a >= 0.005) & (a < 0.18) & (b >= 0.005) & (b < 0.18)
    count = int(shadows.sum())

    def stats(rgb, light):
        result = dict(zip(("Y_p05", "Y_p50", "Y_p95"), np.percentile(light, [5, 50, 95]).tolist()))
        if count >= 32:
            r, g, blue = rgb[shadows].astype(np.float32).T
            result.update(shadow_R_minus_G=float(np.median(r - g)), shadow_B_minus_G=float(np.median(blue - g)))
        return result

    left, right = stats(ref, a), stats(test, b)
    result = dict(status="measured" if count >= 32 else "partial",
                  reference=dict(ref_info, metrics=left), render=dict(test_info, metrics=right),
                  render_minus_reference={k: right[k] - left[k] for k in left}, common_shadow_pixels=count,
                  shadows="measured" if count >= 32 else "insufficient",
                  units="Y: linear sRGB 0..1. Shadow differences: median sRGB code values in common 0.005 <= Y < 0.18.")
    return result, Image.fromarray(np.concatenate((ref, test), axis=1))


def aligned(cv, grid, center, neighbor, forward, backward):
    """Resample the neighbor in center coordinates. Reject unreliable correspondence."""
    xy = grid + forward
    sample = cv.remap(neighbor, xy, None, cv.INTER_LINEAR)
    inverse = cv.remap(backward, xy, None, cv.INTER_LINEAR)
    h, w = center.shape
    radius = FLOW["window"] // 2
    valid = ((xy[:, :, 0] >= radius) & (xy[:, :, 0] <= w - 1 - radius)
             & (xy[:, :, 1] >= radius) & (xy[:, :, 1] <= h - 1 - radius))
    valid[:radius] = valid[-radius:] = False
    valid[:, :radius] = valid[:, -radius:] = False
    valid &= (forward ** 2).sum(axis=2) <= FLOW["max_motion_px"] ** 2
    valid &= ((forward + inverse) ** 2).sum(axis=2) <= FLOW["max_roundtrip_error_px"] ** 2

    # Require local structure, without rejecting a uniform brightness jump.
    def mean(x):
        return cv.blur(x, (FLOW["window"], FLOW["window"]))

    a, b = mean(center), mean(sample)
    var_a, var_b = mean(center * center) - a * a, mean(sample * sample) - b * b
    covariance = mean(center * sample) - a * b
    valid &= (var_a >= FLOW["min_std"] ** 2) & (var_b >= FLOW["min_std"] ** 2)
    valid &= covariance >= FLOW["min_correlation"] * np.sqrt(np.maximum(0, var_a * var_b))
    return sample, cv.erode(valid.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)


def clip(cv, folder, start, cfg, info):
    digest = hashlib.sha256()

    def flow(a, b):
        return cv.calcOpticalFlowFarneback(a, b, None, 0.5, 3, 19, 3, 5, 1.2, 0)

    left = None
    for index in range(start, start + cfg.count):
        rgb, meta = read_crop(folder / f"frame-{index:06d}.png", cfg.roi)
        if index == start:
            info.update(folder=folder.name, start=start, size=meta["size"], color=meta["color"])
            grid = np.indices(rgb.shape[:2], dtype=np.float32)[::-1].transpose(1, 2, 0).copy()
        elif info["size"] != meta["size"] or info["color"] != meta["color"]:
            raise ValueError(f"Frame dimensions or color handling changed at {index}")
        digest.update(bytes.fromhex(meta["sha256"]))
        info["sequence_sha256"] = digest.hexdigest()
        new = rgb.astype(np.float32) @ WEIGHTS
        if index != start:
            fwd, back = flow(current, new), flow(new, current)
            if left is not None:
                right, ok_right = aligned(cv, grid, current, new, fwd, back)
                residual = np.abs(current - (left + right) * 0.5)
                yield residual, ok_left & ok_right, dict(prev=int(ok_left.sum()), next=int(ok_right.sum()))
            left, ok_left = aligned(cv, grid, new, current, back, fwd)
        current = new


def flicker(args):
    try:
        import cv2 as cv
    except ImportError:
        raise SystemExit("flicker requires OpenCV (opencv-python-headless)")
    if (min(args.roi[2:]) < 32 or args.count < 3 or args.start < 0
            or not math.isfinite(args.fps) or args.fps <= 0):
        raise ValueError("Use ROI >= 32x32, count >= 3, start >= 0 and positive fps")
    rows = []
    report = dict(frames=rows, fps=args.fps, count=args.count, filter=FLOW, opencv=cv.__version__, render={},
                  units="abs(Y' center - mean(aligned Y' neighbors)), sRGB code values 0..255")
    stream = clip(cv, args.folder, args.start, args, report["render"])
    if args.reference:
        ref_start = args.start if args.reference_start is None else args.reference_start
        if not args.conditions or ref_start < 0:
            raise ValueError("Supply matching conditions and a nonnegative reference start")
        report["reference"] = {}
        reference = clip(cv, args.reference, ref_start, args, report["reference"])
    elif args.reference_start is not None:
        raise ValueError("--reference-start requires --reference")
    for offset, (error, valid, counts) in enumerate(stream, start=1):
        row = dict(frame=args.start + offset, seconds=offset / args.fps, valid_neighbors=counts)
        if args.reference:
            ref_err, ref_valid, ref_counts = next(reference)
            if report["render"]["size"] != report["reference"]["size"]:
                raise ValueError("Compare clips with matching dimensions")
            row.update(reference_frame=ref_start + offset, reference_valid_neighbors=ref_counts)
            valid &= ref_valid
        row.update(valid_pixels=int(valid.sum()), valid_fraction=float(valid.mean()))
        if row["valid_fraction"] < FLOW["min_coverage"]:
            row["status"] = "insufficient"
        else:
            row["status"] = "measured"
            row["median"], row["p95"] = np.percentile(error[valid], [50, 95]).tolist()
            if args.reference:
                row["reference_p95"] = float(np.percentile(ref_err[valid], 95))
                row["p95_delta"] = row["p95"] - row["reference_p95"]
        rows.append(row)
    usable = [r for r in rows if r["status"] == "measured"]
    report["status"] = "measured" if len(usable) == len(rows) else "partial" if usable else "insufficient"
    report["unmeasured_frames"] = [r["frame"] for r in rows if r["status"] == "insufficient"]
    report["hot_frames"] = sorted((r for r in usable if r["p95"] >= 1),
                                  key=lambda r: -r["p95"])[:5]
    if args.reference:
        report["largest_increases"] = sorted((r for r in usable if r["p95_delta"] > 0),
                                             key=lambda r: -r["p95_delta"])[:5]
    return report, None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="mode", required=True)
    image, motion = subs.add_parser("still"), subs.add_parser("flicker")
    rectangle = ("X", "Y", "W", "H")
    for cmd in (image, motion):
        cmd.add_argument("--roi", type=int, nargs=4, required=True, metavar=rectangle)
        cmd.add_argument("--out", type=Path, required=True, help="New output directory")
        cmd.add_argument("--conditions", type=str.strip, help="Comparable conditions, source and caveats")
    image.add_argument("photo", type=Path)
    image.add_argument("render", type=Path)
    image.add_argument("--reference-roi", type=int, nargs=4, metavar=rectangle)
    motion.add_argument("folder", type=Path)
    motion.add_argument("--reference", type=Path)
    motion.add_argument("--reference-start", type=int)
    motion.add_argument("--start", type=int, default=1)
    motion.add_argument("--count", type=int, required=True)
    motion.add_argument("--fps", type=float, required=True)
    args = parser.parse_args()
    try:
        if args.out.exists() or args.out.is_symlink():
            raise ValueError("Use a fresh output directory")
        report, pair = still(args) if args.mode == "still" else flicker(args)
        report.update(mode=args.mode, roi=args.roi, conditions=args.conditions or None, visual="unreviewed")
        if pair is not None:
            report["reference_roi"] = args.reference_roi or args.roi
        args.out.mkdir(parents=True)
        if pair is not None:
            pair.save(args.out / "pair.png")
        with (args.out / "report.json").open("x", encoding="utf8") as output:
            json.dump(report, output, ensure_ascii=False, indent=2, allow_nan=False)
        print(f"{report['status']}: {args.out / 'report.json'}")
        return 0 if report["status"] == "measured" else 3
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
