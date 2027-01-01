"""A PC in a folder, for the tests of the update: programs, WSL and installers, all false.

Everything is a file, so that an update that is cut in the middle leaves what a power cut would
(:class:`PowerCut`).
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import shutil
import sys
import threading
from collections.abc import Sequence
from pathlib import Path
from threading import Event

from omphys_gui.update import install_record
from omphys_gui.update.install import (
    File,
    Offer,
    Opened,
    Outcome,
    Place,
    Ran,
    install,
    resume,
)
from omphys_gui.update.install_files import CancelledError, Report
from omphys_gui.update.old_versions import UNINSTALLER, Answer, Interface
from omphys_gui.update.uninstaller import Worker

OLD, NEW = "1.4.0", "1.5.0"
NEW_ENGINE = f"Omphys-{NEW}"
COPIES_FROM_WSL = sys.platform == "win32"
"""A copy out of an engine goes to a drive, which only Windows has."""


class Window:
    """The process of the new interface."""

    def __init__(self, code: int | None = None) -> None:
        self.code = code
        self.ended = False

    def poll(self) -> int | None:
        return self.code

    def terminate(self) -> None:
        self.ended = True
        self.code = 1


class Still:
    """An uninstaller that does nothing."""

    def work(self) -> int:
        return 0


class World:
    """The PC of somebody who has 1.4.0, with files in the program's folder and in the engine."""

    def __init__(self, root: Path) -> None:
        self.root = root
        local = root / "Local"
        self.place = Place(
            updates=local / "Omphys" / "updates",
            engines=local / "Omphys" / "engines",
            engine_file=root / "Roaming" / "Omphys" / "engine.json",
            documents=root / "Documentos do José",
            engine_disk=local,
        )
        self.programs = local / "Programs"
        self.registry = root / "registry"
        self.shortcut = root / "Omphys.lnk"
        self.wsl_folder = root / "wsl"
        self.server = root / "server"
        self.closing = Event()
        # What goes wrong.
        self.solves = True
        self.engine_code = 0
        self.interface_code = 0
        self.trial_code = 0
        self.window_works = True
        self.window_code: int | None = None
        self.wsl_lists = True
        self.answers = True
        self.is_installing = False
        self.uninstaller_stalls = False
        self.cancel_during = ""
        self.cancel = Event()
        self.windows: list[Window] = []
        self.calls: list[str] = []

    # ------------------------------------------------------------ the PC before
    def folder(self, version: str) -> Path:
        return self.programs / f"omphys-gui-{version}"

    def make(self) -> World:
        for folder in (self.registry, self.wsl_folder, self.server, self.place.documents):
            folder.mkdir(parents=True)
        self._interface(self.folder(OLD), OLD)
        mine = self.folder(OLD) / "meus casos" / "a.yaml"
        mine.parent.mkdir()
        mine.write_text("model in the program", encoding="utf-8")
        self._distribution("Ubuntu-24.04", "")
        self._distribution("Omphys", OLD)
        if COPIES_FROM_WSL:
            inside = self.wsl_folder / "Omphys" / "files" / "home" / "ana" / "ação.yaml"
            inside.parent.mkdir(parents=True)
            inside.write_text("model in the engine", encoding="utf-8")
        self.place.engine_file.parent.mkdir(parents=True)
        self.place.engine_file.write_text(self.engine_text("Omphys"), encoding="utf-8")
        for name in (f"Omphys-{NEW}.wsl", f"Omphys-GUI-{NEW}.exe"):
            (self.server / name).write_bytes(name.encode() * 100)
        return self

    def offer(self) -> Offer:
        def file(name: str) -> File:
            data = (self.server / name).read_bytes()
            digest = hashlib.sha256(data).hexdigest()
            return File(name, f"https://example.invalid/{name}", len(data), digest, 3000)

        return Offer(
            NEW, file(f"Omphys-GUI-{NEW}.exe"), file(f"Omphys-{NEW}.wsl"), self.folder(NEW)
        )

    def engine_text(self, name: str) -> str:
        version = (self.wsl_folder / name / "version").read_text(encoding="utf-8")
        content = {"schema_version": 1, "mode": "wsl", "version": version, "omphys": "omphys"}
        return json.dumps({**content, "gmsh": "gmsh", "wsl_distribution": name})

    def _distribution(self, name: str, version: str) -> None:
        folder = self.wsl_folder / name
        folder.mkdir()
        (folder / "version").write_text(version, encoding="utf-8")
        (folder / "whole").touch()

    def _interface(self, folder: Path, version: str) -> None:
        """In the order of the real installer: the shortcut comes before the uninstaller."""
        site = folder / "Lib" / "site-packages"
        (site / "omphys_gui-1.dist-info").mkdir(parents=True)
        (folder / "conda-meta").mkdir()
        (folder / "python.exe").write_text("python", encoding="utf-8")
        listing = json.dumps({"files": ["python.exe"]})
        (folder / "conda-meta" / "python.json").write_text(listing, encoding="utf-8")
        (site / "omphys_gui-1.dist-info" / "RECORD").write_text(
            "omphys_gui-1.dist-info/RECORD,,\n", encoding="utf-8"
        )
        self.shortcut.write_text(str(folder), encoding="utf-8")
        (self.registry / version).write_text(str(folder), encoding="utf-8")
        (folder / UNINSTALLER).write_text("uninstaller", encoding="utf-8")

    # ------------------------------------------------------------ what an update does to it
    def bring(self, file: File, partial: Path, cancel: Event, report: Report, _: object) -> None:
        """In place of the network."""
        if self.cancel_during == "download":
            self.cancel.set()
        if cancel.is_set():
            raise CancelledError
        partial.write_bytes((self.server / file.name).read_bytes())
        report(file.size, file.size)

    def interfaces(self) -> tuple[Interface, ...]:
        found = []
        for entry in sorted(self.registry.iterdir()):
            folder = Path(entry.read_text(encoding="utf-8"))
            if (folder / UNINSTALLER).is_file():
                found.append(Interface(entry.name, folder))
        return tuple(found)

    def install_engine(self, file: File, path: Path, version: str, engine_file: Path) -> Ran:
        """What ``Install-Omphys.ps1 -EngineFile`` does."""
        self.calls.append("install engine")
        assert hashlib.sha256(path.read_bytes()).hexdigest() == file.sha256
        if self.cancel_during == "engine":
            self.cancel.set()
        if self.engine_code:
            return Ran(self.engine_code, "ERROR: no")
        name = f"Omphys-{version}"
        record = self.place.engines / f"{name}.json"

        def write(state: str) -> None:
            content = {"distribution": name, "version": version, "state": state}
            install_record.write_whole(record, json.dumps(content))

        write("installing")
        self._distribution(name, version)
        if not self.solves:
            self.unregister(name)
            record.unlink()
            return Ran(9, f"ERROR: '{name}' did not solve the small model.")
        write("ready")
        install_record.write_whole(engine_file, self.engine_text(name))
        return Ran(0)

    def install_interface(self, path: Path, folder: Path) -> Ran:
        self.calls.append("install interface")
        assert path.is_file()
        if self.interface_code:
            folder.mkdir(parents=True)
            (folder / "python.exe").write_text("half", encoding="utf-8")
            return Ran(self.interface_code, "no")
        self._interface(folder, NEW)
        return Ran(0)

    def installing(self) -> bool:
        return self.is_installing

    def try_interface(self, folder: Path) -> Ran:
        self.calls.append("try interface")
        assert (folder / "python.exe").is_file()
        return Ran(self.trial_code)

    def open_interface(self, folder: Path) -> Opened:
        self.calls.append("open")
        window = Window(self.window_code)
        self.windows.append(window)
        if self.cancel_during == "open":
            self.cancel.set()
        elif self.window_works:
            assert install_record.say_it_works(self.place.updates, folder)
        return window

    def uninstall(self, uninstaller: Path) -> Worker | None:
        """In the order of the real one: list, shortcut, files."""
        folder = uninstaller.parent
        self.calls.append(f"uninstall {folder.name}")
        if self.uninstaller_stalls:
            return Still()
        for entry in self.registry.iterdir():
            if entry.read_text(encoding="utf-8") == str(folder):
                entry.unlink()
        self._give_shortcut(folder)
        shutil.rmtree(folder / "conda-meta")
        shutil.rmtree(folder)
        return None

    def discard(self, folder: Path) -> None:
        self.calls.append(f"discard {folder.name}")
        self._give_shortcut(folder)
        shutil.rmtree(folder)

    def _give_shortcut(self, folder: Path) -> None:
        if self.shortcut.read_text(encoding="utf-8") == str(folder):
            others = [item.folder for item in self.interfaces() if item.folder != folder]
            install_record.write_whole(self.shortcut, str(others[0]))

    # ------------------------------------------------------------ wsl.exe
    def unregister(self, name: str) -> None:
        trash = self.root / "trash"
        trash.mkdir(exist_ok=True)
        (self.wsl_folder / name).rename(trash / f"{name}-{len(list(trash.iterdir()))}")

    def wsl(self, arguments: Sequence[str]) -> Answer:
        names = [path.name for path in sorted(self.wsl_folder.iterdir())]
        if list(arguments) == ["--list", "--quiet"]:
            return Answer(0, tuple(names)) if self.wsl_lists else Answer(-1, ("no answer",))
        if arguments[0] == "--unregister":
            self.calls.append(f"unregister {arguments[1]}")
            self.unregister(arguments[1])
            return Answer(0)
        name = arguments[1]
        if not self.answers or not (self.wsl_folder / name / "whole").exists():
            return Answer(1, ("it does not start",))
        found = re.fullmatch(r"echo (\S+) \| base64 -d \| /bin/sh -s", arguments[-1])
        assert found is not None
        head = base64.b64decode(found[1]).decode().splitlines()[:3]
        action = head[1].removeprefix("action=")
        self.calls.append(f"{action} {name}")
        coded = re.search(r"echo (\S*) \|", head[2])
        target = base64.b64decode(coded[1]).decode() if coded else ""
        return Answer(0, (*self._inside(self.wsl_folder / name, action, target), "done=1"))

    def _inside(self, folder: Path, action: str, target: str) -> list[str]:
        if action == "about":
            version = (folder / "version").read_text(encoding="utf-8")
            return ["ours=1", f"version={version}"]
        if action == "trial":
            return ["solved=1"] if self.solves else []
        if action == "busy":
            return []
        base = folder / "files"
        files = [path for path in base.rglob("*") if path.is_file()]
        if action == "copy":
            drive = re.fullmatch(r"/mnt/(\w)/(.*)", target)
            assert drive is not None
            for file in files:
                copy = Path(f"{drive[1]}:/{drive[2]}") / file.relative_to(base)
                copy.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(file, copy)
        size = sum(file.stat().st_size for file in files)
        return [f"files={len(files)}", f"bytes={size}", "errors=0"]

    # ------------------------------------------------------------ the two programs
    def install(self, busy: Sequence[bool] = (), open_timeout: float = 5.0) -> Outcome:
        """Update from the window of 1.4.0."""
        runs = list(busy)
        return install(
            self.offer(),
            Interface(OLD, self.folder(OLD)),
            self.place,
            self,
            busy=lambda: runs.pop(0) if runs else False,
            cancel=self.cancel,
            open_timeout=open_timeout,
        )

    def start(self, version: str) -> Outcome:
        """Open the interface of a version."""
        return resume(self.folder(version), self.place, self)

    # ------------------------------------------------------------ what must be true
    def state(self) -> tuple[list[str], list[str], str]:
        """The interfaces, the engines and the engine in use."""
        interfaces = sorted(path.name for path in self.programs.iterdir())
        engines = sorted(path.name for path in self.wsl_folder.iterdir())
        return interfaces, engines, self.engine_in_use()

    def engine_in_use(self) -> str:
        content = json.loads(self.place.engine_file.read_text(encoding="utf-8"))
        return str(content["wsl_distribution"])

    def whole(self, folder: Path) -> bool:
        return (folder / "conda-meta" / "python.json").is_file() and (
            folder / UNINSTALLER
        ).is_file()

    def check(self, when: str) -> None:
        """One version works, and nothing of the user is lost."""
        engine = self.wsl_folder / self.engine_in_use()
        assert (engine / "whole").is_file(), f"{when}: the engine file names {engine.name}"
        assert any(map(self.whole, self.programs.iterdir())), f"{when}: no interface"
        target = Path(self.shortcut.read_text(encoding="utf-8"))
        assert (target / "python.exe").is_file(), f"{when}: the shortcut opens nothing"
        self.check_files(when)

    def check_files(self, when: str) -> None:
        places = [self.folder(OLD) / "meus casos" / "a.yaml"]
        texts = ["model in the program"]
        if COPIES_FROM_WSL:
            places.append(self.wsl_folder / "Omphys" / "files" / "home" / "ana" / "ação.yaml")
            texts.append("model in the engine")
        copies = [
            path.read_text(encoding="utf-8")
            for folder in self.place.documents.glob("Omphys/from-*")
            if not folder.name.endswith("-incomplete")
            for path in folder.rglob("*.yaml")
        ]
        for place, text in zip(places, texts, strict=True):
            assert text in copies or (
                place.is_file() and place.read_text(encoding="utf-8") == text
            ), f"{when}: lost {place.name}"


