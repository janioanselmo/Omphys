"""``omphys verify`` and ``api.verify`` with a fake mesher and manufactured solver."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from omphys.application.ports.simulation import ManufacturedErrors, MeshedGeometry
from omphys.domain.model import SimulationModel
from omphys.domain.verification import ManufacturedSolution
from omphys.interfaces import api
from omphys.interfaces.cli.main import app

runner = CliRunner()

MODEL = """\
schema_version: 1
name: slab
geometry:
  space: 1d
  regions: [bar]
  boundaries: [left, right]
  source: {primitive: interval, size: [1 m], sides: {left: xmin, right: xmax}}
mesh: {max_size: 0.1 m}
materials:
  steel: {regions: bar, properties: {thermal_conductivity: 16 W/(m*K)}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: [left, right], temperature: 300 K}
studies:
  main: {steps: [{type: stationary}]}
verification:
  solution: "300[K] + 10[K]*sin(pi*x/1[m])"
"""


class FakeMesher:
    def mesh(
        self, model: SimulationModel, source: Mapping[str, Any] | None, base_dir: Path
    ) -> MeshedGeometry:
        return MeshedGeometry("handle", {"bar": 1}, {"left": 1, "right": 2}, cells=8, vertices=9)


class FakeSolver:
    order = 2.0

    def errors(
        self, model: SimulationModel, mesh: MeshedGeometry, verification: ManufacturedSolution
    ) -> ManufacturedErrors:
        assert model.mesh.max_size is not None
        n = round(1 / model.mesh.max_size.meters)
        return ManufacturedErrors(n, 1, 1, 1.0 / n**self.order, 1.0 / n)


@pytest.fixture
def model_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(api, "GmshMesher", FakeMesher)
    monkeypatch.setattr(api, "FenicsxManufacturedSolver", FakeSolver)
    path = tmp_path / "slab.yaml"
    path.write_text(MODEL, encoding="utf-8")
    return path


def test_verify_prints_the_errors_and_rates(model_file: Path) -> None:
    result = runner.invoke(app, ["verify", str(model_file)])
    assert result.exit_code == 0, result.output
    lines = result.output.splitlines()
    assert lines[0].startswith("ok ")
    assert "heat.temperature, P1, 3 meshes" in lines[0]
    assert len(lines) == 1 + 1 + 3 + 2
    assert "L2 rate 2.00" in lines[-2] and "(expected 2)" in lines[-2]
    assert "H1 rate 1.00" in lines[-1] and "(expected 1)" in lines[-1]


def test_verify_exits_with_1_when_a_rate_falls_short(
    model_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(FakeSolver, "order", 1.0)
    result = runner.invoke(app, ["verify", str(model_file)])
    assert result.exit_code == 1
    assert result.output.startswith("ERR ")


def test_verify_reports_problems(model_file: Path) -> None:
    model_file.write_text(MODEL.replace("verification:\n", "verifications:\n"), encoding="utf-8")
    result = runner.invoke(app, ["verify", str(model_file)])
    assert result.exit_code == 1
    assert "problem(s)" in result.output


def test_validate_checks_the_verification_block(model_file: Path) -> None:
    model_file.write_text(MODEL.replace("10[K]*sin", "10[K/m]*sin"), encoding="utf-8")
    report = api.validate(model_file)
    [problem] = report.problems
    assert problem.field == "verification.solution"
