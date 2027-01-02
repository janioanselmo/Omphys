"""Public Python API.

Keep this module small and stable (SemVer, RNF-10): it is what notebooks,
scripts, the CLI and future GUIs rely on.
"""

from __future__ import annotations

import math
import re
import warnings
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, TextIO

from omphys import __version__
from omphys.application.dto.convert import Problem, quantity
from omphys.application.dto.migration import CORE_SCHEMA_VERSION, is_material
from omphys.application.dto.parameters import PARAMETERS_KEY, resolve_parameters
from omphys.application.ports.benchmarks import (
    BenchmarkDeclaration,
    ConvergenceOutcome,
    RunOutcome,
)
from omphys.application.ports.progress import ProgressReporter, ScopedProgress, progress_schema
from omphys.application.ports.simulation import SimulationError
from omphys.application.ports.sweep import PointOutcome, PointRunner, PointTask
from omphys.application.use_cases.bench_modules import (
    BenchReport,
    CaseOutcome,
    list_benchmarks,
    run_benchmarks,
)
from omphys.application.use_cases.geometry_extent import Extent, hopeless_mesh, outside_probes
from omphys.application.use_cases.list_modules import (
    InterfaceReport,
    ModuleReport,
    list_interfaces,
    list_modules,
)
from omphys.application.use_cases.mesh_quality import MeshQualityReport, inspect_mesh
from omphys.application.use_cases.migrate_file import MigrationReport, migrate_file
from omphys.application.use_cases.migrate_file import migrate_text as migrate_text_use_case
from omphys.application.use_cases.preview_model import PreviewReport, preview_model
from omphys.application.use_cases.report_run import ReportOutcome, report_run
from omphys.application.use_cases.run_model import RunReport, run_model
from omphys.application.use_cases.sweep_model import SerialPointRunner, SweepReport, sweep_model
from omphys.application.use_cases.validate_model import ValidationReport, validate_model
from omphys.application.use_cases.validate_model import validate_text as validate_text_use_case
from omphys.application.use_cases.verify_model import VerificationReport, verify_model
from omphys.domain.model import SimulationModel
from omphys.domain.physics import Severity
from omphys.domain.shared import DomainError, Quantity
from omphys.domain.shared.quantity import use_registry_source
from omphys.domain.sweep import Sweep
from omphys.infrastructure.fenicsx.backend import FenicsxSolverBackend
from omphys.infrastructure.fenicsx.cosimulation import participant_files
from omphys.infrastructure.fenicsx.verification import FenicsxManufacturedSolver
from omphys.infrastructure.freecad.errors import FreeCadError
from omphys.infrastructure.freecad.report import DocumentReport as DocumentReport  # for the GUI
from omphys.infrastructure.freecad.report import report_document
from omphys.infrastructure.gmsh.cad import CadEntity, inventory
from omphys.infrastructure.gmsh.common import MissingFileError, check_mesh_settings
from omphys.infrastructure.gmsh.freecad import CELLS, changes_cells, parse_freecad_source
from omphys.infrastructure.gmsh.levels import CELLS_PER_VOLUME
from omphys.infrastructure.gmsh.mesher import GmshMesher, GmshQualityInspector, builder_for
from omphys.infrastructure.gmsh.meshfile import MeshGroup
from omphys.infrastructure.gmsh.meshfile import mesh_groups as groups_of
from omphys.infrastructure.gmsh.preview import GmshPreviewer
from omphys.infrastructure.gmsh.stl import STL_SUFFIX, stl_inventory
from omphys.infrastructure.io.geometry_files import HashedGeometryFiles
from omphys.infrastructure.io.manifest import (
    CsvTableWriter,
    JsonManifestReader,
    JsonManifestWriter,
)
from omphys.infrastructure.io.processes import ProcessPointRunner
from omphys.infrastructure.io.progress import JsonLinesProgress
from omphys.infrastructure.io.report import CsvTableReader, ReportFileWriter
from omphys.infrastructure.io.text_store import FileTextStore
from omphys.infrastructure.io.unit_cache import cached_registry
from omphys.infrastructure.io.yaml_reader import YamlDocumentReader, YamlMappingReader
from omphys.infrastructure.io.yaml_rewriter import RuamelRewriter
from omphys.infrastructure.material_db.folders import (
    material_search_folders as material_search_folders,  # the GUI reads it from here
)
from omphys.infrastructure.material_db.yaml_library import YamlMaterialLibrary, material_of
from omphys.infrastructure.plugins.benchmarks import ModuleBenchmarkSource, file_declaration
from omphys.infrastructure.plugins.coupling_catalog import EntryPointCouplingCatalog
from omphys.infrastructure.plugins.entry_points import EntryPointModuleSource
from omphys.infrastructure.plugins.migrations import installed_types
from omphys.infrastructure.plugins.physics_catalog import EntryPointPhysicsCatalog
from omphys.infrastructure.plugins.provenance import PackageProvenance
from omphys.interfaces.documents import document_reader, module_schemas, schema_migrations

use_registry_source(cached_registry)


