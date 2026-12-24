"""Implicit coupling of user state variables with their carrier (ADR 0042, addendum 12/12/2026).

With ``coupling: implicit`` the field and the state are solved together in each
step (fixed point with Aitken relaxation, to ``coupling_tolerance``); with the
default ``explicit`` the forms read a predictor built at the start of the step.

1. **Relaxation through the field**, exact: ``u = p`` (a quasi-static ``pde``
   with no gradient, the source reading ``p``) and ``dp/dt = -k u``, so
   ``p = exp(-k t)``. Implicit, the step is the trapezoidal rule of the coupled
   system, ``p_{n+1} = p_n (1 - z/2)/(1 + z/2)`` with ``z = k dt``, to the
   tolerance, order 2 and bounded at any ``z``; explicit, the lag gives
   ``p_{n+1} = p_n (1 - z + z^2/2)`` with ``u`` one step behind, which at
   ``z = 2`` flips the sign of the solution.
2. **MMS in time** on a bar, ``u_t - u_xx + K u = K p + f`` (P2, exact in space)
   and ``dp/dt = K (u - p) + g``, ``u = (1 + x^2) cos t``, ``p = (1 + x) cos t``:
   implicit, backward Euler is order 1 and Crank-Nicolson order 2 from the
   coarsest step; explicit, the same steps are pre-asymptotic (lower orders and
   larger errors).
3. **Conductivity fed back by the state** (Newton's method in the carrier, each
   solve starting from the last one): order 2 in ``s``, as the explicit
   predictor (a mild coupling, where the predictor's lag costs nothing).
4. **A segregated group**: the carrier iterated with another physics gives the
   result of the single physics, to the tolerances.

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
  regions: [bar]
  boundaries: [start, end]
  source:
    primitive: interval
    layers: {{bar: 1 m}}
    sides: {{start: xmin, end: xmax}}
mesh: {{max_size: {mesh} m}}
materials: {{}}
studies:
  main: {{steps: [{{type: transient, span: {{end: 1 s, step: {step} s}}, scheme: {scheme}}}]}}
probes:
  at: {{point: [0.3 m]}}
"""

RELAXATION = """\
physics:
  u:
    type: pde
    equation:
      form: coefficient
      field: u
      unit: "1"
      source_unit: 1/m^2
      coefficients: {{diffusion: 1, absorption: 1 1/m^2, source: {{expression: "p*1[1/m^2]"}}}}
state_variables:
  p:
    physics: u
    rate: "-k*u"
    initial: 1
    coupling: {coupling}
parameters: {{k: 4 1/s}}
"""


