"""Expressions and tables in heat models (ADR 0015, phase 2): verification.

Every manufactured or prescribed datum comes from the model file, written as
an expression or a table, so these tests check the translation into UFL
together with the formulation and the time schemes:

- MMS in space: source, heat fluxes and convection temperatures written as
  expressions in x and y; L2 rates P1 -> 2, P2 -> 3.
- MMS in time: a source in x and t and a heat flux in t; backward Euler -> 1,
  Crank-Nicolson -> 2, on the linear path (time-dependent loads, matrix
  factorised once) and on the Newton path (a convection coefficient h(t)).
- h(T): a 1D wall with a convection coefficient linear in the temperature
  (and k constant or tabulated in T) against the Kirchhoff balance, with
  Newton's iterations reported and the boundary heat flows.
- A table in time gives the same result as the equivalent expression; a
  stationary step after a transient one sees t at the end of that step.
- The ``heated_plate`` example against its closed-form solution.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.domain.study import Stationary, Transient
from omphys.infrastructure.fenicsx import FenicsxContext, integrate
from omphys.infrastructure.fenicsx.backend import _solve_linear
from omphys.infrastructure.gmsh.primitives import GmshPrimitiveMesher
from omphys.interfaces.api import run, validate
from omphys_heat.infrastructure.fenicsx import HeatFenicsxFormulation

pytestmark = pytest.mark.integration

EXAMPLES = Path(__file__).parents[4] / "examples" / "thermal"

# -- MMS in space ---------------------------------------------------------------------------
# T = 300 + 50 sin(pi x) sin(pi y) + 30 x^2 (K, x and y in m) on the unit square, k = 2,
# heat fluxes on the left and bottom sides, convection (h = 10) on the right and top ones.

SX, SY, CX, CY = (
    "sin(pi*x/1[m])",
    "sin(pi*y/1[m])",
    "cos(pi*x/1[m])",
    "cos(pi*y/1[m])",
)
EXACT = f"300[K] + 50[K]*{SX}*{SY} + 30[K]*(x/1[m])^2"
DT_DX = f"(50[K/m]*pi*{CX}*{SY} + 60[K/m^2]*x)"
DT_DY = f"50[K/m]*pi*{SX}*{CY}"

SPACE_MMS = f"""\
schema_version: 1
name: mms_space
geometry:
  space: 2d
  regions: [square]
  boundaries: [left, bottom, right, top]
  source:
    primitive: rectangle
    size: [1 m, 1 m]
    sides: {{{{left: xmin, bottom: ymin, right: xmax, top: ymax}}}}
