#!/bin/bash
# Build the Omphys installer for this machine's system with conda constructor: Linux x86-64 or
# macOS arm64 (ADR 0030, Decision 4), or the GUI alone for Windows x86-64 (ADR 0036, PR 14; in
# Git Bash):
#
#   bash installer/constructor/build.sh <version> <dist> <output-folder>
#
# <dist> holds the Omphys wheels and requirements.txt, as the release builds them:
#   uv run --no-project python scripts/release.py build dist
#   sh docker/export-requirements.sh dist/requirements.txt    # Windows: --all-from-pypi first
#
# Needs micromamba (MICROMAMBA, default `micromamba`) and constructor (CONSTRUCTOR, default
# `constructor`). Steps:
#   1. a scratch environment from conda-lock.yml, on Windows gui-windows-lock.yml (exactly what
#      the installer will hold);
#   2. the PyPI dependencies pinned with their hashes in requirements.txt are downloaded as
#      wheels (the only download besides the lock), then all wheels are installed there;
#   3. the licence inventory of that environment (docker/licence_inventory.py --installer);
#   4. constructor's input (make_construct.py) and the installer;
#   5. into <output-folder>: Omphys-<version>-<system>.sh and Omphys-<version>-<system>-licences.md,
#      <system> being Linux-x86_64 or MacOSX-arm64; on Windows,
#      Omphys-GUI-<version>-Windows-x86_64.exe and its inventory.
# Run from the repository root.
set -euo pipefail

version=${1:?usage: build.sh <version> <dist> <output-folder>}
version=${version#v}
dist=$(realpath "${2:?dist folder}")
mkdir -p "${3:?output folder}"
out=$(realpath "$3")
mm=${MICROMAMBA:-micromamba}
constructor=${CONSTRUCTOR:-constructor}
lock=conda-lock.yml product=Omphys extension=sh
case "$(uname -s)-$(uname -m)" in
    Linux-x86_64) platform=linux-64 suffix=Linux-x86_64 ;;
    Darwin-arm64) platform=osx-arm64 suffix=MacOSX-arm64 ;;
    MINGW*-x86_64 | MSYS*-x86_64)
        platform=win-64 suffix=Windows-x86_64 product=Omphys-GUI extension=exe
        lock=installer/constructor/gui-windows-lock.yml ;;
    *) echo "no installer for $(uname -s) $(uname -m)" >&2; exit 1 ;;
esac
name="$product-$version-$suffix"

test -f "$dist/requirements.txt" || { echo "no $dist/requirements.txt" >&2; exit 1; }
ls "$dist"/omphys-*.whl >/dev/null

work=$(mktemp -d "${RUNNER_TEMP:-${TMPDIR:-/tmp}}/omphys-installer.XXXXXX")
trap 'rm -rf "$work"' EXIT
env="$work/env"
if [ "$platform" = win-64 ]; then
    export PYTHONUTF8=1
    python="$env/python.exe" omphys="$env/Scripts/omphys.exe"
    expected="gmsh coolprop omphys-gui pyside6_essentials vtk"
else
    python="$env/bin/python" omphys="$env/bin/omphys"
    expected="gmsh python-gmsh salib coolprop omphys-gui"
fi

echo "== 1. Scratch environment from $lock"
"$mm" create -y -q -p "$env" -f "$lock"

echo "== 2. Wheels: Omphys plus the pinned PyPI dependencies"
mkdir -p "$work/wheels"
cp "$dist"/*.whl "$work/wheels/"
"$python" -m pip download --quiet --disable-pip-version-check --no-deps \
    --require-hashes --only-binary=:all: -r "$dist/requirements.txt" -d "$work/wheels"
"$python" -m pip install --quiet --disable-pip-version-check --no-warn-script-location --no-index --no-deps \
    "$work/wheels"/*.whl
"$omphys" modules
echo "wheels: $(ls "$work/wheels" | wc -l)"

echo "== 3. Licence inventory"
"$python" docker/licence_inventory.py --version "$version" --prefix "$env" \
    --installer "$platform" --lock "$(basename "$lock")" --wheels "$work/wheels" > "$work/licences.md"
for package in $expected; do
    grep -qi "^| $package " "$work/licences.md" || { echo "$package not in the inventory" >&2; exit 1; }
done

echo "== 4. constructor"
"$python" installer/constructor/make_construct.py --version "$version" \
    --wheels "$work/wheels" --inventory "$work/licences.md" --output "$work/build" \
    --platform "$platform"
"$constructor" --output-dir "$work/installer" "$work/build"

echo "== 5. Output"
cp "$work/installer/$name.$extension" "$out/"
cp "$work/licences.md" "$out/$name-licences.md"
ls -l "$out"
