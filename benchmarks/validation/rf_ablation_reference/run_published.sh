#!/usr/bin/env bash
# Run the published ablations in the FEM environment (all, or those named); then
# compare.py --from-runs, as in run_variants.sh.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
mkdir -p runs
python make_mesh.py runs/published.msh --published --near 0.02 --surface 0.3 --far 5
for volts in 25 30 20; do
  for tissue in no_blood blood excised; do
    name="${volts}V_$tissue"
    if [ $# -gt 0 ] && [[ " $* " != *" $name "* ]]; then continue; fi
    perfusion=0; start=37
    if [ "$tissue" = blood ]; then perfusion=6.4e-3; fi
    if [ "$tissue" = excised ]; then start=22; fi
    sed -e "s|mesh: ablation.msh|mesh: published.msh|" -e "s|potential: 25 V|potential: $volts V|" \
      -e "s|blood_perfusion_rate: .*|blood_perfusion_rate: $perfusion 1/s|" \
      -e "s|37 degC|$start degC|g" published.yaml > "runs/published_$name.yaml"
    omphys run "runs/published_$name.yaml" -o "results/published_$name"
  done
done