mesh: {{{{max_size: {{max_size}} m}}}}
materials:
  m: {{{{regions: square, properties: {{{{thermal_conductivity: 2 W/(m*K)}}}}}}}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - type: heat_flux
        boundaries: left
        heat_flux: {{{{expression: "-2[W/(m*K)] * {DT_DX}"}}}}
      - type: heat_flux
        boundaries: bottom
        heat_flux: {{{{expression: "-2[W/(m*K)] * {DT_DY}"}}}}
      - type: convection
        boundaries: right
        heat_transfer_coefficient: 10 W/(m^2*K)
        external_temperature: {{{{expression: "{EXACT} + 0.2[m] * {DT_DX}"}}}}
      - type: convection
        boundaries: top
        heat_transfer_coefficient: 10 W/(m^2*K)
        external_temperature: {{{{expression: "{EXACT} + 0.2[m] * {DT_DY}"}}}}
    sources:
      - type: heat_source
        regions: square
        power_density:
          expression: "2[W/(m*K)] * (100[K/m^2]*pi^2*{SX}*{SY} - 60[K/m^2])"
studies:
  main: {{{{steps: [{{{{type: stationary}}}}]}}}}
"""


def _context(path: Path) -> FenicsxContext:
    """Validate a model, mesh it and return the context of its first physics and step."""
    report = validate(path)
    assert report.model is not None and report.document is not None, report.problems
    model = report.model
    mesh = GmshPrimitiveMesher().mesh(model, report.document.geometry.source, path.parent)
    return FenicsxContext(model, mesh, model.physics[0], model.studies[0].steps[0])


def _l2_error(context: FenicsxContext, uh: Any, exact: Any, degree: int) -> float:
    import numpy as np
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    dx = ufl.dx(domain=context.mesh, metadata={"quadrature_degree": 2 * degree + 4})
    local = fem.assemble_scalar(fem.form((uh - exact) ** 2 * dx))
    return float(np.sqrt(context.mesh.comm.allreduce(local, op=MPI.SUM)))


def _space_error(path: Path, degree: int) -> tuple[float, int]:
    import ufl
    from dolfinx import fem

    context = _context(path)
    assert isinstance(context.step, Stationary)
    formulation = HeatFenicsxFormulation(degree)
    forms = formulation.stationary(context, context.setup)
    assert not forms.bcs
    assert formulation.nonlinear(context, context.setup, fem.Function(forms.space)) is None
    uh = _solve_linear(forms, {"ksp_type": "preonly", "pc_type": "lu"}, f"mms_x{degree}_")
    x = ufl.SpatialCoordinate(context.mesh)
    exact = 300 + 50 * ufl.sin(ufl.pi * x[0]) * ufl.sin(ufl.pi * x[1]) + 30 * x[0] ** 2
    return _l2_error(context, uh, exact, degree), forms.space.dofmap.index_map.size_global


@pytest.mark.parametrize(("degree", "expected"), [(1, 2.0), (2, 3.0)])
def test_space_convergence_rate_with_expressions(
    degree: int, expected: float, write_model: Callable[[str, str], Path]
) -> None:
    import numpy as np

    errors, unknowns = [], []
    for divisions in (12, 24, 48):
        text = SPACE_MMS.format(max_size=1 / divisions)
        error, dofs = _space_error(write_model(f"mms_x_{degree}_{divisions}", text), degree)
        errors.append(error)
        unknowns.append(dofs)
    rate = -2 * np.polyfit(np.log(unknowns), np.log(errors), 1)[0]
    print(f"space MMS P{degree}: rate {rate:.3f}, errors {errors}")
    assert rate == pytest.approx(expected, abs=0.2), (rate, errors, unknowns)


def test_space_mms_runs_end_to_end_with_the_heat_flow(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    report = run(write_model("mms_x_run", SPACE_MMS.format(max_size=1 / 48)), shared_dir / "o")
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    [field] = report.result.fields
    assert field.minimum == pytest.approx(300.0, abs=0.15)  # no Dirichlet data: P1 error
    flows = {q.boundary: q.value for q in report.result.boundary_quantities}
    # Outward heat flow -k dT/dn: 200 W/m leaves on the left (k dT/dx = 100 pi sin(pi y))
    # and on the bottom; the balance with the source (2 * (400 - 60) W/m) closes.
    assert flows["left"] == pytest.approx(200.0, rel=2e-2)
    assert flows["bottom"] == pytest.approx(200.0, rel=2e-2)
    assert sum(flows.values()) == pytest.approx(2 * (400 - 60), rel=2e-2)
    assert "newton_iterations" not in report.manifest["engine"]


# -- MMS in time ----------------------------------------------------------------------------
# u = 300 + sin(t) (50 sin(pi x) + 20 x) on a 1 m bar, rho c_p = k = 1: u = 300 K at x = 0
# (and at t = 0), a heat flux in t at x = 1 and a source in x and t. The Newton variant adds a
# convection at x = 1 with h(t) and T_ext = u(1, t), which leaves the solution unchanged.

PROFILE = "(50[K]*sin(pi*x/1[m]) + 20[K]*x/1[m])"
TIME_MMS = f"""\
schema_version: 1
name: mms_time
geometry:
  space: 1d
  regions: [bar]
  boundaries: [left, right]
  source: {{{{primitive: interval, size: [1 m], sides: {{{{left: xmin, right: xmax}}}}}}}}
mesh: {{{{max_size: 0.005 m}}}}
materials:
  m:
    regions: bar
    properties:
      thermal_conductivity: 1 W/(m*K)
      density: 1 kg/m^3
      heat_capacity: 1 J/(kg*K)
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{{{type: temperature, boundaries: left, temperature: 300 K}}}}
      - type: heat_flux
        boundaries: right
        heat_flux: {{{{expression: "1[W/(m*K)] * (20[K/m] - 50[K/m]*pi) * sin(t/1[s])"}}}}
{{extra}}    sources:
      - type: heat_source
        regions: bar
        power_density:
          expression: >-
            1[J/(m^3*K)] * cos(t/1[s]) / 1[s] * {PROFILE}
            + 1[W/(m*K)] * 50[K/m^2] * pi^2 * sin(pi*x/1[m]) * sin(t/1[s])
    initial: {{{{temperature: 300 K}}}}
