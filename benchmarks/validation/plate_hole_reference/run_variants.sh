#!/usr/bin/env bash
# Run the plate with a hole on three meshes (P2), plane stress and plane strain, for the
# comparison with NGSolve. Run it in the FEM environment from any folder (about 2 minutes):
#   bash benchmarks/validation/plate_hole_reference/run_variants.sh
# Models go to runs/, results to results/<variant> (git-ignored). Then, anywhere:
#   uv run --only-group reference-ngsolve python .../reference_open/compare.py --from-runs
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
mkdir -p runs
for mode in plane_stress plane_strain; do
  type=solid_mechanics
  if [ "$mode" = plane_stress ]; then type=solid_mechanics_plane_stress; fi
  for size in 1 0.5 0.25; do
    name="${mode}_h$size"
    sed -e "s|^name: .*|name: $name|" -e "s|max_size: 0.5 mm|max_size: $size mm|" \
      -e "s|type: solid_mechanics_plane_stress|type: $type|" model.yaml > "runs/$name.yaml"
    omphys run "runs/$name.yaml" -o "results/$name"
  done
done
