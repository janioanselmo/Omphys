"""Check, Prepare, Solve and Results tasks of the FEM "machine" framework (ADR 0021).

FreeCAD's ``femsolver.run.Machine`` runs the four tasks in a thread and streams
their status lines to the solver task panel. The tasks here subclass
``femsolver.run.Check`` and the others when FreeCAD is there; without it (unit
tests, documentation) they subclass a small stand-in with the same attributes
(``solver``, ``directory``, ``testmode``, ``analysis``, ``pushStatus``,
``fail``, ``signalAbort``), so that their logic is tested without FreeCAD.

- **Check** translates the analysis, names the physics and couplings it found,
  and lists warnings and errors; when the model uses a module physics (``bioheat``,
  ``pde``: ADR 0039) it asks the engine (``omphys modules``) whether it has it.
- **Prepare** writes ``model.yaml``, exports the shape (``shape.brep``) and
  ``mesh.geo``, meshes with the engine's Gmsh into ``mesh.msh`` and runs
  ``omphys validate``.
- **Solve** runs ``omphys run model.yaml -o results --progress jsonl`` and shows the phase, how
  far it has gone and the time (:mod:`omphys_freecad.progress`). An engine too old to know
  ``--progress`` refuses it before doing anything; it is then run again without.
- **Results** loads each ``results/<stem>.pvd`` (copied to millimetres in
  ``results/freecad/``) into a ``Fem::FemPostPipeline`` and the run manifest
  into a text document. It reads the files in the worker thread and makes the
  objects in FreeCAD's GUI thread (:mod:`omphys_freecad.gui_thread`): with the
  GUI, they appear once the machine has ended.

Every external program goes through :func:`omphys_freecad._runner.process.run_process`:
its output streams to the task panel, *Abort* stops it, and the runner's
``Timeout`` preference bounds it.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from omphys_freecad import __version__, check, gui_thread, meshing, results
from omphys_freecad._runner import engine_file
from omphys_freecad._runner.engine_file import EngineFile
from omphys_freecad._runner.process import Cancellation, ProcessResult, run_process
from omphys_freecad._runner.progress import ProgressEvent, parse_line
from omphys_freecad._runner.session import progress_arguments
from omphys_freecad.progress import Reporter, StatusBar
from omphys_freecad.runner import (
    PARAMETER_GROUP,
    RunnerConfig,
    config_from_parameters,
    container_name,
    gmsh_command,
    mesh_arguments,
    omphys_command,
    parameter_key,
    run_arguments,
    stop_container,
    validate_arguments,
)
from omphys_freecad.translator import Translation, fem_type, translate
from omphys_freecad.yamlio import dump_yaml

MODEL_FILE = "model.yaml"
"""The model file, in the solver's working folder; it stays next to the results."""

MESH_FILE = "mesh.msh"
"""The Gmsh mesh file, next to the model file."""

RESULTS_FOLDER = "results"
"""Omphys writes the fields and ``manifest.json`` here."""

USAGE_ERROR = 2
"""Exit code of ``omphys`` for an option it does not know; a run that starts gives an event."""

FREECAD_FOLDER = "freecad"
"""Inside the results folder: the VTK files in millimetres that FreeCAD loads."""


class _StandInTask:
    """What the tasks use of ``femsolver.run.BaseTask``, for use without FreeCAD."""

    def __init__(self) -> None:
        self.solver: Any = None
        self.directory: str | None = None
        self.testmode: bool | None = None
        self.status: list[str] = []
        self.failed = False
        self.aborted = False
        self.signalAbort: set[Any] = set()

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


