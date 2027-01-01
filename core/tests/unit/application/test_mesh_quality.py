"""Mesh quality (RF-04): the use case, the texts and the run manifest, with fakes."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from omphys.application.ports.simulation import (
    FieldSummary,
    MeshedGeometry,
    SimulationError,
    SolveResult,
)
from omphys.application.use_cases.mesh_quality import (
    inspect_mesh,
    quality_lines,
    quality_summary,
    quality_warning,
)
from omphys.application.use_cases.run_model import run_model
from omphys.domain.model import SimulationModel
from omphys.infrastructure.io.yaml_reader import YamlDocumentReader
from omphys.infrastructure.material_db.yaml_library import YamlMaterialLibrary
from omphys.infrastructure.plugins.physics_catalog import EntryPointPhysicsCatalog

MODEL = """\
schema_version: 1
name: plate
geometry:
  space: 2d
  regions: [plate]
  boundaries: [left, right]
  source: {primitive: rectangle, size: [1 m, 1 m], sides: {left: xmin, right: xmax}}
materials:
  steel: {regions: plate, properties: {thermal_conductivity: 16 W/(m*K)}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: [left], temperature: 100 degC}
      - {type: temperature, boundaries: [right], temperature: 0 degC}
studies:
  main: {steps: [{type: stationary}]}
