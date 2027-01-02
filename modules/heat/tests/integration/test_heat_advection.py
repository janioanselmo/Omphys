"""Heat carried by a given velocity, with SUPG (ADR 0040; CLAUDE.md, rule 6).

- **MMS in space:** the forms come from the formulation (conduction and advection
  by a velocity given as an expression, from the model file); the test adds the
  manufactured source, tested with ``v`` plus the SUPG perturbation when SUPG is
  on (so the method stays consistent), the inward heat flux on one boundary and
  the Dirichlet data, in UFL. Expected L2 rates p + 1: P1 -> 2, P2 -> 3, in plane
  2D, 3D and 2d_axisymmetric, with SUPG (on by default) and without it, at
  moderate cell Péclet numbers.
- **MMS in time:** the backend's time integration (``integrate``) with the
  formulation's forms and mass (with the SUPG term when on) and a manufactured
  source in time, P2 in 1D; backward Euler -> 1, Crank-Nicolson -> 2.
- **MMS in space of a transient step**, plane 2D and 2d_axisymmetric, with the
  velocity and the SUPG mass: the solution is linear in time, which both schemes
  integrate exactly, so the error is that of the space discretisation.
- **Quadrature of the SUPG terms:** they share one degree, that of the documented
  rule, with the other volume terms, and the solution differs from the one with a
  degree 30 rule by a small fraction of the discretisation error, also where the
  velocity goes through zero (rotation, Poiseuille) and at cell Péclet numbers in
  the hundreds.
- **Analytic, 1D boundary layer:** steady advection-conduction between two fixed
  temperatures, T = (1 - e^(Pe (x - 1))) / (1 - e^(-Pe)) with Pe = rho c_p u L / k;
  Galerkin at a low cell Péclet number, SUPG exact at the nodes at a high one.
- **Energy balance:** a channel with a Poiseuille velocity, a fixed inlet
  temperature, a free outlet, insulated walls and a uniform source: the heat
  generated equals the sum over the boundaries of ``heat_flow`` plus
  ``enthalpy_flow`` to 1e-8 (the discrete balance is exact), and the plug-flow
  balance rho c_p Q (T_out - T_in) = P holds for the mixing-cup temperatures.
- **Conductivity of the temperature or of the time**, without SUPG: two bars with a
  known solution, at the rate of P1 elements (2) at the nodes.
- A velocity that depends on time goes through Newton's method and gives the same
  solution; SUPG with it in a transient step is refused when asked for.

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import csv
import itertools
import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.domain.shared import Identifier
from omphys.domain.study import Stationary, Transient
from omphys.infrastructure.fenicsx import FenicsxContext, integrate
from omphys.infrastructure.gmsh.primitives import GmshPrimitiveMesher
from omphys.interfaces.api import run, validate
from omphys_heat.infrastructure.fenicsx import HeatFenicsxFormulation

pytestmark = pytest.mark.integration

RHO, CP, K = 2.0, 3.0, 1.2  # kg/m^3, J/(kg*K), W/(m*K): alpha = 0.2 m^2/s

MODEL = """\
schema_version: 1
name: mms
geometry:
  space: {space}
  regions: [body]
  boundaries: [fixed, fed]
  source:
    primitive: {primitive}
    size: {size}
    sides: {{fixed: {fixed}, fed: xmax}}
mesh: {{max_size: {max_size} m}}
materials:
  m:
    regions: body
    properties:
      thermal_conductivity: 1.2 W/(m*K)
      density: 2 kg/m^3
      heat_capacity: 3 J/(kg*K)
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: fixed, temperature: 0 K}}
      - {{type: heat_flux, boundaries: fed, heat_flux: 0 W/m^2}}
    sources:
      - {{type: advection, {velocity}{supg}}}
studies:
  main: {{steps: [{step}]}}
