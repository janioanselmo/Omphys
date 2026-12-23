#!/usr/bin/env bash
# Mesh and run the capacitor on three meshes (P2), for the comparison with NGSolve.
# Run it in the FEM environment from any folder (about a minute):
#   bash benchmarks/validation/capacitor_fringing_reference/run_variants.sh
# Models and meshes go to runs/, results to results/<variant> (git-ignored). Then, anywhere:
#   uv run --only-group reference-ngsolve python .../reference_open/compare.py --from-runs
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
mkdir -p runs
# name, size at the singular corners (mm), largest size (mm)
for variant in "near0.04 0.04 2" "near0.01 0.01 1" "near0.0025 0.0025 0.5"; do
  read -r name near far <<< "$variant"
  python make_mesh.py "runs/$name.msh" --near "$near" --far "$far"
  sed -e "s|^name: .*|name: $name|" -e "s|mesh: capacitor.msh|mesh: $name.msh|" \
    model.yaml > "runs/$name.yaml"
  omphys run "runs/$name.yaml" -o "results/$name"
done
