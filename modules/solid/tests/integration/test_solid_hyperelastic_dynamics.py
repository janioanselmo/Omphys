"""Hyperelastic dynamics (ADR 0028, note of 2026-12-11): generalized-alpha with Newton.

- MMS in time: a homogeneous large deformation ``u = s(t) G x`` (displacement
  gradients up to 0.4, a rotation and a stretch) with ``s(t) = sin(w t)``, the body
  force ``rho s''(t) G x`` and the exact displacement on the whole boundary.
  ``Div P = 0`` and P1 holds ``u`` exactly, so the error is the time scheme's
  alone: the L2 error at the end falls as ``dt^2``, for both hyperelastic models,
  with ``rho_inf = 1`` (the energy-conserving discrete gradient, which the backend
  uses, and the midpoint rule) and ``rho_inf = 0.5`` (generalized midpoint).
- MMS in space: the large displacement of the static MMS
  (``test_solid_hyperelastic``) growing linearly in time, ``u = (1 + t) U(x) / 2``:
  the acceleration is zero, so the midpoint rule is exact for it and the error is
  the spatial one (the discrete gradient is not: its average stress differs from
  the midpoint's by ``O(dt^2)``); the body force ``-Div P`` and the traction ``P N`` of the
  test's own stress. Expected L2 rates p + 1: P1 -> 2, P2 -> 3.
- Small amplitude: the fixed-fixed bar of ``test_solid_free_vibration`` (plane
  stress, ``nu = 0``) with a hyperelastic model, started from its first mode
  through ``omphys run``, moves as the linear bar
  (``u(L/2, t) = A cos(w t) + (V / w) sin(w t)``, ``w = pi c / L``), and its energies
  at the start are the linear closed forms.
- Large amplitude, many periods: a cantilever 1 m x 50 mm (plane stress,
  neo-Hookean, P2) started straight with its first mode's velocity, swinging its
  tip about 0.2 m (rotations of 0.3 rad) for 10 periods at T/40 (25 mm mesh; 20
  periods on a 12.5 mm mesh: 1.9e-13). With no load and
  no damping, ``kinetic + strain`` stays at its start to Newton's tolerance (the
  discrete gradient). The midpoint rule did not: at T/40 Newton failed after 19.5
  periods (``ln J`` of NaN: the energy had blown up), and at T/80 the energy grew by
  6.3 % in 20 periods, faster every period (ADR 0028, note of 2026-12-11).

Each check also holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from functools import partial
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest

from omphys.domain.shared import Identifier
from omphys.domain.study import SolverSettings, Transient
from omphys.infrastructure.engine import single_threaded
from omphys.infrastructure.fenicsx import FenicsxContext
from omphys.infrastructure.fenicsx.nonlinear import newton_options
from omphys.infrastructure.fenicsx.transient import NewtonAlphaStepper
from omphys.infrastructure.gmsh.primitives import GmshPrimitiveMesher
from omphys.interfaces.api import run, validate
from omphys_solid.infrastructure.fenicsx import SolidFenicsxFormulation
from omphys_solid.infrastructure.fenicsx.formulation import with_degree

pytestmark = pytest.mark.integration

E_MMS, NU_MMS, RHO_MMS = 10.0, 0.3, 1.0  # Pa, dimensionless, kg/m^3
LINEAR_SOLVER = {"ksp_type": "preonly", "pc_type": "lu", "pc_factor_mat_solver_type": "mumps"}

MODEL = """\
schema_version: 1
name: hyper_dynamics_mms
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
    properties: {{youngs_modulus: {e} Pa, poissons_ratio: {nu}, density: {rho} kg/m^3}}
physics:
  solid:
    type: solid_mechanics
    options: {{material_model: {model}}}
    dynamics: dynamic
    boundary_conditions:
      - {{type: fixed, boundaries: fixed}}
studies:
  main:
    steps:
      - type: transient
        span: {{end: {end} s, step: {step} s}}
        spectral_radius: {radius}
