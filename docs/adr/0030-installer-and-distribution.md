# ADR 0030: One-step installation for v1.0: an Omphys WSL distribution on Windows, a conda `constructor` installer on Linux and macOS, both built in CI from the same lock, with the FreeCAD add-on finding the engine through a small engine file

- **Status:** Accepted (Jânio, 2026-12-09)
- **Date:** 2026-12-09
- **Note (2026-12-24):** the engine image and the WSL distribution no longer hold the desktop
  GUI (`omphys-gui`) and Qt (Jânio, 2026-12-24; #408); the Linux installer does, so the three
  do not hold the same packages any more.

## Context

The roadmap (README, phase 4) puts the FreeCAD workbench and v1.0 together. Today a user
who wants to solve needs several manual steps:

- **Python only** (`pip install omphys-heat`): validates models anywhere, Windows
  included, but cannot solve: dolfinx, PETSc, MPI and Gmsh come from conda-forge
  (README, *Install*).
- **Linux and macOS:** `conda-lock install -n omphys conda-lock.yml` or
  `conda env create -f environment.yml`, then `pip install` of the packages; the lock
  exists only for `linux-64` (`conda-lock.yml`, `metadata.platforms`).
- **Windows:** `wsl --install -d Ubuntu`, then `bash scripts/setup-wsl.sh` inside Ubuntu
  from a checkout of the repository (`docs/how-to/use-on-windows.md`); the script
  downloads micromamba, creates the locked environment, installs the packages in
  editable mode and runs the integration tests.
- **Docker:** `docker/Dockerfile`, built from `ghcr.io/fenics/dolfinx/dolfinx:stable`;
  not published to a registry.
- **FreeCAD:** the add-on (`integrations/freecad_workbench`) is installed by the Addon
  Manager (ADR 0021) and reaches the engine as a separate program in one of three modes
  (`omphys_freecad.runner`): `native` (`omphys` and `gmsh` on the `PATH`), `wsl`
  (`wsl.exe -d <distro> --cd <folder> -- bash -lc '<micromamba> run -r <root> -n omphys
  omphys …'`, defaults `~/.local/bin/micromamba`, `~/micromamba`, `omphys`) and `docker`
  (`docker run … <image> omphys …`). The settings live in FreeCAD's parameters
  (`BaseApp/Preferences/Mod/Omphys`); nothing fills them in for the user.

None of these is "one step". This ADR asks: how does an end user, Windows first and then
Linux and macOS, install Omphys **with the FEM engine and the FreeCAD integration** in
one step for v1.0? It decides nothing yet; it proposes.

### Facts (measured or sourced on 2026-12-09)

Each line says where it comes from. *Measured* means run on this machine on that date;
*estimate* means a number derived from measured ones, not measured itself.

**conda-forge platforms** (measured: `https://api.anaconda.org/package/conda-forge/<name>`
and `…/files`):

| Package | Latest | Platforms |
| --- | --- | --- |
| `fenics-dolfinx` | 0.11.0 | linux-64, linux-aarch64, linux-ppc64le, osx-64, osx-arm64, **win-64** |
| `petsc`, `petsc4py`, `slepc` | 3.26.2, 3.26.2, 3.26.1 | linux-64, linux-aarch64, linux-ppc64le, osx-64, osx-arm64 (**no win-64**) |
| `gmsh` | 4.15.2 | all five above and win-64 (GPL-2.0-or-later) |
| `freecad` | (`latest_version` reported as 2026.09.16) | linux-64, linux-aarch64, osx-64, osx-arm64, win-64 |
| `mpich`, `openmpi` | 5.0.2, 5.0.11 | Linux and macOS only |
| `msmpi`, `impi_rt` | 10.1.2, 2023.2.1 | win-64 (`impi_rt` also linux-64) |
| `constructor`, `pixi` | 3.17.3, 0.86.0 | all, win-64 included |

**dolfinx on native Windows** (measured: dependencies of
`win-64/fenics-libdolfinx-0.11.0-py312h638a12d_100.conda` and
`win-64/fenics-dolfinx-0.11.0-py312h9c791e5_100.conda`, uploaded 2026-06-10):

- win-64 builds exist for 0.9.0, 0.10.0 and 0.11.0.
- The win-64 `fenics-libdolfinx` depends on **Intel MPI** (`impi_rt 2021.16`), HDF5 built
  with Intel MPI, PT-Scotch, Boost, spdlog, pugixml. It does **not** depend on PETSc,
  SLEPc, ADIOS2, ParMETIS, KaHIP or SuperLU_dist, which the linux-64 build does
  (`petsc >=3.25.2,<3.26`, `slepc`, `libadios2`, `superlu_dist`, `kahip`, `parmetis`).
- The win-64 `fenics-dolfinx` depends on `vs2022_win-64`, conda-forge's activation
  package for the Visual Studio 2022 compiler. FFCx compiles every form to C at run time,
  so the native Windows engine needs the MSVC build tools on the user's machine
  (inference from the dependency; size and licence of the build tools *to measure*).
- Omphys solves through PETSc: `core/src/omphys/infrastructure/fenicsx/` (`backend.py`,
  `nonlinear.py`, `transient.py`, `coupled.py`, `eigen.py`, `nonlocal_terms.py`) and the
  solid module's formulation import `petsc4py` or `dolfinx.fem.petsc`; eigenvalue studies
  need SLEPc (ADR 0028); lossless high-order output needs ADIOS2 (`output.py`,
  `dolfinx.has_adios2`). **So the current Omphys engine cannot run on native Windows from
  conda-forge.** A non-PETSc serial backend (dolfinx assembles into its own CSR matrices,
  which SciPy can solve) would be new work across every solver path.

**Size of the engine** (measured: `HEAD` of every URL in `conda-lock.yml`, linux-64,
301 of 307 answered): **657 MB of packages to download**. The largest: `vtk-base` 89 MB,
`gcc_impl_linux-64` 86 MB (the compiler FFCx needs), `qt6-main` 65 MB (pulled by PyVista's
VTK), `occt` 27 MB, `viskores` 25 MB, `petsc` 25 MB. Installed size: *to measure* (the
how-to says "about 1 GB"). The official dolfinx image `dolfinx/dolfinx:v0.11.0` is
**1120 MB compressed** for amd64 and 1067 MB for arm64 (measured: Docker Hub API,
`/v2/repositories/dolfinx/dolfinx/tags/v0.11.0`). The FreeCAD 26.3 conda-forge environment
took **4.4 GB and 454 s** to create (measured, ADR 0021).

**Installer tools:**

- **conda `constructor`** builds `sh` (Linux, macOS), `pkg` (macOS, `pkgbuild`), `exe`
  (Windows, NSIS), `msi` (Windows, Briefcase and WiX, *experimental*) and, new, `docker`
  installers from a list of conda packages; supports `post_install` and `pre_uninstall`
  scripts, `extra_envs`, a licence page, Windows signing through `signtool` or
  `azuresigntool`, and macOS `productsign` plus notarization
  ([CONSTRUCT.md](https://github.com/conda/constructor/blob/main/CONSTRUCT.md)). Miniforge
  is built with it. NSIS installers are limited to 2 GiB after compression
  ([NSIS wiki](https://nsis.sourceforge.io/Failure_when_compiling_a_big_installer),
  [NSIS bug 1245](https://sourceforge.net/p/nsis/bugs/1245)).
- **pixi** manages conda and PyPI dependencies with a lock (`pixi.lock`) for several
  platforms in one file; **pixi-pack** packs a locked environment into a `.tar`, can
  build for another platform (e.g. win-64 from linux-64) and can make a self-extracting
  `environment.sh` or `environment.ps1` with `--create-executable`; only wheels, not
  source distributions, are packed
  ([pixi-pack](https://github.com/Quantco/pixi-pack)). ADR 0016 already lists pixi as
  "to revisit".
- **WSL custom distributions** (WSL ≥ 2.4.4): a distribution is a gzipped root-filesystem
  tar renamed `.wsl`, with `/etc/wsl-distribution.conf` (first-run script, default name,
  Start-menu shortcut and Windows Terminal profile). The user installs it with
  `wsl --install --from-file <file>.wsl` or by double-clicking it; a manifest URL can add
  it to `wsl --install <name>`, and the public list requires the distros mailing-list
  membership criteria. Microsoft documents exporting a Docker container as the source of
  the tar ([Build a custom distro](https://learn.microsoft.com/en-us/windows/wsl/build-custom-distro)).
- **FreeCAD Addon Manager** installs an add-on from its `package.xml`; Python
  dependencies of type `python` are installed with pip into
  `AdditionalPythonPackages/py<major><minor>` next to FreeCAD's `Mod` folder, for
  FreeCAD's own Python
  ([AddonManager](https://github.com/FreeCAD/AddonManager/blob/main/addonmanager_utilities.py),
  `get_pip_target_directory`; dependency types in `addonmanager_metadata.py`). It cannot
  install dolfinx, PETSc or MPI, and FreeCAD's Python (3.11 in 1.x) is older than
  Omphys's minimum (3.12, ADR 0016).
- **Docker Desktop** is free for personal use, education, non-commercial open source and
  businesses with fewer than 250 employees **and** less than US$10 million revenue; larger
  organisations and government need a paid plan
  ([Docker Desktop licence](https://docs.docker.com/subscription/desktop-license/)). On
  Windows it runs on WSL2 itself.

**Signing:**

- Windows: SignPath Foundation signs open source projects free of charge, verifying that
  the binary was built from the repository ([signpath.org](https://signpath.org/); the
  conditions are on its terms page, *to read before applying*). Azure Artifact Signing
  (formerly Trusted Signing) has a Basic tier with 5000 signatures a month; the price was
  not shown on the pricing page on 2026-12-09
  ([pricing](https://azure.microsoft.com/en-us/pricing/details/artifact-signing/));
  eligibility of an individual developer in Brazil *to confirm*.
- macOS: a signed and notarized `.pkg` needs the Apple Developer Program, **US$99 a year**
  ([Apple](https://developer.apple.com/programs/)). Without it, Gatekeeper blocks a
  downloaded `.pkg`; a `.sh` installer run from the terminal is not checked.
- A `.wsl` file is a tar: nothing to sign. It is installed by `wsl.exe`, which is signed
  by Microsoft.

**CI cost:** standard GitHub-hosted runners, Linux, Windows and macOS, are free for public
repositories ([GitHub Actions billing](https://docs.github.com/en/billing/concepts/product-billing/github-actions)).
A file attached to a GitHub release must be under 2 GiB
([About releases](https://docs.github.com/en/repositories/releasing-projects-on-github/about-releases)).

### Forces

- One developer: every artifact built at release time is one more thing to keep green.
- ADR 0016: the engine is pinned by a lock; whatever the user installs should be the
  locked environment CI tested, not a fresh solve.
- ADR 0007: a bundle that includes Gmsh is distributed under the GPL's terms for Gmsh,
  with its source.
- ADR 0021: the add-on never imports Omphys; it runs the engine as a subprocess, and
  Gmsh runs in the engine's environment, so FreeCAD needs no Gmsh of its own.
- FreeCAD users on Windows are the main audience of the workbench (ADR 0021, answer 5:
  WSL2 by default).

## Options

### A. conda `constructor` installer per platform

An `Omphys-<version>-<platform>` installer (`.sh` on Linux, `.sh` and `.pkg` on macOS)
holding the locked environment plus the Omphys packages from conda-forge (or from a
channel of our own until the conda-forge recipe exists). `post_install` writes the engine
file (section *Decision*, 3).

- *For:* the standard way to ship a conda environment (Miniforge); offline install;
  per-user, no administrator; signing and notarization built in; the same lock as CI;
  uninstaller on Windows.
- *Against:* on **Windows it would ship an engine that cannot solve** (no PETSc on
  win-64), so it does not answer the main question there. The installer is about the
  size of the download (≈ 0.66 GB for linux-64, *estimate*); macOS needs its own lock
  (`osx-arm64`, `osx-64`) and a macOS runner to build `.pkg`. Omphys must be a conda
  package (recipe), since constructor installs conda packages; a pip step in
  `post_install` would need network and would leave the lock.

### B. pixi (project or `pixi global`) and pixi-pack

Replace `environment.yml` + `conda-lock.yml` with a `pixi.toml` and a multi-platform
`pixi.lock`; users run `pixi global install omphys` (once on conda-forge) or unpack a
pixi-pack file.

- *For:* one lock for every platform, conda and PyPI together (Omphys could stay on PyPI
  only); pixi-pack can build every platform from Linux; a self-extracting
  `environment.ps1`/`.sh` is close to a one-file installer.
- *Against:* still no engine on native Windows; no GUI installer, no shortcut, no
  uninstaller; pixi is 0.x (ADR 0016); a user first installs pixi. A good tool for
  contributors and for reproducing runs, less so for an end user who clicks.

### C. Windows through WSL: a script that runs `setup-wsl.sh`

A PowerShell script (or MSIX/winget package wrapping it) that enables WSL
(`wsl --install --no-distribution`, administrator once, possibly a reboot), installs
Ubuntu, and runs `scripts/setup-wsl.sh` inside it.

- *For:* reuses what exists and is measured (ADR 0021: the FreeCAD smoke test passed in
  FreeCAD 1.1.4 on Windows with this engine).
- *Against:* not offline; downloads ≈ 0.66 GB of packages from conda-forge at install
  time (the lock avoids a solve, not the download) and depends on the Ubuntu release the
  Store gives (today 26.04); the user creates a Linux account first; the script needs a
  checkout of the repository (editable install) and runs the integration tests, which
  are developer steps; the result lives in the user's general-purpose Ubuntu, where other
  work can break it.

### D. Windows through WSL: an Omphys WSL distribution (`.wsl`)

Build, in CI, a small Linux root filesystem holding the locked environment and the
released Omphys packages, `omphys` and `gmsh` on the `PATH`, and
`/etc/wsl-distribution.conf` (default name `Omphys`, first-run script that creates the
user). Publish `Omphys-<version>.wsl` with the GitHub release. The user (or a small
installer, below) runs `wsl --install --from-file Omphys-<version>.wsl`.

- *For:* one file, offline, the exact tested environment, its own distribution
  (`wsl -d Omphys`) that the user's Ubuntu cannot break, Start-menu shortcut and terminal
  profile for free, nothing to sign. The same root filesystem can be the Docker image
  (option E): **one Linux artefact, two wrappers**. Updating is installing the new file.
- *Against:* WSL itself must be enabled once (administrator, maybe a reboot); needs WSL ≥
  2.4.4 (Windows 10/11 with the Store WSL); size ≈ 0.7–0.8 GB compressed (*estimate*:
  657 MB of packages plus a minimal base; to measure), under the 2 GiB release limit;
  a distribution image carries many GPL packages (licensing below); an update replaces the
  distribution, so user files must live on the Windows side (the add-on already works in
  FreeCAD's folder, seen as `/mnt/<drive>/…`).

### E. Docker image plus a launcher

Publish the image to `ghcr.io/janioanselmo/omphys:<version>` in CI; the add-on's
`docker` mode and a small `omphys` launcher script (`docker run --rm -v "$PWD":/work …`)
use it.

- *For:* the same on Windows, Linux and macOS; already supported by the add-on (with
  container names and *Abort*); the CI already builds the image.
- *Against:* Docker Desktop is a second large install on Windows and macOS, runs on WSL2
  anyway on Windows, and is **not free for organisations over 250 people or US$10 M**
  (Podman is free but less familiar); the official dolfinx image is 1.12 GB compressed
  and not built from our lock; MPI inside a container on macOS runs in a VM. Good as the
  documented alternative and for servers and CI, not as the default for a FreeCAD user.

### F. FreeCAD Addon Manager only

Let the add-on install the engine.

- *Against:* the Addon Manager installs pip packages for FreeCAD's Python only; dolfinx,
  PETSc and MPI are not pip packages, and FreeCAD's Python (3.11 in 1.x) is older than
  Omphys's minimum. The add-on can at most **detect** an engine and **guide** the user
  (a *Check engine* button, ADR 0021, plus links to the installer). It stays how the
  add-on itself is installed.

### G. Native Windows engine through conda-forge

- *Today:* dolfinx 0.11 exists for win-64, but without PETSc, SLEPc and ADIOS2, with
  Intel MPI, and needs the MSVC build tools for FFCx. Omphys's solvers need PETSc, so this
  is **not available for v1.0** without a new non-PETSc backend (serial, SciPy or
  dolfinx's own CSR) for every study, nonlinear, coupled and eigenvalue path, plus a
  compiler on the user's machine. Revisit when PETSc and petsc4py reach win-64 on
  conda-forge.
- *A partial use now:* the core, Gmsh and FreeCAD all exist on win-64, so
  `omphys validate` and the add-on's translator could run natively with only the solve
  going through WSL; that is the current split already.

### Comparison

| | A constructor | B pixi | C WSL script | D WSL `.wsl` | E Docker | G native Win |
| --- | --- | --- | --- | --- | --- | --- |
| Windows engine solves | no | no | yes | yes | yes | no (no PETSc) |
| Linux / macOS | yes | yes | – | – | yes (VM on macOS) | – |
| Offline install | yes | yes (pack) | no | yes | after pull | – |
| Administrator | no | no | once (WSL) | once (WSL) | yes (Docker) | – |
| Size (download) | ≈ 0.66 GB *est.* | ≈ 0.66 GB *est.* | ≈ 0.66 GB at install | ≈ 0.7–0.8 GB *est.* | 1.12 GB (dolfinx image) | – |
| Same lock as CI | yes (per-platform lock) | yes | yes | yes | if rebuilt from the lock | – |
| Signing | `pkg`: Apple US$99/yr; `exe`: SignPath or Azure | none | the `.ps1` (optional) | none (tar) | image provenance (optional) | – |
| Licence work (GPL) | Gmsh source | Gmsh source | none (user downloads) | whole image | whole image | – |
| CI cost (public repo) | free runners; Linux + macOS jobs per release | free | none | free; one Linux job | free; one Linux job | – |

## Decision

### 1. One Linux artefact, built at release time from the lock

`release.yml` gains a job, after the PyPI upload, that builds a root filesystem from a
minimal base with micromamba and `conda-lock.yml` (exact packages, ADR 0016) plus the
**released** Omphys wheels (not editable), with `omphys` and `gmsh` on the `PATH`. From
it:

- **`ghcr.io/janioanselmo/omphys:<version>`** (OCI image; replaces the image built from
  `dolfinx:stable`, so Docker users get the tested lock too);
- **`Omphys-<version>.wsl`** (the same tree, exported, with `/etc/wsl.conf`,
  `/etc/wsl-distribution.conf` and a first-run script), attached to the GitHub release.

The integration tests run inside the built image before anything is published.

### 2. Windows (first): option D, with a small installer

- `Install-Omphys.ps1`, attached to the release and shown in the README, does in order:
  check Windows and WSL (`wsl --version` ≥ 2.4.4; if WSL is missing, run
  `wsl --install --no-distribution`, which asks for administrator rights once and may
  need a reboot, then resume); download and verify (SHA-256) the `.wsl`; run
  `wsl --install --from-file Omphys-<version>.wsl --name Omphys`; write the engine file
  (3); print the next step (install the add-on from the Addon Manager). Running it again
  updates (user files live on the Windows side, so nothing inside the distribution is kept).
- Docker (option E) stays the documented alternative (ADR 0021, answer 5).
- `scripts/setup-wsl.sh` stays the **developer** path (editable install, tests).
- Native Windows (option G) is recorded as blocked by PETSc on win-64 and revisited each
  dolfinx release (ADR 0016's planned upgrade).

### 3. How the FreeCAD add-on finds the engine

What has to be true, and who makes it true:

1. **An engine file** written by every installer: `%APPDATA%\Omphys\engine.json` on
   Windows, `~/.config/omphys/engine.json` on Linux, `~/Library/Application
   Support/Omphys/engine.json` on macOS, with `mode` (`wsl`, `native` or `docker`), the
   Omphys version, and the absolute paths or names (`wsl_distribution`, `omphys`,
   `gmsh`, `docker_image`). The add-on reads it when FreeCAD's own preferences are empty;
   preferences still win.
2. **Absolute paths in `native` mode.** FreeCAD started from a desktop shortcut or
   Finder does not inherit the shell's `PATH`, so `native` must use the paths in the
   engine file (`<prefix>/bin/omphys`, `<prefix>/bin/gmsh`), not the names.
3. **A `wsl` mode without micromamba** for the Omphys distribution: `wsl.exe -d Omphys
   --cd <folder> -- omphys …`. The present command (`micromamba run -r ~/micromamba -n
   omphys`) stays for the developer setup.
4. **A version check.** *Check engine* runs `omphys --version` and `omphys modules`, and
   warns when the add-on's `package.xml` version and the engine's differ in minor
   version (the YAML schema and the add-on's translator move together).
5. **Paths visible to the engine.** The working folder must be on a Windows drive
   (`/mnt/<drive>`) or a WSL UNC path (already translated by `windows_to_wsl`).

### 4. Linux and macOS: option A, after Omphys is on conda-forge

- Submit `omphys` and the modules to conda-forge (`make-a-release.md`, step 4, from
  "optional" to "required before v1.0"). Then `conda install -c conda-forge omphys-heat`
  (or `pixi global install`) is already one command for anyone with conda.
- Build with `constructor` an `Omphys-<version>-Linux-x86_64.sh` and
  `Omphys-<version>-MacOSX-arm64.sh` (and `.pkg` if the author pays for Apple signing),
  per-user, from per-platform locks; `post_install` writes the engine file. The lock gains
  `osx-arm64` (and `osx-64` while conda-forge builds it).
- FreeCAD stays a separate install (AppImage, `.dmg`, Flatpak or conda-forge); the add-on
  reaches the engine as a subprocess, so their Python versions never meet.

### 5. Licensing (ADR 0007)

- Every distributed bundle (the `.wsl`, the image, the constructor installers) includes
  Gmsh (GPL-2.0-or-later) and, in the `.wsl` and the image, a Linux userland with many
  GPL packages. For each release, publish next to the artefacts a **licence inventory**
  (every package, version and licence, generated from the conda metadata and the base
  system's package list) and a **source offer**: the exact source archives, or links to
  the pinned conda-forge feedstocks and upstream tarballs, kept for as long as the
  artefact is distributed. Omphys's own code stays BSD-3-Clause; the add-on is
  BSD-3-Clause and runs the engine as a separate process (ADR 0021). This is not legal
  advice.
- The constructor installer shows `LICENSE` plus the inventory on its licence page.

### 6. Updates

- `.wsl`: run `Install-Omphys.ps1` again (it replaces the `Omphys` distribution after
  asking); the first-run script warns that files inside the distribution are not kept.
- Image: new tag; the add-on's preference names the tag (or the engine file does).
- constructor: a new installer into a new prefix, or `conda update` inside it.
- Add-on: the Addon Manager; its minor version follows Omphys's.

### 7. Order of work

1. Engine file and the add-on changes (3), with tests (no installer needed).
2. Lock-based image in `release.yml` and publishing to GHCR.
3. `.wsl` export and `Install-Omphys.ps1`; first test on a clean Windows 11 machine
   (size, time, reboot).
4. conda-forge recipes.
5. constructor `.sh` (Linux, macOS), then `.pkg` if signing is decided.

## Alternatives considered

- **constructor `.exe` on Windows (option A):** would install an engine that cannot
  solve (no PETSc on win-64) or would need a non-PETSc backend first.
- **Running `setup-wsl.sh` from an installer (option C):** online, slow and fragile on
  the user's own Ubuntu; kept for developers.
- **Docker as the Windows default (option E):** a second large program, licence limits
  for larger organisations, and WSL2 underneath anyway.
- **pixi for end users (option B):** no GUI installer or uninstaller, and no native
  Windows engine either; worth revisiting for contributors (ADR 0016).
- **An own native Windows backend without PETSc (option G):** too large for v1.0 for one
  developer; it would also need the MSVC build tools on every machine for FFCx.

## Consequences

- Windows users install WSL once (administrator, maybe a reboot) and then one file; the
  FreeCAD add-on finds the engine without typing paths.
- The release workflow grows: one Linux image (pushed to GHCR and exported to `.wsl`),
  later the constructor jobs; all on free runners, but each release takes longer (*to
  measure*) and each artefact is one more thing to keep working.
- Every bundle needs a licence inventory and a source offer per release.
- The add-on gains an engine file and a `wsl` mode without micromamba; the developer
  setup is unchanged.
- Native Windows remains blocked by PETSc; checked at each dolfinx upgrade.

## To measure before accepting

- Installed size and download size of the `.wsl` and of the lock-based image.
- Time to build the artefacts in CI and to install on a clean Windows 11 machine.
- Whether `wsl --install --no-distribution` needs a reboot on Windows 11 Home and 10.
- An osx-arm64 lock of the same environment (all packages exist for osx-arm64 per the
  table above; the solve itself not yet run).

## Author's answers (Jânio, 2026-12-09)

*"Aceito as sugestões da ADR 0030, pode seguir"*. Where the questions below carried no
explicit suggestion (2, 5, 6 and 7), the main session proposed the cheapest option that keeps
v1.0 compliant, and the author confirmed them (Jânio, 2026-12-09: *"Concordo com as
escolhas, pode seguir"*).

1. **Windows default:** yes, the `.wsl` distribution with `Install-Omphys.ps1`; Docker the
   alternative; `setup-wsl.sh` for developers.
2. **Name:** one distribution named `Omphys`, replaced on update (as in Decision 2).
3. **Docker image:** yes, built from the lock and published to GHCR.
4. **conda-forge:** required before v1.0.
   **Amended (Jânio, 2026-12-12: *"v1.0.0 amanhã, conda-forge e arXiv depois"*):** v1.0.0
   ships on PyPI, GitHub and Zenodo without waiting for the conda-forge review
   (`staged-recipes#36094`); the conda-forge packages follow in a later release.
5. **macOS signing:** no paid programme for v1.0; ship the `.sh` installer only.
6. **Windows signing:** apply to SignPath Foundation (free); until it is granted, the
   script ships unsigned with its SHA-256 published in the release notes.
7. **Licence compliance:** a licence inventory with each release plus links to the pinned
   sources and a written offer of the source archives (GPL-2.0 §3(b)), kept for as long
   as the artefact is distributed.
8. **Native Windows:** accepted that the solver needs WSL for v1.0; revisit when PETSc
   reaches win-64 on conda-forge.
9. **FreeCAD:** separate install; no bundle.

## Open questions for the author

1. **Windows default:** the Omphys WSL distribution (`.wsl` plus `Install-Omphys.ps1`) as
   the one-step path for v1.0, with Docker as the alternative and `setup-wsl.sh` for
   developers?
2. **Distribution name and data:** register it as `Omphys` (one per machine, replaced on
   update), or versioned (`Omphys-1.0`, side by side)?
3. **Docker image:** build our own image from the lock and publish it to GHCR (replacing
   the one based on `dolfinx:stable`), as proposed?
4. **conda-forge:** move the recipe from "later, optional" to "required before v1.0", so
   that Linux and macOS have `conda install omphys-heat` and constructor can use it?
5. **macOS signing:** pay the Apple Developer Program (US$99 a year) for a signed and
   notarized `.pkg`, or ship only the `.sh` installer for macOS in v1.0?
6. **Windows signing:** sign `Install-Omphys.ps1` (and any later `.exe`) through SignPath
   Foundation (free for open source, application needed), or leave it unsigned for v1.0
   (users see SmartScreen or must allow the script)?
7. **Licence compliance:** publish the licence inventory and the source archives of the
   GPL packages with each release (more storage, simplest compliance), or links to the
   pinned upstream sources (lighter, depends on third parties keeping them)?
8. **Native Windows:** accept that the solver needs WSL on Windows for v1.0, and revisit
   only when PETSc reaches win-64 on conda-forge, rather than writing a non-PETSc backend?
9. **FreeCAD inside the bundle:** keep FreeCAD a separate install (proposed), or also
   offer a "FreeCAD + Omphys" bundle on Linux and macOS (one conda environment, 4.4 GB
   measured for FreeCAD alone)?

## Note (2026-12-11): the Linux constructor installer (order of work, item 5)

Built before the conda-forge recipes are accepted (Decision 4 put it after them), from the
same inputs as the engine image (Decision 1), so that Linux users get one file now:

- **Conda packages:** `conda-lock.yml` turned into an explicit list (`@EXPLICIT`, URL and
  MD5 of each file; `installer/constructor/make_construct.py`) and given to constructor as
  `environment_file`: nothing is solved, the installer holds the lock CI tests.
- **Omphys packages (the case Option A left open):** neither a pip step that downloads at
  install time (the *Against* of Option A: network, outside the lock) nor locally built
  conda packages. The release's wheels and the PyPI dependencies pinned with their hashes
  in `uv.lock` (`docker/export-requirements.sh`) are **bundled in the installer** as extra
  files and installed by `post_install.sh` with `pip --no-index --no-deps`: offline, and
  exactly the set the engine image installs, so the image, the `.wsl` and the installer
  hold the same packages. Locally built conda packages (rattler-build from
  `packaging/conda-forge/`) were set aside: they would need conda packages of the PyPI
  dependencies too (`pint`, `pydantic`, `typer`... are not in the lock), i.e. a solve
  outside the lock, and a second build path to keep green. Cost: conda does not know the
  pip-installed packages (`conda update` inside the prefix does not update Omphys; updating
  is a new installer, Decision 6). When the recipes are on conda-forge, the wheels give way
  to the conda packages in the explicit list and `post_install` keeps only the engine file.
- **Licence page:** `LICENSE` followed by the licence inventory of a scratch environment
  built from the same lock and wheels (`docker/licence_inventory.py --installer linux-64`);
  the inventory is also installed as `<prefix>/share/omphys/licences.md` and attached to the
  release, and `post_install` copies the conda packages' licence texts to
  `<prefix>/share/licenses/conda/`.
- **Launchers and engine file:** `<prefix>/bin/omphys` run with a bare `PATH` (FreeCAD from a
  menu) cannot compile forms: the Python's `CC` is `gcc`, found on the `PATH`.
  `post_install` writes `<prefix>/launchers/{omphys,gmsh,mpirun,mpiexec,python}`, which
  activate the environment (`PATH`, `CONDA_PREFIX`, `activate.d`) first, and the engine file
  (`omphys engine-file write --mode native`) points to them (Decision 3, item 2).
- **Prefix:** per user, `~/omphys-<version>` by default; conda refuses spaces in a prefix on
  Linux and macOS.
- **CI:** `.github/workflows/installer.yml` (pull requests that touch it; `release.yml` with
  the release's wheels): build, batch install (`-b -p`) into a new prefix with a separate
  `HOME`, then from `env -i` with `PATH=/usr/bin:/bin`: the engine file's contents,
  `omphys --version`, `gmsh --version`, `omphys modules`, and `examples/thermal/heated_plate`
  solved with 1 and 2 MPI processes. `release.yml` attaches the installer and its inventory
  after the `.wsl` and appends their SHA-256 to `Omphys-<version>-SHA256SUMS.txt`; the
  installer job does not gate the PyPI upload (the image does).
- **Measured** (2026-12-11, 0.1.0 wheels, WSL Ubuntu 26.04, constructor 3.17.3): installer
  **730 MB** (the *≈ 0.66 GB* estimate of Option A); batch install **64 s**; installed size
  **3.3 GB**; `examples/thermal/heated_plate` solved through the launcher from `env -i` in
  5 s (322.011 K, 2000 W/m, as its README). CI numbers in the run summary of `installer.yml`.
- **macOS: not built.** `conda-lock.yml` covers `linux-64` only (`metadata.platforms`), and
  the installer is built from the lock. Next: add `osx-arm64` (and `osx-64` while
  conda-forge builds it) to the lock (*To measure*), then run the same job on a macOS runner
  for `Omphys-<version>-MacOSX-arm64.sh`. No `.pkg` (answer 5: no Apple signing for v1.0).

## Note (2026-12-26): the macOS installer

- **Lock:** `conda-lock.yml` also covers `osx-arm64` (274 packages, solved without conflicts; the
  linux-64 entries did not change). dolfinx, PETSc, SLEPc, MPICH, HDF5 and Gmsh have the same
  version on both. No `osx-64`: Apple sells no Intel Mac any more, and GitHub's runners for them
  are being retired.
- **Installer:** `Omphys-<version>-MacOSX-arm64.sh`, from the same script and workflow, on a
  `macos-15` runner, installed and tried there. FFCx needs Apple's command line tools (headers).
- **Release:** a separate job; if it fails, the rest of the release goes on.

## Note (2026-12-26): an `.exe` for the GUI, not for the engine

The `constructor` `.exe` set aside above would have installed an engine that cannot solve. The one
that now exists, `Omphys-GUI-<version>-Windows-x86_64.exe`, has the desktop interface only: the engine
is still installed in WSL by `Install-Omphys.ps1`. It follows sections 5 and 6 (licence inventory,
source offer, a folder per version) and is unsigned for now (answer 6): its SHA-256 goes into the
release notes. Details in the note of the same date in
[ADR 0036](0036-own-graphical-interface.md).
