r"""Update an installed Omphys to the next version, for real, on a machine that may be changed.

The CI only (.github/workflows/installer-windows.yml): it installs, updates, kills and removes
Omphys, its engine in WSL and its shortcuts. The installers, WSL, the window and its button are the
real ones. Local are the server, which speaks HTTPS with a certificate made here, and the key that
signs the list, made here too: neither leaves this process and its temporary folder, but for the
public halves (``update_window.py``). The ``.wsl`` of the next version is the published one again,
under the next number; its interface is built with that number (job ``build``), which is that of
the next major version: the jump that may break something. The old one is this checkout, or a
published version::

    python smoke_versions.py <test>... --old <gui.exe> --new <gui.exe> --next X.Y.Z
        --engine <Omphys-A.B.C.wsl> --script <Install-Omphys.ps1 of A.B.C>

Each test begins with the old version in use, and one that undoes leaves it so.
"""

from __future__ import annotations

import argparse
import base64
import contextlib
import gzip
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from functools import partial
from pathlib import Path
from typing import Any

import psutil

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / "gui" / "src"), str(ROOT / "gui" / "tests"), str(ROOT / "scripts")]

import release_server as rs  # noqa: E402
import update_list  # noqa: E402

from omphys_gui.update import install_record as records  # noqa: E402
from omphys_gui.update import old_versions as old  # noqa: E402
from omphys_gui.update.install import MARGIN, MOST_TRIES, OPEN_TIMEOUT, Place  # noqa: E402
from omphys_gui.update.install_programs import Windows, environment  # noqa: E402

HERE = Path(__file__).resolve().parent
SHORTCUTS = ROOT / "installer" / "constructor" / "shortcuts.ps1"
LOCAL = Path(os.environ["LOCALAPPDATA"])
PROGRAMS = LOCAL / "Programs"
DOCUMENTS = Path.home() / "Documents"
ENGINE_FILE = Path(os.environ["APPDATA"]) / "Omphys" / "engine.json"
MINE = {"meus casos/simulação.yaml": "in the program", "root/casos/modelo.yaml": "in the engine"}
"""The files of the user inside the old version, which must never be lost."""

LONG = 1200.0


def say(text: str) -> None:
    """Print with the time."""
    print(f"{time.strftime('%H:%M:%S')} {text}", flush=True)


def summary(text: str) -> None:
    """Print, and add to the page of the run."""
    say(text)
    if page := os.environ.get("GITHUB_STEP_SUMMARY"):
        with Path(page).open("a", encoding="utf-8") as file:
            file.write(f"{text}\n")


def wait(what: str, ready: Callable[[], Any], timeout: float = LONG, pause: float = 0.05) -> Any:
    """Wait for something, and return it."""
    end = time.monotonic() + timeout
    while not (found := ready()):
        if time.monotonic() > end:
            raise TimeoutError(f"{what}: not in {timeout:.0f} s")
        time.sleep(pause)
    say(f"  {what}")
    return found


def powershell(command: str) -> str:
    """Run a command with the functions of the shortcuts, and stop if it fails."""
    text = f"$OutputEncoding = [Console]::OutputEncoding = [Text.Encoding]::UTF8\n. '{SHORTCUTS}'"
    code = base64.b64encode(f"{text}\n{command}\n".encode("utf-16-le")).decode()
    try:
        run = subprocess.run(
            ["pwsh", "-NoProfile", "-NonInteractive", "-EncodedCommand", code],
            capture_output=True,
            encoding="utf-8",
            env=environment(),
            check=False,
            timeout=LONG / 2,
        )
    except subprocess.TimeoutExpired as stuck:
        said = f"{stuck.stdout or ''}\n{stuck.stderr or ''}"
        raise TimeoutError(f"{command}: not in {LONG / 2:.0f} s: {said}") from None
    if run.returncode != 0:
        raise RuntimeError(f"{command}: {run.stdout}\n{run.stderr}")
    return run.stdout