"""


def _lame(young: float, nu: float) -> tuple[float, float]:
    """Return (lambda, mu), in Pa."""
    return young * nu / ((1 + nu) * (1 - 2 * nu)), young / (2 * (1 + nu))


def _piola(model: str, F: Any, lam: float, mu: float) -> Any:  # noqa: N803
    """The test's own first Piola-Kirchhoff stress, 3x3, in Pa."""
    import ufl

    if model == "neo_hookean":
        inverse_t = ufl.inv(F).T
        return mu * (F - inverse_t) + lam * ufl.ln(ufl.det(F)) * inverse_t
    green = (F.T * F - ufl.Identity(3)) / 2
    return F * (lam * ufl.tr(green) * ufl.Identity(3) + 2 * mu * green)


def _gradient(exact: Any, x: Any, dimension: int) -> Any:
    """3x3 deformation gradient of a displacement expression (plane strain in 2D)."""
    import ufl

    g = ufl.grad(exact)
    if dimension == 3:
        return ufl.Identity(3) + g
    return ufl.as_matrix([[1 + g[0, 0], g[0, 1], 0], [g[1, 0], 1 + g[1, 1], 0], [0, 0, 1]])


def _context(path: Path, degree: int) -> tuple[Any, Any, Any, Transient]:
    """Validate and mesh ``path``; return the context, formulation, setup and step."""
    report = validate(path)
    assert report.model is not None and report.document is not None, report.problems
    mesh = GmshPrimitiveMesher().mesh(report.model, report.document.geometry.source, path.parent)
    setup = report.model.physics[0]
    step = report.model.studies[0].steps[0]
    assert isinstance(step, Transient)
    context = FenicsxContext(report.model, mesh, setup, step)
    return context, SolidFenicsxFormulation(degree), setup, step


def _march(
    context: Any,
    formulation: Any,
    setup: Any,
    step: Transient,
    exact_of: Callable[[Any, Any], Any],
    velocity_of: Callable[[Any, Any], Any],
    loads: Callable[[Any, Any, Any, Any], Any],
    dirichlet: tuple[Identifier, ...],
    prefix: str,
    conserving: bool = True,
) -> tuple[float, int]:
    """Integrate from the exact state at t = 0 to the end of the span; return the L2 error.

    ``exact_of(x, t)`` and ``velocity_of(x, t)`` are UFL vectors of the manufactured
    displacement and velocity; ``loads(context, x, t, v)`` the extra right-hand side; the
    exact displacement is prescribed on ``dirichlet`` at every step. ``conserving``: the
    discrete gradient with ``rho_inf = 1`` (as the backend), else the midpoint rule.
    Returns the error and Newton's iterations.
    """
    import numpy as np
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    forms = formulation.stationary(context, setup)
    space = forms.space
    u = fem.Function(space)
    terms = formulation.nonlinear(context, setup, u)
    assert terms is not None
    domain = context.mesh
    x = ufl.SpatialCoordinate(domain)
    t = context.time
    v = ufl.TestFunction(space)
    forms.L = forms.L + loads(context, x, t, v)
    boundary = fem.Function(space)
    exact = exact_of(x, t)
    interpolated = fem.Expression(exact, space.element.interpolation_points)
    forms.bcs = [fem.dirichletbc(boundary, context.boundary_dofs(space, dirichlet))]

    def update() -> None:
        boundary.interpolate(interpolated)

    start = step.span.start.si_value
    t.value = start
    u.interpolate(interpolated)
    velocity = fem.Function(space)
    velocity.interpolate(fem.Expression(velocity_of(x, t), space.element.interpolation_points))
    settings = SolverSettings(relative_tolerance=1e-12, absolute_tolerance=1e-14)
    stepper = NewtonAlphaStepper(
        forms,
        formulation.mass(context, setup, space),
        t,
        u,
        velocity,
        terms.form,
        step.spectral_radius,
        newton_options(settings, LINEAR_SOLVER),
        prefix,
        update,
        energy=formulation.stored_energy(context, setup, u),
        conserving=partial(formulation.discrete_gradient, context, setup, u)
        if conserving
        else None,
    )
    assert stepper.conserving == (conserving and step.spectral_radius == 1)
    with stepper:
        stepper.start(start)
        times = step.span.times
        for old, new in pairwise(times):
            stepper.advance(new, new - old)
        iterations = stepper.statistics.iterations
    t.value = times[-1]
    weight = x[0] if context.axisymmetric else 1
    degree = space.ufl_element().embedded_superdegree
    dx = ufl.dx(domain=domain, metadata={"quadrature_degree": 2 * degree + 4})
    local = fem.assemble_scalar(fem.form(ufl.inner(u - exact, u - exact) * weight * dx))
    return float(np.sqrt(domain.comm.allreduce(local, op=MPI.SUM))), iterations


