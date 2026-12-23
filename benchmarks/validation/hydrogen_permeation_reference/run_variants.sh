#!/usr/bin/env bash
# Run the permeation variants for the comparison with FESTIM. In the FEM environment, from any
# folder (about 3 minutes):
#   bash benchmarks/validation/hydrogen_permeation_reference/run_variants.sh
# With PROCESSES=2 each run goes through mpirun, to results/n2/ instead of results/.
# Models go to runs/, results to results/<variant> (git-ignored). Then, with plain Python:
#   python .../reference_open/compare.py --from-runs
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
processes="${PROCESSES:-1}"
out=results
launch=()
if [ "$processes" != 1 ]; then
  out="results/n$processes"
  launch=(mpirun -n "$processes")
fi
for name in $(python build_variants.py); do
  "${launch[@]}" omphys run "runs/$name.yaml" -o "$out/$name"
done
