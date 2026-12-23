"""Transient laminar flow against exact solutions, with backward Euler and BDF2 (ADR 0033).

- **Taylor-Green vortex** (G. I. Taylor and A. E. Green, Proc. R. Soc. A 158, 1937), an exact
  decaying solution of the Navier-Stokes equations, its velocity given on every boundary at
  every instant: order in time of the velocity and of the pressure. Without the convective
  term the same velocity solves the Stokes equations, with a constant pressure.
- **Start-up of Poiseuille flow** from rest under a constant pressure drop, plane and in a
  pipe: the solution is a Fourier or a Bessel series, derived by separation of variables.
- A vortex in a closed box without forces: its kinetic energy never grows.
- A stationary step followed by a transient one: nothing moves.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import replace
from itertools import pairwise
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from omphys.domain.study import AdaptiveStepping, StepStatistics, TimeScheme, Transient
from omphys.infrastructure.fenicsx.backend import _set_start, petsc_options
from omphys.infrastructure.fenicsx.context import FenicsxContext
from omphys.infrastructure.fenicsx.fields_transient import SCHEMES, FieldStepper, march
from omphys.infrastructure.gmsh.primitives import GmshPrimitiveMesher
from omphys.interfaces.api import run, validate
from omphys_flow.infrastructure.fenicsx import FLOW_FENICSX

pytestmark = pytest.mark.integration

RHO, MU = 2.0, 0.1  # kg/m^3, Pa s
RATE = 2 * MU / RHO * math.pi**2  # 1/s, decay of the Taylor-Green velocity in a unit square

BOX = """\
schema_version: 1
name: box
geometry:
  space: 2d
  regions: [fluid]
  boundaries: [wall]
  source:
    primitive: rectangle
    size: [1 m, 1 m]
    sides: {{wall: [xmin, xmax, ymin, ymax]}}
mesh: {{max_size: {size} m}}
materials:
  m: {{regions: fluid, properties: {{density: {rho} kg/m^3, dynamic_viscosity: {mu} Pa*s}}}}
physics:
  flow:
    type: laminar_flow
    discretization: {{degree: {degree}}}
    options: {{inertia: {inertia}}}
    boundary_conditions:
{conditions}
    initial:
      velocity_x: {{expression: "{x}"}}
      velocity_y: {{expression: "{y}"}}
studies:
  main:
    steps:
      - type: transient
        scheme: {scheme}
        span: {{end: {end} s, step: {step} s}}
