# Make a release

The policy is ADR 0016, section 6: a tag `vX.Y.Z` on `main` builds `omphys` and the
official modules, publishes them to PyPI with Trusted Publishing (no stored token;
attestations on), creates the GitHub release with the distributions attached, and Zenodo
mints a DOI from that release.

## What is released

Every package listed in `PACKAGES` in `scripts/release.py`, all with **one version**
(lockstep): one tag releases them together. Each module requires the core's release
series, `omphys>=0.1,<0.2` for 0.1.x (in 0.x a minor release may break compatibility),
and its manifest declares the same range as `core_compatibility`.

| Folder | PyPI name |
| --- | --- |
| `core` | `omphys` |
| `modules/heat` | `omphys-heat` |
| `modules/electric` | `omphys-electric` |
| `modules/solid` | `omphys-solid` |
| `modules/species` | `omphys-species` |
| `modules/multiphysics` | `omphys-multiphysics` |

The FreeCAD add-on (`integrations/freecad_workbench`) is never published to PyPI (ADR 0021);
it is distributed through FreeCAD's Addon Manager and versioned in `package.xml`.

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
   | Environment name | `pypi` |

   A pending publisher does not reserve the name: until the first upload, anyone can take
   it. Make the first release soon after.
2. **GitHub environment `pypi`.** *Settings → Environments → New environment* `pypi`; under
   *Deployment protection rules*, tick *Required reviewers* and add yourself; under
   *Deployment branches and tags*, allow only tags matching `v*.*.*`. A tag then publishes
   only after you approve the run.
3. **Zenodo.** Sign in at <https://zenodo.org> with GitHub, open *GitHub* in the account
   menu, *Sync now*, and switch `janioanselmo/Omphys` on. Every GitHub release from then on
   is archived and gets a DOI; `.zenodo.json` gives the title, author, license and keywords.
4. **conda-forge (later, optional).** Once `omphys` is on PyPI, a recipe can be submitted to
   `conda-forge/staged-recipes` (generated with `grayskull pypi omphys`), so that a user gets
   the core, the modules and dolfinx from one channel. Not needed for the first release.

## Releasing

1. On a branch from `main`, set the version everywhere and check:

   ```bash
   uv run python scripts/release.py bump X.Y.Z     # packages, pins, manifests, CITATION.cff
   uv lock
   uv run python scripts/release.py check
   uv run python scripts/release.py build "$TMPDIR/dist"   # any folder outside the repository
   uvx twine check --strict "$TMPDIR"/dist/*
   ```

   For 0.1.0 the versions are already set: skip `bump` and `uv lock`.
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

5. In *Actions → Release*, approve the `pypi` deployment when it asks. The workflow checks
   that the tag matches the versions, builds and checks the distributions, publishes them to
   PyPI and creates the GitHub release with the files attached.
6. Attach the Windows installer `installer/windows/Install-Omphys.ps1` (ADR 0030,
   Decision 2) and publish its SHA-256 in the release notes: the script is not signed
   until SignPath Foundation grants signing (ADR 0030, answer 6), so the notes are how a
   user checks it (`Get-FileHash .\Install-Omphys.ps1`). From the tagged checkout:

   ```bash
   gh release upload vX.Y.Z installer/windows/Install-Omphys.ps1
   hash=$(sha256sum installer/windows/Install-Omphys.ps1 | cut -d' ' -f1)
   gh release view vX.Y.Z --json body -q .body > "$TMPDIR/notes.md"
   printf '\n### Windows installer\n\n`Install-Omphys.ps1` (unsigned) SHA-256: `%s`\n' "$hash" \
     >> "$TMPDIR/notes.md"
   gh release edit vX.Y.Z --notes-file "$TMPDIR/notes.md"
   ```

   The script installs the newest release that has `Omphys-X.Y.Z.wsl` and its
   `SHA256SUMS` attached, so attach it after the WSL distribution. Before tagging, try it
   on Windows with the `engine-assets` artifact of the *Engine image* workflow:
   `.\Install-Omphys.ps1 -WslFile .\Omphys-dev-<sha>.wsl -WhatIf`, then without `-WhatIf`
   on a machine where replacing the `Omphys` distribution is fine.
7. Afterwards: the Zenodo DOI appears on the Zenodo record a few minutes later. Add its
   badge to the README and `doi:` to `CITATION.cff` (the concept DOI, which always points to
   the latest version), and check `pip install omphys-heat` in a clean environment.

If the workflow fails before publishing, fix the problem on `main`, delete the tag
(`git push origin :refs/tags/vX.Y.Z` and `git tag -d vX.Y.Z`) and tag again. Once a file is
on PyPI, its version can never be uploaded again: fix forward with `X.Y.Z+1`.
