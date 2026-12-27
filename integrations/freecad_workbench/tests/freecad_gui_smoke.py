"""Smoke test inside a real FreeCAD WITH its GUI: run the solver as the GUI runs it.

``freecad_smoke.py`` runs the solver machine without the GUI; this file runs
its cases (the heat case by default; ``OMPHYS_GUI_SMOKE_CASES`` chooses others,
e.g. ``heat,thermal_stress,current``) with FreeCAD's GUI up, the two ways a user
runs a solver:

- **runsolver**: as FEM's *Run solver* command does (``femsolver.run.run_fem_solver``):
  ``machine.start()`` then ``machine.join()`` on the GUI thread, which blocks
  the GUI's event loop until the machine ends;
- **taskpanel**: as the solver's task panel does (double click on the solver):
  *Write* (Check, Prepare), then *Run* (Solve, Results), with the event loop running.

Each path must end with the case's pipelines (for heat, 400 to 410 K) and the
run summary in the analysis, every pipeline shown coloured by its own field
(``temperature``, ``displacement``, ``von_mises_stress``, ``current_density``...).
A watchdog thread ends FreeCAD if its GUI thread does not come back; but a
FreeCAD frozen with Python's lock held (as the Results step froze it,
10/12/2026) stops that thread too, so always run the test under ``timeout``:
no result file, or a file without ``PASS``, is a failure.

Run it with FreeCAD's GUI program, which runs a ``.py`` file given on its
command line once its window is up; from the repository root, in Git Bash::

    timeout 300 "/c/Program Files/FreeCAD 1.1/bin/freecad.exe" \\
        integrations/freecad_workbench/tests/freecad_gui_smoke.py
    cat "$TEMP/omphys_gui_smoke.txt"      # PASS or FAIL, then the details

On Linux without a display: ``xvfb-run -a freecad <this file>``. The result
goes to the file named by ``OMPHYS_GUI_SMOKE_RESULT`` (``omphys_gui_smoke.txt``
in the temporary folder by default), first line ``PASS`` or ``FAIL``; the exit
code is 0 or 1. ``OMPHYS_GUI_SMOKE_PATHS`` chooses the paths
(``runsolver,taskpanel``), ``OMPHYS_GUI_SMOKE_CASES`` the cases of
``freecad_smoke.py`` run on each path (``heat``), ``OMPHYS_GUI_SMOKE_TIMEOUT``
the watchdog (240 s); the engine is chosen as in ``freecad_smoke.py``
(``OMPHYS_SMOKE_MODE``, ``OMPHYS_SMOKE_WSL``).
"""

from __future__ import annotations

import os
import sys
import tempfile
import threading
import time
import traceback
from collections.abc import Callable
from pathlib import Path
from typing import Any

TESTS = Path(__file__).resolve().parent
for _folder in (TESTS, TESTS.parent):
    if str(_folder) not in sys.path:
        sys.path.insert(0, str(_folder))

import FreeCAD  # noqa: E402
import freecad_smoke as smoke  # noqa: E402
import FreeCADGui  # noqa: E402
from PySide import QtCore, QtGui  # noqa: E402

RESULT = Path(
    os.environ.get("OMPHYS_GUI_SMOKE_RESULT")
    or Path(tempfile.gettempdir()) / "omphys_gui_smoke.txt"
)
PATHS = [
    path.strip()
    for path in os.environ.get("OMPHYS_GUI_SMOKE_PATHS", "runsolver,taskpanel").split(",")
    if path.strip()
]
CASES = [
    case.strip()
    for case in os.environ.get("OMPHYS_GUI_SMOKE_CASES", "heat").split(",")
    if case.strip()
]
WATCHDOG_S = float(os.environ.get("OMPHYS_GUI_SMOKE_TIMEOUT", "240"))
RESULTS_WAIT_S = 120.0
"""How long a path waits, after the machine ends, for the results in the document."""

_log: list[str] = []
_lock = threading.Lock()


def _say(line: str) -> None:
    stamped = f"[{time.strftime('%H:%M:%S')}] {line}"
    with _lock:
        _log.append(stamped)
    FreeCAD.Console.PrintMessage(f"Omphys GUI smoke: {line}\n")


def _finish(passed: bool, problems: list[str]) -> None:
    """Write the verdict and end FreeCAD at once (also from the watchdog thread)."""
    with _lock:
        lines = ["PASS" if passed else "FAIL", *problems, "", *_log]
    RESULT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines[: len(problems) + 1]))
    sys.stdout.flush()
    os._exit(0 if passed else 1)


