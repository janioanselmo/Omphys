"""Generalized-alpha stepper of second-order fields (ADR 0028, verification 4, 7 and 8).

A bar fixed at both ends, ``rho u_tt = E u_xx`` with ``rho = E = 1`` (wave speed
1 m/s), P2 elements fine enough that the space error is far below the time
error: the first mode ``sin(pi x) cos(pi t)`` (period 2 s) is then the exact
solution, and the error at a non-crest instant measures only the integrator.
Each test runs the same under ``mpirun -n 2``.
"""

from __future__ import annotations

import itertools
import math
from typing import Any

import pytest

pytestmark = pytest.mark.integration

dolfinx = pytest.importorskip("dolfinx")

LINEAR = {"ksp_type": "preonly", "pc_type": "lu"}
PERIOD = 2.0
"""Period of the first mode, in s."""


def _bar(cells: int = 40) -> tuple[Any, Any, Any]:
    """Return the forms of the bar, its mass form and the space."""
    import ufl
    from dolfinx import fem, mesh
    from mpi4py import MPI

    from omphys.infrastructure.fenicsx.context import LinearForms

    domain = mesh.create_unit_interval(MPI.COMM_WORLD, cells)
    space = fem.functionspace(domain, ("Lagrange", 2))
    u, v = ufl.TrialFunction(space), ufl.TestFunction(space)
    ends = mesh.locate_entities_boundary(domain, 0, lambda x: (x[0] < 1e-12) | (x[0] > 1 - 1e-12))
    dofs = fem.locate_dofs_topological(space, 0, ends)
    bc = fem.dirichletbc(fem.Constant(domain, 0.0), dofs, space)
    zero = fem.Constant(domain, 0.0)
    forms = LinearForms(
        "u", space, ufl.inner(ufl.grad(u), ufl.grad(v)) * ufl.dx, zero * v * ufl.dx, [bc]
    )
    return forms, ufl.inner(u, v) * ufl.dx, space


def _run(
    steps_per_period: int,
    periods: float,
    radius: float,
    initial: Any,
    rayleigh: tuple[float, float] = (0.0, 0.0),
    cells: int = 40,
) -> tuple[Any, list[float]]:
    """Integrate from ``initial`` (at rest); return the stepper and the energy after each step."""
    from dolfinx import default_scalar_type, fem

    from omphys.infrastructure.fenicsx.transient import GeneralizedAlphaStepper

    forms, mass, space = _bar(cells)
    state = fem.Function(space)
    state.interpolate(initial)
    velocity = fem.Function(space)
    time = fem.Constant(space.mesh, default_scalar_type(0.0))
    dt = PERIOD / steps_per_period
    energies = []
    with GeneralizedAlphaStepper(
        forms, mass, time, state, velocity, radius, LINEAR, "galpha_", rayleigh=rayleigh
    ) as stepper:
        stepper.start(0.0)
        energies.append(sum(stepper.energies()))
        for n in range(1, round(periods * steps_per_period) + 1):
            stepper.advance(n * dt, dt)
            energies.append(sum(stepper.energies()))
    return stepper, energies


def _mode(x: Any) -> Any:
    import numpy as np

    return np.sin(np.pi * x[0])


def _error(state: Any, exact: float) -> float:
    """Largest nodal error of ``state`` against ``exact * sin(pi x)``, over every process."""
    import numpy as np
    from mpi4py import MPI

    x = state.function_space.tabulate_dof_coordinates()[:, 0]
    local = np.max(np.abs(state.x.array - exact * np.sin(np.pi * x)), initial=0.0)
    return float(state.function_space.mesh.comm.allreduce(local, op=MPI.MAX))


@pytest.mark.parametrize("radius", [1.0, 0.8, 0.5])
def test_first_mode_converges_at_second_order_in_time(radius: float) -> None:
    # Sampled at t = 2.25 T, away from the crests, where a phase error shows fully.
    errors = []
    for steps in (10, 20, 40, 80):
        stepper, _ = _run(steps, 2.25, radius, _mode)
        errors.append(_error(stepper.state, math.cos(math.pi * 2.25 * PERIOD)))
    rates = [math.log2(a / b) for a, b in itertools.pairwise(errors)]
    # Newmark's period error (w dt)^2 / 12 gives 7.3e-3 at T/80 after 2.25 periods.
    assert errors[-1] < 1.5e-2
    assert min(rates[1:]) > 1.9, (errors, rates)


def test_average_acceleration_conserves_the_energy() -> None:
    # A rough initial state (a plucked string) excites every mode of the mesh.
    def plucked(x: Any) -> Any:
        import numpy as np

        return np.minimum(x[0], 1 - x[0])

    _, energies = _run(40, 10, 1.0, plucked, cells=20)
    drift = max(abs(e - energies[0]) for e in energies) / energies[0]
    assert drift < 1e-10, drift


def test_spectral_radius_below_one_never_adds_energy() -> None:
    def plucked(x: Any) -> Any:
        import numpy as np

        return np.minimum(x[0], 1 - x[0])

    _, energies = _run(40, 10, 0.8, plucked, cells=20)
    # The physical energy may oscillate within a step's balance, never above the start.
    assert max(energies) <= energies[0] * (1 + 1e-10)
    assert energies[-1] < 0.99 * energies[0]  # the high mesh frequencies are damped
    _, smooth = _run(40, 10, 0.8, _mode)
    assert smooth[-1] > (1 - 1e-3) * smooth[0]  # and the first mode hardly


