"""Adaptive time stepping (ADR 0023): order in the tolerance, output instants, Newton, retries.

With error-per-step control a scheme of order p takes steps
dt ~ tol^(1/(p+1)), so the global error scales as tol^(p/(p+1)): 1/2 for
backward Euler and 2/3 for Crank-Nicolson. The MMS problem of
``test_heat_transient`` (u = 300 + 50 sin(pi x) cos(t), P2 elements fine
enough that the spatial error is negligible) checks both exponents. A
cooling slab checks that the output instants are hit exactly and the error
against the Fourier series; lumped radiative cooling checks a Newton
transient; a stepper that fails above a step checks the retries.

Measured (serial): MMS backward Euler, tol 1e-4/1e-5/1e-6: L2 error
2.9e-2/9.6e-3/2.8e-3 (exponent 0.51) in 20/65/199 steps; Crank-Nicolson,
tol 1e-6/1e-7/1e-8: 3.7e-4/5.0e-5/1.2e-5 (exponent 0.74) in 15/30/59 steps.
Cooling slab, tol 1e-5: centre within 0.1 K (Euler, 491 steps) and 0.014 K
(Crank-Nicolson, 84 steps, the first of 3e-5 s) of the series; lumped
radiative cooling, Crank-Nicolson, tol 1e-6: 1e-3 K off in 57 steps.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.application.ports.simulation import SimulationError
from omphys.domain.study import StepStatistics, Transient
from omphys.infrastructure.fenicsx import FenicsxContext, integrate
from omphys.infrastructure.gmsh.primitives import GmshPrimitiveMesher
from omphys.interfaces.api import run, validate
from omphys_heat.infrastructure.fenicsx import HeatFenicsxFormulation
from omphys_heat.infrastructure.fenicsx.formulation import STEFAN_BOLTZMANN as SIGMA

pytestmark = pytest.mark.integration

MMS = """\
schema_version: 1
name: mms_adaptive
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
      thermal_conductivity: 1 W/(m*K)
      density: 1 kg/m^3
      heat_capacity: 1 J/(kg*K)
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: [left, right], temperature: 300 K}}
    initial: {{temperature: 300 K}}
studies:
  main:
    steps:
      - type: transient
        span: {{end: 1 s, step: 0.5 s}}
        scheme: {scheme}
        adaptive: {{tolerance: {tolerance}}}
"""


def _mms_error(path: Path) -> tuple[float, StepStatistics]:
    """L2 error at t = 1 s of u = 300 + 50 sin(pi x) cos(t), P2, and the step counts."""
    import numpy as np
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    report = validate(path)
    assert report.model is not None and report.document is not None, report.problems
    model = report.model
    mesh = GmshPrimitiveMesher().mesh(model, report.document.geometry.source, path.parent)
    setup = model.physics[0]
    step = model.studies[0].steps[0]
    assert isinstance(step, Transient) and step.adaptive is not None
    context = FenicsxContext(model, mesh, setup, step)
    formulation = HeatFenicsxFormulation(2)
    forms = formulation.stationary(context, setup)
    mass = formulation.mass(context, setup, forms.space)

    x, t = ufl.SpatialCoordinate(context.mesh), context.time
    exact = 300 + 50 * ufl.sin(ufl.pi * x[0]) * ufl.cos(t)
    source = 50 * ufl.sin(ufl.pi * x[0]) * (ufl.pi**2 * ufl.cos(t) - ufl.sin(t))  # rho c_p = k = 1
    forms.L = forms.L + source * ufl.TestFunction(forms.space) * context.dx()

    state = fem.Function(forms.space)
    context.time.value = 0.0
    state.interpolate(fem.Expression(exact, forms.space.element.interpolation_points))
    written: list[float] = []

    def write(at: float, _: Any) -> None:
        written.append(at)

    steps = StepStatistics()
    options = {"ksp_type": "preonly", "pc_type": "lu"}
    integrate(context, forms, mass, state, step, options, f"amms_{path.stem}_", write, steps=steps)
    assert written == [0.0, 0.5, 1.0]  # exactly, not approximately
    assert float(context.time.value) == 1.0

    dx = ufl.dx(domain=context.mesh, metadata={"quadrature_degree": 8})
    local = fem.assemble_scalar(fem.form((state - exact) ** 2 * dx))
    return float(np.sqrt(context.mesh.comm.allreduce(local, op=MPI.SUM))), steps


@pytest.mark.parametrize(
    ("scheme", "tolerances", "order"),
    [
        ("backward_euler", (1e-4, 1e-5, 1e-6), 1),
        ("crank_nicolson", (1e-6, 1e-7, 1e-8), 2),
    ],
)
def test_error_scales_with_the_tolerance(
    scheme: str,
    tolerances: tuple[float, ...],
    order: int,
    write_model: Callable[[str, str], Path],
) -> None:
    import numpy as np

    runs = [
        _mms_error(write_model(f"amms_{scheme}_{i}", MMS.format(scheme=scheme, tolerance=tol)))
        for i, tol in enumerate(tolerances)
    ]
    errors = [error for error, _ in runs]
    accepted = [steps.accepted for _, steps in runs]
    rate = np.polyfit(np.log(tolerances), np.log(errors), 1)[0]
    assert rate == pytest.approx(order / (order + 1), abs=0.1), (rate, errors, accepted)
    work = np.polyfit(np.log(tolerances), np.log(accepted), 1)[0]  # steps ~ tol^(-1/(p+1))
    assert work == pytest.approx(-1 / (order + 1), abs=0.12), (work, accepted)
    for error, tolerance in zip(errors, tolerances, strict=True):
        assert error < 350 * math.sqrt(tolerance)  # never far above the per-step scale


SLAB = """\
schema_version: 1
name: {name}
geometry:
  space: 1d
  regions: [slab]
  boundaries: [left, right]
  source: {{primitive: interval, size: [1 cm], sides: {{left: xmin, right: xmax}}}}
