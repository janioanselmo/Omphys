"""Start the Omphys GUI: ``omphys-gui [model.yaml]`` or ``python -m omphys_gui``.

Two options answer without opening a window (use ``python -m omphys_gui``, which has a
console, on Windows): ``--version`` and ``--check-graphics`` (whether this machine's OpenGL
can draw the 3D view, tested in a separate process; exit code 0 when it can).
"""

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
        The exit code of the Qt event loop (or of ``--check-graphics``).
    """
    arguments = list(sys.argv[1:] if argv is None else argv)
    if "--version" in arguments:
        from omphys_gui import __version__

        print(f"omphys-gui {__version__} (preview)")
        return 0
    if "--check-graphics" in arguments:
        from omphys_gui.model.graphics import check_graphics

        check = check_graphics()
        print(check.message())
        print(f"({check.seconds:.1f} s)")
        return 0 if check.ok else 1

    from omphys_gui.qt import recovery
    from omphys_gui.qt.main_window import MainWindow, application
    from omphys_gui.qt.old_versions import offer_at_start

    app = application()
    window = MainWindow()
    if arguments:
        window.open_file(Path(arguments[0]))
    else:
        window.show_start()
    window.show()
    copies = recovery.copies_folder()
    recovery.StudyRecovery(window, copies.with_name("unsaved-studies")).start()
    recovery.Recovery(window, copies).start()  # its line comes first

    def tell_the_rest() -> None:
        offer_at_start(window, window.engine_settings, then=window.updates.start)

    window.updating.start(then=lambda: window.engine_setup.start(then=tell_the_rest))
    return app.exec()