studies:
  main:
    steps:
      - {{{{type: transient, span: {{{{end: 1 s, step: {{dt}} s}}}}, scheme: {{scheme}}}}}}
"""

CONVECTION_IN_TIME = """\
      - type: convection
        boundaries: right
        heat_transfer_coefficient: {expression: "5[W/(m^2*K)] * (1 + sin(t/1[s])^2)"}
        external_temperature: {expression: "300[K] + 20[K]*sin(t/1[s])"}
"""


def _time_error(path: Path) -> tuple[float, int]:
    """L2 error at t = 1 s, with P2 elements, and the Newton iterations."""
    import ufl
    from dolfinx import fem

    context = _context(path)
    step = context.step
    assert isinstance(step, Transient)
    formulation = HeatFenicsxFormulation(2)
    forms = formulation.stationary(context, context.setup)
    mass = formulation.mass(context, context.setup, forms.space)
    unknown = fem.Function(forms.space)
    terms = formulation.nonlinear(context, context.setup, unknown)
    state = fem.Function(forms.space)
    state.x.array[:] = 300.0
    options = {"ksp_type": "preonly", "pc_type": "lu"}
    iterations = integrate(
        context, forms, mass, state, step, options, f"mms_{path.stem}_", None, terms, unknown
    )
    x, t = ufl.SpatialCoordinate(context.mesh), context.time
    exact = 300 + ufl.sin(t) * (50 * ufl.sin(ufl.pi * x[0]) + 20 * x[0])
    return _l2_error(context, state, exact, 2), iterations


@pytest.mark.parametrize("path", ["linear", "newton"])
@pytest.mark.parametrize(
    ("scheme", "steps", "expected"),
    [("backward_euler", (0.1, 0.05, 0.025), 1.0), ("crank_nicolson", (0.1, 0.05, 0.025), 2.0)],
)
def test_time_convergence_rate_with_expressions(
    path: str,
    scheme: str,
    steps: tuple[float, ...],
    expected: float,
    write_model: Callable[[str, str], Path],
) -> None:
    import numpy as np

    extra = CONVECTION_IN_TIME if path == "newton" else ""
    errors = []
    for i, dt in enumerate(steps):
        text = TIME_MMS.format(dt=dt, scheme=scheme, extra=extra)
        error, iterations = _time_error(write_model(f"mms_t_{path}_{scheme}_{i}", text))
        assert (iterations > 0) == (path == "newton")
        errors.append(error)
    rate = np.polyfit(np.log(steps), np.log(errors), 1)[0]
    print(f"time MMS {scheme} ({path}): rate {rate:.3f}, errors {errors}")
    assert rate == pytest.approx(expected, abs=0.15), (rate, errors)


def test_convection_coefficient_in_time_leaves_the_bilinear_form_alone(
    write_model: Callable[[str, str], Path],
) -> None:
    import ufl
    from dolfinx import fem

    from omphys.application.ports.simulation import SimulationError
    from omphys.infrastructure.fenicsx.backend import _refuse_time_in_bilinear_form

    text = TIME_MMS.format(dt=0.1, scheme="backward_euler", extra=CONVECTION_IN_TIME)
    context = _context(write_model("h_of_t_form", text))
    formulation = HeatFenicsxFormulation()
    forms = formulation.stationary(context, context.setup)
    assert formulation.nonlinear(context, context.setup, fem.Function(forms.space)) is not None
    _refuse_time_in_bilinear_form(context, forms)  # h(t) T v is in the nonlinear terms
    t, v = ufl.TrialFunction(forms.space), ufl.TestFunction(forms.space)
    forms.a = forms.a + context.time * t * v * context.dx()
    with pytest.raises(SimulationError, match="the bilinear form a depends on time"):
        _refuse_time_in_bilinear_form(context, forms)


# -- h(T) -----------------------------------------------------------------------------------

T1, T_INF, L = 500.0, 300.0, 0.05  # K, K, m
H0, H1 = 10.0, 0.5  # h(T) = H0 + H1 (T - T_INF), in W/(m^2*K) and W/(m^2*K^2)
K_CONSTANT = 20.0  # W/(m*K)
TA, TB, KA, KB = 250.0, 600.0, 10.0, 30.0  # k(T) table: k(TA) = KA, k(TB) = KB

H_OF_T = """\
schema_version: 1
name: {name}
geometry:
  space: 1d
  regions: [wall]
  boundaries: [hot, cooled]
  source: {{primitive: interval, size: [5 cm], sides: {{hot: xmin, cooled: xmax}}}}