def installed_modules() -> ModuleReport:
    """Return the installed modules and any problem found with them.

    Examples
    --------
    >>> from omphys.interfaces.api import installed_modules
    >>> report = installed_modules()
    >>> isinstance(report.ok, bool)
    True
    """
    return list_modules(EntryPointModuleSource(core_version=__version__), module_schemas())


def installed_interfaces() -> InterfaceReport:
    """Return the physics, couplings and kinds of co-simulation the installed modules publish.

    Examples
    --------
    >>> from omphys.interfaces.api import installed_interfaces
    >>> report = installed_interfaces()
    >>> isinstance(report.ok, bool)
    True
    """
    couplings = EntryPointCouplingCatalog()
    return list_interfaces(EntryPointPhysicsCatalog(), couplings, couplings)


ParameterValues = Mapping[str, Quantity | str | float]
"""Values of model parameters: a ``Quantity``, text with a unit (``"20 W/(m*K)"``) or a number."""


def validate(
    path: str | Path,
    material_folders: Iterable[str | Path] = (),
    *,
    parameters: ParameterValues | None = None,
) -> ValidationReport:
    """Check a model file completely, without solving it.

    Parameters
    ----------
    path : str or Path
        The model file (YAML).
    material_folders : iterable of str or Path, optional
        Material library folders, searched first. Then ``materials/`` and
        ``data/materials/`` next to the model file and in the current folder,
        and last the library that comes with Omphys.
    parameters : mapping, optional
        Values that replace those of the model's ``parameters`` block (ADR 0031).

    Returns
    -------
    ValidationReport
        ``report.ok``, ``report.model``, ``report.problems``, ``report.parameters``
        and ``report.sweep``.

    Raises
    ------
    DomainError
        If a value of ``parameters`` cannot be read.
    """
    model_file = Path(path)
    report = validate_model(
        model_file,
        document_reader(),
        EntryPointPhysicsCatalog(),
        _material_library(model_file, material_folders),
        EntryPointCouplingCatalog(folder=model_file.parent),
        parameter_overrides(parameters),
    )
    return _with_files(report, model_file.parent)


def validate_text(
    text: str,
    base_folder: str | Path | None = None,
    material_folders: Iterable[str | Path] = (),
    *,
    origin: str = "<text>",
    parameters: ParameterValues | None = None,
) -> ValidationReport:
    """Check a model given as text, without a file: the live validation of an editor (ADR 0036).

    The same checks as :func:`validate`, with every problem located by key
    path (``problem.location``, ``problem.field``), line and, for YAML syntax
    and expressions, column.

    Parameters
    ----------
    text : str
        The model, in YAML.
    base_folder : str or Path, optional
        The folder the model belongs to: its ``materials/`` and
        ``data/materials/`` are searched for library materials, as next to a
        model file. The current folder when omitted.
    material_folders : iterable of str or Path, optional
        Material library folders, searched first.
    origin : str, optional
        Name of the model in the problems (e.g. the path of the file being
        edited); ``"<text>"`` by default.
    parameters : mapping, optional
        Values that replace those of the model's ``parameters`` block (ADR 0031).

    Returns
    -------
    ValidationReport
        As :func:`validate`.

    Raises
    ------
    DomainError
        If a value of ``parameters`` cannot be read.

    Examples
    --------
    >>> from omphys.interfaces.api import validate_text
    >>> report = validate_text("schema_version: 1" + chr(10) + "name: [")
    >>> report.ok, report.problems[0].line
    (False, 2)
    """
    folder = Path(base_folder or Path.cwd())
    report = validate_text_use_case(
        text,
        origin,
        document_reader(),
        EntryPointPhysicsCatalog(),
        _material_library_in(folder, material_folders),
        EntryPointCouplingCatalog(folder=folder),
        parameter_overrides(parameters),
    )
    return _with_files(report, folder)


def _with_files(report: ValidationReport, folder: Path) -> ValidationReport:
    """Check the files and the geometry source of a valid model too."""
    checked = _with_geometry(_with_freecad_document(report, folder), folder)
    return _with_co_simulation(checked, folder)


def _with_co_simulation(report: ValidationReport, folder: Path) -> ValidationReport:
    """Check the files of the co-simulation of a valid model too, without its library."""
    if not report.ok or report.model is None:
        return report
    found: dict[Severity, list[Problem]] = {severity: [] for severity in Severity}
    for finding in participant_files(report.model, folder):
        error = SimulationError(finding.message, ("co_simulation", *finding.path))
        found[finding.severity].append(report.failure(error, "co_simulation"))
    return replace(
        report,
        problems=tuple(found[Severity.ERROR]),
        warnings=(*report.warnings, *found[Severity.WARNING]),
        notes=(*report.notes, *found[Severity.NOTE]),
    )


def _with_freecad_document(report: ValidationReport, folder: Path) -> ValidationReport:
    """Check the FreeCAD document of a valid model too: its labels, state and cells (ADR 0067).

    A note says when the run, or a point of the sweep, will need FreeCAD.
    """
    if not report.ok or report.model is None or report.document is None:
        return report
    source = report.document.geometry.source
    if not source or "freecad" not in source:
        return report
    try:
        file = parse_freecad_source(report.model, source, folder)
        check_mesh_settings(report.model)
    except SimulationError as error:
        return replace(report, problems=(report.failure(error, "geometry"),))
    if file.changes:
        what = "the run needs FreeCAD"
    elif report.sweep is not None and any(
        changes_cells(file, _cells_at(report.source, point.overrides))
        for point in report.sweep.points()
    ):
        what = "the sweep needs FreeCAD"
    else:
        return report
    text = f"{what}, to recompute {file.document.path.name} with other values in its cells"
    note = report.failure(SimulationError(text, CELLS), "geometry")
    return replace(report, notes=(*report.notes, note))


