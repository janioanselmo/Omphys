"""Start the Omphys GUI: ``omphys-gui [model.yaml]`` or ``python -m omphys_gui``."""

from __future__ import annotations

import sys
from collections.abc import Sequence
from pathlib import Path


def main(argv: Sequence[str] | None = None) -> int:
    """Open the main window, with the model file given on the command line if any.

    Parameters
    ----------
    argv : sequence of str, optional
        The arguments after the program name; ``sys.argv[1:]`` by default.

    Returns
    -------
    int
        The exit code of the Qt event loop.
    """
    from omphys_gui.qt.main_window import MainWindow, application

    arguments = list(sys.argv[1:] if argv is None else argv)
    app = application()
    window = MainWindow()
    if arguments:
        window.open_file(Path(arguments[0]))
    window.show()
    return app.exec()