mesh: {{max_size: 5 mm}}
materials:
  m: {{regions: wall, properties: {{thermal_conductivity: {k}}}}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: hot, temperature: 500 K}}
      - type: convection
        boundaries: cooled
        heat_transfer_coefficient:
          expression: "10[W/(m^2*K)] + 0.5[W/(m^2*K^2)] * (temperature - 300[K])"
        external_temperature: 300 K
studies:
  main: {{steps: [{{type: stationary}}]}}
"""
K_TABLE = "{table: {temperature: [250 K, 600 K], value: [10 W/(m*K), 30 W/(m*K)]}}"


def _h(t: float) -> float:
    return H0 + H1 * (t - T_INF)


def _conducted(ts: float, tabulated: bool) -> float:
    """Heat flux through the wall, W/m^2, for a cooled-face temperature ts (Kirchhoff)."""
    if not tabulated:
        return K_CONSTANT * (T1 - ts) / L

    def k(t: float) -> float:
        return KA + (KB - KA) * (t - TA) / (TB - TA)

    return 0.5 * (k(ts) + k(T1)) * (T1 - ts) / L  # exact: k is linear in T


def _face_temperature(tabulated: bool) -> float:
    low, high = T_INF, T1
    for _ in range(200):
        mid = 0.5 * (low + high)
        if _conducted(mid, tabulated) > _h(mid) * (mid - T_INF):
            low = mid
        else:
            high = mid
    return 0.5 * (low + high)


@pytest.mark.parametrize("tabulated", [False, True], ids=["k_constant", "k_of_T"])
def test_convection_coefficient_in_temperature_matches_the_balance(
    tabulated: bool, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    name = f"h_of_t_{tabulated}"
    k = K_TABLE if tabulated else f"{K_CONSTANT} W/(m*K)"
    report = run(write_model(name, H_OF_T.format(name=name, k=k)), shared_dir / "out")
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    [field] = report.result.fields
    ts = _face_temperature(tabulated)
    print(f"h(T) wall ({name}): T_s = {field.minimum!r} K, exact {ts!r} K")
    assert field.maximum == pytest.approx(T1, rel=1e-12)
    assert field.minimum == pytest.approx(ts, rel=1e-9)
    iterations = report.manifest["engine"]["newton_iterations"]
    print(f"h(T) wall ({name}): {iterations} Newton iterations")
    assert iterations >= 2
    flows = {q.boundary: q.value for q in report.result.boundary_quantities}
    flux = _h(ts) * (ts - T_INF)  # W/m^2 in 1D
    print(f"h(T) wall ({name}): heat flows {flows}, exact {flux!r} W/m^2")
    # The consistent flow is exact up to Newton's tolerance, also with k(T) (curved
    # profile), where the flow from the P1 gradient was 0.4 % off at 5 mm.
    assert flows["cooled"] == pytest.approx(flux, rel=1e-8)
    assert flows["hot"] == pytest.approx(-flux, rel=1e-8)


# -- Tables in time, and t in a stationary step ---------------------------------------------

RAMP = """\
schema_version: 1
name: {name}
geometry:
  space: 1d
  regions: [slab]
  boundaries: [left, right]
  source: {{primitive: interval, size: [1 cm], sides: {{left: xmin, right: xmax}}}}
mesh: {{max_size: 0.5 mm}}
materials:
  m:
    regions: slab
    properties:
      thermal_conductivity: 1 W/(m*K)
      density: 1000 kg/m^3
      heat_capacity: 1000 J/(kg*K)
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: left, temperature: 300 K}}
      - type: heat_flux
        boundaries: right
        heat_flux: {flux}
    initial: {{temperature: 300 K}}