# --------------------------------------------------------------------------- MMS in time

OMEGA = 2.0  # rad/s
E_TIME = 1.0  # Pa
"""Young's modulus of the time MMS: its mesh's highest frequency, about 16 rad/s, is then
resolved by the steps (``w_max dt < 1.5``). With 10 Pa (about 50 rad/s) the errors of the
coarse steps scatter about the dt^2 line (rates 1.8 to 2.3 between pairs of steps), from the
undamped mesh modes the step's error excites; they fall as dt^2 again below dt = 1/50 s."""
END = 1.5  # s, s(t) = sin(w t) up to 0.14 past its peak
GRADIENT = ((0.3, -0.4), (0.25, 0.2))
"""G of u = s(t) G x: a rotation of about 0.33 rad with stretches of 0.25 to 0.35."""


@pytest.mark.parametrize(
    ("model", "radius", "conserving"),
    [
        ("neo_hookean", 1.0, True),
        ("neo_hookean", 1.0, False),
        ("saint_venant_kirchhoff", 1.0, True),
        ("saint_venant_kirchhoff", 1.0, False),
        ("neo_hookean", 0.5, False),
    ],
)
def test_time_convergence_of_a_homogeneous_large_deformation(
    model: str, radius: float, conserving: bool, write_model: Callable[[str, str], Path]
) -> None:
    import numpy as np
    import ufl

    g = ufl.as_matrix(GRADIENT)

    def exact(x: Any, t: Any) -> Any:
        return ufl.sin(OMEGA * t) * g * x

    def velocity(x: Any, t: Any) -> Any:
        return OMEGA * ufl.cos(OMEGA * t) * g * x

    def loads(context: Any, x: Any, t: Any, v: Any) -> Any:  # rho s'' G x; Div P = 0
        force = -RHO_MMS * OMEGA**2 * ufl.sin(OMEGA * t) * g * x
        return ufl.dot(force, v) * context.dx()

    steps = (16, 32, 64)
    errors, iterations = [], []
    for n in steps:
        text = MODEL.format(
            space="2d",
            primitive="rectangle",
            size="[1 m, 1 m]",
            fixed="[xmin, ymin, ymax]",
            max_size=0.25,
            e=E_TIME,
            nu=NU_MMS,
            rho=RHO_MMS,
            model=model,
            end=END,
            step=END / n,
            radius=radius,
        )
        path = write_model(f"hyper_dyn_time_{model}_{radius}_{conserving}_{n}", text)
        context, formulation, setup, step = _context(path, 1)
        with single_threaded():
            error, its = _march(
                context,
                formulation,
                setup,
                step,
                exact,
                velocity,
                loads,
                (Identifier("fixed"), Identifier("fed")),
                f"hyper_dyn_time_{n}_",
                conserving,
            )
        errors.append(error)
        iterations.append(its)
    rate = np.polyfit(np.log(END / np.array(steps)), np.log(errors), 1)[0]
    print(
        f"MMS time {model} rho_inf {radius} conserving {conserving}: rate {rate:.2f}, "
        f"errors {errors}, Newton {iterations}"
    )
    assert rate == pytest.approx(2, abs=0.15), (rate, errors)


# --------------------------------------------------------------------------- MMS in space

