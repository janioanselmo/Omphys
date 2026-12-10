"""``omphys verify --per-term`` with fakes: a failure names the term (ADR 0026)."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any, ClassVar

import pytest
from typer.testing import CliRunner

from omphys.application.ports.simulation import ManufacturedErrors, MeshedGeometry
from omphys.domain.model import SimulationModel
from omphys.domain.verification import ManufacturedSolution
from omphys.interfaces import api
from omphys.interfaces.cli.main import app
from omphys_pde.domain import CoefficientForm

MODEL = Path(__file__).parents[3] / "examples" / "pde" / "manufactured" / "model.yaml"

runner = CliRunner()


class FakeMesher:
    def mesh(
        self, model: SimulationModel, source: Mapping[str, Any] | None, base_dir: Path
    ) -> MeshedGeometry:
        return MeshedGeometry("handle", {"plate": 1}, {"fixed": 1, "fed": 2}, cells=8, vertices=9)


class FakeSolver:
    """P2 rates (3 and 2), except with a broken term: rates 0 when it is in the equation.

    ``broken`` names a coefficient or a condition type (``flux``).
    """

    broken: str | None = None
    seen: ClassVar[list[tuple[str, ...]]] = []
    held: ClassVar[list[tuple[tuple[str, ...], tuple[str, ...]]]] = []

    def errors(
        self, model: SimulationModel, mesh: MeshedGeometry, verification: ManufacturedSolution
    ) -> ManufacturedErrors:
        form = model.physics_setup(verification.physics).specification
        assert isinstance(form, CoefficientForm)
        names = tuple(name for name, _ in form.coefficients.entries)
        self.seen.append(names)
        setup = model.physics_setup(verification.physics)
        types = tuple(str(bc.type) for bc in setup.boundary_conditions)
        self.held.append((types, tuple(str(b) for b in verification.fixed)))
        assert model.mesh.max_size is not None
        n = round(1 / model.mesh.max_size.meters)
        order = 0.0 if self.broken in names or self.broken in types else 1.0
        return ManufacturedErrors(n * n, 2, 2, 1.0 / n ** (2 * order + 1), 1.0 / n ** (2 * order))


@pytest.fixture(autouse=True)
def fakes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(api, "GmshMesher", FakeMesher)
    monkeypatch.setattr(api, "FenicsxManufacturedSolver", FakeSolver)
    monkeypatch.setattr(FakeSolver, "seen", [])
    monkeypatch.setattr(FakeSolver, "held", [])
    monkeypatch.setattr(FakeSolver, "broken", None)


def test_each_term_is_verified_with_the_diffusion() -> None:
    report = api.verify(MODEL, per_term=True)
    assert report.ok, report.problems
    names = [name for name, _ in report.terms]
    assert names == [
        "diffusion",
        "conservative_convection",
        "convection",
        "absorption",
        "conservative_source",
        "source",
    ]
    for _, term in report.terms:
        assert term.ok
        assert len(term.levels) == 3
        assert term.l2_rate == pytest.approx(3.0)
    assert FakeSolver.seen[3] == ("diffusion",)  # after the 3 levels of the whole equation
    assert FakeSolver.seen[6] == ("diffusion", "conservative_convection")
    whole, terms, conditions = FakeSolver.held[:3], FakeSolver.held[3:21], FakeSolver.held[21:]
    assert set(whole) == {(("dirichlet", "flux"), ())}
    assert set(terms) == {(("dirichlet",), ("fed",))}  # the flux boundary held at u_m
    assert conditions == [(("dirichlet", "flux"), ())] * 3
    assert FakeSolver.seen[21:] == [("diffusion",)] * 3
    [(name, condition)] = report.conditions
    assert name == "flux on fed (boundary_conditions[1])"
    assert condition.ok
    assert condition.l2_rate == pytest.approx(3.0)


def test_a_failure_names_the_term(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(FakeSolver, "broken", "convection")
    result = runner.invoke(app, ["verify", str(MODEL), "--per-term"])
    assert result.exit_code == 1
    lines = result.output.splitlines()
    assert lines[0].startswith("ERR ")
    assert "ok  term diffusion: L2 rate 3.00, H1 rate 2.00" in lines
    assert "ERR term convection: L2 rate 1.00, H1 rate 0.00" in lines
    assert "ok  term absorption: L2 rate 3.00, H1 rate 2.00" in lines


def test_per_term_needs_separate_terms(tmp_path: Path) -> None:
    text = MODEL.read_text(encoding="utf-8")
    start = text.index("        conservative_convection:")
    end = text.index("    boundary_conditions:")
    path = tmp_path / "model.yaml"
    path.write_text(text[:start] + text[end:], encoding="utf-8")
    report = api.verify(path, per_term=True)
    assert not report.ok
    [problem] = report.problems
    assert "--per-term needs an equation with separate terms" in problem.message
    assert api.verify(path).ok  # without --per-term, the diffusion alone is verified


def test_a_wrong_flux_condition_is_named(monkeypatch: pytest.MonkeyPatch) -> None:
    """A broken flux condition fails the whole equation and its own run, not the terms."""
    monkeypatch.setattr(FakeSolver, "broken", "flux")
    report = api.verify(MODEL, per_term=True)
    assert not report.ok
    assert all(term.ok for _, term in report.terms)
    [(_, condition)] = report.conditions
    assert not condition.ok
    result = runner.invoke(app, ["verify", str(MODEL), "--per-term"])
    assert result.exit_code == 1
    lines = result.output.splitlines()
    assert lines[0].startswith("ERR ")
    assert "ok  term convection: L2 rate 3.00, H1 rate 2.00" in lines
    assert "ERR condition flux on fed (boundary_conditions[1]): L2 rate 1.00, H1 rate 0.00" in (
        lines
    )