def _cells_at(source: Any, overrides: Mapping[str, Quantity]) -> Mapping[str, str | float]:
    """Return ``geometry.source.cells`` of a valid model at a point of its sweep."""
    part = {key: source[key] for key in (PARAMETERS_KEY, "geometry") if key in source}
    cells: Mapping[str, str | float] = (
        resolve_parameters(part, overrides).data["geometry"]["source"].get("cells", {})
    )
    return cells


def _with_geometry(report: ValidationReport, folder: Path) -> ValidationReport:
    """Check ``geometry.source`` of a valid model too: sizes, sides, names and files.

    The adapter that builds the geometry says it, without Gmsh. What needs the solids or the
    cells themselves, such as regions that overlap, waits for the run. A model without a
    source (a note says it), or whose file is not there yet (a warning), stays valid: the
    rest of it can be checked before the geometry exists.
    """
    if not report.ok or report.model is None or report.document is None:
        return report
    source = report.document.geometry.source
    if not source:
        text = "there is no geometry.source yet, and omphys run needs one"
        note = report.failure(SimulationError(text, ("geometry",)), "geometry")
        return replace(report, notes=(*report.notes, note))
    if "freecad" in source:  # a FreeCAD document was checked already
        return report
    try:
        try:
            plan = builder_for(source).plan(report.model, source, folder)
        except MissingFileError as error:  # a script may write it before the run
            check_mesh_settings(report.model)
            missing = report.failure(error, "geometry")
            return replace(report, warnings=(*report.warnings, missing))
    except SimulationError as error:
        return replace(report, problems=(report.failure(error, "geometry"),))
    return report if plan.extent is None else _with_extent(report, report.model, plan.extent)


def _with_extent(
    report: ValidationReport, model: SimulationModel, extent: Extent
) -> ValidationReport:
    """Check the probes and the cell size of a valid model against where its geometry lies."""
    outside = tuple(report.failure(e, "geometry") for e in outside_probes(model, extent))
    cells = CELLS_PER_VOLUME[model.geometry.space.dimension]
    warnings = report.warnings
    if (many := hopeless_mesh(model, extent, cells)) is not None:
        warnings = (*warnings, report.failure(many, "geometry"))
    return replace(report, problems=outside, warnings=warnings)


def migrate(
    path: str | Path,
    output: str | Path | None = None,
    material_folders: Iterable[str | Path] = (),
    *,
    write: bool = True,
    backup: bool = True,
) -> MigrationReport:
    """Rewrite a model or material file in the current schema version (ADR 0056).

    Comments, key order, line ends and encoding are kept. The file is written only if the
    result validates, whole or not at all; a file already at the current version is not
    touched.

    Parameters
    ----------
    path : str or Path
        The model or material file (YAML).
    output : str or Path, optional
        Write there instead of over the file.
    material_folders : iterable of str or Path, optional
        As in :func:`validate`, to check the result.
    write : bool, optional
        ``False`` writes nothing: ``report.needed`` and ``report.after`` say what would
        change.
    backup : bool, optional
        Keep the original as ``<path>.bak``; an existing one is never overwritten.

    Returns
    -------
    MigrationReport
        ``report.ok``, ``report.needed``, ``report.problems``, ``report.before``,
        ``report.after``, ``report.written`` and ``report.backup``.
    """
    file = Path(path)

    def check(text: str) -> tuple[Problem, ...]:
        document = document_reader().parse(text, str(file))
        if is_material(document.data):
            material_of(document)
            return ()
        return validate_text(text, file.parent, material_folders, origin=str(file)).problems

    return migrate_file(
        file,
        store=FileTextStore(),
        parser=YamlDocumentReader(),
        rewriter=RuamelRewriter(),
        migrations=schema_migrations(),
        check=check,
        write=write,
        output=Path(output) if output is not None else None,
        keep_backup=backup,
    )


def migrate_text(text: str, origin: str = "<text>") -> MigrationReport:
    """Bring the text of a model or material to the current schema version, writing no file.

    As :func:`migrate`, but what the model says is not checked, so one still being written is
    brought too. One of an earlier version with a physics, a coupling or a co-simulation of a
    module that is not installed is refused and keeps its version: what that module would change
    in it is not known.

    Parameters
    ----------
    text : str
        The YAML text.
    origin : str, optional
        What to call it in the problems.

    Returns
    -------
    MigrationReport
        ``report.after`` is the new text, the same one when ``report.needed`` is false or there
        are ``report.problems``.
    """
    return migrate_text_use_case(
        text,
        origin,
        parser=YamlDocumentReader(),
        rewriter=RuamelRewriter(),
        migrations=schema_migrations(),
        types=installed_types(),
    )