def _last(folder: Path, file: str, name: str) -> float:
    """The last value of ``name`` at the probe, read on rank 0 and shared."""
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    value = None
    if comm.rank == 0:
        with (folder / file).open(encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
        column = next(key for key in rows[0] if key.startswith(f"{name} ["))
        value = float(rows[-1][column])
    found: float = comm.bcast(value, root=0)
    return found


def _solve(
    write_model: Callable[[str, str], Path],
    folder: Path,
    name: str,
    physics: str,
    *,
    step: float,
    scheme: str = "backward_euler",
    mesh: float = 0.25,
) -> tuple[Path, list[str]]:
    text = BAR.format(name=name, step=step, scheme=scheme, mesh=mesh) + physics
    out = folder / f"{name}_{step:g}".replace(".", "p")
    report = run(write_model(name, text), out)
    assert report.ok, [str(p) for p in report.problems]
    notes = [n for n in report.result.info.get("notes", []) if "implicit coupling" in n]
    return out, notes


def test_a_relaxation_through_the_field_is_the_trapezoidal_rule(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    k = 4.0
    errors = []
    for step in (0.5, 0.25, 0.125, 0.0625):
        out, notes = _solve(write_model, shared_dir, "relax_implicit",
                            RELAXATION.format(coupling="implicit"), step=step)  # fmt: skip
        p = _last(out, "main_u_p_probes.csv", "p")
        z, n = k * step, round(1 / step)
        trapezoid = ((1 - z / 2) / (1 + z / 2)) ** n
        print(f"relaxation, implicit, dt {step}: p(1) = {p:.10e}, trapezoid {trapezoid:.10e}")
        print(f"  {notes}")
        assert p == pytest.approx(trapezoid, rel=1e-6, abs=1e-9)
        assert len(notes) == 1
        errors.append(abs(p - math.exp(-k)))
    rates = [math.log2(a / b) for a, b in pairwise(errors[1:])]
    print(f"relaxation, implicit: errors {errors}, orders {rates}")
    assert all(r == pytest.approx(2.0, abs=0.1) for r in rates)
    out, notes = _solve(write_model, shared_dir, "relax_explicit",
                        RELAXATION.format(coupling="explicit"), step=0.5)  # fmt: skip
    p = _last(out, "main_u_p_probes.csv", "p")
    print(f"relaxation, explicit, dt 0.5 (k dt = 2): p(1) = {p:.6e}, exact {math.exp(-k):.6e}")
    assert not notes
    assert p < -0.5  # the lagged field flips the solution; the implicit one gives 0


MMS = """\
physics:
  u:
    type: pde
    discretization: {{degree: 2}}
    equation:
      form: coefficient
      field: u
      unit: "1"
      source_unit: 1/s
      coefficients:
        damping: 1
        diffusion: 1 m^2/s
        absorption: {{expression: "K"}}
        source: {{expression: "K*p + ({f0} + K*1[s]*({uex} - {pex}))/1[s]"}}
    initial: {{u: {{expression: "{u0}"}}}}
    boundary_conditions:
      - {{type: dirichlet, boundaries: start, u: {{expression: "cos(t/1[s])"}}}}
      - {{type: dirichlet, boundaries: end, u: {{expression: "2*cos(t/1[s])"}}}}
state_variables:
  p:
    physics: u
    rate: "K*(u - p) + ({pt} - K*1[s]*({uex} - {pex}))/1[s]"
    initial: {{expression: "{p0}"}}
    coupling: {coupling}
parameters: {{K: {K} 1/s}}
"""


def _mms(coupling: str, k: float) -> str:
    def space_time(text: str) -> str:
        return text.replace("X", "(x/1[m])").replace("T", "(t/1[s])")

    return MMS.format(
        coupling=coupling,
        K=k,
        f0=space_time("(-(1 + X*X)*sin(T) - 2*cos(T))"),
        uex=space_time("(1 + X*X)*cos(T)"),
        pex=space_time("(1 + X)*cos(T)"),
        pt=space_time("(-(1 + X)*sin(T))"),
        u0=space_time("1 + X*X"),
        p0=space_time("1 + X"),
    )


@pytest.mark.parametrize(
    ("scheme", "k", "steps", "order"),
    [
        ("backward_euler", 1.0, (0.1, 0.05, 0.025), 1.0),
        ("crank_nicolson", 20.0, (0.0125, 0.00625, 0.003125), 2.0),
    ],
)
def test_mms_in_time_with_a_state_coupled_to_the_field(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    scheme: str,
    k: float,
    steps: tuple[float, ...],
    order: float,
) -> None:
    """On a fine mesh: the exchange is integrated at the nodes, and its error in space (1.1e-5 on
    four cells, falling as ``h^4``) must stay below the smallest error in time."""
    exact_u, exact_p = 1.09 * math.cos(1.0), 1.3 * math.cos(1.0)  # at x = 0.3 m, t = 1 s
    found: dict[str, tuple[list[float], list[float]]] = {}
    for coupling in ("explicit", "implicit"):
        us, ps = [], []
        for step in steps:
            out, notes = _solve(write_model, shared_dir, f"mms_{scheme}_{coupling}",
                                _mms(coupling, k), step=step, scheme=scheme,
                                mesh=0.025)  # fmt: skip
            us.append(abs(_last(out, "main_u_probes.csv", "u") - exact_u))
            ps.append(abs(_last(out, "main_u_p_probes.csv", "p") - exact_p))
            print(f"mms {scheme} {coupling} dt {step}: u {us[-1]:.3e} p {ps[-1]:.3e} {notes}")
        found[coupling] = (us, ps)
    rates = {
        c: [math.log2(a / b) for a, b in pairwise(us if order == 1.0 else ps)]
        for c, (us, ps) in found.items()
    }
    print(f"mms {scheme}: orders {rates}")
    assert all(r == pytest.approx(order, abs=0.06) for r in rates["implicit"])
    if order == 1.0:
        assert rates["explicit"][0] < rates["implicit"][0] - 0.1  # pre-asymptotic
    else:  # the variable and the field take the same rule
        assert all(
            e > 100 * i for e, i in zip(found["explicit"][1], found["implicit"][1], strict=True)
        )


FED = """\
physics:
  V:
    type: pde
    equation:
      form: coefficient
      field: V
      unit: V
      source_unit: A/m^3
      coefficients: {{diffusion: {{expression: "1[S/m] + 1[S/m]*s{reader}"}}}}
    boundary_conditions:
      - {{type: dirichlet, boundaries: start, V: 0 V}}
      - {{type: flux, boundaries: end, flux: 2 A/m^2}}
{others}state_variables:
  s:
    physics: V
    rate: "0.5[m/(V*s)]*norm(grad(V))"
    initial: 0
    coupling: {coupling}
"""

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


def test_a_conductivity_fed_back_by_the_state_newton(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """``sigma = 1 + s``, ``ds/dt = k |grad V| = k J/sigma``: ``s = -1 + sqrt(1 + 2t)``."""
    exact = -1.0 + math.sqrt(3.0)
    found: dict[str, list[float]] = {}
    for coupling in ("explicit", "implicit"):
        physics = FED.format(coupling=coupling, reader="", others="")
        errors = []
        for step in (0.1, 0.05, 0.025):
            out, notes = _solve(write_model, shared_dir, f"fed_{coupling}", physics, step=step)
            errors.append(abs(_last(out, "main_V_s_probes.csv", "s") - exact))
            print(f"fed {coupling} dt {step}: error {errors[-1]:.3e} {notes}")
        found[coupling] = errors
    rates = {c: [math.log2(a / b) for a, b in pairwise(e)] for c, e in found.items()}
    print(f"fed: orders {rates}")
    assert all(r == pytest.approx(2.0, abs=0.1) for r in rates["implicit"] + rates["explicit"])


def test_a_segregated_group_gives_the_single_physics_result(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """``V`` reads ``w`` with a zero factor and ``w`` reads ``s``: one segregated group."""
    alone = FED.format(coupling="implicit", reader="", others="")
    grouped = FED.format(coupling="implicit", reader=" + 0[S/m]*w", others=READER)
    out, _ = _solve(write_model, shared_dir, "fed_alone", alone, step=0.05)
    reference = _last(out, "main_V_s_probes.csv", "s")
    out, notes = _solve(write_model, shared_dir, "fed_group", grouped, step=0.05)
    s = _last(out, "main_V_s_probes.csv", "s")
    w = _last(out, "main_w_probes.csv", "w")
    print(f"group: s {s:.12f} alone {reference:.12f}, w {w:.12f}; {notes}")
    assert len(notes) == 1
    assert s == pytest.approx(reference, rel=1e-6)
    assert w == pytest.approx(s, rel=1e-5)  # w solves w = s at the end of the step