"""


def _box(x: str, y: str, given: bool, **values: Any) -> str:
    """Model of a unit square with an initial velocity, also given on the walls or not."""
    conditions = "      - {type: wall, boundaries: wall}"
    if given:
        conditions = f"""\
      - type: inlet_velocity
        boundaries: wall
        velocity_x: {{expression: "({x})*exp(-{RATE!r}[1/s]*t)"}}
        velocity_y: {{expression: "({y})*exp(-{RATE!r}[1/s]*t)"}}"""
    settings = {"size": 0.125, "rho": RHO, "mu": MU, "degree": 3, "inertia": "true"}
    return BOX.format(conditions=conditions, x=x, y=y, **{**settings, **values})


class Flow:
    """A flow marched by the stepper itself, so a test reads the fields at every instant."""

    def __init__(self, path: Path) -> None:
        report = validate(path)
        assert report.model is not None and report.document is not None, report.problems
        model = report.model
        mesh = GmshPrimitiveMesher().mesh(model, report.document.geometry.source, path.parent)
        step = model.studies[0].steps[0]
        assert isinstance(step, Transient)
        self.step = step
        self.setup = model.physics[0]
        self.mesh = mesh
        self.model = model

    def march(
        self,
        step: Transient,
        observe: Callable[[FieldStepper, float], None] = lambda _, __: None,
    ) -> tuple[FieldStepper, StepStatistics | None]:
        context = FenicsxContext(self.model, self.mesh, self.setup, step)
        context.time.value = 0.0
        forms = FLOW_FENICSX.fields(context, self.setup)
        options = petsc_options(step.solver)
        stepper = FieldStepper(
            context, forms, step.solver, options, f"test_{id(step)}_", SCHEMES[step.scheme]
        )
        _set_start(stepper.u[0], context, None, None)
        counts = march(stepper, step, lambda _: None, lambda t: observe(stepper, t))
        stepper.close()
        return stepper, counts


def _norm(form: Any) -> float:
    from dolfinx import fem
    from mpi4py import MPI

    compiled = fem.form(form)
    return math.sqrt(abs(compiled.mesh.comm.allreduce(fem.assemble_scalar(compiled), MPI.SUM)))


def _steps(step: Transient, count: int) -> Transient:
    """Return ``step`` with ``count`` steps over the same span."""
    from omphys.domain.shared import Quantity

    end = step.span.end.si_value
    return replace(step, span=replace(step.span, step=Quantity.of(end / count, "s")))


TAYLOR_GREEN = ("1[m/s]*sin(pi*x/1[m])*cos(pi*y/1[m])", "-1[m/s]*cos(pi*x/1[m])*sin(pi*y/1[m])")


def _taylor_green(stepper: FieldStepper, at: float, inertia: bool) -> tuple[float, float]:
    """Errors in L2 of the velocity (m/s m) and the pressure (Pa m) at ``at`` (s)."""
    import ufl

    u, p = stepper.u
    x = ufl.SpatialCoordinate(u.function_space.mesh)
    X, Y = ufl.pi * x[0], ufl.pi * x[1]  # noqa: N806
    decay = math.exp(-RATE * at)
    exact = decay * ufl.as_vector([ufl.sin(X) * ufl.cos(Y), -ufl.cos(X) * ufl.sin(Y)])
    level = RHO / 4 * decay**2 * (ufl.cos(2 * X) + ufl.cos(2 * Y)) if inertia else 0.0
    return (
        _norm(ufl.inner(u - exact, u - exact) * ufl.dx),
        _norm((p - level) ** 2 * ufl.dx),
    )


@pytest.mark.parametrize("inertia", [True, False])
@pytest.mark.parametrize(("scheme", "order"), [("backward_euler", 1), ("bdf2", 2)])
def test_taylor_green_order_in_time(
    scheme: str, order: int, inertia: bool, write_model: Callable[[str, str], Path]
) -> None:
    text = _box(
        *TAYLOR_GREEN, given=True, scheme=scheme, end=0.3, step=0.05, inertia=str(inertia).lower()
    )
    flow = Flow(write_model(f"tg_{scheme}_{inertia}", text))
    counts = (4, 8, 16)
    fine = replace(_steps(flow.step, 64), scheme=TimeScheme.BDF2)
    reference, _ = flow.march(fine)  # on the same mesh, so only the error in time is left
    floor = _taylor_green(reference, 0.3, inertia)
    found = []
    for count in counts:
        starts: list[tuple[float, float]] = []

        def first(stepper: FieldStepper, at: float, into: list[Any] = starts) -> None:
            if at == 0.0:
                into.append(_taylor_green(stepper, at, inertia))

        stepper, _ = flow.march(_steps(flow.step, count), first)
        import ufl

        found.append(
            [
                _norm(ufl.inner(a - b, a - b) * ufl.dx)
                for a, b in zip(stepper.u, reference.u, strict=True)
            ]
        )
        print(f"{scheme} inertia {inertia} {count} steps: time error {found[-1]}, start {starts}")
        assert starts[0][0] < 2e-4  # the projected initial velocity
        assert starts[0][1] < (0.01 if inertia else 2e-3)  # and the pressure that follows
    rates = [
        [math.log2(a / b) for a, b in zip(coarse, fine, strict=True)]
        for coarse, fine in pairwise(found)
    ]
    print(f"Taylor-Green {scheme} inertia {inertia}: rates {rates}; mesh error {floor}")
    assert floor[0] < 5e-4
    assert rates[-1][0] == pytest.approx(order, abs=0.2)
    if inertia:
        assert rates[-1][1] == pytest.approx(order, abs=0.25)


def test_adaptive_steps_follow_the_tolerance(write_model: Callable[[str, str], Path]) -> None:
    text = _box(*TAYLOR_GREEN, given=True, scheme="bdf2", end=0.8, step=0.4)
    flow = Flow(write_model("tg_adaptive", text))
    errors = []
    for scheme in (TimeScheme.BACKWARD_EULER, TimeScheme.BDF2):
        for tolerance in (1e-3, 1e-4):
            step = replace(
                flow.step, scheme=scheme, adaptive=AdaptiveStepping(tolerance=tolerance)
            )
            seen: list[float] = []
            stepper, counts = flow.march(step, lambda _, t, seen=seen: seen.append(t))
            assert counts is not None
            error = _taylor_green(stepper, 0.8, True)
            errors.append(error[0])
            print(f"{scheme.value} tolerance {tolerance}: error {error}, {counts}")
            assert 0.4 in seen and seen[-1] == 0.8
            assert error[0] < 40 * tolerance  # local errors add up over the steps
            assert counts.accepted < (400 if scheme is TimeScheme.BACKWARD_EULER else 60)
    assert errors[1] < errors[0] / 2 and errors[3] < errors[2] / 2


CHANNEL = """\
schema_version: 1
name: start_up
geometry:
  space: {space}
  regions: [fluid]
  boundaries: [wall, left, right]
  source:
    primitive: rectangle
    size: {size}
    sides: {sides}