def earlier_version(text: str) -> bool:
    """Whether a model or material is of an earlier schema version, even if it is broken."""
    report = migrate_text(text)
    if report.ok or report.needed:
        return report.needed
    found = re.search(r"^[\s{]*[\"']?schema_version[\"']?\s*:\s*(\d+)", text, re.MULTILINE)
    return found is not None and int(found[1]) < CORE_SCHEMA_VERSION


def parameter_overrides(parameters: ParameterValues | None) -> dict[str, Quantity]:
    """Read parameter values given as quantities, texts with units or numbers.

    Raises
    ------
    DomainError
        If a text is not a value with a unit.
    """
    return {
        str(name): value if isinstance(value, Quantity) else quantity(value)
        for name, value in (parameters or {}).items()
    }


def constant_in(
    value: Any, unit: str, parameters: Mapping[str, Any] | None = None
) -> float | None:
    """Return a value of a model file in a unit, where it is a constant.

    Parameters
    ----------
    value : Any
        As it is written: a number, ``"25 degC"``, ``$name`` or ``$(expression)``.
    unit : str
        The unit of the result.
    parameters : mapping, optional
        The ``parameters`` of the model, as they are written.

    Returns
    -------
    float or None
        The value; ``None`` if it is not one constant (an expression in the place or the time, a
        table), is malformed or is of another dimension.

    Examples
    --------
    >>> constant_in("$(-load / 2)", "Pa", {"load": "3 kPa"})
    -1500.0
    >>> constant_in("$(x)", "Pa") is None
    True
    """
    used = parameters if isinstance(value, str) and "$" in value else {}
    found = resolve_parameters({PARAMETERS_KEY: used or {}, "value": value})
    if found.problems:
        return None
    try:
        return quantity(found.data["value"]).to(unit)
    except DomainError:
        return None


def run(
    path: str | Path,
    output_dir: str | Path | None = None,
    material_folders: Iterable[str | Path] = (),
    *,
    parameters: ParameterValues | None = None,
    progress: ProgressReporter | None = None,
    strict: bool = False,
    on_warning: Callable[[str], None] | None = None,
) -> RunReport:
    """Validate, mesh and solve a model file, writing the fields and a run manifest.

    Needs the FEM engine (dolfinx, Gmsh, MPI); without it the report carries a
    problem saying so. Run in parallel with ``mpirun -n 4 omphys run ...``.

    Parameters
    ----------
    path : str or Path
        The model file (YAML).
    output_dir : str or Path, optional
        Folder for the results. Default: ``results/<model name>`` next to the
        model file.
    material_folders : iterable of str or Path, optional
        As in :func:`validate`.
    parameters : mapping, optional
        As in :func:`validate`; the manifest records the values used.
    progress : ProgressReporter, optional
        Receives the progress events of the run (ADR 0036 §5; see
        :func:`progress_stream` and ``docs/reference/progress.md``), Python
        warnings raised during the run included.
    strict : bool, optional
        Refuse a model or material file of an older schema version instead of
        migrating it in memory with a warning (ADR 0056).
    on_warning : callable, optional
        Called during the run with the text of a warning that may be a reason to stop it: sizes
        that ask for very many cells, before the mesh is made. The other warnings are in the
        report, and ``progress`` receives them all.

    Returns
    -------
    RunReport
        ``report.ok``, ``report.output_dir``, ``report.result`` (files and field
        ranges), ``report.manifest`` and ``report.problems``.
    """
    model_file = Path(path)
    with _warnings_to(progress):
        return run_model(
            model_file,
            Path(output_dir) if output_dir is not None else None,
            reader=document_reader(strict=strict),
            catalog=EntryPointPhysicsCatalog(),
            materials=_material_library(model_file, material_folders, strict=strict),
            mesher=GmshMesher(
                progress if on_warning is None else _WarningsAtOnce(progress, on_warning)
            ),
            solver=FenicsxSolverBackend(progress),
            manifest_writer=JsonManifestWriter(),
            core_version=__version__,
            couplings=EntryPointCouplingCatalog(folder=model_file.parent),
            overrides=parameter_overrides(parameters),
            progress=progress,
            table_writer=CsvTableWriter(),
            provenance=PackageProvenance(),
        )


@dataclass(frozen=True, slots=True)
class _WarningsAtOnce:
    """A reporter that also gives the text of each warning to a function."""

    inner: ProgressReporter | None
    tell: Callable[[str], None]

    def emit(self, event: str, data: Mapping[str, Any]) -> None:
        """Pass the event on, and its text if it is a warning."""
        if self.inner is not None:
            self.inner.emit(event, data)
        if event == "warning":
            self.tell(str(data["message"]))


def progress_stream(stream: TextIO) -> ProgressReporter:
    """Return a reporter writing one JSON object per line to ``stream`` (``--progress jsonl``).

    Every line is flushed as it is written. Under MPI only the process of rank
    0 writes, so a parallel run gives one stream. The format is in
    ``docs/reference/progress.md`` and :func:`progress_json_schema`.
    """
    return JsonLinesProgress(stream, enabled=_mpi_rank() == 0)


