# Getting started

This page installs Omphys and checks that it works. It takes a few minutes,
plus the download of the FEM engine (about 1 GB).

Omphys has two layers, installed separately:

- **The Python packages**: the core `omphys` and one package per module
  (`omphys-heat`, `omphys-electric`, ...). They read and check model files
  (`omphys validate`) and list modules (`omphys modules`) on any system,
  Windows included.
- **The FEM engine**: FEniCSx (dolfinx, PETSc, UFL, basix), MPI and Gmsh,
  needed by `omphys run`. It comes from conda-forge or from the Docker image;
  it runs on Linux and macOS, and on Windows inside WSL2.

## 1. Install the FEM engine

Choose one of the routes. On Windows, the interface is the shortest.

### Windows: the interface and its button

Install the [interface](../how-to/use-on-windows.md#install-omphys), open it and press *Install the engine*. It installs all that is
missing, and then you can build and run [your first model in the interface](first-model-in-the-gui.md), without the rest of this
page.

### Windows: with a command

FEniCSx does not run natively on Windows; Omphys runs it inside WSL2. From
release 0.1.0 on, the release page offers `Install-Omphys.ps1`, which installs
WSL if needed and then an Omphys WSL distribution with the FEM engine and Omphys,
already set up. Download it from the
[latest release](https://github.com/janioanselmo/Omphys/releases/latest),
check its SHA-256 against the release notes and run, in PowerShell (not as
administrator):

```powershell
powershell -ExecutionPolicy Bypass -File .\Install-Omphys.ps1
```

Then `wsl -d Omphys-<version>` opens a shell with `omphys` ready; skip step 2. The
options, exit codes and updates are in
[Use Omphys on Windows](../how-to/use-on-windows.md#install-one-step). The desktop interface has
[an installer of its own](../how-to/use-on-windows.md#install-the-desktop-interface).

### Windows: WSL2 from a checkout (developers)

To change Omphys and run its tests on Windows, install WSL2 with Ubuntu once,
then, inside Ubuntu, from the repository folder:

```bash
bash scripts/setup-wsl.sh
```

The script installs micromamba, creates the `omphys` environment and installs
Omphys into it in editable mode. The details are in
[Use Omphys on Windows](../how-to/use-on-windows.md#developer-setup).

### conda or micromamba (Linux, macOS)

The repository's `environment.yml` describes the environment; `conda-lock.yml`
pins the exact versions the continuous integration uses.

```bash
git clone https://github.com/janioanselmo/Omphys.git
cd Omphys
micromamba create -n omphys -f environment.yml      # or: conda env create -f environment.yml
micromamba activate omphys
```

For the exact versions instead:

```bash
micromamba create -n omphys -f conda-lock.yml
```

### Docker

The image holds the exact FEM stack of `conda-lock.yml` (the one CI tests), Omphys
and every module, and runs as a non-root user `omphys`. Each release publishes it
(from 0.1.0 on); `latest` is the last one, and a number, as `1.6.0`, keeps to that version:

```bash
docker run --rm -it -v "$PWD":/work ghcr.io/janioanselmo/omphys:latest omphys modules
```

or build it from a checkout of the repository (the tag is then `omphys`):

```bash
docker build -f docker/Dockerfile -t omphys .
docker run --rm -it -v "$PWD":/work omphys omphys modules
```

On Linux, files written in the mounted folder belong to the container's user
(uid 1000); add `--user "$(id -u):$(id -g)"` to write them as yourself.

Before ADR 0030 (December 2026) the image was built on the official FEniCSx image
(`ghcr.io/fenics/dolfinx/dolfinx:stable`), whose FEM stack moved with each dolfinx
release and was not the locked one (ADR 0030).

The `-v "$PWD":/work` option mounts the current folder in the container, so
`docker run --rm -v "$PWD":/work omphys omphys run model.yaml` solves a model
of that folder and writes the results next to it.

## 2. Install the Python packages

Inside the conda environment of step 1 (not needed with Docker, the Windows
installer or `setup-wsl.sh`), install the core and the modules you want with
pip (the packages are published on PyPI from release 0.1.0 on). Each module is
its own package:

```bash
pip install omphys              # the core: model files, CLI, mesher, solver driver
pip install omphys-heat         # heat transfer
pip install omphys-electric     # electric currents
pip install omphys-solid        # solid mechanics
pip install omphys-species      # transport of a diluted species
pip install omphys-pde          # your own equation, written in the model file
pip install omphys-multiphysics # couplings: Joule heating, thermal expansion
pip install omphys-bio          # Pennes bioheat, thermal damage (from release 1.0.0 on)
pip install omphys-flow         # laminar flow (from release 1.1.0 on)
```

Three more previews are on PyPI from 1.3.0. The program each one works with is
optional:

```bash
pip install "omphys-battery[pybamm]"     # battery cells, solved by PyBaMM
pip install "omphys-chemistry[cantera]"  # reaction mechanisms, read by Cantera
pip install omphys-cosim                 # co-simulation; preCICE itself comes from conda-forge
```

From a clone of the repository, the same packages install in editable mode:

```bash
pip install -e ./core -e ./modules/heat -e ./modules/electric \
            -e ./modules/solid -e ./modules/species -e ./modules/pde \
            -e ./modules/multiphysics -e ./modules/bio -e ./modules/flow \
            -e ./modules/battery -e ./modules/chemistry -e ./modules/cosim
```

For development (tests, linters, documentation) use `uv sync` instead; see the
repository's `README.md` and `CONTRIBUTING.md`.

## 3. Check the installation

```bash
omphys --version
omphys modules
```

`omphys modules` lists each installed module with the physics and couplings it
offers, and checks that every module is compatible with the core and that the
modules it depends on are installed. A module you did not install is simply
absent from the list; `omphys validate` then reports a physics `type` that no
module provides.

The tutorials run the models of the repository's `examples/` folder. If you
installed with the Windows installer, Docker or pip, get them with
`git clone https://github.com/janioanselmo/Omphys.git` (or the source archive
of the release) and work from that folder; under WSL, Windows drives are under
`/mnt` (`C:\Users\me\Omphys` is `/mnt/c/Users/me/Omphys`).

Then solve the smallest example, a steel wall, from the repository root:

```bash
omphys run examples/thermal/steel_wall/model.yaml
```

```text
ok  examples/thermal/steel_wall/model.yaml: 2624 cells, 705 vertices
    heat.temperature: 427.924 to 473.15 K
    results in examples/thermal/steel_wall/results/steel_wall
```

If this runs, the engine and the heat module work. To see the results you also
need [ParaView](https://www.paraview.org/); open the `.xdmf` files with the
*Xdmf3 Reader S* (never the plain *XDMF Reader*, the old Xdmf2 reader, which
crashes on these files).

## Where to go next

- [Your first heat conduction simulation](first-heat-simulation.md): the
  model file explained line by line.
- [Modules overview](modules-overview.md): what each module solves.
- The tutorials of the other modules: [electric currents](electric-busbar.md),
  [solid mechanics](solid-cantilever.md) and [its vibrations](solid-vibrations.md),
  [species transport](species-reactive-channel.md),
  [Joule heating](joule-heating-wire.md) and
  [your own equation](your-own-equation.md); the [tutorial index](index.md)
  orders them.
