#!/usr/bin/env bash
# Build the models from parameters.local.yaml, sweep every case on every numerical
# variant, then compare with the reference tables. Run it in the FEM environment:
#   OMPHYS_THESIS_DATA=/path/to/reference bash run_variants.sh [variant ...]
# Models go to runs/ and results to results/<variant> (both git-ignored).
set -euo pipefail
case_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$case_dir"
python build_models.py "$@"
variants=("$@")
if [ ${#variants[@]} -eq 0 ]; then
  variants=(p1_h100 p1_h50 p2_h100 p2_h50 p2_h50_dt005)  # stage 1; stage 2a: ht_* (slower)
fi
for name in "${variants[@]}"; do
  start=$SECONDS
  omphys sweep "runs/$name.yaml" -o "results/$name" --jobs 2
  echo "    $name: wall time $((SECONDS - start)) s"
done
python compare.py "${variants[@]}"
