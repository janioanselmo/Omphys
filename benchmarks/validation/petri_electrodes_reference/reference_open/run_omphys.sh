#!/usr/bin/env bash
# Meshes and Omphys runs of the open-reference comparison (ADR 0054), example parameters.
# Run it in the FEM environment from any folder:
#   bash benchmarks/validation/petri_electrodes_reference/reference_open/run_omphys.sh
# Meshes, models and results go to results/ next to this script (git-ignored). Then, on any
# machine with the `reference` group (uv), from the repository root:
#   uv run --group reference python .../reference_open/solve_skfem.py .../reference_open/results/petri_near*.msh
#   uv run --group reference python .../reference_open/compare.py --from-runs .../reference_open/results
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
case_dir="$(dirname "$here")"
mkdir -p "$here/results"
cd "$here/results"
for near in 0.8 0.4 0.25; do
  python "$case_dir/make_mesh.py" "petri_near$near.msh" \
    --parameters "$case_dir/parameters.example.yaml" --near "$near" --far 6
  python "$case_dir/build_model.py" \
    --parameters "$case_dir/parameters.example.yaml" --output "model_near$near.yaml"
  sed -i "s|mesh: petri.msh|mesh: petri_near$near.msh|" "model_near$near.yaml"
  omphys run "model_near$near.yaml" -o "petri_near$near"
done