def runner_settings() -> tuple[RunnerConfig, EngineFile | None]:
    """Read the add-on's preferences and, when ``Mode`` is empty, the engine file.

    Returns
    -------
    config : RunnerConfig
        How to reach the engine; the defaults without FreeCAD.
    engine : EngineFile or None
        The engine file used, if any.

    Raises
    ------
    ValueError
        If a preference is not allowed, or the engine file is broken
        (:class:`omphys_freecad._runner.engine_file.EngineFileError`).
    """
    try:
        import FreeCAD
    except ImportError:
        return RunnerConfig(), None
    parameters = FreeCAD.ParamGet(PARAMETER_GROUP)
    engine = None
    if not str(parameters.GetString(parameter_key("mode"), "")).strip():
        engine = engine_file.read()
    return config_from_parameters(parameters, engine), engine


def runner_config() -> RunnerConfig:
    """How to reach the engine: :func:`runner_settings` without the engine file."""
    return runner_settings()[0]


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


def stream(
    task: Any,
    command: list[str],
    cwd: str | None,
    timeout: float | None = None,
    on_event: Callable[[ProgressEvent], None] | None = None,
) -> ProcessResult:
    """Run a command, sending its output line by line to the task panel.

    *Abort* in the task panel (the task's ``signalAbort``) stops the process; a
    Docker container is stopped by name too (``docker stop``, then ``docker rm -f``).
    With ``on_event``, the progress events on standard error go there instead.

    Returns
    -------
    ProcessResult
        Exit code, and whether the process was cancelled or timed out.
    """
    task.pushStatus("$ " + " ".join(command) + "\n")
    cancellation = Cancellation()
    signal = getattr(task, "signalAbort", None)
    if signal is not None:
        signal.add(cancellation.cancel)
    name = container_name(command)

    def stop() -> None:
        if name is not None:
            for step in stop_container(name):
                task.pushStatus("$ " + " ".join(step) + "\n")

    def error_line(line: str) -> None:
        event = parse_line(line)
        if event is None or on_event is None:
            task.pushStatus(line)
        else:
            on_event(event)

    try:
        return run_process(
            command,
            cwd,
            task.pushStatus,
            on_error_line=error_line if on_event is not None else None,
            timeout=timeout,
            cancellation=cancellation,
            on_stop=stop if name is not None else None,
        )
    finally:
        if signal is not None:
            signal.discard(cancellation.cancel)


def run_engine(task: Any, command: tuple[list[str], str | None], what: str) -> bool:
    """Run an engine command for a task; on failure report it and fail the task.

    Returns
    -------
    bool
        Whether the command succeeded.
    """
    return judge(task, stream(task, *command, timeout=runner_config().timeout or None), what)


def judge(task: Any, outcome: ProcessResult, what: str) -> bool:
    """Return whether a command succeeded; if not, report it and fail the task."""
    if outcome.ok:
        return True
    if outcome.cancelled:
        task.pushStatus(f"{what} cancelled.\n")
    elif outcome.timed_out:
        task.pushStatus(f"Error: {what} stopped by the timeout (preference Timeout).\n")
    else:
        task.pushStatus(f"Error: {what} failed with exit code {outcome.code}.\n")
    if not getattr(task, "aborted", False):
        task.fail()
    return False


def find_mesh(task: Any) -> Any:
    """Return the analysis's mesh object (the translator checked there is exactly one)."""
    return next(
        (obj for obj in task.analysis.Group if fem_type(obj).startswith("Fem::FemMesh")), None
    )


