"""Create two counterbalanced, metadata-free PNG review packs and a private key."""
import argparse
import csv
import hashlib
import io
import json
from pathlib import Path
import secrets
import tempfile

try:
    from PIL import Image
except ImportError:
    raise SystemExit("blind_pair.py requires Pillow")


def clean(path):
    raw = path.read_bytes()
    with Image.open(io.BytesIO(raw), formats=["PNG"]) as im:
        if raw[24] != 8 or im.mode not in ("RGB", "RGBA") or im.is_animated:
            raise ValueError(f"Expected a single 8-bit RGB PNG: {path}")
        im.verify()
    # Pillow versions differ in which color and animation chunks they expose.
    start = 8
    while start + 12 <= len(raw):
        chunk = raw[start+4:start+8]
        if chunk in (b"iCCP", b"cICP", b"acTL"):
            raise ValueError(f"Use still 8-bit sRGB PNG without ICC or cICP: {path}")
        start += int.from_bytes(raw[start:start+4], "big") + 12
        if chunk == b"IEND":
            break
    # A caller supplying an untagged image declares its RGB values to be sRGB.
    with Image.open(io.BytesIO(raw), formats=["PNG"]) as im:
        im.load()
        chroma = (0.3127, 0.329, 0.64, 0.33, 0.30, 0.60, 0.15, 0.06)
        if (abs(im.info.get("gamma", 0.45455)-0.45455) > 0.0001
                or any(abs(a-b) > 0.0001 for a, b in zip(im.info.get("chromaticity", chroma), chroma))):
            raise ValueError(f"Convert to 8-bit sRGB PNG without ICC or cICP first: {path}")
        if im.getexif().get(274, 1) != 1:
            raise ValueError(f"Apply orientation before comparison: {path}")
        if "transparency" in im.info or (im.mode == "RGBA" and im.getextrema()[3][0] != 255):
            raise ValueError(f"Composite transparency onto a common background first: {path}")
        # New pixel storage avoids copying EXIF, text, profiles or source timestamps.
        rgb = Image.frombytes("RGB", im.size, im.convert("RGB").tobytes())
        buf = io.BytesIO()
        rgb.save(buf, format="PNG")
        data = buf.getvalue()
        record = dict(source_sha256=hashlib.sha256(raw).hexdigest(),
                      clean_sha256=hashlib.sha256(data).hexdigest(),
                      color="tagged sRGB" if "srgb" in im.info else "assumed sRGB")
        return im.size, data, record


def build(a, b, frames, out):
    if out.exists() or out.is_symlink():
        raise ValueError("Use a new output directory")
    if not a.is_dir() or not b.is_dir() or a.samefile(b):
        raise ValueError("Use two distinct source directories")
    if not frames or len(set(frames)) != len(frames) or min(frames) < 0:
        raise ValueError("Use distinct nonnegative frame numbers")
    out.parent.mkdir(parents=True, exist_ok=True)
    # Keep a take on the same side across frames. Write in display order.
    order = ["A", "B"] if secrets.randbelow(2) else ["B", "A"]
    mapping = {name: dict(zip(("left", "right"), labels))
               for name, labels in (("review", order), ("reverse", order[::-1]))}
    sources = {"A": a.resolve(), "B": b.resolve()}
    key = dict(mapping=mapping, sources={k: str(v) for k, v in sources.items()}, frames={})
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        folder = Path(tmp) / "package"
        for pack, sides in mapping.items():
            for side in sides:
                (folder / pack / side).mkdir(parents=True)
            with (folder / pack / "verdict.csv").open("w", encoding="utf-8-sig", newline="") as file:
                csv.writer(file).writerows([["帧号", "选择（左/右/平手/都不合格）", "具体位置和依据", "信心（高/中/低）"]]
                                           + [[f, "", "", ""] for f in frames])
        for frame in frames:
            name = f"frame-{frame:06d}.png"
            images, records = {}, {}
            for label, source in sources.items():
                size, images[label], records[label] = clean(source / name)
                if key.setdefault("size", size) != size:
                    raise ValueError(f"All frames must match the original dimensions: {name}")
            key["frames"][name] = records
            for pack, sides in mapping.items():
                for side, label in sides.items():
                    (folder / pack / side / name).write_bytes(images[label])
        (folder / "director.json").write_text(json.dumps(key, indent=2, ensure_ascii=False), encoding="utf-8")
        folder.rename(out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("a", type=Path)
    parser.add_argument("b", type=Path)
    parser.add_argument("--frames", nargs="+", required=True, type=int)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        build(args.a, args.b, args.frames, args.out)
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
        parser.error(str(exc))
    print("Give each reviewer only one subfolder. Keep director.json private.")
