#!/usr/bin/env bash
# Mesh and run the ablation on three meshes and with several time steps, for the comparison with
# NGSolve. Run it in the FEM environment from any folder (all variants, or those named):
#   bash benchmarks/validation/rf_ablation_reference/run_variants.sh [VARIANT ...]
# Models and meshes go to runs/, results to results/<variant> (git-ignored). Then, anywhere:
#   uv run --only-group reference-ngsolve python .../reference_open/compare.py --from-runs
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
mkdir -p runs
# name; sizes (mm) at the singular ends, on the bare tip and far away; scheme; step (s); outputs
while read -r name near surface far scheme step every; do
  if [ $# -gt 0 ] && [[ " $* " != *" $name "* ]]; then continue; fi
  python make_mesh.py "runs/$name.msh" --near "$near" --surface "$surface" --far "$far"
  sed -e "s|^name: .*|name: $name|" -e "s|mesh: ablation.msh|mesh: $name.msh|" \
    -e "s|step: 1 s}|step: $step s}|" -e "s|scheme: .*|scheme: $scheme|" \
    -e "s|output_every: .*|output_every: $every|" model.yaml > "runs/$name.yaml"
  omphys run "runs/$name.yaml" -o "results/$name" < /dev/null
done <<'RUNS'
coarse_cn1 0.04 0.4 2 crank_nicolson 1 20
middle_cn1 0.01 0.2 1 crank_nicolson 1 20
fine_cn1 0.0025 0.1 0.5 crank_nicolson 1 20
middle_cn2 0.01 0.2 1 crank_nicolson 2 10
middle_cn0.5 0.01 0.2 1 crank_nicolson 0.5 40
middle_be5 0.01 0.2 1 backward_euler 5 4
middle_be2.5 0.01 0.2 1 backward_euler 2.5 8
middle_be1.25 0.01 0.2 1 backward_euler 1.25 16
RUNS
if [ $# -eq 0 ] || [[ " $* " == *" example "* ]]; then  # the example as it was up to 1.6
  cp ../../../examples/bio/rf_ablation/{model.yaml,liver.step} runs/
  sed -i -e '/^  refinements:/d' -e '/^    at_the_tip:/d' -e '/discretization: {degree: 2}/d' \
    -e '/scheme: crank_nicolson/d' runs/model.yaml
  cat >> runs/model.yaml << 'YAML'
output: {formats: [vtk], region_aggregates: [temperature], boundary_series: true}
YAML
  omphys run runs/model.yaml -o results/example -m ../../../data/materials
fi
