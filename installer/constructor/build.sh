#!/bin/bash
# Build the Omphys installer for this machine's system, Linux x86-64 or macOS arm64 (ADR 0030,
# Decision 4), with conda constructor:
#
#   bash installer/constructor/build.sh <version> <dist> <output-folder>
#
# <dist> holds the Omphys wheels and requirements.txt, as the release builds them:
#   uv run --no-project python scripts/release.py build dist
#   sh docker/export-requirements.sh dist/requirements.txt
#
# Needs micromamba (MICROMAMBA, default `micromamba`) and constructor (CONSTRUCTOR, default
# `constructor`). Steps:
#   1. a scratch environment from conda-lock.yml (exactly what the installer will hold);
#   2. the PyPI dependencies pinned with their hashes in requirements.txt are downloaded as
#      wheels (the only download besides the lock), then all wheels are installed there;
#   3. the licence inventory of that environment (docker/licence_inventory.py --installer);
#   4. constructor's input (make_construct.py) and the installer;
#   5. into <output-folder>: Omphys-<version>-<system>.sh and Omphys-<version>-<system>-licences.md,
#      <system> being Linux-x86_64 or MacOSX-arm64.
# Run from the repository root.
set -euo pipefail

version=${1:?usage: build.sh <version> <dist> <output-folder>}
version=${version#v}
dist=$(realpath "${2:?dist folder}")
mkdir -p "${3:?output folder}"
out=$(realpath "$3")
mm=${MICROMAMBA:-micromamba}
constructor=${CONSTRUCTOR:-constructor}
case "$(uname -s)-$(uname -m)" in
    Linux-x86_64) platform=linux-64 suffix=Linux-x86_64 ;;
    Darwin-arm64) platform=osx-arm64 suffix=MacOSX-arm64 ;;
    *) echo "no installer for $(uname -s) $(uname -m)" >&2; exit 1 ;;
esac
name="Omphys-$version-$suffix"

test -f "$dist/requirements.txt" || { echo "no $dist/requirements.txt" >&2; exit 1; }
ls "$dist"/omphys-*.whl >/dev/null

work=$(mktemp -d "${RUNNER_TEMP:-${TMPDIR:-/tmp}}/omphys-installer.XXXXXX")
trap 'rm -rf "$work"' EXIT
env="$work/env"

echo "== 1. Scratch environment from conda-lock.yml"
"$mm" create -y -q -p "$env" -f conda-lock.yml

echo "== 2. Wheels: Omphys plus the pinned PyPI dependencies"
mkdir -p "$work/wheels"
cp "$dist"/*.whl "$work/wheels/"
"$env/bin/python" -m pip download --quiet --disable-pip-version-check --no-deps \
    --require-hashes --only-binary=:all: -r "$dist/requirements.txt" -d "$work/wheels"
"$env/bin/python" -m pip install --quiet --disable-pip-version-check --no-index --no-deps \
    "$work/wheels"/*.whl
"$env/bin/omphys" modules
echo "wheels: $(ls "$work/wheels" | wc -l)"

echo "== 3. Licence inventory"
"$env/bin/python" docker/licence_inventory.py --version "$version" --prefix "$env" \
    --installer "$platform" --wheels "$work/wheels" > "$work/licences.md"
for package in gmsh python-gmsh salib coolprop omphys-gui; do
    grep -qi "^| $package " "$work/licences.md" || { echo "$package not in the inventory" >&2; exit 1; }
done

echo "== 4. constructor"
"$env/bin/python" installer/constructor/make_construct.py --version "$version" \
    --wheels "$work/wheels" --inventory "$work/licences.md" --output "$work/build" \
    --platform "$platform"
"$constructor" --output-dir "$work/installer" "$work/build"

echo "== 5. Output"
cp "$work/installer/$name.sh" "$out/$name.sh"
cp "$work/licences.md" "$out/$name-licences.md"
ls -l "$out"
