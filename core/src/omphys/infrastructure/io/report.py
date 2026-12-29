"""Write a run report (ADR 0047): Markdown or HTML, plots drawn with matplotlib when installed.

An HTML report is one file: its pictures are inside it, it asks nothing of the network and runs
no script, so it can be sent by mail as it is. It is drawn on white whatever the colours of the
system, and prints on A4 or letter paper without a table row or a picture cut in two. The
pictures of a Markdown report go to ``<report stem>_plots/<name>.png`` next to it, linked by
relative paths, so the folder can be moved or zipped.

matplotlib is optional (not a dependency of the core): without it the report
is written all the same, with a note that the plots were skipped. It is
imported inside :meth:`ReportFileWriter.write`, and draws without a window.
Only MPI rank 0 writes.
"""

from __future__ import annotations

import base64
import csv
import html
import io
import re
from collections.abc import Mapping, Sequence
from pathlib import Path

from omphys.application.ports.report import (
    Picture,
    Plot,
    ReportDocument,
    Section,
    Table,
    WrittenReport,
)
from omphys.infrastructure.io.manifest import _barrier, _rank

HTML_STYLE = """
:root{color-scheme:light}
*{box-sizing:border-box}
body{margin:0;background:#fff;color:#1d2529;
 font:15px/1.5 "Segoe UI",system-ui,-apple-system,"Helvetica Neue",Arial,sans-serif}
main{max-width:58rem;margin:0 auto;padding:2.2rem 1.5rem 3rem}
header{border-bottom:3px solid #008075;padding-bottom:.7rem;margin-bottom:1.2rem}
h1{font-size:1.9rem;line-height:1.2;margin:0 0 .3rem;font-weight:650}
h2{font-size:1.3rem;margin:2.2rem 0 .6rem;padding-bottom:.25rem;border-bottom:1px solid #cfd8d7;
 color:#00665e}
h3{font-size:1.08rem;margin:1.5rem 0 .4rem}
h1,h2,h3,p,li,figcaption,.long{overflow-wrap:anywhere}
p{margin:.4rem 0 .7rem;max-width:48rem}
ul{margin:.4rem 0 .9rem;padding-left:1.2rem}
.origin{color:#56646a;margin:0}
.warning{border-left:4px solid #c77700;background:#fff6e6;padding:.55rem .8rem;margin:.8rem 0;
 max-width:none}
.scroll{overflow-x:auto;margin:.6rem 0 1.1rem}
table{border-collapse:collapse;min-width:45%;max-width:100%;font-size:.93rem}
caption{text-align:left;font-weight:600;padding:0 0 .35rem}
th,td{padding:.32rem .8rem .32rem 0;text-align:left;vertical-align:top;
 border-bottom:1px solid #e1e7e6}
th{border-bottom:1.5px solid #8fa19f;font-weight:600;color:#3b484d}
td.n,th.n{text-align:right;font-variant-numeric:tabular-nums}
.key{display:inline-block;width:.8em;height:.8em;margin-right:.5em;border-radius:2px;
 vertical-align:-.05em;print-color-adjust:exact;-webkit-print-color-adjust:exact}
.pictures{display:flex;flex-wrap:wrap;gap:1rem 1.2rem;margin:.6rem 0 1rem}
figure{margin:0;flex:1 1 100%}
figure.half{flex:1 1 18rem;max-width:calc(50% - .6rem)}
figure img{display:block;width:100%;height:auto;border:1px solid #e1e7e6}
figcaption{font-size:.88rem;color:#56646a;padding-top:.35rem}
@media (max-width:40rem){figure.half{max-width:none}}
@page{margin:16mm 15mm}
@media print{
 body{font-size:10.2pt}
 main{max-width:none;padding:0}
 h2,h3,h3+p,p:has(+.scroll),caption,thead{break-after:avoid}
 figure:not(.half) img{width:auto;max-width:100%;max-height:92mm;margin:0 auto}
 h2,h3,caption,figure,tr,ul,.warning,.whole{break-inside:avoid}
 .scroll{overflow:visible}
 thead{display:table-header-group}
 .warning{print-color-adjust:exact;-webkit-print-color-adjust:exact}
}
"""

SHORT_TABLE = 12
"""A table of at most this many rows is not cut in two by the end of a page."""