# ---------------------------------------------------------------- a power cut
class PowerCutError(BaseException):
    """The power went. Each later change raises it again, so no code gets past it."""


class PowerCut:
    """The n-th change to a file or folder of a PC, and every later one, does not happen.

    Python tells an audit hook of each change before it makes it. So what the code does as it
    ends (``finally``, deleting half a copy) cannot reach the PC either: it stays as it was just
    after the change before. Only the thread that holds it is watched.
    """

    _here = threading.local()

    def __init__(self, root: Path, number: int) -> None:
        self.top = os.path.normcase(root.resolve())
        self.number = number
        self.changes = 0

    def __enter__(self) -> PowerCut:
        PowerCut._here.cut = self
        return self

    def __exit__(self, *_: object) -> None:
        PowerCut._here.cut = None

    @staticmethod
    def watch(event: str, arguments: tuple[object, ...]) -> None:
        if event not in ("open", "os.remove", "os.rename", "os.mkdir", "os.rmdir", "os.truncate"):
            return
        cut: PowerCut | None = getattr(PowerCut._here, "cut", None)
        if cut is None:
            return
        if event == "open":
            flags = arguments[2]
            if not isinstance(flags, int) or not flags & (os.O_WRONLY | os.O_RDWR):
                return
        path = str(arguments[0]).removeprefix("\\\\?\\")
        # On Linux, deleting a folder gives names in an open folder instead of whole paths.
        inside = arguments[-1] if event in ("os.remove", "os.rmdir", "os.mkdir") else -1
        if isinstance(inside, int) and inside >= 0:
            path = str(Path(f"/proc/self/fd/{inside}").readlink() / path)
        if os.path.normcase(path).startswith(cut.top):
            cut.changes += 1
            if cut.changes >= cut.number:
                raise PowerCutError


sys.addaudithook(PowerCut.watch)
