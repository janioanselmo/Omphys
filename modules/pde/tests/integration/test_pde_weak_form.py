"""The restricted weak form (ADR 0026, item 8; CLAUDE.md rule 6).

**Strong-form MMS.** A nonlinear weak form, written in the usual sign convention,

    -(1 + u^2) grad u . grad v - (u^3 + du/dx) v + f v = 0   in the body
    (g - q u) v + h v = 0                                     on ``fed``

(a ``weak_contribution`` condition), is solved with the source ``f`` and the
extra boundary data ``h`` that make ``u_m`` exact, both computed here from the
**strong** operator ``-div((1 + u^2) grad u) + u^3 + du/dx`` and the flux
``(1 + u^2) du/dn``, not from the formulation: a sign or a dropped term in the
translation of the weak form shows. Expected L2 rates p + 1 (P1 and P2).

**Residual MMS** (ADR 0026, V2): ``omphys verify`` on the same weak form, which
manufactures from the weak form itself.

**Equivalence** (V3): the heat problem of ``test_pde_equivalence.py`` in
coefficient form and in weak form (stationary and transient), and a nonlinear
diffusion in general form and in weak form, run by ``omphys run`` on the same
mesh: the field on the probes and the consistent boundary flows agree to
round-off.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.domain.shared import Identifier
from omphys.domain.study import SolverSettings, Stationary
from omphys.infrastructure.fenicsx import FenicsxContext
from omphys.infrastructure.gmsh.primitives import GmshPrimitiveMesher
from omphys.interfaces.api import run, validate, verify
from omphys_pde.infrastructure.fenicsx import PdeFenicsxFormulation

pytestmark = pytest.mark.integration

MODEL = """\
schema_version: 1
name: weak_mms
geometry:
  space: 2d
  regions: [body]
  boundaries: [fixed, fed]
  source:
    primitive: rectangle
    size: [1 m, 1 m]
    sides: {{fixed: [xmin, ymin, ymax], fed: xmax}}
mesh: {{max_size: {max_size} m}}
materials: {{}}
physics:
  eq:
    type: pde
    discretization: {{degree: {degree}}}
    equation:
      form: weak
      field: u
      unit: 1
      source_unit: 1/m^2
      weak:
        - {{expression: "-(1 + u^2)*inner(grad(u), grad(test(u)))"}}
        - {{expression: "-(u^3*1[1/m^2] + diff(u, x)*1[1/m])*test(u)"}}
    boundary_conditions:
      - {{type: dirichlet, boundaries: fixed, u: 0}}
      - type: weak_contribution
        boundaries: fed
        contribution: {{expression: "(0.5[1/m] - 1[1/m]*u)*test(u)"}}
studies:
  main: {{steps: [{{type: stationary}}]}}
{verification}"""

SOLUTION = "sin(pi*y/1[m])*(x/1[m] + sin(2*x/1[m]))"


def _exact(x: Any) -> Any:
    import ufl

    return ufl.sin(ufl.pi * x[1]) * (x[0] + ufl.sin(2 * x[0]))


def _setup(path: Path) -> tuple[Any, Any, Any]:
    report = validate(path)
    assert report.model is not None and report.document is not None, report.problems
    model = report.model
    mesh = GmshPrimitiveMesher().mesh(model, report.document.geometry.source, path.parent)
    setup = model.physics[0]
    step = model.studies[0].steps[0]
    return FenicsxContext(model, mesh, setup, step), setup, step


def _error(path: Path, degree: int) -> float:
    import numpy as np
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    from omphys.infrastructure.fenicsx.backend import petsc_options
    from omphys.infrastructure.fenicsx.nonlinear import NewtonSolver, newton_options

    context, setup, step = _setup(path)
    assert isinstance(step, Stationary)
    formulation = PdeFenicsxFormulation(degree)
    forms = formulation.stationary(context, setup)
    u = fem.Function(forms.space)
    terms = formulation.nonlinear(context, setup, u)
    assert terms is not None  # the contributions read the field: Newton's method

    exact = _exact(ufl.SpatialCoordinate(context.mesh))
    k = 1 + exact**2
    flux = k * ufl.grad(exact)  # minus the flux Gamma of the strong form
    source = -ufl.div(flux) + exact**3 + ufl.grad(exact)[0]
    n = ufl.FacetNormal(context.mesh)
    extra = ufl.dot(flux, n) - (0.5 - exact)  # k du/dn = g - q u + extra on ``fed``
    v = ufl.TestFunction(forms.space)
    fed = context.ds([Identifier("fed")])
    residual = ufl.action(forms.a, u) - forms.L + terms.form
    residual = residual - source * v * context.dx() - extra * v * fed

    settings = SolverSettings(relative_tolerance=1e-12, absolute_tolerance=1e-12)
    options = newton_options(settings, petsc_options(settings))
    NewtonSolver(residual, u, forms.bcs, options, f"pde_{path.stem}_").solve()
    dx = ufl.dx(domain=context.mesh, metadata={"quadrature_degree": 2 * degree + 4})
    local = fem.assemble_scalar(fem.form((u - exact) ** 2 * dx))
    return float(np.sqrt(context.mesh.comm.allreduce(local, op=MPI.SUM)))


@pytest.mark.parametrize("degree", [1, 2])
def test_nonlinear_weak_form_space_rate(
    degree: int, write_model: Callable[[str, str], Path]
) -> None:
    import numpy as np

    divisions = (8, 16, 32)
    errors = [
        _error(
            write_model(
                f"weak_{degree}_{n}",
                MODEL.format(max_size=1 / n, degree=degree, verification=""),
            ),
            degree,
        )
        for n in divisions
    ]
    rate = float(np.polyfit(np.log([1 / n for n in divisions]), np.log(errors), 1)[0])
    print(f"MMS pde weak form, nonlinear, P{degree}: L2 rate {rate:.2f}, errors {errors}")
    assert rate == pytest.approx(degree + 1, abs=0.2), (rate, errors)


@pytest.mark.parametrize("degree", [1, 2])
def test_verify_runs_the_residual_mms_on_a_weak_form(
    degree: int, write_model: Callable[[str, str], Path]
) -> None:
    text = MODEL.format(
        max_size=0.125,
        degree=degree,
        verification=f'verification:\n  solution: "{SOLUTION}"\n',
    )
    report = verify(write_model(f"weak_verify_{degree}", text))
    assert report.solved, report.problems
    errors = [(level.unknowns, level.l2, level.h1) for level in report.levels]
    print(f"verify pde weak P{degree}: L2 {report.l2_rate:.2f}, H1 {report.h1_rate:.2f}, {errors}")
    assert report.ok, (report.l2_rate, report.h1_rate, errors)


# --------------------------------------------------------------------------- equivalence

GEOMETRY = """\
schema_version: 1
name: {name}
geometry:
  space: 2d
  regions: [plate]
  boundaries: [base, walls]
  source: {{primitive: rectangle, size: [1 m, 0.5 m], sides: {{base: ymin, walls: xmax}}}}