"""

CASES = {  # primitive, size, sides held fixed, velocity, mesh divisions
    "2d": (
        "rectangle",
        "[1 m, 1 m]",
        "[xmin, ymin, ymax]",
        'velocity_x: {expression: "1[m/s] + 0.5[1/s]*x"}, velocity_y: 0.5 m/s',
        (12, 24, 48),
    ),
    "3d": (
        "box",
        "[1 m, 1 m, 1 m]",
        "[xmin, ymin, ymax, zmin, zmax]",
        "velocity_x: 1 m/s, velocity_y: 0.5 m/s, velocity_z: -0.25 m/s",
        (4, 8, 16),
    ),
    "2d_axisymmetric": (
        "rectangle",
        "[1 m, 1 m]",
        "[ymin, ymax]",
        'velocity_r: {expression: "0.5[1/s]*r"}, velocity_z: 1 m/s',
        (12, 24, 48),
    ),
}


def _stabilization(supg: str) -> str:
    """The ``streamline_stabilization`` entry of the advection source ("default": none)."""
    return "" if supg == "default" else f", streamline_stabilization: {supg}"


def _exact(space: str, x: Any) -> Any:
    """Manufactured temperature, in K."""
    import ufl

    if space == "2d_axisymmetric":  # zero on z = 0 and 1, dT/dr = 0 on the axis
        r, z = x[0], x[1]
        value: Any = ufl.sin(ufl.pi * z) * (5 * ufl.cos(ufl.pi * r / 2) + 3 * r**2)
    elif space == "3d":
        value = 2 + ufl.sin(ufl.pi * x[0]) * ufl.cos(x[1]) * ufl.exp(x[2]) + x[0] ** 2
    else:
        value = 2 + 5 * ufl.sin(ufl.pi * x[0]) * ufl.sin(ufl.pi * x[1]) + 3 * x[0] ** 2
    return value


def _velocity(space: str, x: Any) -> Any:
    """The velocity of :data:`CASES`, in m/s."""
    import ufl

    if space == "2d_axisymmetric":
        return ufl.as_vector([0.5 * x[0], 1.0])
    if space == "3d":
        return ufl.as_vector([1.0, 0.5, -0.25])
    return ufl.as_vector([1 + 0.5 * x[0], 0.5])


def _setup(path: Path) -> tuple[Any, Any, Any]:
    """Validate, mesh and build the context of a model file."""
    report = validate(path)
    assert report.model is not None and report.document is not None, report.problems
    model = report.model
    mesh = GmshPrimitiveMesher().mesh(model, report.document.geometry.source, path.parent)
    setup = model.physics[0]
    step = model.studies[0].steps[0]
    return FenicsxContext(model, mesh, setup, step), setup, step


def _model(space: str, n: int, supg: str, step: str = "{type: stationary}") -> str:
    primitive, size, fixed, velocity, _ = CASES[space]
    return MODEL.format(
        space=space,
        primitive=primitive,
        size=size,
        fixed=fixed,
        max_size=1.0 / n,
        velocity=velocity,
        supg=_stabilization(supg),
        step=step,
    )


def _residual_source(context: Any, exact: Any, u: Any, x: Any) -> Any:
    """Q = rho c_p u . grad T - div(k grad T) (cylindrical on axisymmetric models), in W/m^3."""
    import ufl

    grad = ufl.grad(exact)
    source = RHO * CP * ufl.dot(u, grad) - ufl.div(K * grad)
    if context.axisymmetric:
        source = source - K * grad[0] / x[0]
    return source


def _l2(context: Any, uh: Any, exact: Any, degree: int) -> float:
    import numpy as np
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    domain = context.mesh
    r = ufl.SpatialCoordinate(domain)[0] if context.axisymmetric else 1
    dx = ufl.dx(domain=domain, metadata={"quadrature_degree": 2 * degree + 4})
    local = fem.assemble_scalar(fem.form((uh - exact) ** 2 * r * dx))
    return float(np.sqrt(domain.comm.allreduce(local, op=MPI.SUM)))


def _l2_error(path: Path, space: str, degree: int) -> tuple[float, int, list[str]]:
    """Solve on the mesh of ``path``; return the L2 error, the unknowns and the notes."""
    import ufl
    from dolfinx import fem
    from dolfinx.fem.petsc import LinearProblem

    context, setup, step = _setup(path)
    assert isinstance(step, Stationary)
    formulation = HeatFenicsxFormulation(degree)
    forms = formulation.stationary(context, setup)
    assert formulation.nonlinear(context, setup, fem.Function(forms.space)) is None

    domain = context.mesh
    x = ufl.SpatialCoordinate(domain)
    exact, u = _exact(space, x), _velocity(space, x)
    v = ufl.TestFunction(forms.space)
    test = formulation.streamline_test(context, setup, v)
    weight = v if test is None else v + test
    inward = ufl.dot(K * ufl.grad(exact), ufl.FacetNormal(domain))
    rhs = forms.L + _residual_source(context, exact, u, x) * weight * context.dx()
    rhs = rhs + inward * v * context.ds([Identifier("fed")])

    boundary = fem.Function(forms.space)
    boundary.interpolate(fem.Expression(exact, forms.space.element.interpolation_points))
    dofs = context.boundary_dofs(forms.space, [Identifier("fixed")])
    problem = LinearProblem(
        forms.a,
        rhs,
        bcs=[fem.dirichletbc(boundary, dofs)],
        petsc_options={"ksp_type": "preonly", "pc_type": "lu"},
        petsc_options_prefix=f"mms_heat_adv_{space}_p{degree}_",
    )
    solution = problem.solve()
    uh = solution[0] if isinstance(solution, tuple) else solution
    return _l2(context, uh, exact, degree), forms.space.dofmap.index_map.size_global, context.notes


@pytest.mark.parametrize("supg", ["0", "default"])
@pytest.mark.parametrize(
    ("space", "degree"),
    [
        ("2d", 1),
        ("2d", 2),
        ("3d", 1),
        ("3d", 2),
        ("2d_axisymmetric", 1),
        ("2d_axisymmetric", 2),
    ],
)
def test_l2_convergence_rate(
    space: str, degree: int, supg: str, write_model: Callable[[str, str], Path]
) -> None:
    import numpy as np

    divisions = CASES[space][4]
    errors, unknowns = [], []
    notes: list[str] = []
    for n in divisions:
        path = write_model(f"adv_{space}_{degree}_{supg}_{n}", _model(space, n, supg))
        error, dofs, notes = _l2_error(path, space, degree)
        errors.append(error)
        unknowns.append(dofs)
    rates = [math.log(errors[i] / errors[i + 1], 2) for i in range(len(errors) - 1)]
    print(f"heat advection {space} P{degree} SUPG {supg}: errors {errors}, rates {rates}")
    assert rates[-1] == pytest.approx(degree + 1, abs=0.25)
    assert np.all(np.diff(unknowns) > 0)
    [note] = [n for n in notes if "Péclet" in n]
    assert ("SUPG on" in note) == (supg == "default")


TIME_MODEL = """\
schema_version: 1
name: mms_time
geometry:
  space: 1d
  regions: [bar]
  boundaries: [left, right]
  source: {{primitive: interval, size: [1 m], sides: {{left: xmin, right: xmax}}}}
