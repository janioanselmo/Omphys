"""Ports of parametric sweeps (ADR 0031): running points, reading manifests, writing tables."""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from omphys.domain.sweep import SweepPoint


@dataclass(frozen=True, slots=True)
class PointTask:
    """A point of a sweep to solve, and the folder for its results.

    Parameters
    ----------
    point : SweepPoint
        The parameter values.
    folder : Path
        Where the run writes its fields and ``manifest.json``.
    points : int, optional
        Number of points of the sweep, for progress events; 0 when unknown.
    """

    point: SweepPoint
    folder: Path
    points: int = 0


@dataclass(frozen=True, slots=True)
class PointOutcome:
    """What became of a point.

    Parameters
    ----------
    task : PointTask
        The point and its folder.
    manifest : mapping or None
        The run manifest of a solved (or earlier finished) point; ``None`` on failure.
    problems : tuple of str, optional
        Why the point failed.
    skipped : bool, optional
        The point had been solved by an earlier sweep of the same model and was
        not solved again.
    """

    task: PointTask
    manifest: Mapping[str, Any] | None
    problems: tuple[str, ...] = ()
    skipped: bool = False

    @property
    def ok(self) -> bool:
        """Whether the point has results."""
        return self.manifest is not None and not self.problems

    @property
    def status(self) -> str:
        """``done``, ``skipped`` (finished earlier) or ``failed``."""
        if not self.ok:
            return "failed"
        return "skipped" if self.skipped else "done"


class PointRunner(Protocol):
    """Solves the points of a sweep, one after another or several at once."""

    def run(self, tasks: Sequence[PointTask]) -> Iterator[PointOutcome]:
        """Solve every task, yielding each outcome as it finishes (in any order)."""
        ...


class ManifestReader(Protocol):
    """Reads a manifest written by a :class:`~omphys.application.ports.ManifestWriter`."""

    def read(self, path: Path) -> Mapping[str, Any] | None:
        """Return the manifest at ``path``, or ``None`` if there is none or it is unreadable."""
        ...


@dataclass(frozen=True, slots=True)
class GeometryInputs:
    """The files a ``geometry.source`` reads, as they are now.

    Parameters
    ----------
    files : tuple of (str, str or None)
        Name in the model file and SHA-256 of each file, in order; ``None`` when it
        cannot be read. Empty for a geometry built from the model file alone.
    data_files : tuple of (str, str or None)
        The same for every file those name in turn (the HDF5 data of an ``.xdmf``), by its
        path from their folder, with ``/``. It may have more of them than a run reads.
    """

    files: tuple[tuple[str, str | None], ...] = ()
    data_files: tuple[tuple[str, str | None], ...] = ()


class GeometryFiles(Protocol):
    """Hashes the files of a geometry, each one once however many points use it."""

    def inputs(self, source: Mapping[str, Any] | None, base_dir: Path) -> GeometryInputs:
        """Return the files that ``geometry.source`` names, relative to ``base_dir``."""
        ...


class TableWriter(Protocol):
    """Writes a table of results (CSV in practice)."""

    def write(self, path: Path, header: Sequence[str], rows: Sequence[Sequence[Any]]) -> None:
        """Write ``header`` and ``rows`` to ``path``, creating the folder if needed."""
        ...