mesh: {{max_size: 0.05 m}}
probes:
  line: {{line: {{from: [0 m, 0.25 m], to: [1 m, 0.25 m], points: 11}}}}
materials: {{}}
physics:
  heat:
    type: pde
    discretization: {{degree: {degree}}}
    equation:
      field: temperature
      unit: K
      source_unit: W/m^3
"""

COEFFICIENT = """\
      form: coefficient
      coefficients:
        damping: 3.9e6 J/(m^3*K)
        diffusion: 45 W/(m*K)
        convection: [{expression: "100[W/(m^2*K)]*y/1[m]"}, 0 W/(m^2*K)]
        source: 1 kW/m^3
    boundary_conditions:
      - {type: dirichlet, boundaries: base, temperature: 80 degC}
      - {type: flux, boundaries: walls, flux: 2931.5 W/m^2, absorption: 10 W/(m^2*K)}
    initial: {temperature: 20 degC}
"""

WEAK = """\
      form: weak
      weak:
        - {expression: "-45[W/(m*K)]*inner(grad(temperature), grad(test(temperature)))"}
        - {expression: "-100[W/(m^3*K)]*y*diff(temperature, x)*test(temperature)"}
        - {expression: "1[kW/m^3]*test(temperature)"}
      coefficients:
        damping: 3.9e6 J/(m^3*K)
    boundary_conditions:
      - {type: dirichlet, boundaries: base, temperature: 80 degC}
      - type: weak_contribution
        boundaries: walls
        contribution: {expression: "(2931.5[W/m^2] - 10[W/(m^2*K)]*temperature)*test(temperature)"}
    initial: {temperature: 20 degC}
"""

GENERAL = """\
      form: general
      coefficients:
        flux:
          - {expression: "-45[W/(m*K^3)]*(1[K^2] + 1e-5*temperature^2)*diff(temperature, x)"}
          - {expression: "-45[W/(m*K^3)]*(1[K^2] + 1e-5*temperature^2)*diff(temperature, y)"}
        source: {expression: "1[kW/m^3] - 2[W/(m^3*K)]*temperature"}
    boundary_conditions:
      - {type: dirichlet, boundaries: base, temperature: 80 degC}
      - {type: flux, boundaries: walls, flux: 2931.5 W/m^2, absorption: 10 W/(m^2*K)}
"""

GENERAL_AS_WEAK = """\
      form: weak
      weak:
        - expression: "-45[W/(m*K^3)]*(1[K^2] + 1e-5*temperature^2)\\
*inner(grad(temperature), grad(test(temperature)))"
        - {expression: "(1[kW/m^3] - 2[W/(m^3*K)]*temperature)*test(temperature)"}
    boundary_conditions:
      - {type: dirichlet, boundaries: base, temperature: 80 degC}
      - type: weak_contribution
        boundaries: walls
        contribution: {expression: "(2931.5[W/m^2] - 10[W/(m^2*K)]*temperature)*test(temperature)"}
