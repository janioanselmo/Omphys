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

## When dolfinx releases a new minor version

1. Read its release notes (`python/doc/source/release_notes.md` in the dolfinx
   repository): removed and changed APIs. Search our code for each removed name.
2. Change the dolfinx version in `environment.yml`; PETSc, UFL, basix and FFCx follow
   it. Regenerate `conda-lock.yml`.
3. Recreate the WSL environment and run `python -m pytest -m integration` serially and
   with `mpirun -n 2`; the MMS rates and analytical comparisons must not change.
4. Record the upgrade in the changelog and in `environment.yml`'s "checked on" line.

## When CPython releases a new version

Within three months, once pydantic, pint and the other dependencies publish wheels:
add it to the `tests` matrix in `.github/workflows/ci.yml` and to the classifiers.
Raise the minimum (ADR 0016, section 1) in `pyproject.toml` files, ruff's
`target-version` and mypy's `python_version`, then run `uv lock` and
`uv run ruff check . --fix`.

## Security findings

The Security tab collects Dependabot alerts, CodeQL, zizmor and Scorecard results.
A Dependabot security update arrives as its own PR, without cooldown: merge it first.
To check the workflows locally: `uvx zizmor .github`.

## Releasing

1. Update `CHANGELOG.md` (move "Unreleased" to the version) and `version` in
   `core/pyproject.toml`, the modules' `pyproject.toml` and `CITATION.cff`.
2. Merge that PR, then tag `main`: `git tag vX.Y.Z && git push origin vX.Y.Z`.
3. The release workflow builds and publishes to PyPI and creates the GitHub release;
   Zenodo mints the DOI.

One-time setup before the first release: on PyPI, add a *pending trusted publisher*
for each package (`omphys`, `omphys-heat`): owner `janioanselmo`, repository `Omphys`,
workflow `release.yml`, environment `pypi`; on zenodo.org, switch the repository on under
GitHub integration. Recommended: in the repository settings, give the `pypi`
environment a required reviewer (you), so a tag only publishes after your approval.

## Yearly

Review the runner image (`ubuntu-24.04` in the workflows), the Python minimum against
SPEC 0, and ADR 0016 itself.
