#!/usr/bin/env bash
# Build the models from parameters.local.yaml, sweep every case on every numerical
# variant, then compare with the reference tables. Run it in the FEM environment:
#   OMPHYS_THESIS_DATA=/path/to/reference bash run_variants.sh [variant ...]
# Stage 2b (cell scale, compared by compare_micro.py; OMPHYS_REFERENCE_E4 for the export E4):
#   bash run_variants.sh micro_far_L1 micro_far_L2 micro_far_L3 micro_L1 micro_L2 micro_L3
# Stage 3 (electroporation, compared by compare_ep.py; OMPHYS_REFERENCE_E5 for the export E5):
#   bash run_variants.sh ep_L1_e1 ep_L1_e05 ep_L2_e1   # also ep_L1, ep_L1_dt5, ep_L2 (10 ns edges)
# Models go to runs/ and results to results/<variant> (both git-ignored).
set -euo pipefail
case_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$case_dir"
python build_models.py "$@"
variants=("$@")
if [ ${#variants[@]} -eq 0 ]; then
  variants=(p1_h100 p1_h50 p2_h100 p2_h50 p2_h50_dt005)  # stage 1; stage 2a: ht_* (slower)
fi
macro=()
micro=()
ep=()
for name in "${variants[@]}"; do
  start=$SECONDS
  case "$name" in
    micro_far_*) omphys run "runs/$name.yaml" -o "results/$name"; micro+=("$name") ;;
    micro_*) omphys sweep "runs/$name.yaml" -o "results/$name" --jobs 2; micro+=("$name") ;;
    ep_*) omphys sweep "runs/$name.yaml" -o "results/$name" --jobs 2; ep+=("$name") ;;
    *) omphys sweep "runs/$name.yaml" -o "results/$name" --jobs 2; macro+=("$name") ;;
  esac
  echo "    $name: wall time $((SECONDS - start)) s"
done
if [ ${#macro[@]} -gt 0 ]; then python compare.py "${macro[@]}"; fi
if [ ${#micro[@]} -gt 0 ]; then python compare_micro.py "${micro[@]}"; fi
if [ ${#ep[@]} -gt 0 ]; then python compare_ep.py "${ep[@]}"; fi
