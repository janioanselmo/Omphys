"""The sweep_model use case with a fake mesher and solver (ADR 0031)."""

from __future__ import annotations

import csv
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from omphys.application.ports.eigen import ModalMass
from omphys.application.ports.simulation import (
    FieldSummary,
    MeshedGeometry,
    ModeSummary,
    ProbeSummary,
    SimulationError,
    SolveResult,
)
from omphys.application.ports.sweep import PointOutcome, PointTask
from omphys.application.use_cases.run_model import run_model
from omphys.application.use_cases.sweep_model import (
    SUMMARY_CSV,
    SUMMARY_JSON,
    SerialPointRunner,
    SweepReport,
    _same_point,
    scalar_results,
    sweep_model,
)
from omphys.domain.model import SimulationModel
from omphys.domain.shared import Quantity
from omphys.domain.sweep import SweepPoint
from omphys.infrastructure.io.manifest import (
    CsvTableWriter,
    JsonManifestReader,
    JsonManifestWriter,
)
from omphys.infrastructure.io.yaml_reader import YamlDocumentReader
from omphys.infrastructure.material_db.yaml_library import YamlMaterialLibrary
from omphys.infrastructure.plugins.physics_catalog import EntryPointPhysicsCatalog

MODEL = """\
schema_version: 1
name: bar
parameters:
  k: 16 W/(m*K)
  L: 1 m
sweep:
  parameters:
    k: [10 W/(m*K), 20 W/(m*K)]
    L: [1 m, 2 m]
  results: [{results}]
geometry:
  space: 1d
  regions: [rod]
  boundaries: [left, right]
  source: {{primitive: interval, size: [$L], sides: {{left: xmin, right: xmax}}}}
mesh: {{max_size: $(L/10)}}
materials:
  steel: {{regions: rod, properties: {{thermal_conductivity: $k}}}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: [left], temperature: 100 degC}}
      - {{type: temperature, boundaries: [right], temperature: 0 degC}}
studies:
  main: {{steps: [{{type: stationary}}]}}
probes:
  end: {{point: [$L]}}
"""


class LengthSolver:
    """Meshes and 'solves' by reporting the bar's length (from the source) on the probe."""

    def __init__(self, fail_above: float | None = None) -> None:
        self.fail_above = fail_above
        self.length = 0.0
        self.solves = 0

    def mesh(
        self, model: SimulationModel, source: Mapping[str, Any] | None, base_dir: Path
    ) -> MeshedGeometry:
        assert source is not None
        self.length = Quantity.parse(source["size"][0]).si_value
        if self.fail_above is not None and self.length > self.fail_above:
            raise SimulationError("too long")
        return MeshedGeometry("handle", {"rod": 1}, {"left": 1, "right": 2}, 10, 11)

    def solve(self, model: SimulationModel, mesh: MeshedGeometry, output_dir: Path) -> SolveResult:
        self.solves += 1
        probe = ProbeSummary(
            "main", 1, "heat", "temperature", "end", "point", "K", self.length, self.length, 1
        )
        field = FieldSummary("heat", "temperature", "K", 273.15, 373.15)
        return SolveResult((), (field,), {}, probes=(probe,))


def _sweep(
    path: Path, out: Path, engine: LengthSolver, *, restart: bool = False
) -> tuple[SweepReport, list[PointOutcome]]:
    reader = YamlDocumentReader()
    catalog = EntryPointPhysicsCatalog()
    materials = YamlMaterialLibrary({})
    seen: list[PointOutcome] = []

    def solve(task: PointTask) -> PointOutcome:
        report = run_model(
            path,
            task.folder,
            reader=reader,
            catalog=catalog,
            materials=materials,
            mesher=engine,
            solver=engine,
            manifest_writer=JsonManifestWriter(),
            core_version="0.0.0",
            overrides=task.point.overrides,
        )
        if report.ok:
            return PointOutcome(task, report.manifest)
        return PointOutcome(task, None, tuple(str(p) for p in report.problems))

    report = sweep_model(
        path,
        out,
        reader=reader,
        catalog=catalog,
        materials=materials,
        runner=SerialPointRunner(solve),
        manifests=JsonManifestReader(),
        manifest_writer=JsonManifestWriter(),
        table_writer=CsvTableWriter(),
        core_version="0.0.0",
        restart=restart,
        on_point=seen.append,
    )
    return report, seen


@pytest.fixture
def model(tmp_path: Path) -> Path:
    path = tmp_path / "bar.yaml"
    path.write_text(MODEL.format(results='"probe.*", "boundary.*"'), encoding="utf-8")
    return path