mesh: {{max_size: 0.1 mm}}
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
      - {{type: temperature, boundaries: [left, right], temperature: 300 K}}
    initial: {{temperature: 400 K}}
probes:
  centre: {{point: [5 mm]}}
studies:
  main:
    steps:
      - {step}
"""


def _fourier_centre(time: float) -> float:
    """Fourier series for the centre of the 1 cm slab at ``time`` (s), in K."""
    length, alpha, t_i, t_s = 0.01, 1.0e-6, 400.0, 300.0  # m, m^2/s, K, K
    return t_s + (t_i - t_s) * sum(
        4
        / (n * math.pi)
        * math.sin(n * math.pi / 2)
        * math.exp(-alpha * (n * math.pi / length) ** 2 * time)
        for n in range(1, 400, 2)
    )


@pytest.mark.parametrize(("scheme", "bound"), [("backward_euler", 0.2), ("crank_nicolson", 0.05)])
def test_slab_hits_the_output_instants(
    scheme: str, bound: float, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """Rough initial data (400 K against 300 K faces): small steps first, then larger."""
    step = (
        "{type: transient, span: {end: 10 s, step: 1.5 s}, "
        f"scheme: {scheme}, output_every: 2, adaptive: {{tolerance: 1e-5}}}}"
    )
    name = f"aslab_{scheme}"
    out = shared_dir / name
    report = run(write_model(name, SLAB.format(name=name, step=step)), out)
    assert report.ok, [str(p) for p in report.problems]

    expected = [0.0, 3.0, 6.0, 9.0, 10.0]  # every second instant of 0, 1.5, ..., 9, 10
    xdmf = (out / "main_heat.xdmf").read_text(encoding="utf-8")
    assert [float(t) for t in re.findall(r'<Time Value="([^"]+)"', xdmf)] == expected
    csv = (out / "main_heat_probes.csv").read_text(encoding="utf-8").splitlines()[1:]
    rows = [line.split(",") for line in csv]
    assert [float(row[0]) for row in rows] == expected
    errors = [float(row[-1]) - _fourier_centre(float(row[0])) for row in rows[1:]]
    assert max(abs(e) for e in errors) < bound  # the centre follows the series

    engine = json.loads((out / "manifest.json").read_text(encoding="utf-8"))["engine"]
    assert engine["time_steps"] >= 7
    assert engine["time_steps_rejected"] >= 0
    assert engine["time_steps_failed"] == 0
    assert 0 < engine["time_step_min_s"] < 0.1 < engine["time_step_max_s"] <= 1.5
    [field] = report.result.fields if report.result else []
    assert field.time == 10.0


@pytest.mark.parametrize("scheme", ["backward_euler", "crank_nicolson"])
def test_a_late_start_takes_the_same_steps(
    scheme: str, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """The first steps are small, and their end is rounded at 1e5 s: they grow all the same.

    One of them used to stay for the rest of the span: 4000 steps in the first 0.12 s.
    """
    counts, centre = [], []
    for start in (0, 100_000):
        name = f"alate_{scheme}_{start}"
        step = (
            f"{{type: transient, span: {{start: {start} s, end: {start + 10} s, step: 5 s}}, "
            f"scheme: {scheme}, adaptive: {{tolerance: 1e-4, max_step: 1 s}}}}"
        )
        report = run(write_model(name, SLAB.format(name=name, step=step)), shared_dir / name)
        assert report.ok, [str(p) for p in report.problems]
        counts.append(report.manifest["engine"]["time_steps"])
        rows = (shared_dir / name / "main_heat_probes.csv").read_text(encoding="utf-8")
        centre.append(float(rows.splitlines()[-1].split(",")[-1]))
    assert counts[1] == pytest.approx(counts[0], abs=2)
    assert centre[1] == pytest.approx(centre[0], abs=1e-4)
    assert centre[1] == pytest.approx(_fourier_centre(10.0), abs=0.5)


LUMPED = """\
schema_version: 1
name: {name}
geometry:
  space: 1d
  regions: [wall]
  boundaries: [left, right]
  source: {{primitive: interval, size: [1 cm], sides: {{left: xmin, right: xmax}}}}
