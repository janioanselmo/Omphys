"""``omphys report`` without the engine: the document of a synthetic manifest (ADR 0047)."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from omphys.application.ports.report import ReportDocument, Section, WrittenReport
from omphys.application.use_cases.report_run import (
    build_report,
    cell,
    manifest_path,
    probe_plots,
    region_plots,
    report_run,
)

FOLDER = Path("/results/wall")

MANIFEST: dict[str, Any] = {
    "omphys_version": "0.1.0",
    "provenance": {
        "core": {"distribution": "omphys", "version": "0.1.0", "commit": "0123456789abcdef"},
        "modules": [
            {"distribution": "omphys-heat", "version": "0.1.0", "commit": "fedcba", "dirty": True}
        ],
    },
    "model": {"name": "wall", "file": "wall.yaml", "sha256": "abc", "source_sha256": "def"},
    "parameters": {"k": {"value": 14.9, "unit": "W/(m*K)"}},
    "started": "2026-12-11T10:00:00+00:00",
    "finished": "2026-12-11T10:00:05+00:00",
    "elapsed_s": 5.0,
    "python": "3.12.1",
    "platform": "Linux",
    "mesh": {
        "cells": 120,
        "vertices": 60,
        "quality": {
            "threshold": 0.1,
            "elements": 120,
            "sicn": {"min": 0.42, "mean": 0.8, "p1": 0.45, "p5": 0.5, "p50": 0.82},
            "gamma": {"min": 0.4, "mean": 0.78, "p1": 0.43, "p5": 0.5, "p50": 0.8},
            "below_threshold": 0,
            "inverted": 0,
        },
    },
    "geometry": {
        "source": "cad",
        "regions": {"wall": {"solids": 1, "cad_names": ["Wall"]}},
        "boundaries": {"hot": {"faces": 1, "area_m2": 0.04}},
        "note": "a note on the mapping",
    },
    "physics": {
        "heat": {
            "type": "heat_transfer",
            "discretization": {"degree": 2},
            "options": {"stabilization": "supg"},
            "parameters": {"h": {"value": 50.0, "unit": "W/(m^2*K)"}, "q": {"expression": "2*x"}},
        },
        "eq": {
            "type": "pde",
            "discretization": {"degree": 1},
            "equation": {"form": "coefficient"},
        },
    },
    "engine": {
        "engine": "fenicsx",
        "dolfinx": "0.11.0",
        "petsc": "3.25",
        "processes": 2,
        "unknowns": 500,
        "solve_s": 1.5,
        "time_steps": 10,
        "newton_iterations": 12,
        "coupling": [
            {
                "study": "s",
                "step": 1,
                "groups": [["heat", "electric"]],
                "strategy": "monolithic",
                "quantities": [
                    {
                        "coupling": "joule",
                        "name": "power",
                        "region": None,
                        "unit": "W",
                        "value": 2.0,
                    }
                ],
            }
        ],
        "events": [{"time": 1.0, "name": "reset", "value": 0.0}],
        "nonlocal": [{"physics": "heat", "summary": "1 enclosure"}],
        "matrices": [
            {
                "study": "s",
                "step": 1,
                "physics": "es",
                "name": "capacitance_matrix",
                "unit": "F/m",
                "rows": ["a", "b"],
                "columns": ["a", "b"],
                "values": [[2e-11, -1e-11], [-1e-11, 2e-11]],
                "file": "s_es_capacitance_matrix.csv",
            }
        ],
        "notes": ["physics heat: SUPG on"],
    },
    "fields": [
        {"physics": "heat", "name": "temperature", "unit": "K", "min": 293.15, "max": 473.15}
    ],
    "boundary_quantities": [
        {
            "study": "s",
            "step": 1,
            "physics": "heat",
            "name": "heat_flow",
            "boundary": "hot",
            "unit": "W",
            "value": -269.5,
        }
    ],
    "region_quantities": [
        {
            "study": "s",
            "step": 1,
            "physics": "heat",
            "name": "temperature_mean",
            "region": None,
            "unit": "K",
            "value": 400.0,
        }
    ],
    "probes": [
        {
            "study": "s",
            "step": 1,
            "physics": "heat",
            "field": "temperature",
            "probe": "centre",
            "kind": "point",
            "unit": "K",
            "value": 427.9,
            "file": "/elsewhere/s_heat_probes.csv",
        }
    ],
    "warnings": [{"material": "steel", "property": "k", "kind": "extrapolated"}],
    "files": ["/elsewhere/s_heat.xdmf", "/elsewhere/s_heat_regions.csv"],
}

PROBES = (
    ("time [s]", "probe", "index", "x [m]", "y [m]", "temperature [K]"),
    (
        ("0.0", "centre", "0", "0.5", "0.5", "300"),
        ("0.0", "line", "0", "0", "0", "300"),
        ("0.0", "line", "1", "3", "4", "310"),
        ("1.0", "centre", "0", "0.5", "0.5", "350"),
        ("1.0", "line", "0", "0", "0", "320"),
        ("1.0", "line", "1", "3", "4", ""),
    ),
)

REGIONS = (
    ("time [s]", "quantity", "region", "unit", "value"),
    (
        ("0.0", "temperature_mean", "", "K", "300"),
        ("0.0", "temperature_mean", "wall", "K", "301"),
        ("1.0", "temperature_mean", "", "K", "310"),
        ("1.0", "temperature_mean", "wall", "K", "311"),
        ("1.0", "dose", "", "J", "5"),
    ),
)


class FakeTables:
    def __init__(self, found: Mapping[Path, Any]) -> None:
        self.found = found
        self.asked: list[Path] = []

    def read(self, path: Path) -> Any:
        self.asked.append(path)
        return self.found.get(path)


class FakeManifests:
    def __init__(self, manifest: Mapping[str, Any] | None) -> None:
        self.manifest = manifest
        self.asked: list[Path] = []

    def read(self, path: Path) -> Mapping[str, Any] | None:
        self.asked.append(path)
        return self.manifest


class FakeWriter:
    def __init__(self) -> None:
        self.written: list[tuple[ReportDocument, Path, bool]] = []

    def write(self, document: ReportDocument, path: Path, *, plots: bool) -> WrittenReport:
        self.written.append((document, path, plots))
        return WrittenReport(path)


def _tables() -> FakeTables:
    return FakeTables(
        {
            FOLDER / "s_heat_probes.csv": PROBES,
            FOLDER / "s_heat_regions.csv": REGIONS,
        }
    )


def _section(document: ReportDocument, title: str) -> Section:
    return next(s for s in document.sections if s.title == title)


def _text(section: Section) -> str:
    cells = [c for t in section.tables for row in (t.header, *t.rows) for c in row]
    return "\n".join([*section.lines, *cells, *(t.title for t in section.tables)])


def test_report_has_every_part_of_the_run() -> None:
    document = build_report(MANIFEST, FOLDER, _tables())
    assert document.title == "Run report: wall"
    titles = [s.title for s in document.sections]
    assert titles == [
        "Run",
        "Parameters",
        "Mesh and geometry",
        "Physics",
        "Solver",
        "Results",
        "Plots",
        "Warnings and notes",
        "Files",
    ]
    run = _text(_section(document, "Run"))
    assert "Model: wall (wall.yaml)" in run
    assert "Omphys 0.1.0, engine fenicsx, dolfinx 0.11.0, petsc 3.25, Python 3.12.1" in run
    assert "Processes: 2" in run and "(5 s)" in run and "def" in run
    assert (
        "Packages: omphys 0.1.0 (commit 0123456789ab), omphys-heat 0.1.0 (commit fedcba, dirty)"
        in run
    )
    assert "14.9 W/(m*K)" in _text(_section(document, "Parameters"))


def test_mesh_physics_and_solver_sections() -> None:
    document = build_report(MANIFEST, FOLDER, _tables())
    mesh = _text(_section(document, "Mesh and geometry"))
    assert "mesh quality: SICN min 0.42, mean 0.8" in mesh
    assert "120 cells, 60 vertices." in mesh
    assert "source: cad" in mesh and "note: a note on the mapping" in mesh
    assert "Wall" in mesh and "0.04" in mesh and "boundary" in mesh
    physics = _section(document, "Physics")
    (table,) = physics.tables
    assert table.rows[0] == (
        "heat",
        "heat_transfer",
        "2",
        "stabilization supg",
        "h = 50 W/(m^2*K); q = 2*x",
    )
    assert table.rows[1][3:] == ("-", "-")
    assert physics.lines == ('eq: equation {"form": "coefficient"}',)
    solver = _text(_section(document, "Solver"))
    for expected in (
        "unknowns",
        "500",
        "Newton iterations",
        "monolithic",
        "heat, electric",
        "joule",
        "Events (ADR 0043)",
        "reset",
        "heat: 1 enclosure",
    ):
        assert expected in solver


def test_results_warnings_and_files() -> None:
    document = build_report(MANIFEST, FOLDER, _tables())
    results = _section(document, "Results")
    (field,) = MANIFEST["fields"]
    placed = {"study": "s", "step": 1, **field, "files": ["out/s_heat.xdmf"]}
    same = build_report({**MANIFEST, "fields": [placed]}, FOLDER, _tables())
    assert _section(same, "Results") == results  # the place of a field changes no report
    assert [t.title for t in results.tables] == [
        "Field ranges",
        "Boundary quantities",
        "Region quantities (no region: the total)",
        "Probes, at the last instant written",
        "es: capacitance_matrix (study s, step 1)",
    ]
    assert "file" not in results.tables[3].header
    assert results.tables[4].header == ("row", "a [F/m]", "b [F/m]")
    assert results.tables[4].rows[1] == ("b", "-1e-11", "2e-11")
    assert "-269.5" in _text(results) and "427.9" in _text(results)
    notes = _text(_section(document, "Warnings and notes"))
    assert "note: physics heat: SUPG on" in notes and "extrapolated" in notes
    files = _section(document, "Files")
    assert files.lines == ("2 file(s) written by the run:", "s_heat.xdmf", "s_heat_regions.csv")


def test_series_are_read_from_the_results_folder_first() -> None:
    tables = _tables()
    document = build_report(MANIFEST, FOLDER, tables)
    assert tables.asked == [FOLDER / "s_heat_probes.csv", FOLDER / "s_heat_regions.csv"]
    plots = _section(document, "Plots").plots
    assert [p.name for p in plots] == [
        "s_heat_probes_points",
        "s_heat_probes_line",
        "s_heat_regions_temperature_mean",
    ]


def test_point_probes_in_time_and_line_probes_along_the_line() -> None:
    points, line = probe_plots("s_heat_probes", *PROBES)
    (centre,) = points.curves
    assert (points.x_label, points.y_label) == ("time [s]", "temperature [K]")
    assert centre.x == (0.0, 1.0) and centre.y == (300.0, 350.0)
    first, last = line.curves
    assert first.label == "t = 0 s" and first.x == (0.0, 5.0) and first.y == (300.0, 310.0)
    assert last.y[0] == 320.0 and last.y[1] != last.y[1]  # an empty cell is NaN
    assert line.x_label == "distance along the line [m]"


def test_one_instant_of_point_probes_gives_no_plot() -> None:
    header, rows = PROBES
    assert probe_plots("p", header, tuple(r for r in rows if r[1] == "centre")[:1]) == []
    assert probe_plots("p", header, ()) == []


def test_line_probes_show_at_most_five_instants_the_last_included() -> None:
    header = ("time [s]", "probe", "index", "x [m]", "u [V]")
    rows = tuple((str(t), "l", str(i), str(i), "1") for t in range(12) for i in range(2))
    (plot,) = probe_plots("p", header, rows)
    assert [c.label for c in plot.curves] == [
        "t = 0 s",
        "t = 3 s",
        "t = 6 s",
        "t = 8 s",
        "t = 11 s",
    ]


def test_region_series_one_curve_per_region_and_none_for_one_instant() -> None:
    (plot,) = region_plots("s_heat_regions", *REGIONS)
    assert plot.y_label == "temperature_mean [K]"
    assert [c.label for c in plot.curves] == ["total", "wall"]
    assert plot.curves[1].y == (301.0, 311.0)
    assert region_plots("r", REGIONS[0], ()) == []


def test_report_run_reads_the_manifest_of_a_folder_and_writes_next_to_it() -> None:
    manifests, writer = FakeManifests(MANIFEST), FakeWriter()
    outcome = report_run(FOLDER, manifests=manifests, tables=_tables(), writer=writer)
    assert outcome.ok
    assert manifests.asked == [FOLDER / "manifest.json"]
    ((_, path, plots),) = writer.written
    assert path == FOLDER / "report.md" and plots
    report_run(
        FOLDER / "manifest.json",
        manifests=manifests,
        tables=_tables(),
        writer=writer,
        html=True,
        plots=False,
    )
    assert writer.written[-1][1:] == (FOLDER / "report.html", False)
    report_run(
        FOLDER,
        manifests=manifests,
        tables=_tables(),
        writer=writer,
        output=Path("/elsewhere/r.html"),
    )
    assert writer.written[-1][1] == Path("/elsewhere/r.html")


def test_no_manifest_is_a_problem() -> None:
    outcome = report_run(
        FOLDER, manifests=FakeManifests(None), tables=_tables(), writer=FakeWriter()
    )
    assert not outcome.ok
    assert "no run manifest" in outcome.problems[0].message


FOLDERS = {
    "windows": "F:\\Meus Clientes\\Cliente Secreto\\Ana Conceição",
    "slashes": "C:/Users/Fulano da Silva/Cliente Secreto",
    "share": "\\\\servidor\\Cliente Secreto\\Ana Conceição",
    "wsl": "/mnt/c/Users/Fulano da Silva/Cliente Secreto",
    "home": "/home/fulano/Cliente Secreto/Ana Conceição",
    "own": "/Fulano da Silva/Cliente Secreto",
}


@pytest.mark.parametrize("folder", FOLDERS.values(), ids=FOLDERS)
def test_the_report_does_not_tell_whose_computer_it_was(folder: str) -> None:
    sep = "/" if "/" in folder else "\\"
    file = f"{folder}{sep}peça um.step"
    manifest = {
        **MANIFEST,
        "model": {**MANIFEST["model"], "file": f"{folder}{sep}model.yaml"},
        "parameters": {"from": file},
        "geometry": {"source": file, "regions": {"wall": {"file": file}}},
        "physics": {"eq": {"type": "pde", "equation": {"about": file, "é": '"x" + "y"'}}},
        "engine": {
            **MANIFEST["engine"],
            "adaptive": {"warning": f"stopped: read {file} now"},
            "notes": [
                "kept as it is, 50 W/m",
                f"read '{file}' now",
                f"cannot write in {folder}",
                f"Cliente Secreto{sep}partes",
            ],
        },
        "warnings": [{"material": file, "property": "density"}],
        "files": [file],
    }
    document = build_report(manifest, FOLDER, _tables(), (folder,))
    text = document.title + "".join(_text(section) for section in document.sections)
    for secret in ("Cliente", "Secreto", "Ana", "Concei", "Fulano", "fulano", "Silva", "servidor"):
        assert secret not in text, secret
    assert text.count("um.step") >= 6  # the files are told, so the places were read
    notes = _section(document, "Warnings and notes").lines
    assert "note: kept as it is, 50 W/m" in notes
    assert (
        notes[-1].startswith("1 note(s) or warning(s) left out") and "manifest.json" in notes[-1]
    )
    assert '"é"' in text


def test_a_minimal_manifest_still_gives_a_report() -> None:
    document = build_report({"model": {"name": "m"}}, FOLDER, FakeTables({}))
    assert [s.title for s in document.sections] == [
        "Run",
        "Mesh and geometry",
        "Physics",
        "Solver",
        "Results",
        "Files",
    ]


@pytest.mark.parametrize(
    ("value", "text"),
    [(None, "-"), (True, "yes"), (0.1 + 0.2, "0.3"), ([1, 2.5], "1, 2.5"), ({"a": 1}, "a 1")],
)
def test_cells(value: Any, text: str) -> None:
    assert cell(value) == text


def test_manifest_path() -> None:
    assert manifest_path(Path("r")) == Path("r/manifest.json")
    assert manifest_path(Path("r/m.JSON")) == Path("r/m.JSON")


def test_modal_mass_has_its_own_table_with_the_cumulative_share() -> None:
    from omphys.application.use_cases.report_run import _results_section

    def mode(number: int, factor: float) -> dict[str, Any]:
        return {
            "study": "modes",
            "step": 1,
            "physics": "solid",
            "mode": number,
            "frequency": 40.0 * number,
            "participation_factor_y": factor,
            "effective_mass_y": factor**2,
            "free_mass_y": 24.5,
            "total_mass": 25.0,
            "mass_unit": "kg",
            "participation_unit": "kg^0.5",
        }

    section = _results_section({"modes": [mode(1, -3.0), mode(2, 2.0)]})
    modes, masses = section.tables
    assert modes.header == ("study", "step", "physics", "mode", "frequency")
    assert masses.header == (
        "mode",
        "participation y [kg^0.5]",
        "effective mass y [kg]",
        "cumulative y [%]",
    )
    assert masses.rows == (("1", "-3", "9", "36.00"), ("2", "2", "4", "52.00"))
    assert "total mass 25 kg, free to move: y 24.5 kg" in masses.title
    unknown = {**mode(1, -3.0), "effective_mass_y": None}  # null in the file: not finite
    masses = _results_section({"modes": [unknown, mode(2, 2.0)]}).tables[1]
    assert masses.rows == (("1", "-3", "-", "-"), ("2", "2", "4", "16.00"))
    decay = {"study": "s", "step": 1, "physics": "heat", "mode": 1, "decay_rate": 0.5}
    assert len(_results_section({"modes": [decay]}).tables) == 1

    missing = {k: v for k, v in mode(1, 0.0).items() if "mass" not in k and "partic" not in k}
    missing["modal_mass_note"] = "turned"
    section = _results_section({"modes": [missing, {**missing, "mode": 2}]})
    (modes,) = section.tables
    assert modes.header == ("study", "step", "physics", "mode", "frequency")
    assert section.lines == ("solid: modal mass (study modes, step 1) not available: turned",)


def test_a_target_not_reached_by_the_adaptive_mesh_is_a_warning() -> None:
    """ADR 0062: the run is valid, and the report says that the target was not reached."""
    text = "mesh.adaptive did not reach its target: it stopped at max_rounds (3)"
    engine = {**MANIFEST["engine"], "adaptive": {"target_reached": False, "warning": text}}
    document = build_report({**MANIFEST, "engine": engine}, FOLDER, _tables())
    assert _section(document, "Warnings and notes").lines[0] == f"warning: {text}"


@pytest.mark.parametrize("file", ["/home/ana/work/wall.yaml", r"C:\Users\ana\work\wall.yaml"])
def test_the_report_names_the_model_file_without_its_folder(file: str) -> None:
    document = build_report(
        {**MANIFEST, "model": {**MANIFEST["model"], "file": file}}, FOLDER, _tables()
    )
    assert "Model: wall (wall.yaml)" in _section(document, "Run").lines
    assert "ana" not in str(document)


def test_a_field_out_of_the_range_of_the_data_is_told_without_any_note() -> None:
    warning = {"physics": "heat", "field": "temperature", "range_of_field": [1.0, 2.0]}
    document = build_report({"warnings": [warning]}, FOLDER, _tables())
    (table,) = _section(document, "Warnings and notes").tables
    assert table.rows == (("heat", "temperature", "1, 2"),)


def test_a_property_below_its_least_value_has_a_table_of_its_own() -> None:
    field = {"physics": "heat", "field": "temperature", "kind": "extrapolated"}
    low = {"physics": "heat", "property": "density", "kind": "below_minimum", "lowest": -1.0}
    document = build_report({"warnings": [field, low]}, FOLDER, _tables())
    one, other = _section(document, "Warnings and notes").tables
    assert one.rows == (("heat", "temperature", "extrapolated"),)
    assert other.title == "Properties below the least value they may have"
    assert other.rows == (("heat", "density", "below_minimum", "-1"),)