class Window:
    """A window of the program with the driver in it."""

    def __init__(self, folder: Path, orders: dict[str, Any], model: Path) -> None:
        self.folder = Path(tempfile.mkdtemp(prefix="window "))
        self.log = self.folder / "log.txt"
        defaults = {"check": "", "update": False, "hold": "", "cancel": "", "run": False}
        content = {**defaults, "until": "", **orders, "log": str(self.log)}
        file = self.folder / "orders.json"
        file.write_text(json.dumps(content), encoding="utf-8")
        driver = str(HERE / "update_window.py")
        self.process = subprocess.Popen(
            [str(folder / "pythonw.exe"), "-s", driver, str(file), str(model)],
            cwd=Path.home(),
            env=environment(),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=(self.folder / "stderr.txt").open("wb"),
        )

    def lines(self, kind: str = "") -> list[dict[str, Any]]:
        """Return what it wrote, all or of one kind."""
        if not self.log.exists():
            return []
        text = self.log.read_text(encoding="utf-8")
        found = [json.loads(line) for line in text.splitlines(keepends=True) if line[-1] == "\n"]
        return [line for line in found if kind in ("", line["kind"])]

    def said(self) -> str:
        """Return all the messages of the bar."""
        return "\n".join(line["text"] for line in self.lines("bar"))

    def held(self) -> bool:
        """Whether it stopped where it was told to."""
        self.check()
        return bool(self.lines("held"))

    def check(self) -> None:
        """Stop the test if the driver failed, or the window went away by itself."""
        if self.lines("error"):
            raise AssertionError(self.story())
        if self.process.poll() is not None and not self.lines("closed"):
            raise AssertionError(f"it ended ({self.process.poll()})\n{self.story()}")

    def kill(self) -> None:
        """End the process as Task Manager does: nothing of it runs any more."""
        self.process.kill()
        self.process.wait(30)
        say(f"  killed the window ({self.process.pid})")

    def end(self, timeout: float = LONG) -> None:
        """Wait for it to close by itself."""

        def ended() -> bool:
            self.check()
            return self.process.poll() is not None

        try:
            wait("the window closed", ended, timeout, 0.2)
        finally:
            say(self.story())
        self.check()

    def story(self) -> str:
        """Return what happened in it; a download only by its first message."""
        told: dict[str, str] = {}
        for line in self.lines():
            text = re.sub(r"[\d.]+ [GM]B", "#", line["text"])
            clock = time.strftime("%H:%M:%S", time.localtime(line["time"]))
            told.setdefault(
                f"{line['kind']} {text}", f"    {clock} {line['kind']}: {line['text']}"
            )
        errors = (self.folder / "stderr.txt").read_text(encoding="utf-8", errors="replace")
        return "\n".join([*told.values(), errors.strip()])


