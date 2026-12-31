#!/usr/bin/env bash
# Run the two flows on their meshes, for the comparison with NGSolve and the published
# values. Run it in the FEM environment from any folder (all variants, or those named):
#   bash benchmarks/validation/flow_3d_open_reference/run_variants.sh [VARIANT ...]
# Models go to runs/, results to results/<variant> (git-ignored). Then, anywhere:
#   uv run --only-group reference-ngsolve python .../reference_open/compare.py --from-runs
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
python flows.py --runs
if [ $# -eq 0 ]; then
  for model in runs/*.yaml; do set -- "$@" "$(basename "$model" .yaml)"; done
fi
for name in "$@"; do
  omphys run "runs/$name.yaml" -o "results/$name"
done
