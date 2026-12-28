"""Diffusivity that depends on the concentration or on the temperature (CLAUDE.md, rule 6).

- Kirchhoff transform in 1D: with D(c) = D0 (1 + b c) between two fixed
  concentrations, phi(c) = D0 (c + b c^2 / 2) is linear in x, so
  c(x) = (sqrt(1 + 2 b phi(x) / D0) - 1) / b and the molar flow is
  (phi(c0) - phi(cL)) / L. P1 is exact at the nodes (D(u_h) u_h' integrates
  phi exactly when D is linear in c). D given as an expression (source
  ``diffusion``) and as a material table; a long transient reaches it too.
- D(c) with a strong advection: Newton's method finds the upwind solution.
- D(T) read from a heat transfer physics solved in a previous step: a linear
  temperature profile and D linear in T give D = D0 (1 + 2 x / L), so
  c(x) = c0 - (c0 - cL) ln(1 + 2 x / L) / ln 3. As a material table in
  temperature and as an expression of ``temperature``.
- MMS in plane 2D with D(c) (Newton's method), Galerkin and SUPG: L2 rates
  P1 -> 2, P2 -> 3.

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
C0, CL, D0, B = 2.0, 0.5, 1.0, 0.5  # mol/m^3, mol/m^3, m^2/s, m^3/mol
XS = [0.0, 0.25, 0.5, 0.75, 1.0]

KIRCHHOFF = """\
schema_version: 1
name: {name}
geometry:
  space: 1d
  regions: [bar]
  boundaries: [left, right]
  source: {{primitive: interval, size: [1 m], sides: {{left: xmin, right: xmax}}}}
mesh: {{max_size: 0.05 m}}
materials:
  m: {{regions: bar, properties: {{diffusivity: {material}}}}}
physics:
  species:
    type: species_transport
    boundary_conditions:
      - {{type: concentration, boundaries: left, concentration: 2 mol/m^3}}
      - {{type: concentration, boundaries: right, concentration: 0.5 mol/m^3}}
{sources}
    initial: {{concentration: 0.5 mol/m^3}}
studies:
  main: {{steps: [{step}]}}
probes: {{{probes}}}
"""

LINEAR_TABLE = "{table: {concentration: [0 mol/m^3, 4 mol/m^3], value: [1 m^2/s, 3 m^2/s]}}"
LINEAR_EXPRESSION = (
    '{type: diffusion, diffusivity: {expression: "1[m^2/s]*(1 + 0.5[m^3/mol]*concentration)"}}'
)


def _phi(c: float) -> float:
    """Kirchhoff potential of D(c) = D0 (1 + b c), in mol/(m*s)."""
    return D0 * (c + B * c * c / 2)


def _kirchhoff(x: float) -> float:
    phi = _phi(C0) + (_phi(CL) - _phi(C0)) * x
    return (math.sqrt(1 + 2 * B * phi / D0) - 1) / B


def _probes(xs: list[float]) -> str:
    return ", ".join(f"p{i}: {{point: [{x} m]}}" for i, x in enumerate(xs))


def _last_values(rows: list[dict[str, str]]) -> list[float]:
    last = max(float(r.get("time [s]", 0.0) or 0.0) for r in rows)
    chosen = [r for r in rows if float(r.get("time [s]", 0.0) or 0.0) == last]
    chosen.sort(key=lambda r: int(r["probe"][1:]))
    return [float(r[COLUMN]) for r in chosen]


def _run(path: Path, out: Path) -> dict[str, float]:
    report = run(path, out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    return {
        q.boundary: q.value
        for q in report.result.boundary_quantities
        if (q.physics, q.name) == ("species", "molar_flow")
    }


@pytest.mark.parametrize(
    ("given", "step", "rel"),
    [
        ("expression", "{type: stationary}", 1e-10),
        ("table", "{type: stationary}", 1e-10),
        ("expression", "{type: transient, span: {end: 10 s, step: 0.5 s}}", 1e-7),
    ],
)
def test_concentration_dependent_diffusivity_matches_kirchhoff(
    given: str,
    step: str,
    rel: float,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    name = f"kirchhoff_{given}_{'transient' if 'transient' in step else 'stationary'}"
    sources = f"    sources:\n      - {LINEAR_EXPRESSION}" if given == "expression" else ""
    material = "0.1 m^2/s" if given == "expression" else LINEAR_TABLE
    text = KIRCHHOFF.format(
        name=name, material=material, sources=sources, step=step, probes=_probes(XS)
    )
    out = shared_dir / name
    flows = _run(write_model(name, text), out)
    values = _last_values(probe_rows(out / "main_species_probes.csv"))
    exact = [_kirchhoff(x) for x in XS]
    flow = _phi(C0) - _phi(CL)
    print(f"Kirchhoff D(c) {given}: c {values} exact {exact}; flow {flows}, exact {flow}")
    assert values == pytest.approx(exact, rel=rel)
    assert flows["right"] == pytest.approx(flow, rel=max(rel, 1e-8))
    assert flows["left"] == pytest.approx(-flow, rel=max(rel, 1e-8))  # Newton tolerance


THERMAL = """\
schema_version: 1
name: {name}
geometry:
  space: 1d
  regions: [bar]
  boundaries: [left, right]
  source: {{primitive: interval, size: [1 m], sides: {{left: xmin, right: xmax}}}}
