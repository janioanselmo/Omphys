"""Quadrature degree of the SUPG terms of species transport (CLAUDE.md, rule 6).

- **Degrees:** the SUPG terms share one, the largest UFL estimates for the parts of
  the strong residual without tau, plus the degree of the data of tau + 2 (0 if
  they are constant on each cell); the other terms, a degree fixed by the model
  and a residual that reads the field of another physics keep UFL's estimate.
- **Against a degree 30 rule**, the solution changes by a small part of its
  discretisation error, for a Poiseuille profile and a rotation with the
  production of the exact solution in the model file, at cell Péclet numbers up to
  the hundreds, with a first-order reaction, a stiff one included.
- **MMS in space of a transient step** with the SUPG mass: the solution is linear
  in time, which Crank-Nicolson integrates exactly. L2 rates p + 1.
- **Mass balance** of a channel and of a pipe with a Poiseuille profile and a
  production: the molar flows of the boundaries add up to it.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.domain.study import Transient
from omphys.infrastructure.fenicsx import FenicsxContext, integrate
from omphys.infrastructure.gmsh.primitives import GmshPrimitiveMesher
from omphys.interfaces.api import run, validate
from omphys_species.infrastructure.fenicsx import SpeciesFenicsxFormulation

pytestmark = pytest.mark.integration

WriteModel = Callable[[str, str], Path]

D = 0.01  # m^2/s
CONSTANT = "velocity_x: 1 m/s"
POISEUILLE = 'velocity_x: {expression: "6[m/s]*y*(1[m] - y)/1[m^2]"}'
ROTATION = (
    'velocity_x: {expression: "-2[1/s]*(y - 0.5[m])"}, '
    'velocity_y: {expression: "2[1/s]*(x - 0.5[m])"}'
)
PIPE = 'velocity_z: {expression: "2[m/s]*(1 - r^2/1[m^2])"}'
STATIONARY = "{type: stationary}"
CRANK_NICOLSON = "{type: transient, span: {end: 0.2 s, step: 0.1 s}, scheme: crank_nicolson}"

MODEL = """\
schema_version: 1
name: supg
geometry:
  space: SPACE
  regions: [body]
  boundaries: [fixed]
  source:
    primitive: rectangle
    size: [1 m, 1 m]
    sides: {fixed: FIXED}
mesh: {max_size: SIZE m}
materials:
  m: {regions: body, properties: {diffusivity: 0.01 m^2/s}}
physics:
  species:
    type: species_transport
    discretization: {degree: 1}
    boundary_conditions:
      - {type: concentration, boundaries: fixed, concentration: 0 mol/m^3}
    sources:
      - {type: advection, VELOCITY}
      - {type: reaction, rate_constant: RATE 1/s}
    initial: {concentration: 0 mol/m^3}
studies:
  main: {steps: [STEP]}
