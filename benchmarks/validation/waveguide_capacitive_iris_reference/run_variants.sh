#!/usr/bin/env bash
# Solve the iris at three frequencies, with air and with the lossy filling, on four meshes.
# Run it in the FEM environment from any folder; name variants to solve only those:
#   bash benchmarks/validation/waveguide_capacitive_iris_reference/run_variants.sh [near0.8 ...]
# Models go to runs/, results to results/<case>_<variant> (git-ignored). Then, anywhere:
#   uv run --only-group reference-ngsolve python .../reference_open/compare.py --from-runs VERSION
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
mkdir -p runs
[ $# -gt 0 ] || set -- near0.8 near0.4 near0.2 near0.2_far1.5
for variant in "$@"; do  # size at the end of the wall (mm), and the largest where it is not 3
  size=${variant#near}
  far=3
  [ "$size" = "${size%_far*}" ] || far=${size#*_far}
  for case in "air 1 0" "lossy 4 1"; do
    read -r filling real loss <<< "$case"
    name=${filling}_$variant
    sed -e "s|^name: .*|name: ${name//./_}|" -e "s|^  near: [^ ]* mm|  near: ${size%_far*} mm|" \
      -e "s|^  far: [^ ]* mm|  far: $far mm|" -e "s|^  eps_real: .*|  eps_real: $real|" \
      -e "s|^  eps_loss: .*|  eps_loss: $loss|" model.yaml > "runs/$name.yaml"
    omphys sweep "runs/$name.yaml" -o "results/$name"
  done
done
