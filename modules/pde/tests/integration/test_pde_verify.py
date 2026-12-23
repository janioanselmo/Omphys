"""``omphys verify`` on coefficient-form models (ADR 0026, item 5; verification plan test 10).

The command builds the manufactured source from the formulation's strong
operator and solves on meshes with ``mesh.max_size`` halved at each level; the
L2 and H1 rates must reach ``p + 1`` and ``p``.
"""

from __future__ import annotations

from collections.abc import Callable
from itertools import pairwise
from pathlib import Path

import pytest

from omphys.application.use_cases.verify_model import VerificationReport
from omphys.interfaces.api import verify

pytestmark = pytest.mark.integration

MODEL = """\
schema_version: 1
name: verify_{name}
geometry:
  space: {space}
  regions: [body]
  boundaries: [fixed, fed]
  source:
    primitive: rectangle
    size: [1 m, 1 m]
    sides: {{fixed: {fixed}, fed: xmax}}
mesh: {{max_size: {max_size} m}}
materials: {{}}
physics:
  eq:
    type: pde
    discretization: {{degree: {degree}}}
    equation:
      form: coefficient
      field: u
      unit: mol/m^3
      source_unit: mol/(m^3*s)
      coefficients:
{coefficients}
    boundary_conditions:
      - {{type: dirichlet, boundaries: fixed, u: 1 mol/m^3}}
      - {{type: flux, boundaries: fed, flux: 1e-3 mol/(m^2*s), absorption: 1e-3 m/s}}
studies:
  main: {{steps: [{{type: stationary}}]}}
verification:
  solution: "{solution}"
"""

PLANE = "1[mol/m^3] + 0.5[mol/m^3]*sin(pi*y/1[m])*(x/1[m] + sin(2*x/1[m]))"
AXIS = "1[mol/m^3] + 0.5[mol/m^3]*sin(pi*y/1[m])*(2 + cos(pi*r/2[m]) + (r/1[m])^2)"
AXIS = AXIS.replace("y/1[m]", "z/1[m]")

LINEAR = """\
diffusion: [[2e-3 m^2/s, 5e-4 m^2/s], [3e-4 m^2/s, 1e-3 m^2/s]]
conservative_convection: [5e-4 m/s, -3e-4 m/s]
convection: [{expression: "1e-3[m/s]*(1 + x/1[m])"}, 5e-4 m/s]
absorption: 2e-3 1/s
conservative_source: [{expression: "1e-3[mol/(m^2*s)]*y/1[m]"}, 0 mol/(m^2*s)]
source: 1e-3 mol/(m^3*s)"""

WEIGHTS = "0.5[m^8/mol^2]*diff(u, x)^2 + 0.1[m^8/mol^2]*diff(u, y)^2"
GRADIENT = f"""\
diffusion: {{expression: "1e-3[m^2/s]*(1 + {WEIGHTS})"}}
absorption: {{expression: "1e-3[1/s]*(1 + u/1[mol/m^3])"}}"""

AXISYMMETRIC = """\
diffusion: 2e-3 m^2/s
convection: [{expression: "1e-3[1/s]*r"}, 1e-3 m/s]
absorption: 2e-3 1/s
source: 1e-3 mol/(m^3*s)"""

ZONES = {
    "edge": "{boundaries: fed, distance: 0.1 m, size: 0.03 m}",
    "box": "{box: [[0.3 m, 0.3 m], [0.5 m, 0.6 m]], size: 0.03 m, transition: 0.2 m}",
}

CASES = {
    # name: space, fixed sides, coefficients, solution
    "linear": ("2d", "[xmin, ymin, ymax]", LINEAR, PLANE),
    "gradient": ("2d", "[xmin, ymin, ymax]", GRADIENT, PLANE),
    "axisymmetric": ("2d_axisymmetric", "[ymin, ymax]", AXISYMMETRIC, AXIS),
}


def _model(name: str, degree: int, max_size: float = 0.125) -> str:
    space, fixed, coefficients, solution = CASES[name]
    return MODEL.format(
        name=name,
        space=space,
        fixed=fixed,
        max_size=max_size,
        degree=degree,
        coefficients="\n".join(" " * 8 + line for line in coefficients.splitlines()),
        solution=solution,
    )


@pytest.mark.parametrize(
    ("name", "degree"),
    [("linear", 1), ("linear", 2), ("gradient", 1), ("gradient", 2), ("axisymmetric", 2)],
)
def test_verify_reaches_the_expected_rates(
    name: str, degree: int, write_model: Callable[[str, str], Path]
) -> None:
    report = verify(write_model(f"verify_{name}_{degree}", _model(name, degree)))
    assert report.solved, report.problems
    errors = [(level.unknowns, level.l2, level.h1) for level in report.levels]
    print(
        f"verify pde {name} P{degree}: L2 {report.l2_rate:.2f}, H1 {report.h1_rate:.2f}, {errors}"
    )
    assert report.expected == (degree + 1, degree)
    assert report.ok, (report.l2_rate, report.h1_rate, errors)
    assert report.l2_rate < degree + 1.4  # pre-asymptotic meshes run a little fast


