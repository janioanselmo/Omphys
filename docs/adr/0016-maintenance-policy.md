# ADR 0016: Dependency, toolchain, security and release policy

- **Status:** Accepted (Jânio, 2026-12-08)
- **Date:** 2026-12-08
- **Amends:** ADR 0001 (minimum Python version)

## Context

A survey on 2026-12-08 (sources: PyPI, conda-forge, GitHub release pages,
devguide.python.org, scientific-python.org SPEC 0) found the project mostly current
(dolfinx 0.11.0, Gmsh 4.15.2, ruff, mypy, pydantic, pint, Sphinx at their latest
releases), but with gaps that would hurt maintenance:

- CI actions several major versions behind (`setup-uv` v7 against v10.4.2,
  `setup-micromamba` v2 running on the retired Node 20) and referenced by tags. From
  `setup-uv` v8 on there are no `@vN` tags. Dependabot ran (2026-12-06) but opened no PR;
  the probable cause is that it compares a major-only reference such as `@v7` with
  major-only tags, and none newer exists (not confirmed).
- The FEM environment (`environment.yml`) was unpinned: a new conda-forge build could
  change CI without a commit.
- `ubuntu-latest` moved to a new image during 2026; an image change is a likely suspect
  for CI breakage that no commit explains.
- No branch protection, no code scanning, no release process.
- Python ≥ 3.11 declared and tested on 3.11–3.13, while 3.14 and 3.15 are out and
  SPEC 0 recommends ≥ 3.13 for 12/2026. The conda-forge dolfinx 0.11 package is built
  per version for 3.11 and as a stable-ABI build that needs ≥ 3.12.

The FEM stack has a constraint the pure-Python part does not: dolfinx pins its
PETSc and UFL versions (0.11 requires PETSc < 3.26 and UFL 2026.1), so those move
together with dolfinx, never on their own.

## Decision

### 1. Python versions

- Minimum **3.12** (amends ADR 0001). CI tests every version from the minimum to the
  newest one the dependencies support (today 3.12, 3.13, 3.14).
- A new CPython release joins the CI matrix within three months, once our dependencies
  publish wheels for it.
- The minimum rises when SPEC 0 drops it **and** conda-forge dolfinx runs on the next
  version: we follow SPEC 0 but never ahead of the FEM stack.

### 2. Pure-Python dependencies (uv)

- `pyproject.toml` states lower bounds only (no upper caps); `uv.lock` is committed and CI
  installs with `uv sync --locked`, so CI never resolves on its own.
- Dependabot opens one grouped PR a week for minor and patch updates, and a PR of its
  own for each major update, after a 7-day cooldown. Security updates are not delayed.

### 3. FEM stack (conda-forge)

- `environment.yml` names the dolfinx minor release; `conda-lock.yml` (generated with
  conda-lock) fixes every package for CI and for reproducing a run.
- The lock is refreshed monthly (patch builds within the same dolfinx minor) by the
  `lock-refresh` workflow: it re-solves, runs the integration suite with the new lock and
  pushes a branch and opens an issue with the link to open the PR (Actions may not create
  or approve PRs here), so the PR is opened by a person and CI runs on it.
- A new dolfinx minor release is a planned task: read its release notes, update
  `environment.yml` and the lock, run the integration suite serially and with MPI,
  record what changed in the changelog. PETSc and UFL follow dolfinx.

### 4. CI and GitHub Actions

- Actions are pinned by full commit SHA with the release in a comment
  (`uses: owner/action@<sha> # vX.Y.Z`); Dependabot updates both.
- Runner image pinned (`ubuntu-24.04`) and reviewed once a year.
- Least privilege: `permissions: contents: read` at the top of each workflow; a job asks
  for more only when it needs it; checkout with `persist-credentials: false`.
- zizmor checks the workflows on every change to `.github/`.

### 5. Security

- GitHub's secret scanning and push protection (on), Dependabot alerts and security
  updates, CodeQL default setup (Python and Actions), OpenSSF Scorecard weekly.
- `main` is protected: changes arrive through pull requests with the CI checks green;
  no force-push and no deletion.

### 6. Releases

- Semantic versioning; while in 0.x a minor release may break compatibility, stated in
  the changelog.
- A tag `vX.Y.Z` triggers a workflow that builds `omphys` and the official modules,
  publishes to PyPI with Trusted Publishing (no stored token; attestations on), and
  creates the GitHub release; Zenodo mints a DOI from the release; `CITATION.cff` and the
  changelog carry the version.

### 7. Cadence

| When | What |
|---|---|
| Weekly | Review the Dependabot PRs (grouped) |
| Monthly | Merge the conda lock refresh PR; look at Scorecard and code scanning |
| Each dolfinx release | Planned upgrade (section 3) |
| Each CPython release | Add it to CI within three months (section 1) |
| Yearly | Runner image, Python minimum, this ADR |

The procedure, with commands, is in the how-to "Maintain and update the project".

## Alternatives considered

- **Renovate instead of Dependabot:** more flexible (it knows pixi and conda), but one
  more service to configure; Dependabot covers uv, Actions and pre-commit natively.
- **pixi instead of conda-lock:** one tool for conda and PyPI with a built-in lock, but
  still 0.x and a larger change to how contributors install the project; to revisit.
- **Follow SPEC 0 exactly (≥ 3.13):** would get ahead of what dolfinx 0.11 is built for
  and drop users for no gain today.
- **Dependabot for conda:** it does not update lock files and would fight dolfinx's
  pins; the monthly lock refresh does that job.

## Consequences

CI changes only through commits that went through review; updates arrive in small,
regular PRs instead of in a large catch-up. A dolfinx upgrade is deliberate work with a
checklist. The price is reviewing a few PRs a week and keeping this policy current.
