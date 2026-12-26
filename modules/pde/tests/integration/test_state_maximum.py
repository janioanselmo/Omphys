"""State variables that keep the highest value of an expression (``maximum``, ADR 0068).

Analytical cases on a 1D bar, carried by a ``pde`` physics:

1. **Highest value of a solved field and of its gradient**: ``u = (x/L) sin(pi t)`` solved;
   ``|grad u|`` rises to 1 and falls to 0, and the variable stays at 1, or at its initial
   value where that is higher. The uniform field Newton starts from is not an instant.
2. **Memory in the conductivity**: ``sigma = s0 + c p`` with ``p`` the highest ``|grad V|``,
   in one layer only, fed with a current density that rises and falls. While it rises
   ``(s0 + c E) E = J`` in that layer; then ``E = J/(s0 + c p)``. The forms read the field
   being solved, so each instant is exact whatever the step; a stationary step after it
   keeps the memory.
3. **A source that reads it**: ``du/dt = p`` with ``p`` the highest ``u``, so
   ``u = exp(t)``: the θ schemes keep their orders.
4. **A rate that reads it**: ``dq/dt = p`` beside ``du/dt = p``: with the implicit coupling
   ``q`` gains what ``u`` does, to the solver's tolerance.
5. **Another physics of the group reads it**, segregated and monolithic.

Serial and ``mpirun -n 2``.
"""

from __future__ import annotations

import csv
import math
from collections.abc import Callable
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
probes:
  at: {{point: [0.3 m]}}
  far: {{point: [0.8 m]}}
studies:
  main:
    steps:
      - {{type: transient, span: {{end: 1 s, step: {step} s}}, scheme: {scheme}}}
"""


def _solve(
    write_model: Callable[[str, str], Path],
    folder: Path,
    name: str,
    body: str,
    *,
    step: float,
    scheme: str = "backward_euler",
    more_steps: str = "",
) -> Path:
    text = BAR.format(name=name, step=step, scheme=scheme) + more_steps + body
    out = folder / f"{name}_{step:g}".replace(".", "p")
    report = run(write_model(name, text), out)
    assert report.ok, [str(p) for p in report.problems]
    return out


def _probes(path: Path, name: str) -> dict[tuple[float, str], float]:
    """Values on the probes, by (time, probe), read on rank 0 and shared."""
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    values = None
    if comm.rank == 0:
        with path.open(encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
        column = next(key for key in rows[0] if key.startswith(f"{name} ["))
        values = {(round(float(r["time [s]"]), 9), r["probe"]): float(r[column]) for r in rows}
    found: dict[tuple[float, str], float] = comm.bcast(values, root=0)
    return found


SWEPT = """\
physics:
  u:
    type: pde
    equation:
      form: coefficient
      field: u
      unit: "1"
      source_unit: 1/m^2
      coefficients: {{diffusion: 1}}
    boundary_conditions:
      - {{type: dirichlet, boundaries: start, u: {start}}}
      - {{type: dirichlet, boundaries: end, u: {{expression: "{end}"}}}}
state_variables:
  p:
    physics: u
    {state}
"""


def test_the_highest_gradient_is_kept(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    state = 'unit: 1/m\n    maximum: "norm(grad(u))"\n    initial: {expression: "2[1/m^2]*x"}'
    body = SWEPT.format(start=0, end="sin(pi*t/1[s])", state=state)
    out = _solve(write_model, shared_dir, "highest_gradient", body, step=0.1)
    p = _probes(out / "main_u_p_probes.csv", "p")
    for tenth in range(11):
        reached = max(math.sin(math.pi * k / 10) for k in range(tenth + 1))
        for probe, x in (("at", 0.3), ("far", 0.8)):
            assert p[(tenth / 10, probe)] == pytest.approx(max(2 * x, reached), abs=1e-9)


def test_the_start_of_newton_is_not_an_instant(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """``u`` falls from 5 to -5: the uniform 5 Newton starts from is never the highest."""
    state = 'maximum: "u"\n    initial: -10'
    body = SWEPT.format(start=5, end="-5 - t/1[s]", state=state)
    out = _solve(write_model, shared_dir, "newton_start", body, step=0.5)
    p = _probes(out / "main_u_p_probes.csv", "p")
    assert p[(0.0, "at")] == pytest.approx(2.0, abs=1e-9)
    assert p[(1.0, "at")] == pytest.approx(2.0, abs=1e-9)
    assert p[(1.0, "far")] == pytest.approx(-3.0, abs=1e-9)


FED = """\
physics:
  V:
    type: pde
    equation:
      form: coefficient
      field: V
      unit: V
      source_unit: A/m^3
      coefficients: {{diffusion: {{expression: "1[S/m] + 1[S/V]*p{reader}"}}}}
    boundary_conditions:
      - {{type: dirichlet, boundaries: start, V: 0 V}}
      - type: flux
        boundaries: end
        flux: {{expression: "if(t < 0.6[s], 2[A/m^2], 0.5[A/m^2])"}}
{others}state_variables:
  p:
    physics: V
    regions: [{regions}]
    unit: V/m
    maximum: "norm(grad(V))"
