#!/usr/bin/env bash
# Solve the iris over the band on five meshes, for the comparison with NGSolve and mode matching.
# Run it in the FEM environment from any folder; name variants to solve only those:
#   bash benchmarks/validation/waveguide_iris_reference/run_variants.sh [near0.8 ...]
# Models go to runs/, results to results/<variant> (git-ignored). Then, anywhere:
#   uv run --only-group reference-ngsolve python .../reference_open/compare.py --from-runs
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
mkdir -p runs
given=$#
[ $# -gt 0 ] || set -- near1.6 near0.8 near0.4 near0.4_far3 near0.2_far3
for name in "$@"; do
  case "$name" in  # largest size (mm): halved with `near`, or the same
    near1.6) far=6 ;;
    near0.8) far=3 ;;
    near0.4) far=1.5 ;;
    near0.4_far3 | near0.2_far3) far=3 ;;
    *) echo "unknown variant $name" >&2; exit 2 ;;
  esac
  near=${name#near}
  sed -e "s|^name: .*|name: $name|" -e "s|^  near: [^ ]* mm|  near: ${near%_far3} mm|" \
    -e "s|^  far: [^ ]* mm|  far: $far mm|" model.yaml > "runs/$name.yaml"
  omphys sweep "runs/$name.yaml" -o "results/$name"
done
[ "$given" -eq 0 ] || exit 0
# At 12 GHz alone, with the edges finer still and with the rest finer: which cells set the error
omphys run model.yaml --set "near=0.1 mm" --set "frequency=12 GHz" -o results/near0.1_far3_12GHz
omphys run model.yaml --set "near=0.2 mm" --set "far=1.5 mm" --set "frequency=12 GHz" \
  -o results/near0.2_far1.5_12GHz