mesh: {{max_size: 1 mm}}
materials:
  m:
    regions: wall
    properties:
      thermal_conductivity: 1.0e4 W/(m*K)
      density: 1000 kg/m^3
      heat_capacity: 1000 J/(kg*K)
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: radiation, boundaries: right, emissivity: 1, ambient_temperature: 0 K}}
    initial: {{temperature: 1000 K}}
studies:
  main:
    steps:
      - {step}
"""


def test_newton_transient_matches_lumped_radiative_cooling(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """T(t) = T0 (1 + 3 sigma T0^3 t / (rho c_p L))^(-1/3), Biot number ~ 1e-4."""
    t0, length, rho_c, t_end = 1000.0, 0.01, 1.0e6, 200.0
    step = (
        "{type: transient, span: {end: 200 s, step: 50 s}, scheme: crank_nicolson, "
        "adaptive: {tolerance: 1e-6, initial_step: 1 s}}"
    )
    report = run(
        write_model("alumped", LUMPED.format(name="alumped", step=step)), shared_dir / "o"
    )
    assert report.ok, [str(p) for p in report.problems]
    lumped = t0 * (1 + 3 * SIGMA * t0**3 * t_end / (rho_c * length)) ** (-1 / 3)
    [field] = report.result.fields if report.result else []
    engine = report.manifest["engine"]
    assert field.time == t_end
    assert field.maximum == pytest.approx(lumped, abs=0.1)
    assert engine["newton_iterations"] >= engine["time_steps"]
    assert engine["time_steps"] < 200  # the fixed step needs 200 steps of 1 s for 0.1 K


def test_failed_newton_steps_are_retried_smaller(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """One Newton iteration per step only converges for small steps: the controller retries."""
    step = (
        "{type: transient, span: {end: 100 s, step: 100 s}, scheme: backward_euler, "
        "solver: {max_iterations: 2}, adaptive: {tolerance: 1e-3, initial_step: 100 s}}"
    )
    report = run(write_model("afail", LUMPED.format(name="afail", step=step)), shared_dir / "o")
    assert report.ok, [str(p) for p in report.problems]
    engine = report.manifest["engine"]
    assert engine["time_steps_failed"] >= 1  # measured: 1 (the 100 s step), then 13 steps
    assert engine["time_step_max_s"] < 100


class _Decay:
    """A stepper for u' = -u (backward Euler) whose solve fails above a step."""

    def __init__(self, state: Any, limit: float) -> None:
        self.state = state
        self.limit = limit
        self.residual = None
        self.instant = 0.0

    def advance(self, new_time: float, dt: float, theta: float | None = None) -> Any:
        if dt > self.limit:
            msg = f"too large a step: {dt:g} s"
            raise SimulationError(msg)
        self.state.x.array[:] /= 1 + dt
        self.instant = new_time
        return self.state


