#!/usr/bin/env bash
# Solve the models of the pictures, one after the other, into the folder given (default: runs).
# Needs the engine (`omphys run`). The vortex street takes most of the time: 730 steps.
set -euo pipefail
out=$(realpath -m "${1:-runs}")
cd "$(dirname "$0")/../.."
solve() { omphys run "$1" -o "$out/$2"; }

for example in flow/heated_cavity flow/lid_driven_cavity thermal/reentrant_corner \
  solid/cantilever_modes bio/rf_ablation bio/electroporation_needles; do
  solve "examples/$example/model.yaml" "$(basename "$example")"
done
solve docs/showcase/models/vortex_street.yaml vortex
