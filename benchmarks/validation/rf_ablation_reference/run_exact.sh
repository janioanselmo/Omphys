#!/usr/bin/env bash
# Run the parts with an exact answer in the FEM environment (about two minutes); then
# compare.py --from-runs, as in run_variants.sh.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
mkdir -p runs
python make_mesh.py runs/ablation.msh --near 0.01 --surface 0.2 --far 1
cp exact_tube.yaml exact_isothermal.yaml runs/
omphys run runs/exact_tube.yaml -o results/exact_tube
omphys run runs/exact_isothermal.yaml -o results/exact_isothermal
for step in 2 1 0.5; do
  sed -e "s|step: 1 s}|step: $step s}|" -e "s|output_every: 120|output_every: 1000|" \
    exact_uniform.yaml > "runs/exact_uniform_$step.yaml"
  omphys run "runs/exact_uniform_$step.yaml" -o "results/exact_uniform_$step"
done
sed -e "s|37 degC|50 degC|" -e "s|metabolic_heat: 2 MW/m^3|metabolic_heat: 0 W/m^3|" \
  -e "s|end: 120 s, step: 1 s|end: 600 s, step: 10 s|" exact_uniform.yaml > runs/exact_held.yaml
omphys run runs/exact_held.yaml -o results/exact_held