"""


def _model(
    velocity: str, n: int, rate: float = 2.0, step: str = STATIONARY, space: str = "2d"
) -> str:
    fixed = "[xmin, xmax, ymin, ymax]" if space == "2d" else "[xmax, ymin, ymax]"
    values = {
        "SPACE": space,
        "FIXED": fixed,
        "SIZE": 1 / n,
        "VELOCITY": velocity,
        "RATE": rate,
        "STEP": step,
    }
    text = MODEL
    for key, value in values.items():
        text = text.replace(key, str(value))
    return text


def _setup(path: Path) -> tuple[Any, Any, Any]:
    """Validate, mesh and build the context of a model file."""
    report = validate(path)
    assert report.model is not None and report.document is not None, report.problems
    model = report.model
    mesh = GmshPrimitiveMesher().mesh(model, report.document.geometry.source, path.parent)
    setup, step = model.physics[0], model.studies[0].steps[0]
    return FenicsxContext(model, mesh, setup, step), setup, step


def _velocity(name: str, x: Any) -> Any:
    import ufl

    if name == POISEUILLE:
        return ufl.as_vector([6 * x[1] * (1 - x[1]), 0.0])
    if name == ROTATION:
        return ufl.as_vector([-2 * (x[1] - 0.5), 2 * (x[0] - 0.5)])
    return ufl.as_vector([0.0, 2 * (1 - x[0] ** 2)])  # PIPE


def _shape(context: Any) -> Any:
    """Manufactured concentration, zero on the fixed sides, in mol/m^3."""
    import ufl

    x = ufl.SpatialCoordinate(context.mesh)
    along = ufl.cos(ufl.pi * x[0] / 2) if context.axisymmetric else ufl.sin(ufl.pi * x[0])
    return 5 * along * ufl.sin(ufl.pi * x[1])


def _steady_production(context: Any, c: Any, u: Any, rate: float) -> Any:
    """R = u . grad c - div(D grad c) + k c, for a divergence-free velocity."""
    import ufl

    gradient = ufl.grad(c)
    production = ufl.dot(u, gradient) - ufl.div(D * gradient) + rate * c
    if context.axisymmetric:
        production = production - D * gradient[0] / ufl.SpatialCoordinate(context.mesh)[0]
    return production


def _l2(context: Any, difference: Any, degree: int) -> float:
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    r = ufl.SpatialCoordinate(context.mesh)[0] if context.axisymmetric else 1
    dx = ufl.dx(domain=context.mesh, metadata={"quadrature_degree": 2 * degree + 4})
    local = fem.assemble_scalar(fem.form(difference**2 * r * dx))
    return math.sqrt(context.mesh.comm.allreduce(local, op=MPI.SUM))


def _degrees(form: Any) -> list[int | None]:
    """The quadrature degree fixed on each cell integral of a form (``None``: UFL's)."""
    return [
        integral.metadata().get("quadrature_degree")
        for integral in form.integrals()
        if integral.integral_type() == "cell"
    ]


# ---------------------------------------------------------------- degrees


@pytest.mark.parametrize(
    ("velocity", "degree", "shared"),
    [  # the largest of transport and storage, plus deg(u . grad v) and deg(tau)
        (CONSTANT, 1, 1),
        (CONSTANT, 2, 3),
        (POISEUILLE, 1, 8),
        (POISEUILLE, 2, 10),
        (ROTATION, 1, 5),
        (ROTATION, 2, 7),
    ],
)
def test_the_supg_terms_share_one_quadrature_degree(
    velocity: str, degree: int, shared: int, write_model: WriteModel
) -> None:
    context, setup, _ = _setup(write_model("degrees", _model(velocity, 2)))
    formulation = SpeciesFenicsxFormulation(degree)
    forms = formulation.stationary(context, setup)
    # Diffusion, advection and reaction as UFL estimates them, then their SUPG terms.
    assert _degrees(forms.a) == [None, None, None, shared, shared]
    assert _degrees(formulation.mass(context, setup, forms.space)) == [None, shared]


def test_sources_and_reactions_count_their_degree(write_model: WriteModel) -> None:
    from dolfinx import fem

    text = _model(POISEUILLE, 2).replace(
        "    initial:",
        '      - {type: species_source, production_rate: {expression: "1[mol/m^8/s]*x*x*x*x*x"}}\n'
        "      - {type: michaelis_menten, maximum_rate: 1 mol/(m^3*s), "
        "michaelis_constant: 1 mol/m^3}\n    initial:",
    )
    context, setup, _ = _setup(write_model("sources", text))
    formulation = SpeciesFenicsxFormulation(1)
    forms = formulation.stationary(context, setup)
    shared = 5 + 2 + 4  # the source, u . grad v and tau
    assert [d for d in _degrees(forms.L) if d is not None] == [shared]
    terms = formulation.nonlinear(context, setup, fem.Function(forms.space))
    assert terms is not None
    assert _degrees(terms.form) == [None, shared]


def test_a_fixed_degree_and_the_fields_of_other_physics_keep_the_estimate_of_ufl(
    write_model: WriteModel,
) -> None:
    from dolfinx import fem

    fixed = _model(POISEUILLE, 2).replace("{degree: 1}", "{degree: 1, quadrature_degree: 5}")
    context, setup, _ = _setup(write_model("fixed", fixed))
    assert set(_degrees(SpeciesFenicsxFormulation().stationary(context, setup).a)) == {5}

    # A production that reads another species: a coupled group builds the forms on
    # P1 placeholders and replaces them by fields of any degree afterwards.
    text = _model(POISEUILLE, 2).replace(
        "    initial:",
        '      - {type: species_source, production_rate: {expression: "2[1/s]*c_b"}}\n'
        "    initial:",
    )
    other = (
        "  other:\n    type: species_transport\n    field: c_b\n"
        "    boundary_conditions:\n"
        "      - {type: concentration, boundaries: fixed, concentration: 1 mol/m^3}\nstudies:"
    )
    context, setup, _ = _setup(write_model("coupled", text.replace("studies:", other)))
    placeholder = fem.Function(fem.functionspace(context.mesh, ("Lagrange", 1)))
    context.fields = {"c_b": placeholder}
    forms = SpeciesFenicsxFormulation().stationary(context, setup)
    assert set(_degrees(forms.a)) == set(_degrees(forms.L)) == {None}


# ---------------------------------------------------------------- accuracy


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
@pytest.mark.parametrize(
    ("velocity", "rate"), [(POISEUILLE, 2.0), (POISEUILLE, 1e4), (ROTATION, 2.0)]
)
def test_the_supg_quadrature_error_is_a_small_part_of_the_discretisation_error(
    velocity: str, rate: float, degree: int, write_model: WriteModel
) -> None:
    """c = 5 sin(pi x) sin(pi y), zero on every side, with its production in the model file."""
    from dolfinx.fem.petsc import LinearProblem

    diffusivity = 1e-4  # m^2/s: cell Péclet numbers up to the hundreds
    if velocity == POISEUILLE:
        ux, uy = "6*y*(1[m] - y)/1[m^2]", "0"
    else:
        ux, uy = "(-2)*(y/1[m] - 0.5)", "2*(x/1[m] - 0.5)"
    sx, cx, sy, cy = (f"{f}(pi*{c}/1[m])" for c in "xy" for f in ("sin", "cos"))
    production = (
        f"5[mol/m^3/s]*pi*(({ux})*{cx}*{sy} + ({uy})*{sx}*{cy})"
        f" + 5[mol/m^3/s]*({2 * diffusivity:.6f}*pi^2 + {rate})*{sx}*{sy}"
    )
    text = _model(velocity, 12, rate).replace("0.01 m^2/s", f"{diffusivity:.6f} m^2/s")
    text = text.replace(
        "    initial:",
        f'      - {{type: species_source, production_rate: {{expression: "{production}"}}}}\n'
        "    initial:",
    )
    context, setup, _ = _setup(write_model("accuracy", text))
    forms = SpeciesFenicsxFormulation(degree).stationary(context, setup)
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
            petsc_options_prefix=f"species_quadrature_{which}_",
        ).solve()
        solutions.append(solution[0] if isinstance(solution, tuple) else solution)
    error = _l2(context, solutions[1] - _shape(context), degree)
    change = _l2(context, solutions[0] - solutions[1], degree)
    print(f"SUPG quadrature {velocity} k={rate} P{degree}: {change:.2e} of {error:.2e}")
    assert error < 1.0  # mol/m^3: the model's production is that of the exact solution
    assert change < 1e-3 * error


