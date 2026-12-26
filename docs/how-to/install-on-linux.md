# Install on Linux (and macOS)

One file installs Omphys with its FEM engine (dolfinx, PETSc, MPI, Gmsh) into a folder of
your own, without administrator rights and without a network connection: the installer
`Omphys-<version>-Linux-x86_64.sh` attached to each
[release](https://github.com/janioanselmo/Omphys/releases/latest) (ADR 0030, Decision 4).
It holds the same locked environment as the engine image and the WSL distribution
(`conda-lock.yml`) plus the released Omphys packages, and it alone also holds the
[desktop GUI](use-the-gui.md) (`<prefix>/bin/omphys-gui`): the image and the distribution are the
engine without a desktop.

Needs a 64-bit x86 Linux (glibc 2.28 or later, as conda-forge's packages) and about
3.3 GB of disk (measured 11/12/2026 for 0.1.0 in WSL Ubuntu 26.04: a 730 MB installer,
64 s to install). On Windows, see [Use Omphys on Windows](use-on-windows.md).

## Install

```bash
# check the download against the release's Omphys-<version>-SHA256SUMS.txt
sha256sum -c --ignore-missing Omphys-<version>-SHA256SUMS.txt
bash Omphys-<version>-Linux-x86_64.sh
```

It shows the licence (Omphys's BSD-3-Clause `LICENSE`, then the inventory of every bundled
package and its licence, Gmsh GPL-2.0-or-later among them), asks where to install (default
`~/omphys-<version>`, a new folder; conda allows no spaces in its path) and then:

1. unpacks the conda environment and installs the Omphys wheels it carries, offline;
2. creates `<prefix>/launchers/` (`omphys`, `gmsh`, `mpirun`, `mpiexec`, `python`), which
   activate the environment before running the program;
3. writes the engine file `~/.config/omphys/engine.json` (`omphys engine-file path`), in
   `native` mode with the launchers' absolute paths, through which the
   [FreeCAD add-on](use-omphys-in-freecad.md) finds the engine.

Without questions (scripts, servers): `bash Omphys-<version>-Linux-x86_64.sh -b -p <prefix>`
(`-b` accepts the licence). Set `OMPHYS_NO_ENGINE_FILE=1` to leave the engine file alone,
for example when another installation should stay the one FreeCAD uses.

## Use

```bash
export PATH="$HOME/omphys-<version>/launchers:$PATH"   # add to ~/.bashrc to keep it
omphys --version
omphys modules
omphys run model.yaml
mpirun -n 4 omphys run model.yaml
```

Or activate the whole environment in a shell (`python`, `pip` and the rest of
`<prefix>/bin` on the `PATH`): `. ~/omphys-<version>/etc/omphys-activate.sh`.

Run the launchers (or activate) rather than `<prefix>/bin/omphys` directly: FFCx compiles
each form with the environment's C compiler, which it finds on the `PATH`.

## Update and uninstall

- **Update:** install the new version into its own folder (the default already is one) and
  let it write the engine file; then delete the old folder.
- **Uninstall:** `rm -rf ~/omphys-<version>`, and the engine file if it points there
  (`omphys engine-file path` prints where it is). Nothing else is written outside the folder.

## Licences and sources

`<prefix>/share/omphys/licences.md` (also attached to the release as
`Omphys-<version>-Linux-x86_64-licences.md`) lists every package, version and licence; the
licence texts are in `<prefix>/share/licenses/conda/<package>-<version>-<build>/` and in each Python package's
`*.dist-info` folder. The inventory says where the sources are (ADR 0030, section 5).

## macOS

`Omphys-<version>-MacOSX-arm64.sh` is the same installer for Macs with **Apple silicon** (M1 or
later), with **macOS 14** or later (the GUI's Qt needs it). Everything above holds, with these
differences:

- **Apple's command line tools first:** `xcode-select --install`. FFCx compiles each form with the
  environment's `clang`, which needs the system's headers from them.
- The engine file is `~/Library/Application Support/Omphys/engine.json`.
- The shell's file for the `PATH` line is `~/.zshrc`.
- Check the download with `shasum -a 256 -c --ignore-missing Omphys-<version>-SHA256SUMS.txt`.
- It is **not signed by Apple** (ADR 0030, answer 5): it is a script, run with `bash` from a
  terminal, not a program to double-click.

It is built and tried on an Apple silicon runner of GitHub, not on a Mac of the project: a
[report](https://github.com/janioanselmo/Omphys/issues) of how it goes on yours helps. On a Mac
with an Intel processor there is no installer: `conda env create -f environment.yml` and
`pip install omphys-heat` ([Getting started](../tutorials/getting-started.md)), or the Docker image.

## How it is built

`installer/constructor/build.sh` (by `.github/workflows/installer.yml`, on pull requests
that touch it and at each release): a scratch environment from `conda-lock.yml`, the pinned
PyPI dependencies of `uv.lock` downloaded as wheels and installed there with the Omphys
wheels, the licence inventory of that environment (`docker/licence_inventory.py
--installer <platform>`), then [conda constructor](https://github.com/conda/constructor) with
the lock as an explicit package list (nothing is solved) and the wheels as extra files
installed by `installer/constructor/post_install.sh`. The workflow installs the result in
batch mode into a new prefix and, from a shell with a bare `PATH` (as FreeCAD runs it),
checks the engine file, `omphys --version`, `gmsh --version`, `omphys modules` and solves
`examples/thermal/heated_plate` with 1 and 2 MPI processes.

Locally, on Linux or WSL with micromamba and constructor:

```bash
uv run --no-project python scripts/release.py build dist
sh docker/export-requirements.sh dist/requirements.txt
micromamba create -n constructor -c conda-forge constructor=3.17.3
CONSTRUCTOR=$(micromamba run -n constructor which constructor) \
  bash installer/constructor/build.sh 1.0.0 dist installer-out
```
