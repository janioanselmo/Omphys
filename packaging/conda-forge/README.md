# conda-forge recipes

Recipes for [conda-forge](https://conda-forge.org) of `omphys` and every module released to
PyPI (`PACKAGES` in `scripts/release.py`), one folder per package:

| Folder | conda-forge package | Runs on top of |
| --- | --- | --- |
| `omphys/` | `omphys` | the FEM stack: `fenics-dolfinx` 0.11, `petsc4py`, `slepc4py`, `mpi4py`, `python-gmsh`, `numpy`, `threadpoolctl`, and `dolfinx_mpc` 0.11 on Linux and macOS (as in `environment.yml`) |
| `omphys-heat/` | `omphys-heat` | `omphys`, `numpy` |
| `omphys-electric/` | `omphys-electric` | `omphys` |
| `omphys-solid/` | `omphys-solid` | `omphys` |
| `omphys-species/` | `omphys-species` | `omphys` |
| `omphys-pde/` | `omphys-pde` | `omphys` |
| `omphys-multiphysics/` | `omphys-multiphysics` | `omphys`, `omphys-heat`, `omphys-electric`, `omphys-solid` |
| `omphys-bio/` | `omphys-bio` | `omphys`, `omphys-heat` (on PyPI from 1.0.0) |
| `omphys-flow/` | `omphys-flow` | `omphys` (a preview; submit after its first PyPI release) |
| `omphys-battery/` | `omphys-battery` | `omphys`, `omphys-heat`; PyBaMM is optional and comes from PyPI, since conda-forge's is older than the range the module accepts (a preview; submit after its first PyPI release) |
| `omphys-chemistry/` | `omphys-chemistry` | `omphys`, `omphys-heat`, `omphys-species`, `pyyaml`, `typer`; `cantera` is optional (a preview; submit after its first PyPI release) |
| `omphys-cosim/` | `omphys-cosim` | `omphys`; `precice` and `pyprecice` are optional (a preview; submit after its first PyPI release) |
| `omphys-runner/` | `omphys-runner` | none (standard library only; on PyPI from 1.0.0) |
| `omphys-gui/` | `omphys-gui` | `omphys`, `omphys-runner`, `pyside6`, `pyvista`, `pyvistaqt`, `python-gmsh`, `matplotlib`, `ruamel.yaml`, `pint` (a preview, ADR 0036; submit after its first PyPI release) |

After 1.0.0 (ADR 0030, Decision 4 and answer 4 as amended on 2026-12-12): with them,
`conda install -c conda-forge omphys-heat` (or `pixi global install omphys-heat`) brings the
core, the module and dolfinx from one channel, and the Linux and macOS installers
(`constructor`) can be built from conda-forge alone.

## The recipes

- Format: `recipe.yaml`, the v1 format of [rattler-build](https://rattler-build.prefix.dev/)
  (CEP 13), which conda-forge accepts in staged-recipes and feedstocks
  ([adding packages](https://conda-forge.org/docs/maintainer/adding_pkgs/),
  [v1 recipe support](https://conda-forge.org/blog/2025/02/27/conda-forge-v1-recipe-support/)).
- `noarch: python`, following conda-forge's
  [pure Python template](https://conda-forge.org/docs/maintainer/example_recipes/pure-python/):
  host `python ${{ python_min }}.*`, run `python >=${{ python_min }}`, tests at
  `python_min` and at the newest Python. `python_min` is set to `3.12` in each recipe's
  `context`, because the packages require Python ≥ 3.12 (pyproject `requires-python`),
  above conda-forge's global minimum; drop the override if conda-forge's minimum reaches it.
- Source: the sdist on PyPI, so the conda package is built from the same file as the PyPI
  release. The `sha256` is that of the sdist on PyPI, filled by `update_sha.py` (64 zeros
  only between a version bump and its release).
- Run requirements: the package's `dependencies` from `pyproject.toml`, written as conda
  specs (`pydantic >=2.9`); the core adds the FEM stack. **MPI:** no implementation is
  pinned; `fenics-dolfinx` is built by conda-forge in MPICH and Open MPI variants and brings
  one. Choose it by naming it, as `environment.yml` does:
  `conda install -c conda-forge omphys-heat mpich`.
- **`dolfinx_mpc` (periodic constraints, ADR 0052), Linux and macOS only.** The core needs
  `dolfinx_mpc >=0.11,<0.12` (the dolfinx minor release) to solve a model with
  `constraints:`, but conda-forge has no `win-64` build of it (checked on 2026-12-13; there
  are `linux-64`, `linux-aarch64`, `osx-64` and `osx-arm64`). The `omphys` recipe follows
  conda-forge's
  [noarch packages with OS-specific dependencies](https://conda-forge.org/docs/how-to/advanced/noarch/#noarch-packages-with-os-specific-dependencies):
  the run requirements say `if: unix` → `__unix` and `dolfinx_mpc`, else `__win`, and
  `omphys/conda-forge.yml` sets
  [`noarch_platforms`](https://conda-forge.org/docs/maintainer/conda_forge_yml/#noarch-platforms)
  to `linux_64` and `win_64`, so the feedstock builds two noarch variants and the solver picks
  the one matching the machine's virtual package. On Windows `omphys` installs without
  `dolfinx_mpc` and `omphys run` stops at a model with `constraints:`, saying that there is
  no `win-64` build and to use WSL or the Docker image. When conda-forge adds `win-64`,
  drop the `if:` block for a plain `dolfinx_mpc >=0.11,<0.12` and remove `conda-forge.yml`.
- Tests: imports (with `pip check`), `omphys --help`, `omphys --version` and `omphys modules`
  for the core,
  plus `import dolfinx, gmsh, petsc4py, slepc4py, ufl` (and `import dolfinx_mpc` on
  Linux and macOS); for a module, that
  `omphys modules` lists it as `ok`.
- Maintainer: `janioanselmo`.
- Windows: no `win-64` build of PETSc on conda-forge yet (ADR 0030, answer 8), so on Windows
  the packages resolve only inside WSL; nothing to change in the recipes when that comes.

`scripts/tests/test_conda_forge.py` (in the unit tests) checks that there is one recipe per
released package and that names, versions, `python_min`, summary, licence, sdist name and
dependencies match each `pyproject.toml`.

## Keeping them in step

```bash
# after `scripts/release.py bump X.Y.Z`: versions and internal pins, offline
uv run --no-project python packaging/conda-forge/update_sha.py --no-fetch
# after the release is on PyPI: also the sha256 of each sdist
uv run --no-project python packaging/conda-forge/update_sha.py
```

`--check` changes nothing and exits 1 if a recipe would change.

## Submitting (once, after 1.0.0 is on PyPI)

1. On `main`, fill the checksums and open a PR with them:
   `uv run --no-project python packaging/conda-forge/update_sha.py`.
2. Fork <https://github.com/conda-forge/staged-recipes>, create a branch, and copy each
   folder here to `recipes/<name>/` (`recipe.yaml`, and `conda-forge.yml` where there is
   one, which goes to the feedstock; leave `recipes/example-v1` alone). Submit **all the 1.0.0 packages in one pull request** (every
   recipe): staged-recipes builds them in
   dependency order, so `omphys-heat` finds `omphys`.
3. Optionally, before pushing, build locally on Linux or WSL:
   `python build-locally.py` in the fork (Docker), or
   `rattler-build build -r recipes/omphys/recipe.yaml -c conda-forge` per recipe.
4. Open the PR from the fork and follow the checklist of the template. When the CI is
   green, comment `@conda-forge/help-python, ready for review!`. After review and merge,
   one feedstock per package is created (`conda-forge/omphys-feedstock`, ...), with
   `janioanselmo` as maintainer.
5. From then on the conda-forge bot opens a version-bump PR on each feedstock when a new
   version reaches PyPI; review and merge them (check the run requirements against the
   `pyproject.toml` of the release). Keep these recipes in step with `update_sha.py` so
   that this folder documents what the feedstocks hold.
