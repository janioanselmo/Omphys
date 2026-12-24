#!/bin/sh
# Exact PyPI dependencies of the released packages (uv.lock, with hashes) for the engine image
# (docker/Dockerfile) and the Linux installer. Workspace packages are left out (their wheels are
# installed apart), and so are numpy and Gmsh (a dependency of the GUI), which the conda lock
# already provides: pip must not replace conda's builds, nor a second Gmsh (GPL) be bundled.
#
# `fluids` is the core's extra with CoolProp (ADR 0059). It comes from PyPI because conda-forge
# builds it with a newer fmt than dolfinx 0.11 accepts (24/12/2026); its wheel needs numpy only.
# SALib, the extra `uq`, is in conda-lock.yml.
#   sh docker/export-requirements.sh <out-file>
set -eu
out=${1:?usage: export-requirements.sh <out-file>}
uv export --frozen --no-dev --all-packages --extra fluids --no-emit-workspace \
  --no-emit-package numpy --no-emit-package gmsh --no-header --output-file "$out" >/dev/null
echo "requirements: $(grep -c '==' "$out") pinned packages in $out"