@pytest.mark.parametrize("degree", [1, 2])
@pytest.mark.parametrize("zone", ["edge", "box"])
def test_verify_with_local_refinement(
    zone: str, degree: int, write_model: Callable[[str, str], Path]
) -> None:
    text = _model("linear", degree).replace(
        "mesh: {max_size: 0.125 m}",
        f"mesh: {{max_size: 0.125 m, refinements: {{zone: {ZONES[zone]}}}}}",
    )
    report = verify(write_model(f"verify_{zone}_{degree}", text))
    assert report.solved, report.problems
    unknowns = [level.unknowns for level in report.levels]
    print(f"{zone} P{degree}: L2 {report.l2_rate:.2f}, H1 {report.h1_rate:.2f}, {unknowns}")
    assert report.ok, (report.l2_rate, report.h1_rate, unknowns)
    # If distance and transition shrank too, the L2 rates would read 2.6 and 3.9 at the edge.
    assert report.l2_rate < degree + 1.4
    # One family: the cells are halved everywhere, so there are four times as many each time.
    for coarse, fine in pairwise(unknowns):
        assert 3.4 < fine / coarse < 4.4


def test_verify_refuses_by_region(write_model: Callable[[str, str], Path]) -> None:
    text = _model("linear", 1).replace(
        "    boundary_conditions:",
        "      by_region:\n"
        "        - {regions: [body], coefficients: {absorption: 1e-3 1/s}}\n"
        "    boundary_conditions:",
    )
    report = verify(write_model("verify_by_region", text))
    assert not report.ok
    [problem] = report.problems
    assert "by_region" in problem.message


def test_verify_catches_a_wrong_weak_form(
    write_model: Callable[[str, str], Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A weak form that loses half of its convection term no longer converges."""
    from omphys.infrastructure.fenicsx import backend
    from omphys_pde.infrastructure.fenicsx import PdeFenicsxFormulation

    class Wrong(PdeFenicsxFormulation):
        def stationary(self, context, setup):  # type: ignore[no-untyped-def]
            import ufl

            forms = super().stationary(context, setup)
            u, v = forms.a.arguments()[1], forms.a.arguments()[0]
            beta = ufl.as_vector([0.5e-3, 0.25e-3])
            forms.a = forms.a - ufl.dot(beta, ufl.grad(u)) * v * context.dx()
            return forms

    monkeypatch.setattr(backend, "load_formulation", lambda name: Wrong())
    report = verify(write_model("verify_wrong", _model("linear", 1)))
    assert report.solved, report.problems
    print(f"verify pde wrong weak form: L2 {report.l2_rate:.2f}, H1 {report.h1_rate:.2f}")
    assert not report.ok
    assert report.l2_rate < 0.5


def _rates(report: VerificationReport) -> list[str]:
    parts = [("whole", report), *report.terms, *report.conditions]
    return [f"{name}: L2 {p.l2_rate:.2f}, H1 {p.h1_rate:.2f}" for name, p in parts]


def test_verify_per_term_verifies_the_flux_condition_alone(
    write_model: Callable[[str, str], Path],
) -> None:
    report = verify(write_model("verify_per_term", _model("linear", 1)), per_term=True)
    print("verify pde --per-term P1:", "; ".join(_rates(report)))
    assert report.ok, _rates(report)
    [(name, condition)] = report.conditions
    assert name == "flux on fed (boundary_conditions[1])"
    assert condition.ok


def test_verify_per_term_names_a_wrong_flux_condition(
    write_model: Callable[[str, str], Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A weak form that doubles the flux g fails its condition's run; the terms still pass."""
    from omphys.domain.shared import Identifier
    from omphys.infrastructure.fenicsx import backend
    from omphys_pde.infrastructure.fenicsx import PdeFenicsxFormulation

    class WrongFlux(PdeFenicsxFormulation):
        def stationary(self, context, setup):  # type: ignore[no-untyped-def]
            forms = super().stationary(context, setup)
            if any(str(bc.type) == "flux" for bc in setup.boundary_conditions):
                v = forms.a.arguments()[0]
                forms.L = forms.L + 1e-3 * v * context.ds((Identifier("fed"),))
            return forms

    monkeypatch.setattr(backend, "load_formulation", lambda name: WrongFlux())
    report = verify(write_model("verify_wrong_flux", _model("linear", 1)), per_term=True)
    assert report.solved, report.problems
    print("verify pde wrong flux --per-term P1:", "; ".join(_rates(report)))
    assert not report.ok
    assert report.l2_rate < 0.5
    assert all(term.ok for _, term in report.terms), _rates(report)
    [(name, condition)] = report.conditions
    assert name == "flux on fed (boundary_conditions[1])"
    assert not condition.ok
    assert condition.l2_rate < 0.5


def test_rates_on_curved_cells(write_model: Callable[[str, str], Path]) -> None:
    """Second-order cells (``mesh.geometric_order: 2``) on a ring, with a flux on its outside."""
    square = "rectangle\n    size: [1 m, 1 m]\n    sides: {fixed: [xmin, ymin, ymax], fed: xmax}"
    ring = "annulus\n    inner_radius: 0.4 m\n    outer_radius: 1 m\n"
    ring += "    sides: {fixed: inner, fed: outer}"
    text = _model("linear", 2, 0.3)
    assert square in text
    text = text.replace(square, ring).replace("mesh: {", "mesh: {geometric_order: 2, ")
    report = verify(write_model("ring", text))
    assert report.solved, report.problems
    assert report.ok, (report.l2_rate, report.h1_rate)
    assert report.l2_rate > 2.8
    assert report.h1_rate > 1.85
