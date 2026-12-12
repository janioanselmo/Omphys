"""User state variables, ``dy/dt = f`` at every point, carried by a ``pde`` physics (ADR 0042).

Analytical cases on a 1D bar, each with a quasi-static ``pde`` as the carrier:

1. **Decay** ``dy/dt = -k y``: the exponential scheme is exact (round-off) at
   any step; the explicit (Heun) and implicit (trapezoid) schemes converge at
   order 2.
2. **Driven by a solved field and its gradient**: ``u = (x/L) cos(w t)`` solved,
   ``dy/dt = (u + L |grad u|)/T``, so ``y = y0 + (1 + x/L) sin(w t)/(w T)``:
   order 2 in time.
3. **Feedback into the conductivity**: a bar fed with a current density ``J``
   at one end, ``sigma = sigma0 + c s`` and ``ds/dt = k |grad V|``. The field is
   uniform, ``|grad V| = J/sigma``, hence ``sigma0 s + c s^2/2 = k J t``; the
   state enters the forms through the explicit predictor and the scheme stays
   order 2, in ``s`` and in ``V(L) = J L / sigma``.
4. **Regions, stiffness, aggregates**: ``dy/dt = a - b y`` with ``b dt = 1e5``
   in one layer only: the exponential scheme gives the exact relaxation, the
   other layer stays zero; region aggregates and a region integral read it.

Serial and ``mpirun -n 2``.
"""

from __future__ import annotations

import csv
import math
from collections.abc import Callable
from itertools import pairwise
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

BAR = """\
schema_version: 1
name: {name}
geometry:
  space: 1d
  regions: [left, right]
  boundaries: [start, end]
  source:
    primitive: interval
    layers: {{left: 0.5 m, right: 0.5 m}}
    sides: {{start: xmin, end: xmax}}
mesh: {{max_size: 0.1 m}}
materials: {{}}
studies:
  main: {{steps: [{{type: transient, span: {{end: {end}, step: {step}}}, scheme: {scheme}}}]}}
probes:
  at: {{point: [0.3 m]}}
  far: {{point: [0.8 m]}}
"""

QUIET = """\
physics:
  u:
    type: pde
    equation:
      form: coefficient
      field: u
      unit: "1"
      source_unit: 1/m^2
      coefficients: {diffusion: 1}
    boundary_conditions:
      - {type: dirichlet, boundaries: start, u: 0}
      - {type: dirichlet, boundaries: end, u: {expression: "cos(2[1/s]*t)"}}
"""


def _column(rows: list[dict[str, str]], name: str) -> str:
    return next(key for key in rows[0] if key.startswith(f"{name} ["))


