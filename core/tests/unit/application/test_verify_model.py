"""The verify_model use case (``omphys verify``, ADR 0026 item 5) with fake mesher and solver."""

from __future__ import annotations

import math
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from omphys.application.ports.simulation import (
    ManufacturedErrors,
    MeshedGeometry,
    SimulationError,
)
from omphys.application.use_cases.verify_model import VerificationReport, verify_model
from omphys.domain.expressions import Expression
from omphys.domain.geometry import MeshSpec
from omphys.domain.model import SimulationModel
from omphys.domain.shared import Identifier, InvariantViolationError
from omphys.domain.verification import (
    ConvergenceLevel,
    ManufacturedSolution,
    expected_rates,
    observed_rate,
)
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
  source: {{primitive: interval, size: [1 m], sides: {{left: xmin, right: xmax}}}}
mesh: {{max_size: 0.1 m}}
materials:
  steel: {{regions: rod, properties: {{thermal_conductivity: 16 W/(m*K)}}}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: [left, right], temperature: 300 K}}
studies:
  main: {{steps: [{{type: stationary}}]}}
{verification}"""

GOOD = """\
verification:
  solution: "300[K] + 10[K]*sin(pi*x/1[m])"
  levels: 4
"""

MESH = MeshedGeometry("handle", {"rod": 1}, {"left": 1, "right": 2}, cells=8, vertices=9)


class Mesher:
    def __init__(self) -> None:
        self.sizes: list[float] = []

    def mesh(
        self, model: SimulationModel, source: Mapping[str, Any] | None, base_dir: Path
    ) -> MeshedGeometry:
        assert model.mesh.max_size is not None
        self.sizes.append(model.mesh.max_size.meters)
        return MESH


class Solver:
    """Errors falling as h^l2 and h^h1, with h = 1/unknowns (1D)."""

    def __init__(self, l2: float = 2.0, h1: float = 1.0, fail_at: int | None = None) -> None:
        self.l2, self.h1, self.fail_at = l2, h1, fail_at
        self.calls = 0

    def errors(
        self, model: SimulationModel, mesh: MeshedGeometry, verification: ManufacturedSolution
    ) -> ManufacturedErrors:
        assert str(verification.field) == "temperature"
        self.calls += 1
        if self.calls == self.fail_at:
            raise SimulationError("did not converge")
        assert model.mesh.max_size is not None
        n = round(1 / model.mesh.max_size.meters)
        return ManufacturedErrors(n + 1, 1, 1, 3.0 / n**self.l2, 5.0 / n**self.h1)


def _verify(tmp_path: Path, block: str = GOOD, **kwargs: Any) -> VerificationReport:
    path = tmp_path / "bar.yaml"
    path.write_text(MODEL.format(verification=block), encoding="utf-8")
    return verify_model(
        path,
        reader=YamlDocumentReader(),
        catalog=EntryPointPhysicsCatalog(),
        materials=YamlMaterialLibrary(()),
        mesher=kwargs.get("mesher") or Mesher(),
        solver=kwargs.get("solver") or Solver(),
    )


def test_rates_reach_the_expected_ones(tmp_path: Path) -> None:
    mesher = Mesher()
    report = _verify(tmp_path, mesher=mesher)
    assert report.ok, report.problems
    assert mesher.sizes == pytest.approx([0.1, 0.05, 0.025, 0.0125])
    assert [level.unknowns for level in report.levels] == [11, 21, 41, 81]
    assert report.expected == (2, 1)
    assert report.l2_rate == pytest.approx(2.0, abs=0.1)
    assert report.h1_rate == pytest.approx(1.0, abs=0.1)
    verification = report.validation.verification
    assert verification is not None
    assert str(verification.physics) == "heat"
    assert verification.levels == 4


def test_every_mesh_size_is_halved_and_the_refined_zones_stay(tmp_path: Path) -> None:
    class Recording(Mesher):
        def __init__(self) -> None:
            super().__init__()
            self.meshes: list[MeshSpec] = []

        def mesh(
            self, model: SimulationModel, source: Mapping[str, Any] | None, base_dir: Path
        ) -> MeshedGeometry:
            self.meshes.append(model.mesh)
            return super().mesh(model, source, base_dir)

    path = tmp_path / "bar.yaml"
    zone = "{boundaries: left, size: 0.02 m, distance: 0.1 m}"
    mesh = f"mesh: {{max_size: 0.1 m, min_size: 0.02 m, refinements: {{end: {zone}}}}}"
    text = MODEL.format(verification=GOOD).replace("mesh: {max_size: 0.1 m}", mesh)
    path.write_text(text, encoding="utf-8")
    mesher = Recording()
    report = verify_model(
        path,
        reader=YamlDocumentReader(),
        catalog=EntryPointPhysicsCatalog(),
        materials=YamlMaterialLibrary(()),
        mesher=mesher,
        solver=Solver(),
    )
    assert report.ok, report.problems
    assert mesher.sizes == pytest.approx([0.1, 0.05, 0.025, 0.0125])
    zones = [m.refinements[0] for m in mesher.meshes]
    assert [z.size.meters for z in zones] == pytest.approx([0.02, 0.01, 0.005, 0.0025])
    smallest = [m.min_size.meters for m in mesher.meshes if m.min_size is not None]
    assert smallest == pytest.approx([0.02, 0.01, 0.005, 0.0025])
    assert [z.distance.si_value for z in zones if z.distance] == pytest.approx([0.1] * 4)
    assert [z.transition.si_value for z in zones if z.transition] == pytest.approx([0.16] * 4)


def test_a_low_rate_fails(tmp_path: Path) -> None:
    report = _verify(tmp_path, solver=Solver(l2=1.0))
    assert report.solved
    assert not report.ok
    assert report.l2_rate == pytest.approx(1.0, abs=0.1)


def test_a_failed_solve_is_reported_with_its_level(tmp_path: Path) -> None:
    report = _verify(tmp_path, solver=Solver(fail_at=2))
    assert not report.ok
    [problem] = report.problems
    assert problem.message == "level 2 (max_size 0.05 m): did not converge"
    assert len(report.levels) == 1
    assert math.isnan(report.l2_rate)


def test_a_failed_mesh_is_located_and_keeps_its_level(tmp_path: Path) -> None:
    class Failing(Mesher):
        def mesh(self, *_: Any) -> MeshedGeometry:
            raise SimulationError("bad side", ("geometry", "source", "sides", "left"))

    [problem] = _verify(tmp_path, mesher=Failing()).problems
    assert problem.message == "level 1 (max_size 0.1 m): bad side"
    assert (problem.field, problem.line) == ("geometry.source.sides.left", 7)


def test_a_model_without_the_block_is_refused(tmp_path: Path) -> None:
    report = _verify(tmp_path, "")
    [problem] = report.problems
    assert "no verification block" in problem.message


def test_max_size_is_needed(tmp_path: Path) -> None:
    path = tmp_path / "bar.yaml"
    text = MODEL.format(verification=GOOD).replace("mesh: {max_size: 0.1 m}\n", "")
    path.write_text(text, encoding="utf-8")
    report = verify_model(
        path,
        reader=YamlDocumentReader(),
        catalog=EntryPointPhysicsCatalog(),
        materials=YamlMaterialLibrary(()),
        mesher=Mesher(),
        solver=Solver(),
    )
    [problem] = report.problems
    assert problem.field == "mesh.max_size"


@pytest.mark.parametrize(
    ("block", "field", "message"),
    [
        (
            'verification: {solution: "10[K/m]*x^2"}',
            "verification.solution",
            "must have the dimension of temperature",
        ),
        (
            'verification: {solution: "300[K]*exp(-t/1[s])"}',
            "verification",
            "may vary only in space",
        ),
        (
            'verification: {solution: "300[K] + 1[K]*sin(y/1[m])"}',
            "verification.solution",
            "coordinate y does not exist",
        ),
        (
            'verification: {physics: hot, solution: "300[K]"}',
            "verification.physics",
            "unknown physics 'hot'",
        ),
        (
            'verification: {field: voltage, solution: "300[K]"}',
            "verification.field",
            "does not solve 'voltage'",
        ),
        ('verification: {solution: "300[K]", levels: 2}', "verification", "levels must be"),
        ('verification: {solution: "300[K]", tolerance: 1}', "verification.tolerance", "Extra"),
    ],
)
def test_the_block_is_validated(tmp_path: Path, block: str, field: str, message: str) -> None:
    report = _verify(tmp_path, block + "\n")
    [problem] = report.problems
    assert problem.field == field
    assert message in problem.message
    assert problem.line is not None


def test_expression_problems_keep_their_column(tmp_path: Path) -> None:
    report = _verify(tmp_path, 'verification: {solution: {expression: "300[K] + 2*"}}\n')
    [problem] = report.problems
    assert problem.column == 12


# --------------------------------------------------------------------------- domain


def test_observed_rate_of_exact_powers() -> None:
    levels = [ConvergenceLevel(1 / n, n**2, 1 / n**3, 1 / n**2) for n in (4, 8, 16)]
    assert observed_rate(levels, 2, "l2") == pytest.approx(3.0)
    assert observed_rate(levels, 2, "h1") == pytest.approx(2.0)


@pytest.mark.parametrize(
    "levels",
    [
        [ConvergenceLevel(0.1, 10, 1e-3, 1e-2)],
        [ConvergenceLevel(0.1, 10, 1e-3, 1e-2), ConvergenceLevel(0.05, 20, 0.0, 1e-2)],
        [ConvergenceLevel(0.1, 10, 1e-3, 1e-2), ConvergenceLevel(0.05, 10, 1e-4, 1e-2)],
    ],
)
def test_observed_rate_needs_two_distinct_meshes_and_errors(
    levels: list[ConvergenceLevel],
) -> None:
    with pytest.raises(InvariantViolationError):
        observed_rate(levels, 1, "l2")


def test_expected_rates() -> None:
    assert expected_rates(1) == (2, 1)
    assert expected_rates(3) == (4, 3)
    with pytest.raises(InvariantViolationError):
        expected_rates(0)


def test_a_manufactured_solution_is_not_a_table() -> None:
    from omphys.domain.expressions import Table
    from omphys.domain.shared import Quantity

    table = Table(
        "x", (Quantity.parse("0 m"), Quantity.parse("1 m")), (Quantity.parse("1 K"),) * 2
    )
    with pytest.raises(InvariantViolationError, match="not a table"):
        ManufacturedSolution(Identifier("heat"), Identifier("T"), Expression.tabulated(table))
