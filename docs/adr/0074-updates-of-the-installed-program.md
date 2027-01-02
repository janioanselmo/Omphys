# ADR 0074: The interface tells of a new version and, when asked, installs it and then removes the old one

- **Status:** Accepted (Jânio, 2026-12-28: *"sim para as cinco perguntas"*)
- **Date:** 2026-12-28
- **Ticket:** `AUTO_UPDATE`
- **Relates to:** ADR 0016 (releases), ADR 0030 (installers; amends its answer 2), ADR 0036
  (interface), ADR 0050 (third-party tools), the [code signing policy](../code-signing-policy.md)

## Context

The author asked that a new version always remove the old one, and that the programs update
themselves (Jânio, 2026-12-28). The solution is also to be the model for other programs of his; in
alarms and medical devices it may only tell that there is a new version.

Read in the repository and in the release 1.3.1 on 2026-12-28:

- **Interface on Windows:** a folder per version, `%LOCALAPPDATA%\Programs\omphys-gui-X.Y.Z`, with
  its own uninstaller. Installing one leaves the previous one. The installer has 362 MB and takes
  1.1 GB installed. Installation and removal without questions (`/S`) are already tried in CI.
- **Engine on Windows:** the WSL distribution `Omphys`, from a file of 1.0 GB. `Install-Omphys.ps1`
  removes the old one **before** it installs the new one: if the installation then fails, there is no engine.
- **Who finds the engine:** the interface and the FreeCAD add-on read the name of the distribution
  from `engine.json`. The name `Omphys` is not fixed in them.
- **Linux and macOS:** one installer with engine and interface, a folder per version, which writes
  `engine.json` as it installs, unless told not to.
- **Trust:** nothing is signed yet. `Omphys-X.Y.Z-SHA256SUMS.txt` is next to the files. It shows a
  damaged download, not an exchanged one: whoever can change the file can change the sum. The
  `digest` that GitHub's API gives for each file has the same limit.
- **Release:** `release.yml` publishes the release first and attaches the installers afterwards, so for
  some time the latest version has no installer. Immutable releases are turned off in the repository.
- **Promise:** the code signing policy says that the program sends nothing to other systems unless
  the user asks for it.

A release may also correct wrong results, as 1.3.1 did. Knowing of it matters more here than having
the newest buttons.

## Decision

Omphys gets a small updater of its own: a **signed list of files** published with each release, a
**notice** in the interface, and, on Windows, a **button** that installs the new version beside the
old one, opens it, and only then removes the old one. Nothing is installed without that click.

### 1. Where the news comes from, and what is sent

