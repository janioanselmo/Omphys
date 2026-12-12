#!/usr/bin/env bash
# Run model.yaml and its mesh, degree and time-step variants, then compare with the reference.
# Run it in the FEM environment from any folder (heat_plate_reference/plate.step must exist):
#   bash benchmarks/validation/heat_interface_reference/run_variants.sh
# The variant models go to runs/ and the results to results/<variant> (both git-ignored);
# compare.py writes comparison.csv and comparison.md.
set -euo pipefail
case_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$case_dir"
mkdir -p runs

# name, element degree, mesh max_size (mm), time step (s), output_every
variants=(
  "p1_h4 1 4 1 30"
  "p1_h2 1 2 1 30"
  "p1_h1 1 1 1 30"
  "p2_h2 2 2 1 30"
  "p2_h4_dt05 2 4 0.5 60"
)

run() {
  local start=$SECONDS
  omphys run "$@"
  echo "    wall time $((SECONDS - start)) s"
}

run model.yaml -o results/heat_interface_reference   # P2, max_size 4 mm, dt 1 s
for variant in "${variants[@]}"; do
  read -r name degree size step every <<< "$variant"
  sed -e "s|^name: heat_interface_reference|name: $name|" \
      -e "s|cad: ../heat_plate_reference/plate.step|cad: ../../heat_plate_reference/plate.step|" \
      -e "s|max_size: 4 mm|max_size: $size mm|" \
      -e "s|degree: 2}|degree: $degree}|" \
      -e "s|step: 1 s}|step: $step s}|" \
      -e "s|output_every: 30|output_every: $every|" \
      model.yaml > "runs/$name.yaml"
  run "runs/$name.yaml" -o "results/$name"
done

python compare.py