def _watchdog() -> None:
    _finish(
        False,
        [
            f"timeout: FreeCAD's GUI thread did not come back within {WATCHDOG_S:.0f} s "
            "(frozen FreeCAD)"
        ],
    )


def _wait(condition: Callable[[], bool], then: Callable[[], None], seconds: float) -> None:
    """Poll ``condition`` from the event loop; call ``then`` when true or out of time."""
    deadline = time.monotonic() + seconds

    def poll() -> None:
        modal = QtGui.QApplication.activeModalWidget()
        if modal is not None:  # a report or error dialog would wait for a click
            _say(f"closing a dialog: {modal.windowTitle()}")
            modal.close()
        if condition() or time.monotonic() > deadline:
            then()
        else:
            QtCore.QTimer.singleShot(200, poll)

    QtCore.QTimer.singleShot(0, poll)


def _new_case(path: str, case: str) -> tuple[Any, Any, str]:
    document = FreeCAD.newDocument(f"OmphysGuiSmoke_{path}_{case}")
    build, _ = smoke.CASES[case]
    analysis, solver = build(document)
    folder = tempfile.mkdtemp(prefix=f"omphys_gui_smoke_{path}_{case}_")
    _say(f"{path} {case}: working folder {folder}")
    return analysis, solver, folder


def _has_results(analysis: Any) -> bool:
    return bool(smoke._pipelines(analysis)) and bool(smoke._note(analysis))


def _coloured(analysis: Any) -> list[str]:
    """Each pipeline must be shown coloured by a field it holds (not ``None``)."""
    problems = []
    for name, pipeline in smoke._pipelines(analysis).items():
        field = str(pipeline.ViewObject.Field)
        held = pipeline.getDataSet().GetPointData().GetArray(field) is not None
        _say(f"{name}: shown coloured by {field!r}")
        if not held:
            problems.append(f"{name} is coloured by {field!r}, which it does not hold")
    return problems


