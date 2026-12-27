#!/bin/sh
# Exact PyPI dependencies of the released packages (uv.lock, with hashes) for the Linux and
# macOS installers
# and, with --no-gui, for the engine image and the WSL distribution (docker/Dockerfile).
# Workspace packages are left out (their wheels are installed apart), and so are numpy, Gmsh and
# VTK (the last two, dependencies of the GUI), which the conda lock already provides: pip must not
# replace conda's builds (it cannot remove conda's VTK, whose version may differ by platform), nor a
# second Gmsh (GPL) be bundled.
#
# --all-from-pypi: for the Windows installer of the GUI (ADR 0036, PR 14), which has no FEM engine:
# only Python comes from conda, so numpy, Gmsh and VTK are in the list.
#
# --no-gui: the engine image has no desktop, so it holds neither omphys-gui nor what only the GUI
# needs, Qt above all (Jânio, 24/12/2026). PyVista, VTK and matplotlib are in conda-lock.yml.
#
# `fluids` is the core's extra with CoolProp (ADR 0059). It comes from PyPI because conda-forge
# builds it with a newer fmt than dolfinx 0.11 accepts (24/12/2026); its wheel needs numpy only.
# SALib, the extra `uq`, is in conda-lock.yml.
#   sh docker/export-requirements.sh [--no-gui | --all-from-pypi] <out-file>
set -eu
usage="usage: export-requirements.sh [--no-gui | --all-from-pypi] <out-file>"
gui=yes
from_conda="--no-emit-package numpy --no-emit-package gmsh --no-emit-package vtk"
if [ "${1:-}" = "--no-gui" ]; then
  gui=no
  shift
elif [ "${1:-}" = "--all-from-pypi" ]; then
  from_conda=""
  shift
fi
out=${1:?$usage}
if [ "$gui" = yes ]; then
  set -- --all-packages
else
  # uv cannot prune one member from --all-packages: name the released packages but the GUI.
  names=$(uv run --no-project python scripts/release.py list | tr -d '\r' | cut -f2)
  set --
  for name in $names; do
    [ "$name" = omphys-gui ] || set -- "$@" --package "$name"
  done
  [ $# -gt 0 ] || { echo "no released package found" >&2; exit 1; }
fi
# shellcheck disable=SC2086 # words on purpose
uv export --frozen --no-dev "$@" $from_conda --extra fluids --no-emit-workspace --no-header --output-file "$out" >/dev/null
echo "requirements: $(grep -c '==' "$out") pinned packages in $out"
