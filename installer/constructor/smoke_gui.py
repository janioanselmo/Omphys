r"""Open the installed GUI with a model, wait for its live validation and close it.

The CI of the Windows installer runs it with the installed Python and no display::

    set QT_QPA_PLATFORM=offscreen
    <prefix>\python.exe installer/constructor/smoke_gui.py examples/bio/muscle_slab/model.yaml

Exit code 0 when the window opened, the model is valid and the window closed.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

TIMEOUT = 120.0
"""Seconds to wait for the first validation (it imports the modules)."""


def main(argv: list[str]) -> int:
    """Open the model file ``argv[0]`` in the main window."""
    from omphys_gui.qt.main_window import MainWindow, application

    app = application()
    start = time.monotonic()
    window = MainWindow()
    window.show()
    if not window.open_file(Path(argv[0])):
        print(f"cannot open {argv[0]}")
        return 1
    while window.last_result is None and time.monotonic() - start < TIMEOUT:
        app.processEvents()
        time.sleep(0.02)
    result = window.last_result
    if result is None:
        print(f"no validation after {TIMEOUT:.0f} s")
        return 1
    for finding in result.findings:
        print(finding)
    print(f"{window.windowTitle()}: valid={result.ok}, {time.monotonic() - start:.1f} s")
    closed = window.close()
    app.processEvents()
    return 0 if result.ok and closed else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
