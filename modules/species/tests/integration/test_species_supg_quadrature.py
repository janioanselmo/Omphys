"""Quadrature degree of the SUPG terms of species transport (CLAUDE.md, rule 6).

- **Degrees:** all the volume terms share one, the largest UFL estimates for the parts
  of the strong residual times v or u . grad v, plus the degree of the data of tau + 2 (0 if
  they are constant on each cell) and the Jacobian's on curved cells; the field of
  another physics counts with its own degree, though a coupled group builds the
  forms on P1 placeholders.
- **Against a degree 30 rule**, the solution changes by a small part of its
  discretisation error, for a Poiseuille profile and a rotation with the
  production of the exact solution in the model file, at cell Péclet numbers up to
  the hundreds, with a first-order reaction, a stiff one included; for a rotation in
  a ring of curved cells; and for a stiff reaction whose rate reads a P2 temperature
  in a monolithic group.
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
    [  # the largest of transport and storage, times v or u . grad v, plus deg(tau)
        (CONSTANT, 1, 2),
        (CONSTANT, 2, 4),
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
    # Diffusion, advection and reaction, then their SUPG terms.
    assert _degrees(forms.a) == [shared] * 5
    assert _degrees(formulation.mass(context, setup, forms.space)) == [shared] * 2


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
    assert set(_degrees(forms.a)) == set(_degrees(forms.L)) == {shared}
    terms = formulation.nonlinear(context, setup, fem.Function(forms.space))
    assert terms is not None
    assert _degrees(terms.form) == [shared] * 2


def test_a_fixed_degree_is_kept(write_model: WriteModel) -> None:
    fixed = _model(POISEUILLE, 2).replace("{degree: 1}", "{degree: 1, quadrature_degree: 5}")
    context, setup, _ = _setup(write_model("fixed", fixed))
    assert set(_degrees(SpeciesFenicsxFormulation().stationary(context, setup).a)) == {5}


@pytest.mark.parametrize("degree_of_the_function", [1, 2], ids=["placeholder", "solved"])
@pytest.mark.parametrize("in_tau", [False, True])
def test_the_field_of_another_physics_counts_with_its_own_degree(
    in_tau: bool, degree_of_the_function: int, write_model: WriteModel
) -> None:
    """A coupled group replaces P1 placeholders by the fields after building the forms."""
    from dolfinx import fem

    text = _model(POISEUILLE, 2).replace(
        "    initial:",
        '      - {type: species_source, production_rate: {expression: "2[m^3/mol/s]*c_b*c_b"}}\n'
        "    initial:",
    )
    if in_tau:
        text = text.replace(
            "diffusivity: 0.01 m^2/s",
            'diffusivity: {expression: "0.01[m^8/mol^2/s]*c_b*c_b"}',
        )
    other = (
        "  other:\n    type: species_transport\n    field: c_b\n"
        "    discretization: {degree: 2}\n    boundary_conditions:\n"
        "      - {type: concentration, boundaries: fixed, concentration: 1 mol/m^3}\nstudies:"
    )
    context, setup, _ = _setup(write_model("coupled", text.replace("studies:", other)))
    space = fem.functionspace(context.mesh, ("Lagrange", degree_of_the_function))
    context.fields = {"c_b": fem.Function(space)}
    forms = SpeciesFenicsxFormulation().stationary(context, setup)
    shared = 4 + 2 + (6 if in_tau else 4)  # c_b^2, u . grad v and tau
    assert set(_degrees(forms.a)) == set(_degrees(forms.L)) == {shared}


def _ring(text: str) -> str:
    """The model on a ring of curved cells (radii 0.5 m and 1 m), turning at 2 rad/s."""
    for old, new in (
        ("rectangle", "annulus"),
        ("size: [1 m, 1 m]", "inner_radius: 0.5 m\n    outer_radius: 1 m"),
        ("[xmin, xmax, ymin, ymax]", "[inner, outer]"),
        (" m}\nmaterials", " m, geometric_order: 2}\nmaterials"),
        (
            CONSTANT,
            'velocity_x: {expression: "-2[1/s]*y"}, velocity_y: {expression: "2[1/s]*x"}',
        ),
    ):
        assert old in text
        text = text.replace(old, new)
    return text


def test_curved_cells_add_the_degree_of_the_jacobian(write_model: WriteModel) -> None:
    context, setup, _ = _setup(write_model("ring", _ring(_model(CONSTANT, 4))))
    forms = SpeciesFenicsxFormulation(1).stationary(context, setup)
    shared = 2 + 2 + 4 + 2  # u . grad c, u . grad v, tau and the determinant (x is quadratic)
    assert _degrees(forms.a) == [shared] * 5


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
def test_the_supg_quadrature_error_is_small_on_curved_cells(
    degree: int, write_model: WriteModel
) -> None:
    """c = 5 sin(2 pi (r - 0.5)) (1 + x / 2r), zero on both circles."""
    import ufl
    from dolfinx.fem.petsc import LinearProblem

    text = _ring(_model(CONSTANT, 12)).replace("0.01 m^2/s", "0.0001 m^2/s")
    context, setup, _ = _setup(write_model("ring_accuracy", text))
    formulation = SpeciesFenicsxFormulation(degree)
    forms = formulation.stationary(context, setup)
    x = ufl.SpatialCoordinate(context.mesh)
    r = ufl.sqrt(x[0] ** 2 + x[1] ** 2)
    exact = 5 * ufl.sin(2 * ufl.pi * (r - 0.5)) * (1 + x[0] / (2 * r))
    velocity = ufl.as_vector([-2 * x[1], 2 * x[0]])
    gradient = ufl.grad(exact)
    production = ufl.dot(velocity, gradient) - ufl.div(1e-4 * gradient) + 2 * exact
    v = ufl.TestFunction(forms.space)
    advection = formulation._advection(context, setup)
    test = formulation._streamline_test(context, setup, advection, v)
    assert test is not None
    galerkin = production * v * ufl.dx(domain=context.mesh, metadata={"quadrature_degree": 20})
    load = galerkin + test.tested(context, production, context.regions())
    solutions = []
    for which, a, rhs in (("rule", forms.a, load), ("fine", _fine(forms.a), _fine(load))):
        solution = LinearProblem(
            a,
            rhs,
            bcs=forms.bcs,
            petsc_options={"ksp_type": "preonly", "pc_type": "lu"},
            petsc_options_prefix=f"species_ring_{which}_",
        ).solve()
        solutions.append(solution[0] if isinstance(solution, tuple) else solution)
    error = _l2(context, solutions[1] - exact, degree)
    change = _l2(context, solutions[0] - solutions[1], degree)
    print(f"SUPG quadrature on a ring P{degree}: {change:.2e} of {error:.2e}")
    assert error < 0.5  # mol/m^3
    assert change < 1e-2 * error


@pytest.mark.parametrize("degree", [1, 2])
def test_a_stiff_rate_that_reads_the_temperature_in_a_coupled_group(
    degree: int,
    write_model: WriteModel,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    """Michaelis-Menten with Arrhenius' law in a P2 temperature, against a degree 20 rule.

    The temperature is 300 K + 30 K x^2; the heat source names the concentration,
    times zero, so the two physics form a monolithic group. The boundary value is
    the equilibrium at 300 K.
    """
    grid = [((i + 0.5) / 8, (j + 0.5) / 8) for i in range(8) for j in range(8)]
    probes = ", ".join(f"p{n}: {{point: [{x} m, {y} m]}}" for n, (x, y) in enumerate(grid))
    text = _model(POISEUILLE, 12, step="{type: stationary, coupling_strategy: monolithic}")
    for old, new in (
        ("0.01 m^2/s", "0.0001 m^2/s, thermal_conductivity: 1 W/(m*K)"),
        ("{degree: 1}", f"{{degree: {degree}, quadrature_degree: 20}}"),
        (
            "{type: reaction, rate_constant: 2.0 1/s}",
            "{type: michaelis_menten, maximum_rate: 1e3 mol/(m^3*s), "
            "michaelis_constant: 1 mol/m^3, activation_energy: 25 kJ/mol, "
            "reference_temperature: 300 K, temperature: {expression: temperature}}\n"
            "      - {type: species_source, production_rate: 500 mol/(m^3*s)}",
        ),
        ("concentration: 0 mol/m^3}\n    sources", "concentration: 1 mol/m^3}\n    sources"),
        ("    initial: {concentration: 0 mol/m^3}\n", ""),
        (
            "studies:\n",
            "  heat:\n    type: heat_transfer\n    discretization: {degree: 2}\n"
            "    boundary_conditions:\n      - type: temperature\n        boundaries: fixed\n"
            '        temperature: {expression: "300[K] + 30[K/m^2]*x^2"}\n    sources:\n'
            "      - type: heat_source\n        power_density:\n"
            '          expression: "-60[W/m^3] + 0[W/mol]*concentration"\n'
            f"probes: {{{probes}}}\nstudies:\n",
        ),
    ):
        assert old in text
        text = text.replace(old, new)
    found = []
    for name, model in (("fine", text), ("rule", text.replace(", quadrature_degree: 20", ""))):
        path = write_model(f"group_{degree}_{name}", model)
        report = run(path, path.parent / path.stem)
        assert report.ok and report.result is not None, [str(p) for p in report.problems]
        rows = probe_rows(path.parent / path.stem / "main_species_probes.csv")
        found.append([float(row["concentration [mol/m**3]"]) for row in rows])
    fine, rule = found
    change = max(abs(a - b) for a, b in zip(rule, fine, strict=True)) / max(fine)
    print(f"SUPG quadrature in a group P{degree}: {change:.2e} of the largest, {max(fine):.3g}")
    assert len(fine) == len(grid)
    assert change < 1e-3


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