mesh: {{max_size: 0.005 m}}
materials:
  m:
    regions: bar
    properties:
      thermal_conductivity: {k} W/(m*K)
      density: 2 kg/m^3
      heat_capacity: 3 J/(kg*K)
physics:
  heat:
    type: heat_transfer
    discretization: {{degree: 2}}
    boundary_conditions:
      - {{type: temperature, boundaries: [left, right], temperature: 1 K}}
    sources:
      - {{type: advection, velocity_x: 1 m/s{supg}}}
    initial: {{temperature: 1 K}}
studies:
  main:
    steps:
      - {{type: transient, span: {{end: 1 s, step: {dt} s}}, scheme: {scheme}}}
"""
TIME_K = 0.012  # W/(m*K): alpha = 0.002 m^2/s, cell Péclet number 1.25 on the P2 mesh


def _time_error(path: Path) -> float:
    """L2 error at the final time of T = 1 + sin(pi x) cos(t), with P2 elements."""
    import numpy as np
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    context, setup, step = _setup(path)
    assert isinstance(step, Transient)
    formulation = HeatFenicsxFormulation(2)
    forms = formulation.stationary(context, setup)
    mass = formulation.mass(context, setup, forms.space)

    x, t = ufl.SpatialCoordinate(context.mesh), context.time
    exact = 1 + ufl.sin(ufl.pi * x[0]) * ufl.cos(t)
    rate = -ufl.sin(ufl.pi * x[0]) * ufl.sin(t)
    source = RHO * CP * (rate + ufl.grad(exact)[0]) - TIME_K * ufl.div(ufl.grad(exact))
    v = ufl.TestFunction(forms.space)
    test = formulation.streamline_test(context, setup, v)
    weight = v if test is None else v + test
    forms.L = forms.L + source * weight * context.dx()

    state = fem.Function(forms.space)
    context.time.value = 0.0
    state.interpolate(fem.Expression(exact, forms.space.element.interpolation_points))
    options = {"ksp_type": "preonly", "pc_type": "lu"}
    integrate(context, forms, mass, state, step, options, f"mms_{path.stem}_")
    assert float(context.time.value) == pytest.approx(1.0)

    dx = ufl.dx(domain=context.mesh, metadata={"quadrature_degree": 8})
    local = fem.assemble_scalar(fem.form((state - exact) ** 2 * dx))
    return float(np.sqrt(context.mesh.comm.allreduce(local, op=MPI.SUM)))


@pytest.mark.parametrize("supg", ["0", "default"])
@pytest.mark.parametrize(
    ("scheme", "steps", "expected"),
    [("backward_euler", (0.1, 0.05, 0.025), 1.0), ("crank_nicolson", (0.05, 0.025, 0.0125), 2.0)],
)
def test_time_convergence_rate(
    scheme: str,
    steps: tuple[float, ...],
    expected: float,
    supg: str,
    write_model: Callable[[str, str], Path],
) -> None:
    import numpy as np

    errors = [
        _time_error(
            write_model(
                f"adv_time_{scheme}_{supg}_{i}",
                TIME_MODEL.format(dt=dt, scheme=scheme, supg=_stabilization(supg), k=TIME_K),
            )
        )
        for i, dt in enumerate(steps)
    ]
    rate = np.polyfit(np.log(steps), np.log(errors), 1)[0]
    print(f"MMS heat advection time {scheme} SUPG {supg}: rate {rate:.2f}, errors {errors}")
    assert rate == pytest.approx(expected, abs=0.15), (rate, errors)


TRANSIENT = "{type: transient, span: {end: 0.2 s, step: 0.1 s}, scheme: crank_nicolson}"


def _growing_error(path: Path, space: str, degree: int) -> float:
    """L2 error at the final time of T = (1 + t) f(x), zero on the fixed sides."""
    import ufl
    from dolfinx import fem

    context, setup, step = _setup(path)
    assert isinstance(step, Transient)
    formulation = HeatFenicsxFormulation(degree)
    forms = formulation.stationary(context, setup)
    mass = formulation.mass(context, setup, forms.space)
    x, t = ufl.SpatialCoordinate(context.mesh), context.time
    if space == "2d":
        shape = (5 * ufl.sin(ufl.pi * x[0]) + 3 * x[0] ** 2) * ufl.sin(ufl.pi * x[1])
    else:
        shape = _exact(space, x)
    exact = (1 + t) * shape
    source = RHO * CP * shape + _residual_source(context, exact, _velocity(space, x), x)
    v = ufl.TestFunction(forms.space)
    test = formulation.streamline_test(context, setup, v)
    assert test is not None
    inward = ufl.dot(K * ufl.grad(exact), ufl.FacetNormal(context.mesh))
    forms.L = forms.L + source * (v + test) * context.dx()
    forms.L = forms.L + inward * v * context.ds([Identifier("fed")])
    state = fem.Function(forms.space)
    context.time.value = 0.0
    state.interpolate(fem.Expression(exact, forms.space.element.interpolation_points))
    options = {"ksp_type": "preonly", "pc_type": "lu"}
    integrate(context, forms, mass, state, step, options, f"mms_{path.stem}_")
    assert float(context.time.value) == pytest.approx(0.2)
    return _l2(context, state, exact, degree)


@pytest.mark.parametrize("degree", [1, 2])
@pytest.mark.parametrize("space", ["2d", "2d_axisymmetric"])
def test_l2_convergence_rate_of_a_transient_step(
    space: str, degree: int, write_model: Callable[[str, str], Path]
) -> None:
    errors = []
    for n in (12, 24):
        text = _model(space, n, "default", TRANSIENT)
        text = text.replace("studies:\n", "    initial: {temperature: 0 K}\nstudies:\n")
        path = write_model(f"adv_growing_{space}_{degree}_{n}", text)
        errors.append(_growing_error(path, space, degree))
    rate = math.log(errors[0] / errors[1], 2)
    print(f"heat advection transient {space} P{degree}: errors {errors}, rate {rate:.2f}")
    assert rate == pytest.approx(degree + 1, abs=0.25)


# ------------------------------------------------------------- quadrature of SUPG terms

POISEUILLE = 'velocity_x: {expression: "6[m/s]*y*(1[m] - y)/1[m^2]"}'
ROTATION = (
    'velocity_x: {expression: "-2[1/s]*(y - 0.5[m])"}, '
    'velocity_y: {expression: "2[1/s]*(x - 0.5[m])"}'
)


def _with_velocity(n: int, velocity: str, conductivity: str = "0.01") -> str:
    """The plane 2D model with another velocity and conductivity (W/(m*K))."""
    text = _model("2d", n, "default").replace(CASES["2d"][3], velocity)
    return text.replace("thermal_conductivity: 1.2 W", f"thermal_conductivity: {conductivity} W")


def _degrees(form: Any) -> list[int | None]:
    """The quadrature degree fixed on each cell integral of a form (``None``: UFL's)."""
    return [
        integral.metadata().get("quadrature_degree")
        for integral in form.integrals()
        if integral.integral_type() == "cell"
    ]


@pytest.mark.parametrize(
    ("velocity", "degree", "shared"),
    [  # the largest of transport and storage, times v or u . grad v, plus deg(tau)
        ("velocity_x: 1 m/s", 1, 2),
        ("velocity_x: 1 m/s", 2, 4),
        (POISEUILLE, 1, 8),
        (POISEUILLE, 2, 10),
        (ROTATION, 1, 5),
        (ROTATION, 2, 7),
    ],
)
def test_the_supg_terms_share_one_quadrature_degree(
    velocity: str, degree: int, shared: int, write_model: Callable[[str, str], Path]
) -> None:
    context, setup, _ = _setup(write_model("quadrature", _with_velocity(2, velocity)))
    formulation = HeatFenicsxFormulation(degree)
    forms = formulation.stationary(context, setup)
    # Conduction and advection, then the two SUPG terms.
    assert _degrees(forms.a) == [shared] * 4
    assert _degrees(formulation.mass(context, setup, forms.space)) == [shared] * 2


def _with_source(text: str, power: str) -> str:
    """The model with a heat source given as an expression."""
    source = f'      - {{type: heat_source, power_density: {{expression: "{power}"}}}}\n'
    return text.replace("studies:\n", source + "studies:\n")


def test_a_source_counts_its_degree_and_a_fixed_degree_is_kept(
    write_model: Callable[[str, str], Path],
) -> None:
    text = _with_source(_with_velocity(2, POISEUILLE), "1[W/m^10]*x*x*x*x*x*x*x")
    context, setup, _ = _setup(write_model("high_source", text))
    forms = HeatFenicsxFormulation(1).stationary(context, setup)
    shared = 7 + 2 + 4  # the source, u . grad v and tau
    assert set(_degrees(forms.a)) == set(_degrees(forms.L)) == {shared}
    given = text.replace(
        "    type: heat_transfer\n",
        "    type: heat_transfer\n    discretization: {quadrature_degree: 5}\n",
    )
    context, setup, _ = _setup(write_model("given_degree", given))
    forms = HeatFenicsxFormulation(1).stationary(context, setup)
    assert set(_degrees(forms.a)) == set(_degrees(forms.L)) == {5}


@pytest.mark.parametrize("degree_of_the_function", [1, 3], ids=["placeholder", "solved"])
def test_the_field_of_another_physics_counts_with_its_own_degree(
    degree_of_the_function: int, write_model: Callable[[str, str], Path]
) -> None:
    """A coupled group replaces P1 placeholders by the fields after building the forms."""
    from dolfinx import fem

    other = (
        "  electric:\n    type: electric_currents\n    discretization: {degree: 3}\n"
        "    boundary_conditions:\n"
        "      - {type: ground, boundaries: fixed}\nstudies:\n"
    )
    text = _with_source(_with_velocity(2, POISEUILLE), "1[W/m^3/V]*electric_potential")
    text = text.replace("studies:\n", other)
    text = text.replace(
        "heat_capacity: 3 J/(kg*K)",
        "heat_capacity: 3 J/(kg*K)\n      electrical_conductivity: 1 S/m",
    )
    context, setup, _ = _setup(write_model("other_field", text))
    space = fem.functionspace(context.mesh, ("Lagrange", degree_of_the_function))
    context.fields = {"electric_potential": fem.Function(space)}
    formulation = HeatFenicsxFormulation(1)
    forms = formulation.stationary(context, setup)
    terms = formulation.nonlinear(context, setup, fem.Function(forms.space))
    assert terms is not None  # the source that reads the potential
    shared = 3 + 2 + 4  # the potential, u . grad v and tau
    assert set(_degrees(forms.a)) == set(_degrees(terms.form)) == {shared}


def _fine(form: Any) -> Any:
    """The form with a degree 30 rule in the terms with a quadrature degree of their own."""
    import ufl

    return ufl.form.Form(
        [
            i.reconstruct(metadata={**i.metadata(), "quadrature_degree": 30})
            if i.metadata().get("quadrature_degree") is not None
            else i
            for i in form.integrals()
        ]
    )


@pytest.mark.parametrize("degree", [1, 2])
@pytest.mark.parametrize("name", ["poiseuille", "rotation"])
def test_the_supg_quadrature_error_is_a_small_part_of_the_discretisation_error(
    name: str, degree: int, write_model: Callable[[str, str], Path]
) -> None:
    """T = 5 sin(pi x) sin(pi y), zero on every side, with its source in the model file."""
    import ufl
    from dolfinx import fem
    from dolfinx.fem.petsc import LinearProblem

    conductivity = 6e-4  # W/(m*K): cell Péclet numbers up to the hundreds
    if name == "poiseuille":
        velocity, ux, uy = POISEUILLE, "6*y*(1[m] - y)/1[m^2]", "0"
    else:
        velocity, ux, uy = ROTATION, "(-2)*(y/1[m] - 0.5)", "2*(x/1[m] - 0.5)"
    sx, cx, sy, cy = (f"{f}(pi*{c}/1[m])" for c in "xy" for f in ("sin", "cos"))
    power = (
        f"{5 * RHO * CP}[W/m^3]*pi*(({ux})*{cx}*{sy} + ({uy})*{sx}*{cy})"
        f" + {10 * conductivity}[W/m^3]*pi^2*{sx}*{sy}"
    )
    text = _with_source(_with_velocity(12, velocity, f"{conductivity:.6f}"), power)
    text = text.replace("[xmin, ymin, ymax], fed: xmax", "[xmin, xmax, ymin, ymax]")
    text = text.replace("boundaries: [fixed, fed]", "boundaries: [fixed]")
    text = text.replace("      - {type: heat_flux, boundaries: fed, heat_flux: 0 W/m^2}\n", "")
    context, setup, _ = _setup(write_model(f"quadrature_{name}_{degree}", text))
    forms = HeatFenicsxFormulation(degree).stationary(context, setup)
    solutions = []
    for which, a, load in (
        ("rule", forms.a, forms.L),
        ("fine", _fine(forms.a), _fine(forms.L)),
    ):
        solution = LinearProblem(
            a,
            load,
            bcs=forms.bcs,
            petsc_options={"ksp_type": "preonly", "pc_type": "lu"},
            petsc_options_prefix=f"quadrature_{which}_",
        ).solve()
        solutions.append(solution[0] if isinstance(solution, tuple) else solution)
    x = ufl.SpatialCoordinate(context.mesh)
    exact = 5 * ufl.sin(ufl.pi * x[0]) * ufl.sin(ufl.pi * x[1])
    assert isinstance(solutions[0], fem.Function)
    error = _l2(context, solutions[1], exact, degree)
    change = _l2(context, solutions[0], solutions[1], degree)
    print(f"SUPG quadrature {name} P{degree}: {change:.2e} of {error:.2e}")
    assert error < 2.0  # K, of 5 K: the model's source is that of the exact solution
    assert change < 1e-3 * error


# ---------------------------------------------------------------- analytic, end to end

BAR = """\
schema_version: 1
name: {name}
geometry:
  space: 1d
  regions: [bar]
  boundaries: [left, right]
  source: {{primitive: interval, size: [1 m], sides: {{left: xmin, right: xmax}}}}
mesh: {{max_size: {max_size}}}
materials:
  m:
    regions: bar
    properties:
      thermal_conductivity: {k} W/(m*K)
      density: 2 kg/m^3
      heat_capacity: 3 J/(kg*K)
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: left, temperature: 1 K}}
      - {{type: temperature, boundaries: right, temperature: 0 K}}
    sources:
      - {{type: advection, velocity_x: {velocity}{supg}}}
studies:
  main: {{steps: [{step}]}}
probes: {{{probes}}}
"""


def _probe_rows(path: Path) -> list[dict[str, str]]:
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    rows = None
    if comm.rank == 0:
        with path.open(encoding="utf-8", newline="") as stream:
            rows = list(csv.DictReader(stream))
    result: list[dict[str, str]] = comm.bcast(rows, root=0)
    return result


def _nodal_values(out: Path) -> list[float]:
    rows = _probe_rows(out / "main_heat_probes.csv")
    last = max(float(r.get("time [s]", 0.0) or 0.0) for r in rows)
    chosen = [r for r in rows if float(r.get("time [s]", 0.0) or 0.0) == last]
    chosen.sort(key=lambda r: int(r["probe"][1:]))
    return [float(r["temperature [K]"]) for r in chosen]


def _notes(report: Any) -> list[str]:
    """The run's notes (printed and in the manifest)."""
    return list(report.result.info.get("notes", ()))


def _boundary_layer(pe: float, x: float) -> float:
    """T(0) = 1, T(1) = 0 for rho c_p u L / k = Pe; written to avoid overflow."""
    return (1 - math.exp(pe * (x - 1))) / (1 - math.exp(-pe))


def _bar(name: str, max_size: str, pe: float, supg: str, velocity: str = "1 m/s") -> str:
    h = float(max_size.split()[0])
    xs = [round(i * h, 10) for i in range(round(1 / h) + 1)]  # the nodes
    probes = ", ".join(f"p{i}: {{point: [{x} m]}}" for i, x in enumerate(xs))
    return BAR.format(
        name=name,
        max_size=max_size,
        k=RHO * CP / pe,  # u = 1 m/s, L = 1 m
        velocity=velocity,
        supg=_stabilization(supg),
        step="{type: stationary}",
        probes=probes,
    )


@pytest.mark.parametrize(
    ("pe", "max_size", "supg", "atol"),
    [
        (20.0, "0.01 m", "0", 2e-3),
        (20.0, "0.01 m", "default", 1e-10),
        (200.0, "0.05 m", "default", 1e-10),
    ],
)
def test_boundary_layer_1d(
    pe: float, max_size: str, supg: str, atol: float, write_model: Callable[[str, str], Path]
) -> None:
    h = float(max_size.split()[0])
    xs = [round(i * h, 10) for i in range(round(1 / h) + 1)]
    name = f"layer_{int(pe)}_{supg}"
    path = write_model(name, _bar(name, max_size, pe, supg))
    out = path.parent / name
    report = run(path, out)
    assert report.ok, [str(p) for p in report.problems]
    values = _nodal_values(out)
    error = max(abs(a - _boundary_layer(pe, x)) for a, x in zip(values, xs, strict=True))
    print(f"heat boundary layer Pe {pe} SUPG {supg}: nodal error {error:.2e}")
    assert error < atol
    assert report.result is not None
    [note] = [n for n in _notes(report) if "Péclet" in n]
    assert f"{pe * h / 2:.3g}" in note  # cell Péclet number rho c_p u h / 2k


def test_galerkin_oscillates_at_a_high_cell_peclet_number(
    write_model: Callable[[str, str], Path],
) -> None:
    path = write_model("layer_osc", _bar("layer_osc", "0.05 m", 200.0, "0"))
    report = run(path, path.parent / "layer_osc")
    assert report.ok and report.result is not None
    [field] = report.result.fields
    assert field.minimum < -0.1 or field.maximum > 1.1  # wiggles without SUPG
    [note] = [n for n in _notes(report) if "Péclet" in n]
    assert "may oscillate" in note


def test_a_velocity_in_time_goes_through_newton_and_gives_the_same_solution(
    write_model: Callable[[str, str], Path],
) -> None:
    """A transient step with u(t) = 1 m/s + 0 m/s * sin(t / 1 s) equals one with u = 1 m/s.

    The first depends on time to the code (Newton's method, SUPG off by default);
    the second is linear, here with SUPG off as well.
    """
    timed = '{expression: "1[m/s] + 0[m/s]*sin(t/1[s])"}'
    values = {}
    for name, velocity, supg in (("layer_const", "1 m/s", "0"), ("layer_timed", timed, "default")):
        text = BAR.format(
            name=name,
            max_size="0.05 m",
            k=RHO * CP / 20,
            velocity=velocity,
            supg=_stabilization(supg),
            step="{type: transient, span: {end: 0.2 s, step: 0.05 s}}",
            probes=", ".join(f"p{i}: {{point: [{i / 10} m]}}" for i in range(11)),
        )
        text = text.replace("    sources:", "    initial: {temperature: 0 K}\n    sources:")
        path = write_model(name, text)
        report = run(path, path.parent / name)
        assert report.ok, [str(p) for p in report.problems]
        values[name] = _nodal_values(path.parent / name)
    difference = max(
        abs(a - b) for a, b in zip(values["layer_const"], values["layer_timed"], strict=True)
    )
    assert max(values["layer_const"]) > 0.5
    assert difference < 1e-10


def _nodal_error(
    name: str, cells: int, text: str, exact: Callable[[float], float], write: Any
) -> float:
    """Run a bar of 1 m and return the largest error at its nodes, with the checks of the notes."""
    text = text.replace(
        "PROBES", ", ".join(f"p{i}: {{point: [{i / cells} m]}}" for i in range(cells + 1))
    )
    path = write(name, text)
    report = run(path, path.parent / name)
    assert report.ok, [str(p) for p in report.problems]
    [note] = [n for n in _notes(report) if "Péclet" in n]
    assert note.endswith("SUPG off"), note
    values = _nodal_values(path.parent / name)
    return max(abs(value - exact(i / cells)) for i, value in enumerate(values))


def test_a_conductivity_of_the_temperature_without_supg(
    write_model: Callable[[str, str], Path],
) -> None:
    """k = k_1 T / (1 K): the heat balance m T - k T' = m c, with m = rho c_p u, gives x(T).

    x = k_1 / (m (1 K)) ((T - T_0) + c ln((T - c) / (T_0 - c))), here with c = 0.5 K.
    """
    start, c, slope = 1.0, 0.5, 2.0  # K, K, W/(m*K^2)

    def place(t: float) -> float:
        return slope / (RHO * CP) * (t - start + c * math.log((t - c) / (start - c)))

    def exact(x: float) -> float:
        low, high = start, 10.0
        for _ in range(60):
            middle = (low + high) / 2
            low, high = (middle, high) if place(middle) < x else (low, middle)
        return low

    errors = []
    for cells in (10, 20, 40):
        text = BAR.format(
            name="k_of_t",
            max_size=f"{1 / cells} m",
            k="K",
            velocity="1 m/s",
            supg=_stabilization("0"),
            step="{type: stationary}",
            probes="PROBES",
        )
        text = text.replace("K W/(m*K)", f'{{expression: "{slope}[W/(m*K)]*temperature/1[K]"}}')
        text = text.replace("temperature: 0 K", f"temperature: {exact(1.0)!r} K")
        errors.append(_nodal_error(f"k_of_t_{cells}", cells, text, exact, write_model))
    rates = [math.log(a / b, 2) for a, b in itertools.pairwise(errors)]
    print(f"heat advection with k(T), no SUPG: nodal errors {errors}, rates {rates}")
    assert rates[-1] == pytest.approx(2, abs=0.15)
    assert errors[-1] < 1e-3


def test_a_conductivity_and_a_velocity_in_time_that_keep_the_profile(
    write_model: Callable[[str, str], Path],
) -> None:
    """With k and u both proportional to 1 + t / (1 s), T = (1 K) e^(rho c_p u x / k) is steady.

    SUPG is off by default, since the velocity depends on time.
    """
    ramp = "*(1 + t/1[s])"
    errors = []
    for cells in (10, 20, 40):
        text = BAR.format(
            name="k_of_time",
            max_size=f"{1 / cells} m",
            k="K",
            velocity=f'{{expression: "1[m/s]{ramp}"}}',
            supg="",
            step="{type: transient, span: {end: 1 s, step: 0.25 s}}",
            probes="PROBES",
        )
        text = text.replace("K W/(m*K)", f'{{expression: "3[W/(m*K)]{ramp}"}}')
        text = text.replace("temperature: 0 K", f"temperature: {math.exp(2)!r} K")
        start = '    initial: {temperature: {expression: "1[K]*exp(2*x/1[m])"}}\n    sources:'
        text = text.replace("    sources:", start)
        errors.append(
            _nodal_error(f"k_of_time_{cells}", cells, text, lambda x: math.exp(2 * x), write_model)
        )
    rates = [math.log(a / b, 2) for a, b in itertools.pairwise(errors)]
    print(f"heat advection with k(t) and u(t): nodal errors {errors}, rates {rates}")
    assert rates[-1] == pytest.approx(2, abs=0.15)
    assert errors[-1] < 1e-3


def test_supg_with_a_velocity_in_time_is_refused_in_a_transient_step(
    write_model: Callable[[str, str], Path],
) -> None:
    timed = '{expression: "1[m/s]*(1 + t/1[s])"}'
    text = BAR.format(
        name="layer_refused",
        max_size="0.05 m",
        k=RHO * CP / 20,
        velocity=timed,
        supg=_stabilization("1"),
        step="{type: transient, span: {end: 0.1 s, step: 0.05 s}}",
        probes="p0: {point: [0.5 m]}",
    )
    text = text.replace("    sources:", "    initial: {temperature: 0 K}\n    sources:")
    path = write_model("layer_refused", text)
    report = run(path, path.parent / "layer_refused")
    assert not report.ok
    assert any("SUPG" in str(p) for p in report.problems)


# ---------------------------------------------------------------- energy balance

CHANNEL = """\
schema_version: 1
name: {name}
geometry:
  space: {space}
  regions: [fluid]
  boundaries: [inlet, outlet, walls]
  source:
    primitive: rectangle
    size: [{length} m, {height} m]
    sides: {{inlet: {inlet}, outlet: {outlet}, walls: {walls}}}
mesh: {{max_size: {max_size} m}}
materials:
  water:
    regions: fluid
    properties:
      thermal_conductivity: 0.6 W/(m*K)
      density: 1000 kg/m^3
      heat_capacity: 4180 J/(kg*K)
physics:
  heat:
    type: heat_transfer
    discretization: {{degree: {degree}}}
    boundary_conditions:
      - {{type: temperature, boundaries: inlet, temperature: 293.15 K}}
    sources:
      - {{type: advection, {velocity}}}
      - {{type: heat_source, power_density: {power} W/m^3}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""

U_MEAN = 1e-3  # m/s
HEIGHT = 1e-3  # m
LENGTH = 5e-3  # m
POWER = 2e6  # W/m^3


@pytest.mark.parametrize(
    ("space", "degree"), [("2d", 1), ("2d", 2), ("2d_axisymmetric", 1), ("2d_axisymmetric", 2)]
)
def test_energy_balance_of_a_heated_channel(
    space: str, degree: int, write_model: Callable[[str, str], Path]
) -> None:
    """Poiseuille flow (plane: 6 U y (H - y) / H^2; pipe: 2 U (1 - r^2 / R^2))."""
    if space == "2d":
        velocity = (
            f'velocity_x: {{expression: "6*{U_MEAN}[m/s]*y*({HEIGHT}[m] - y)/{HEIGHT}[m]^2"}}'
        )
        sides = {"inlet": "xmin", "outlet": "xmax", "walls": "[ymin, ymax]"}
        size = (LENGTH, HEIGHT)
        volume = LENGTH * HEIGHT  # per metre of depth
    else:
        velocity = f'velocity_z: {{expression: "2*{U_MEAN}[m/s]*(1 - r^2/{HEIGHT}[m]^2)"}}'
        sides = {"inlet": "ymin", "outlet": "ymax", "walls": "xmax"}
        size = (HEIGHT, LENGTH)
        volume = math.pi * HEIGHT**2 * LENGTH
    name = f"channel_{space}_{degree}"
    text = CHANNEL.format(
        name=name,
        space=space,
        length=size[0],
        height=size[1],
        max_size=HEIGHT / 10,
        degree=degree,
        velocity=velocity,
        power=POWER,
        **sides,
    )
    path = write_model(name, text)
    report = run(path, path.parent / name)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    flows: dict[tuple[str, str], float] = {}
    for q in report.result.boundary_quantities:
        flows[q.name, q.boundary] = q.value
    generated = POWER * volume
    total = sum(flows[kind, b] for kind in ("heat_flow", "enthalpy_flow") for b in sides)
    print(f"channel {space} P{degree}: flows {flows}; generated {generated!r}")
    assert total == pytest.approx(generated, rel=1e-8)
    assert flows["enthalpy_flow", "walls"] == pytest.approx(0.0, abs=1e-12 * generated)
    assert flows["heat_flow", "outlet"] == pytest.approx(0.0, abs=1e-12 * generated)
    # Plug-flow balance with mixing-cup temperatures: rho c_p Q (T_out - T_in) = P - conduction in.
    capacity_flow = 1000 * 4180 * U_MEAN * (HEIGHT if space == "2d" else math.pi * HEIGHT**2)
    rise = (flows["enthalpy_flow", "outlet"] + flows["enthalpy_flow", "inlet"]) / capacity_flow
    expected = (generated - flows["heat_flow", "inlet"]) / capacity_flow
    assert rise == pytest.approx(expected, rel=1e-8)
