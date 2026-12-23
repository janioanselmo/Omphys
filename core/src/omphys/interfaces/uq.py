"""Sensitivity studies from Python (ADR 0058); the command is ``omphys uq``."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from pathlib import Path

from omphys import __version__
from omphys.application.ports.progress import ProgressReporter
from omphys.application.ports.sweep import PointOutcome
from omphys.application.use_cases.sensitivity_study import SensitivityReport, sensitivity_study
from omphys.application.use_cases.sweep_model import SweepReport
from omphys.domain.sweep import Sweep
from omphys.infrastructure.io.manifest import CsvTableWriter, JsonManifestWriter
from omphys.infrastructure.io.yaml_reader import YamlDocumentReader
from omphys.infrastructure.uq.salib_engine import SalibSensitivityEngine
from omphys.interfaces.api import sweep


def sensitivity(
    path: str | Path,
    output_dir: str | Path | None = None,
    material_folders: Iterable[str | Path] = (),
    *,
    jobs: int = 1,
    restart: bool = False,
    on_point: Callable[[PointOutcome], None] | None = None,
    progress: ProgressReporter | None = None,
) -> SensitivityReport:
    """Run the sensitivity study of a study file: Sobol indices or Morris screening.

    The samples are solved as the points of :func:`omphys.interfaces.api.sweep`,
    with its resuming, tables and options. Needs the FEM engine and SALib
    (``pip install "omphys[uq]"``).

    Parameters
    ----------
    path : str or Path
        The study file (YAML), which names the model file.
    output_dir : str or Path, optional
        The study's folder. Default: ``results/<name of the study file>`` next to it.
    material_folders, jobs, restart, on_point, progress
        As in :func:`omphys.interfaces.api.sweep`.

    Returns
    -------
    SensitivityReport
        ``report.ok``, ``report.indices`` (by result), ``report.problems`` and
        ``report.summary`` (the content of ``uq.json``).
    """
    folders = tuple(material_folders)

    def solve(model: Path, folder: Path, design: Sweep, events: ProgressReporter) -> SweepReport:
        return sweep(
            model,
            folder,
            folders,
            jobs=jobs,
            restart=restart,
            on_point=on_point,
            progress=None if progress is None else events,
            design=design,
        )

    return sensitivity_study(
        Path(path),
        None if output_dir is None else Path(output_dir),
        reader=YamlDocumentReader(),
        engine=SalibSensitivityEngine(),
        solve=solve,
        manifest_writer=JsonManifestWriter(),
        table_writer=CsvTableWriter(),
        core_version=__version__,
        progress=progress,
    )