_POLICY = "default-src 'none'; img-src data:; style-src 'unsafe-inline'"
"""What a browser may do with the page: show it, and nothing from outside it."""

_LONG_WORD = re.compile(r"\S{25}")
"""A word of a table that may be cut in two: the others keep their column wide enough."""

_COLOUR = re.compile(r"#[0-9a-fA-F]{6}")
_NUMBER = re.compile(r"[-+]?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?( ?%)?")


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
            Draw the plots; skipped with a note when matplotlib is missing. The pictures that
            the document brings drawn are always there.
        """
        notes: list[str] = []
        files: list[Path] = []
        if _rank() == 0:
            path.parent.mkdir(parents=True, exist_ok=True)
            sections = [part for section in document.sections for part in section.walk()]
            found = {p.name: p.png for s in sections for p in s.pictures}
            every = [p for s in sections for p in s.plots]
            if plots and every:
                found |= _draw(every, notes)
            elif every:
                notes.append("plots not drawn (--no-plots)")
            if path.suffix.lower() in (".html", ".htm"):
                text = html_page(document, found, notes)
            else:
                folder = path.parent / f"{path.stem}_plots"
                links = {}
                for name, png in found.items():
                    folder.mkdir(exist_ok=True)
                    files.append(folder / f"{_file_name(name)}.png")
                    files[-1].write_bytes(png)
                    links[name] = files[-1].relative_to(path.parent)
                text = _markdown(document, links, notes)
            path.write_text(text, encoding="utf-8")
        _barrier()
        return WrittenReport(path, tuple(files), tuple(notes))


def _draw(plots: list[Plot], notes: list[str]) -> dict[str, bytes]:
    """Draw each plot as a PNG; a note instead when matplotlib is missing."""
    try:
        import matplotlib.backends.backend_agg  # noqa: F401
        from matplotlib.figure import Figure
    except ImportError:
        notes.append("plots skipped: matplotlib is not installed (pip install matplotlib)")
        return {}
    drawn = {}
    for plot in plots:
        figure = Figure(figsize=(7, 4), layout="constrained")
        axes = figure.add_subplot()
        for curve in plot.curves:
            marker = "o" if len(curve.x) <= 30 else None
            axes.plot(curve.x, curve.y, marker=marker, markersize=3, label=curve.label)
        axes.set_title(plot.title)
        axes.set_xlabel(plot.x_label)
        axes.set_ylabel(plot.y_label)
        axes.grid(visible=True, alpha=0.3)
        if 1 < len(plot.curves) <= 12:
            axes.legend(fontsize="small")
        stream = io.BytesIO()
        figure.savefig(stream, format="png", dpi=150, metadata={"Software": None})
        drawn[plot.name] = stream.getvalue()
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


def _md_section(section: Section, images: Mapping[str, Path], level: int = 2) -> list[str]:
    lines = [f"{'#' * level} {section.title}", ""]
    for warning in section.warnings:
        lines += [f"> {warning}", ""]
    for paragraph in section.text:
        lines += [paragraph, ""]
    for picture in section.pictures:
        lines += _md_image(picture, images)
        lines += [picture.caption, ""] if picture.caption else []
    if section.lines:
        lines += [f"- {line}" for line in section.lines] + [""]
    for table in section.tables:
        lines += _md_table(table)
    for plot in section.plots:
        lines += _md_image(plot, images)
    for part in section.parts:
        lines += _md_section(part, images, level + 1)
    return lines


def _md_image(shown: Picture | Plot, images: Mapping[str, Path]) -> list[str]:
    if shown.name not in images:
        return []
    return [f"![{shown.title}]({images[shown.name].as_posix()})", ""]


def _markdown(document: ReportDocument, images: Mapping[str, Path], notes: list[str]) -> str:
    lines = [f"# {document.title}", "", document.origin, ""]
    for warning in (*document.warnings, *notes):
        lines += [f"> {warning}", ""]
    for section in document.sections:
        lines += _md_section(section, images)
    return "\n".join(lines).rstrip() + "\n"


# --------------------------------------------------------------------------- HTML


def _paragraphs(texts: Sequence[str], kind: str = "") -> str:
    """Return a paragraph for each text; the line breaks inside one are kept."""
    start = f'<p class="{kind}">' if kind else "<p>"
    return "".join(
        f"{start}{html.escape(text).replace(chr(10), '<br>')}</p>\n" for text in texts if text
    )


def numeric_columns(table: Table) -> list[bool]:
    """Say which columns have only numbers: they are aligned on the right."""
    columns = zip(*table.rows, strict=False) if table.rows else ((),) * len(table.header)
    return [
        any(column) and all(_NUMBER.fullmatch(cell) or cell in ("", "-") for cell in column)
        for column in columns
    ]


def _html_cell(text: str, kind: str, key: str) -> str:
    """Return a cell, after the colour of its row; a very long word in it may be cut in two."""
    kind = ' class="long"' if _LONG_WORD.search(text) else kind
    return f"<td{kind}>{key}{html.escape(text)}</td>"


def _html_table(table: Table) -> str:
    side = [' class="n"' if number else "" for number in numeric_columns(table)]
    head = "".join(
        f"<th{kind}>{html.escape(h)}</th>" for h, kind in zip(table.header, side, strict=False)
    )
    keys = [
        f'<span class="key" style="background:{colour}"></span>'
        if _COLOUR.fullmatch(colour)
        else ""
        for colour in table.colours
    ]
    keys += [""] * (len(table.rows) - len(keys))
    body = "".join(
        "<tr>"
        + "".join(
            _html_cell(cell, kind, key if place == 0 else "")
            for place, (cell, kind) in enumerate(zip(row, side, strict=False))
        )
        + "</tr>\n"
        for row, key in zip(table.rows, keys, strict=False)
    )
    caption = f"<caption>{html.escape(table.title)}</caption>" if table.title else ""
    kind = "scroll whole" if len(table.rows) <= SHORT_TABLE else "scroll"
    return (
        f'<div class="{kind}"><table>{caption}<thead><tr>{head}</tr></thead>\n'
        f"<tbody>{body}</tbody></table></div>\n"
    )


def _figures(shown: Sequence[Picture | Plot], images: Mapping[str, bytes]) -> str:
    figures = []
    for one in shown:
        if one.name not in images:
            continue
        data = base64.b64encode(images[one.name]).decode("ascii")
        caption = one.caption if isinstance(one, Picture) else ""
        half = isinstance(one, Picture) and one.half
        figures.append(
            f"<figure{' class="half"' if half else ''}>"
            f'<img src="data:image/png;base64,{data}" alt="{html.escape(one.title)}">'
            + (f"<figcaption>{html.escape(caption)}</figcaption>" if caption else "")
            + "</figure>\n"
        )
    return f'<div class="pictures">{"".join(figures)}</div>\n' if figures else ""


def _html_section(section: Section, images: Mapping[str, bytes], level: int = 2) -> str:
    tag = f"h{min(level, 6)}"
    items = "".join(f"<li>{html.escape(line)}</li>" for line in section.lines)
    return "".join(
        (
            f"<{tag}>{html.escape(section.title)}</{tag}>\n",
            _paragraphs(section.warnings, "warning"),
            _paragraphs(section.text),
            _figures(section.pictures, images),
            f"<ul>{items}</ul>\n" if items else "",
            *(_html_table(t) for t in section.tables if t.header),
            _figures(section.plots, images),
            *(_html_section(part, images, level + 1) for part in section.parts),
        )
    )


def html_page(
    document: ReportDocument, images: Mapping[str, bytes], notes: Sequence[str] = ()
) -> str:
    """Return the page of a report, with its pictures (PNG, by name) inside it."""
    title = html.escape(document.title)
    return "".join(
        (
            "<!DOCTYPE html>\n",
            f'<html lang="{html.escape(document.language)}"><head><meta charset="utf-8">\n',
            f'<meta http-equiv="Content-Security-Policy" content="{_POLICY}">\n',
            '<meta name="viewport" content="width=device-width, initial-scale=1">\n',
            f"<title>{title}</title><style>{HTML_STYLE}</style></head>\n<body><main>\n",
            f"<header><h1>{title}</h1>{_paragraphs((document.origin,), 'origin')}</header>\n",
            _paragraphs((*document.warnings, *notes), "warning"),
            *(_html_section(section, images) for section in document.sections),
            "</main></body></html>\n",
        )
    )