class Check(_CheckBase):  # type: ignore[misc,valid-type]
    """Translate the analysis and report what Omphys cannot represent."""

    def run(self) -> None:
        """Fail on errors; warnings are only reported."""
        self.pushStatus(f"Omphys add-on {__version__}: checking the analysis...\n")
        try:
            config, engine = runner_settings()
        except ValueError as error:  # a bad preference or a broken engine file
            self.pushStatus(f"Error: how to reach Omphys: {error}\n")
            self.fail()
            return
        source = f" (engine file {engine.path})" if engine is not None else ""
        self.pushStatus(f"Omphys runs in {config.mode} mode{source}.\n")
        translation = translate_analysis(self)
        self.pushStatus(translation.describe() + ".\n")
        report(self, translation)
        if not translation.ok:
            self.fail()
            return
        if translation.modules and not self.engine_has_modules(config, translation):
            self.fail()

    def engine_has_modules(self, config: RunnerConfig, translation: Translation) -> bool:
        """Ask the engine (``omphys modules``) for the module physics the model uses."""
        names = ", ".join(physics for _, physics in translation.modules)
        self.pushStatus(f"Asking the engine for the module physics ({names})...\n")
        lines: list[str] = []
        try:
            command, cwd = omphys_command(config, ["modules"], str(self.directory))
        except ValueError as refused:
            self.pushStatus(f"Error: how to reach Omphys: {refused}\n")
            return False
        outcome = run_process(
            command, cwd, lines.append, timeout=config.timeout or check.TIMEOUT_S
        )
        if not outcome.ok and not check.engine_physics(lines):
            self.pushStatus(
                f"Warning: `omphys modules` did not answer (exit code {outcome.code}); "
                "Prepare will tell whether the engine has them.\n"
            )
            return True
        missing = check.missing_modules(translation.modules, lines)
        for problem in missing:
            self.pushStatus(f"Error: {problem}.\n")
        return not missing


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
        if not self.write_mesh(folder, translation):
            return
        config = runner_config()
        command = omphys_command(config, validate_arguments(MODEL_FILE), str(folder))
        run_engine(self, command, "omphys validate")

    def write_mesh(self, folder: Path, translation: Translation) -> bool:
        """Export the shape and the ``.geo`` script, then mesh with the engine's Gmsh."""
        mesh = find_mesh(self)
        part = getattr(mesh, "Shape", None)
        settings, warnings = meshing.mesh_settings(mesh)
        for warning in warnings:
            self.pushStatus(f"Warning: {warning}\n")
        try:
            script = meshing.geo_script(
                translation.groups,
                meshing.solid_count(part),
                settings,
                mesh_file=MESH_FILE,
                shape_name=str(getattr(part, "Name", "")),
            )
        except ValueError as error:
            self.pushStatus(f"Error: cannot write the mesh groups: {error}\n")
            self.fail()
            return False
        meshing.export_brep(part, folder / meshing.BREP_FILE)
        (folder / meshing.GEO_FILE).write_text(script, encoding="utf-8")
        (folder / MESH_FILE).unlink(missing_ok=True)
        self.pushStatus(f"Meshing {meshing.BREP_FILE} with Gmsh ({meshing.GEO_FILE})...\n")
        command = gmsh_command(runner_config(), mesh_arguments(meshing.GEO_FILE), str(folder))
        if not run_engine(self, command, "Gmsh"):
            return False
        if not (folder / MESH_FILE).is_file():
            self.pushStatus(f"Error: Gmsh ran but wrote no {MESH_FILE}.\n")
            self.fail()
            return False
        return True


class Solve(_SolveBase):  # type: ignore[misc,valid-type]
    """Run ``omphys run model.yaml -o results`` outside FreeCAD."""

    def run(self) -> None:
        """Stream Omphys's output to the task panel; fail on a non-zero exit code."""
        self.pushStatus("Running Omphys...\n")
        manifest = Path(str(self.directory)) / RESULTS_FOLDER / results.MANIFEST_FILE
        manifest.unlink(missing_ok=True)  # never load the results of an earlier run
        config = runner_config()
        bar = StatusBar()
        reporter = Reporter(self.pushStatus, bar.show)
        try:
            arguments = progress_arguments("run", MODEL_FILE, RESULTS_FOLDER)
            command = omphys_command(config, arguments, str(self.directory))
            outcome = stream(
                self, *command, timeout=config.timeout or None, on_event=reporter.event
            )
        finally:
            bar.close()
        stopped = outcome.cancelled or outcome.timed_out
        if outcome.code == USAGE_ERROR and not reporter.events and not stopped:
            self.pushStatus("This engine is too old to report its progress: running without.\n")
            arguments = run_arguments(MODEL_FILE, RESULTS_FOLDER)
            command = omphys_command(config, arguments, str(self.directory))
            outcome = stream(self, *command, timeout=config.timeout or None)
        judge(self, outcome, "Omphys")


