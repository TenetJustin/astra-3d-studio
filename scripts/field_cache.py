"""Content-addressed simulation frames and a shared raster contract. No Blender required."""
from pathlib import Path
import hashlib
import json

import numpy as np


def check(value, message):
    if not value:
        raise ValueError(message)


def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda: f.read(1024*1024), b''):
            h.update(block)
    return h.hexdigest()


def key(data):
    encoded = json.dumps(data, allow_nan=False, sort_keys=True, separators=(',', ':')).encode()
    return hashlib.sha256(encoded).hexdigest()


def read(path):
    return Path(path).read_text(encoding='utf-8-sig')


def write(path, data):
    with Path(path).open('x', encoding='utf8') as f:
        json.dump(data, f, indent=2, allow_nan=False, ensure_ascii=False)


def validate_spec(spec):
    check(spec.get("schema") == "astra-grid/1" and spec.get("dtype") == "<f4", "Unknown grid schema")
    for name in ("width", "height", "fps", "frames"):
        check(type(spec[name]) is int and spec[name] > 0, f"Invalid {name}")
    fields = spec["fields"]
    check(isinstance(fields, list) and fields and all(isinstance(f, str) and f for f in fields)
          and len(fields) == len(set(fields)), "Invalid channel layout")


def grid_file(root, i):
    return root / f"frame-{i:06d}.f32"


def open_array(path, spec):
    shape = (spec['height'], spec['width'], len(spec['fields']))
    check(path.stat().st_size == shape[0]*shape[1]*shape[2]*4, "Incorrect state size")
    data = np.memmap(path, mode='r', dtype='<f4', shape=shape)
    check(np.isfinite(data).all(), f"Non-finite data in {path.name}")
    return data


def seal(root, spec, inspect=None):
    """Index an immutable sequence. The optional consumer sees only one frame at a time."""
    validate_spec(spec)
    records = []
    for n in range(1, spec['frames']+1):
        path = grid_file(root, n)
        data = open_array(path, spec)
        if inspect:
            inspect(n, data)
        records.append(sha(path))
    payload = dict(spec=spec, checksums=records)
    write(root/'cache.json', dict(**payload, id=key(payload)))


class Cache:
    def __init__(self, root):
        self.root = Path(root)
        doc = json.loads(read(self.root/'cache.json'))
        self.id = doc.pop("id")
        check(key(doc) == self.id, "Stale cache index")
        self.spec, self.checksums = doc['spec'], doc['checksums']
        validate_spec(self.spec)
        check(len(self.checksums) == self.spec['frames'], "Missing cache entries")

    def frame(self, n):
        check(type(n) is int and 1 <= n <= self.spec['frames'], "Frame outside cache")
        path = grid_file(self.root, n)
        check(sha(path) == self.checksums[n-1], f"Physics frame {n} changed")
        return path

    def data(self, n):
        return open_array(self.frame(n), self.spec)


# One immutable, 10-float sample per pixel. Depth = metres, normals in world space,
# backward lookup uses (x,y) - Motion, where Motion is in pixels per frame.
LAYOUT = {"Beauty": (0, 3), "Clay": (3, 4), "Depth": (4, 5), "Normal": (5, 8), "Motion": (8, 10)}


def signature(raster, context):
    check(raster.ndim == 3 and raster.shape[2] == 10 and raster.dtype == np.dtype('<f4'),
          "Expected H x W x 10 little-endian float32 raster")
    check(np.isfinite(raster).all() and np.min(raster[..., 4]) > 0, "Invalid pixels or depth")
    check(np.min(raster[..., :4]) >= 0 and np.max(raster[..., :4]) <= 1, "Bad display channels")
    check(np.allclose(np.sum(raster[..., 5:8]**2, axis=2), 1, atol=1e-4), "Non-unit normal")
    if context["frame"] == 1:
        check(not raster[..., 8:].any(), "First frame motion must be zero")
    # Hash the actual geometric samples, independent of illumination and presentation.
    h = hashlib.sha256(key(context).encode())
    for y in range(0, len(raster), 32):
        h.update(raster[y:y+32, :, 4:].tobytes())
    return h.hexdigest()


def display(a, name):
    from PIL import Image
    lo, hi = LAYOUT[name]
    c = a[..., lo:hi]
    if name == "Normal":
        c = .5 + c*.5
    elif name == "Depth":
        c = (47-c)/14
    elif name == "Motion":
        c = np.concatenate((.5+c/48, np.zeros_like(c[..., :1])+.5), axis=2)
    if c.shape[-1] == 1:
        c = c[..., 0]
    return Image.fromarray(np.rint(np.clip(c, 0, 1)*255).astype('uint8'))


def pass_path(root, n, name):
    return (root if name == "Beauty" else root/name) / f"frame-{n:06d}.png"


def publish(root, raster, context, diagnostics):
    """Derive each requested pass from one visibility solution, never a second scene evaluation."""
    n = context["frame"]
    record = {"context": context, "geometry": signature(raster, context), "files": {}}
    for name in (LAYOUT if diagnostics else ["Beauty"]):
        path = pass_path(root, n, name)
        path.parent.mkdir(exist_ok=True)
        with path.open("xb") as f:
            display(raster, name).save(f, format="PNG", compress_level=2)
        record["files"][name] = sha(path)
    if diagnostics:
        path = root / f"raw-{n:06d}.npy"
        with path.open('xb') as f:
            np.save(f, raster, allow_pickle=False)
        record['raw'] = sha(path)
    return record


def verify(root, record, context, diagnostics):
    from PIL import Image
    n = context["frame"]
    check(record["context"] == context, f"Wrong frame, cache or camera at {n}")
    names = set(LAYOUT) if diagnostics else {"Beauty"}
    check(set(record["files"]) == names, f"Unexpected passes at {n}")
    if diagnostics:
        path = root / f"raw-{n:06d}.npy"
        check(sha(path) == record["raw"], f"Raster changed at {n}")
        raster = np.load(path, mmap_mode="r", allow_pickle=False)
        check(list(raster.shape[:2]) == [context["height"], context["width"]]
              and signature(raster, context) == record["geometry"], f"Geometry changed at {n}")
    for name in names:
        path = pass_path(root, n, name)
        check(sha(path) == record["files"][name], f"Changed {name} file at {n}")
        with Image.open(path) as im:
            im.load()
            check(list(im.size) == [context["width"], context["height"]], "Pass dimensions changed")
            if diagnostics:
                check(np.array_equal(np.asarray(im), np.asarray(display(raster, name))),
                      f"Wrong {name} samples at {n}")