def progress_json_schema() -> dict[str, Any]:
    """JSON Schema of a line of the progress stream (ADR 0036 §5)."""
    return progress_schema()


@contextmanager
def _warnings_to(progress: ProgressReporter | None) -> Iterator[None]:
    """Also send the Python warnings raised inside the block as ``warning`` events."""
    if progress is None:
        yield
        return
    with warnings.catch_warnings():
        shown = warnings.showwarning

        def show(message: Warning | str, category: type[Warning], *args: Any, **kw: Any) -> None:
            progress.emit("warning", {"message": f"{category.__name__}: {message}"})
            shown(message, category, *args, **kw)

        warnings.showwarning = show
        yield


def preview(
    path: str | Path,
    output: str | Path | None = None,
    material_folders: Iterable[str | Path] = (),
    *,
    parameters: ParameterValues | None = None,
    geometry_only: bool = False,
    full_mesh: bool = False,
) -> PreviewReport:
    """Build a model's geometry with the names the solver uses, without the FEM engine.

    The geometry source is read with Gmsh and named as in a run (regions,
    outer boundaries, interfaces, selectors), then tessellated coarsely: in
    3D the triangles of its faces, in 2D the triangles of its regions and
    the segments of their edges, in 1D the segments and their end points.
    Each cell carries the ``region``, ``boundary`` and ``interface`` tag of the
    run and the ``entity`` (CAD face) it lies on, for picking (ADR 0036 §6).
    Needs Gmsh only (no dolfinx, MPI or PETSc).

    Parameters
    ----------
    path : str or Path
        The model file (YAML); it must validate, unless ``geometry_only``.
    output : str or Path, optional
        A ``.vtu`` file to write the tessellation to (VTK XML, for ParaView or
        PyVista); nothing is written when omitted.
    material_folders : iterable of str or Path, optional
        As in :func:`validate`.
    parameters : mapping, optional
        As in :func:`validate` (a parameter may set a size of the geometry).
    geometry_only : bool, optional
        Check and build only the ``geometry`` and ``mesh`` blocks (and the
        ``parameters``): materials, physics and studies may be missing or wrong,
        as while a model is being written (the GUI's 3D view). Problems in the
        geometry are still reported with their line. Periodic constraints are not
        applied (ADR 0036, addendum of 2026-12-13).
    full_mesh : bool, optional
        Mesh as :func:`run` does and give those cells (in 3D, their facets on the faces), with
        their number and quality in ``report.preview.report["mesh"]`` (ADR 0075). Without it
        ``report.preview.report["estimated_cells"]`` has about how many there would be, for
        sizes given by hand.

    Returns
    -------
    PreviewReport
        ``report.ok``, ``report.preview`` (points, cells, cell data and the
        tags by name), ``report.output`` and ``report.problems``.
    """
    model_file = Path(path)
    from omphys.infrastructure.io.vtu import VtuPreviewWriter  # loads the XML and URL modules

    return preview_model(
        model_file,
        Path(output) if output is not None else None,
        reader=document_reader(),
        catalog=EntryPointPhysicsCatalog(),
        materials=_material_library(model_file, material_folders),
        previewer=GmshPreviewer(),
        writer=VtuPreviewWriter(),
        couplings=EntryPointCouplingCatalog(folder=model_file.parent),
        overrides=parameter_overrides(parameters),
        geometry_only=geometry_only,
        full_mesh=full_mesh,
    )


def mesh_quality(
    path: str | Path,
    material_folders: Iterable[str | Path] = (),
    *,
    parameters: ParameterValues | None = None,
) -> MeshQualityReport:
    """Mesh a model's geometry as :func:`run` does and measure its cells, without solving (RF-04).

    Needs Gmsh only (no dolfinx, MPI or PETSc). ``omphys run`` records the same
    report in ``manifest.json`` under ``mesh.quality``.

    Parameters
    ----------
    path : str or Path
        The model file (YAML); it must validate.
    material_folders : iterable of str or Path, optional
        As in :func:`validate`.
    parameters : mapping, optional
        As in :func:`validate`.

    Returns
    -------
    MeshQualityReport
        ``report.ok``, ``report.quality`` (SICN and gamma: ``min``, ``mean``,
        ``p1``, ``p5``, ``p50``, overall and per region, ``below_threshold``,
        ``inverted`` and the ``worst`` cells) and ``report.problems``.
    """
    model_file = Path(path)
    return inspect_mesh(
        model_file,
        reader=document_reader(),
        catalog=EntryPointPhysicsCatalog(),
        materials=_material_library(model_file, material_folders),
        inspector=GmshQualityInspector(),
        couplings=EntryPointCouplingCatalog(folder=model_file.parent),
        overrides=parameter_overrides(parameters),
    )