def test_every_point_is_solved_and_tabulated(model: Path, tmp_path: Path) -> None:
    engine = LengthSolver()
    out = tmp_path / "out"
    report, seen = _sweep(model, out, engine)
    assert report.ok, report.problems
    assert engine.solves == 4
    assert [o.task.folder.name for o in seen] == [f"point_00{i}" for i in range(4)]
    manifest = json.loads((out / "point_003" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["parameters"]["k"] == {"value": 20.0, "unit": "W/(m*K)"}
    assert manifest["parameters"]["L"] == {"value": 2.0, "unit": "m"}
    assert manifest["model"]["source_sha256"] == report.summary["model"]["source_sha256"]
    summary = json.loads((out / SUMMARY_JSON).read_text(encoding="utf-8"))
    assert summary["sweep"] == {
        "combine": "product",
        "size": 4,
        "parameters": {
            "k": {"unit": "W/(m*K)", "values": [10.0, 20.0]},
            "L": {"unit": "m", "values": [1.0, 2.0]},
        },
        "results": ["probe.*", "boundary.*"],
    }
    assert summary["counts"] == {"done": 4, "skipped": 0, "failed": 0}
    assert summary["columns"] == {"probe.end.heat.temperature": "K"}
    assert summary["unmatched_results"] == ["boundary.*"]
    assert report.unmatched == ("boundary.*",)
    point = summary["points"][1]
    assert point["parameters"]["L"]["value"] == 2.0
    assert point["results"] == {"probe.end.heat.temperature": {"value": 2.0, "unit": "K"}}
    with (out / SUMMARY_CSV).open(encoding="utf-8") as stream:
        rows = list(csv.reader(stream))
    assert rows[0] == [
        "point",
        "folder",
        "status",
        "k [W/(m*K)]",
        "L [m]",
        "probe.end.heat.temperature [K]",
    ]
    assert rows[2] == ["1", "point_001", "done", "10.0", "2.0", "2.0"]


def test_finished_points_are_skipped(model: Path, tmp_path: Path) -> None:
    out = tmp_path / "out"
    _sweep(model, out, LengthSolver())
    engine = LengthSolver()
    report, _ = _sweep(model, out, engine)
    assert report.ok
    assert engine.solves == 0
    assert [p.status for p in report.points] == ["skipped"] * 4
    assert report.summary["points"][3]["results"]["probe.end.heat.temperature"]["value"] == 2.0
    report, _ = _sweep(model, out, engine, restart=True)
    assert engine.solves == 4
    assert [p.status for p in report.points] == ["done"] * 4


def test_a_changed_data_file_of_a_coupling_solves_the_point_again() -> None:
    manifest = {
        "model": {"source_sha256": "model"},
        "parameters": {},
        "coupling_data": {"kinetics": {"file": "data.yml", "sha256": "old"}},
    }
    point = SweepPoint(0, ())
    assert _same_point(manifest, "model", {"kinetics": "old"}, point)
    assert not _same_point(manifest, "model", {"kinetics": "new"}, point)
    assert not _same_point(manifest, "model", {}, point)


def test_new_values_solve_only_the_new_points(model: Path, tmp_path: Path) -> None:
    out = tmp_path / "out"
    _sweep(model, out, LengthSolver())
    model.write_text(
        model.read_text(encoding="utf-8").replace(
            "k: [10 W/(m*K), 20 W/(m*K)]", "k: [10 W/(m*K), 20 W/(m*K), 30 W/(m*K)]"
        ),
        encoding="utf-8",
    )
    engine = LengthSolver()
    report, _ = _sweep(model, out, engine)
    assert engine.solves == 2
    assert [p.status for p in report.points] == ["skipped"] * 4 + ["done"] * 2


def test_a_changed_model_solves_every_point_again(model: Path, tmp_path: Path) -> None:
    out = tmp_path / "out"
    _sweep(model, out, LengthSolver())
    model.write_text(
        model.read_text(encoding="utf-8").replace("100 degC", "90 degC"), encoding="utf-8"
    )
    engine = LengthSolver()
    _sweep(model, out, engine)
    assert engine.solves == 4


def test_failed_points_are_listed(model: Path, tmp_path: Path) -> None:
    out = tmp_path / "out"
    report, _ = _sweep(model, out, LengthSolver(fail_above=1.5))
    assert not report.ok
    assert [p.status for p in report.points] == ["done", "failed", "done", "failed"]
    assert "meshing: too long" in report.points[1].problems[0]
    summary = report.summary
    assert summary["counts"] == {"done": 2, "skipped": 0, "failed": 2}
    assert summary["points"][1]["problems"]
    with (out / SUMMARY_CSV).open(encoding="utf-8") as stream:
        rows = list(csv.reader(stream))
    assert rows[2][-1] == ""
    # A failed point is solved again next time; finished ones are not.
    engine = LengthSolver()
    _sweep(model, out, engine)
    assert engine.solves == 2


def test_every_result_without_patterns(tmp_path: Path) -> None:
    path = tmp_path / "bar.yaml"
    path.write_text(MODEL.format(results="").replace("  results: []\n", ""), encoding="utf-8")
    report, _ = _sweep(path, tmp_path / "out", LengthSolver())
    assert list(report.summary["columns"]) == [
        "probe.end.heat.temperature",
        "field.heat.temperature.min",
        "field.heat.temperature.max",
        "mesh.cells",
        "mesh.vertices",
    ]


class MasslessSolver(LengthSolver):
    """One natural mode, with no effective masses on the longer bars."""

    def solve(self, model: SimulationModel, mesh: MeshedGeometry, output_dir: Path) -> SolveResult:
        where = ("main", 1, "bar", "displacement", "eigenfrequency")
        mass = ModalMass(("x",), (3.0,), (9.0,), (9.5,), 10.0, "kg")
        if self.length > 1.5:
            mode = ModeSummary(*where, 1, 4.0, 1e-12, modal_mass_note="turned")
        else:
            mode = ModeSummary(*where, 1, 4.0, 1e-12, modal_mass=mass)
        return SolveResult((), (), {}, modes=(mode,))


def test_masses_not_available_are_empty_and_noted(tmp_path: Path) -> None:
    path = tmp_path / "bar.yaml"
    path.write_text(MODEL.format(results='"mode.*.effective_mass_*"'), encoding="utf-8")
    report, _ = _sweep(path, tmp_path / "out", MasslessSolver())
    assert report.ok, report.problems
    assert report.summary["columns"] == {"mode.bar.1.effective_mass_x": "kg"}
    assert report.summary["notes"] == [
        "effective masses of bar not available at point(s) 1, 3: turned"
    ]
    with (tmp_path / "out" / SUMMARY_CSV).open(encoding="utf-8") as stream:
        rows = list(csv.reader(stream))
    assert [row[-1] for row in rows[1:]] == ["9.0", "", "9.0", ""]
    # nobody asked for the masses: nothing to say
    path.write_text(MODEL.format(results='"mode.*.frequency"'), encoding="utf-8")
    report, _ = _sweep(path, tmp_path / "other", MasslessSolver())
    assert "notes" not in report.summary


def test_results_of_several_steps_say_which_step() -> None:
    def mode(step: int, **values: Any) -> dict[str, Any]:
        return {"study": "s", "step": step, "physics": "bar", "mode": 1, **values}

    def ranges(step: int, name: str, low: float) -> dict[str, Any]:
        place = {"study": "s", "step": step, "physics": "bar"}
        return {**place, "name": name, "unit": "m", "min": low, "max": 9.0}

    free = mode(2, frequency=40.0, effective_mass_x=3.0, mass_unit="kg")
    # one step gives modes: the name as before, whatever the other steps are
    assert scalar_results({"fields": [ranges(1, "u", 0.0)], "modes": [free]}) == {
        "field.bar.u.min": (0.0, "m"),
        "field.bar.u.max": (9.0, "m"),
        "mode.bar.1.frequency": (40.0, "Hz"),
        "mode.bar.1.effective_mass_x": (3.0, "kg"),
    }
    loaded = mode(3, frequency=30.0, effective_mass_x=2.0, mass_unit="kg")
    fields = [ranges(1, "u", 0.0), ranges(4, "u", 1.0), ranges(4, "v", 2.0)]
    modes = [free, loaded, mode(4, load_factor=5.0)]
    assert scalar_results({"fields": fields, "modes": modes}) == {
        "field.bar.u.min@s.1": (0.0, "m"),
        "field.bar.u.max@s.1": (9.0, "m"),
        "field.bar.u.min@s.4": (1.0, "m"),
        "field.bar.u.max@s.4": (9.0, "m"),
        "field.bar.v.min": (2.0, "m"),
        "field.bar.v.max": (9.0, "m"),
        "mode.bar.1.frequency@s.2": (40.0, "Hz"),
        "mode.bar.1.effective_mass_x@s.2": (3.0, "kg"),
        "mode.bar.1.frequency@s.3": (30.0, "Hz"),
        "mode.bar.1.effective_mass_x@s.3": (2.0, "kg"),
        "mode.bar.1.load_factor@s.4": (5.0, ""),
    }


class TwoStepSolver(LengthSolver):
    """A natural mode, without masses, and a load factor that only the shorter bars have."""

    def solve(self, model: SimulationModel, mesh: MeshedGeometry, output_dir: Path) -> SolveResult:
        place = ("bar", "displacement")
        natural = ModeSummary(
            "main", 1, *place, "eigenfrequency", 1, 4.0, 1e-12, modal_mass_note="turned"
        )
        buckling = ModeSummary("main", 2, *place, "buckling", 1, 5.0, 1e-12)
        return SolveResult((), (), {}, modes=(natural, buckling)[: 1 if self.length > 1.5 else 2])


def test_a_pattern_without_the_step_names_the_results_it_leaves_out(tmp_path: Path) -> None:
    path = tmp_path / "bar.yaml"
    path.write_text(
        MODEL.format(results='"mode.*.load_factor", "mode.*.effective_mass_x"'), encoding="utf-8"
    )
    report, _ = _sweep(path, tmp_path / "out", TwoStepSolver())
    assert report.unmatched == ("mode.*.load_factor", "mode.*.effective_mass_x")
    assert report.summary["notes"] == [
        "results pattern 'mode.*.load_factor' leaves out results that several steps give: name "
        "the step, or end it with '@*' for all of them (mode.bar.1.load_factor@main.2)",
        "effective masses of bar@main.1 not available at point(s) 0, 1, 2, 3: turned",
    ]


def test_the_names_are_the_same_at_every_point(tmp_path: Path) -> None:
    path = tmp_path / "bar.yaml"
    path.write_text(MODEL.format(results='"mode.*"'), encoding="utf-8")
    report, _ = _sweep(path, tmp_path / "out", TwoStepSolver())
    # the longer bars have modes in one step only, and still name it
    assert list(report.summary["columns"]) == [
        "mode.bar.1.frequency@main.1",
        "mode.bar.1.load_factor@main.2",
    ]
    counts = [len(p["results"]) for p in report.summary["points"]]
    assert counts == [2, 1, 2, 1]


def test_a_model_without_sweep_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "bar.yaml"
    text = MODEL.split("sweep:")[0] + "geometry:" + MODEL.split("geometry:")[1]
    path.write_text(text.format(), encoding="utf-8")
    report, _ = _sweep(path, tmp_path / "out", LengthSolver())
    assert not report.ok
    assert "no sweep block" in report.problems[0].message


def test_points_are_validated_before_any_is_solved(tmp_path: Path) -> None:
    path = tmp_path / "bar.yaml"
    text = MODEL.format(results="").replace("L: [1 m, 2 m]", "L: [1 m, -2 m]")
    text = text.replace("max_size: $(L/10)", "max_size: $(L/10), min_size: 1 cm")
    path.write_text(text, encoding="utf-8")
    engine = LengthSolver()
    report, _ = _sweep(path, tmp_path / "out", engine)
    assert engine.solves == 0
    assert report.problems
    assert report.problems[0].message.startswith("point 1 (k = 10 W/(m*K), L = -2 m): ")


def test_scalar_results_names() -> None:
    manifest = {
        "probes": [
            {
                "study": "s",
                "step": 1,
                "physics": "solid",
                "field": "displacement",
                "probe": "tip",
                "kind": "point",
                "unit": "m",
                "components": ["x", "y"],
                "value": [0.1, -0.2],
            },
            {
                "study": "s",
                "step": 2,
                "physics": "heat",
                "field": "temperature",
                "probe": "across",
                "kind": "line",
                "unit": "K",
                "min": 300.0,
                "max": 400.0,
            },
        ],
        "boundary_quantities": [
            {
                "study": "s",
                "step": 2,
                "physics": "heat",
                "name": "heat_flow",
                "boundary": "top",
                "unit": "W",
                "value": 5.0,
            }
        ],
        "modes": [
            {
                "physics": "solid",
                "mode": 1,
                "frequency": 40.8,
                "effective_mass_x": 0.0,
                "effective_mass_y": 9.5,
                "mass_unit": "kg/m",
            },
            {"physics": "solid", "mode": 2, "frequency": 50.0, "modal_mass_note": "turned"},
            {"physics": "heat", "mode": 1, "decay_rate": 0.5},
        ],
        "mesh": {"cells": 8, "vertices": 9},
    }
    assert scalar_results(manifest) == {
        "probe.tip.solid.displacement.x@s.1": (0.1, "m"),
        "probe.tip.solid.displacement.y@s.1": (-0.2, "m"),
        "probe.across.heat.temperature.min@s.2": (300.0, "K"),
        "probe.across.heat.temperature.max@s.2": (400.0, "K"),
        "boundary.heat.heat_flow.top@s.2": (5.0, "W"),
        "mode.solid.1.frequency": (40.8, "Hz"),
        "mode.solid.1.effective_mass_x": (0.0, "kg/m"),
        "mode.solid.1.effective_mass_y": (9.5, "kg/m"),
        "mode.solid.2.frequency": (50.0, "Hz"),
        "mode.heat.1.decay_rate": (0.5, "1/s"),
        "mesh.cells": (8.0, ""),
        "mesh.vertices": (9.0, ""),
    }