SPACE_CASES = {  # space, primitive, size, sides held fixed, mesh divisions
    "plane_strain": ("2d", "rectangle", "[1 m, 1 m]", "[xmin, ymin, ymax]", (8, 16, 32)),
    "3d": ("3d", "box", "[1 m, 1 m, 1 m]", "[xmin, ymin, ymax, zmin, zmax]", (4, 8, 16)),
}


def _shape(case: str, x: Any) -> Any:
    """U(x) of the static MMS, in m (displacement gradients up to about 0.5)."""
    import ufl

    if case == "3d":
        return ufl.as_vector(
            [
                ufl.sin(ufl.pi * x[0]) * ufl.cos(x[1]) * ufl.exp(x[2]) / 20,
                (x[0] ** 2 * x[2] + ufl.sin(x[1])) / 10,
                ufl.cos(ufl.pi * x[1]) * x[0] * x[2] / 10,
            ]
        )
    return ufl.as_vector(
        [
            (ufl.sin(ufl.pi * x[0]) * ufl.sin(ufl.pi * x[1]) + x[0] ** 2) / 10,
            (ufl.cos(ufl.pi * x[0]) * ufl.sin(2 * x[1]) + x[0] * x[1]) / 10,
        ]
    )


@pytest.mark.parametrize(
    ("case", "model", "degree"),
    [
        ("plane_strain", "neo_hookean", 1),
        ("plane_strain", "neo_hookean", 2),
        ("plane_strain", "saint_venant_kirchhoff", 1),
        ("plane_strain", "saint_venant_kirchhoff", 2),
        ("3d", "neo_hookean", 1),
    ],
)
def test_space_convergence_of_a_large_displacement_in_motion(
    case: str, model: str, degree: int, write_model: Callable[[str, str], Path]
) -> None:
    import numpy as np
    import ufl

    space, primitive, size, fixed, divisions = SPACE_CASES[case]
    lam, mu = _lame(E_MMS, NU_MMS)
    dimension = 3 if case == "3d" else 2

    def exact(x: Any, t: Any) -> Any:
        return (1 + t) / 2 * _shape(case, x)

    def velocity(x: Any, t: Any) -> Any:
        return _shape(case, x) / 2

    def loads(context: Any, x: Any, t: Any, v: Any) -> Any:  # -Div P; P N on the fed side
        P = _piola(model, _gradient(exact(x, t), x, dimension), lam, mu)  # noqa: N806
        plane = P if dimension == 3 else ufl.as_matrix([[P[0, 0], P[0, 1]], [P[1, 0], P[1, 1]]])
        n = ufl.FacetNormal(context.mesh)
        quadrature = 2 * degree + 4
        return ufl.dot(-ufl.div(plane), v) * with_degree(context.dx(), quadrature) + ufl.dot(
            plane * n, v
        ) * with_degree(context.ds([Identifier("fed")]), quadrature)

    errors = []
    for n in divisions:
        text = MODEL.format(
            space=space,
            primitive=primitive,
            size=size,
            fixed=fixed,
            max_size=1 / n,
            e=E_MMS,
            nu=NU_MMS,
            rho=RHO_MMS,
            model=model,
            end=1.0,
            step=0.25,
            radius=1,
        )
        path = write_model(f"hyper_dyn_space_{case}_{model}_{degree}_{n}", text)
        context, formulation, setup, step = _context(path, degree)
        with single_threaded():
            error, _ = _march(
                context,
                formulation,
                setup,
                step,
                exact,
                velocity,
                loads,
                (Identifier("fixed"),),
                f"hyper_dyn_space_{n}_",
                conserving=False,
            )
        errors.append(error)
    rate = np.polyfit(np.log(1 / np.array(divisions)), np.log(errors), 1)[0]
    print(f"MMS space {case} {model} P{degree}: rate {rate:.2f}, errors {errors}")
    assert rate == pytest.approx(degree + 1, abs=0.2), (rate, errors)


# --------------------------------------------------------------------------- free vibration

E = 200e9  # Pa
RHO = 7850.0  # kg/m^3
C = math.sqrt(E / RHO)  # m/s
L = 1.0  # m
H = 0.01  # m, height of the bar; results are per metre of depth
W = math.pi * C / L  # rad/s, first mode of the fixed-fixed bar
PERIOD = 2 * math.pi / W  # s