class Pc:
    """This machine, with the old version, and the server of the next one."""

    def __init__(self, given: argparse.Namespace, server: rs.Server, folder: Path) -> None:
        self.given, self.server, self.temporary = given, server, folder
        self.old, self.new = PROGRAMS / "omphys-gui-old", PROGRAMS / f"omphys-gui-{given.next}"
        self.old_engine = "Omphys"
        self.new_engine = f"Omphys-{given.next}"
        self.place = Place(
            LOCAL / "Omphys" / "updates", old.record_folder(), ENGINE_FILE, DOCUMENTS, LOCAL
        )
        self.outside = Windows(self.place, ROOT / "installer" / "windows" / "Install-Omphys.ps1")
        self.model = folder / "Área de trabalho" / "açúcar e sal.yaml"
        self.model.parent.mkdir()
        script = files_of_the_program("engine_files.sh").read_text(encoding="utf-8")
        self.model.write_text(script.split("<<'END'\n")[1].split("\nEND")[0] + "\n", "utf-8")
        self.sizes: dict[Path, int] = {}
        self.engine_text = ""

    # ------------------------------------------------------------ the server
    def publish(self, engine: Path | None = None, interface: Path | None = None) -> None:
        """Serve the next version; other files than those of the list, if they are given."""
        version = self.given.next
        names = {
            f"Omphys-{version}.wsl": ("engine", self.given.engine, engine),
            f"Omphys-GUI-{version}-Windows-x86_64.exe": ("interface", self.given.new, interface),
        }
        here = self.server.source.address.removesuffix(rs.LIST)
        files = []
        for name, (part, listed, served) in names.items():
            with listed.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            self.server.answers[f"/{name}"] = served or listed
            files.append(
                {
                    "part": part,
                    "system": "windows-x86_64",
                    "name": name,
                    "url": f"{here}/{name}",
                    "size": listed.stat().st_size,
                    "sha256": digest,
                    "installed_size": self.installed_size(part),
                }
            )
        self.files = files
        self.server.serve(rs.list_of(version, files=files))

    def installed_size(self, part: str) -> int:
        """Return the size that the list of a release would give."""
        if part == "engine":
            path = self.given.engine
            if path not in self.sizes:
                self.sizes[path] = update_list.unpacked_size(path)
            return self.sizes[path]
        if self.old not in self.sizes:  # the two interfaces differ in a number
            every = old.long_path(self.old).rglob("*")
            self.sizes[self.old] = sum(f.stat().st_size for f in every if f.is_file())
        return self.sizes[self.old]

    # ------------------------------------------------------------ the old version
    def make(self) -> None:
        """Install the old version as its users did, with files of theirs in it."""
        say("Installing the old version")
        powershell(f"Install-Gui '{self.given.old}' '{self.old}'")
        # What Windows does when the user pins the icon to the taskbar.
        powershell(
            "New-Item -ItemType Directory -Force $Pins | Out-Null; "
            'Copy-Item $StartLink "$Pins\\Omphys 1.4.0.lnk"'
        )
        shell = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File"]
        command = [*shell, str(self.given.script), "-WslFile", str(self.given.engine), "-Force"]
        subprocess.run(command, check=True, env=environment())
        self.engine_text = ENGINE_FILE.read_text(encoding="utf-8")
        inside, engine = MINE
        file = self.old / inside
        file.parent.mkdir()
        file.write_text(MINE[inside], encoding="utf-8")
        line = f"mkdir -p /root/casos && printf %s '{MINE[engine]}' > /{engine}"
        done = old.run_wsl(["-d", self.old_engine, "--exec", "sh", "-c", line])
        assert done.code == 0, done
        self.assert_before("installed")

    def remove_all(self) -> None:
        """Leave no Omphys, for the next test to begin."""
        for each in old.interfaces():
            powershell(f"Uninstall-Gui '{each.folder}'")
        for name in self.engines():
            assert old.run_wsl(["--unregister", name]).code == 0
        shutil.rmtree(DOCUMENTS / "Omphys", ignore_errors=True)
        shutil.rmtree(LOCAL / "Omphys", ignore_errors=True)
        ENGINE_FILE.unlink(missing_ok=True)

    # ------------------------------------------------------------ what there is
    def engines(self) -> list[str]:
        """Return our distributions."""
        return [name for name in old.distributions(old.run_wsl) if name.startswith("Omphys")]

    def record(self) -> records.Record | None:
        """Return the record of the update."""
        return records.read(self.place.updates)

    def phase(self) -> str:
        """Return how far the update is, or nothing."""
        record = self.record()
        return record.phase.value if record is not None else ""

    def process(self, folder: Path) -> psutil.Process | None:
        """Return the window of a version, if it is open."""
        for each in psutil.process_iter(["exe"]):
            if records.same_folder(each.info["exe"] or "", folder / "pythonw.exe"):
                return each
        return None

    def _assert(self, when: str, folder: Path, engine: str) -> None:
        there = [each.folder for each in old.interfaces()]
        assert len(there) == 1 and records.same_folder(there[0], folder), f"{when}: {there}"
        folders = sorted(path.name for path in PROGRAMS.glob("omphys-gui-*"))
        assert folders == [folder.name], f"{when}: {folders}"
        assert self.engines() == [engine], f"{when}: {self.engines()}"
        name = json.loads(ENGINE_FILE.read_text(encoding="utf-8"))["wsl_distribution"]
        assert name == engine, f"{when}: {name} is in use"
        powershell(f"Assert-Shortcuts '{folder}'")
        left = {path.name for path in self.place.updates.glob("*")}
        logs = {name for name in left if name.endswith(".log")}
        assert left - logs <= {records.LOCK}, f"{when}: {left}"

    def assert_before(self, when: str) -> None:
        """The old version is as it was."""
        self._assert(when, self.old, self.old_engine)
        assert ENGINE_FILE.read_text(encoding="utf-8") == self.engine_text
        assert list(self.place.engines.glob("*.json")) == []
        inside, engine = MINE
        assert (self.old / inside).read_text(encoding="utf-8") == MINE[inside]
        said = old.run_wsl(["-d", self.old_engine, "--exec", "cat", f"/{engine}"])
        assert said.lines == (MINE[engine],), said
        assert not (DOCUMENTS / "Omphys").exists(), "copies that nobody needs"
        say(f"  {when}: the old version is as it was")

    def assert_after(self, when: str) -> None:
        """Only the new version is there, with the files of the user in Documents."""
        self._assert(when, self.new, self.new_engine)
        copies = list((DOCUMENTS / "Omphys").rglob("*.yaml"))
        assert not [path for path in copies if "-incomplete" in str(path)], copies
        for name, text in MINE.items():
            same = [path for path in copies if path.as_posix().endswith(f"/{name}")]
            assert same and all(p.read_text(encoding="utf-8") == text for p in same), copies
        assert self.model.is_file()
        say(f"  {when}: only the new version, and {len(copies)} files of the user in Documents")

    # ------------------------------------------------------------ what the user does
    def window(self, folder: Path | None = None, **orders: Any) -> Window:
        """Open a version with the model and a driver."""
        source = self.server.source
        key = base64.b64encode(source.keys[0]).decode()
        orders |= {"address": source.address, "key": key, "certificate": self.server.certificate}
        return Window(folder or self.old, orders, self.model)

    def update(self, **orders: Any) -> Window:
        """Open the old version, which tells of the next one, and press *Update*."""
        return self.window(check="day", update=True, **orders)

    def solve(self, folder: Path) -> None:
        """Solve the model in the window of a version."""
        results = self.model.parent / "results"
        shutil.rmtree(results, ignore_errors=True)
        window = self.window(folder, run=True)
        window.end()
        assert window.lines("solved"), window.story()

    def undone_at_the_next_start(self, when: str) -> None:
        """Open the old version again, and once more if something still has to end."""
        for start in range(1, 4):
            window = self.window()
            window.end()
            if not self.phase():
                assert "was undone" in window.said(), window.story()
                break
            say(f"  start {start}: not undone yet")
            wait("no installer is running", lambda: not self.outside.installing(), LONG, 1)
        self.assert_before(f"{when}, and {start} start(s)")

    def finished(self) -> None:
        """Wait for the new version, which is open, to end the update."""
        wait("the update ended", lambda: not self.phase(), LONG, 0.2)

    def close_new(self) -> None:
        """Close the new window as the user does, after looking at its title."""
        window = self.process(self.new)
        assert window is not None, "the new window is not open"
        title = powershell(f"(Get-Process -Id {window.pid}).MainWindowTitle").strip()
        assert self.model.name in title, title
        say(f"  the new window: {title}")
        powershell(f"Close-Window (Get-Process -Id {window.pid})")

    def open_from_start_menu(self) -> None:
        """Open whatever the shortcut opens."""
        powershell("Invoke-Item $StartLink")


