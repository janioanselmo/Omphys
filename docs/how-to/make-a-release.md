# Make a release

The policy is ADR 0016, section 6: a tag `vX.Y.Z` on `main` builds `omphys` and the
official modules, publishes them to PyPI with Trusted Publishing (no stored token;
attestations on) and leaves a **draft** of the GitHub release with every file attached. The author signs
the list of the installers and publishes the draft with a command
([ADR 0074](../adr/0074-updates-of-the-installed-program.md)); Zenodo then mints a DOI from the release. Before
the PyPI upload, the same workflow builds the engine image from `conda-lock.yml` and the wheels about to be
released, and the installers, and tests them; after PyPI it pushes that image to GHCR (ADR 0030, Decisions 1 and 2).

## What is released

Every package listed in `PACKAGES` in `scripts/release.py`, all with **one version**
(lockstep): one tag releases them together. Each package requires the
others from its own version on, up to the next release that may break compatibility:
`omphys>=1.1,<2` in 1.1.0 and `omphys>=1.1.2,<2` in 1.1.2 (in 0.x a minor release may break it),
since it may use what they gained in that very release. Its manifest declares the same range as
`core_compatibility`. `bump` writes the ranges; `check --tag`, the first step of the release
workflow, refuses a tag whose ranges are older. A candidate, `2.0.0rc1`, goes the same way and is offered to nobody:
[Publish a candidate](maintain-and-update.md#publish-a-candidate).

| Folder | PyPI name |
| --- | --- |
| `core` | `omphys` |
| `modules/heat` | `omphys-heat` |
| `modules/electric` | `omphys-electric` |
| `modules/solid` | `omphys-solid` |
| `modules/species` | `omphys-species` |
| `modules/pde` | `omphys-pde` |
| `modules/multiphysics` | `omphys-multiphysics` |
| `modules/bio` | `omphys-bio` (from 1.0.0) |
| `modules/flow` | `omphys-flow` (from 1.1.0) |
| `modules/battery` | `omphys-battery`, a preview (from 1.3.0) |
| `modules/chemistry` | `omphys-chemistry`, a preview (from 1.3.0) |
| `modules/cosim` | `omphys-cosim`, a preview (from 1.3.0) |
| `runner` | `omphys-runner` (from 1.0.0) |
| `gui` | `omphys-gui`, a preview (`Development Status :: 3 - Alpha`) until milestone M2 of ADR 0036 (from 1.1.0) |

Besides the PyPI packages, each release publishes (`.github/workflows/image.yml`, called by
`release.yml`):

| Artefact | Where | What |
| --- | --- | --- |
| `ghcr.io/janioanselmo/omphys:X.Y.Z` and `:latest` | GHCR | `docker/Dockerfile`: Debian 13 slim, the exact `conda-lock.yml` environment in `/opt/omphys`, the released wheels except the desktop GUI (`omphys-gui`, and Qt with it), user `omphys`; `:latest` only for a final `X.Y.Z` |
| `Omphys-X.Y.Z.wsl` | release asset | the same tree plus `/etc/wsl.conf`, `/etc/wsl-distribution.conf` and a first-run script; `wsl --install --from-file Omphys-X.Y.Z.wsl` |
| `Omphys-X.Y.Z-licences.md` | release asset | licence inventory: conda packages, pip packages, Debian packages (ADR 0030, section 5) |
| `Omphys-X.Y.Z-SHA256SUMS.txt` | release asset | SHA-256 of the two files above |
| `Install-Omphys.ps1` | release asset | the Windows installer from the tag, unsigned for now; its SHA-256 goes into the release notes |
| `Omphys-X.Y.Z-Linux-x86_64.sh` | release asset | Linux installer (conda constructor, `installer.yml`): the same lock plus the released wheels, the GUI included, installed offline into a new prefix; writes the engine file ([how-to](install-on-linux.md)) |
| `Omphys-X.Y.Z-Linux-x86_64-licences.md` | release asset | licence inventory of the Linux installer (also on its licence page); both files' SHA-256 are added to `Omphys-X.Y.Z-SHA256SUMS.txt` |
| `Omphys-GUI-X.Y.Z-Windows-x86_64.exe` and `-licences.md` | release assets | Windows installer of the interface (`installer-windows.yml`), unsigned for now, without the engine; their SHA-256 go into the same file, and that of the `.exe` into the notes ([how-to](use-on-windows.md#install-the-desktop-interface)) |

The order of the jobs, what can be undone and what to do when one fails are in
[What happens after the tag](maintain-and-update.md#what-happens-after-the-tag). A failing image test or
installer blocks the PyPI upload, so nothing is published; the `ghcr` job pushes the very image that was
tested.

The FreeCAD add-on (`integrations/freecad_workbench`) is never published to PyPI (ADR 0021);
it is distributed through FreeCAD's Addon Manager. It carries the packages' version in
`package.xml`, its `pyproject.toml` and `omphys_freecad.__version__`: `bump` writes all three
and `check` fails if they differ, since *Check Omphys engine* warns when the add-on and the
engine differ in major.minor. `package.xml` names the branch `stable`, which holds the last published final
version: step 8 of [Releasing](#releasing) moves it, and a candidate never does. FreeCAD's index of add-ons names a
branch of its own (`git_ref`), so the add-on is to be listed there with `stable` too.

`uv run python scripts/release.py check` lists every problem that would break a release:
versions that differ, internal pins or manifests out of step, missing metadata, a `LICENSE`
that is not a copy of the repository's, README links that would be broken on PyPI, and a
workspace member that is neither released nor marked `Private :: Do Not Upload`. It runs in
the unit tests and in CI, which also builds every package and runs `twine check` on each PR.

### Adding a module to the release

1. Make it a uv workspace member (root `pyproject.toml`).
2. Add its folder to `PACKAGES` in `scripts/release.py`.
3. Give it the same metadata as the others (copy `modules/heat/pyproject.toml`: license
   files, classifiers, URLs), a copy of `LICENSE` in its folder, and the shared version.
4. On PyPI, add a pending trusted publisher for its name (below), **before** the next tag:
   without it the whole upload fails at that package.
5. Create its GitHub environment `pypi-<name>` with the same protection rules as the others
   (one-time setup, step 2) and add a line for it to the matrix of the `pypi` job in
   `.github/workflows/release.yml`; add a conda-forge recipe in `packaging/conda-forge/`.

### Previews

`omphys-gui` and `omphys-flow` are on PyPI since 1.1.0 (2026-12-24); `omphys-battery`,
`omphys-chemistry` and `omphys-cosim` join in 1.3.0, their publishers and environments
already created. Their conda-forge recipes are still to be submitted.
Their version is the shared one (lockstep), `X.Y.Z` like the others; the classifier and the
README say that they are previews, not the version number. A PEP 440 pre-release of one
package alone (`1.1.0a1`) would need a tag of its own and a release series of its own, which
`release.py` does not have (one tag, one `X.Y.Z`).

The programs that the last three work with are never bundled. PyBaMM (with CasADi and KLU, LGPL)
and Cantera are extras, `omphys-battery[pybamm]` and `omphys-chemistry[cantera]`; preCICE (LGPL) comes
from conda-forge (ADRs 0053, 0064, 0065). The image and the installers hold the three modules
without them, and `image.yml` checks it. The tests that need them run in `battery.yml` and
`cosimulation.yml`, and in the part `rest` of `ci.yml` for Cantera.

A module that is not ready (now `omphys-rf`) stays out: marked `Private :: Do Not Upload`, not in `PACKAGES` and named in
`NOT_IN_IMAGE` of `image.yml`, it is not built or uploaded and needs no publisher until it joins.

## One-time setup (before the first release)

These steps need the author's accounts; nothing in the repository can do them.

1. **PyPI, one pending trusted publisher per package.** Sign in at <https://pypi.org>, open
   *Your account → Publishing → Add a new pending publisher → GitHub*, and fill in, once
   for each name in the table above:

   | Field | Value |
   | --- | --- |
   | PyPI Project Name | `omphys` (then `omphys-heat`, `omphys-electric`, ...) |
   | Owner | `janioanselmo` |
   | Repository name | `Omphys` |
   | Workflow name | `release.yml` |
   | Environment name | `pypi` for `omphys`; `pypi-<name>` for the others (`pypi-omphys-heat`, ...) |

   PyPI accepts a pending publisher for only one project per repository, workflow and
   environment, so each package has its own environment (the `pypi` job of `release.yml`
   runs one job per package). A pending publisher does not reserve the name: until the first upload, anyone can take
   it. Make the first release soon after.
2. **GitHub environments `pypi` and `pypi-<name>`** (one per package, as in the matrix of
   the `pypi` job). *Settings → Environments → New environment*; under
   *Deployment protection rules*, tick *Required reviewers* and add yourself; under
   *Deployment branches and tags*, allow only tags matching `v*.*.*`. A tag then publishes
   only after you approve the run.
3. **Zenodo.** Sign in at <https://zenodo.org> with GitHub, open *GitHub* in the account
   menu, *Sync now*, and switch `janioanselmo/Omphys` on. Every GitHub release from then on
   is archived and gets a DOI; `.zenodo.json` gives the title, author, license and keywords.
4. **GHCR package visibility.** The first release creates the package
   `ghcr.io/janioanselmo/omphys` (pushed with the workflow's `GITHUB_TOKEN`, linked to the
   repository by the image's `org.opencontainers.image.source` label). Packages of a personal
   account start **private**: after the first release open *Your profile → Packages →
   omphys → Package settings*, set *Change visibility* to **Public** and check that the
   repository `Omphys` has *Write* access under *Manage Actions access*.
5. **conda-forge (after v1.0; ADR 0030, answer 4 as amended on 2026-12-12).** Once 1.0.0 is
   on PyPI, submit the recipes in `packaging/conda-forge/` (one per package, rattler-build v1
   format) to `conda-forge/staged-recipes`, all in one pull request, after filling their
   `sha256` with `packaging/conda-forge/update_sha.py`. Step by step:
   `packaging/conda-forge/README.md`. A user then gets the core, the modules and dolfinx
   from one channel (`conda install -c conda-forge omphys-heat`), and the Linux and macOS
   installers (ADR 0030, Decision 4) can be built.

## Before a release: try the engine image

Pull requests that touch `docker/`, `conda-lock.yml`, `uv.lock` or `image.yml` build and test
the image without pushing it; *Actions → Engine image → Run workflow* does the same on any
branch. The run's summary gives the build time, the image size and the size of the `.wsl`;
the run artifact `engine-assets` (kept 7 days) holds `Omphys-dev-<sha>.wsl`, its SHA-256 and
the licence inventory, to try the distribution on Windows before tagging
(`wsl --install --from-file Omphys-dev-<sha>.wsl`; WSL 2.4.4 or later).

Pull requests that touch `installer/constructor/`, `conda-lock.yml`, `uv.lock` or
`installer.yml` build the Linux installer, install it in batch mode and solve an example with
it (*Actions → Linux installer → Run workflow* on any branch); the run artifact
`installer-linux` holds `Omphys-dev-<sha>-Linux-x86_64.sh`, its inventory and SHA-256, and
the summary gives the build time, the installer size, the install time and the installed
size ([Install on Linux](install-on-linux.md)).

`installer-windows.yml` (*Windows installer*) does the same for the interface on Windows: it installs
the `.exe` silently in a folder with a space and accents, checks the packages, opens the window with no
display and from the Start menu, uninstalls it and lists what is left. The artifact is `installer-windows`.

On a pull request, its jobs *Update to the next version* also build the next version and update to it with the button,
the installers and WSL, from a server and with a key made for the test: once to the end, once for each
kind of refusal, and with the window killed at each step (`installer/windows/tests/smoke_versions.py`).

Locally, from the repository root (about 10 GB of disk while building):

```bash
docker build -f docker/Dockerfile -t omphys .                 # wheels built from the checkout
docker run --rm -v "$PWD":/src:ro -w /src omphys python -m pytest -m integration -q -p no:cacheprovider
```

## Releasing

1. On a branch from `main`, set the version everywhere and check:

   ```bash
   uv run python scripts/release.py bump X.Y.Z     # packages, pins, manifests, add-on, CITATION.cff
   uv run --no-project python packaging/conda-forge/update_sha.py --no-fetch  # recipes
   uv lock
   uv run python scripts/release.py check
   uv run python scripts/release.py build "$TMPDIR/dist"   # any folder outside the repository
   uvx twine check --strict "$TMPDIR"/dist/*
   ```

   (For 0.1.0 the versions were already set; 1.0.0 was bumped this way.)
2. In `CHANGELOG.md`, rename `## [Unreleased]` to `## [X.Y.Z] - YYYY-MM-DD` (the date of
   the tag), add a new empty `## [Unreleased]` above it and update the links at the bottom.
   In `CITATION.cff`, add `date-released: "YYYY-MM-DD"`.
3. Open the PR, wait for CI and merge it.
4. Tag the merge commit on `main` and push the tag:

   ```bash
   git switch main && git pull
   git tag -a vX.Y.Z -m "Omphys vX.Y.Z"
   git push origin vX.Y.Z
   ```

5. In *Actions → Release*, approve the `pypi` deployments when it asks, within a day: it does so after the
   image and the installers were built and tested and the draft was made.
6. When the whole run has ended well, read the notes of the draft and publish it with
   `scripts/sign_release.py publish`: [Sign and publish](maintain-and-update.md#sign-and-publish). Only then does
   the version appear on GitHub and on Zenodo. The Windows installers are not signed until SignPath Foundation
   grants signing (ADR 0030, answer 6; [code signing policy](../code-signing-policy.md)). Before tagging, try the
   engine script on Windows with the `engine-assets` artifact of the *Engine image* workflow:
   `.\Install-Omphys.ps1 -WslFile .\Omphys-dev-<sha>.wsl -WhatIf`, then without `-WhatIf` on a machine where
   replacing its Omphys engine is fine (or with `-KeepOld`).
7. Afterwards: put the version in `PUBLISHED` (`docs/_ext/official_site.py`), which the buttons of the
   [download page](https://janioanselmo.github.io/Omphys/download.html) use, by a pull request of its own: before
   the release is out, they would lead to files that do not exist (not for a candidate). In the same one, put the
   version and the SHA-256 of its `.exe` in the line `from:` of `.github/workflows/installer-windows.yml`. The Zenodo DOI appears on the Zenodo record a few minutes later. Add its
   badge to the README and `doi:` to `CITATION.cff` (the concept DOI, which always points to
   the latest version), and check `pip install omphys-heat` in a clean environment and
   `docker run --rm ghcr.io/janioanselmo/omphys:X.Y.Z omphys modules`. Fill the conda-forge
   recipes' checksums (`uv run --no-project python packaging/conda-forge/update_sha.py`)
   and open a PR with them; for 1.0.0, then submit them to staged-recipes (one-time
   setup, step 5); later, the conda-forge bot opens the version bumps on the feedstocks.
8. Move `stable`, the branch of the FreeCAD add-on, to the version just published. **Only for a final version**
   (`vX.Y.Z`), and only after step 6: for a candidate (`vX.Y.ZrcN`) skip this step.

   ```bash
   git fetch origin --tags
   git push origin "vX.Y.Z^{commit}:refs/heads/stable"
   ```

   Without `--force`, Git refuses to take the branch back or aside. If it does refuse, the version does not
   descend from the last one: a correction of an older series, after a newer one is out, leaves `stable` where it is.
   Nobody commits to this branch.

If the workflow fails before publishing, fix the problem on `main`, delete the tag
(`git push origin :refs/tags/vX.Y.Z` and `git tag -d vX.Y.Z`) and tag again. Once a file is
on PyPI, its version can never be uploaded again: fix forward with `X.Y.Z+1`.
