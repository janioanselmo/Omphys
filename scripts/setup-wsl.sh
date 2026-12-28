#!/usr/bin/env bash
# Set up the FEM environment (FEniCSx, PETSc, MPI, Gmsh) inside WSL2 or any Linux, without sudo.
#
#   bash scripts/setup-wsl.sh          # from the repository root, inside WSL/Linux
#
# Installs micromamba in ~/.local/bin, creates the conda-forge environment "omphys"
# in ~/micromamba and installs the core and the physics modules in editable mode.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export MAMBA_ROOT_PREFIX="${MAMBA_ROOT_PREFIX:-$HOME/micromamba}"
MM="$HOME/.local/bin/micromamba"

if [[ ! -x "$MM" ]]; then
  echo "== Installing micromamba in $MM"
  mkdir -p "$(dirname "$MM")"
  curl -fsSL -o "$MM" \
    https://github.com/mamba-org/micromamba-releases/releases/latest/download/micromamba-linux-64
  chmod +x "$MM"
fi
"$MM" --version

# Exact versions from conda-lock.yml (ADR 0016), the same ones CI uses; an existing
# environment is recreated so that it matches the lock.
echo "== Creating environment omphys from conda-lock.yml (large download the first time)"
"$MM" create -y -n omphys -f "$ROOT/conda-lock.yml"

echo "== Installing omphys (editable)"
"$MM" run -n omphys pip install -q -e "$ROOT/core[fluids]" -e "$ROOT/modules/heat" -e "$ROOT/modules/electric" -e "$ROOT/modules/solid" -e "$ROOT/modules/species" -e "$ROOT/modules/flow" -e "$ROOT/modules/pde" -e "$ROOT/modules/multiphysics" -e "$ROOT/modules/bio" -e "$ROOT/modules/cosim" -e "$ROOT/modules/chemistry" -e "$ROOT/modules/battery" -e "$ROOT/modules/rf"

echo "== Checking"
"$MM" run -n omphys omphys modules
(cd "$ROOT" && "$MM" run -n omphys python -m pytest -q -m integration -p no:cacheprovider)

cat <<MSG

Done. To use it:
  export MAMBA_ROOT_PREFIX=$MAMBA_ROOT_PREFIX
  eval "\$($MM shell hook -s bash)" && micromamba activate omphys
or run single commands with:
  $MM run -n omphys omphys --help
MSG
