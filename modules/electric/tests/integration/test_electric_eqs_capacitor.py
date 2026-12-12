r"""Electroquasistatics (ADR 0044): a two-layer lossy capacitor under a step voltage.

Two planar layers in series, thicknesses :math:`d_1`, :math:`d_2`, conductivities
:math:`\sigma_k` and permittivities :math:`\varepsilon_k = \varepsilon_0 \varepsilon_{r,k}`,
uncharged (:math:`V = 0`) until a voltage :math:`U` is applied at :math:`t = 0`. The
total current density is the same in both layers and the fields add up to the
voltage:

.. math::

    \sigma_1 E_1 + \varepsilon_1 \dot E_1 = \sigma_2 E_2 + \varepsilon_2 \dot E_2,
    \qquad E_1 d_1 + E_2 d_2 = U,

so :math:`(\varepsilon_1 d_2 + \varepsilon_2 d_1) \dot E_1 = \sigma_2 U - (\sigma_1 d_2 +
\sigma_2 d_1) E_1`: :math:`E_1` relaxes exponentially from the capacitive division
:math:`E_1(0^+) = \varepsilon_2 U / (\varepsilon_1 d_2 + \varepsilon_2 d_1)` to the
resistive one :math:`E_1(\infty) = \sigma_2 U / (\sigma_1 d_2 + \sigma_2 d_1)` with the
time constant

.. math::

    \tau = \frac{\varepsilon_1 d_2 + \varepsilon_2 d_1}{\sigma_1 d_2 + \sigma_2 d_1}.

The potential is piecewise linear in :math:`x` at every instant, so P1 elements are
exact in space and the errors below are those of the time integration alone:

* the interface potential :math:`U - E_1 d_1` converges at order 1 (backward Euler)
  and 2 (Crank-Nicolson, with its backward Euler start-up from the jump);
* the terminal current (consistent, from the residual) holds the displacement
  current: it matches :math:`J = \sigma_1 E_1 + \varepsilon_1 \dot E_1`, it is the same
  at both ends, and with backward Euler the derived ``total_current_density`` is
  uniform and equal to it, while the conduction ``current_density`` is not;
* adaptive steps (ADR 0023) meet their tolerance.

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

EPS0 = 8.8541878188e-12  # F/m
D1, D2 = 1e-3, 2e-3  # m
SIGMA1, SIGMA2 = 2e-11, 1e-11  # S/m
EPS_R1, EPS_R2 = 2.0, 10.0
U = 10.0  # V
EPS1, EPS2 = EPS0 * EPS_R1, EPS0 * EPS_R2
TAU = (EPS1 * D2 + EPS2 * D1) / (SIGMA1 * D2 + SIGMA2 * D1)  # 2.48 s
END = 2.0  # s

MODEL = """\
schema_version: 1
name: capacitor
geometry:
  space: 1d
  regions: [first, second]
  boundaries: [high, low]
  source:
    primitive: interval
    layers: {{first: 1 mm, second: 2 mm}}
    sides: {{high: xmin, low: xmax}}
mesh: {{max_size: 0.25 mm}}
materials:
  a:
    regions: first
    properties: {{electrical_conductivity: 2e-11 S/m, relative_permittivity: 2}}
  b:
    regions: second
    properties: {{electrical_conductivity: 1e-11 S/m, relative_permittivity: 10}}
physics:
  electric:
    type: electric_currents
    options: {{formulation: electroquasistatic}}
    boundary_conditions:
      - {{type: electric_potential, boundaries: high, electric_potential: 10 V}}
      - {{type: ground, boundaries: low}}
    initial: {{electric_potential: 0 V}}
studies:
  main:
    steps:
      - {step}
probes:
  interface: {{point: [1 mm]}}