mesh: {{max_size: 0.125 m}}
materials:
  m: {{regions: fluid, properties: {{density: 2 kg/m^3, dynamic_viscosity: 0.1 Pa*s}}}}
physics:
  flow:
    type: laminar_flow
    boundary_conditions:
      - {{type: wall, boundaries: wall}}
      - {{type: outlet, boundaries: left, pressure: 0.5 Pa}}
      - {{type: outlet, boundaries: right}}
    initial: {{velocity: 0 m/s}}
probes:
  axis: {{point: {axis}}}
  side: {{point: {side}}}
studies:
  main:
    steps:
      - {{type: transient, scheme: {scheme}, span: {{end: 2 s, step: 0.05 s}}}}
output: {{boundary_series: true}}
"""
DROP = 0.5  # Pa over 1 m


def _plane(y: float, t: float) -> tuple[float, float]:
    """Velocity (m/s) at the height ``y`` of a channel 1 m high, and its slope at the wall."""
    u = DROP / (2 * MU) * y * (1 - y)
    slope = DROP / (2 * MU)
    for n in range(1, 60, 2):
        decay = math.exp(-MU / RHO * (n * math.pi) ** 2 * t)
        u -= 4 * DROP / (MU * (n * math.pi) ** 3) * math.sin(n * math.pi * y) * decay
        slope -= 4 * DROP / (MU * (n * math.pi) ** 2) * decay
    return u, slope


def _bessel(order: int, x: float) -> float:
    """Bessel function ``J_order`` from its integral; the trapezoidal rule is exact here."""
    angles = np.linspace(0, 2 * np.pi, 400, endpoint=False)
    return float(np.mean(np.cos(order * angles - x * np.sin(angles))))


def _bessel_zeros(count: int) -> list[float]:
    """Return the first zeros of ``J_0``, by Newton's method (``J_0' = -J_1``)."""
    zeros = []
    for k in range(1, count + 1):
        x = (k - 0.25) * math.pi
        for _ in range(8):
            x += _bessel(0, x) / _bessel(1, x)
        zeros.append(x)
    return zeros


ZEROS = _bessel_zeros(40)


def _pipe(r: float, t: float) -> tuple[float, float]:
    """Velocity (m/s) at the radius ``r`` of a pipe of radius 1 m, and its slope inwards."""
    u, slope = DROP / (4 * MU) * (1 - r**2), DROP / (2 * MU)
    for zero in ZEROS:
        factor = 2 * DROP / (MU * zero**3) * math.exp(-MU / RHO * zero**2 * t)
        u -= factor * _bessel(0, zero * r) / _bessel(1, zero)
        slope -= factor * zero
    return u, slope


@pytest.mark.parametrize(("scheme", "largest"), [("backward_euler", 2.5e-2), ("bdf2", 3e-3)])
@pytest.mark.parametrize("shape", ["plane", "pipe"])
def test_start_up_of_poiseuille_flow(
    shape: str,
    scheme: str,
    largest: float,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    if shape == "plane":
        values = {
            "space": "2d",
            "size": "[1 m, 1 m]",
            "sides": "{wall: [ymin, ymax], left: xmin, right: xmax}",
            "axis": "[0.5 m, 0.5 m]",
            "side": "[0.25 m, 0.125 m]",
        }
        exact, places, component = _plane, {"axis": 0.5, "side": 0.125}, "x"
        pressures = {"axis": 0.25, "side": 0.375}
    else:
        values = {
            "space": "2d_axisymmetric",
            "size": "[1 m, 1 m]",
            "sides": "{wall: xmax, left: ymin, right: ymax}",
            "axis": "[0 m, 0.5 m]",
            "side": "[0.875 m, 0.25 m]",
        }
        exact, places, component = _pipe, {"axis": 0.0, "side": 0.875}, "z"
        pressures = {"axis": 0.25, "side": 0.375}
    name = f"start_up_{shape}_{scheme}"
    path = write_model(name, CHANNEL.format(scheme=scheme, **values))
    report = run(path, shared_dir / name)
    assert report.ok and report.result is not None, report.problems
    files = {p.field: shared_dir / name / Path(p.file).name for p in report.result.probes}
    speed, level = files["velocity"], files["pressure"]
    index = 0 if component == "x" else 1
    rows = probe_rows(speed)
    terminal = exact(0.0 if shape == "pipe" else 0.5, 1e9)[0]
    worst = 0.0
    for row in rows:
        value = exact(places[row["probe"]], float(row["time [s]"]))[0]
        worst = max(worst, abs(float(row[f"velocity[{index}] [m/s]"]) - value) / terminal)
    off = [
        (float(row["time [s]"]), abs(float(row["pressure [Pa]"]) - pressures[row["probe"]]) / DROP)
        for row in probe_rows(level)
    ]
    at_start = max(v for at, v in off if at == 0)
    later = max(v for at, v in off if at > 0)
    found = {(q.name, q.boundary): (q.value, q.time) for q in report.result.boundary_quantities}
    force, at = found[f"force_{component}", "wall"]
    wall = (2.0 if shape == "plane" else 2 * math.pi) * MU * exact(0.0, 2.0)[1]
    print(
        f"{name}: velocity off by {worst:.2e}, pressure {at_start:.1e} at the start and "
        f"{later:.1e} later, force {force / wall - 1:.1e}"
    )
    assert len(rows) == 2 * 41
    assert worst < largest
    # The pressure is linear at every instant; the boundary layer is thinner than a cell at first.
    assert at_start < 2e-3
    assert later < 2e-3
    assert at == 2.0
    assert force == pytest.approx(wall, rel=2 * largest)
    [history] = [
        h
        for h in report.result.boundary_series
        if (h.name, h.boundary) == (f"force_{component}", "wall")
    ]
    if scheme == "bdf2":  # its flows are of the instant, not of a step
        assert set(history.intervals) == {None}
    else:
        assert history.intervals == pytest.approx([0.05] * 40)
    series = {round(at, 9): value for at, value in zip(history.times, history.values, strict=True)}
    assert len(series) == 40
    assert series[2.0] == pytest.approx(force, rel=1e-9)
    for instant in (0.5, 1.0):  # the drag grows with the flow
        expected = wall * exact(0.0, instant)[1] / exact(0.0, 2.0)[1]
        assert series[instant] == pytest.approx(expected, rel=3 * largest)
    leaving = found["volumetric_flow", "right"][0]
    assert leaving == pytest.approx(-found["volumetric_flow", "left"][0], rel=1e-9)


@pytest.mark.parametrize("scheme", ["backward_euler", "bdf2"])
def test_kinetic_energy_never_grows_without_forces(
    scheme: str, write_model: Callable[[str, str], Path]
) -> None:
    """A vortex between walls at rest (Re 200 at the start) only slows down."""
    import ufl

    x = "3[m/s]*sin(pi*x/1[m])^2*sin(2*pi*y/1[m])"
    y = "-3[m/s]*sin(2*pi*x/1[m])*sin(pi*y/1[m])^2"
    text = _box(x, y, given=False, scheme=scheme, end=2, step=0.05, degree=2, mu=0.03, size=0.0625)
    flow = Flow(write_model(f"vortex_{scheme}", text))
    energies: list[float] = []
    means: list[float] = []

    def observe(stepper: FieldStepper, _: float) -> None:
        u, p = stepper.u
        energies.append(_norm(RHO / 2 * ufl.inner(u, u) * ufl.dx) ** 2)
        means.append(_mean(p))

    stepper, _ = flow.march(flow.step, observe)
    print(f"{scheme}: energy {energies[0]:.4g} to {energies[-1]:.4g} J/m; moved {stepper.moved}")
    assert len(energies) == 41
    assert all(after < before for before, after in pairwise(energies))
    assert stepper.moved < 5e-3
    assert max(abs(m) for m in means) < 1e-9  # closed: the pressure has zero mean


def _mean(function: Any) -> float:
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    form = fem.form(function * ufl.dx)
    return float(form.mesh.comm.allreduce(fem.assemble_scalar(form), MPI.SUM))


LID = """\
schema_version: 1
name: lid
geometry:
  space: 2d
  regions: [fluid]
  boundaries: [wall, lid]
  source:
    primitive: rectangle
    size: [1 m, 1 m]
    sides: {wall: [xmin, xmax, ymin], lid: ymax}