"""


def test_a_conductivity_with_memory_has_no_lag(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    body = FED.format(regions="right", reader="", others="")
    out = _solve(
        write_model,
        shared_dir,
        "memory",
        body,
        step=0.25,
        more_steps="      - {type: stationary}\n",
    )
    v = _probes(out / "main_step1_V_probes.csv", "V")
    p = _probes(out / "main_step1_V_p_probes.csv", "p")
    # J = 2: E = 2 on the left, (1 + E) E = 2 so E = 1 on the right; then J = 0.5, p kept
    for t in (0.0, 0.25, 0.5):
        assert v[(t, "at")] == pytest.approx(0.6, rel=1e-7)
        assert v[(t, "far")] == pytest.approx(1.3, rel=1e-7)
    for t in (0.75, 1.0):
        assert v[(t, "at")] == pytest.approx(0.15, rel=1e-7)
        assert v[(t, "far")] == pytest.approx(0.325, rel=1e-7)
    assert p[(1.0, "far")] == pytest.approx(1.0, rel=1e-7)
    assert p[(1.0, "at")] == 0.0  # outside its region
    after = _probes(out / "main_step2_V_probes.csv", "V")  # the stationary step
    assert [v for (_, probe), v in after.items() if probe == "far"] == [
        pytest.approx(0.325, rel=1e-7)
    ]


GROWTH = """\
physics:
  u:
    type: pde
    equation:
      form: coefficient
      field: u
      unit: "1"
      source_unit: 1/s
      coefficients: {{damping: 1, diffusion: 1 m^2/s, source: {{expression: "p/1[s]"}}}}
    initial: {{u: 1}}
state_variables:
  q: {{physics: u, rate: "p/1[s]", initial: 0, coupling: {coupling}}}
  p: {{physics: u, maximum: u}}
"""


@pytest.mark.parametrize("coupling", ["explicit", "implicit"])
@pytest.mark.parametrize(("scheme", "order"), [("backward_euler", 1.0), ("crank_nicolson", 2.0)])
def test_a_source_and_a_rate_that_read_it_keep_the_order(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    scheme: str,
    order: float,
    coupling: str,
) -> None:
    errors: list[tuple[float, float]] = []
    for step in (0.05, 0.025):
        name = f"growth_{scheme}_{coupling}"
        body = GROWTH.format(coupling=coupling)
        out = _solve(write_model, shared_dir, name, body, step=step, scheme=scheme)
        u = _probes(out / "main_u_probes.csv", "u")[(1.0, "at")]
        q = _probes(out / "main_u_q_probes.csv", "q")[(1.0, "at")]
        p = _probes(out / "main_u_p_probes.csv", "p")[(1.0, "at")]
        assert p == pytest.approx(u, rel=1e-12)  # u only grows
        if coupling == "implicit":
            assert q == pytest.approx(u - 1, rel=1e-8)
        errors.append((abs(u - math.e), abs(q - (math.e - 1))))
    rates = [math.log2(a / b) for a, b in zip(*errors, strict=True)]
    print(f"growth, {scheme}, {coupling}: errors {errors}, orders {rates}")
    assert rates[0] == pytest.approx(order, abs=0.1)
    # the explicit variable's own scheme is of order 2, on a u of the step's order
    assert rates[1] == pytest.approx(order, abs=0.15)


READER = """\
  w:
    type: pde
    equation:
      form: coefficient
      field: w
      unit: "1"
      source_unit: 1/m^2
      coefficients: {diffusion: 1, absorption: 1 1/m^2, source: {expression: "p*1[1/(V*m)]"}}
"""


@pytest.mark.parametrize("strategy", ["segregated", "monolithic"])
def test_another_physics_of_the_group_reads_it(
    write_model: Callable[[str, str], Path], shared_dir: Path, strategy: str
) -> None:
    """``V`` reads ``w`` with a zero factor and ``w`` reads ``p``, which is uniform: ``w = p``."""
    body = FED.format(regions="left, right", reader=" + 0[S/m]*w", others=READER)
    text = BAR.format(name=f"group_{strategy}", step=0.25, scheme="backward_euler")
    text += f"    coupling_strategy: {strategy}\n"
    out = shared_dir / f"group_{strategy}"
    report = run(write_model(f"group_{strategy}", text + body), out)
    assert report.ok, [str(p) for p in report.problems]
    w = _probes(out / "main_w_probes.csv", "w")
    v = _probes(out / "main_V_probes.csv", "V")
    for t in (0.25, 1.0):
        assert w[(t, "far")] == pytest.approx(1.0, rel=1e-5)
    assert v[(0.25, "far")] == pytest.approx(0.8, rel=1e-6)
    assert v[(1.0, "far")] == pytest.approx(0.2, rel=1e-6)