"""


def field_1(t: float) -> float:
    """Exact field in the first layer, E_1(t), in V/m."""
    start = EPS2 * U / (EPS1 * D2 + EPS2 * D1)
    final = SIGMA2 * U / (SIGMA1 * D2 + SIGMA2 * D1)
    return final + (start - final) * math.exp(-t / TAU)


def interface_potential(t: float) -> float:
    """Exact potential of the interface, in V."""
    return U - field_1(t) * D1


def total_current(t: float) -> float:
    """Exact total current density, sigma_1 E_1 + eps_1 dE_1/dt, in A/m^2."""
    final = SIGMA2 * U / (SIGMA1 * D2 + SIGMA2 * D1)
    rate = -(field_1(t) - final) / TAU
    return SIGMA1 * field_1(t) + EPS1 * rate


def _run(
    name: str,
    step: str,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> tuple[object, list[dict[str, str]]]:
    out = shared_dir / name
    report = run(write_model(name, MODEL.format(step=step)), out)
    assert report.ok, [str(p) for p in report.problems]
    return report, probe_rows(out / "main_electric_probes.csv")


def test_the_time_constant_of_the_two_layers() -> None:
    assert pytest.approx(2.4792, rel=1e-4) == TAU
    # Both limits: the capacitive division at once, the resistive one at the end.
    assert interface_potential(0) == pytest.approx(U * EPS1 * D2 / (EPS1 * D2 + EPS2 * D1))
    assert interface_potential(1e3) == pytest.approx(U * SIGMA1 * D2 / (SIGMA1 * D2 + SIGMA2 * D1))


@pytest.mark.parametrize(
    ("scheme", "steps", "expected"),
    [("backward_euler", (0.1, 0.05, 0.025), 1.0), ("crank_nicolson", (0.2, 0.1, 0.05), 2.0)],
)
def test_interface_potential_converges_in_time(
    scheme: str,
    steps: tuple[float, ...],
    expected: float,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    import numpy as np

    errors = []
    for i, dt in enumerate(steps):
        step = f"{{type: transient, scheme: {scheme}, span: {{end: {END} s, step: {dt} s}}}}"
        _, rows = _run(f"capacitor_{scheme}_{i}", step, write_model, shared_dir, probe_rows)
        last = rows[-1]
        assert float(last["time [s]"]) == pytest.approx(END)
        value = float(last["electric_potential [V]"])
        errors.append(abs(value - interface_potential(END)))
    rate = np.polyfit(np.log(steps), np.log(errors), 1)[0]
    print(f"EQS capacitor {scheme}: rate {rate:.2f}, errors {errors}")
    assert rate == pytest.approx(expected, abs=0.15), (rate, errors)
    assert errors[-1] < (1.2e-2 if scheme == "backward_euler" else 6e-4)  # of U = 10 V


def test_terminal_current_holds_the_displacement_current(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    dt = 0.005
    step = f"{{type: transient, scheme: backward_euler, span: {{end: {END} s, step: {dt} s}}}}"
    report, _ = _run("capacitor_current", step, write_model, shared_dir, probe_rows)
    result = report.result  # type: ignore[attr-defined]
    assert result is not None
    currents = {q.boundary: q for q in result.boundary_quantities if q.name == "current"}
    high, low = currents["high"], currents["low"]
    assert high.time == pytest.approx(END)  # backward Euler: the new level
    assert high.value == pytest.approx(-low.value, rel=1e-9)  # conserved, outward at both ends
    exact = total_current(END)
    conduction = SIGMA1 * field_1(END)
    print(f"EQS capacitor current: {low.value:.6e} A/m^2, exact {exact:.6e}")
    assert low.value == pytest.approx(exact, rel=5e-3)
    assert abs(exact - conduction) > 0.1 * abs(exact)  # the displacement part matters
    fields = {f.name: f for f in result.fields}
    total = fields["total_current_density"]
    assert total.minimum == pytest.approx(total.maximum, rel=1e-8)  # uniform (1D, BE)
    assert total.maximum == pytest.approx(low.value, rel=1e-8)
    conduction_field = fields["current_density"]
    assert conduction_field.maximum - conduction_field.minimum > 0.1 * abs(exact)
    assert "displacement_current_density" in fields


def test_adaptive_steps_meet_the_tolerance(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    step = (
        "{type: transient, scheme: crank_nicolson, span: {end: 6 s, step: 1 s}, "
        "adaptive: {tolerance: 1e-5, initial_step: 1e-3 s}}"
    )
    _, rows = _run("capacitor_adaptive", step, write_model, shared_dir, probe_rows)
    assert len(rows) == 7
    worst = max(
        abs(float(r["electric_potential [V]"]) - interface_potential(float(r["time [s]"])))
        for r in rows[1:]
    )
    print(f"EQS capacitor adaptive: worst error {worst:.3e} V")
    assert worst < 1e-3 * U
