"""Check shot decisions and evidence integrity. Cannot judge visual quality."""
import argparse, csv, hashlib
from pathlib import Path

ap = argparse.ArgumentParser(description=__doc__)
ap.add_argument("csv", type=Path)
ap.add_argument("shots", nargs="+", help="IDs from the approved shot list")
args = ap.parse_args()
pending = set(args.shots)
if any(not key.strip() or key.strip() != key for key in pending):
    ap.error("Empty or padded shot ID")
if len(pending) != len(args.shots):
    ap.error("Duplicate shot in plan")
errors, hashes = [], {}
with args.csv.open(encoding="utf-8-sig", newline="") as f:
    rows = csv.DictReader(f)
    if rows.fieldnames != "id,technical,visual,reference,note,file,sha256".split(","):
        ap.error("Expected id,technical,visual,reference,note,file,sha256")
    for r in rows:
        if None in r or not all((v or "").strip() for v in r.values()):
            ap.error(f"Incomplete row at line {rows.line_num}")
        shot = r["id"]
        if shot not in pending:
            ap.error(f"Duplicate or unexpected shot {shot}")
        pending.remove(shot)
        for key in ("technical", "visual"):
            if r[key] != "通过":
                errors.append(f"{shot} {key} {r[key]}")
        if Path(r["file"]).is_absolute():
            ap.error("Use a relative evidence path")
        path = args.csv.parent / r["file"]
        if not path.is_file() or not path.stat().st_size:
            errors.append(f"{shot} missing evidence {path}")
            continue
        if path not in hashes:
            h = hashlib.sha256()
            with path.open("rb") as src:
                for chunk in iter(lambda: src.read(1024 * 1024), b""):
                    h.update(chunk)
            hashes[path] = h.hexdigest()
        if hashes[path] != r["sha256"]:
            errors.append(f"{shot} evidence changed {path}")
errors.extend(f"{s} missing shot" for s in sorted(pending))
if errors:
    raise SystemExit("\n".join(errors))
print(f"{len(args.shots)} decisions and evidence hashes verified. Visual judgments supplied by reviewer.")
