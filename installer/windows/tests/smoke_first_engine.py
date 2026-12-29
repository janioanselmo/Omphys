r"""Install the first engine as the button of the interface does, for real: the CI only.

The rest is tested with a false PC (gui/tests/test_engine_setup.py). Here are the signed list and
the file of the latest release, from GitHub, the script of this checkout and the real WSL. What is
not seen: the question of Windows and a restart, as the machines of the CI have WSL; the restart is
played by the answer of the first step (.github/workflows/installer-windows.yml)::

    python smoke_first_engine.py
"""

from __future__ import annotations

import json
import os
import tempfile
import time
from dataclasses import replace
from importlib.resources import files
from pathlib import Path
from threading import Event

from omphys_gui.update import notice
from omphys_gui.update import old_versions as old
from omphys_gui.update.engine_setup import Progress, Result, Script, Step, read_note, set_up
from omphys_gui.update.install import Place, Ran
from omphys_gui.update.install_programs import Windows

ROOT = Path(__file__).resolve().parents[3]
RELEASES = "https://github.com/janioanselmo/Omphys/releases"


class NeedsRestart(Windows):
    """The same PC, whose WSL says that it needs a restart."""

    __slots__ = ()

    def prepare_wsl(self) -> Ran:
        """Run the real one, and answer as where Windows must restart."""
        ran = Windows.prepare_wsl(self)
        print(ran)
        assert ran.code == 0, "WSL is there"
        return Ran(Script.RESTART.value)


def main() -> None:
    """Install it in two openings, with a restart between them."""
    assert os.environ.get("CI") == "true", "it changes the machine: only in the CI"
    updates = Path(tempfile.mkdtemp(prefix="omphys engine "))
    engine_file = Path(os.environ["APPDATA"]) / "Omphys" / "engine.json"
    assert not engine_file.exists(), "there is an engine"
    place = Place(updates, old.record_folder(), engine_file, updates, updates)
    script = ROOT / "installer/windows/Install-Omphys.ps1"

    keys = notice.read_keys(files("omphys_gui.update").joinpath("keys.json").read_text("utf-8"))
    latest = notice.Source(
        "omphys", f"{RELEASES}/latest/download/omphys-update.json", keys, "Omphys"
    )
    version = notice.latest(latest).version
    source = replace(latest, address=f"{RELEASES}/download/v{version}/omphys-update.json")

    steps: list[Step] = []

    def progress(now: Progress) -> None:
        if not steps or steps[-1] is not now.step:
            print(f"{time.strftime('%X')} {now.step.name}", flush=True)
            steps.append(now.step)

    def opening(outside: Windows) -> Result:
        print(outside.look(), outside.seconds_running())
        outcome = set_up(version, source, place, outside, cancel=Event(), progress=progress)
        print(outcome)
        return outcome.result

    assert opening(NeedsRestart(place, script)) is Result.RESTART
    assert steps == [Step.CHECK, Step.WSL, Step.DOWNLOAD]
    note = read_note(place)
    assert note is not None
    assert note.version == version
    assert opening(Windows(place, script)) is Result.RESTART, "Windows did not restart"

    # As if Windows had started since: the note goes back to before the machine did.
    running = Windows(place, script).seconds_running()
    assert running is not None
    written = json.loads((updates / "engine-setup.json").read_text(encoding="utf-8"))
    written["restart_at"] = time.time() - running - 60
    (updates / "engine-setup.json").write_text(json.dumps(written), encoding="utf-8")
    steps.clear()
    assert opening(Windows(place, script)) is Result.READY
    assert steps == [Step.CHECK, Step.WSL, Step.INSTALL], "a second download"

    engine = json.loads(engine_file.read_text(encoding="utf-8"))
    print(engine)
    assert engine["wsl_distribution"] == f"Omphys-{version}"
    assert old.Engine(f"Omphys-{version}", version) in old.engines(old.run_wsl, place.engines)
    assert read_note(place) is None
    assert not any(place.downloads.iterdir())
    assert opening(Windows(place, script)) is Result.READY, "an engine that is there"


if __name__ == "__main__":
    main()
