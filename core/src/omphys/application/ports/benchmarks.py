"""Ports of ``omphys bench`` (ADR 0047): where declarations come from, how cases are run."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol


@dataclass(frozen=True, slots=True)
class BenchmarkDeclaration:
    """The benchmark declaration of a module, or of a declaration file given by hand.

    Parameters
    ----------
    suite : str
        The module's name, or the file's path for a file given by hand.
    file : Path or None
        The declaration file; ``None`` when the module declares no benchmarks.
    data : Mapping or None
        The file read as a mapping; ``None`` when it could not be read.
    problems : tuple of str, optional
        Why the declaration could not be found or read.
    """

    suite: str
    file: Path | None
    data: Mapping[str, Any] | None
    problems: tuple[str, ...] = ()


class BenchmarkSource(Protocol):
    """Finds benchmark declarations: one per installed module (ADR 0047)."""

    def declarations(self) -> list[BenchmarkDeclaration]:
        """Return a declaration for every installed module, sorted by name."""
        ...


class MappingReader(Protocol):
    """Reads a file holding one mapping (a YAML reference file, a JSON manifest)."""

    def read(self, path: Path) -> Mapping[str, Any] | None:
        """Return the mapping, or ``None`` if the file is missing or not a mapping."""
        ...


@dataclass(frozen=True, slots=True)
class ConvergenceOutcome:
    """Result of an ``omphys verify`` study, as ``omphys bench`` needs it.

    Parameters
    ----------
    l2_rate, h1_rate : float
        Observed rates (NaN when not measured).
    expected : tuple of (int, int)
        Expected L2 and H1 rates, ``p + 1`` and ``p``.
    problems : tuple of str, optional
        Validation, meshing or solving problems; non-empty: nothing measured.
    """

    l2_rate: float
    h1_rate: float
    expected: tuple[int, int]
    problems: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class RunOutcome:
    """Result of an ``omphys run`` of a case's model.

    Parameters
    ----------
    manifest : Mapping or None
        The run manifest; ``None`` when the run failed.
    problems : tuple of str, optional
        Why the run failed.
    """

    manifest: Mapping[str, Any] | None
    problems: tuple[str, ...] = ()


class CaseRunner(Protocol):
    """Runs the model of a benchmark case (the FEM engine, through ``omphys run``/``verify``)."""

    def run(self, model: Path, output_dir: Path) -> RunOutcome:
        """Validate, mesh and solve ``model``, writing the results to ``output_dir``."""
        ...

    def verify(self, model: Path) -> ConvergenceOutcome:
        """Run the convergence study of the model's ``verification:`` block."""
        ...
