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

## Privacy

This program will not transfer any information to other networked systems unless
specifically requested by the user or the person installing or operating it.

Omphys collects no data: no telemetry, no usage statistics, no crash reports. The only
network access is what the user asks for: `Install-Omphys.ps1` reads the release list from
the GitHub API and downloads the release files from GitHub (covered by the
[GitHub Privacy Statement](https://docs.github.com/en/site-policy/privacy-policies/github-general-privacy-statement)),
and `wsl --install` / `wsl --update`, when the script has to run them, contact Microsoft's
servers as WSL itself does. Installing Python packages from PyPI or conda-forge follows the
policies of those services.

## Installation and removal

The installer says what it changes before changing it (`-WhatIf` prints it without
changing anything): a WSL distribution named `Omphys` and the file
`%APPDATA%\Omphys\engine.json`. `Install-Omphys.ps1 -Uninstall` removes both
([Use Omphys on Windows](how-to/use-on-windows.md)).

The installer of the interface writes its own folder, a Start menu entry, a desktop shortcut and the entry in the list of
installed programs of Windows; its uninstaller removes them.

## Reporting a problem

To report a signed file that misbehaves, a signature that does not verify or a suspected
violation of this policy, open an issue at
<https://github.com/janioanselmo/Omphys/issues>. The maintainers help SignPath
Foundation investigate any complaint.
