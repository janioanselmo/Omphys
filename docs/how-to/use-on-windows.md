# Use Omphys on Windows (WSL2)

FEniCSx does not run natively on Windows, so the solver runs inside WSL2
(Windows Subsystem for Linux). The core (`omphys validate`, `omphys modules`)
also runs natively on Windows with `uv`.

The [desktop interface](use-the-gui.md) does run natively, and installs the solver, which it calls the
*engine*, with a button.

## Install Omphys

1. **Install the interface:** download `Omphys-GUI-<version>-Windows-x86_64.exe` from the
   [latest release](https://github.com/janioanselmo/Omphys/releases/latest) and open it
   ([more about it, and about the warning of Windows](#install-the-desktop-interface)).
2. **Open Omphys.** It is in the language of Windows, if that is English, Spanish or Portuguese; *Edit → Preferences* changes it.
3. **Press *Install the engine*,** in the bar at the top. You can go on building a model meanwhile.
4. If Windows asks for permission, choose *Yes*. If Omphys asks for a restart, choose *Restart*, and not *Shut down*,
   and open Omphys again: press *Continue*, and it goes on from there, without a new download.
5. When the bar says *Ready*, models run.

The button is there from version 1.6.0 on. It needs Windows 11, or Windows 10 version 2004 (build 19041) or later, a 64-bit
Intel or AMD processor, 6 GB free on the disk, and downloads 1 GB (measured in version 1.5.0). If something is
missing, it says so before the download.

*Later* closes the bar. It comes back when you run a model, the next time Omphys opens, and with *Run → Install the
engine...*. *Cancel* gives up until the installation itself begins, which takes some minutes and goes to its end.

**What it does.** It reads the version of Windows, the processor, the virtualization, WSL and the free disk, and
changes no setting. Then it reads the list of files of its own version, signed by the project, runs the `Install-Omphys.ps1`
that came with the interface, first to install WSL if it is missing, and then, with the engine whose size and SHA-256 are those
of the signed list, to install it ([ADR 0074](../adr/0074-updates-of-the-installed-program.md)). Nothing starts with Windows.

Other ways to have an engine:

- **[With a command](#install-one-step)**, for whom has no interface, or to choose the options.
- **[Developer setup](#developer-setup)**: your own Ubuntu in WSL with an
  editable install from a checkout, to change Omphys and run its tests.
- **Docker**: [Use Omphys in FreeCAD](use-omphys-in-freecad.md), section 1.

## If the engine does not install

The bar says what is in the way. *View → Log* has the details.

- **Virtualization is turned off.** It lets the processor run a second system beside Windows, and WSL needs it. It is
  turned on in the setup of the computer (BIOS or UEFI), not in Windows:
  1. To see if it is on: Ctrl+Shift+Esc, *Performance*, *CPU*. Look for *Virtualization*.
  2. To open the setup: *Settings → System → Recovery → Advanced startup → Restart now*, then *Troubleshoot → Advanced options → UEFI Firmware
     Settings → Restart*.
  3. Look for *Intel Virtualization Technology*, *VT-x*, *AMD-V* or *SVM Mode*, turn it on, save and leave. The place
     changes with the maker: [Microsoft has a page with the links](https://support.microsoft.com/windows/enable-virtualization-on-windows-c5578302-6e43-4b4b-a449-8ced115f58e1).

  Change nothing else there. If the computer is of a company or a school, ask its technical support.
- **Windows did not install WSL.** It needs an administrator once. If Windows asks for a password that you do not have, call who takes
  care of the computer: after `wsl --install --no-distribution` as administrator, and a restart, the button needs no permission.
- **The question of Windows does not appear.** It may be waiting in the taskbar, as a shield that flashes.
- **There is not enough room.** The engine goes to the disk of your user folder, usually `C:`. The command has
  `-InstallLocation` for another disk.
- **This is a development version.** Its engine was not published: use one of the other ways above.
- **It still does not work.** [Open an issue](https://github.com/janioanselmo/Omphys/issues) with the text of the bar and of the log.

## Install (one step)

This is the command that the button runs. You need it only without the interface, or for its options.

Needs Windows 11, or Windows 10 build 19041 or later, on a 64-bit x86 PC with
virtualization enabled in the firmware. Download `Install-Omphys.ps1` from the
[latest release](https://github.com/janioanselmo/Omphys/releases/latest), check
its SHA-256 against the one in the release notes (the script is not signed yet; see the
[code signing policy](../code-signing-policy.md)), and run it from the download folder in PowerShell (not as administrator):

```powershell
Get-FileHash .\Install-Omphys.ps1 -Algorithm SHA256   # compare with the release notes
powershell -ExecutionPolicy Bypass -File .\Install-Omphys.ps1
```

It checks Windows and WSL, downloads `Omphys-<version>.wsl` (about 1 GB, *to
measure*) and checks its SHA-256, installs it as the WSL distribution `Omphys-<version>`,
tries it (`omphys --version` and a small model), and writes `%APPDATA%\Omphys\engine.json`,
through which the [interface](use-the-gui.md) and the [FreeCAD add-on](use-omphys-in-freecad.md)
find the engine. Up to 1.4.0 the distribution was called `Omphys`, without a version.

- **WSL missing, or the *Virtual Machine Platform* of Windows off:** the script runs `wsl --install --no-distribution`, which asks
  for administrator rights once. If Windows then needs a restart, the script says
  so (exit code 4): restart and run the same command again; it continues.
- **WSL older than 2.4.4** (no `wsl --install --from-file`): it runs
  `wsl --update`.
- **Updating:** run the script of the new version. See [the next section](#update-the-engine).
- **Options:** `-Version 1.0.0` (default: the latest release), `-Force` (yes to every
  question), `-WhatIf` (dry run: check and resolve, change nothing),
  `-KeepOld` (do not remove the older engines), `-RemoveOld` (only remove them, install nothing),
  `-PrepareWsl` (only check Windows and WSL, and install WSL if it is missing),
  `-EngineFile <file>` (install and try the engine but do not use it yet: its engine file goes there),
  `-InstallLocation D:\WSL` (where the virtual disks go, each in a folder with the name of its engine),
  `-KeepDownload`, `-WslFile <file>` with `-Sha256 <hex>` (a `.wsl` already on
  disk, e.g. the `engine-assets` artifact of the *Engine image* workflow; the
  `SHA256SUMS` file next to it is used if present), `-Uninstall` (removes every Omphys engine, or
  the one of `-Version`, after asking, and the engine file if it points to it; if the one of `-Version` was in use,
  the newest final version that stays is used from then on).
- **A shell in the engine:** `wsl -d Omphys-<version>` (`wsl --list` shows the names); the first time it
  asks for a Linux user name. Administrator tasks: `wsl -d Omphys-<version> -u root`.

Exit codes: 0 done; 2 unsupported Windows; 3 WSL missing or too old; 4 restart
Windows and run again; 5 release or download failed; 6 SHA-256 mismatch or no
checksum; 7 cancelled; 8 the WSL import failed; 9 the new engine failed its trial;
10 the engine file was not written; 11 `-Uninstall` left an engine it should have removed;
12 the new engine is in use, but an older one could not be removed; 1 anything else.
After 5 to 10, the engine you had is still in use.

Docker is the alternative ([Use Omphys in FreeCAD](use-omphys-in-freecad.md),
section 1).

## Update the engine

The button *Update* of the interface runs this script too, and then these steps are not needed
([Update with the button](use-the-gui.md#update-with-the-button)). By hand:

The script does not touch the engine you have until the new one has solved a model
([ADR 0074](../adr/0074-updates-of-the-installed-program.md)):

1. It asks once whether to go on, if there are older engines to remove.
2. It installs the new one beside the old one, and tries it. If anything fails up to here, the new one is
   removed and all is as before.
3. It replaces `engine.json`: from here on the interface and FreeCAD use the new engine.
4. It looks for files of yours in the old one, copies them to `Documents\Omphys\from-<version>`, checks
   the copies, says where they are, and only then removes the old engine.

While it copies, the folder is called `from-<version>-incomplete`. If one with that name stays after a power
cut, the old engine still has the files, and the folder can be deleted.

Both engines are on the disk for some minutes, so it needs room for a second one.

- **An old engine stays** if something runs in it, if a copy fails, or if WSL does not answer. The script says
  which and why (exit code 12), and the new engine is in use all the same. Close what uses the old one and run
  `.\Install-Omphys.ps1 -RemoveOld`, or use *Help → Remove older versions...* in the interface.
- **What it looks for:** every file in the home folders (`/home`, `/root`), and those elsewhere that did not
  come with the engine or changed since. It leaves out caches, links to other places, and the folders of the
  system: `/tmp`, `/var`, `/etc`, `/run`. Models and results are still safer on the Windows drives
  (`/mnt/c`, `/mnt/d` inside WSL).
- **What it never removes:** a distribution that this script did not install, whatever its name. It knows its own by the
  records in `%LOCALAPPDATA%\Omphys\engines`, and the `Omphys` of 1.4.0 and before by what is inside.
- **The same version again:** the second one is called `Omphys-<version>-2`, because WSL cannot
  rename a distribution, and the first is then removed.
- **If you typed the name `Omphys`** in the settings of the FreeCAD add-on or of the interface, instead of
  leaving them to the engine file, change it to the new name, or clear it.

## Install the desktop interface

`Omphys-GUI-<version>-Windows-x86_64.exe`, attached to the
[releases](https://github.com/janioanselmo/Omphys/releases) from 1.3.0 on, installs the
[interface](use-the-gui.md) with everything it needs (Python, Qt, VTK, Gmsh and the Omphys
modules), without a network connection. It is a
362 MB file, takes about 40 s to install and 1.1 GB of disk (measured on 26/12/2026 on a runner of GitHub).

1. **Check the download.** The installer is not signed yet
   ([code signing policy](../code-signing-policy.md)): its SHA-256 must be the one in the release notes.

   ```powershell
   Get-FileHash .\Omphys-GUI-<version>-Windows-x86_64.exe -Algorithm SHA256
   ```

2. **Run it.** For a program without a signature, Windows (SmartScreen) shows *Windows protected your
   PC*. If the SHA-256 is right, choose *More info* and then *Run anyway*; if it is not, delete the file
   and [open an issue](https://github.com/janioanselmo/Omphys/issues).
3. Keep *Just Me*: it needs no administrator rights. The default folder is
   `%LOCALAPPDATA%\Programs\omphys-gui-<version>`. Another one must be empty; spaces
   and accents are fine.
4. **Open it** from the desktop or the Start menu: *Omphys*, in the folder *Omphys GUI* (up to 1.4.0,
   *Omphys \<version\>*, in the folder *Omphys*), with the icon of Omphys (an O
   crossed by a wave). To keep it in the taskbar, right-click the shortcut and choose *Pin to taskbar*.
5. **Install the engine**, which solves the models, with the button *Install the engine* ([above](#install-omphys)); in
   1.5.0 and before, with `Install-Omphys.ps1` ([the command](#install-one-step)), in the same version. The interface finds it through `%APPDATA%\Omphys\engine.json`; *Check engine*, in
   its engine settings, tests it. Without the engine you can build and check a model, and see its geometry, but not run it.

- **Command line:** `omphys validate` and the commands that need no engine are in
  `%LOCALAPPDATA%\Programs\omphys-gui-<version>\Scripts\omphys.exe`. The installer does not change the
  `PATH`, nor any Python you have.
- **Without questions:** `Omphys-GUI-<version>-Windows-x86_64.exe /S`, and `/D=<folder>` last, without
  quotes, for another folder.
- **Update:** the button *Update*, in the bar that tells of a new version, replaces the interface and the engine
  ([how it goes](use-the-gui.md#update-with-the-button)). It is there in the versions after 1.4.0.
- **Update by hand:** install the new version, which has its own folder. The shortcut *Omphys*, and the icon you
  pinned to the taskbar, open the version installed last. The first time it opens, the interface offers to remove the
  older versions, of the interface and of the engine; later, *Help → Remove older versions...* does the same. It always
  asks, copies files of yours from inside them to `Documents\Omphys\from-<version>` first, and leaves
  a version that is open. If you close the interface while it removes a version, a copy that is not finished is deleted
  and that version stays; an uninstaller that already began ends by itself.
- **Go back:** if you uninstall the version installed last and an older one is still there, the shortcut opens that one
  (from the version after 1.4.0 on).
- **Uninstall:** *Settings → Apps → Installed apps → Omphys GUI \<version\>*. It deletes the **whole folder**
  of the program: do not keep models in it. It leaves the settings of the interface
  (`HKEY_CURRENT_USER\Software\Omphys`), the small folders that Gmsh and matplotlib make in your profile
  (`%APPDATA%\fltk.org`, `%LOCALAPPDATA%\matplotlib`), the copies of models and studies not saved after a crash
  (`%LOCALAPPDATA%\Omphys\unsaved` and `unsaved-studies`), the engine and its `engine.json`
  (`Install-Omphys.ps1 -Uninstall` removes the last two).
- **Licences:** `share\omphys\licences.md` in the program's folder, also attached to the release, lists every
  package with its licence and where its source is; Gmsh is under the GPL and Qt under the LGPL, and their
  texts are in `share`.

## Developer setup

### 1. Install WSL2 with Ubuntu (once)

In PowerShell as administrator:

```powershell
wsl --install -d Ubuntu
```

Restart if asked and create a Linux user. Check with `wsl -l -v` (version 2).

### 2. Create the FEM environment

Open Ubuntu (or run `wsl` in a terminal), go to the repository, which Windows
drives expose under `/mnt` (e.g. `F:\Projects\Omphys` is `/mnt/f/Projects/Omphys`),
and run:

```bash
bash scripts/setup-wsl.sh
```

The script needs no `sudo`. It installs micromamba in `~/.local/bin`, creates
the conda-forge environment `omphys` (FEniCSx, PETSc, MPICH, Gmsh, PyVista;
about 1 GB) in `~/micromamba`, installs Omphys in editable mode and runs the
integration tests. Running it again updates the environment.

### 3. Use it

```bash
export MAMBA_ROOT_PREFIX=~/micromamba
eval "$(~/.local/bin/micromamba shell hook -s bash)"
micromamba activate omphys

omphys validate examples/thermal/copper_slab/model.yaml
omphys run examples/thermal/steel_wall/model.yaml   # see "Run a model"
pytest -m integration                 # FEM stack checks
mpirun -n 4 python -m pytest -m integration
```

Without activating, prefix single commands with
`~/.local/bin/micromamba run -n omphys`.

## Notes

- Files under `/mnt/c`, `/mnt/f`... are slower than the Linux file system. For
  large runs, write results to `~/` or copy the repository there.
- ParaView for Windows opens result files written inside WSL through
  `\wsl$\Ubuntu-26.04\home\<user>\...` (use your distribution's name).
- Checked on 2026-12-08 with Ubuntu 26.04 and dolfinx 0.11.0.

## If the antivirus complains

The programs of a Python environment on Windows (`omphys.exe`, `python.exe`, `pytest.exe` in the
`Scripts` folder) are small launchers without a code signature, made on your PC when the environment is
created. Some antivirus programs do not know them and hold them for analysis, run them apart from the
system, or show a warning, once for each new environment. In the case we looked into, the log of the
antivirus said "unknown program", and not that a virus was found.

- **Read the message.** An unknown or unsigned program is the case above. If it names a specific threat,
  do not make an exception: stop, and [open an issue](https://github.com/janioanselmo/Omphys/issues) with
  the message, the file and the version.
- **Check where it came from.** Install from [PyPI](https://pypi.org/project/omphys/) or from the
  [releases](https://github.com/janioanselmo/Omphys/releases), and compare the SHA-256 of what you downloaded
  from a release with its notes. The state of code signing is in the
  [policy](../code-signing-policy.md).
- **An exception is your choice.** If you make one, limit it to the folder of that environment, not to the
  disk or to every `python.exe`. The antivirus stops watching what is in that folder.
- **Reuse the environment.** Each new one brings new launchers, and new questions.

Inside WSL there are no such launchers, and the simulations run there.