def sweep(
    path: str | Path,
    output_dir: str | Path | None = None,
    material_folders: Iterable[str | Path] = (),
    *,
    jobs: int = 1,
    restart: bool = False,
    on_point: Callable[[PointOutcome], None] | None = None,
    progress: ProgressReporter | None = None,
    design: Sweep | None = None,
) -> SweepReport:
    """Solve a model at every point of its ``sweep`` block and tabulate the results (ADR 0031).

    Every point is first validated; then each is solved as :func:`run` with
    the point's parameter values, in ``<output_dir>/point_<i>``, and the
    scalar results (probes, boundary quantities, field ranges, modes) go to
    ``sweep.json`` and ``sweep.csv``. Points finished by an earlier sweep of
    the same model, with the same content of the files it names, are not solved
    again unless ``restart``; a note says which were kept from another version of
    Omphys or of a module. Needs the FEM engine.

    Parameters
    ----------
    path : str or Path
        The model file (YAML), with ``parameters`` and ``sweep`` blocks.
    output_dir : str or Path, optional
        The sweep's folder. Default: ``results/<model name>`` next to the file.
    material_folders : iterable of str or Path, optional
        As in :func:`validate`.
    jobs : int, optional
        Points solved at once, each in its own serial process (default 1: one
        after another, in this process). Each process takes a core: keep it
        below the free cores. Not with ``mpirun``, where every point is
        solved in parallel by all processes instead.
    restart : bool, optional
        Solve every point again, even those finished earlier.
    on_point : callable, optional
        Called with each point's outcome as it ends (progress).
    progress : ProgressReporter, optional
        Receives the progress events of the sweep (ADR 0036 §5): ``sweep_start``,
        ``point_start`` and ``point_end`` per point, and, for points solved in
        this process (``jobs`` 1), the events of each run with its ``point``.
    design : Sweep, optional
        The points to solve instead of the file's ``sweep`` block; how
        :func:`omphys.interfaces.uq.sensitivity` runs its samples (ADR 0058).

    Returns
    -------
    SweepReport
        ``report.ok``, ``report.points``, ``report.summary`` and ``report.problems``.
    """
    model_file = Path(path)
    library = _material_library(model_file, material_folders)
    folder = Path(output_dir) if output_dir is not None else None
    reader = document_reader()
    catalog = EntryPointPhysicsCatalog()
    couplings = EntryPointCouplingCatalog(folder=model_file.parent)
    runner: PointRunner
    if jobs > 1:
        if _mpi_size() > 1:
            msg = "--jobs cannot be used under mpirun: every point already runs on all processes"
            if progress is not None:
                progress.emit("error", {"message": msg})
                progress.emit("done", {"ok": False, "output_dir": None, "summary": None})
            return SweepReport(
                validate(model_file, material_folders), folder, problems=(Problem(msg),)
            )
        runner = ProcessPointRunner(model_file, jobs, [Path(f) for f in material_folders])
    else:

        def solve(task: PointTask) -> PointOutcome:
            scoped = (
                None if progress is None else ScopedProgress(progress, {"point": task.point.index})
            )
            report = run_model(
                model_file,
                task.folder,
                reader=reader,
                catalog=catalog,
                materials=library,
                mesher=GmshMesher(scoped),
                solver=FenicsxSolverBackend(scoped),
                manifest_writer=JsonManifestWriter(),
                core_version=__version__,
                couplings=couplings,
                overrides=task.point.overrides,
                progress=scoped,
                table_writer=CsvTableWriter(),
                provenance=PackageProvenance(),
            )
            if report.ok:
                return PointOutcome(task, report.manifest)
            return PointOutcome(task, None, tuple(str(p) for p in report.problems))

        runner = SerialPointRunner(solve, progress)
    with _warnings_to(progress):
        return sweep_model(
            model_file,
            folder,
            reader=reader,
            catalog=catalog,
            materials=library,
            runner=runner,
            manifests=JsonManifestReader(),
            geometry_files=HashedGeometryFiles(),
            manifest_writer=JsonManifestWriter(),
            table_writer=CsvTableWriter(),
            core_version=__version__,
            couplings=couplings,
            restart=restart,
            on_point=on_point,
            progress=progress,
            design=design,
            provenance=PackageProvenance(),
        )


def _mpi_rank() -> int:
    """Return the rank of this process; 0 without MPI."""
    try:
        from mpi4py import MPI
    except ImportError:
        return 0
    return int(MPI.COMM_WORLD.rank)


def _mpi_size() -> int:
    """Return the number of MPI processes; 1 without MPI."""
    try:
        from mpi4py import MPI
    except ImportError:
        return 1
    return int(MPI.COMM_WORLD.size)


def verify(
    path: str | Path, material_folders: Iterable[str | Path] = (), *, per_term: bool = False
) -> VerificationReport:
    """Run the convergence study of a model's ``verification:`` block (ADR 0026).

    The physics the block names is solved, stationary, with the source and
    boundary data that make the manufactured solution exact, on meshes with
    ``mesh.max_size`` halved at each level; the L2 and H1 errors must fall at
    rates ``p + 1`` and ``p``. Needs the FEM engine.

    Parameters
    ----------
    path : str or Path
        The model file (YAML).
    material_folders : iterable of str or Path, optional
        As in :func:`validate`.
    per_term : bool, optional
        Repeat the study for each term of the equation alone (with the
        diffusion) and for each natural boundary condition alone, so a
        failure names the term or the condition (``pde`` only).

    Returns
    -------
    VerificationReport
        ``report.levels`` (errors per mesh), ``report.l2_rate``,
        ``report.h1_rate``, ``report.expected``, ``report.ok``, ``report.problems``
        and, with ``per_term``, ``report.terms`` and ``report.conditions``.
    """
    model_file = Path(path)
    return verify_model(
        model_file,
        reader=document_reader(),
        catalog=EntryPointPhysicsCatalog(),
        materials=_material_library(model_file, material_folders),
        mesher=GmshMesher(),
        solver=FenicsxManufacturedSolver(),
        couplings=EntryPointCouplingCatalog(folder=model_file.parent),
        per_term=per_term,
    )