studies:
  main:
    steps:
      - {{type: transient, span: {{end: 30 s, step: 1.5 s}}, scheme: {scheme}}}
      - {{type: stationary}}
"""

EQUIVALENT = {
    "linear": (
        "{table: {time: [0 s, 10 s, 20 s], value: [0 W/m^2, 1000 W/m^2, 400 W/m^2]}}",
        '{expression: "if(t < 10[s], 100[W/(m^2*s)]*t, '
        'max(1000[W/m^2] - 60[W/(m^2*s)]*(t - 10[s]), 400[W/m^2]))"}',
    ),
    "previous": (
        "{table: {time: [0 s, 10 s, 20 s], value: [0 W/m^2, 1000 W/m^2, 400 W/m^2]}, "
        "interpolation: previous}",
        '{expression: "if(t < 10[s], 0[W/m^2], if(t < 20[s], 1000[W/m^2], 400[W/m^2]))"}',
    ),
}


@pytest.mark.parametrize("scheme", ["backward_euler", "crank_nicolson"])
@pytest.mark.parametrize("interpolation", ["linear", "previous"])
def test_table_in_time_equals_the_equivalent_expression(
    interpolation: str,
    scheme: str,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    results = []
    for form, flux in zip(("table", "expression"), EQUIVALENT[interpolation], strict=True):
        name = f"ramp_{interpolation}_{scheme}_{form}"
        text = RAMP.format(name=name, flux=flux, scheme=scheme)
        report = run(write_model(name, text), shared_dir / "out")
        assert report.ok, [str(p) for p in report.problems]
        assert report.result is not None
        results.append(report.result)
    table, expression = results
    for a, b in zip(table.fields, expression.fields, strict=True):
        assert a.maximum == pytest.approx(b.maximum, rel=1e-12, abs=1e-9)
        assert a.minimum == pytest.approx(b.minimum, rel=1e-12, abs=1e-9)
    transient, stationary = table.fields
    assert transient.time == pytest.approx(30.0)
    assert transient.maximum > 300.0 + 1.0  # the flux heated the slab
    # The stationary step sees t = 30 s (end of the previous step): q = 400 W/m^2,
    # so T(L) = 300 K + q L / k.
    assert stationary.maximum == pytest.approx(300.0 + 400.0 * 0.01 / 1.0, rel=1e-12)


# -- Expressions that fold to a constant (ticket EXPRESSION_CONSTANT_FOLD) -------------------
# UFL simplifies 0 * x to zero, so "473.15[K] + 0[K/m]*x" is a number with no mesh, which
# dolfinx.fem.Expression refused ("Could not extract MPI communicator for Expression").

FOLDED = """\
schema_version: 1
name: {name}
geometry:
  space: 1d
  regions: [slab]
  boundaries: [left, right]
  source: {{primitive: interval, size: [1 cm], sides: {{left: xmin, right: xmax}}}}
mesh: {{max_size: 1 mm}}
materials:
  m:
    regions: slab
    properties:
      thermal_conductivity: 1 W/(m*K)
      density: 1000 kg/m^3
      heat_capacity: 1000 J/(kg*K)
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: left, temperature: {hot}}}
      - {{type: temperature, boundaries: right, temperature: {cold}}}
    initial: {{temperature: {start}}}
studies:
  main:
    steps:
      - {{type: transient, span: {{end: 20 s, step: 2 s}}}}
      - {{type: stationary}}
"""


def test_expressions_that_fold_to_a_constant_equal_the_constants(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    folded = {
        "hot": '{expression: "473.15[K] + 0[K/m]*x"}',
        "cold": '{expression: "293.15[K] + 0[K/s]*t"}',
        "start": '{expression: "0[K/m]*x + 293.15[K]"}',
    }
    plain = {"hot": "473.15 K", "cold": "293.15 K", "start": "293.15 K"}
    results = []
    for name, values in (("folded", folded), ("plain", plain)):
        report = run(write_model(name, FOLDED.format(name=name, **values)), shared_dir / name)
        assert report.ok, [str(p) for p in report.problems]
        assert report.result is not None
        results.append(report.result)
    for a, b in zip(*(r.fields for r in results), strict=True):
        assert a.maximum == pytest.approx(b.maximum, rel=1e-14)
        assert a.minimum == pytest.approx(b.minimum, rel=1e-14)
    transient, stationary = results[0].fields
    assert transient.maximum == pytest.approx(473.15, rel=1e-14)
    assert stationary.minimum == pytest.approx(293.15, rel=1e-14)


# -- Expressions in r on axisymmetric models ------------------------------------------------

CYLINDER = """\
schema_version: 1
name: cylinder_source
geometry:
  space: 2d_axisymmetric
  regions: [rod]
  boundaries: [surface]
  source: {primitive: rectangle, size: [1 cm, 1 cm], sides: {surface: xmax}}
