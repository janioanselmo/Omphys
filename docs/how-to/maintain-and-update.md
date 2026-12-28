# Maintain and update the project

The policy behind these steps is ADR 0016. This page says how to carry it out.

## Weekly: Dependabot pull requests

Dependabot opens grouped PRs (Actions, uv, pre-commit) after a 7-day cooldown.

1. Read the release notes linked in the PR, above all for a major version.
2. Let CI run; merge when it is green. For a major version, look for deprecation
   warnings in the CI log first.
3. An Action update changes the SHA and the `# vX.Y.Z` comment together; check both.

Locally, after a merge: `uv sync`.

## Monthly: FEM stack lock

On the 3rd of each month the `lock-refresh` workflow re-solves `environment.yml` within
the same dolfinx minor release and runs the integration suite with it. When the lock
changed and the suite passed, it pushes `build/lock-refresh-<YYYY-MM>` and opens an issue
with the link: open the PR from it, wait for CI and merge. To refresh by
hand, in WSL2 or Linux:

```bash
micromamba run -n omphys-tools conda-lock lock -f environment.yml -p linux-64 --micromamba
```

then recreate the local environment (`bash scripts/setup-wsl.sh`).

It also re-solves the Python of the GUI's Windows installer (`installer/constructor/gui-windows.yml`, in
`gui-windows-lock.yml`); the pull request builds and tries that installer. Its Qt, VTK and Gmsh are those
of `uv.lock`.

To **add a package without moving the others**, lock a temporary environment file that pins
every package of the current lock (`name=version=build`) plus the new one, and put its
`package:` list into `conda-lock.yml`. The `content_hash` must be the one of the real
`environment.yml`: take it from a normal lock written to another file, and check with
`conda-lock lock -f environment.yml -p linux-64 --micromamba --check-input-hash`, which must
answer *Spec hash already locked*. SALib was added this way on 2026-12-24: 8 new packages, the
other 303 unchanged.

CoolProp is not in `environment.yml`: conda-forge builds it with a newer `fmt` than dolfinx 0.11
accepts. The image and the installer take it from PyPI, pinned in `uv.lock`
(`docker/export-requirements.sh`; with `--no-gui` for the image, which leaves out `omphys-gui`
and Qt). Try to move it to `environment.yml` with each new dolfinx.

## When dolfinx releases a new minor version

1. Read its release notes (`python/doc/source/release_notes.md` in the dolfinx
   repository): removed and changed APIs. Search our code for each removed name.
2. Change the dolfinx version in `environment.yml`; PETSc, UFL, basix and FFCx follow
   it. `dolfinx_mpc` (periodic constraints, ADR 0052) is pinned to the same minor and
   needs a conda-forge build for it: change its pin too, and wait for that build before
   upgrading. Regenerate `conda-lock.yml`.
3. Recreate the WSL environment and run `python -m pytest -m integration` serially and
   with `mpirun -n 2`; the MMS rates and analytical comparisons must not change.
4. Record the upgrade in the changelog and in `environment.yml`'s "checked on" line.

## When CPython releases a new version

Within three months, once pydantic, pint and the other dependencies publish wheels:
add it to the `tests` matrix in `.github/workflows/ci.yml` and to the classifiers, and set it as
`UV_PYTHON` in `.github/workflows/docs.yml`.
Raise the minimum (ADR 0016, section 1) in `pyproject.toml` files, ruff's
`target-version` and mypy's `python_version`, then run `uv lock` and
`uv run ruff check . --fix`.

## When the model schema changes

A change that existing files survive needs nothing here. For one that breaks them
([ADR 0056](../adr/0056-model-schema-versions-and-migration.md), section 1), in one pull request:

1. In `omphys.application.dto.migration`, raise `CORE_SCHEMA_VERSION` (or
   `MATERIAL_SCHEMA_VERSION`) and give its chain a `Migrator` with examples; rename keys with
   `rename_key`, which keeps their place and comments.
2. In `omphys.application.dto.schema`, change the shape and the `Literal` of `schema_version`.
3. Keep a file of the old version under `core/tests/` as a fixture that must still be read, and
   run `omphys migrate --no-backup` on `examples/` (and `data/materials/`).

`core/tests/unit/interfaces/test_cli_migrate.py` does this with a version 2 that exists only there.

## Security findings

The Security tab collects Dependabot alerts, CodeQL, zizmor and Scorecard results.
A Dependabot security update arrives as its own PR, without cooldown: merge it first.
To check the workflows locally: `uvx zizmor .github`.

## Releasing

The steps, the one-time setup on PyPI, GitHub and Zenodo, and how to add a module to the
release are in [Make a release](make-a-release.md).

## Yearly

Review the runner image (`ubuntu-24.04` in the workflows), the Python minimum against
SPEC 0, and ADR 0016 itself.

## The official pages

The home page and the pages Features, Gallery, Validation, Download and About are built with the
documentation, by the same `sphinx-build`, in English and in Portuguese (`pt/`).

- **Text:** `docs/_templates/site/`, one template per page. The two languages of a sentence are side
  by side, `{{ t("English", "Português") }}`: change both. A number that depends on the language goes
  through `{{ n("0.31") }}`. Every number comes from a page or a README of the repository, linked next
  to it; when that changes, change the page too.
- **Tabs and links:** `docs/_ext/official_site.py`. A link to a page or a file that does not exist
  fails the build.
- **Look:** `docs/_static/site/site.css` and `site.js`. The fonts are in `docs/_static/fonts`
  (Red Hat, SIL Open Font License, reduced to the Latin and Greek letters in use).
- **Pictures and video:** `docs/showcase/run.sh` solves the models and `docs/showcase/render.py` draws
  them; the texts of the gallery are in `docs/showcase/data/gallery.json`.
- **Never** a cookie, a tracker or a file from another server on these pages: the footer says so.