def report(
    target: str | Path,
    output: str | Path | None = None,
    *,
    html: bool = False,
    plots: bool = True,
) -> ReportOutcome:
    """Write the report of a run from its manifest, without solving again (ADR 0047).

    It names files without their folders, so it does not tell whose computer made the run.

    Parameters
    ----------
    target : str or Path
        The results folder of :func:`run` (``omphys run``) or its ``manifest.json``.
    output : str or Path, optional
        The report file; ``.html`` gives HTML, anything else Markdown. Default:
        ``report.md`` (``report.html`` with ``html``) in the results folder.
    html : bool, optional
        Default to HTML.
    plots : bool, optional
        Draw the probe and region series (PNG next to the report) when
        matplotlib is installed; the report says so when it is not.

    Returns
    -------
    ReportOutcome
        ``outcome.ok``, ``outcome.written`` (``path``, ``plots``, ``notes``) and
        ``outcome.problems``.
    """
    return report_run(
        Path(target),
        manifests=JsonManifestReader(),
        tables=CsvTableReader(),
        writer=ReportFileWriter(),
        output=Path(output) if output is not None else None,
        html=html,
        plots=plots,
        folders=(Path(target).resolve(), Path.home()),
    )


class _ApiCaseRunner:
    """Runs a benchmark case with :func:`run` and :func:`verify` (the FEM engine)."""

    def run(self, model: Path, output_dir: Path) -> RunOutcome:
        found = run(model, output_dir)
        if not found.ok:
            return RunOutcome(None, tuple(str(p) for p in found.problems))
        return RunOutcome(found.manifest)

    def verify(self, model: Path) -> ConvergenceOutcome:
        found = verify(model)
        problems = tuple(str(p) for p in found.problems)
        if not found.solved:
            problems = problems or ("the convergence study did not run",)
            return ConvergenceOutcome(math.nan, math.nan, (0, 0), problems)
        return ConvergenceOutcome(found.l2_rate, found.h1_rate, found.expected, problems)


def _benchmark_source() -> ModuleBenchmarkSource:
    return ModuleBenchmarkSource(EntryPointModuleSource(core_version=__version__))


def _given(files: Iterable[str | Path]) -> list[BenchmarkDeclaration]:
    return [file_declaration(Path(f)) for f in files]


def benchmarks(modules: Iterable[str] = (), *, files: Iterable[str | Path] = ()) -> BenchReport:
    """List the benchmark cases the installed modules declare, without running them.

    Parameters
    ----------
    modules : iterable of str, optional
        Module names; every module with a declaration when empty.
    files : iterable of str or Path, optional
        Declaration files given by hand (e.g. ``benchmarks/validation/benchmarks.yaml``);
        with files and no module, only the files.

    Returns
    -------
    BenchReport
        ``report.suites`` (each with its ``cases``) and ``report.problems``.
    """
    return list_benchmarks(_benchmark_source(), modules=tuple(modules), extra=_given(files))


def bench(
    modules: Iterable[str] = (),
    *,
    files: Iterable[str | Path] = (),
    output_dir: str | Path = "omphys-bench",
    quick: bool = False,
    on_case: Callable[[CaseOutcome], None] | None = None,
) -> BenchReport:
    """Run the benchmarks the modules declare and decide each case (ADR 0047, RF-11).

    A ``run`` case is solved as :func:`run` and its checks compare manifest
    values with references; a ``convergence`` case runs :func:`verify`. A case
    whose required files or reference file are missing is skipped, not failed.
    Needs the FEM engine.

    Parameters
    ----------
    modules : iterable of str, optional
        Module names; every module with a declaration when empty.
    files : iterable of str or Path, optional
        As in :func:`benchmarks`.
    output_dir : str or Path, optional
        Results of the runs, in ``<output_dir>/<suite>/<case>``.
    quick : bool, optional
        Only the cases marked ``quick``.
    on_case : callable, optional
        Called with each case's outcome as soon as it is decided.

    Returns
    -------
    BenchReport
        ``report.outcomes`` (verdict, checks with measured value, expected and
        bound), ``report.ok`` and ``report.problems``.
    """
    return run_benchmarks(
        _benchmark_source(),
        _ApiCaseRunner(),
        YamlMappingReader(),
        Path(output_dir),
        modules=tuple(modules),
        extra=_given(files),
        quick=quick,
        on_case=on_case,
    )