mesh: {{max_size: 0.02 m}}
materials:
  m:
    regions: bar
    properties:
      thermal_conductivity: 10 W/(m*K)
      diffusivity: {material}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: left, temperature: 300 K}}
      - {{type: temperature, boundaries: right, temperature: 400 K}}
  species:
    type: species_transport
    discretization: {{degree: 2}}
    boundary_conditions:
      - {{type: concentration, boundaries: left, concentration: 2 mol/m^3}}
      - {{type: concentration, boundaries: right, concentration: 0.5 mol/m^3}}
{sources}
studies:
  main:
    steps:
      - {{type: stationary, physics: [heat]}}
      - {{type: stationary, physics: [species]}}
probes: {{{probes}}}
"""


def test_a_carried_species_that_hardly_diffuses(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    """D(c) at a cell Péclet number above 10^4, where the derivative of tau was not a number.

    The inlet's concentration reaches the last cell, whose layer no mesh of this size resolves.
    """
    slow = LINEAR_EXPRESSION.replace("1[m^2/s]", "1e-3[m^2/s]")
    sources = f"    sources: [{slow}, {{type: advection, velocity_x: 1 km/s}}]"
    text = KIRCHHOFF.format(
        name="carried",
        material="1e-3 m^2/s",
        sources=sources,
        step="{type: stationary}",
        probes=_probes(XS),
    )
    flows = _run(write_model("carried", text), shared_dir / "carried")
    values = _last_values(probe_rows(shared_dir / "carried" / "main_species_probes.csv"))
    print(f"carried D(c): c {values}, flow {flows}")
    assert values == pytest.approx([C0, C0, C0, C0, CL], rel=1e-3)


@pytest.mark.parametrize("given", ["table", "expression"])
def test_temperature_dependent_diffusivity_from_a_heat_physics(
    given: str,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    name = f"thermal_{given}"
    if given == "table":
        material = "{table: {temperature: [300 K, 400 K], value: [1 m^2/s, 3 m^2/s]}}"
        sources = ""
    else:
        material = "0.1 m^2/s"
        expression = "1[m^2/s] + 0.02[m^2/(s*K)]*(temperature - 300[K])"
        source = f'{{type: diffusion, diffusivity: {{expression: "{expression}"}}}}'
        sources = f"    sources:\n      - {source}"
    text = THERMAL.format(name=name, material=material, sources=sources, probes=_probes(XS))
    out = shared_dir / name
    flows = _run(write_model(name, text), out)
    values = _last_values(probe_rows(out / "main_step2_species_probes.csv"))
    exact = [C0 - (C0 - CL) * math.log(1 + 2 * x) / math.log(3) for x in XS]
    flow = 2 * (C0 - CL) / math.log(3)  # -D c' = D0 (C0 - CL) * 2 / ln 3, uniform
    print(f"D(T) {given}: c {values} exact {exact}; flow {flows}, exact {flow}")
    assert values == pytest.approx(exact, rel=1e-6)
    assert flows["right"] == pytest.approx(flow, rel=1e-6)


MMS = """\
schema_version: 1
name: mms_dc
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
  m: {{regions: body, properties: {{diffusivity: 1 m^2/s}}}}
physics:
  species:
    type: species_transport
    boundary_conditions:
      - {{type: concentration, boundaries: fixed, concentration: 2 mol/m^3}}
    sources:
      - type: diffusion
        diffusivity: {{expression: "0.1[m^2/s]*(1 + 0.5[m^6/mol^2]*concentration^2)"}}
      - type: advection
        velocity_x: 1 m/s
        velocity_y: 0.5 m/s
        streamline_stabilization: {supg}
      - {{type: reaction, rate_constant: 2 1/s}}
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
    d = 0.1 * (1 + 0.5 * exact**2)
    velocity = ufl.as_vector([1.0, 0.5])
    production = ufl.dot(velocity, ufl.grad(exact)) - ufl.div(d * ufl.grad(exact)) + 2 * exact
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
    prefix = f"species_dc{degree}_"
    NewtonSolver(residual, u, [fem.dirichletbc(boundary, dofs)], options, prefix).solve()

    dx = ufl.dx(domain=context.mesh, metadata={"quadrature_degree": 2 * degree + 4})
    local = fem.assemble_scalar(fem.form((u - exact) ** 2 * dx))
    error = float(np.sqrt(context.mesh.comm.allreduce(local, op=MPI.SUM)))
    return error, forms.space.dofmap.index_map.size_global


@pytest.mark.parametrize("supg", [0, 1])
@pytest.mark.parametrize("degree", [1, 2])
def test_l2_convergence_rate_with_concentration_dependent_diffusivity(
    degree: int, supg: int, write_model: Callable[[str, str], Path]
) -> None:
    import numpy as np

    divisions = (12, 24, 48)
    errors, unknowns = [], []
    for n in divisions:
        path = write_model(f"dc_{degree}_{supg}_{n}", MMS.format(max_size=1 / n, supg=supg))
        error, dofs = _mms_error(path, degree)
        errors.append(error)
        unknowns.append(dofs)
    rate = np.polyfit(np.log(1 / np.array(divisions)), np.log(errors), 1)[0]
    print(f"MMS D(c) P{degree} SUPG {supg}: L2 rate {rate:.2f}, errors {errors}, N {unknowns}")
    assert rate == pytest.approx(degree + 1, abs=0.2), (rate, errors, unknowns)