Each release carries `omphys-update.json`: version, date, link to the notes, whether it corrects
results, and for each installer its name, size, SHA-256 and the disk space it needs. The interface reads it at
the fixed address `https://github.com/janioanselmo/Omphys/releases/latest/download/omphys-update.json`
([GitHub's documentation](https://docs.github.com/en/repositories/releasing-projects-on-github/linking-to-releases)).

- **Not the API:** without a login it allows
  [60 requests an hour for each IP address](https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api),
  which a university shares among many people.
- **Sent:** an ordinary download request with the fixed name `Omphys`: no version, no identifier,
  nothing about the user or the models. GitHub sees the IP address, as in any visit.
- **Pre-releases** are never "latest" on GitHub, so nobody is offered one. The updater compares the
  versions itself and never offers an equal or older one.
- **Without a network,** or with an answer that is missing or not understood: no message. The menu
  *Help → Check for updates* does say what failed.

### 2. When, and how to turn it off

The second time it opens, the interface asks once: *"Check for new versions, at most once a day?"*
Before the answer nothing is sent, so the promise of the policy stays true; its text
changes in the same pull request. The choice is in *Help*, and an environment variable turns the
checks off for a whole laboratory. The check runs after the window is open, does not hold it, and counts
as the check of the day even if it fails. The notice is a bar, not a dialog, with *What is new*, *Update*, *Later*
and *Skip this version*; a version that corrects results says so.

### 3. What makes a file trusted

| Protection | Against | Without another program on the user's PC |
| --- | --- | --- |
| HTTPS and SHA-256 from the same place | a damaged download | yes |
| [Immutable release](https://docs.github.com/en/code-security/concepts/supply-chain-security/immutable-releases) | files exchanged after publication | nothing to check; GitHub enforces it |
| [Attestation](https://docs.github.com/en/actions/concepts/security/artifact-attestations) | a file not built by our workflow | no: checked with `gh`, or with the Sigstore library |
| Windows signature (SignPath), when granted | a changed `.exe` or `.ps1`; not the `.wsl` | yes, Windows checks it |
| **List signed with a key kept outside GitHub** | all of these, and a taken GitHub account | yes, with the `cryptography` package |

The button needs the last one. `omphys-update.json` is signed with Ed25519; the interface carries the
public key and refuses a list without a valid signature. One signature covers the `.exe` and the
`.wsl`, through their SHA-256. Attestations do not replace it: they say which
workflow built a file, and whoever controls the account can run a workflow. They are published
too, because they are cheap and the author's command can check them before signing.

- The private key stays with the author, with a password and an offline copy, never in GitHub.
  A second public key, whose private half is kept apart, is built in from the start, to replace a lost one.
- A release becomes: the workflow makes a **draft** with every file; the author runs one command
  that checks the files, signs the list and publishes. This also ends the time without
  installers, and is the order GitHub recommends for immutable releases.
- `cryptography` is `Apache-2.0 OR BSD-3-Clause`: class 1 of ADR 0050, a dependency of the interface.
- When SignPath signs the installers, their signature is required as well. SignPath's certificate
  is [issued to the foundation](https://signpath.org/terms), not to Omphys, so it does not replace our key.

What stays: a key stolen from the author's PC. And an attacker who controls the account can
hide a new version, though not offer a false one.

### 4. Interface and engine together

One list has one version for both, and the button replaces both. If only the interface is
installed, only it is replaced. An engine that our installer did not make (Docker, a
developer's environment) is not touched: the notice gives the commands instead of the button.

The new engine is a distribution **with the version in its name**, `Omphys-1.5.0`, so that both
exist until the new one has been tried. WSL has no documented command to rename a distribution. `engine.json`,
replaced in one operation, says which one is in use; the interface and FreeCAD follow it. The existing
`Omphys` is removed like any other old version. `Install-Omphys.ps1` gets the same order, so that
updating by hand is safe too.

### 5. The order, and what happens if it stops

A file in `%LOCALAPPDATA%\Omphys\updates` records each step before it begins. The next interface to
open, of either version, reads it and finishes or undoes. Nothing old is touched before step 6.

| Step | If it fails, or the power goes |
| --- | --- |
| 0. Ask for unsaved work to be saved; refuse during a run; check the disk space for downloads and both installations | nothing was done; says how much space is missing |
| 1. Download to a `.partial` file | the old version goes on; the file is deleted and the download starts again |
| 2. Check the signature, size and SHA-256 (the SHA-256 again just before running the file) | the file is deleted, with a clear message; never "install anyway" |
| 3. Install the interface in its new folder and the engine under its new name | the new, incomplete ones are removed; the old ones are intact |
| 4. Try them: `omphys --version` in both, and a small model solved by the new engine | as in step 3 |
| 5. The old window opens the new one with the same model, and waits for it to say that it works | the new one is closed and removed; the old window was never closed |
| 6. `engine.json` points to the new engine; the old window closes | the next start completes this, or keeps the old engine if the new one does not answer |
| 7. The new one removes the old interface (its own uninstaller) and the old engine | tried again at the next start; the new version is already in use |

- **Replacing a program in use** is not needed on Windows: each version has its folder, and
  the old one is removed after its process has ended.
- **Runs** may come from another window, a terminal or FreeCAD. Step 7 waits while any process
  of the old folder, or the old distribution (`wsl --list --running`), is in use.
- **The user's files.** Unregistering a distribution
  [loses everything in it](https://learn.microsoft.com/en-us/windows/wsl/basic-commands). Before
  step 7 the updater looks for files that did not come with it (home folders first, without caches). If
  there are any, it copies them to `Documents\Omphys\from-X.Y.Z`, checks the copies, and says where
  they are. If the copy fails, the old engine stays and the user is told. The same goes for a model or
  result saved in the program's folder, which the uninstaller deletes.
- **Older versions** left by earlier installations are offered for removal at the same point.

### 6. Other ways of installing: only the notice

The installers leave a small file that says how the program was installed. Without it, the updater looks
at the environment and shows the command; it never changes an environment it did not make.

*Note (2026-12-28, part 2):* no new file was needed. Every installer already leaves `share/omphys/licences.md` in its folder, and
nothing else puts it there, so that is what tells an installed program; a test checks that the three installers go on
doing it.

*Answers of Jânio (2026-12-28, during part 2):*

- `corrects_results` is `true` also in the versions after the one that made the correction, because a user may skip
  versions. Their notes say which versions gave wrong results and what was corrected. The format does not change.
- A question closed without an answer comes once more, at the next opening, and then never again; *No* is an answer.
  An opening in which the question was not shown does not count. The menu *Help* turns the checks on at any time.
- On Windows too the notice has a *Download* button, which opens the address of the installer in the browser, until
  *Update* takes its place (part 5).

| Installed with | Notice |
| --- | --- |
| pip, uv, conda | the upgrade command of that tool, for all the `omphys` packages installed |
| Docker | `docker pull ghcr.io/janioanselmo/omphys:X.Y.Z` |
| FreeCAD add-on | FreeCAD's Addon Manager updates the add-on; its engine check, which already compares versions, says how to update the engine |
| Linux and macOS installers | link to the new installer, and how to remove the old folder. The button can come later: the folders are per version there too, and `OMPHYS_NO_ENGINE_FILE=1` already keeps the installer from changing `engine.json` before the trial |
| A checkout of the repository | nothing |

### 7. For the other programs

The code lives in `omphys_gui/update/`, in two parts without Qt and without imports of the rest of Omphys (checked by
import-linter): `notice` (read, check the signature, compare) and `install` (steps 0 to 7, with
the names, folders and trials given by the program). A program that may only tell takes `notice` and does **not contain**
`install`: there is no option to turn on by mistake. A program in another language
reuses the format of the list and its test files. It becomes a package of its own when a second program uses it.

### 8. Tests

- **Unit:** false signature, other key, changed file, older version, no network, no space, and a stop
  after each step of the table, with `wsl.exe` replaced, as the tests of `Install-Omphys.ps1` do.
- **CI, from one version to the next** (`installer-windows.yml`): install the last published version,
  update it to the installer just built, from a local server and with a test key given by the test
  program and not by a setting of the product; then check that one folder, one shortcut and one entry in the list of
  programs remain, and again with the process killed at each step.
- **To measure:** whether GitHub's Windows runner can run WSL 2 (if not, the engine is updated for real on
  the author's PC before the release); the disk space of the distribution (the Linux installation, with the
  interface, took 3.3 GB in version 0.1.0); the total time; whether SmartScreen warns about an installer that the interface downloaded.

### Note of 2026-12-28: how part 4 does the steps

- **The engine file changes once.** `Install-Omphys.ps1` replaced `engine.json` as it ended, before the
  new interface had opened. It has a new option, `-EngineFile <file>`: it installs and tries the engine,
  and writes the engine file there. Step 6 is then one replacement of a file, without WSL. The other
  way, to let the script replace it and put the old one back until step 6, has two more changes, and a stop
  between them leaves the old interface with a new engine that nobody chose. The text of the file
  is kept in the record, so step 6 needs nothing else.
- **The engine is installed before the interface,** and an undoing removes it after the interface. The
  shortcut belongs to the new interface as soon as it is installed: whoever opens it after a stop finds its
  engine already tried, and the update goes on from there instead of being undone.
- **"It works"** is a file: the new interface finds the record, sees that it is the one installed, and writes
  the number of the update in `opened.json`. No argument is needed, which an older version might refuse.
- **The record** is `update-1.json`; the number is that of the format. A version that finds another one
  touches nothing. A file held open (`lock`) keeps a second window out, and Windows frees it if the program ends.
- **An installer that began is not killed,** also when the user cancels: WSL would go on with half of it.
  It ends, and is then undone. If the program closes, the next start waits for the installer to end.
- **An interface without its uninstaller,** left by a stop at the end of the installation, may already
  have the shortcut: the shortcut goes back to the version that stays before the folder is deleted.
- **What does not go in three starts** (a new version that is in use, or an engine that does not answer) is left
  installed, and the update is over. The old version is in use, as before.

### Note of 2026-12-28: how part 5 does the button

- **Unsaved work is asked about before the new version opens,** and not at step 0. The downloads and the installation
  take minutes in which the user goes on working, so only the last question counts. A run that began meanwhile is waited for.
- **While the new version opens, the old window can only cancel.** A change made there would not reach the new
  window, which has already read the model. If the new version does not open, everything can be used again.
- **"It works"** is said once the forms are there, that is, once the modules were imported. A window without them does
  not say it, and the old version undoes the update.
- **The commands take the place of the button** when the engine in use is not ours, when the user chose the engine in the
  settings of the interface, when `engine.json` cannot be read, and when the folder of the programs cannot be written to
  (an installation for all users). Without any engine, the button replaces the interface alone.
- **One message at a time.** While `update-*.json` is there, neither the older versions nor the notice of the day
  have their turn; they come when the message about the update is closed.
- **An old window opened after the update** has a button that opens the new one; it does not change by itself.

### Note of 2026-12-28: part 6, from one version to the next in the CI

`installer/windows/tests/smoke_versions.py` updates a runner of GitHub with the button of the window, the real installers
and the real WSL. The answer to *To measure* is that the runner can do it all.

- **What is not real:** the server and the key are of the test; the `.wsl` of the next version is the published one under
  the next number; and the old interface is that of the pull request, because 1.4.0 has no button.
- **Killed at each step,** with the process of the window ended by force: in the download, while the script installs the
  engine, while the installer of the interface runs, before the trial, before the new window opens, while it opens, before
  the engine file changes, in both removals, and while undoing. The next start always finished or undid the update.
- **Measured once:** 6.8 GB used at the most, for 7.6 GB asked for. Of `MARGIN` (1.2), 1.05 was needed, so it stays. The new
  window said that it works after 3 s. `OPEN_TIMEOUT` (300 s) stays too: a runner has a fast disk, and its files had just been
  written; a user's PC may be much slower, and waiting does no harm. Installing took 2 min 15 s and removing the old version 31 s.
- **Whom to trust as the server** goes from the source of the list to the downloads. In the program that is always the
  system's authorities; the test changes it from outside, in Python, and there is no setting, file or variable for it.
- **An old version that can never be removed** ended no update: each start tried again. After three starts the update is
  over, the bar says so once, and *Help → Remove older versions...* is left. A start in which the program was closed before
  the end does not count.
- **Still to be seen with the next published version:** the download from GitHub, the author's key, SmartScreen, and the
  first update of a user, which can only be from the version after 1.4.0 to the one after that.

### Addendum of 2026-12-29: the button *Install the engine*

- **Status of this addendum:** accepted (Jânio, 2026-12-29: *"Confirmo TUDO!"*), with the four suggestions at its end.

**Why.** Who installs the interface for the first time still had to download a second file, open PowerShell and paste a command.
Most beginners would stop there. The interface already carries `Install-Omphys.ps1`, the keys and the code that downloads and checks.

**What.** Where our Windows installer made the interface, there is no `engine.json`, and the user chose no engine by hand,
the bar of the updates offers the engine: at the start, when a run needs it, and in the menu *Run*. One click does the rest. Seeing the geometry
and the mesh needs no engine: the interface has its own Gmsh.

1. **Look, by reading only:** version of Windows, processor, virtualization. What cannot be read stops nobody. `wsl.exe` is not run to
   know whether WSL is there: the one that comes with Windows may offer to install it. The registry tells.
2. **The signed list of the same version** as the interface, at `releases/download/vX.Y.Z/omphys-update.json`, with the keys and checks of section 3.
   A list with a good signature and another version is refused: it would bring an older engine. No list: a development version, and the
   bar points to the guide.
3. **The room on the disk,** and only then a change: `Install-Omphys.ps1 -PrepareWsl` installs WSL if it is missing. Windows asks for its
   permission right after the click, not after 1 GB.
4. **Download and check** size and SHA-256, as in an update.
5. **A restart,** if WSL needs one. A note in the folder of the updates says that it was asked for. The next opening offers *Continue*, and reads
   the list again: the note and the kept file are never trusted, the file is compared with the signed list. Nothing starts with Windows.
6. **Check again and install,** with the script of an update, and `-KeepOld`: nothing that is there is removed. The engine file is written only after
   the engine solved a model.

**What does not change:** nothing downloaded is run without the check; the lock is that of the updates, so the two never work at once; no
setting of Windows is changed, but the installation of WSL that Windows itself asks about. *Cancel* counts until the script installs the engine.

**The script** also learned that WSL can be there without the *Virtual Machine Platform* of Windows, or wait for the restart that brings it. WSL looks for
its service `vmcompute`, and so does the script. Before, it went on and failed in the import.

**Language.** The interface now follows the language of the system in Portuguese too (ADR 0073): the author used it and approved it. A test lets no
text be without a translation.

**Not proven until a clean Windows is used:** the question of Windows asked by a program without a window of its own, `wsl --install` started by it, the restart, the time, and the
messages of `wsl.exe` where WSL never was. The procedure is in [how to maintain](../how-to/maintain-and-update.md#try-the-first-installation-on-a-clean-windows).

**Questions for the author**, answered by Jânio on 2026-12-29: yes to the four, as suggested.

1. The offer comes at each opening until there is an engine. *Suggestion:* yes, with *Later*; without an engine nothing runs.
2. No *Cancel* while the engine is installed, some minutes. *Suggestion:* yes; half of it would go on inside WSL.
3. A complete download stays on the disk (1 GB) if the installation fails or the user chooses *Later* after a restart. *Suggestion:* yes; it saves the
   second download, and *Cancel* deletes it.
4. The engine goes to the disk of the user folder; another disk needs the command. *Suggestion:* yes for 1.6, and ask again after the first testers.

### Addendum of 2027-01-01: candidates, the next major version, and a removal that stands still

**Status of this addendum:** accepted with the plan of 2.0 (Jânio, 2026-12-31 and 2027-01-01: 1.7, then 2.0.0rc1, then 2.0.0).

**A candidate is offered to nobody.** It is written `2.0.0rc1` everywhere (PEP 440), and is a pre-release on GitHub, so
`releases/latest` never leads to it. It does have a signed list, at its own address, because its interface installs the engine from
there. So the field `version` of format 1 also takes `X.Y.ZrcN`, and only there. The format keeps its number: a version up to 1.6.3 refuses
such a list, which is what is wanted if one came to the latest address by mistake, and the later ones read it and offer nothing. Who has the candidate gets
2.0.0 as any other update, which removes the candidate; but the engine of a final version that the candidate was using stays, because
the interface beside it is still installed. In the same way, removing by hand the engine in use (`-Uninstall -Version`) gives its place to the newest final
one that stays. A candidate does not offer at the start to remove older versions, interface
or engine, because who tries it goes on needing the final one; the menu still does, and 2.0.0 offers it again. *Not done:* a channel of candidates in the interface. It would need a second address and a setting, for some weeks a year.

**The next major version.** The CI goes from a published version to the next major one, and not any more to the next correction: it is the
widest jump, in the same time. What the old version asks of the new one cannot be corrected once it is published, so it is written down, and tested
with the texts of 1.x ([the list](../how-to/maintain-and-update.md#what-a-new-major-version-must-still-do)).

**A removal that stands still** was waited for 10 minutes. It happened twice in the CI of 2026-12-31. The list of processes of the second time showed why: Windows had made the
uninstaller, and it never ran, because the window was killed as it started it. It had no processor time, and its file held the folder until a restart. Starting it
without the shell made that rare, not impossible (six runs of the CI since then, none with it). Now:

- **work is waited for, not time:** the processor time of the uninstaller and of all that it starts (a job of Windows, without limits), and the files left in the
  folder. Without either for 60 s, it is given up, the bar says so, and the next start tries again. An uninstaller that works still has 10 minutes;
- **a process that never ran is ended** before a new attempt: no processor time, a few thousand cycles, 5 s old, and the very file of that
  folder. It did nothing, so nothing is lost; without this no later start could remove the folder;
- **any other is left alone,** as before. Where Windows asks for an administrator, a person may take long to answer, and the 10 minutes stay.

## Alternatives considered

Read in the official documentation and repositories on 2026-12-28.

| Option | Licence | Why not |
| --- | --- | --- |
| [WinSparkle](https://github.com/vslavik/winsparkle) 0.9.4 | MIT | The closest: signed with Ed25519. But it handles one installer, not the pair with the WSL engine, nor the trial and the removal afterwards; another native library, for Windows only |
| [Sparkle](https://sparkle-project.org/documentation/) 2.11.1 | MIT, parts under others | macOS only, for `.app` bundles; ours is a `.sh` with a folder |
| electron-updater 6.8.11 | MIT | See below |
| [winget](https://learn.microsoft.com/en-us/windows/package-manager/package/repository) | MIT (client) | Useful later as one more way to install: the SHA-256 is in Microsoft's repository, apart from ours. But each version waits for a validation there, the user starts the update, and it knows nothing of the engine or of a run |
| [MSIX and App Installer](https://learn.microsoft.com/en-us/windows/msix/package/signing-package-overview) | part of Windows | The package must be signed with a certificate the PC trusts, which we do not have; it would replace the present installer, and leaves the engine out |
| [tufup](https://github.com/dennisvang/tufup) 0.10.0 on [TUF](https://theupdateframework.io/docs/overview/) | MIT; Apache-2.0 or MIT | The strongest protection, also against hidden versions and stolen keys, but with several keys and lists to renew; by default it copies over the installed folder, with no step back; last release in 10/2025, fixed to an old version of TUF |
| conda | BSD-3-Clause | Our packages are not on conda-forge yet, `constructor` documents no update of an installation, and there is no engine for Windows |
| Only the SHA-256, no key | – | Simpler, and equal to today's download by hand. But one taken account would reach every user who clicks |

**electron-updater, with a public repository only for releases.** It works only in Electron programs, so
Omphys cannot use it, but it is the same idea: a list (`latest.yml`) beside the installers.

- **Without a code signature,** the stable version only compares the installer with the SHA-512 in
  `latest.yml`. If the program has no publisher name configured, the check of the Windows signature is
  [skipped without an error](https://github.com/electron-userland/electron-builder/blob/electron-updater%406.8.11/packages/electron-updater/src/NsisUpdater.ts).
  On macOS the program must be signed.
- Its own [documentation](https://github.com/electron-userland/electron-builder/blob/master/website/docs/features/signed-update-manifests.md)
  states the limit: whoever can change the list can point to any file with a matching sum. The next
  version (7, still a pre-release) refuses an update without a publisher name, unless this is turned off, and
  signs the list with Ed25519: the choice of section 3.
- **The separate repository** lets a program with private code publish without a password inside it, and
  keeps the right to publish apart from the right to change the code. It is good for such programs; Omphys is already public.
  It does not by itself protect the files if that repository is taken.

## Consequences

- One click updates everything, and at every point there is a version that works. The old version
  always goes, once the new one has opened.
- Both versions exist for a while: the downloads (1.4 GB) and two installations need free space.
- Each release needs the author's command. If both keys are lost, users must install by hand once.
- After publication a release is closed: a missing installer means a new version. The jobs that
  may fail today without holding the release (macOS, Windows) must end before it.
- The first version with the updater is still installed by hand; the button serves from the next one on.
- `wsl -d Omphys` stops working after an update; the guides must say how to find the name.
- The shortcut and the identity in the taskbar carry the version today, so a pinned icon would point
  to a removed folder. With one version installed, both can lose the number (part 3).
- Whoever needs an old version to repeat a study installs it again from its release.

## Parts, each one pull request

| Part | What | Needs |
| --- | --- | --- |
| 1 | Release as a draft with every file, attestations, `omphys-update.json`, the command that signs and publishes; immutable releases on | questions 1 and 2 |
| 2 | `notice`: check, question on the second start, bar, menu, text of the policy, commands for the other ways of installing | 1 |
| 3 | `Install-Omphys.ps1` in the safe order, with the version in the name; the interface offers to remove older versions; shortcut without the version | questions 3 and 4 |
| 4 | `install`: steps 0 to 7 with the record and the undoing, without a window; unit tests with a stop at each step | 3 |
| 5 | The button, its progress, and the exchange of windows | 2, 4 |
| 6 | CI from the last published version to the next | 5 |
| 7 | Later, if wanted: the button on Linux and macOS; winget | 6 |

Part 2 is already useful alone. Part 3 answers *"always remove the old version"* before there is a button.

## Questions for the author

Answered by Jânio on 2026-12-28: yes to the five, as suggested.

1. **Key:** do you accept to keep a signing key on your PC, with an offline copy, and to run one command at
   each release? *Suggestion:* yes. Without it the button would trust only the GitHub account; the
   notice (part 2) could still be made.
2. **First time:** ask once whether to check for new versions, or check from the start without asking?
   *Suggestion:* ask, on the second start; at most once a day. It keeps the promise of the signing policy.
3. **Name of the engine:** may the distribution be called `Omphys-X.Y.Z` instead of `Omphys`?
   *Suggestion:* yes. It is what allows the new engine to be tried before the old one is deleted.
4. **Files inside the old engine:** copy them to *Documents* and then remove the engine, or stop and ask?
   *Suggestion:* copy, check the copy, remove and tell; stop only if the copy fails.
5. **Reach:** the button only on Windows at first, and only the notice on Linux, macOS, pip, conda and
   Docker? *Suggestion:* yes, and decide part 7 after two or three releases with the button.
