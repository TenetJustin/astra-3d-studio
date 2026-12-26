#!/bin/sh
# Rebuild the 5 s shot and a four-frame lighting edit. Run with sh demo.sh NEW_DIRECTORY.
set -eu
if [ "$#" -ne 1 ]; then
    echo "Usage: sh demo.sh NEW_DIRECTORY" >&2
    exit 2
fi
here=$(CDPATH='' cd "$(dirname "$0")" && pwd)
scripts="$here/../../scripts"
out=$1
threads=${THREADS:-4}
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1
for tool in python3 "${RUSTC:-rustc}" "${CXX:-c++}" ffmpeg ffprobe; do
    command -v "$tool" >/dev/null || { echo "Missing $tool" >&2; exit 2; }
done
python3 -c 'import numpy, PIL'
mkdir -- "$out"
cd -- "$out"
python3 "$scripts/surf.py" build --out bin --native
python3 "$scripts/benchmark.py" run --case coast --route rust --stage build \
    --cache cache --input bin/waves --artifact cache/cache.json --out solve.json -- \
    python3 "$scripts/surf.py" solve --out cache --bin bin --grid 448 --frames 120 --fps 24 --threads "$threads"
python3 "$scripts/benchmark.py" run --case coast --route cpp --stage build \
    --cache cache --input bin/shade --input "$here/look.json" --artifact day/passes.json --out render.json -- \
    python3 "$scripts/surf.py" render --bin bin --cache cache --size 1024 576 --threads "$threads" \
    --diagnostics 1 41 80 120 --out day
python3 "$scripts/surf.py" verify --cache cache --render day
python3 "$scripts/foley.py" cache/events.json --out tide.wav
python3 "$scripts/movie.py" day surf.mp4 --audio tide.wav --count 120 --fps 24 --srgb
python3 "$scripts/benchmark.py" run --case coast-four --route cpp --stage edit \
    --cache cache --input bin/shade --input "$here/amber.json" --artifact amber/passes.json --out edit.json -- \
    python3 "$scripts/surf.py" render --bin bin --cache cache --size 1024 576 --threads "$threads" \
    --look "$here/amber.json" --frames 1 41 80 120 --diagnostics 1 41 80 120 --out amber
python3 "$scripts/surf.py" verify --cache cache --render day --compare amber
