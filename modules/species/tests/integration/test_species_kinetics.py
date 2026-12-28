"""Nonlinear kinetics of one species: power law, Michaelis-Menten, Arrhenius (rule 6).

- Batch (0D: a closed bar with a uniform start, no flux): second order,
  c = c0 / (1 + k c0 t); Michaelis-Menten, K_M ln(c0 / c) + c0 - c = V_max t
  (solved for c by Newton's method in the test); first order with Arrhenius'
  law at a constant temperature, and at the temperature of a heat transfer
  physics solved in a first step, c = c0 exp(-k f t) with
  f = exp(-E_a/R (1/T - 1/T_ref)).
- Steady Michaelis-Menten slab, fixed concentration at one face and
  impermeable at the other, D c'' = V c / (K + c), against a 1D finite
  difference reference (Newton, Richardson-extrapolated to O(h^4)), and its
  inflow against the first integral D c'(0) = sqrt(2 D V [c0 - cL - K ln((K + c0) / (K + cL))]).
- MMS in plane 2D with a second-order and a Michaelis-Menten consumption (with
  advection, Galerkin and SUPG): L2 rates P1 -> 2, P2 -> 3.
- A production switched on by a steep step of the concentration, D c'' = -R.

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.domain.shared import Identifier
from omphys.domain.study import SolverSettings, Stationary
from omphys.infrastructure.fenicsx import FenicsxContext
from omphys.infrastructure.gmsh.primitives import GmshPrimitiveMesher
from omphys.interfaces.api import run, validate
from omphys_species.infrastructure.fenicsx import SpeciesFenicsxFormulation

pytestmark = pytest.mark.integration

COLUMN = "concentration [mol/m**3]"
R_GAS = 8.314462618  # J/(mol*K)

BATCH = """\
schema_version: 1
name: {name}
geometry:
  space: 1d
  regions: [bar]
  boundaries: [left, right]
  source: {{primitive: interval, size: [1 m], sides: {{left: xmin, right: xmax}}}}
mesh: {{max_size: 0.25 m}}
materials:
  m:
    regions: bar
    properties: {{diffusivity: 1e-3 m^2/s, thermal_conductivity: 1 W/(m*K)}}
physics:
{heat}
  species:
    type: species_transport
    sources:
      - {source}
    initial: {{concentration: 2 mol/m^3}}
studies:
  main:
    steps:
{steps}
probes: {{p0: {{point: [0.5 m]}}}}
"""

HEAT = """\
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: [left, right], temperature: 350 K}"""

TRANSIENT = "{type: transient, span: {end: 2 s, step: 0.002 s}, scheme: crank_nicolson%s}"


def _batch(name: str, source: str, *, heat: bool = False) -> str:
    if heat:
        steps = (
            "      - {type: stationary, physics: [heat]}\n"
            f"      - {TRANSIENT % ', physics: [species]'}"
        )
    else:
        steps = f"      - {TRANSIENT % ''}"
    return BATCH.format(name=name, heat=HEAT if heat else "", source=source, steps=steps)


def _final(rows: list[dict[str, str]]) -> tuple[float, float]:
    """(time, concentration) of the last probe row."""
    last = max(rows, key=lambda r: float(r["time [s]"]))
    return float(last["time [s]"]), float(last[COLUMN])


def _michaelis_menten_batch(c0: float, v_max: float, k_m: float, t: float) -> float:
    """c(t) from K ln(c0/c) + c0 - c = V t, by Newton's method."""
    c = c0
    for _ in range(100):
        g = k_m * math.log(c0 / c) + c0 - c - v_max * t
        c -= g / (-k_m / c - 1)
    return c


ARRHENIUS = "activation_energy: 50 kJ/mol, reference_temperature: 300 K"
FACTOR = math.exp(-50e3 / R_GAS * (1 / 350 - 1 / 300))


