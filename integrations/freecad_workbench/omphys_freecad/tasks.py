"""Check, Prepare, Solve and Results tasks of the FEM "machine" framework (ADR 0021).

FreeCAD's ``femsolver.run.Machine`` runs the four tasks in a thread and streams
their status lines to the solver task panel. The tasks here subclass
``femsolver.run.Check`` and the others when FreeCAD is there; without it (unit
tests, documentation) they subclass a small stand-in with the same attributes
(``solver``, ``directory``, ``testmode``, ``analysis``, ``pushStatus``,
``fail``), so that their logic is tested without FreeCAD.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

from omphys_freecad import __version__
from omphys_freecad.runner import (
    PARAMETER_GROUP,
    RunnerConfig,
    config_from_parameters,
    omphys_command,
    run_arguments,
    validate_arguments,
)
from omphys_freecad.translator import Translation, translate
from omphys_freecad.yamlio import dump_yaml

MODEL_FILE = "model.yaml"
"""The model file, in the solver's working folder; it stays next to the results."""

MESH_FILE = "mesh.msh"
"""The Gmsh mesh file, next to the model file."""

RESULTS_FOLDER = "results"
"""Omphys writes the fields and ``manifest.json`` here."""


class _StandInTask:
    """What the tasks use of ``femsolver.run.BaseTask``, for use without FreeCAD."""

    def __init__(self) -> None:
        self.solver: Any = None
        self.directory: str | None = None
        self.testmode: bool | None = None
        self.status: list[str] = []
        self.failed = False

    @property
    def analysis(self) -> Any:
        return self.solver.getParentGroup()

    def pushStatus(self, line: str) -> None:  # noqa: N802 - FreeCAD's name
        self.status.append(line)

    def fail(self) -> None:
        self.failed = True


def _bases() -> tuple[type, type, type, type]:
    try:
        from femsolver import run  # FreeCAD's FEM workbench
    except ImportError:
        return _StandInTask, _StandInTask, _StandInTask, _StandInTask
    return run.Check, run.Prepare, run.Solve, run.Results


_CheckBase, _PrepareBase, _SolveBase, _ResultsBase = _bases()


def freecad_version() -> str:
    """FreeCAD's version (``26.3.0``), or empty without FreeCAD."""
    try:
        import FreeCAD
    except ImportError:
        return ""
    return ".".join(str(part) for part in FreeCAD.Version()[:3])


def runner_config() -> RunnerConfig:
    """Read the add-on's preferences; the defaults without FreeCAD."""
    try:
        import FreeCAD
    except ImportError:
        return RunnerConfig()
    return config_from_parameters(FreeCAD.ParamGet(PARAMETER_GROUP))


def translate_analysis(task: Any) -> Translation:
    """Translate the analysis that holds the task's solver."""
    analysis = task.analysis
    return translate(
        analysis.Group,
        task.solver,
        name=str(analysis.Label),
        mesh_file=MESH_FILE,
        freecad_version=freecad_version(),
    )


def report(task: Any, translation: Translation) -> None:
    """Send the translation's warnings and errors to the task panel."""
    for warning in translation.warnings:
        task.pushStatus(f"Warning: {warning}\n")
    for error in translation.errors:
        task.pushStatus(f"Error: {error}\n")


def stream(task: Any, command: list[str], cwd: str | None) -> int:
    """Run a command, sending its output line by line to the task panel.

    Returns
    -------
    int
        The exit code; 127 if the program was not found.
    """
    task.pushStatus("$ " + " ".join(command) + "\n")
    try:
        process = subprocess.Popen(
            command,
            cwd=cwd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except FileNotFoundError as error:
        task.pushStatus(f"Error: cannot start {command[0]!r}: {error}\n")
        return 127
    signal = getattr(task, "signalAbort", None)
    if signal is not None:
        signal.add(process.terminate)
    try:
        assert process.stdout is not None
        for line in process.stdout:
            task.pushStatus(line)
        return process.wait()
    finally:
        if signal is not None:
            signal.remove(process.terminate)


class Check(_CheckBase):  # type: ignore[misc,valid-type]
    """Translate the analysis and report what Omphys cannot represent."""

    def run(self) -> None:
        """Fail on errors; warnings are only reported."""
        self.pushStatus(f"Omphys add-on {__version__}: checking the analysis...\n")
        translation = translate_analysis(self)
        report(self, translation)
        if not translation.ok:
            self.fail()


class Prepare(_PrepareBase):  # type: ignore[misc,valid-type]
    """Write ``model.yaml`` and the mesh, then let Omphys check the model."""

    def run(self) -> None:
        """Write the input files into the working folder."""
        self.pushStatus("Writing the Omphys model...\n")
        translation = translate_analysis(self)
        if not translation.ok:
            report(self, translation)
            self.fail()
            return
        folder = Path(str(self.directory))
        header = "Omphys model written by FreeCAD; edit and run it with `omphys run`."
        (folder / MODEL_FILE).write_text(dump_yaml(translation.model, header), encoding="utf-8")
        self.pushStatus(f"Wrote {folder / MODEL_FILE}\n")
        # TODO(FREECAD_FEM_SOLVER, next PR): mesh the analysis shape with Gmsh, with the
        # settings of the user's FemMeshGmsh, one physical group per translation.groups
        # entry (named by naming.group_name), saved as MESH_FILE (format 4, mm).
        if not (folder / MESH_FILE).is_file():
            self.pushStatus(
                f"Error: writing {MESH_FILE} from FreeCAD is not implemented yet; put a "
                "Gmsh mesh with these physical groups in the working folder: "
                + ", ".join(group.name for group in translation.groups)
                + "\n"
            )
            self.fail()
            return
        command, cwd = omphys_command(runner_config(), validate_arguments(MODEL_FILE), str(folder))
        if stream(self, command, cwd) != 0:
            self.fail()


class Solve(_SolveBase):  # type: ignore[misc,valid-type]
    """Run ``omphys run model.yaml -o results`` outside FreeCAD."""

    def run(self) -> None:
        """Stream Omphys's output to the task panel; fail on a non-zero exit code."""
        self.pushStatus("Running Omphys...\n")
        arguments = run_arguments(MODEL_FILE, RESULTS_FOLDER)
        command, cwd = omphys_command(runner_config(), arguments, str(self.directory))
        if stream(self, command, cwd) != 0:
            self.fail()


class Results(_ResultsBase):  # type: ignore[misc,valid-type]
    """Load the results into the analysis (not yet: Omphys writes no ``.pvd`` today)."""

    def run(self) -> None:
        """Point the user at the results folder."""
        results = Path(str(self.directory)) / RESULTS_FOLDER
        # TODO(FREECAD_FEM_SOLVER): Omphys writes XDMF, which Fem::FemPostPipeline cannot
        # read. Once the core writes <stem>.pvd + .vtu (ADR 0021 "Consequences", the next PR
        # of this ticket, in the core), load it here into a Fem::FemPostPipeline (one frame
        # per time) and show manifest.json as a text document.
        self.pushStatus(
            f"Results are in {results} (XDMF and manifest.json); open them in ParaView. "
            "Loading them into FreeCAD comes with Omphys's VTK output.\n"
        )