"""


def _stats(low: float) -> dict[str, float]:
    return {"min": low, "mean": 0.8, "p1": 0.3, "p5": 0.5, "p50": 0.85}


POOR: dict[str, Any] = {
    "threshold": 0.1,
    "elements": 200,
    "sicn": _stats(0.004),
    "gamma": _stats(0.003),
    "below_threshold": 2,
    "inverted": 1,
    "regions": {
        "plate": {
            "elements": 200,
            "sicn": _stats(0.004),
            "gamma": _stats(0.003),
            "below_threshold": 2,
            "inverted": 1,
        }
    },
    "worst": [
        {
            "element": 17,
            "region": "plate",
            "sicn": 0.004,
            "gamma": 0.003,
            "centroid": [0.5, 0.25, 0.0],
        }
    ],
}
GOOD = {**POOR, "below_threshold": 0, "inverted": 0, "sicn": _stats(0.6)}


def test_summary_and_warning_of_a_poor_mesh() -> None:
    assert quality_summary(POOR) == (
        "mesh quality: SICN min 0.004, mean 0.8; gamma min 0.003, mean 0.8; "
        "2 of 200 cell(s) with SICN below 0.1"
    )
    assert quality_warning(POOR) == (
        "poor mesh: 2 of 200 cell(s) with SICN below 0.1 (1 inverted); worst 0.004 in "
        "region plate at (0.5, 0.25, 0) m; refine or repair the geometry there"
    )
    lines = quality_lines(POOR)
    assert lines[0] == quality_summary(POOR)
    assert any(line.startswith("region plate: 200 cell(s)") for line in lines)
    assert "worst: cell 17 in plate, SICN 0.004, gamma 0.003, at (0.5, 0.25, 0) m" in lines
    assert lines[-1].startswith("warning: poor mesh")


def test_the_warning_suggests_the_optimiser_where_it_would_run() -> None:
    advice = "set mesh.optimize: true, or refine or repair the geometry there"
    assert advice in str(quality_warning({**POOR, "optimized": False}))
    for quality in (POOR, {**POOR, "optimized": True}):  # 2D and mesh files; already on
        assert "optimize" not in str(quality_warning(quality))


def test_a_good_mesh_has_no_warning() -> None:
    assert quality_warning(GOOD) is None
    assert not any(line.startswith("warning") for line in quality_lines(GOOD))


def test_no_measure_gives_no_line() -> None:
    assert quality_summary({}) is None
    assert quality_lines({}) == []
    assert quality_warning({}) is None
    error = {"error": "mesh quality not measured: boom"}
    assert quality_lines(error) == ["mesh quality not measured: boom"]


class Inspector:
    def __init__(self, error: str | None = None) -> None:
        self.error = error

    def quality(
        self, model: SimulationModel, source: Mapping[str, Any] | None, base_dir: Path
    ) -> Mapping[str, Any]:
        if self.error:
            raise SimulationError(self.error)
        return POOR


def _inspect(path: Path, inspector: Inspector) -> Any:
    return inspect_mesh(
        path,
        reader=YamlDocumentReader(),
        catalog=EntryPointPhysicsCatalog(),
        materials=YamlMaterialLibrary(()),
        inspector=inspector,
    )


def test_inspect_mesh_validates_then_measures(tmp_path: Path) -> None:
    path = tmp_path / "plate.yaml"
    path.write_text(MODEL, encoding="utf-8")
    report = _inspect(path, Inspector())
    assert report.ok and report.quality == POOR
    failed = _inspect(path, Inspector("cannot build"))
    assert not failed.ok
    assert [str(p) for p in failed.problems] == ["meshing: cannot build"]
    path.write_text(MODEL.replace("type: heat_transfer", "type: nothing"), encoding="utf-8")
    assert not _inspect(path, Inspector()).ok


MESH = MeshedGeometry("handle", {"plate": 1}, {"left": 1, "right": 2}, cells=200, vertices=121)


class Mesher:
    def __init__(self, quality: Mapping[str, Any]) -> None:
        self.quality = quality

    def mesh(
        self, model: SimulationModel, source: Mapping[str, Any] | None, base_dir: Path
    ) -> MeshedGeometry:
        return replace(MESH, quality=self.quality)


class Solver:
    def solve(self, model: SimulationModel, mesh: MeshedGeometry, output_dir: Path) -> SolveResult:
        fields = (FieldSummary("heat", "temperature", "K", 273.15, 373.15),)
        return SolveResult((), fields, {"processes": 1})


class Writer:
    def write(self, path: Path, manifest: Mapping[str, Any]) -> None:
        pass

    def set_aside(self, path: Path) -> bool:
        return True


class Events:
    def __init__(self) -> None:
        self.events: list[tuple[str, Mapping[str, Any]]] = []

    def emit(self, kind: str, data: Mapping[str, Any]) -> None:
        self.events.append((kind, data))


def _run(tmp_path: Path, quality: Mapping[str, Any]) -> tuple[dict[str, Any], Events]:
    path = tmp_path / "plate.yaml"
    path.write_text(MODEL, encoding="utf-8")
    events = Events()
    report = run_model(
        path,
        tmp_path / "out",
        reader=YamlDocumentReader(),
        catalog=EntryPointPhysicsCatalog(),
        materials=YamlMaterialLibrary(()),
        mesher=Mesher(quality),
        solver=Solver(),
        manifest_writer=Writer(),
        core_version="9.9.9",
        clock=lambda: datetime(2026, 12, 13, tzinfo=UTC),
        progress=events,
    )
    assert report.ok
    return report.manifest, events


def test_run_records_the_quality_and_warns_of_a_poor_mesh(tmp_path: Path) -> None:
    manifest, events = _run(tmp_path, POOR)
    assert manifest["mesh"] == {"cells": 200, "vertices": 121, "quality": POOR}
    warnings = [data["message"] for kind, data in events.events if kind == "warning"]
    assert warnings == [quality_warning(POOR)]


def test_run_of_a_good_mesh_records_it_without_warning(tmp_path: Path) -> None:
    manifest, events = _run(tmp_path, GOOD)
    assert manifest["mesh"]["quality"]["below_threshold"] == 0
    assert not [kind for kind, _ in events.events if kind == "warning"]


def test_run_without_quality_keeps_the_old_mesh_entry(tmp_path: Path) -> None:
    manifest, _ = _run(tmp_path, {})
    assert manifest["mesh"] == {"cells": 200, "vertices": 121}
