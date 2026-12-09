"""The run_model use case with fake mesher, solver and manifest writer."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from omphys.application.ports.simulation import (
    FieldSummary,
    MeshedGeometry,
    ProbeSummary,
    RangeWarning,
    SimulationError,
    SolveResult,
)
from omphys.application.use_cases.run_model import (
    MANIFEST_NAME,
    RunReport,
    model_fingerprint,
    run_model,
)
from omphys.domain.model import SimulationModel
from omphys.infrastructure.io.yaml_reader import YamlDocumentReader
from omphys.infrastructure.material_db.yaml_library import YamlMaterialLibrary
from omphys.infrastructure.plugins.physics_catalog import EntryPointPhysicsCatalog

MODEL = """\
schema_version: 1
name: bar
geometry:
  space: 1d
  regions: [rod]
  boundaries: [left, right]
  source: {primitive: interval, size: [1 m], sides: {left: xmin, right: xmax}}
materials:
  steel: {regions: rod, properties: {thermal_conductivity: 16 W/(m*K)}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: [left], temperature: 100 degC}
      - {type: temperature, boundaries: [right], temperature: 0 degC}
studies:
  main: {steps: [{type: stationary}]}
"""

LAYERED = """\
schema_version: 1
name: joined_bar
geometry:
  space: 1d
  regions: [rod, wire]
  boundaries: [left, right]
  interfaces:
    joint: {between: [rod, wire]}
materials:
  steel: {regions: [rod, wire], properties: {thermal_conductivity: 16 W/(m*K)}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: [left], temperature: 100 degC}
      - {type: temperature, boundaries: [right], temperature: 0 degC}
      - {type: surface_heat_source, boundaries: joint, heat_flux: 500 W/m^2}
studies:
  main: {steps: [{type: stationary}]}