def files_of_the_program(name: str) -> Path:
    """Return a file of the package of the update."""
    return ROOT / "gui" / "src" / "omphys_gui" / "update" / name


# ------------------------------------------------------------------ measures
class Meter:
    """The free room of the disk, and when each phase began."""

    def __init__(self, pc: Pc) -> None:
        self.pc = pc
        self.before = self.least = shutil.disk_usage(LOCAL).free
        self.phases: list[tuple[str, float]] = []
        self.room: dict[str, int] = {}
        self.opened = 0.0
        self.over = threading.Event()
        self.thread = threading.Thread(target=self._look, daemon=True)

    def __enter__(self) -> Meter:
        self.thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self.over.set()
        self.thread.join()

    def _look(self) -> None:
        while not self.over.wait(0.1):
            free = shutil.disk_usage(LOCAL).free
            self.least = min(self.least, free)
            with contextlib.suppress(OSError, records.RecordError):
                record = self.pc.record()
                phase = record.phase.value if record is not None else "end"
                last = self.phases[-1][0] if self.phases else "end"
                if phase != last:
                    self.phases.append((phase, time.time()))
                if record is not None:
                    self.room[phase] = max(self.room.get(phase, 0), self.before - free)
                    if not self.opened and records.said_it_works(self.pc.place.updates, record):
                        self.opened = time.time()

    def tell(self) -> None:
        """Write what was measured beside what the program asks for."""
        rows = ["| Measure | Value |", "| --- | --- |"]
        downloads = sum(file["size"] for file in self.pc.files)
        asked = downloads
        for file in self.pc.files:
            size = file["installed_size"]
            asked += int(size * MARGIN)
            rows.append(f"| {file['part']}: download, installed as listed | "
                        f"{file['size'] / 1e6:.0f} MB, {size / 1e6:.0f} MB |")  # fmt: skip
        listed = sum(file["installed_size"] for file in self.pc.files)
        used = self.before - self.least
        rows += [
            f"| Room asked for (margin {MARGIN}) | {asked / 1e6:.0f} MB |",
            f"| Room used at the most | {used / 1e6:.0f} MB |",
            f"| Margin that would have been just enough | {(used - downloads) / listed:.2f} |",
        ]
        rows += [f"| Used at the most in '{k}' | {v / 1e6:.0f} MB |" for k, v in self.room.items()]
        for (phase, start), (_, end) in zip(self.phases, self.phases[1:], strict=False):
            rows.append(f"| Time in '{phase}' | {end - start:.1f} s |")
        start = dict(self.phases)["open"]
        rows.append(
            f"| The new window works, after | {self.opened - start:.1f} s of {OPEN_TIMEOUT:.0f} |"
        )
        summary("\n".join(["", *rows, ""]))