"""

STATIONARY = "studies:\n  main: {steps: [{type: stationary}]}\n"
TRANSIENT = (
    "studies:\n  main:\n    steps:\n"
    "      - {type: transient, span: {end: 2 h, step: 10 min}, scheme: crank_nicolson}\n"
)


def _column(rows: list[dict[str, str]], field: str) -> list[float]:
    [key] = [k for k in rows[0] if k.startswith(f"{field} [")]
    return [float(row[key]) for row in rows]


def _flows(report: object) -> dict[str, float]:
    result = report.result  # type: ignore[attr-defined]
    return {q.boundary: q.value for q in result.boundary_quantities if q.name == "flow"}


@pytest.mark.parametrize(
    ("reference", "study", "degree"),
    [
        ("coefficient", STATIONARY, 1),
        ("coefficient", STATIONARY, 2),
        ("coefficient", TRANSIENT, 2),
        ("general", STATIONARY, 2),
    ],
)
def test_a_weak_form_equal_to_another_form_gives_its_solution(
    reference: str,
    study: str,
    degree: int,
    shared_dir: Path,
    write_model: Callable[[str, str], Path],
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    tag = f"{reference}_{'t' if 'transient' in study else 's'}{degree}"
    bodies = {"coefficient": (COEFFICIENT, WEAK), "general": (GENERAL, GENERAL_AS_WEAK)}
    found: list[tuple[list[float], dict[str, float]]] = []
    for kind, body in zip(("reference", "weak"), bodies[reference], strict=True):
        name = f"{kind}_{tag}"
        text = GEOMETRY.format(name=name, degree=degree) + body + study
        out = shared_dir / f"out_{name}"
        report = run(write_model(name, text), out)
        assert report.ok, [str(p) for p in report.problems]
        found.append((_column(probe_rows(out), "temperature"), _flows(report)))
    (expected, flows_expected), (got, flows_got) = found
    worst = max(abs(a - b) / abs(a) for a, b in zip(expected, got, strict=True))
    print(f"weak form as {tag}: worst relative probe difference {worst:.2e}")
    print(f"  flow {reference} {flows_expected}\n  flow weak {flows_got}")
    assert worst < 1e-10
    assert flows_got.keys() == flows_expected.keys()
    scale = max(abs(f) for f in flows_expected.values())
    for boundary, flow in flows_expected.items():
        assert flows_got[boundary] == pytest.approx(flow, abs=1e-9 * scale)


AXISYMMETRIC = """\
schema_version: 1
name: {name}
geometry:
  space: 2d_axisymmetric
  regions: [plate]
  boundaries: [base, walls]
  source: {{primitive: rectangle, size: [1 m, 0.5 m], sides: {{base: ymin, walls: xmax}}}}
mesh: {{max_size: 0.05 m}}
probes:
  line: {{line: {{from: [0 m, 0.25 m], to: [1 m, 0.25 m], points: 11}}}}
materials: {{}}
physics:
  heat:
    type: pde
    discretization: {{degree: 2}}
    equation:
      field: temperature
      unit: K
      source_unit: W/m^3
{body}studies:
  main: {{steps: [{{type: stationary}}]}}
"""

AXIS_COEFFICIENT = """\
      form: coefficient
      coefficients:
        diffusion: 45 W/(m*K)
        convection: [0 W/(m^2*K), {expression: "100[W/(m^3*K)]*r"}]
        source: 1 kW/m^3
    boundary_conditions:
      - {type: dirichlet, boundaries: base, temperature: 80 degC}
      - {type: flux, boundaries: walls, flux: 2931.5 W/m^2, absorption: 10 W/(m^2*K)}
"""

AXIS_WEAK = """\
      form: weak
      weak:
        - {expression: "-45[W/(m*K)]*inner(grad(temperature), grad(test(temperature)))"}
        - {expression: "-100[W/(m^3*K)]*r*diff(temperature, z)*test(temperature)"}
        - {expression: "1[kW/m^3]*test(temperature)"}
    boundary_conditions:
      - {type: dirichlet, boundaries: base, temperature: 80 degC}
      - type: weak_contribution
        boundaries: walls
        contribution: {expression: "(2931.5[W/m^2] - 10[W/(m^2*K)]*temperature)*test(temperature)"}
"""


def test_an_axisymmetric_weak_form_needs_no_factor_r(
    shared_dir: Path,
    write_model: Callable[[str, str], Path],
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    found: list[tuple[list[float], dict[str, float]]] = []
    for name, body in (("axis_coefficient", AXIS_COEFFICIENT), ("axis_weak", AXIS_WEAK)):
        out = shared_dir / f"out_{name}"
        report = run(write_model(name, AXISYMMETRIC.format(name=name, body=body)), out)
        assert report.ok, [str(p) for p in report.problems]
        found.append((_column(probe_rows(out), "temperature"), _flows(report)))
    (expected, flows_expected), (got, flows_got) = found
    worst = max(abs(a - b) / abs(a) for a, b in zip(expected, got, strict=True))
    print(f"axisymmetric weak form: worst relative probe difference {worst:.2e}")
    assert worst < 1e-10
    scale = max(abs(f) for f in flows_expected.values())
    for boundary, flow in flows_expected.items():
        assert flows_got[boundary] == pytest.approx(flow, abs=1e-9 * scale)
