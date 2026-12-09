#!/bin/sh
# Exact PyPI dependencies of the released packages (uv.lock, with hashes) for the engine image
# (docker/Dockerfile). Workspace packages are left out (their wheels are installed apart), and
# so is numpy, which the conda lock already provides (pip must not replace conda's build).
#   sh docker/export-requirements.sh <out-file>
set -eu
out=${1:?usage: export-requirements.sh <out-file>}
uv export --frozen --no-dev --all-packages --no-emit-workspace --no-emit-package numpy \
  --no-header --output-file "$out" >/dev/null
echo "requirements: $(grep -c '==' "$out") pinned packages in $out"