def virtual_disk(name: str) -> int:
    """Return the size of the file in which WSL keeps a distribution."""
    import winreg

    key = r"Software\Microsoft\Windows\CurrentVersion\Lxss"
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as every:
        for index in range(winreg.QueryInfoKey(every)[0]):
            one = winreg.EnumKey(every, index)
            with contextlib.suppress(OSError), winreg.OpenKey(every, one) as each:
                if winreg.QueryValueEx(each, "DistributionName")[0] == name:
                    folder = str(winreg.QueryValueEx(each, "BasePath")[0])
                    return (Path(folder) / "ext4.vhdx").stat().st_size
    raise LookupError(name)


# ------------------------------------------------------------------ the tests
def all_goes_well(pc: Pc) -> None:
    """From the notice to the new window, and the model solved by the new engine."""
    with Meter(pc) as meter:
        window = pc.update()
        window.end()
        assert [line["text"] for line in window.lines("press")] == ["Update"]
        pc.finished()
    meter.tell()
    summary(f"| Virtual disk of the new engine | {virtual_disk(pc.new_engine) / 1e6:.0f} MB |")
    pc.close_new()
    pc.assert_after("updated")
    pc.solve(pc.new)
    manifests = list(pc.model.parent.rglob("manifest.json"))
    assert manifests, "no results"


