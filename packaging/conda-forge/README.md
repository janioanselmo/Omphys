# conda-forge recipes

Recipes for [conda-forge](https://conda-forge.org) of `omphys` and every module released to
PyPI (`PACKAGES` in `scripts/release.py`), one folder per package:

| Folder | conda-forge package | Runs on top of |
| --- | --- | --- |
| `omphys/` | `omphys` | the FEM stack: `fenics-dolfinx` 0.11, `petsc4py`, `slepc4py`, `mpi4py`, `python-gmsh`, `numpy`, `threadpoolctl` (as in `environment.yml`) |
| `omphys-heat/` | `omphys-heat` | `omphys`, `numpy` |
| `omphys-electric/` | `omphys-electric` | `omphys` |
| `omphys-solid/` | `omphys-solid` | `omphys` |
| `omphys-species/` | `omphys-species` | `omphys` |
| `omphys-pde/` | `omphys-pde` | `omphys` |
| `omphys-multiphysics/` | `omphys-multiphysics` | `omphys`, `omphys-heat`, `omphys-electric`, `omphys-solid` |
| `omphys-bio/` | `omphys-bio` | `omphys`, `omphys-heat` (on PyPI from the release after 0.1.0: submit it then, as a separate staged-recipes PR) |
| `omphys-runner/` | `omphys-runner` | none (standard library only; on PyPI from the release after 0.1.0: submit it with `omphys-bio`) |

Required before v1.0 (ADR 0030, Decision 4 and answer 4): with them,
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
- Tests: imports (with `pip check`), `omphys --help`, `omphys --version` and `omphys modules`
  for the core,
  plus `import dolfinx, gmsh, petsc4py, slepc4py, ufl`; for a module, that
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

## Submitting (once, after 0.1.0 is on PyPI)

1. On `main`, fill the checksums and open a PR with them:
   `uv run --no-project python packaging/conda-forge/update_sha.py`.
2. Fork <https://github.com/conda-forge/staged-recipes>, create a branch, and copy each
   folder here to `recipes/<name>/` (only `recipe.yaml`; leave `recipes/example-v1`
   alone). Submit **all the 0.1.0 packages in one pull request** (every
   recipe except `omphys-bio`, which is not in 0.1.0): staged-recipes builds them in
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