mesh: {max_size: 0.25 mm}
materials:
  m: {regions: rod, properties: {thermal_conductivity: 1 W/(m*K)}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: surface, temperature: 300 K}
    sources:
      - {type: heat_source, regions: rod, power_density: {expression: "9[MW/m^3] * r / 1[cm]"}}
studies:
  main: {steps: [{type: stationary}]}
"""


def test_source_in_r_heats_a_rod_as_the_radial_solution(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    # (1/r) d/dr (r k dT/dr) = -Q0 r / R gives T(r) = T_s + Q0 (R^3 - r^3) / (9 k R).
    q0, radius, k = 9e6, 0.01, 1.0
    centre = 300.0 + q0 * radius**2 / (9 * k)
    report = run(write_model("cylinder_source", CYLINDER), shared_dir / "out")
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    [field] = report.result.fields
    print(f"rod with Q(r): centre {field.maximum!r} K, exact {centre!r} K")
    assert field.maximum == pytest.approx(centre, rel=1e-4)
    # All the heat generated, integral of Q0 r / R * 2 pi r dr dz = 2 pi Q0 R^2 H / 3, leaves;
    # the consistent flow closes the balance exactly (the flow from the P1 gradient was
    # first order: about h / R = 2.5 % low here).
    flows = {q.boundary: q.value for q in report.result.boundary_quantities}
    assert flows["surface"] == pytest.approx(2 * math.pi * q0 * radius**3 / 3, rel=1e-9)


# -- The heated_plate example ---------------------------------------------------------------


def test_heated_plate_example_matches_the_closed_form_solution(shared_dir: Path) -> None:
    width, thickness, k, t0, q0, q1 = 0.1, 0.02, 20.0, 293.15, 20e3, 10e3
    bump = q1 * width / (k * math.pi) * math.tanh(math.pi * thickness / width)
    hottest = t0 + q0 * thickness / k + bump
    report = run(EXAMPLES / "heated_plate" / "model.yaml", shared_dir / "plate")
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    [field] = report.result.fields
    flows = {q.boundary: q.value for q in report.result.boundary_quantities}
    print(f"heated_plate: T_max {field.maximum!r} K (exact {hottest!r}), flows {flows}")
    assert field.minimum == pytest.approx(t0, abs=1e-9)
    assert field.maximum == pytest.approx(hottest, abs=1e-2)
    # Consistent flows: the prescribed flux in, and the same out (energy balance).
    assert flows["cooled_face"] == pytest.approx(q0 * width, rel=1e-9)
    assert flows["heated_face"] == pytest.approx(-q0 * width, rel=1e-9)


def test_an_external_temperature_that_reads_the_temperature(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """With T_ext = (T + 400 K)/2, h (T_ext - T) is h/2 (400 K - T): Newton's start stopped it."""
    path = write_model(
        "external",
        """\
schema_version: 1
name: external
geometry:
  space: 1d
  regions: [bar]
  boundaries: [left, right]
  source: {primitive: interval, size: [1 m], sides: {left: xmin, right: xmax}}
mesh: {max_size: 0.5 m}
materials:
  m: {regions: bar, properties: {thermal_conductivity: 2 W/(m*K)}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: left, temperature: 300 K}
      - type: convection
        boundaries: right
        heat_transfer_coefficient: 4 W/(m^2*K)
        external_temperature: {expression: "0.5*temperature + 200[K]"}
studies: {main: {steps: [{type: stationary}]}}
""",
    )
    report = run(path, shared_dir / "out")
    assert not report.problems
    assert report.result.fields[0].maximum == pytest.approx(350)  # 2 (T - 300) = 4/2 (400 - T)
