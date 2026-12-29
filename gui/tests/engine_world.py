"""A PC without an engine, in a folder: its Windows, WSL, script and downloads are all false."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from threading import Event

from omphys_gui.update.engine_setup import Outcome, Progress, set_up
from omphys_gui.update.install import Place, Ran
from omphys_gui.update.install_files import File
from omphys_gui.update.this_pc import Pc

from . import release_server as rs

VERSION = "1.6.0"
ENGINE = f"Omphys-{VERSION}.wsl"
GOOD = Pc(build=22631, x64=True, virtualization=True, has_wsl=True)
NO_WSL = Pc(build=22631, x64=True, virtualization=True, has_wsl=False)


class Bare:
    """The PC of somebody who has just installed the interface, for the first time."""

    def __init__(self, root: Path, server: rs.Server) -> None:
        local = root / "José da Silva" / "Local"
        local.mkdir(parents=True)
        self.place = Place(
            updates=local / "Omphys" / "updates",
            engines=local / "Omphys" / "engines",
            engine_file=root / "Roaming" / "Omphys" / "engine.json",
            documents=root / "Documentos",
            engine_disk=local,
        )
        self.server = server
        self.engine = root / ENGINE
        self.engine.write_bytes(b"engine" * 50_000)
        self.pc = GOOD
        self.clock = 1_800_000_000.0
        self.started = self.clock - 3600
        self.closing = Event()
        self.cancel = Event()
        self.busy_for = 0
        self.wsl_code = 0
        self.wsl_after_restart = 0
        self.engine_code = 0
        self.writes_engine_file = True
        self.calls: list[str] = []
        self.steps: list[Progress] = []
        self.on_step: Callable[[Progress], None] = lambda _: None
        self.publish()

    @property
    def kept(self) -> Path:
        return self.place.downloads / ENGINE

    def publish(self, listed: str = VERSION, **changes: object) -> None:
        """Sign a list with the file of the engine, on the server."""
        data = self.engine.read_bytes()
        entry = {
            "part": "engine",
            "system": "windows-x86_64",
            "name": ENGINE,
            "url": self.server.source.address.removesuffix(rs.LIST) + f"/{ENGINE}",
            "size": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
            "installed_size": 3000,
            **changes,
        }
        self.server.answers[f"/{ENGINE}"] = self.engine
        self.server.serve(rs.list_of(listed, files=[entry]))

    def set_up(self, version: str = VERSION) -> Outcome:
        """What the button does, in this thread."""
        return set_up(
            version,
            self.server.source,
            self.place,
            self,
            cancel=self.cancel,
            progress=self._progress,
            now=lambda: self.clock,
        )

    def restart(self) -> None:
        """Restart Windows; the next opening is a minute after."""
        self.clock += 600
        self.started = self.clock - 60
        self.wsl_code = self.wsl_after_restart
        self.pc = GOOD

    def downloads(self) -> int:
        return sum(path == f"/{ENGINE}" for path, _ in self.server.requests)

    def _progress(self, progress: Progress) -> None:
        self.steps.append(progress)
        self.on_step(progress)

    # ------------------------------------------------------------ what engine_setup asks of a PC
    def look(self) -> Pc:
        return self.pc

    def seconds_running(self) -> float | None:
        return self.clock - self.started

    def installing(self) -> bool:
        self.busy_for -= 1
        return self.busy_for >= 0

    def prepare_wsl(self) -> Ran:
        self.calls.append("wsl")
        return Ran(self.wsl_code, "ERROR: said by the script" if self.wsl_code else "")

    def set_up_engine(self, file: File, path: Path, version: str) -> Ran:
        self.calls.append("engine")
        assert hashlib.sha256(path.read_bytes()).hexdigest() == file.sha256
        if self.engine_code not in (0, 12):
            return Ran(self.engine_code, "ERROR: said by the script")
        if self.writes_engine_file:
            self.place.engine_file.parent.mkdir(parents=True, exist_ok=True)
            content = {"schema_version": 1, "mode": "wsl", "version": version, "omphys": "omphys"}
            content |= {"gmsh": "gmsh", "wsl_distribution": f"Omphys-{version}"}
            self.place.engine_file.write_text(json.dumps(content), encoding="utf-8")
        return Ran(self.engine_code)