mesh: {max_size: 0.125 m}
materials:
  m: {regions: fluid, properties: {density: 1 kg/m^3, dynamic_viscosity: 0.02 Pa*s}}
physics:
  flow:
    type: laminar_flow
    boundary_conditions:
      - {type: wall, boundaries: wall}
      - {type: wall, boundaries: lid, wall_velocity_x: 1 m/s}
      - {type: pressure_point, boundaries: wall, point_x: 0 m, point_y: 0 m, pressure: 3 Pa}
    INITIAL
probes:
  middle: {point: [0.5 m, 0.25 m]}
  corner: {point: [0 m, 0 m]}
studies:
  main:
    steps: [STEPS]
"""


def test_a_steady_flow_stays_and_a_start_from_rest_reaches_it(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    """A stationary step then a transient one; and the same lid moved suddenly over rest."""
    held = "{type: stationary}, {type: transient, scheme: bdf2, span: {end: 1 s, step: 0.25 s}}"
    long = (
        "{type: transient, scheme: bdf2, span: {end: 60 s, step: 10 s}, "
        "adaptive: {tolerance: 1.0e-3}}"
    )
    histories = {}
    for name, steps, initial in (("held", held, ""), ("rest", long, "initial: {velocity: 0 m/s}")):
        path = write_model(name, LID.replace("STEPS", steps).replace("INITIAL", initial))
        report = run(path, shared_dir / name)
        assert report.ok and report.result is not None, report.problems
        files = {shared_dir / name / Path(p.file).name for p in report.result.probes}
        tables = {f.name: probe_rows(f) for f in sorted(files)}
        histories[name] = {
            f: [
                [float(v) for k, v in row.items() if k != "probe"]
                for row in rows
                if row["probe"] == "middle"
            ]
            for f, rows in tables.items()
        }
        corner = [
            float(row["pressure [Pa]"])
            for rows in tables.values()
            for row in rows
            if "pressure [Pa]" in row and row["probe"] == "corner"
        ]
        assert corner and np.allclose(corner, 3.0)  # the level of pressure_point, always
        notes = " ".join(report.result.info.get("notes", ()))
        assert ("changed by" in notes) == (name == "rest"), notes
    held_rows = histories["held"]
    steady = {
        n.split("_flow")[1]: np.array(r[-1][1:]) for n, r in held_rows.items() if "step1" in n
    }
    for name, rows in held_rows.items():
        if "step2" not in name:
            continue
        for row in rows:
            assert np.allclose(row[1:], steady[name.split("_flow")[1]], rtol=1e-6, atol=1e-8)
    for name, rows in histories["rest"].items():
        reached = steady[name.split("_flow")[1]]
        print(name, "from rest", rows[-1][1:], "steady", reached.tolist())
        assert np.allclose(rows[-1][1:], reached, atol=2e-4 * max(1.0, np.abs(reached).max()))
