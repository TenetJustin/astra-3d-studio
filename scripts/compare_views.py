"""Build a labelled before/after/difference PNG from two render_views directories."""
import argparse
import hashlib
import io
import json
from pathlib import Path

try:
    from PIL import Image, ImageChops, ImageDraw, ImageFont
except ImportError:
    raise SystemExit("compare_views.py requires Pillow. Install it in the Python environment used for comparison.")


def load_image(folder, key, entry, size):
    raw = (folder / key).read_bytes()
    if hashlib.sha256(raw).hexdigest() != entry["sha256"]:
        raise ValueError("PNG has changed since rendering: " + str(folder / key))
    with Image.open(io.BytesIO(raw), formats=["PNG"]) as im:
        if im.size != (size, size) or im.mode != "RGB":
            raise ValueError("Wrong image size or mode: " + key)
        return im.copy()


def draw_sheet(before, after, tile):
    first, second = [json.loads((folder / "manifest.json").read_text(encoding="utf8"))
                     for folder in (before, after)]
    if first["schema"] != "astra-views/1" or any(first[k] != second[k] for k in
                                                  ("schema", "camera", "settings", "blender")):
        raise ValueError("Incompatible manifests. Use --match with the same Blender version.")
    cfg = first["settings"]
    views, modes, size = cfg["views"], cfg["modes"], cfg["size"]
    if (not views or not modes or len(views) > 5 or len(modes) > 3 or not 16 <= size <= 8192
            or not set(views) <= {"front", "side", "back", "3quarter", "top"}
            or not set(modes) <= {"material", "clay", "wire"}):
        raise ValueError("Invalid manifest settings")
    tile = min(tile, max(96, size))
    pad, gap, left, top = 16, 4, 104, 42
    block = 3 * (tile + gap) + pad
    sheet = Image.new("RGB", (left + (tile + gap) * len(views) + pad, top + block * len(modes)), "#111721")
    draw = ImageDraw.Draw(sheet)
    try:
        font = ImageFont.load_default(size=14)
    except TypeError:
        font = ImageFont.load_default()

    for i, view in enumerate(views):
        x = left + i * (tile + gap)
        draw.text((x, 14), view.upper(), font=font, fill="#D3DEED")
    for j, mode in enumerate(modes):
        y = top + j * block
        draw.text((pad, y), mode.upper(), font=font, fill="#69DCC9")
        for k, title in enumerate(("Before", "After", "Diff x4")):
            draw.text((pad, y + k * (tile + gap) + tile // 2 - 8), title, font=font, fill="#D3DEED")
        for i, view in enumerate(views):
            key = f"{mode}-{view}.png"
            a, b = first["files"][key], second["files"][key]
            if a["matrix"] != b["matrix"]:
                raise ValueError("Unmatched cameras: " + key)
            im_a = load_image(before, key, a, size)
            im_b = load_image(after, key, b, size)
            diff = ImageChops.difference(im_a, im_b).point(lambda v: v * 4)
            for k, image in enumerate((im_a, im_b, diff)):
                sheet.paste(image.resize((tile, tile), Image.Resampling.LANCZOS),
                            (left + i * (tile + gap), y + k * (tile + gap)))
    return sheet


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("before", type=Path)
    p.add_argument("after", type=Path)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--tile", type=int, default=288)
    args = p.parse_args()
    if args.out.suffix.lower() != ".png" or not 96 <= args.tile <= 1024:
        p.error("Expected PNG output and a tile size of 96..1024")
    try:
        result = draw_sheet(args.before, args.after, args.tile)
        with args.out.open("xb") as output:
            result.save(output, format="PNG")
    except (OSError, KeyError, TypeError, ValueError) as error:
        p.error(str(error))