def _bar(model: str, amplitude: float, speed: float, periods: int, steps: int) -> str:
    """The fixed-fixed bar started from its first mode (displacement and velocity)."""
    return f"""\
schema_version: 1
name: bar_hyperelastic_vibration
geometry:
  space: 2d
  regions: [bar]
  boundaries: [left, right, bottom, top]
  source:
    primitive: rectangle
    size: [{L} m, {H} m]
    sides: {{left: xmin, right: xmax, bottom: ymin, top: ymax}}
mesh: {{max_size: 0.025 m}}
materials:
  steel:
    regions: bar
    properties: {{youngs_modulus: {E} Pa, poissons_ratio: 0, density: {RHO} kg/m^3}}
physics:
  solid:
    type: solid_mechanics_plane_stress
    options: {{material_model: {model}}}
    discretization: {{degree: 2}}
    dynamics: dynamic
    boundary_conditions:
      - {{type: prescribed_displacement, boundaries: [left, right], displacement_x: 0 m}}
      - {{type: prescribed_displacement, boundaries: [bottom, top], displacement_y: 0 m}}
    initial:
      displacement_x: {{expression: "{amplitude}[m] * sin(pi * x / {L}[m])"}}
      velocity_x: {{expression: "{speed}[m/s] * sin(pi * x / {L}[m])"}}
studies:
  main:
    steps:
      - type: transient
        span: {{end: {periods * PERIOD} s, step: {PERIOD / steps} s}}
        spectral_radius: 1
        solver: {{relative_tolerance: 1e-12}}
probes:
  middle: {{point: [{L / 2} m, 5 mm]}}
"""


