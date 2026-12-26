#!/bin/bash
# Post-install step of the Omphys constructor installer (ADR 0030, Decision 4). Constructor
# runs it after unpacking the locked conda environment into $PREFIX. Offline: everything it
# installs is inside the installer.
#
# 1. The Omphys wheels and their PyPI dependencies pinned by uv.lock, bundled in
#    share/omphys/wheels: pip install --no-index --no-deps, as the engine image does.
# 2. Licence texts of the conda packages into share/licenses/conda/<package>/ (the
#    package cache that holds them may be removed).
# 3. Launchers in $PREFIX/launchers (omphys, gmsh, mpirun, mpiexec, python): they activate the
#    environment (PATH, CONDA_PREFIX, activate.d) first, since FFCx compiles forms with the
#    environment's C compiler (gcc; clang on macOS), found on the PATH. FreeCAD started from a menu has no such PATH.
# 4. The engine file for the FreeCAD add-on (`omphys engine-file write --mode native`, with
#    the launchers' absolute paths), unless OMPHYS_NO_ENGINE_FILE=1.
# constructor runs this file with `sh`: continue in bash.
if [ -z "${BASH_VERSION:-}" ]; then exec bash "$0" "$@"; fi
set -euo pipefail

: "${PREFIX:?constructor sets PREFIX}"
wheels="$PREFIX/share/omphys/wheels"

echo "Omphys: installing the Python packages (offline)"
"$PREFIX/bin/python" -m pip install --no-index --no-deps --no-cache-dir \
    --disable-pip-version-check --no-warn-script-location --quiet "$wheels"/*.whl
rm -rf "$wheels"

if [ -d "$PREFIX/pkgs" ]; then
    for dir in "$PREFIX"/pkgs/*/info/licenses; do
        [ -d "$dir" ] || continue
        pkg=$(basename "$(dirname "$(dirname "$dir")")")
        mkdir -p "$PREFIX/share/licenses/conda/$pkg"
        cp -r "$dir"/. "$PREFIX/share/licenses/conda/$pkg/"
    done
fi

# Activation without conda: what `conda activate` does (as docker/omphys-env.sh).
activate="$PREFIX/etc/omphys-activate.sh"
cat > "$activate" <<EOF
# Activates the Omphys environment $PREFIX (source it: . "$activate").
export CONDA_PREFIX="$PREFIX"
case ":\${PATH}:" in
    *:"$PREFIX/bin":*) ;;
    *) export PATH="$PREFIX/bin:\${PATH}" ;;
esac
for _omphys_script in "$PREFIX"/etc/conda/activate.d/*.sh; do
    [ -r "\$_omphys_script" ] && . "\$_omphys_script"
done
unset _omphys_script
EOF

mkdir -p "$PREFIX/launchers"
for cmd in omphys gmsh mpirun mpiexec python; do
    launcher="$PREFIX/launchers/$cmd"
    printf '#!/bin/bash\n. "%s"\nexec "%s/bin/%s" "$@"\n' "$activate" "$PREFIX" "$cmd" > "$launcher"
    chmod 755 "$launcher"
done

"$PREFIX/launchers/omphys" --version

if [ "${OMPHYS_NO_ENGINE_FILE:-0}" != "1" ]; then
    "$PREFIX/launchers/omphys" engine-file write --mode native \
        --omphys "$PREFIX/launchers/omphys" --gmsh "$PREFIX/launchers/gmsh"
fi

cat <<EOF

Omphys is installed in $PREFIX.
Use it from a terminal with:   export PATH="$PREFIX/launchers:\$PATH"
or activate it in a shell:     . "$activate"
Uninstall: rm -rf "$PREFIX" (and the engine file: omphys engine-file path).
EOF