def _probes(folder: Path, stem: str, name: str) -> dict[tuple[float, str], float]:
    """Values of a state variable on the probes, by (time, probe), read on rank 0 and shared."""
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    values = None
    if comm.rank == 0:
        with (folder / f"{stem}_{name}_probes.csv").open(encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
        column = _column(rows, name)
        values = {(round(float(r["time [s]"]), 9), r["probe"]): float(r[column]) for r in rows}
    found: dict[tuple[float, str], float] = comm.bcast(values, root=0)
    return found


def _solve(
    write_model: Callable[[str, str], Path],
    folder: Path,
    name: str,
    states: str,
    *,
    step: float,
    end: float = 1.0,
    physics: str = QUIET,
    extra: str = "",
    scheme: str = "backward_euler",
) -> Path:
    text = BAR.format(name=name, end=f"{end} s", step=f"{step} s", scheme=scheme)
    text += physics + states + extra
    out = folder / f"{name}_{step:g}".replace(".", "p")
    report = run(write_model(name, text), out)
    assert report.ok, [str(p) for p in report.problems]
    return out


def test_decay_exact_with_the_exponential_scheme_order_two_otherwise(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    state = """\
state_variables:
  p:
    physics: u
    rate: "-k*p"
    initial: {{expression: "1 + x/1[m]"}}
    scheme: {scheme}
parameters: {{k: 3 1/s}}
"""
    exact = (1 + 0.3) * math.exp(-3.0)
    out = _solve(write_model, shared_dir, "decay", state.format(scheme="exponential"), step=0.25)
    value = _probes(out, "main_u", "p")[(1.0, "at")]
    print(f"decay, exponential, dt 0.25: {value:.15g} against {exact:.15g}")
    assert value == pytest.approx(exact, rel=1e-13)
    for scheme in ("explicit", "implicit"):
        errors = []
        for step in (0.05, 0.025):
            out = _solve(write_model, shared_dir, f"decay_{scheme}", state.format(scheme=scheme),
                         step=step)  # fmt: skip
            errors.append(abs(_probes(out, "main_u", "p")[(1.0, "at")] - exact))
        rate = math.log2(errors[0] / errors[1])
        print(f"decay, {scheme}: errors {errors[0]:.3e} {errors[1]:.3e}, order {rate:.3f}")
        assert rate == pytest.approx(2.0, abs=0.1)


def test_a_rate_driven_by_a_solved_field_and_its_gradient(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    state = """\
state_variables:
  p:
    physics: u
    rate: "(u + 1[m]*norm(grad(u)))/2[s]"
    initial: 0.5
"""
    w, x = 2.0, 0.3

    def exact(t: float) -> float:
        return 0.5 + (1 + x) * math.sin(w * t) / (w * 2.0)

    errors = []
    for step in (0.1, 0.05, 0.025):
        out = _solve(write_model, shared_dir, "driven", state, step=step, end=0.7)
        values = _probes(out, "main_u", "p")
        errors.append(max(abs(v - exact(t)) for (t, probe), v in values.items() if probe == "at"))
    rates = [math.log2(a / b) for a, b in pairwise(errors)]
    print(f"driven: errors {errors}, orders {rates}")
    assert all(r == pytest.approx(2.0, abs=0.1) for r in rates)


FED = """\
physics:
  V:
    type: pde
    equation:
      form: coefficient
      field: V
      unit: V
      source_unit: A/m^3
      coefficients: {diffusion: {expression: "1[S/m] + 1[S/m]*s"}}
    boundary_conditions:
      - {type: dirichlet, boundaries: start, V: 0 V}
      - {type: flux, boundaries: end, flux: 2 A/m^2}
state_variables:
  s:
    physics: V
    rate: "0.5[m/(V*s)]*norm(grad(V))"
    initial: 0
"""


def test_a_conductivity_fed_back_by_the_state(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    sigma0, c, kj = 1.0, 1.0, 1.0  # S/m, S/m, k*J in S/(m*s)

    def exact(t: float) -> float:
        return (-sigma0 + math.sqrt(sigma0**2 + 2 * c * kj * t)) / c

    errors, potentials = [], []
    for step in (0.1, 0.05, 0.025):
        out = _solve(write_model, shared_dir, "fed", "", step=step, physics=FED)
        s = _probes(out, "main_V", "s")[(1.0, "far")]
        errors.append(abs(s - exact(1.0)))
        from mpi4py import MPI

        comm = MPI.COMM_WORLD
        v_far = None
        if comm.rank == 0:
            with (out / "main_V_probes.csv").open(encoding="utf-8", newline="") as f:
                rows = [r for r in csv.DictReader(f) if r["probe"] == "far"]
            v_far = float(rows[-1][_column(rows, "V")])
        v_far = comm.bcast(v_far, root=0)
        potentials.append(abs(v_far - 2.0 * 0.8 / (sigma0 + c * exact(1.0))))
    rates = [math.log2(a / b) for a, b in pairwise(errors)]
    v_rates = [math.log2(a / b) for a, b in pairwise(potentials)]
    print(f"feedback: s errors {errors}, orders {rates}; V errors {potentials}, orders {v_rates}")
    assert all(r == pytest.approx(2.0, abs=0.15) for r in rates + v_rates)


def test_a_stiff_relaxation_in_one_region_with_aggregates(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    state = """\
state_variables:
  p:
    physics: u
    regions: right
    unit: 1/m^2
    rate: "a - b*p"
    initial: 0 1/m^2
    degree: 1
parameters: {a: 3e6 1/(m^2*s), b: 1e6 1/s}
output:
  region_aggregates: [p]
  region_integrals:
    total: {expression: "p", physics: u}
"""
    out = _solve(write_model, shared_dir, "stiff", state, step=0.1, end=0.3)
    values = _probes(out, "main_u", "p")
    assert values[(0.3, "far")] == pytest.approx(3.0, rel=1e-12)  # a/b, reached at once
    assert values[(0.3, "at")] == 0.0
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    rows = None
    if comm.rank == 0:
        with (out / "main_u_p_regions.csv").open(encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
    rows = comm.bcast(rows, root=0)
    last = {
        (r["quantity"], r["region"]): float(r["value"]) for r in rows if r["time [s]"] == "0.3"
    }
    assert last[("p_max", "right")] == pytest.approx(3.0, rel=1e-12)
    assert last[("p_mean", "right")] == pytest.approx(3.0, rel=1e-12)
    assert ("p_max", "left") not in last
    integrals = None
    if comm.rank == 0:
        with (out / "main_u_regions.csv").open(encoding="utf-8", newline="") as f:
            integrals = [r for r in csv.DictReader(f) if r["quantity"] == "total"]
    integrals = comm.bcast(integrals, root=0)
    final = {r["region"]: float(r["value"]) for r in integrals if r["time [s]"] == "0.3"}
    assert final["right"] == pytest.approx(3.0 * 0.5, rel=1e-12)  # y over 0.5 m
    assert final["left"] == pytest.approx(0.0, abs=1e-14)


READER = """\
  w:
    type: pde
    equation:
      form: coefficient
      field: w
      unit: "1"
      source_unit: 1/m^2
      coefficients: {diffusion: 1, absorption: 1 1/m^2, source: {expression: "s*1[1/m^2]"}}
"""


@pytest.mark.parametrize("coupled", [False, True])
def test_other_physics_read_the_state(
    write_model: Callable[[str, str], Path], shared_dir: Path, coupled: bool
) -> None:
    """A physics marched with the carrier reads the predictor, as the carrier's forms do.

    ``w = s`` pointwise, solved in the same transient step after ``V`` (one-way)
    or iterated with it (``V`` reads ``w`` with a zero factor: one segregated
    group): at each instant it sees the predictor ``s* = s_n + dt k J/sigma(s*_n)``,
    with ``s*_n`` the predictor the previous solve of ``V`` used, which is ``w_n``.
    """
    physics = FED.replace("state_variables:", READER + "state_variables:")
    if coupled:
        physics = physics.replace('1[S/m]*s"', '1[S/m]*s + 0[S/m]*w"')
    name = "readers_coupled" if coupled else "readers"
    out = _solve(write_model, shared_dir, name, "", step=0.05, physics=physics)
    s = _probes(out, "main_V", "s")
    assert s[(1.0, "far")] == pytest.approx(-1.0 + math.sqrt(3.0), abs=2e-4)
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    w = None
    if comm.rank == 0:
        with (out / "main_w_probes.csv").open(encoding="utf-8", newline="") as f:
            rows = [r for r in csv.DictReader(f) if r["probe"] == "far"]
        w = {round(float(r["time [s]"]), 9): float(r[_column(rows, "w")]) for r in rows}
    w = comm.bcast(w, root=0)
    worst = max(
        abs(
            w[t]
            - (s[(round(t - 0.05, 9), "far")] + 0.05 * 0.5 * 2.0 / (1.0 + w[round(t - 0.05, 9)]))
        )
        for t in (round(0.05 * n, 9) for n in range(2, 21))
    )
    print(f"readers (coupled {coupled}): worst departure from the predictor {worst:.2e}")
    assert worst < (1e-7 if coupled else 1e-12)


OSCILLATOR = """\
physics:
  u:
    type: pde
    equation:
      form: coefficient
      field: u
      unit: "1"
      source_unit: 1/s
      coefficients: {damping: 1, diffusion: 1 m^2/s, source: {expression: "s/1[s]"}}
    initial: {u: 1}
state_variables:
  s:
    physics: u
    rate: "-u/1[s]"
    initial: 0
"""


@pytest.mark.parametrize(("scheme", "order"), [("backward_euler", 1.0), ("crank_nicolson", 2.0)])
def test_a_time_dependent_carrier_keeps_its_order(
    write_model: Callable[[str, str], Path], shared_dir: Path, scheme: str, order: float
) -> None:
    """``du/dt = s``, ``ds/dt = -u`` (uniform): ``u = cos t``, ``s = -sin t``.

    The source reads the state through the predictor; the θ scheme keeps its order.
    """
    errors: list[float] = []
    for step in (0.05, 0.025):
        out = _solve(write_model, shared_dir, f"osc_{scheme}", "", step=step,
                     physics=OSCILLATOR, scheme=scheme)  # fmt: skip
        errors.append(abs(_probes(out, "main_u", "s")[(1.0, "at")] + math.sin(1.0)))
    rate = math.log2(errors[0] / errors[1])
    print(f"oscillator, {scheme}: errors in s {errors}, order {rate:.3f}")
    assert rate == pytest.approx(order, abs=0.1)
