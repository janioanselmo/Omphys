#!/usr/bin/env bash
# Run the thermal stress cases on their meshes, for the comparison with NGSolve and the exact
# solutions. Run it in the FEM environment from any folder (all variants, or those named):
#   bash benchmarks/validation/thermal_stress_reference/run_variants.sh [VARIANT ...]
# Models go to runs/, results to results/<variant> (git-ignored). Then, anywhere:
#   uv run --only-group reference-ngsolve python .../reference_open/compare.py --from-runs
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
python two_steels.py --runs
if [ $# -eq 0 ]; then
  set -- strip_h{2,1,0.5} cylinder_h{2,1,0.5} joint_h{2,1,0.5} joint_h0.5_continuous \
    pad_h{5,2.5,1.5} pad_h2.5_edge0.25
fi
for name in "$@"; do
  omphys run "runs/$name.yaml" -o "results/$name"
done