@pytest.mark.parametrize(("mass", "stiffness"), [(0.2, 0.0), (0.0, 0.02)])
def test_rayleigh_damping_of_the_first_mode(mass: float, stiffness: float) -> None:
    # Modal ratio zeta = a_M / (2 w) + b_K w / 2; the mode decays as
    # exp(-zeta w t) (cos w_d t + zeta w / w_d sin w_d t).
    omega = math.pi
    zeta = mass / (2 * omega) + stiffness * omega / 2
    damped = omega * math.sqrt(1 - zeta**2)
    t = 2.25 * PERIOD
    exact = math.exp(-zeta * omega * t) * (
        math.cos(damped * t) + zeta * omega / damped * math.sin(damped * t)
    )
    stepper, _ = _run(160, 2.25, 1.0, _mode, (mass, stiffness))
    assert _error(stepper.state, exact) < 2e-3  # the period error of the undamped case


def _adaptive(tolerance: float) -> tuple[float, list[float], int]:
    """Integrate the first mode to 2.25 T with adaptive steps; return error, instants, steps."""
    from types import SimpleNamespace

    from dolfinx import default_scalar_type, fem

    from omphys.domain.shared import Quantity
    from omphys.domain.study import AdaptiveStepping, StepStatistics, TimeSpan, Transient
    from omphys.infrastructure.fenicsx.transient import integrate_second_order

    forms, mass, space = _bar()
    state = fem.Function(space)
    state.interpolate(_mode)
    velocity = fem.Function(space)
    time = fem.Constant(space.mesh, default_scalar_type(0.0))
    context = SimpleNamespace(time=time, time_dependent_conditions=False, update=None)
    end = 2.25 * PERIOD
    span = TimeSpan(end=Quantity.of(end, "s"), step=Quantity.of(end / 3, "s"))
    step = Transient(span, adaptive=AdaptiveStepping(tolerance=tolerance), spectral_radius=1.0)
    written: list[float] = []
    counts = StepStatistics()
    integrate_second_order(
        context,  # type: ignore[arg-type]
        forms,
        mass,
        state,
        velocity,
        step,
        LINEAR,
        "galpha_adaptive_",
        lambda at, _: written.append(at),
        steps=counts,
    )
    return _error(state, math.cos(math.pi * end)), written, counts.accepted


def test_adaptive_step_error_follows_the_tolerance_to_the_two_thirds() -> None:
    # ADR 0023's law for a scheme of order 2: global error ~ tol^(2/3).
    errors, steps = [], []
    for tolerance in (1e-3, 1e-4, 1e-5):
        error, written, accepted = _adaptive(tolerance)
        assert written == pytest.approx([0.0, 1.5, 3.0, 4.5], abs=1e-12)  # instants hit exactly
        errors.append(error)
        steps.append(accepted)
    slopes = [math.log10(a / b) for a, b in itertools.pairwise(errors)]
    assert all(0.5 < s < 0.85 for s in slopes), (errors, slopes, steps)
    assert steps[0] < steps[1] < steps[2]


def test_zienkiewicz_xie_estimate_against_step_doubling() -> None:
    # One step h of the first mode from rest at its crest: the estimate
    # h^2 |beta - 1/6| max|a1 - a0| against the true local error and step doubling.
    from dolfinx import default_scalar_type, fem

    from omphys.infrastructure.fenicsx.transient import GeneralizedAlphaStepper

    forms, mass, space = _bar()
    h = PERIOD / 20
    results = []
    for substeps in (1, 2):
        state = fem.Function(space)
        state.interpolate(_mode)
        velocity = fem.Function(space)
        time = fem.Constant(space.mesh, default_scalar_type(0.0))
        with GeneralizedAlphaStepper(
            forms, mass, time, state, velocity, 1.0, LINEAR, "galpha_zx_"
        ) as stepper:
            stepper.start(0.0)
            start = stepper.acceleration.x.array.copy()
            for n in range(1, substeps + 1):
                stepper.advance(n * h / substeps, h / substeps)
            if substeps == 1:
                change = _largest(stepper.acceleration.x.array - start)
                estimate = h**2 * abs(stepper.beta - 1 / 6) * change
            if substeps == 1:
                true = _error(state, math.cos(math.pi * h))
        results.append(state.x.array.copy())
    richardson = _largest(results[0] - results[1]) * 4 / 3  # local error of the h step
    assert richardson == pytest.approx(true, rel=0.02)  # step doubling: the true local error
    # From a crest the estimate is half the true error ((w h)^4 / 24 against / 12): the
    # same order, which is what the controller needs; measured 0.51.
    assert 0.4 < estimate / true < 2.5, (estimate, true)


def _largest(values: Any) -> float:
    """Largest absolute value over every process."""
    import numpy as np
    from mpi4py import MPI

    return float(MPI.COMM_WORLD.allreduce(np.max(np.abs(values), initial=0.0), op=MPI.MAX))
