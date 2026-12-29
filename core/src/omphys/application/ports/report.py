"""Ports of ``omphys report`` (ADR 0047): the report as data, its writer, the CSV tables read.

The use case builds a :class:`ReportDocument` from a run manifest (sections of
text lines, tables and plots, all plain data); a :class:`ReportWriter` renders
it (Markdown or HTML) and draws the plots when it can. The graphical interface
builds one too, with the pictures of the fields and in its own language, and
gives it to the same writer.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


@dataclass(frozen=True, slots=True)
class Table:
    """A table of text cells, with a header row and an optional caption.

    Parameters
    ----------
    header : tuple of str
        The columns' names.
    rows : tuple of tuple of str
        The cells.
    title : str, optional
        The caption.
    colours : tuple of str, optional
        A colour (``#rrggbb``) for each row, shown beside its first cell: the key of a
        picture. HTML only.
    """

    header: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]
    title: str = ""
    colours: tuple[str, ...] = ()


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
class Picture:
    """A picture that is drawn already.

    Parameters
    ----------
    name : str
        File stem of the picture (unique in the report).
    title : str
        What it shows, for who cannot see it.
    png : bytes
        The PNG file.
    caption : str, optional
        The text under it.
    half : bool, optional
        Whether it may stand beside another one.
    """

    name: str
    title: str
    png: bytes
    caption: str = ""
    half: bool = False


@dataclass(frozen=True, slots=True)
class Section:
    """A section: a title, paragraphs, lines of text, pictures, tables, plots and its parts.

    Parameters
    ----------
    title : str
        The heading.
    lines : tuple of str, optional
        A list of short texts.
    tables, plots : tuple, optional
        The tables, and the plots that the writer draws.
    text : tuple of str, optional
        Paragraphs, before the rest.
    pictures : tuple of Picture, optional
        Pictures drawn already.
    warnings : tuple of str, optional
        What the reader must not miss, beside what it is about.
    parts : tuple of Section, optional
        Sections under this one.
    """

    title: str
    lines: tuple[str, ...] = ()
    tables: tuple[Table, ...] = ()
    plots: tuple[Plot, ...] = ()
    text: tuple[str, ...] = ()
    pictures: tuple[Picture, ...] = ()
    warnings: tuple[str, ...] = ()
    parts: tuple[Section, ...] = ()

    def walk(self) -> tuple[Section, ...]:
        """Return this section and every one under it, in reading order."""
        return (self, *(under for part in self.parts for under in part.walk()))


@dataclass(frozen=True, slots=True)
class ReportDocument:
    """A run report.

    Parameters
    ----------
    title : str
        The title.
    sections : tuple of Section
        What it says.
    origin : str, optional
        The line under the title: where it comes from, and when.
    warnings : tuple of str, optional
        What must be read before the rest.
    language : str, optional
        The language of its texts (``pt-BR``).
    """

    title: str
    sections: tuple[Section, ...]
    origin: str = "Written by omphys report from the run manifest."
    warnings: tuple[str, ...] = ()
    language: str = "en"


@dataclass(frozen=True, slots=True)
class WrittenReport:
    """What a :class:`ReportWriter` wrote.

    Parameters
    ----------
    path : Path
        The report file.
    plots : tuple of Path
        The picture files beside it: none for HTML, which has them inside.
    notes : tuple of str
        E.g. plots skipped because matplotlib is not installed.
    """

    path: Path
    plots: tuple[Path, ...] = ()
    notes: tuple[str, ...] = ()


class ReportWriter(Protocol):
    """Renders a report document to a file, with its pictures in it or next to it."""

    def write(self, document: ReportDocument, path: Path, *, plots: bool) -> WrittenReport:
        """Write ``document`` to ``path`` (the suffix ``.html`` chooses HTML, else Markdown)."""
        ...


class TableReader(Protocol):
    """Reads a CSV table written by a run (probe and region series)."""

    def read(self, path: Path) -> tuple[tuple[str, ...], tuple[tuple[str, ...], ...]] | None:
        """Return the header and rows, or ``None`` if the file is missing or empty."""
        ...
