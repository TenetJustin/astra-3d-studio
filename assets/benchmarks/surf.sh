#!/bin/sh
# Input is the INTENDED, TRUSTED LOCAL output of assets/surf/demo.sh.
# Reuse its solver, optical setup, events, WAV and completed frames.
set -eu
if [ "$#" -ne 2 ]; then
    echo "Usage: sh surf.sh EXISTING_DEMO NEW_DIRECTORY" >&2
    exit 2
fi
here=$(CDPATH='' cd "$(dirname "$0")" && pwd)
scripts="$here/../../scripts"
old=$1
out=$2
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1
for tool in python3 "${CXX:-c++}" ffmpeg ffprobe; do
    command -v "$tool" >/dev/null || { echo "Missing $tool" >&2; exit 2; }
done
python3 -c 'import numpy, PIL, cv2'
mkdir -- "$out"
python3 "$scripts/benchmark.py" run --case coast --route cpp --stage build \
    --cache "$old/cache" --input "$here/surf_finish.cpp" --input "$scripts/surf_finish.py" \
    --artifact "$out/new/passes.json" --out "$out/relight.json" -- \
    python3 "$scripts/surf_finish.py" --cache "$old/cache" --bin "$old/bin" \
    --baseline "$old/day" --out "$out/new" --native --threads "${THREADS:-2}"
python3 "$scripts/benchmark.py" run --case coast --route cpp --stage edit \
    --cache "$old/cache" --input "$here/surf_temporal.cpp" --input "$scripts/surf_finish_temporal.py" \
    --artifact "$out/stabilized/passes.json" --out "$out/temporal.json" -- \
    python3 "$scripts/surf_finish_temporal.py" --cache "$old/cache" \
    --source "$out/new" --out "$out/stabilized"
python3 "$scripts/movie.py" "$out/stabilized" "$out/after.mp4" --count 120 --fps 24 --audio "$old/tide.wav" --srgb
measure() {
    python3 "$scripts/visual_check.py" flicker "$1" --reference "$old/day" --count 120 --fps 24 \
        --roi 134 211 54 44 --conditions 'Same camera, timing and drift. Rock patch partly occluded by foam.' \
        --out "$2" || test $? = 3
}
measure "$out/new" "$out/check"
measure "$out/stabilized" "$out/stable-check"
cp "$old/surf.mp4" "$out/before.mp4"
cp "$old/day/frame-000080.png" "$out/before.png"
cp "$out/stabilized/frame-000080.png" "$out/after.png"
cp "$old/day/frame-000109.png" "$out/holdout-before.png"
cp "$out/stabilized/frame-000109.png" "$out/holdout.png"
python3 "$scripts/surf_finish_compare.py" "$old" "$out"