def _icon_problems(solver: Any) -> list[str]:
    """The solver in the tree must show the Omphys icon: green above the O."""
    picture = solver.ViewObject.Icon.pixmap(64, 64).toImage()
    if picture.isNull():
        return ["the solver has no icon"]
    colour = picture.pixelColor(picture.width() // 2, picture.height() // 8)
    _say(f"icon of the solver: {picture.width()} px, {colour.name()} above the O")
    near = abs(colour.red()) + abs(colour.green() - 128) + abs(colour.blue() - 117) < 30
    return [] if near else [f"the solver shows another icon ({colour.name()} above the O)"]


def _check(path: str, case: str, analysis: Any, machine: Any) -> list[str]:
    where = f"{path} {case}"
    if machine.failed:
        return [f"{where}: the solver machine failed:\n{machine.status}"]
    if not _has_results(analysis):
        return [f"{where}: no results in the document {RESULTS_WAIT_S:.0f} s after the run"]
    if "%, " not in machine.status:
        return [f"{where}: no progress in the task panel's text:\n{machine.status}"]
    _, check = smoke.CASES[case]
    return [f"{where}: {problem}" for problem in check(analysis) + _coloured(analysis)]


def _run_solver(case: str, done: Callable[[list[str]], None]) -> None:
    """FEM's *Run solver*: ``start`` and ``join`` on the GUI thread (``run_fem_solver``)."""
    from femsolver import run

    analysis, solver, folder = _new_case("runsolver", case)
    machine = run.getMachine(solver, folder)
    machine.reset()
    machine.target = run.RESULTS
    _say("runsolver: machine.start(); machine.join() on the GUI thread")
    machine.start()
    machine.join()
    _say(f"runsolver: join() came back (failed: {machine.failed})")
    FreeCAD.ActiveDocument.recompute()  # as FEM_SolverRun does after run_fem_solver
    _wait(
        lambda: _has_results(analysis),
        lambda: done(_check("runsolver", case, analysis, machine) + _icon_problems(solver)),
        RESULTS_WAIT_S,
    )


def _progress_bar() -> Any:
    """Return the add-on's bar in FreeCAD's status bar, or ``None``."""
    return FreeCADGui.getMainWindow().findChild(QtGui.QWidget, "OmphysProgress")


def _task_panel(case: str, done: Callable[[list[str]], None]) -> None:
    """The solver task panel: *Write*, then *Run*, with the event loop running."""
    from femsolver import run, solver_taskpanel

    analysis, solver, folder = _new_case("taskpanel", case)
    machine = run.getMachine(solver, folder)
    panel = solver_taskpanel.ControlTaskPanel(machine)  # what solverbase.ViewProxy.setEdit opens
    FreeCADGui.Control.showDialog(panel)

    from omphys_freecad.progress import StatusBar

    bars: list[Any] = []
    build = StatusBar._build

    def counted(bar: Any) -> None:  # a short solve ends between two looks at the window
        build(bar)
        bars.append(_progress_bar())

    StatusBar._build = counted  # type: ignore[method-assign]

    def finished() -> None:
        StatusBar._build = build  # type: ignore[method-assign]
        problems = _check("taskpanel", case, analysis, machine)
        if not machine.failed:
            _say(f"taskpanel: progress bars shown: {len(bars)}")
            if len(bars) != 1 or bars[0] is None:
                problems.append(f"taskpanel {case}: not one progress bar while it solved")
            if _progress_bar() is not None:
                problems.append(f"taskpanel {case}: the progress bar stayed after the end")
        FreeCADGui.Control.closeDialog()
        done(problems)

    def solve() -> None:
        _say(f"taskpanel: Write ended at state {machine.state} (failed: {machine.failed})")
        if machine.failed:
            finished()
            return
        _say("taskpanel: Run")
        panel.run()
        _wait(
            lambda: not machine.running and _has_results(analysis), finished, RESULTS_WAIT_S + 600
        )

    _say("taskpanel: Write")
    panel.write()
    _wait(lambda: not machine.running, solve, 600)


STEPS: dict[str, Callable[[str, Callable[[list[str]], None]], None]] = {
    "runsolver": _run_solver,
    "taskpanel": _task_panel,
}


def _next(remaining: list[tuple[str, str]], problems: list[str]) -> None:
    if not remaining:
        _finish(not problems, problems)
        return
    (path, case), rest = remaining[0], remaining[1:]

    def done(found: list[str]) -> None:
        _say(f"{path} {case}: {'ok' if not found else 'FAILED'}")
        QtCore.QTimer.singleShot(0, lambda: _next(rest, problems + found))

    try:
        STEPS[path](case, done)
    except Exception:  # noqa: BLE001 - any error fails the test
        _finish(False, [f"{path} {case}: {traceback.format_exc()}"])


def _menu_problems() -> list[str]:
    """The Omphys commands must show in FEM's *Solve* menu and toolbar on its first activation.

    Skipped (with a note) when FreeCAD did not load the add-on's ``InitGui.py``, as when the
    add-on is only on ``sys.path`` and not in a ``Mod`` folder.
    """
    from omphys_freecad.commands import CHECK_COMMAND_NAME, COMMAND_NAME

    if COMMAND_NAME not in FreeCADGui.listCommands():
        _say("menu check skipped: the add-on's InitGui.py was not loaded")
        return []
    window = FreeCADGui.getMainWindow()
    in_menus = {
        item.objectName()
        for action in window.menuBar().actions()
        if action.menu() is not None
        for item in action.menu().actions()
    }
    in_toolbars = {
        item.objectName()
        for toolbar in window.findChildren(QtGui.QToolBar)
        for item in toolbar.actions()
    }
    problems = [
        f"menu: {name} is not in the FEM menus"
        for name in (COMMAND_NAME, CHECK_COMMAND_NAME)
        if name not in in_menus
    ]
    if COMMAND_NAME not in in_toolbars:
        problems.append(f"toolbar: {COMMAND_NAME} is not in the FEM toolbars")
    _say(f"menu check: {'ok' if not problems else 'FAILED'}")
    return problems


def main() -> None:
    import vtkmodules.vtkCommonDataModel  # noqa: F401 - lets FreeCAD hand out VTK data

    unknown = [path for path in PATHS if path not in STEPS]
    if unknown:
        _finish(False, [f"unknown paths {unknown}; choose from {sorted(STEPS)}"])
    unknown = [case for case in CASES if case not in smoke.CASES]
    if unknown:
        _finish(False, [f"unknown cases {unknown}; choose from {sorted(smoke.CASES)}"])
    smoke._configure()
    FreeCADGui.activateWorkbench("FemWorkbench")
    _next([(path, case) for path in PATHS for case in CASES], _menu_problems())


RESULT.unlink(missing_ok=True)
_timer = threading.Timer(WATCHDOG_S, _watchdog)
_timer.daemon = True
_timer.start()
# FreeCAD runs this file before its event loop starts: start once the loop runs.
QtCore.QTimer.singleShot(1000, main)
