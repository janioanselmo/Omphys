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
   run `omphys migrate --no-backup` on `examples/` (and `data/materials/`). Change too what writes
   models: the window (`NEW_MODEL`, the assistant, `nodes.py`) and the FreeCAD add-on.

`core/tests/unit/interfaces/test_cli_migrate.py` does this with a next version that exists only there, and
`test_schema_2.py` has the real step to version 2 ([ADR 0091](../adr/0091-schema-version-2.md)).

## Security findings

The Security tab collects Dependabot alerts, CodeQL, zizmor and Scorecard results.
A Dependabot security update arrives as its own PR, without cooldown: merge it first.
To check the workflows locally: `uvx zizmor .github`.

Every Monday `.github/workflows/dependency-scan.yml` looks up the packages of `uv.lock` and `conda-lock.yml` in
the [OSV](https://osv.dev) database, with [OSV-Scanner](https://google.github.io/osv-scanner/). It fails on a flaw of
high or critical severity. Then, in this order:

1. If a corrected version exists, take it: `uv lock --upgrade-package <name>`, or the monthly lock of the FEM stack.
2. If not, see whether Omphys uses the part with the flaw, and whether conda-forge corrected it with a patch (the
   scan sees the version, not the patches). Write an entry in `osv-scanner.toml` with the reason and a date, three
   months ahead at most. After the date the job fails again.

The log also lists the libraries that the scan does not cover. A new library in C or C++ that reads files goes into
`LIBRARIES`, in `scripts/dependency_scan.py`. The Debian packages of the image are not in this scan: Dependabot
renews the base image.

## Releasing

[Make a release](make-a-release.md) has the version bump, the tag, the one-time setup on PyPI, GitHub and
Zenodo, and how to add a module. Since [ADR 0074](../adr/0074-updates-of-the-installed-program.md) the
workflow ends with a **draft**, and the author publishes it with a command, as this section says.

### What happens after the tag

| Order | Job of `release.yml` | Can it be undone? |
| --- | --- | --- |
| 1 | `build`; then the engine image and the installers for Linux, macOS and Windows, built and tested | yes, nothing left GitHub Actions |
| 2 | `assemble`: refuses a release with a file missing; writes `SHA256SUMS` and `omphys-update.json`, still without date | yes |
| 3 | `attest`: states that this workflow built each file | it stays in a public log, and offers nothing to anybody |
| 4 | `draft`: a draft of the GitHub release with every file. Only who can write to the repository sees it | yes, delete the draft |
| 5 | `pypi`, after your approval of the environments | **no**: a file name on PyPI is used up for ever |
| 6 | `ghcr`: the tested image, also as `latest` | yes, by hand |
| 7 | **You:** `scripts/sign_release.py publish` | **no**: the files are closed, users are told, and Zenodo archives the version |

Between 5 and 7 the version is on PyPI and not yet on GitHub, so run the command soon after the run ends.
Approve step 5 within a day: the tested image is kept that long.

### Sign and publish

Edit the notes of the draft first, if needed (they can also be edited later; the files cannot). Then, in an
updated checkout of `main`, with `gh` signed in and about 3 GB free for the downloads:

```powershell
uv run python scripts/sign_release.py check 1.5.0      # optional: everything but the signature
uv run python scripts/sign_release.py publish 1.5.0 --key D:\keys\omphys-update-main.key.pem --corrects-results no
```

`--corrects-results yes` is for a version that corrects wrong results of an earlier one **and for the versions after
it**: the list tells of the latest version only, and a user may skip the one that made the correction. The notes of
each of these versions say which versions gave wrong results and what was corrected. The notice in the interface then
says that earlier versions gave wrong results, and sends to the notes.

The command asks for the password of the key, and then:

1. checks that the tag here and on GitHub is the same commit, and that it is in `main`;
2. checks that the whole run ended well, that the release is one draft with exactly the expected files, and that
   release immutability is on;
3. downloads every file, compares its SHA-256 and checks that `release.yml` built it at that tag and commit;
4. checks that PyPI has the same packages;
5. fills in the date and `corrects_results`, signs the list, and checks its own signature with the public keys;
6. shows the list and asks you to type the version;
7. puts the list and the signature in the draft, reads them back, compares every file once more, and publishes;
8. reads the published list as a user would (`verify 1.5.0` repeats this at any time).

It stops at the first thing that is wrong, and says it. Up to the typed version it changes nothing on GitHub.

### Publish a candidate

A candidate for a version is `2.0.0rc1`, always written so: that is how PyPI writes it, and the tag (`v2.0.0rc1`), the
installers and the WSL distribution (`Omphys-2.0.0rc1`) have the same text. `release.py` refuses `2.0.0-rc1`. The steps are
those of a release, `sign_release.py publish 2.0.0rc1` included. What is different:

| Where | What keeps it from who did not ask |
| --- | --- |
| GitHub | The draft is made, and published, as a **pre-release**, which GitHub never gives as the latest version. `sign_release.py verify` checks it |
| The interface | It looks only at the latest version. And it offers no candidate, even one published there by mistake; a version up to 1.6.3 cannot read its list |
| PyPI | `pip install omphys` takes the last final version. To try the candidate: `pip install omphys==2.0.0rc1`, or `--pre` |
| GHCR | The image gets its number and not `latest` |
| The page of downloads | `PUBLISHED` stays at the final version |
| conda-forge | **Nothing does:** do not send a candidate there. For conda `2.0.0rc1` satisfies `<2`, so an older package would take it |

Who has the candidate is offered 2.0.0 when it is out, by the button too: it comes after every `2.0.0rcN`. The next
candidate is installed by hand.

A candidate goes beside the final version, and does not offer by itself to remove it, neither the interface nor the
engine; *Help → Remove older versions...* still does, and 2.0.0 offers it again. Who runs `Install-Omphys.ps1` of a
candidate by hand adds `-KeepOld`: without it, the script asks, and then removes the older engines. The shortcut
*Omphys* opens the version installed last, and goes back to the final version when the candidate is removed.

Who installs only the interface of the candidate goes on with the engine of the final version, and that engine stays when the
button brings 2.0.0: only the engine of a candidate goes. All the versions installed share `engine.json`, so the 1.x
beside it uses the engine of 2.0.0 from then on. `Install-Omphys.ps1 -Uninstall -Version 2.0.0rc1` removes the engine of the
candidate, and if it was in use, goes back to the newest final one.

### What a new major version must still do

In an update the **old** version runs the new one, and what it runs was already published:

- the packages of 1.x refuse any 2.0, candidates included, so an update takes all of them together: the installers do, and so
  does `pip install --upgrade` with all the names. `bump` writes the new ranges, for the candidate too;
- the new engine must take the small model of `Install-Omphys.ps1` of 1.x, in the schema of 1.x, solve it with
  `omphys run model.yaml -o results` and write `results/manifest.json`; and `omphys engine-file write` must go on writing
  `schema_version: 1`, with the options that the script gives;
- the new interface must read `update-1.json`, answer in `opened.json`, and open with `python -m omphys_gui <model>`.

`gui/tests/test_from_1_x.py` has these texts as they were published. The CI of the Windows installer goes from a
published version (the line `from:` in `installer-windows.yml`, to change after each release) to the next **major** one.
A module of somebody else that declares `core_compatibility=">=1.0,<2"` stops loading in 2.0, with a message that says it.

### If something fails

| What failed | State | What to do |
| --- | --- | --- |
| `build`, the image, an installer, `assemble`, `attest` or `draft` | nothing is published, on PyPI either | A passing fault: *Re-run failed jobs*. A fault of ours: fix it on `main`, delete the draft if there is one and the tag, and tag again |
| `pypi`, for some of the packages | those packages are out for ever | *Re-run failed jobs*: only the missing ones are sent. **Never *Re-run all jobs*:** it would build other files under the same names, and the command would refuse them. If it cannot be completed, delete the draft and release the next version |
| `ghcr` | PyPI is complete | *Re-run failed jobs*. If the image is no longer kept (a day), the packages of PyPI are good but there is no image: release the next version |
| The command, before it publishes | still a draft | Run it again: what was downloaded and is right is kept, and a list signed by the attempt that stopped is signed anew |
| The command says that the draft lost `omphys-update.json` (the network went in the middle of the exchange) | still a draft | `gh run download <run> -n release-lists -D lists`, then `gh release upload vX.Y.Z lists/omphys-update.json`, and run it again |
| The command, after it published | published | `verify X.Y.Z`; GitHub may take a few minutes to serve the new files |
| Zenodo | published | On its *GitHub* page, look at the release and send it again. The release does not change |
| A fault found after publication | closed | The next version. The notes can still tell of it |

### The keys

There are two pairs of Ed25519 keys. Either signs a list that the program accepts: *main* is the one in use, and
*reserve* replaces it if it is lost. The public halves are in `scripts/update_keys.json`. The private ones stay
with the author, each with a password, **never** in GitHub, in the repository or in a folder that is copied to
a cloud. No release can be published by the command before both exist.

Once, on your PC, with the folders of your choice outside any repository (the reserve better on another
medium, kept in another place):

```powershell
uv run python scripts/sign_release.py new-key main --folder D:\keys
uv run python scripts/sign_release.py new-key reserve --folder E:\keys
```

Each prints a line for `scripts/update_keys.json`, which is not a secret: put both there in a pull request. Copy
the main key to an offline medium too, and try every copy with `check-key <file>`.

- **The main key is lost:** publish with the reserve. Make a new pair and replace *main* in the file and in the
  interface, in that same release.
- **A key may have been seen by others:** publish with the other one a version that no longer accepts it.
  Installations that were not updated still accept it, so say it in the notes.
- **Both are lost:** make two new ones; every user has to install one version by hand.

### The format of the list

`omphys-update.json` and `omphys-update.json.sig` are attached to every release after 1.4.0, and the newest are at
`https://github.com/janioanselmo/Omphys/releases/latest/download/`. The format is fixed: a reader of
format 1 must go on reading every later release.

**The signature file** is one Ed25519 signature (RFC 8032, without hashing first) of the exact bytes of the
list: its 64 bytes in base64 (88 characters) and one line feed. A public key is its 32 bytes in base64.

**The list** is JSON in ASCII, at most 64 KiB:

| Field | Value |
| --- | --- |
| `format` | the number `1` |
| `program` | `"omphys"`; another program has its own name and its own keys |
| `version` | `"X.Y.Z"`, numbers without leading zeros; `"X.Y.ZrcN"` in the list of a candidate, which is never at that address |
| `date` | day of the signature in UTC, `"YYYY-MM-DD"` |
| `corrects_results` | `true` if earlier versions gave wrong results that this one does not, whichever version corrected them; or `false` |
| `notes` | `https` address of the release notes |
| `files` | the installers, one for each `part` and `system` |

| Field of a file | Value |
| --- | --- |
| `part` | `"interface"`, `"engine"` or `"all"` (both in one installer) |
| `system` | `"windows-x86_64"`, `"linux-x86_64"` or `"macos-arm64"` |
| `name` | file name, without folders: letters, digits, `.`, `_` and `-`, not starting with a sign |
| `url` | `https` address of the file |
| `size` | bytes to download |
| `sha256` | 64 lowercase hexadecimal digits |
| `installed_size` | bytes it takes once installed, measured in the release workflow; for the engine, the files of the distribution in blocks of 4 KiB. Without margin: the reader adds one |

A reader must:

1. check the signature over the bytes as they came, **before** it reads the JSON, and refuse the list if neither key
   made it;
2. refuse another `format` or `program`, and a field that is missing or not as above;
3. ignore fields, parts and systems it does not know: they may be added without a new `format`;
4. compare versions as numbers, and never offer an equal or older one;
5. check `size` and `sha256` of what it downloaded before it runs it.

`null` in `date` and `corrects_results` means that the list is of a draft, and it has no signature. The test
files are in `scripts/tests/data/update-list`: `cases.json` gives the test keys and the expected answer to each
list, for a reader in any language. `scripts/update_list.py` is the implementation that writes and checks it.

## Try the first installation on a clean Windows

The button *Install the engine* ([ADR 0074](../adr/0074-updates-of-the-installed-program.md), addendum of 2026-12-29) is tested with a false Windows, WSL and
script. The question of Windows, the installation of WSL and the restart are only seen in a Windows that never had WSL. Do it before a
version that changes the button or `Install-Omphys.ps1`.

**Where:**

- **Not in Windows Sandbox:** [Microsoft says](https://learn.microsoft.com/windows/security/application-security/application-isolation/windows-sandbox/windows-sandbox-faq)
  that the optional features of Windows are not supported in it, and WSL 2 is made of them.
- **In a virtual machine,** if the program that runs it passes the virtualization on:
  [Microsoft documents it for Hyper-V](https://learn.microsoft.com/windows/wsl/faq#can-i-run-wsl-2-in-a-virtual-machine), with
  `Set-VMProcessor -VMName <name> -ExposeVirtualizationExtensions $true`, the machine turned off. Hyper-V is not in the Home editions of Windows.
- **Best, a spare computer** with Windows 11 just installed: it also shows virtualization turned off, which a virtual machine hides.

Give the machine 8 GB of memory and 40 GB of disk, choose Portuguese, and keep a copy of it from before the first step.

**What:** the installer of the interface from the *Windows installer* workflow. The engine must be published for the version it has: while
`main` has the number of the last release, the button brings the engine of that one, with its real signed list.

1. Install the interface and open it. *It is in Portuguese, and the bar offers the engine.*
2. Open the example of the heated plate, see its mesh, and press *Run*. *The mesh appears; the run shows the bar.*
3. Press *Install the engine*. *Windows asks for permission within a minute, in front of the window. If only the taskbar flashes, write it down.*
4. Answer *No*. *The bar says so. Try again and answer Yes.*
5. While it downloads, close Omphys and open it again. *It offers to continue.*
6. When it asks for a restart, close and open Omphys **without** restarting. *It asks for the restart again.*
7. Restart and open it. *Continue ends the installation without a new download; note the time.*
8. Run the example. *There are results.* Look at the list of WSL (`wsl --list`): only `Omphys-<version>`.
9. Go back to the copy of the machine. Turn off the network in the middle of the download, and on again. *Try again works.*
10. In a machine without the virtualization passed on, or with it off in the BIOS, press the button. *The bar says so before the
    download. A virtual machine may pass this check and fail at the end instead: that is known.*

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