def cad_entities(path: str | Path, unit: str | None = None) -> tuple[CadEntity, ...]:
    """List the solids and faces of a CAD file (STEP, IGES, BREP, STL), in metres.

    Use it to write ``geometry.source``: solid names select regions, and the
    face bounding boxes help to choose ``plane`` or ``box`` selectors for
    boundaries. A file of planar faces (a 2D section) lists its faces and
    edges instead, for ``line`` or ``box`` selectors. An STL file lists its
    closed shells as solids (named after the ASCII ``solid`` block, else the
    file stem) and the faces Gmsh makes of its facets (feature angle 40 deg).
    Needs Gmsh.

    Parameters
    ----------
    path : str or Path
        The CAD file.
    unit : str, optional
        Length unit of a BREP or STL file (e.g. ``mm``); STEP and IGES carry their own.

    Raises
    ------
    SimulationError
        If the file cannot be read or Gmsh is missing.
    """
    if Path(path).suffix.lower() == STL_SUFFIX:
        return stl_inventory(Path(path), unit)
    return inventory(Path(path), unit)


def freecad_document(path: str | Path) -> DocumentReport:
    """List what a FreeCAD document offers a model (ADR 0067): its solids, faces and cells.

    Use it to write ``geometry.source``: regions take the labels of solids and groups,
    boundaries those of ``SubShapeBinder`` objects, and ``cells`` sets the cells with an
    alias. What a run would refuse is listed with the reason. The file is only read: neither
    Gmsh nor FreeCAD is needed.

    Parameters
    ----------
    path : str or Path
        The document (``.FCStd``).

    Raises
    ------
    SimulationError
        If the file is not a FreeCAD document that can be read.
    """
    try:
        return report_document(Path(path))
    except FreeCadError as error:
        raise SimulationError(str(error)) from error


def mesh_groups(path: str | Path, cell_data: str | None = None) -> tuple[MeshGroup, ...]:
    """List the named groups of a mesh file (Gmsh, Abaqus, Nastran, VTK, XDMF).

    The highest dimension comes first. ``cell_data`` names the cell array that numbers the
    groups of a VTK or XDMF file with several.

    Use it to write ``geometry.source`` for a mesh file: groups of the mesh
    dimension select regions, groups one dimension lower select boundaries.
    Needs Gmsh.

    Raises
    ------
    SimulationError
        If the file cannot be read or Gmsh is missing.
    """
    return groups_of(Path(path), cell_data)


def _material_library(
    model_file: Path, material_folders: Iterable[str | Path], *, strict: bool = False
) -> YamlMaterialLibrary:
    return _material_library_in(model_file.parent, material_folders, strict=strict)


def _material_library_in(
    base_folder: Path, material_folders: Iterable[str | Path], *, strict: bool = False
) -> YamlMaterialLibrary:
    folders = material_search_folders(base_folder, material_folders)
    return YamlMaterialLibrary(folders, document_reader(strict=strict))


def model_schema(*, modules: bool = False, language: str | None = None) -> dict[str, object]:
    """Return the JSON Schema of the model file, for editor autocompletion (ADR 0004).

    Parameters
    ----------
    modules : bool, optional
        Complete the schema with what the installed modules declare (ADR 0036):
        the boundary conditions, sources, options, degrees and parameters of
        each physics, the couplings' roles, the keys of each kind of co-simulation
        that declares them, the material properties they read
        and the shapes of ``geometry.source``, with the ``x-omphys-*``
        keywords (units, dimensions, what values may vary in, name pickers).
        ``False`` by default: the shape common to every model file.
    language : str, optional
        Give the titles and descriptions of the complete schema in this language
        (``"pt_BR"``), where the core and the modules have them (ADR 0073). What they do not
        have stays in English, as everything does by default. Names, units and values
        never change.

    Raises
    ------
    ValueError
        If ``language`` is not a code such as ``pt_BR``, or is given without ``modules``.

    Examples
    --------
    >>> from omphys.interfaces.api import model_schema
    >>> schema = model_schema(modules=True)
    >>> "GeometryDoc" in schema["$defs"]
    True
    """
    from omphys.application.dto.schema import ModelDoc

    if not modules:
        if language is not None:
            msg = "language is for the complete schema: use modules=True"
            raise ValueError(msg)
        return ModelDoc.model_json_schema()
    from omphys.application.dto.complete_schema import complete_model_schema
    from omphys.infrastructure.gmsh.cad import CadSource
    from omphys.infrastructure.gmsh.csg import CsgSource
    from omphys.infrastructure.gmsh.freecad import FreeCadSource
    from omphys.infrastructure.gmsh.meshfile import MeshFileSource
    from omphys.infrastructure.gmsh.primitives import PrimitiveSource
    from omphys.infrastructure.gmsh.stl import StlSource

    report = installed_interfaces()
    said = None
    if language is not None:
        from omphys.infrastructure.plugins.locales import ModuleTranslationSource

        modules_source = EntryPointModuleSource(core_version=__version__)
        said = ModuleTranslationSource(modules_source).translations(language)
    schema = complete_model_schema(
        report.physics,
        report.couplings,
        (CadSource, FreeCadSource, StlSource, MeshFileSource, PrimitiveSource, CsgSource),
        problems=(*report.problems, *(said.problems if said else ())),
        co_simulations=report.co_simulations,
    )
    if said is None:
        return schema
    from omphys.application.dto.localized_schema import localized_schema

    return localized_schema(schema, said.texts)