@pytest.mark.parametrize("degree", [1, 2])
@pytest.mark.parametrize(("space", "velocity"), [("2d", POISEUILLE), ("2d_axisymmetric", PIPE)])
def test_l2_convergence_rate_of_a_transient_step(
    space: str, velocity: str, degree: int, write_model: WriteModel
) -> None:
    """c = (1 + t) f(x), with f zero on the fixed sides."""
    import ufl
    from dolfinx import fem

    errors = []
    for n in (16, 32):
        text = _model(velocity, n, step=CRANK_NICOLSON, space=space)
        context, setup, step = _setup(write_model(f"growing_{n}", text))
        assert isinstance(step, Transient)
        formulation = SpeciesFenicsxFormulation(degree)
        forms = formulation.stationary(context, setup)
        mass = formulation.mass(context, setup, forms.space)
        shape = _shape(context)
        exact = (1 + context.time) * shape
        u = _velocity(velocity, ufl.SpatialCoordinate(context.mesh))
        v = ufl.TestFunction(forms.space)
        test = formulation.streamline_test(context, setup, v)
        dx = context.dx(context.regions())
        production = shape + _steady_production(context, exact, u, 2.0)
        forms.L = forms.L + production * (v + test) * dx
        state = fem.Function(forms.space)
        context.time.value = 0.0
        state.interpolate(fem.Expression(exact, forms.space.element.interpolation_points))
        options = {"ksp_type": "preonly", "pc_type": "lu"}
        integrate(context, forms, mass, state, step, options, f"species_growing_{n}_")
        assert float(context.time.value) == pytest.approx(0.2)
        errors.append(_l2(context, state - exact, degree))
    rate = math.log2(errors[0] / errors[1])
    print(f"species transient {space} P{degree}: errors {errors}, rate {rate:.2f}")
    assert rate > degree + 0.75  # p + 1 as h -> 0, from above in some cases


@pytest.mark.parametrize("degree", [1, 2])
@pytest.mark.parametrize("space", ["2d", "2d_axisymmetric"])
def test_mass_balance_of_a_channel(space: str, degree: int, write_model: WriteModel) -> None:
    if space == "2d":
        velocity, amount = POISEUILLE, 3.0  # R times the volume, per metre of depth
        names = {"inlet": "xmin", "outlet": "xmax", "walls": "[ymin, ymax]"}
    else:
        velocity, amount = PIPE, 3.0 * math.pi
        names = {"inlet": "ymin", "outlet": "ymax", "walls": "xmax"}
    sides = ", ".join(f"{name}: {side}" for name, side in names.items())
    text = _model(velocity, 12, space=space)
    for old, new in (
        ("boundaries: [fixed]", "boundaries: [inlet, outlet, walls]"),
        ("sides: {fixed: [xmin, xmax, ymin, ymax]}", f"sides: {{{sides}}}"),
        ("sides: {fixed: [xmax, ymin, ymax]}", f"sides: {{{sides}}}"),
        (
            "boundaries: fixed, concentration: 0 mol/m^3}",
            "boundaries: inlet, concentration: 1 mol/m^3}\n"
            "      - {type: outflow, boundaries: outlet}",
        ),
        ("{type: reaction, rate_constant: 2.0 1/s}", "{type: species_source, RATE}"),
        ("RATE", "production_rate: 3 mol/(m^3*s)"),
        ("{degree: 1}", f"{{degree: {degree}}}"),
    ):
        text = text.replace(old, new)
    path = write_model(f"balance_{space}_{degree}", text)
    report = run(path, path.parent / path.stem)
    assert report.ok and report.result is not None, [str(p) for p in report.problems]
    flows = {
        q.boundary: q.value for q in report.result.boundary_quantities if q.name == "molar_flow"
    }
    assert set(flows) == set(names)
    assert flows["inlet"] < 0 < flows["outlet"]
    assert sum(flows.values()) == pytest.approx(amount, rel=1e-8)