def another_key(pc: Pc) -> None:
    """A list that our key did not sign is refused, and no file is asked for."""
    data = rs.list_of(pc.given.next, files=pc.files)
    pc.server.serve(data, rs.signed(data, rs.OTHER_KEY))
    pc.server.requests.clear()
    window = pc.window(check="day")
    window.end()
    assert window.said() == "", window.story()
    window = pc.window(check="menu", update=True, until="signature is not right")
    window.end()
    assert not window.lines("press"), window.story()
    assert {path for path, _ in pc.server.requests} == {rs.LIST, f"{rs.LIST}.sig"}
    pc.assert_before("a list signed with another key")


def candidate_is_not_offered(pc: Pc) -> None:
    """A candidate, signed and published as the latest version by mistake, is offered to nobody.

    A version that was published before candidates had a list says that it cannot read it; the
    later ones, that they are the latest. Nothing but the list is asked for.
    """
    pc.server.serve(rs.list_of(f"{pc.given.next}rc1", files=pc.files))
    pc.server.requests.clear()
    window = pc.window(check="day", update=True)
    window.end()
    assert window.said() == "", window.story()
    window = pc.window(check="menu", update=True, until="latest version")
    window.end()
    assert not window.lines("press"), window.story()
    assert {path for path, _ in pc.server.requests} == {rs.LIST, f"{rs.LIST}.sig"}
    pc.assert_before("a candidate")


