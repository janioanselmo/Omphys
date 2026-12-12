"""Ports of ``omphys report`` (ADR 0047): the report as data, its writer, the CSV tables read.

The use case builds a :class:`ReportDocument` from a run manifest (sections of
text lines, tables and plots, all plain data); a :class:`ReportWriter` renders
it (Markdown or HTML) and draws the plots when it can.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


@dataclass(frozen=True, slots=True)
class Table:
    """A table of text cells, with a header row and an optional caption."""

    header: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]
    title: str = ""


@dataclass(frozen=True, slots=True)
class Curve:
    """One curve of a plot: ``y`` against ``x``."""

    label: str
    x: tuple[float, ...]
    y: tuple[float, ...]


@dataclass(frozen=True, slots=True)
class Plot:
    """A line plot.

    Parameters
    ----------
    name : str
        File stem of the picture (unique in the report).
    title, x_label, y_label : str
        Texts of the plot (labels with units).
    curves : tuple of Curve
        The curves, each with its legend label.
    """

    name: str
    title: str
    x_label: str
    y_label: str
    curves: tuple[Curve, ...]


@dataclass(frozen=True, slots=True)
class Section:
    """A section: a title, lines of text, tables and plots, in that order."""

    title: str
    lines: tuple[str, ...] = ()
    tables: tuple[Table, ...] = ()
    plots: tuple[Plot, ...] = ()


@dataclass(frozen=True, slots=True)
class ReportDocument:
    """A run report: a title and its sections."""

    title: str
    sections: tuple[Section, ...]


@dataclass(frozen=True, slots=True)
class WrittenReport:
    """What a :class:`ReportWriter` wrote.

    Parameters
    ----------
    path : Path
        The report file.
    plots : tuple of Path
        The pictures drawn.
    notes : tuple of str
        E.g. plots skipped because matplotlib is not installed.
    """

    path: Path
    plots: tuple[Path, ...] = ()
    notes: tuple[str, ...] = ()


class ReportWriter(Protocol):
    """Renders a report document to a file, with its plots next to it."""

    def write(self, document: ReportDocument, path: Path, *, plots: bool) -> WrittenReport:
        """Write ``document`` to ``path`` (its suffix chooses the format); draw plots if asked."""
        ...


class TableReader(Protocol):
    """Reads a CSV table written by a run (probe and region series)."""

    def read(self, path: Path) -> tuple[tuple[str, ...], tuple[tuple[str, ...], ...]] | None:
        """Return the header and rows, or ``None`` if the file is missing or empty."""
        ...