def test_march_retries_failed_steps_and_stops_below_min_step() -> None:
    from dolfinx import fem, mesh
    from mpi4py import MPI

    from omphys.domain.shared import Quantity
    from omphys.domain.study import AdaptiveStepping, TimeSpan
    from omphys.infrastructure.fenicsx.transient import _march_adaptive

    space = fem.functionspace(mesh.create_unit_interval(MPI.COMM_WORLD, 4), ("Lagrange", 1))
    state = fem.Function(space)
    state.x.array[:] = 1.0
    span = TimeSpan(end=Quantity.parse("2 s"), step=Quantity.parse("1 s"))
    settings = AdaptiveStepping(1e-3, initial_step=Quantity.parse("1 s"))
    written: list[float] = []

    def write(at: float, _: Any) -> None:
        written.append(at)

    stepper = _Decay(state, 0.05)
    stats = _march_adaptive(stepper, Transient(span, adaptive=settings), state, 1.0, write)
    assert stats.failed >= 1
    assert stats.largest <= 0.05
    assert state.x.array == pytest.approx(math.exp(-2.0), rel=0.05)
    assert written == [1.0, 2.0]

    state.x.array[:] = 1.0
    tight = AdaptiveStepping(
        1e-3, initial_step=Quantity.parse("1 s"), min_step=Quantity.parse("0.1 s")
    )
    with pytest.raises(SimulationError, match=r"fell below min_step.*too large a step"):
        _march_adaptive(_Decay(state, 0.05), Transient(span, adaptive=tight), state, 1.0, None)


class _Switch:
    """Stands for a NewtonSolver: only the continuation switch is read, and no warning waits."""

    continuation = True

    def tell(self) -> None:
        """Nothing to warn of."""


class _Stiff(_Decay):
    """A Newton stepper whose solve fails unless the continuation is on (and the step small)."""

    def __init__(self, state: Any, limit: float) -> None:
        super().__init__(state, limit)
        self.newton = _Switch()
        self.continued: list[float] = []

    def advance(self, new_time: float, dt: float, theta: float | None = None) -> Any:
        if not self.newton.continuation:
            msg = f"Newton's method did not converge at {dt:g} s"
            raise SimulationError(msg)
        self.continued.append(dt)
        return super().advance(new_time, dt, theta)


def test_continuation_is_off_in_adaptive_steps_and_a_last_resort_at_min_step() -> None:
    """ADR 0023, answer 3: shrink the step first; the continuation only at min_step."""
    from dolfinx import fem, mesh
    from mpi4py import MPI

    from omphys.domain.shared import Quantity
    from omphys.domain.study import AdaptiveStepping, TimeSpan
    from omphys.infrastructure.fenicsx.transient import _march_adaptive

    space = fem.functionspace(mesh.create_unit_interval(MPI.COMM_WORLD, 4), ("Lagrange", 1))
    state = fem.Function(space)
    state.x.array[:] = 1.0
    span = TimeSpan(end=Quantity.parse("1 s"), step=Quantity.parse("1 s"))
    settings = AdaptiveStepping(
        1e-3, initial_step=Quantity.parse("1 s"), min_step=Quantity.parse("0.01 s")
    )
    stepper = _Stiff(state, 1.0)
    stats = _march_adaptive(stepper, Transient(span, adaptive=settings), state, 1.0, None)
    assert stepper.continued[0] == pytest.approx(0.01)  # first success: at min_step
    assert stepper.newton.continuation is False  # turned off again after the step
    assert stats.failed >= 1


def test_a_solve_that_always_fails_stops_where_the_time_is_rounded() -> None:
    """At 1e6 s a step of 1e-10 s, the default limit of a span of 1 s, does not move the time."""
    from dolfinx import fem, mesh
    from mpi4py import MPI

    from omphys.domain.shared import Quantity
    from omphys.domain.study import AdaptiveStepping, TimeSpan
    from omphys.infrastructure.fenicsx.transient import _march_adaptive

    space = fem.functionspace(mesh.create_unit_interval(MPI.COMM_WORLD, 4), ("Lagrange", 1))
    state = fem.Function(space)
    state.x.array[:] = 1.0
    span = TimeSpan(
        start=Quantity.parse("1e6 s"), end=Quantity.parse("1000001 s"), step=Quantity.parse("1 s")
    )
    stepper = _Decay(state, 0.0)
    with pytest.raises(SimulationError, match=r"the rounding of the time allows.*too large a"):
        _march_adaptive(stepper, Transient(span, adaptive=AdaptiveStepping()), state, 1.0, None)
