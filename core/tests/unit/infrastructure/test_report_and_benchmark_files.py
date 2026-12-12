"""Report files (Markdown, HTML, optional plots), CSV reading, benchmark discovery (ADR 0047)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from omphys.application.ports.module_source import DiscoveredModule
from omphys.application.ports.report import Curve, Plot, ReportDocument, Section, Table
from omphys.domain.modules import ModuleKind, ModuleManifest
from omphys.infrastructure.io.report import CsvTableReader, ReportFileWriter
from omphys.infrastructure.io.yaml_reader import YamlMappingReader
from omphys.infrastructure.plugins.benchmarks import ModuleBenchmarkSource, file_declaration

PLOT = Plot("p_points", "probes", "time [s]", "T [K]", (Curve("a", (0.0, 1.0), (1.0, 2.0)),))

DOCUMENT = ReportDocument(
    "Run report: m",
    (
        Section("Run", ("Model: m", "a | b <i>")),
        Section("Results", tables=(Table(("name", "value"), (("T", "1|2"),), "Field ranges"),)),
        Section("Plots", plots=(PLOT,)),
    ),
)


def test_markdown_report_without_plots(tmp_path: Path) -> None:
    written = ReportFileWriter().write(DOCUMENT, tmp_path / "report.md", plots=False)
    text = written.path.read_text(encoding="utf-8")
    assert text.startswith("# Run report: m\n")
    assert "## Run" in text and "- a | b <i>" in text
    assert "**Field ranges**" in text and "| T | 1\\|2 |" in text
    assert written.plots == () and written.notes == ("plots not drawn (--no-plots)",)


def test_html_report_escapes_text(tmp_path: Path) -> None:
    written = ReportFileWriter().write(DOCUMENT, tmp_path / "out" / "r.html", plots=False)
    text = written.path.read_text(encoding="utf-8")
    assert text.startswith("<!DOCTYPE html>")
    assert "<li>a | b &lt;i&gt;</li>" in text
    assert "<caption>Field ranges</caption>" in text


def test_plots_are_skipped_with_a_note_without_matplotlib(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(sys.modules, "matplotlib", None)
    written = ReportFileWriter().write(DOCUMENT, tmp_path / "report.md", plots=True)
    assert written.plots == ()
    assert "matplotlib is not installed" in written.notes[0]
    assert "matplotlib is not installed" in written.path.read_text(encoding="utf-8")


def test_plots_are_drawn_and_linked_with_matplotlib(tmp_path: Path) -> None:
    pytest.importorskip("matplotlib")
    written = ReportFileWriter().write(DOCUMENT, tmp_path / "report.md", plots=True)
    assert written.plots == (tmp_path / "report_plots" / "p_points.png",)
    assert written.plots[0].stat().st_size > 0
    assert "![probes](report_plots/p_points.png)" in written.path.read_text(encoding="utf-8")


def test_csv_tables(tmp_path: Path) -> None:
    path = tmp_path / "t.csv"
    path.write_text("a,b\n1,2\n\n3,\n", encoding="utf-8")
    assert CsvTableReader().read(path) == (("a", "b"), (("1", "2"), ("3", "")))
    assert CsvTableReader().read(tmp_path / "missing.csv") is None
    (tmp_path / "empty.csv").write_text("", encoding="utf-8")
    assert CsvTableReader().read(tmp_path / "empty.csv") is None


def test_yaml_mapping_reader(tmp_path: Path) -> None:
    (tmp_path / "ref.local.yaml").write_text("gap: 1.5 V\n", encoding="utf-8")
    (tmp_path / "list.yaml").write_text("- 1\n", encoding="utf-8")
    assert YamlMappingReader().read(tmp_path / "ref.local.yaml") == {"gap": "1.5 V"}
    assert YamlMappingReader().read(tmp_path / "list.yaml") is None
    assert YamlMappingReader().read(tmp_path / "missing.yaml") is None


def test_file_declarations_are_named_by_their_folder(tmp_path: Path) -> None:
    folder = tmp_path / "validation"
    folder.mkdir()
    (folder / "benchmarks.yaml").write_text("benchmarks: 1\ncases: {}\n", encoding="utf-8")
    (folder / "extra.yaml").write_text("benchmarks: 1\ncases: {}\n", encoding="utf-8")
    declaration = file_declaration(folder / "benchmarks.yaml")
    assert declaration.suite == "validation" and declaration.data == {"benchmarks": 1, "cases": {}}
    assert file_declaration(folder / "extra.yaml").suite == "extra"
    missing = file_declaration(folder / "nothing.yaml")
    assert missing.data is None and "cannot read" in missing.problems[0]


class FakeModules:
    def __init__(self, *found: DiscoveredModule) -> None:
        self.found = list(found)

    def discover(self) -> list[DiscoveredModule]:
        return self.found


def _manifest(name: str, benchmarks: str = "") -> ModuleManifest:
    return ModuleManifest(name, "0.1.0", ModuleKind.PHYSICS, ">=0.1", benchmarks=benchmarks)


def test_module_benchmarks_are_found_in_their_package() -> None:
    source = ModuleBenchmarkSource(
        FakeModules(
            DiscoveredModule("x", _manifest("zeta", "omphys:py.typed")),
            DiscoveredModule("y", _manifest("alpha")),
            DiscoveredModule("z", None, ("failed to load",)),
            DiscoveredModule("w", _manifest("beta", "omphys:no/such.yaml")),
            DiscoveredModule("v", _manifest("gamma", "no_such_package_xyz:b.yaml")),
        )
    )
    alpha, beta, gamma, zeta = source.declarations()
    assert (alpha.suite, alpha.file, alpha.problems) == ("alpha", None, ())
    assert "not found" in beta.problems[0]
    assert "cannot find package" in gamma.problems[0]
    # py.typed is an empty file: found, but not a mapping
    assert zeta.file is not None and zeta.file.name == "py.typed"
    assert zeta.problems and "cannot read" in zeta.problems[0]
