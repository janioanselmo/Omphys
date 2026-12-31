#!/usr/bin/env bash
# Run the cases on their meshes and time steps, for the comparison with NGSolve and the exact
# solutions. Run it in the FEM environment from any folder (all variants, or those named):
#   bash benchmarks/validation/solid_open_reference/run_variants.sh [VARIANT ...]
# Models go to runs/, results to results/<variant> (git-ignored). Then, anywhere:
#   uv run --only-group reference-ngsolve python .../reference_open/compare.py --from-runs
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
python solids.py --runs
if [ $# -eq 0 ]; then
  for model in runs/*.yaml; do set -- "$@" "$(basename "$model" .yaml)"; done
fi
for name in "$@"; do
  omphys run "runs/$name.yaml" -o "results/$name"
done
