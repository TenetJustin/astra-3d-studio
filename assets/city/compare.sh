#!/bin/sh
# Compare exactly the same shot with two tile sizes, no installers or network.
set -eu
if [ "$#" -ne 3 ]; then
  echo "Usage: sh compare.sh SITE_JSON ROUTE_JSON NEW_DIR" >&2
  exit 2
fi
here=$(CDPATH='' cd "$(dirname "$0")" && pwd)
scripts="$here/../../scripts"
site=$1
route=$2
out=$3
mkdir -- "$out"
python3 "$scripts/preflight.py" --disk-at "$out" > "$out/device.json"
for side in 64 128; do
  pack="$out/tiles-$side"
  python3 "$scripts/benchmark.py" run --case city-route --stage build --route "tiles-$side" \
    --input "$site" --spec "$route" --cache "$pack" --artifact "$pack/plan.json" \
    --out "$out/cost-$side.json" -- python3 "$scripts/city.py" build "$site" \
    --route "$route" --tile "$side" --out "$pack" --strict
  python3 "$scripts/city.py" verify "$pack" --strict
done
python3 "$scripts/benchmark.py" compare "$out/cost-64.json" "$out/cost-128.json" --out "$out/compare.json"
echo "Review device.json, compare.json and both plan.json files. Check both views at full size."
