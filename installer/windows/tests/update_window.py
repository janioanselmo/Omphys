r"""The window of an installed Omphys, driven from inside, for ``smoke_versions.py``.

The Python of the installed program runs it, so the program is the real one, with its folder, its
uninstaller and its engine::

    <folder>\pythonw.exe -s update_window.py <orders.json> [<model.yaml>]

What a test needs and the program must not have is changed here, from outside: where the list of
the release is, who signs it and whom to trust as the server. The program itself has no setting,
file or variable for any of the three.
"""

from __future__ import annotations

import base64
import json
import ssl
import sys
import threading
import time
import traceback
from pathlib import Path
from typing import Any

from PySide6.QtCore import QSettings, QTimer
from PySide6.QtWidgets import QApplication, QPushButton

from omphys_gui.qt import app, updates
from omphys_gui.qt.main_window import MainWindow, application
from omphys_gui.update import install_record, notice

ORDERS: dict[str, Any] = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
"""``log``: where to write what happens. ``address``, ``key``, ``certificate``: the test server.
``check``: ``day``, the check that the program makes by itself, or ``menu``, or nothing.
``update``: whether to press the button. ``hold``: the phase to stop at, as soon as it is written
down. ``cancel``: the phase in which to press *Cancel*. ``run``: whether to solve the model.
``until``: the words after which to close; without them, when nothing is going on."""

LOG = Path(ORDERS["log"])


def log(kind: str, text: str) -> None:
    """Add a line to what the test reads."""
    line = json.dumps({"time": time.time(), "kind": kind, "text": text})
    with LOG.open("a", encoding="utf-8") as file:
        file.write(line + "\n")


class Driver:
    """Looks at the window ten times a second and does what the user would."""

    def __init__(self) -> None:
        self.phase = ""
        self.told = ""
        self.pressed: set[str] = set()
        self.started = False
        self.ran = False
        self.idle = 0
        self.timer = QTimer()
        self.timer.timeout.connect(self.look)
        self.timer.start(100)

    def look(self) -> None:
        """Do the next thing."""
        try:
            for window in QApplication.topLevelWidgets():
                if isinstance(window, MainWindow) and window.isVisible():
                    self._look(window)
        except Exception:
            log("error", traceback.format_exc())
            raise

    def _look(self, window: MainWindow) -> None:
        bar = window.update_bar
        told = "" if bar.isHidden() else bar.message.text().replace("\u200b", "")
        if told != self.told:
            self.told = told
            log("bar", told)
        if window.last_result is None or window.schema_index is None:
            return  # still opening
        if not self.started:
            self.started = True
            log("ready", window.windowTitle())
            if ORDERS["check"] == "menu":
                window.updates.check_now()
        if ORDERS["update"]:
            self._press(window, "Update")
        if self.phase and self.phase == ORDERS["cancel"]:
            self._press(window, "Cancel")
        if ORDERS["until"] not in told or window.updating.working or window.running:
            self.idle = 0
            return
        if ORDERS["run"] and not self.ran:
            self.ran = True
            log("run", f"started: {window.run_model()}")
            return
        self.idle += 1
        if self.idle < 20:  # two seconds: what the start has to do began
            return
        self.timer.stop()
        if ORDERS["run"]:
            outcome = window.last_outcome
            ok = outcome is not None and outcome.ok
            log("solved" if ok else "error", f"{outcome}")
        names = [b.text() for b in bar.findChildren(QPushButton) if not b.isHidden()]
        log("end", f"{told} {names}")
        window.close()

    def _press(self, window: MainWindow, name: str) -> None:
        for button in window.update_bar.findChildren(QPushButton):
            if name not in self.pressed and not button.isHidden() and button.text() == name:
                self.pressed.add(name)
                log("press", name)
                button.click()


def main() -> int:
    """Open the program as its shortcut does, with the driver beside it."""
    tls = ssl.create_default_context(cadata=ORDERS["certificate"])
    tls.verify_flags &= ~ssl.VERIFY_X509_STRICT
    key = base64.b64decode(ORDERS["key"])
    source = notice.Source("omphys", ORDERS["address"], (key,), "Omphys", tls)
    updates.omphys_source = lambda: source

    application()
    settings = QSettings()
    settings.setValue(updates.CHECK_KEY, "true" if ORDERS["check"] == "day" else "false")
    settings.remove(updates.LAST_KEY)
    settings.sync()
    driver = Driver()
    write = install_record.write

    def write_and_stop(folder: Path, record: install_record.Record) -> None:
        write(folder, record)
        if record.phase.value != driver.phase:
            driver.phase = record.phase.value
            log("phase", driver.phase)
        if driver.phase == ORDERS["hold"]:
            log("held", driver.phase)
            threading.Event().wait()  # to be killed here

    install_record.write = write_and_stop
    return app.main(sys.argv[2:])


if __name__ == "__main__":
    try:
        code = main()
    except BaseException:
        log("error", traceback.format_exc())
        raise
    log("closed", str(code))
    sys.exit(code)
