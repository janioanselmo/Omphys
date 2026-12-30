#!/usr/bin/env bash
# Run the published ablations in the FEM environment (all, or those named); then
# compare.py --from-runs, as in run_variants.sh.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
mkdir -p runs
python make_mesh.py runs/published.msh --published --near 0.02 --surface 0.3 --far 5
for name in 10V_no_blood 20V_no_blood 10V_blood 20V_blood 25V_blood 20V_excised 25V_excised \
  30V_excised; do
  if [ $# -gt 0 ] && [[ " $* " != *" $name "* ]]; then continue; fi
  perfusion=0; start=37
  if [[ "$name" = *V_blood ]]; then perfusion=6.4e-3; fi
  if [[ "$name" = *excised ]]; then start=22; fi
  sed -e "s|mesh: ablation.msh|mesh: published.msh|" -e "s|potential: 25 V|potential: ${name%%V*} V|" \
    -e "s|blood_perfusion_rate: .*|blood_perfusion_rate: $perfusion 1/s|" \
    -e "s|37 degC|$start degC|g" published.yaml > "runs/published_$name.yaml"
  omphys run "runs/published_$name.yaml" -o "results/published_$name"
done
