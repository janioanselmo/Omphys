"""Write a run report (ADR 0047): Markdown or HTML, plots drawn with matplotlib when installed.

The plots go to ``<report stem>_plots/<name>.png`` next to the report and are
linked by relative paths, so the folder can be moved or zipped as it is.
matplotlib is optional (not a dependency of the core): without it the report
is written all the same, with a note that the plots were skipped. It is
imported inside :meth:`ReportFileWriter.write`, with the ``Agg`` backend (no
window). Only MPI rank 0 writes.
"""

from __future__ import annotations

import csv
import html
from pathlib import Path

from omphys.application.ports.report import Plot, ReportDocument, Section, Table, WrittenReport
from omphys.infrastructure.io.manifest import _barrier, _rank

HTML_STYLE = (
    "body{font-family:system-ui,sans-serif;max-width:72rem;margin:2rem auto;padding:0 1rem}"
    "table{border-collapse:collapse;margin:0.5rem 0 1rem}"
    "th,td{border:1px solid #ccc;padding:0.2rem 0.5rem;text-align:left;font-size:0.9rem}"
    "th{background:#f0f0f0}img{max-width:100%}"
    "caption{text-align:left;font-weight:bold;padding:0.3rem 0}"
)


class CsvTableReader:
    """Read a CSV table (header and rows of text); ``None`` if missing, unreadable or empty."""

    def read(self, path: Path) -> tuple[tuple[str, ...], tuple[tuple[str, ...], ...]] | None:
        """Return the header and the rows of ``path``."""
        try:
            with path.open(encoding="utf-8", newline="") as stream:
                lines = [tuple(row) for row in csv.reader(stream) if row]
        except (OSError, UnicodeDecodeError, csv.Error):
            return None
        if not lines:
            return None
        return lines[0], tuple(lines[1:])


class ReportFileWriter:
    """Implements :class:`~omphys.application.ports.report.ReportWriter` with files."""

    def write(self, document: ReportDocument, path: Path, *, plots: bool) -> WrittenReport:
        """Write ``document`` to ``path``: HTML if its suffix is ``.html``/``.htm``, else Markdown.

        Parameters
        ----------
        document : ReportDocument
            The report.
        path : Path
            The report file.
        plots : bool
            Draw the plots (PNG, next to the report); skipped with a note when
            matplotlib is missing.
        """
        notes: list[str] = []
        drawn: dict[str, Path] = {}
        every = [p for s in document.sections for p in s.plots]
        if _rank() == 0:
            path.parent.mkdir(parents=True, exist_ok=True)
            if plots and every:
                drawn = _draw(every, path.parent / f"{path.stem}_plots", notes)
            elif every:
                notes.append("plots not drawn (--no-plots)")
            as_html = path.suffix.lower() in (".html", ".htm")
            render = _html if as_html else _markdown
            text = render(
                document, {n: p.relative_to(path.parent) for n, p in drawn.items()}, notes
            )
            path.write_text(text, encoding="utf-8")
        _barrier()
        return WrittenReport(path, tuple(drawn.values()), tuple(notes))


def _draw(plots: list[Plot], folder: Path, notes: list[str]) -> dict[str, Path]:
    """Draw each plot to ``folder/<name>.png``; a note instead when matplotlib is missing."""
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        notes.append("plots skipped: matplotlib is not installed (pip install matplotlib)")
        return {}
    folder.mkdir(parents=True, exist_ok=True)
    drawn = {}
    for plot in plots:
        figure, axes = plt.subplots(figsize=(7, 4))
        for curve in plot.curves:
            marker = "o" if len(curve.x) <= 30 else None
            axes.plot(curve.x, curve.y, marker=marker, markersize=3, label=curve.label)
        axes.set_title(plot.title)
        axes.set_xlabel(plot.x_label)
        axes.set_ylabel(plot.y_label)
        axes.grid(visible=True, alpha=0.3)
        if 1 < len(plot.curves) <= 12:
            axes.legend(fontsize="small")
        figure.tight_layout()
        target = folder / f"{_file_name(plot.name)}.png"
        figure.savefig(target, dpi=120)
        plt.close(figure)
        drawn[plot.name] = target
    return drawn


def _file_name(name: str) -> str:
    return "".join(c if c.isalnum() or c in "_-." else "_" for c in name)


# --------------------------------------------------------------------------- Markdown


def _md_cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def _md_table(table: Table) -> list[str]:
    if not table.header:
        return []
    caption = [f"**{table.title}**", ""] if table.title else []
    lines = [
        *caption,
        "| " + " | ".join(_md_cell(h) for h in table.header) + " |",
        "|" + "|".join(" --- " for _ in table.header) + "|",
    ]
    lines += ["| " + " | ".join(_md_cell(c) for c in row) + " |" for row in table.rows]
    return [*lines, ""]


def _md_section(section: Section, images: dict[str, Path]) -> list[str]:
    lines = [f"## {section.title}", ""]
    if section.lines:
        lines += [f"- {line}" for line in section.lines] + [""]
    for table in section.tables:
        lines += _md_table(table)
    for plot in section.plots:
        if plot.name in images:
            lines += [f"![{plot.title}]({images[plot.name].as_posix()})", ""]
    return lines


def _markdown(document: ReportDocument, images: dict[str, Path], notes: list[str]) -> str:
    lines = [f"# {document.title}", "", "Written by `omphys report` from the run manifest.", ""]
    lines += [f"> {note}" for note in notes] + ([""] if notes else [])
    for section in document.sections:
        lines += _md_section(section, images)
    return "\n".join(lines).rstrip() + "\n"


# --------------------------------------------------------------------------- HTML


def _html_table(table: Table) -> str:
    head = "".join(f"<th>{html.escape(h)}</th>" for h in table.header)
    body = "".join(
        "<tr>" + "".join(f"<td>{html.escape(c)}</td>" for c in row) + "</tr>" for row in table.rows
    )
    caption = f"<caption>{html.escape(table.title)}</caption>" if table.title else ""
    return f"<table>{caption}<thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def _html(document: ReportDocument, images: dict[str, Path], notes: list[str]) -> str:
    title = html.escape(document.title)
    parts = [
        "<!DOCTYPE html>",
        '<html lang="en"><head><meta charset="utf-8">',
        f"<title>{title}</title><style>{HTML_STYLE}</style></head><body>",
        f"<h1>{title}</h1><p>Written by <code>omphys report</code> from the run manifest.</p>",
    ]
    parts += [f"<blockquote>{html.escape(note)}</blockquote>" for note in notes]
    for section in document.sections:
        parts.append(f"<h2>{html.escape(section.title)}</h2>")
        if section.lines:
            items = "".join(f"<li>{html.escape(line)}</li>" for line in section.lines)
            parts.append(f"<ul>{items}</ul>")
        parts += [_html_table(t) for t in section.tables if t.header]
        for plot in section.plots:
            if plot.name in images:
                source = html.escape(images[plot.name].as_posix())
                parts.append(f'<p><img src="{source}" alt="{html.escape(plot.title)}"></p>')
    parts.append("</body></html>")
    return "\n".join(parts) + "\n"