"""

START = datetime(2026, 12, 8, 12, 0, tzinfo=UTC)
MESH = MeshedGeometry("handle", {"rod": 1}, {"left": 1, "right": 2}, cells=8, vertices=9)


class Mesher:
    def __init__(self, error: str | None = None) -> None:
        self.error = error
        self.calls: list[tuple[Mapping[str, Any] | None, Path]] = []

    def mesh(
        self, model: SimulationModel, source: Mapping[str, Any] | None, base_dir: Path
    ) -> MeshedGeometry:
        self.calls.append((source, base_dir))
        if self.error:
            raise SimulationError(self.error)
        return MESH


class Solver:
    def __init__(self, error: str | None = None, *, transient: bool = False) -> None:
        self.error = error
        self.transient = transient
        self.calls: list[tuple[MeshedGeometry, Path]] = []

    def solve(self, model: SimulationModel, mesh: MeshedGeometry, output_dir: Path) -> SolveResult:
        self.calls.append((mesh, output_dir))
        if self.error:
            raise SimulationError(self.error)
        fields = [FieldSummary("heat", "temperature", "K", 273.15, 373.15)]
        if self.transient:
            fields.append(FieldSummary("heat", "temperature", "K", 280.0, 300.0, 600.0))
        return SolveResult((output_dir / "heat.xdmf",), tuple(fields), {"processes": 1})


class Writer:
    def __init__(self) -> None:
        self.written: list[tuple[Path, Mapping[str, Any]]] = []

    def write(self, path: Path, manifest: Mapping[str, Any]) -> None:
        self.written.append((path, manifest))


class Clock:
    """Returns START, then START + 2.5 s, ..."""

    def __init__(self) -> None:
        self.ticks = 0

    def __call__(self) -> datetime:
        now = START + timedelta(seconds=2.5 * self.ticks)
        self.ticks += 1
        return now


@pytest.fixture
def model_file(tmp_path: Path) -> Path:
    path = tmp_path / "case.yaml"
    path.write_text(MODEL, encoding="utf-8")
    return path


def _run(
    path: Path,
    output_dir: Path | None = None,
    mesher: Mesher | None = None,
    solver: Solver | None = None,
    writer: Writer | None = None,
) -> RunReport:
    return run_model(
        path,
        output_dir,
        reader=YamlDocumentReader(),
        catalog=EntryPointPhysicsCatalog(),
        materials=YamlMaterialLibrary(()),
        mesher=mesher or Mesher(),
        solver=solver or Solver(),
        manifest_writer=writer or Writer(),
        core_version="9.9.9",
        clock=Clock(),
    )


def test_success_writes_the_manifest(model_file: Path, tmp_path: Path) -> None:
    mesher, solver, writer = Mesher(), Solver(), Writer()
    out = tmp_path / "out"
    report = _run(model_file, out, mesher, solver, writer)
    assert report.ok
    assert report.output_dir == out
    assert report.mesh is MESH
    assert mesher.calls == [
        (
            {"primitive": "interval", "size": ["1 m"], "sides": {"left": "xmin", "right": "xmax"}},
            model_file.parent,
        )
    ]
    assert solver.calls == [(MESH, out)]
    [(path, manifest)] = writer.written
    assert path == out / MANIFEST_NAME
    assert manifest is report.manifest
    assert manifest["omphys_version"] == "9.9.9"
    assert manifest["model"]["name"] == "bar"
    assert manifest["model"]["file"] == str(model_file)
    assert len(manifest["model"]["sha256"]) == 64
    assert manifest["started"] == START.isoformat()
    assert manifest["elapsed_s"] == 2.5
    assert manifest["mesh"] == {"cells": 8, "vertices": 9}
    assert manifest["physics"] == {
        "heat": {"type": "heat_transfer", "discretization": {"degree": 1}}
    }
    assert manifest["engine"] == {"processes": 1}
    assert manifest["fields"] == [
        {"physics": "heat", "name": "temperature", "unit": "K", "min": 273.15, "max": 373.15}
    ]
    assert manifest["files"] == [str(out / "heat.xdmf")]
    assert "boundary_quantities" not in manifest


def test_transient_fields_record_their_time(model_file: Path, tmp_path: Path) -> None:
    report = _run(model_file, tmp_path, solver=Solver(transient=True))
    steady, transient = report.manifest["fields"]
    assert "time" not in steady
    assert transient == {
        "physics": "heat",
        "name": "temperature",
        "unit": "K",
        "min": 280.0,
        "max": 300.0,
        "time": 600.0,
    }


def test_default_output_is_named_after_the_model(model_file: Path) -> None:
    report = _run(model_file)
    assert report.output_dir == model_file.parent / "results" / "bar"


def test_invalid_model_stops_before_meshing(model_file: Path) -> None:
    model_file.write_text(MODEL.replace("[left]", "[lft]"), encoding="utf-8")
    mesher, writer = Mesher(), Writer()
    report = _run(model_file, mesher=mesher, writer=writer)
    assert not report.ok
    assert report.output_dir is None
    assert any("unknown boundary lft" in str(p) for p in report.problems)
    assert mesher.calls == []
    assert writer.written == []


def test_meshing_error_stops_before_solving(model_file: Path, tmp_path: Path) -> None:
    solver, writer = Solver(), Writer()
    report = _run(model_file, tmp_path, Mesher("bad side"), solver, writer)
    assert not report.ok
    assert report.mesh is None
    assert [p.message for p in report.problems] == ["meshing: bad side"]
    assert solver.calls == []
    assert writer.written == []


def test_solving_error_is_reported_without_manifest(model_file: Path, tmp_path: Path) -> None:
    writer = Writer()
    report = _run(model_file, tmp_path, solver=Solver("diverged"), writer=writer)
    assert not report.ok
    assert report.mesh is MESH
    assert report.result is None
    assert [p.message for p in report.problems] == ["solving: diverged"]
    assert writer.written == []


def test_fingerprint_ignores_key_order_and_sees_values() -> None:
    a = model_fingerprint({"name": "x", "mesh": {"max_size": "1 mm", "min_size": "1 um"}})
    b = model_fingerprint({"mesh": {"min_size": "1 um", "max_size": "1 mm"}, "name": "x"})
    c = model_fingerprint({"name": "x", "mesh": {"max_size": "2 mm", "min_size": "1 um"}})
    assert a == b
    assert a != c


def test_fingerprint_ignores_comments(model_file: Path, tmp_path: Path) -> None:
    other = tmp_path / "commented.yaml"
    other.write_text("# a comment\n" + MODEL, encoding="utf-8")
    first = _run(model_file, tmp_path / "a").manifest["model"]["sha256"]
    second = _run(other, tmp_path / "b").manifest["model"]["sha256"]
    assert first == second


def test_manifest_records_the_element_degree(tmp_path: Path) -> None:
    path = tmp_path / "p2.yaml"
    text = MODEL.replace(
        "    type: heat_transfer\n", "    type: heat_transfer\n    discretization: {degree: 2}\n"
    )
    path.write_text(text, encoding="utf-8")
    report = _run(path, tmp_path / "out")
    assert report.ok, [str(p) for p in report.problems]
    assert report.manifest["physics"]["heat"]["discretization"] == {"degree": 2}


class ProbingSolver(Solver):
    """Reports a stationary point probe and a transient line probe."""

    def solve(self, model: SimulationModel, mesh: MeshedGeometry, output_dir: Path) -> SolveResult:
        result = super().solve(model, mesh, output_dir)
        csv = output_dir / "main_heat_probes.csv"
        where = ("main", 1, "heat", "temperature")
        probes = (
            ProbeSummary(*where, "middle", "point", "K", 323.0, 323.0, 1),
            ProbeSummary(*where, "along", "line", "K", 273.15, 373.15, 11, 60.0, csv),
        )
        return replace(result, probes=probes)


def test_manifest_summarises_the_probes(tmp_path: Path) -> None:
    path = tmp_path / "probes.yaml"
    probes = (
        "probes:\n"
        "  middle: {point: [50 cm]}\n"
        "  along: {line: {from: [0 m], to: [1 m], points: 11}}\n"
    )
    path.write_text(MODEL + probes, encoding="utf-8")
    report = _run(path, tmp_path / "out", solver=ProbingSolver())
    assert report.ok, [str(p) for p in report.problems]
    middle, along = report.manifest["probes"]
    assert middle == {
        "study": "main",
        "step": 1,
        "physics": "heat",
        "field": "temperature",
        "probe": "middle",
        "kind": "point",
        "unit": "K",
        "point": [0.5],
        "value": 323.0,
    }
    assert along == {
        "study": "main",
        "step": 1,
        "physics": "heat",
        "field": "temperature",
        "probe": "along",
        "kind": "line",
        "unit": "K",
        "from": [0.0],
        "to": [1.0],
        "points": 11,
        "min": 273.15,
        "max": 373.15,
        "time": 60.0,
        "file": str(tmp_path / "out" / "main_heat_probes.csv"),
    }


def test_manifest_without_probes_has_no_probe_section(model_file: Path, tmp_path: Path) -> None:
    assert "probes" not in _run(model_file, tmp_path).manifest


def test_models_with_interfaces_are_meshed_and_solved(tmp_path: Path) -> None:
    path = tmp_path / "layered.yaml"
    path.write_text(LAYERED, encoding="utf-8")
    mesher, solver = Mesher(), Solver()
    report = _run(path, tmp_path / "out", mesher, solver)
    assert report.ok, report.problems
    assert len(mesher.calls) == len(solver.calls) == 1


def test_conditions_that_break_the_field_are_refused_in_transient_steps() -> None:
    from omphys.application.use_cases.run_model import _contact_conditions
    from omphys.domain.geometry import Boundary, Geometry, Region, Space
    from omphys.domain.materials import ConstantModel, Material, MaterialId, Property, Reference
    from omphys.domain.model import MaterialAssignment
    from omphys.domain.physics import (
        BoundaryCondition,
        BoundaryConditionKind,
        BoundaryConditionType,
        FieldVariable,
        Parameters,
        ParameterSpec,
        PhysicsInterface,
        PhysicsSetup,
        Placement,
    )
    from omphys.domain.shared import Identifier, Quantity
    from omphys.domain.study import Stationary, Study, TimeSpan, Transient

    i = Identifier
    toy = PhysicsInterface(
        name=i("toy"),
        variables=(FieldVariable(i("temperature"), "K"),),
        boundary_condition_types=(
            BoundaryConditionType(
                i("contact"),
                BoundaryConditionKind.CONTACT,
                (ParameterSpec(i("resistance"), "m**2*K/W"),),
                placement=Placement.INTERFACE,
            ),
        ),
        material_properties=(ParameterSpec(i("thermal_conductivity"), "W/(m*K)"),),
    )
    geometry = Geometry(
        Space.LINE,
        (Region(i("rod")), Region(i("wire"))),
        (Boundary(i("joint"), sides=(i("rod"), i("wire"))),),
    )
    steel = Material(
        MaterialId("metals/steel"),
        "steel",
        (
            Property(
                i("thermal_conductivity"), ConstantModel(Quantity.parse("16 W/(m*K)")), i("b")
            ),
        ),
        (Reference(i("b"), "Author, Title, 2020."),),
    )
    contact = BoundaryCondition(
        i("contact"), (i("joint"),), Parameters.of({"resistance": Quantity.parse("1e-4 m**2*K/W")})
    )

    def model(*steps: Any) -> SimulationModel:
        return SimulationModel(
            i("case"),
            geometry,
            (MaterialAssignment(i("steel"), steel, geometry.region_names),),
            (PhysicsSetup(i("heat"), toy, (), (contact,)),),
            (Study(i("main"), steps),),
        )

    assert _contact_conditions(model(Stationary())) == ()
    span = TimeSpan(Quantity.parse("1 s"), Quantity.parse("0.5 s"))
    [problem] = _contact_conditions(model(Stationary(), Transient(span)))
    assert "boundary condition contact breaks the field on an interface" in problem.message
    assert "stationary steps only" in problem.message
    assert problem.location == ("physics", "heat", "boundary_conditions", 0)


class WarningSolver(Solver):
    """Reports a table left (extrapolated) and a validity range left."""

    def solve(self, model: SimulationModel, mesh: MeshedGeometry, output_dir: Path) -> SolveResult:
        result = super().solve(model, mesh, output_dir)
        where = ("main", 1, "heat", "steel", "thermal_conductivity", ("rod",), "temperature", "K")
        warnings = (
            RangeWarning(*where, "extrapolated", (300.0, 350.0), 273.15, 373.15),
            RangeWarning(*where, "outside_valid_for", (280.0, 600.0), 273.15, 373.15),
        )
        return replace(result, warnings=warnings)


def test_manifest_records_the_tables_left(model_file: Path, tmp_path: Path) -> None:
    report = _run(model_file, tmp_path / "out", solver=WarningSolver())
    assert report.ok, [str(p) for p in report.problems]
    table, valid = report.manifest["warnings"]
    common = {
        "study": "main",
        "step": 1,
        "physics": "heat",
        "material": "steel",
        "property": "thermal_conductivity",
        "regions": ["rod"],
        "field": "temperature",
        "unit": "K",
        "range_of_field": [273.15, 373.15],
    }
    assert table == {**common, "kind": "extrapolated", "range_of_table": [300.0, 350.0]}
    assert valid == {**common, "kind": "outside_valid_for", "valid_for": [280.0, 600.0]}


def test_manifest_without_warnings_has_no_warning_section(
    model_file: Path, tmp_path: Path
) -> None:
    assert "warnings" not in _run(model_file, tmp_path).manifest