@pytest.mark.parametrize("model", ["neo_hookean", "saint_venant_kirchhoff"])
def test_small_amplitude_vibration_is_the_linear_one(
    model: str,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    amplitude, speed = 1e-5, 0.1  # m, m/s: strains of 3e-5
    name = f"bar_small_{model}"
    report = run(write_model(name, _bar(model, amplitude, speed, 1, 100)), shared_dir / name)
    assert report.ok, [str(p) for p in report.problems]
    rows = probe_rows(shared_dir / name / "main_solid_probes.csv")
    times = [float(r["time [s]"]) for r in rows]
    middle = [float(r["displacement[0] [m]"]) for r in rows]
    size = math.hypot(amplitude, speed / W)
    exact = [amplitude * math.cos(W * t) + speed / W * math.sin(W * t) for t in times]
    error = max(abs(u - x) for u, x in zip(middle, exact, strict=True)) / size
    [entry] = report.manifest["engine"]["dynamics"]
    assert entry["nonlinear"] is True
    assert entry["energy_conserving"] is True
    deviation, _ = _deviations(report)
    drift = max(abs(d) for d in deviation)
    first = entry["energies"][0]
    kinetic = RHO * H * speed**2 * L / 4
    strain = E * H * (math.pi * amplitude) ** 2 / (4 * L)
    print(
        f"small amplitude {model}: error {error:.2e}, "
        f"kinetic {first['kinetic_J'] / kinetic - 1:.2e}, "
        f"strain {first['strain_J'] / strain - 1:.2e}, energy drift {drift:.2e}"
    )
    # psi of neo-Hookean from C (tr C - 3, ln det C) carries a round-off of about 1e-16 mu,
    # against psi of order mu 1e-9 at these strains (measured drift 1.5e-8; 3.9e-13 for SVK)
    assert drift < (1e-9 if model == "saint_venant_kirchhoff" else 1e-6)
    assert middle[0] == pytest.approx(amplitude, rel=1e-6)
    assert error < 5e-3  # as the linear bar: the scheme's phase error at T/100
    assert first["kinetic_J"] == pytest.approx(kinetic, rel=1e-6)
    assert first["strain_J"] == pytest.approx(strain, rel=1e-3)  # O(strain) nonlinearity
    assert report.manifest["engine"]["newton_iterations"] > 0


def _deviations(report: Any) -> tuple[list[float], float]:
    """Times and relative deviations of kinetic + strain from the start; and E_0, in J/m."""
    [entry] = report.manifest["engine"]["dynamics"]
    rows = entry["energies"]
    totals = [e["kinetic_J"] + e["strain_J"] for e in rows]
    assert all(abs(e["work_J"]) < 1e-12 * totals[0] for e in rows)
    assert all(e["dissipated_J"] == 0.0 for e in rows)
    return [(total - totals[0]) / totals[0] for total in totals], totals[0]


BETA = 1.8751040687119611  # first root of cos(b) cosh(b) = -1
SIGMA = (math.cosh(BETA) + math.cos(BETA)) / (math.sinh(BETA) + math.sin(BETA))
DEPTH = 0.05  # m
F1 = BETA**2 / (2 * math.pi * L**2) * math.sqrt(E * DEPTH**2 / (12 * RHO))  # Hz, Euler-Bernoulli
SWING = 0.2  # m, about the tip's amplitude: rotations of about 0.3 rad


def _swinging(periods: int, steps: int) -> str:
    """A clamped cantilever started straight with the first mode's velocity (tip ``w SWING``)."""
    b = f"{BETA / L}/1[m]*x"
    ch, sh = f"(exp({b}) + exp(-{b}))/2", f"(exp({b}) - exp(-{b}))/2"
    tip = math.cosh(BETA) - math.cos(BETA) - SIGMA * (math.sinh(BETA) - math.sin(BETA))
    speed = 2 * math.pi * F1 * SWING / tip  # m/s
    shape = f"{ch} - cos({b}) - {SIGMA}*({sh} - sin({b}))"
    return f"""\
schema_version: 1
name: cantilever_swinging
geometry:
  space: 2d
  regions: [beam]
  boundaries: [left]
  source:
    primitive: rectangle
    size: [{L} m, {DEPTH} m]
    sides: {{left: xmin}}
mesh: {{max_size: 25 mm}}
materials:
  steel:
    regions: beam
    properties: {{youngs_modulus: {E} Pa, poissons_ratio: 0.3, density: {RHO} kg/m^3}}
physics:
  solid:
    type: solid_mechanics_plane_stress
    options: {{material_model: neo_hookean}}
    discretization: {{degree: 2}}
    dynamics: dynamic
    boundary_conditions:
      - {{type: fixed, boundaries: left}}
    initial:
      velocity_y: {{expression: "{speed}[m/s] * ({shape})"}}
studies:
  main:
    steps:
      - type: transient
        span: {{end: {periods / F1} s, step: {1 / (F1 * steps)} s}}
        spectral_radius: 1
        solver: {{relative_tolerance: 1e-12}}
probes:
  tip: {{point: [{L} m, {DEPTH / 2} m]}}
"""


def test_large_amplitude_energy_is_conserved(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    periods, steps = 10, 40  # 20 periods on a 12.5 mm mesh: 1.9e-13 (28 min loaded)
    report = run(write_model("swinging", _swinging(periods, steps)), shared_dir / "swinging")
    assert report.ok, [str(p) for p in report.problems]
    [entry] = report.manifest["engine"]["dynamics"]
    assert entry["energy_conserving"] is True
    deviation, total = _deviations(report)
    rows = probe_rows(shared_dir / "swinging" / "main_solid_probes.csv")
    tip = max(abs(float(r["displacement[1] [m]"])) for r in rows)
    largest = max(abs(d) for d in deviation)
    print(
        f"swinging cantilever T/{steps}, {periods} periods: E0 {total:.4e} J/m, tip up to "
        f"{tip:.3f} m, largest deviation {largest:.3e}, end {deviation[-1]:.3e}, "
        f"Newton {report.manifest['engine']['newton_iterations']}"
    )
    assert len(deviation) == periods * steps + 1
    assert tip > 0.75 * SWING  # a large rotation
    assert largest < 1e-9  # Newton's tolerance, not the scheme's O(dt^2)
