# Code signing policy

Free code signing provided by [SignPath.io](https://about.signpath.io), certificate by
[SignPath Foundation](https://signpath.org).

```{note}
**Status (2026-12-09): applied for, not yet granted.** Omphys is applying to the SignPath
Foundation programme for open source projects (ADR 0030, answer 6). Until the certificate
is granted, the files listed below are published **unsigned**, and the SHA-256 printed in
the release notes is the way to check them (see [Verifying a download](#verifying-a-download)).
This page states the rules that apply from the first signed release on; the sentence above
is the attribution SignPath Foundation requires.
```

This policy follows the conditions SignPath Foundation sets for free certificates
([signpath.org/terms](https://signpath.org/terms), read on 2026-12-09; the page is marked
as a draft there, so it may change).

## What is signed

| File | Where it is published | Signed from |
| --- | --- | --- |
| `Install-Omphys.ps1`, the Windows installer (ADR 0030, Decision 2) | asset of each [GitHub release](https://github.com/janioanselmo/Omphys/releases) | the first release after SignPath grants signing |
| `Omphys-GUI-X.Y.Z-Windows-x86_64.exe`, the Windows installer of the interface, and the uninstaller it writes (ADR 0036, PR 14) | the same GitHub releases, after 1.2.0 | the first release after SignPath grants signing |
| Any later Windows installer or executable built by this project | the same GitHub releases | when it exists |

Only files built from this repository's own source are signed. Nothing from upstream
projects is signed with the Omphys certificate: the FEM stack (FEniCSx, PETSc, Gmsh, MPI and
the rest) comes unchanged from conda-forge, keeps its own signatures, if any, and is listed
in the licence inventory attached to each release (ADR 0030, section 5).

Not signed, because Windows signing does not apply to them: the Python packages on PyPI
(published with [Trusted Publishing and attestations](https://docs.pypi.org/attestations/)
instead), the `Omphys-X.Y.Z.wsl` distribution (a tar archive that `wsl.exe` imports; its
SHA-256 is published next to it) and the container image on GHCR.

## The list of files, signed with our own key

This is apart from the Windows signature and does not wait for SignPath
([ADR 0074](adr/0074-updates-of-the-installed-program.md)). Each release after 1.4.0 carries `omphys-update.json`, with the
size and the SHA-256 of every installer, and `omphys-update.json.sig`, its Ed25519 signature. The author signs
it on his own PC, after a command has checked that every file was built by the release workflow from the
tag; the key is never in GitHub. The two public keys, one in use and one in reserve, are in
[`scripts/update_keys.json`](https://github.com/janioanselmo/Omphys/blob/main/scripts/update_keys.json), and the
format and the steps in [Maintain and update](how-to/maintain-and-update.md#releasing).

The author publishes a release only after that signature. Once published, its files can no longer be
changed ([immutable release](https://docs.github.com/en/code-security/concepts/supply-chain-security/immutable-releases)).

## How a file gets signed

1. **Source.** Every change reaches the protected `main` branch of
   [janioanselmo/Omphys](https://github.com/janioanselmo/Omphys) through a pull request, and
   only with the required CI checks green (lint, type checks, unit tests on every supported
   Python, integration tests). Force-pushes are disabled, also for administrators (ADR 0016).
2. **Build.** Signed files are produced only by the release workflow
   (`.github/workflows/release.yml`) on GitHub-hosted runners, from a tag `vX.Y.Z` on
   `main`. Nothing built on a personal computer is ever signed. The GitHub Actions used are
   pinned by commit SHA (ADR 0016).
3. **Metadata.** The product name is `Omphys` and the product version is the release
   version, the same one that `scripts/release.py check` enforces for every package.
4. **Approval.** Every signing request is approved by hand by an approver (below), after
   checking that it comes from the release workflow for that tag. No signing happens
   without that approval.

When SignPath signs the installers, that has to happen in the workflow before the files are put in the draft, since the
list has the SHA-256 of the signed files.

## Team roles

| Role | Who | What they do |
| --- | --- | --- |
| Authors (committers) | [Repository collaborators](https://github.com/janioanselmo/Omphys/graphs/contributors) with write access; today Jânio Anselmo ([@janioanselmo](https://github.com/janioanselmo)) | write code and open pull requests |
| Reviewers | Jânio Anselmo ([@janioanselmo](https://github.com/janioanselmo)) | review every pull request from a contributor without write access before it is merged |
| Approvers | Jânio Anselmo ([@janioanselmo](https://github.com/janioanselmo)), the only approver for now | approve each release on GitHub (the `pypi` environment) and each signing request on SignPath |

Everyone in these roles uses multi-factor authentication on GitHub and on SignPath. When
someone joins or leaves a role, this page changes in the same pull request that changes the
access.

## Verifying a download

Each release lists the SHA-256 of `Install-Omphys.ps1` and of `Omphys-GUI-X.Y.Z-Windows-x86_64.exe` in its notes (and the SHA-256 of the
`.wsl` distribution in `Omphys-X.Y.Z-SHA256SUMS.txt`). In PowerShell:

```powershell
Get-FileHash .\Install-Omphys.ps1 -Algorithm SHA256
```

The hash printed must equal the one in the release notes. For an unsigned `.exe`, Windows (SmartScreen)
also warns before it runs: [what to do](how-to/use-on-windows.md#install-the-desktop-interface). Once the file is signed, also
check the signature:

```powershell
Get-AuthenticodeSignature .\Install-Omphys.ps1 | Format-List Status, SignerCertificate
```

`Status` must be `Valid`, and the signer certificate must be issued to SignPath
Foundation. A file that fails either check was not published by this project: do not run
it, and report it (below).

For any file of a release after 1.4.0, but the signed list itself, GitHub's own tool
([`gh`](https://cli.github.com)) tells whether our release workflow built it:

```powershell
gh attestation verify .\Install-Omphys.ps1 --repo janioanselmo/Omphys --signer-workflow janioanselmo/Omphys/.github/workflows/release.yml
```

## Privacy

This program will not transfer any information to other networked systems unless
specifically requested by the user or the person installing or operating it.

Omphys collects no data: no telemetry, no usage statistics, no crash reports. The only
network access is what the user asks for. The interface asks GitHub for the list of files of the latest
release, at most once a day, only if the user answered yes to its question or turned this on in *Edit → Preferences*, or at once with
*Help → Check for updates*. The request carries the fixed name `Omphys`: no version, no identifier and nothing about
the user or the models; GitHub sees the network address, as in any visit. *Edit → Preferences* turns it off again, and the environment
variable `OMPHYS_NO_UPDATE_CHECK=1` turns it off for everyone on a computer
([New versions](how-to/use-the-gui.md#new-versions)). On Windows, the button *Update* then downloads the installers of that
list from GitHub, with the same fixed name, and only when the user presses it. So does the button *Install the engine*, with the
list of the version of the interface. `Install-Omphys.ps1` reads the release list from
the GitHub API and downloads the release files from GitHub (covered by the
[GitHub Privacy Statement](https://docs.github.com/en/site-policy/privacy-policies/github-general-privacy-statement)),
and `wsl --install` / `wsl --update`, when the script has to run them, contact Microsoft's
servers as WSL itself does. Installing Python packages from PyPI or conda-forge follows the
policies of those services.

## Installation and removal

The installer says what it changes before changing it (`-WhatIf` prints it without
changing anything): a WSL distribution named `Omphys-<version>` (`Omphys` up to 1.4.0), its record in
`%LOCALAPPDATA%\Omphys\engines` and the file `%APPDATA%\Omphys\engine.json`. It then removes the older Omphys
engines, after asking and after copying the files kept inside them to *Documents*.
`Install-Omphys.ps1 -Uninstall` removes the engines, their records and that file
([Use Omphys on Windows](how-to/use-on-windows.md)).

The button *Update* of the interface runs these two installers, after checking them against the signed list, and
then removes the version it replaces ([what it does](how-to/use-the-gui.md#update-with-the-button)).
The button *Install the engine* runs only the second, after the same checks, and says before that Windows may ask for permission, to
install WSL, and for a restart ([what it does](how-to/use-on-windows.md#install-omphys)).

The installer of the interface writes its own folder, a Start menu entry, a desktop shortcut and the entry in the list of
installed programs of Windows; its uninstaller removes them.

## Reporting a problem

To report a signed file that misbehaves, a signature that does not verify or a suspected
violation of this policy, open an issue at
<https://github.com/janioanselmo/Omphys/issues>. The maintainers help SignPath
Foundation investigate any complaint.