class Results(_ResultsBase):  # type: ignore[misc,valid-type]
    """Load the fields into ``Fem::FemPostPipeline`` objects and the manifest as text."""

    def run(self) -> None:
        """Copy the VTK files to millimetres and load them into the analysis."""
        folder = Path(str(self.directory))
        output = folder / RESULTS_FOLDER
        try:
            manifest = results.read_manifest(output / results.MANIFEST_FILE)
            loaded = [
                results.scale_collection(pvd, output / FREECAD_FOLDER)
                for pvd in results.collections(folder, output, manifest)
            ]
        except results.ResultsError as error:
            self.pushStatus(f"Error: {error}\n")
            self.fail()
            return
        if not loaded:
            self.pushStatus(
                f"Warning: no .pvd in {output}; the model writes no VTK "
                "(output: {formats: [xdmf, vtk]}).\n"
            )
        summary = results.manifest_summary(
            manifest, [f"Results folder: {output}", f"Model file: {folder / MODEL_FILE}"]
        )
        self.pushStatus(summary)
        analysis, solver = self.analysis, self.solver
        last = results.is_transient(manifest)
        try:
            # This runs in the machine's worker thread; the objects are made in the GUI
            # thread, which FEM's *Run solver* blocks in ``machine.join()`` until the
            # machine ends: wait for it there and FreeCAD freezes (10/12/2026).
            posted = gui_thread.call_in_gui_thread(
                lambda: load_into_document(analysis, solver, loaded, summary, last)
            )
        except ImportError:
            self.pushStatus("FreeCAD is not running: results left in the results folder.\n")
            return
        verb = "Loading" if posted else "Loaded"
        for pvd in loaded:
            self.pushStatus(f"{verb} {pvd}\n")


def _member(analysis: Any, name: str, type_id: str) -> Any:
    for obj in analysis.Group:
        if obj.Name == name and obj.isDerivedFrom(type_id):
            return obj
    return None


def _show_last_frame(pipeline: Any) -> None:
    """Choose the last instant of a pipeline just read."""
    frames = pipeline.getEnumerationsOfProperty("Frame") or []
    if len(frames) > 1:
        pipeline.Frame = len(frames) - 1  # by index: short times may have the same text
        pipeline.recompute()  # the data of the new instant, before its field is chosen


def load_into_document(
    analysis: Any, solver: Any, collections: list[Path], text: str, last_frame: bool = False
) -> None:
    """Load each collection into a pipeline and the run summary into a text document.

    A run again reuses the objects it made before (named after the solver and
    the field file), unless FEM's *Keep results on rerun* preference is set. With
    ``last_frame`` (a transient run) each pipeline shows its last instant.

    Raises
    ------
    ImportError
        Without FreeCAD.
    """
    import FreeCAD

    keep = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/Mod/Fem/General").GetBool(
        "KeepResultsOnReRun", False
    )
    document = solver.Document
    for pvd in collections:
        name = f"{solver.Name}_{pvd.stem}"
        pipeline: Any = None if keep else _member(analysis, name, "Fem::FemPostPipeline")
        created = pipeline is None
        if created:
            pipeline = document.addObject("Fem::FemPostPipeline", name)
            analysis.addObject(pipeline)
        pipeline.read(str(pvd))
        if last_frame:
            _show_last_frame(pipeline)
        field = results.field_name(pvd)
        if created and FreeCAD.GuiUp and field:
            pipeline.ViewObject.DisplayMode = "Surface"
            pipeline.ViewObject.SelectionStyle = "BoundBox"
            if field in pipeline.ViewObject.getEnumerationsOfProperty("Field"):
                pipeline.ViewObject.Field = field
    name = f"{solver.Name}_Output"
    note: Any = None if keep else _member(analysis, name, "App::TextDocument")
    if note is None:
        note = document.addObject("App::TextDocument", name)
        analysis.addObject(note)
    note.Text = text
    document.recompute()
