#!/bin/bash
# First run of the Omphys WSL distribution (ADR 0030): name the Linux user (uid 1000, created
# in the image as `omphys`). WSL runs this as root once and again until it exits with 0.
set -eu

default_user=omphys
version=$(cat /usr/share/omphys/version 2>/dev/null || echo dev)

echo "Omphys ${version}: the FEM engine (FEniCSx, PETSc, Gmsh) for Windows, through WSL."
echo "Keep your models and results on the Windows side (/mnt/c/..., /mnt/d/...):"
echo "a new version replaces this distribution. Its installer first copies files it finds here."
echo

name=$default_user
if [ -t 0 ]; then
    while true; do
        read -r -p "Linux user name [${default_user}]: " answer || answer=""
        answer=${answer:-$default_user}
        if [[ $answer =~ ^[a-z_][a-z0-9_-]{0,31}$ ]] && [ "$answer" != root ]; then
            name=$answer
            break
        fi
        echo "Use lower-case letters, digits, '-' or '_', starting with a letter."
    done
fi

if [ "$name" != "$default_user" ] && ! id "$name" >/dev/null 2>&1; then
    usermod --login "$name" --home "/home/$name" --move-home "$default_user"
    groupmod --new-name "$name" "$default_user"
fi

echo
echo "Ready. Try: omphys modules"
echo "Administrator tasks: wsl -d ${WSL_DISTRO_NAME:-Omphys} -u root (this distribution has no sudo)."
echo "Licences of the bundled software: /usr/share/omphys/licences.md"