def another_file(pc: Pc) -> None:
    """A file that is not the one of the list is not run."""
    changed = pc.temporary / "changed.exe"
    shutil.copyfile(pc.given.new, changed)
    with changed.open("r+b") as file:
        file.seek(changed.stat().st_size // 2)
        byte = file.read(1)[0]
        file.seek(-1, os.SEEK_CUR)
        file.write(bytes([byte ^ 1]))
    pc.publish(interface=changed)
    window = pc.update(until="was not used")
    window.end()
    assert "engine" not in [line["text"] for line in window.lines("phase")], window.story()
    changed.unlink()
    pc.assert_before("another file")


def engine_that_does_not_solve(pc: Pc) -> None:
    """An engine that installs and cannot solve goes, and the old one goes on solving."""
    broken = pc.temporary / "broken.wsl"
    break_engine(pc.given.engine, broken)
    whole, pc.given.engine = pc.given.engine, broken
    try:
        pc.sizes[broken] = pc.sizes[whole]
        pc.publish()
        window = pc.update(until="did not solve", run=True)
        window.end()
    finally:
        pc.given.engine = whole
    assert window.lines("solved"), window.story()  # by the old window, with the old engine
    broken.unlink()
    pc.assert_before("an engine that does not solve")


def break_engine(whole: Path, broken: Path) -> None:
    """Copy a ``.wsl`` with a solver that Python cannot import."""
    changed = 0
    text = b"raise ImportError('broken for a test')\n"
    with (
        tarfile.open(whole, "r|gz") as source,
        gzip.open(broken, "wb", compresslevel=1) as packed,
        tarfile.open(fileobj=packed, mode="w|", format=tarfile.PAX_FORMAT) as target,
    ):
        for entry in source:
            data = source.extractfile(entry) if entry.isreg() else None
            if entry.isreg() and entry.name.endswith("site-packages/dolfinx/__init__.py"):
                entry.size, data = len(text), io.BytesIO(text)
                changed += 1
            target.addfile(entry, data)
    assert changed == 1, f"{changed} files changed"


def killed_in_the_download(pc: Pc) -> None:
    """Half a file is deleted."""
    pc.server.stop_after = 100_000_000
    window = pc.update()
    partial = f"{pc.files[0]['name']}.partial"
    path = pc.place.downloads / partial
    wait("half a file came", lambda: path.exists() and path.stat().st_size >= 90_000_000)
    window.check()
    window.kill()
    pc.server.stop_after = None
    assert path.exists() and pc.phase() == "download"
    pc.undone_at_the_next_start("killed in the download")


def _killed_with_an_installer(pc: Pc, when: str) -> None:
    """After killing the window: its installer goes on, and nothing is undone under it."""
    assert pc.outside.installing(), "the installer ended with the window"
    window = pc.window()
    window.end()
    if pc.outside.installing():  # it ran all the time the window was open
        assert pc.phase(), "undone under the installer"
        assert window.said() == "", window.story()
    else:
        say("  the installer ended while the window was open")
    if pc.phase():
        wait("the installer ended by itself", lambda: not pc.outside.installing(), LONG, 1)
        pc.undone_at_the_next_start(when)
    else:
        pc.assert_before(when)


def killed_while_the_engine_installs(pc: Pc) -> None:
    """The script goes on without the window; then its engine goes."""
    window = pc.update()
    wait("the engine is being imported", lambda: list(pc.place.engines.glob("*.json")))
    time.sleep(5)
    window.check()
    window.kill()
    assert pc.phase() == "engine"
    _killed_with_an_installer(pc, "killed while the engine installs")


def killed_while_the_interface_installs(pc: Pc) -> None:
    """The installer goes on without the window; then both parts go."""
    window = pc.update()
    wait("the interface is being installed", pc.new.exists)
    time.sleep(3)
    window.check()
    window.kill()
    assert pc.phase() == "interface"
    _killed_with_an_installer(pc, "killed while the interface installs")


def _killed_at(pc: Pc, phase: str) -> None:
    window = pc.update(hold=phase)
    wait(f"the window is at '{phase}'", window.held)
    window.kill()
    assert pc.phase() == phase


def killed_before_the_trial(pc: Pc) -> None:
    """Both parts are complete, and were not tried together."""
    _killed_at(pc, "try")
    assert pc.new_engine in pc.engines() and (pc.new / old.UNINSTALLER).is_file()
    pc.undone_at_the_next_start("killed before the trial")


def killed_before_the_new_window(pc: Pc) -> None:
    """Both parts work, and nobody opened them."""
    _killed_at(pc, "open")
    pc.undone_at_the_next_start("killed before the new window opens")


def killed_while_it_undoes(pc: Pc) -> None:
    """The user cancels, and the window is killed while the new interface is being removed."""
    window = pc.update(cancel="interface")

    def removing() -> bool:
        window.check()
        record = pc.record()
        return record is not None and bool(record.uninstalling)

    wait("the new interface is being removed", removing)
    window.kill()
    assert pc.phase() == "undo"
    pc.undone_at_the_next_start("killed while it undoes")


def killed_while_the_new_window_opens(pc: Pc) -> None:
    """The new window, alone, says that it works and ends the update."""
    window = pc.update()
    wait("the new window is opening", lambda: pc.process(pc.new), pause=0.02)
    window.kill()
    assert pc.phase() == "open"
    pc.finished()
    pc.close_new()
    pc.assert_after("the old window was killed while the new one opened")


def killed_at_each_of_the_last_steps(pc: Pc) -> None:
    """One update, with the window killed before the change of engine and in both removals."""
    _killed_at(pc, "switch")
    assert ENGINE_FILE.read_text(encoding="utf-8") == pc.engine_text

    def uninstalling() -> bool:
        record = pc.record()
        assert record is not None
        return bool(record.uninstalling)

    wait("the new window removes the old interface", uninstalling)
    _kill_new(pc)
    assert pc.phase() == "clean"
    pc.open_from_start_menu()

    def in_the_engine() -> bool:
        window = pc.process(pc.new)
        if window is None or pc.old.exists():
            return False
        with contextlib.suppress(psutil.Error):
            return any(child.name() == "wsl.exe" for child in window.children())
        return False

    def looked_or_left(before: int) -> str:
        if in_the_engine():
            return "engine"
        record = pc.record()
        assert record is not None, "the update ended before the old engine was seen"
        return "left" if record.tries > before else ""

    # The uninstaller of the window that was killed may still hold the old folder: then this
    # start leaves the removal for the next one, and does nothing more.
    for left in range(MOST_TRIES - 1):
        did = partial(looked_or_left, left)
        if wait("the new window did its part", did, pause=0.01) == "engine":
            break
        say("  the old interface was still held: left for the next start")
        _kill_new(pc)
        pc.open_from_start_menu()
    else:
        wait("the new window looks into the old engine", in_the_engine, pause=0.01)
    _kill_new(pc)
    assert pc.phase() == "clean"
    for start in range(1, 4):
        pc.open_from_start_menu()
        wait("the new window is open", lambda: pc.process(pc.new), 120)
        with contextlib.suppress(TimeoutError):
            wait("the update ended", lambda: not pc.phase(), 180, 0.2)
        new = pc.process(pc.new)
        assert new is not None
        wait("it has its title", lambda: "Omphys" in title_of(new), 60, 1)  # noqa: B023
        powershell(f"Close-Window (Get-Process -Id {new.pid})")
        if not pc.phase():
            break
        say(f"  start {start}: not finished yet")
    pc.assert_after("killed at each of the last steps")
    pc.solve(pc.new)


def title_of(process: psutil.Process) -> str:
    """Return the title of a window."""
    return powershell(f"(Get-Process -Id {process.pid}).MainWindowTitle")


def _kill_new(pc: Pc) -> None:
    window = pc.process(pc.new)
    assert window is not None
    window.kill()
    window.wait(30)
    say(f"  killed the new window ({window.pid})")


UNDO = {
    test.__name__: test
    for test in (
        another_key,
        candidate_is_not_offered,
        another_file,
        engine_that_does_not_solve,
        killed_in_the_download,
        killed_while_the_engine_installs,
        killed_while_the_interface_installs,
        killed_before_the_trial,
        killed_before_the_new_window,
        killed_while_it_undoes,
    )
}
FINISH = {
    test.__name__: test
    for test in (
        all_goes_well,
        killed_while_the_new_window_opens,
        killed_at_each_of_the_last_steps,
    )
}


@contextlib.contextmanager
def server() -> Iterator[tuple[rs.Server, Path]]:
    """Give the server and the temporary folder."""
    folder = Path(tempfile.mkdtemp(prefix="release "))
    with rs.release_server(folder) as made:
        yield made, folder
    shutil.rmtree(folder, ignore_errors=True)


def main() -> None:
    """Do the tests that are named, in order."""
    if os.environ.get("GITHUB_ACTIONS") != "true":
        sys.exit("it changes the machine: only in the CI")
    parser = argparse.ArgumentParser()
    parser.add_argument("tests", nargs="+", choices=[*UNDO, *FINISH])
    for name in ("old", "new", "engine", "script"):
        parser.add_argument(f"--{name}", type=lambda text: Path(text).resolve(), required=True)
    parser.add_argument("--next", required=True)
    given = parser.parse_args()
    with server() as (made, folder):
        pc = Pc(given, made, folder)
        ready = False
        for name in given.tests:
            start = time.monotonic()
            if not ready:
                pc.remove_all()
                pc.make()
                ready = True
            pc.publish()
            say(f"=== {name}")
            (UNDO | FINISH)[name](pc)
            ready = name in UNDO
            summary(f"- `{name}`: passed, {time.monotonic() - start:.0f} s")


if __name__ == "__main__":
    main()
