#!/bin/bash
# Entrypoint of the engine image: activate /opt/omphys, then run the command given.
# With `docker run --user <uid>:<gid>` (to write files owned by the host user on Linux) the
# home folder may not exist or be writable; FFCx keeps its compiled forms under ~/.cache.
if [ ! -w "${HOME:-/}" ]; then
    export HOME=/tmp/omphys-home
    mkdir -p "$HOME"
fi
. /etc/profile.d/omphys.sh
exec "$@"
