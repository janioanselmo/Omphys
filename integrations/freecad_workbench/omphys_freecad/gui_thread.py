"""Run a function in FreeCAD's GUI thread, from the solver machine's worker thread.

FEM's solver machine (``femsolver.run.Machine``) runs its tasks in Python
threads. Creating document objects there (a ``Fem::FemPostPipeline`` and its
view provider, a text document) needs FreeCAD's GUI thread, and FEM's *Run
solver* command (``femsolver.run.run_fem_solver``) blocks that thread in
``machine.join()`` until the machine ends: FreeCAD froze at the Results step.

:func:`call_in_gui_thread` posts the function to the GUI thread's event loop
instead, without waiting for it: it runs once the GUI thread is free (after
``join()`` comes back, or at once when the solver task panel runs the machine).
Without the GUI (``FreeCADCmd``, unit tests), or already in the GUI thread, the
function runs at once.
"""

from __future__ import annotations

import threading
import traceback
from collections.abc import Callable
from typing import Any

_lock = threading.Lock()
_invoker: Any = None


def gui_is_up() -> bool:
    """Whether FreeCAD runs with its GUI."""
    try:
        import FreeCAD
    except ImportError:
        return False
    return bool(FreeCAD.GuiUp)


def _in_gui_thread() -> bool:
    from PySide import QtCore

    application = QtCore.QCoreApplication.instance()
    return application is None or QtCore.QThread.currentThread() == application.thread()


def _make_invoker() -> Any:
    from PySide import QtCore

    class Invoker(QtCore.QObject):  # type: ignore[misc]
        """Lives in the GUI thread; a queued signal carries the function to it."""

        call = QtCore.Signal(object)

        def __init__(self) -> None:
            super().__init__()
            self.call.connect(self.run, QtCore.Qt.QueuedConnection)

        @QtCore.Slot(object)  # type: ignore[untyped-decorator]
        def run(self, function: Callable[[], None]) -> None:
            try:
                function()
            except Exception:  # noqa: BLE001 - no caller waits: report it
                import FreeCAD

                FreeCAD.Console.PrintError(f"Omphys: {traceback.format_exc()}\n")

    invoker = Invoker()
    application = QtCore.QCoreApplication.instance()
    if application is not None and invoker.thread() != application.thread():
        invoker.moveToThread(application.thread())
    return invoker


def call_in_gui_thread(function: Callable[[], None]) -> bool:
    """Run ``function`` in FreeCAD's GUI thread, or at once without the GUI.

    Parameters
    ----------
    function : callable
        Takes no argument. In the GUI thread its exceptions go to FreeCAD's
        Report view, since no caller is waiting for it.

    Returns
    -------
    bool
        True if the call was posted to the GUI thread (it runs later), False
        if ``function`` ran at once (its exceptions propagate).
    """
    if not gui_is_up() or _in_gui_thread():
        function()
        return False
    global _invoker
    with _lock:
        if _invoker is None:
            _invoker = _make_invoker()
        invoker = _invoker
    invoker.call.emit(function)
    return True