@pytest.mark.parametrize(
    ("case", "source", "heat"),
    [
        ("second_order", "{type: power_law_reaction, rate_constant: 0.5 1/s, order: 2}", False),
        (
            "michaelis_menten",
            "{type: michaelis_menten, maximum_rate: 1 mol/(m^3*s), "
            "michaelis_constant: 0.5 mol/m^3}",
            False,
        ),
        (
            "arrhenius_constant",
            "{type: power_law_reaction, rate_constant: 0.1 1/s, order: 1, "
            f"{ARRHENIUS}, temperature: 350 K}}",
            False,
        ),
        (
            "arrhenius_field",
            "{type: power_law_reaction, rate_constant: 0.1 1/s, order: 1, "
            f'{ARRHENIUS}, temperature: {{expression: "temperature"}}}}',
            True,
        ),
    ],
)
def test_batch_reactor(
    case: str,
    source: str,
    heat: bool,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    out = shared_dir / case
    report = run(write_model(case, _batch(case, source, heat=heat)), out)
    assert report.ok, [str(p) for p in report.problems]
    stem = "main_step2_species" if heat else "main_species"
    t, c = _final(probe_rows(out / f"{stem}_probes.csv"))
    c0 = 2.0
    if case == "second_order":
        exact = c0 / (1 + 0.5 * c0 * t)
    elif case == "michaelis_menten":
        exact = _michaelis_menten_batch(c0, 1.0, 0.5, t)
    else:
        exact = c0 * math.exp(-0.1 * FACTOR * t)
    print(f"batch {case}: t {t} c {c!r} exact {exact!r} rel {abs(c / exact - 1):.1e}")
    assert c == pytest.approx(exact, rel=1e-5)


SLAB = """\
schema_version: 1
name: mm_slab
geometry:
  space: 1d
  regions: [slab]
  boundaries: [fed, closed]
  source: {{primitive: interval, size: [1 m], sides: {{fed: xmin, closed: xmax}}}}
mesh: {{max_size: 0.01 m}}
materials:
  m: {{regions: slab, properties: {{diffusivity: 0.1 m^2/s}}}}
physics:
  species:
    type: species_transport
    discretization: {{degree: 2}}
    boundary_conditions:
      - {{type: concentration, boundaries: fed, concentration: 1 mol/m^3}}
    sources:
      - {{type: michaelis_menten, maximum_rate: 0.5 mol/(m^3*s), michaelis_constant: 0.2 mol/m^3}}
studies:
  main: {{steps: [{{type: stationary}}]}}
probes: {{{probes}}}
"""
SLAB_D, SLAB_V, SLAB_K, SLAB_C0, SLAB_L = 0.1, 0.5, 0.2, 1.0, 1.0  # Thiele L^2 V / (D K) = 25


def _slab_reference(n: int) -> Any:
    """c on n + 1 uniform nodes: second-order finite differences, Newton's method."""
    import numpy as np

    h = SLAB_L / n
    c = np.full(n + 1, SLAB_C0)
    for _ in range(50):
        positive = np.maximum(c, 0.0)  # as the formulation: no reaction below zero
        r = SLAB_V * positive / (SLAB_K + positive)
        dr = np.where(c > 0, SLAB_V * SLAB_K / (SLAB_K + positive) ** 2, 0.0)
        lower = np.full(n + 1, SLAB_D / h**2)
        upper = np.full(n + 1, SLAB_D / h**2)
        diag = -2 * SLAB_D / h**2 - dr
        res = np.empty(n + 1)
        res[1:-1] = SLAB_D * (c[:-2] - 2 * c[1:-1] + c[2:]) / h**2 - r[1:-1]
        res[-1] = SLAB_D * (2 * c[-2] - 2 * c[-1]) / h**2 - r[-1]  # ghost node, c' = 0
        lower[-1] = 2 * SLAB_D / h**2
        res[0], diag[0], upper[0] = 0.0, 1.0, 0.0  # Dirichlet
        # Thomas algorithm on rows 0..n: lower[i] c[i-1] + diag[i] c[i] + upper[i] c[i+1]
        a, b, d = lower.copy(), diag.copy(), -res
        cp, dp = np.empty(n + 1), np.empty(n + 1)
        cp[0], dp[0] = upper[0] / b[0], d[0] / b[0]
        for i in range(1, n + 1):
            m = b[i] - a[i] * cp[i - 1]
            cp[i] = upper[i] / m if i < n else 0.0
            dp[i] = (d[i] - a[i] * dp[i - 1]) / m
        step = np.empty(n + 1)
        step[-1] = dp[-1]
        for i in range(n - 1, -1, -1):
            step[i] = dp[i] - cp[i] * step[i + 1]
        c = c + step
        if np.max(np.abs(step)) < 1e-15:
            break
    return c


def test_michaelis_menten_slab_against_a_1d_reference(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    import numpy as np

    xs = [0.25, 0.5, 0.75, 1.0]
    coarse, fine = _slab_reference(4000), _slab_reference(8000)
    reference = (4 * fine[::2] - coarse) / 3  # Richardson: O(h^4)
    nodes = [round(x / SLAB_L * 4000) for x in xs]
    expected = [float(reference[i]) for i in nodes]
    entries = ", ".join(f"p{i}: {{point: [{x} m]}}" for i, x in enumerate(xs))
    out = shared_dir / "mm_slab"
    report = run(write_model("mm_slab", SLAB.format(probes=entries)), out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    rows = sorted(probe_rows(out / "main_species_probes.csv"), key=lambda r: int(r["probe"][1:]))
    values = [float(r[COLUMN]) for r in rows]
    c_l = expected[-1]
    g = SLAB_C0 - c_l - SLAB_K * math.log((SLAB_K + SLAB_C0) / (SLAB_K + c_l))
    inflow = math.sqrt(2 * SLAB_D * SLAB_V * g)
    [flow] = [q.value for q in report.result.boundary_quantities if q.boundary == "fed"]
    print(
        f"MM slab: c {values} reference {expected}; inflow {-flow!r} first integral {inflow!r}; "
        f"FD change {np.max(np.abs(fine[::2] - coarse)):.1e}"
    )
    assert values == pytest.approx(expected, rel=1e-7)
    assert -flow == pytest.approx(inflow, rel=1e-6)


SWITCHED = """\
schema_version: 1
name: switched
geometry:
  space: 1d
  regions: [bar]
  boundaries: [left, right]
  source: {primitive: interval, size: [1 m], sides: {left: xmin, right: xmax}}
mesh: {max_size: 0.1 m}
materials:
  m: {regions: bar, properties: {diffusivity: 1 m^2/s}}
physics:
  species:
    type: species_transport
    sources:
      - type: species_source
        production_rate: {expression: "1[mol/(m^3*s)]*tanh(concentration/1e-3[mol/m^3])"}
    boundary_conditions:
      - {type: concentration, boundaries: left, concentration: 2 mol/m^3}
      - {type: concentration, boundaries: right, concentration: 1 mol/m^3}
studies:
  main: {steps: [{type: stationary}]}
"""


def test_a_production_switched_on_by_a_steep_step(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """``tanh`` of 1000 to 2000: its derivative was not a number and Newton's method stopped."""
    report = run(write_model("switched", SWITCHED), shared_dir / "switched")
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    flows = {
        q.boundary: q.value for q in report.result.boundary_quantities if q.name == "molar_flow"
    }
    # c = 2 - x + x (1 - x) / 2: what leaves is -D c' at x = 1 and D c' at x = 0
    assert flows == pytest.approx({"left": -0.5, "right": 1.5}, rel=1e-8)


MMS = """\
schema_version: 1
name: mms_kinetics
geometry:
  space: 2d
  regions: [body]
  boundaries: [fixed]
  source:
    primitive: rectangle
    size: [1 m, 1 m]
    sides: {{fixed: [xmin, xmax, ymin, ymax]}}
mesh: {{max_size: {max_size} m}}
materials:
  m: {{regions: body, properties: {{diffusivity: 0.1 m^2/s}}}}
physics:
  species:
    type: species_transport
    boundary_conditions:
      - {{type: concentration, boundaries: fixed, concentration: 2 mol/m^3}}
    sources:
      - type: advection
        velocity_x: 1 m/s
        velocity_y: 0.5 m/s
        streamline_stabilization: {supg}
      - {{type: power_law_reaction, rate_constant: 0.5 1/s, order: 2}}
      - {{type: michaelis_menten, maximum_rate: 3 mol/(m^3*s), michaelis_constant: 0.5 mol/m^3}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""


def _mms_error(path: Path, degree: int) -> tuple[float, int]:
    import numpy as np
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    from omphys.infrastructure.fenicsx.backend import petsc_options
    from omphys.infrastructure.fenicsx.nonlinear import NewtonSolver, newton_options

    report = validate(path)
    assert report.model is not None and report.document is not None, report.problems
    model = report.model
    mesh = GmshPrimitiveMesher().mesh(model, report.document.geometry.source, path.parent)
    setup = model.physics[0]
    step = model.studies[0].steps[0]
    assert isinstance(step, Stationary)
    context = FenicsxContext(model, mesh, setup, step)
    formulation = SpeciesFenicsxFormulation(degree)
    forms = formulation.stationary(context, setup)
    u = fem.Function(forms.space)
    terms = formulation.nonlinear(context, setup, u)
    assert terms is not None

    x = ufl.SpatialCoordinate(context.mesh)
    exact: Any = 2 + ufl.sin(ufl.pi * x[0]) * ufl.sin(ufl.pi * x[1]) + x[0] ** 2
    velocity = ufl.as_vector([1.0, 0.5])
    rate = 0.5 * exact**2 + 3 * exact / (0.5 + exact)
    production = ufl.dot(velocity, ufl.grad(exact)) - 0.1 * ufl.div(ufl.grad(exact)) + rate
    v = ufl.TestFunction(forms.space)
    test = formulation.streamline_test(context, setup, v)
    weight = v if test is None else v + test
    rhs = forms.L + production * weight * context.dx()
    residual = ufl.action(forms.a, u) - rhs + terms.form

    boundary = fem.Function(forms.space)
    boundary.interpolate(fem.Expression(exact, forms.space.element.interpolation_points))
    dofs = context.boundary_dofs(forms.space, [Identifier("fixed")])
    u.x.array[:] = terms.guess
    settings = SolverSettings(relative_tolerance=1e-12, absolute_tolerance=1e-12)
    options = newton_options(settings, petsc_options(settings))
    prefix = f"species_kinetics{degree}_"
    NewtonSolver(residual, u, [fem.dirichletbc(boundary, dofs)], options, prefix).solve()

    dx = ufl.dx(domain=context.mesh, metadata={"quadrature_degree": 2 * degree + 4})
    local = fem.assemble_scalar(fem.form((u - exact) ** 2 * dx))
    error = float(np.sqrt(context.mesh.comm.allreduce(local, op=MPI.SUM)))
    return error, forms.space.dofmap.index_map.size_global


@pytest.mark.parametrize("supg", [0, 1])
@pytest.mark.parametrize("degree", [1, 2])
def test_l2_convergence_rate_with_nonlinear_kinetics(
    degree: int, supg: int, write_model: Callable[[str, str], Path]
) -> None:
    import numpy as np

    divisions = (12, 24, 48)
    errors, unknowns = [], []
    for n in divisions:
        name = f"kinetics_{degree}_{supg}_{n}"
        error, dofs = _mms_error(write_model(name, MMS.format(max_size=1 / n, supg=supg)), degree)
        errors.append(error)
        unknowns.append(dofs)
    rate = np.polyfit(np.log(1 / np.array(divisions)), np.log(errors), 1)[0]
    print(f"MMS kinetics P{degree} SUPG {supg}: rate {rate:.2f}, errors {errors}, N {unknowns}")
    assert rate == pytest.approx(degree + 1, abs=0.2), (rate, errors, unknowns)


def test_incomplete_arrhenius_parameters_are_reported(
    write_model: Callable[[str, str], Path],
) -> None:
    source = "{type: power_law_reaction, rate_constant: 0.1 1/s, order: 1, temperature: 350 K}"
    report = validate(write_model("incomplete", _batch("incomplete", source)))
    assert not report.ok
    assert any(
        "missing activation_energy, reference_temperature" in str(p) for p in report.problems
    )
