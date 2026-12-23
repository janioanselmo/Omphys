#!/usr/bin/env bash
# Mesh and run the manufactured solution on three meshes (P1), for the comparison with FESTIM.
# In the FEM environment, from any folder (about a minute):
#   bash benchmarks/validation/hydrogen_thermal_diffusivity_reference/run_variants.sh
# With PROCESSES=2 each run goes through mpirun, to results/n2/ instead of results/.
# Models and meshes go to runs/, results to results/<variant> (git-ignored). Then:
#   uv run --group reference python .../reference_open/compare.py --from-runs
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
processes="${PROCESSES:-1}"
out=results
launch=()
if [ "$processes" != 1 ]; then
  out="results/n$processes"
  launch=(mpirun -n "$processes")
fi
mkdir -p runs
for cells in 25 50 100; do
  python make_mesh.py "runs/n$cells.msh" --cells "$cells"
  sed -e "s|^name: .*|name: n$cells|" -e "s|mesh: square.msh|mesh: n$cells.msh|" \
    model.yaml > "runs/n$cells.yaml"
  "${launch[@]}" omphys run "runs/n$cells.yaml" -o "$out/n$cells"
done
