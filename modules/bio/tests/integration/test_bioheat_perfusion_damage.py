r"""Thermal damage feeding back into the blood perfusion (vascular stasis, ``perfusion_damage``).

The perfusion becomes :math:`\omega_b = \omega_{b,0} f(\Omega)`, with
:math:`f = e^{-\Omega}` (``exponential``) or :math:`f = [\Omega < \Omega_c]`
(``stasis``), and goes to Newton's residual with the damage predicted
explicitly over each step. Checks, through ``omphys run``:

- **uniform (0-D) heating with feedback**: an insulated slab with a uniform
  source :math:`Q = 10 h_{v,0}` starts at its undamaged equilibrium
  :math:`T_a + 10` K; as the damage grows the perfusion falls and the tissue
  heats up. :math:`T` and :math:`\Omega` then obey the coupled ODE

  .. math::

      \rho c_p \dot T = Q - h_{v,0} e^{-\Omega} (T - T_a), \qquad
      \dot\Omega = A e^{-E_a / (R T)},

  integrated here with the classical Runge-Kutta method on 30 000 steps
  (the reference changes by less than 1e-11 when the steps are halved; scipy
  is not in the engine's environment). Backward Euler converges at order 1,
  Crank-Nicolson at order 2, in both :math:`T` and :math:`\Omega`; without
  the feedback the temperature would not move;
- **perfusion drops to the expected fraction** where the damage is known
  exactly, on the same slab: one backward Euler step from the equilibrium, whose
  predicted damage is :math:`\Omega^* = \Delta t \, k(T_{eq})`; the step's
  heat balance gives the perfusion fraction, :math:`e^{-\Omega^*}` to
  round-off. With ``stasis`` the temperature holds at :math:`T_{eq}` (so
  :math:`\Omega = k(T_{eq}) t` exactly) until the first step whose damage
  reaches :math:`\Omega_c` (1 by default, and ``stasis_damage: 2``); from there
  the perfusion is zero and the tissue heats at :math:`Q / (\rho c_p)`,
  exactly; below :math:`\Omega_c` nothing changes;
- the option without ``thermal_damage: arrhenius`` is refused.

The MMS and closed-form tests of the other files run with the feedback off
(the default ``perfusion_damage: none``). Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

GAS = 8.314462618  # J/(mol*K)
A, E_A = 2.0e30, 2.0e5  # 1/s, J/mol: illustrative, k(320 K) ~ 5e-3 1/s
RHO, C_P = 1090.0, 3421.0  # kg/m^3, J/(kg*K)
RHO_B, C_B, T_A = 1050.0, 3617.0, 310.15  # kg/m^3, J/(kg*K), K
OMEGA_0 = 5.0e-3  # 1/s
H_0 = OMEGA_0 * RHO_B * C_B  # W/(m^3*K)
Q = 10.0 * H_0  # W/m^3: undamaged equilibrium at T_a + 10 K
LENGTH = 0.01  # m
END = 300.0  # s

MODEL = """\
schema_version: 1
name: {name}
geometry:
  space: 1d
  regions: [tissue]
  boundaries: [left, right]
  source: {{primitive: interval, size: [{length!r} m], sides: {{left: xmin, right: xmax}}}}
mesh: {{max_size: {max_size!r} m}}
materials:
  tissue:
    regions: tissue
    properties:
      thermal_conductivity: 0.5 W/(m*K)
      density: {rho!r} kg/m^3
      heat_capacity: {c_p!r} J/(kg*K)
      blood_perfusion_rate: {omega!r} 1/s
      damage_frequency_factor: {a!r} 1/s
      damage_activation_energy: {e_a!r} J/mol
physics:
  bio:
    type: bioheat
    options: {{{options}}}
    parameters:
      blood_density: {rho_b!r} kg/m^3
      blood_heat_capacity: {c_b!r} J/(kg*K)
      arterial_temperature: {t_a!r} K
{parameters}{body}    initial: {{temperature: {start!r} K}}
studies:
  main:
    steps:
      - {{type: transient, span: {{end: {end!r} s, step: {dt!r} s}}, scheme: {scheme}}}
"""


def _run(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    name: str,
    **given: Any,
) -> Any:
    values: dict[str, Any] = {
        "length": LENGTH,
        "max_size": LENGTH / 2,
        "rho": RHO,
        "c_p": C_P,
        "omega": OMEGA_0,
        "a": A,
        "e_a": E_A,
        "rho_b": RHO_B,
        "c_b": C_B,
        "t_a": T_A,
        "options": "thermal_damage: arrhenius, perfusion_damage: exponential",
        "parameters": "",
        "body": "",
        "start": T_A + 10.0,
        "end": END,
        "dt": 10.0,
        "scheme": "backward_euler",
    }
    values.update(given)
    return run(write_model(name, MODEL.format(name=name, **values)), shared_dir / name)


def _last(report: Any, field: str, end: float = END) -> tuple[float, float]:
    """Range (min, max) of ``field`` at the end of the step, from the run manifest."""
    entries = [e for e in report.manifest["fields"] if e["name"] == field]
    entry = max(entries, key=lambda e: e["time"])
    assert entry["time"] == pytest.approx(end)
    return entry["min"], entry["max"]


def _rate(temperature: float) -> float:
    return math.exp(math.log(A) - E_A / (GAS * temperature))


def _reference(steps: int) -> tuple[float, float]:
    """(T, Omega) at END of the coupled ODE, by the classical Runge-Kutta method."""

    def rhs(t: float, omega: float) -> tuple[float, float]:
        return (Q - H_0 * math.exp(-omega) * (t - T_A)) / (RHO * C_P), _rate(t)

    t, omega, h = T_A + 10.0, 0.0, END / steps
    for _ in range(steps):
        k1 = rhs(t, omega)
        k2 = rhs(t + h / 2 * k1[0], omega + h / 2 * k1[1])
        k3 = rhs(t + h / 2 * k2[0], omega + h / 2 * k2[1])
        k4 = rhs(t + h * k3[0], omega + h * k3[1])
        t += h / 6 * (k1[0] + 2 * k2[0] + 2 * k3[0] + k4[0])
        omega += h / 6 * (k1[1] + 2 * k2[1] + 2 * k3[1] + k4[1])
    return t, omega


SOURCE = (
    f"    sources:\n      - {{type: heat_source, regions: tissue, power_density: {Q!r} W/m^3}}\n"
)


@pytest.mark.parametrize(("scheme", "order"), [("backward_euler", 1.0), ("crank_nicolson", 2.0)])
def test_uniform_heating_follows_the_coupled_ode(
    scheme: str,
    order: float,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    exact_t, exact_omega = _reference(30000)
    check_t, check_omega = _reference(60000)
    assert abs(check_t - exact_t) < 1e-9
    assert abs(check_omega - exact_omega) < 1e-11
    assert exact_t - (T_A + 10.0) > 5.0  # the feedback heats the tissue by ~7 K
    errors_t, errors_omega = [], []
    for dt in (20.0, 10.0, 5.0, 2.5):
        name = f"feedback_{scheme}_{dt!r}".replace(".", "_")
        report = _run(write_model, shared_dir, name, body=SOURCE, dt=dt, scheme=scheme)
        assert report.ok, [str(p) for p in report.problems]
        low, high = _last(report, "temperature")
        assert high - low < 1e-9  # uniform: no gradient ever appears
        omega_low, omega_high = _last(report, "thermal_damage")
        assert omega_high - omega_low < 1e-9
        errors_t.append(abs(high - exact_t))
        errors_omega.append(abs(omega_high - exact_omega))
    rates_t = [math.log2(a / b) for a, b in pairwise(errors_t)]
    rates_omega = [math.log2(a / b) for a, b in pairwise(errors_omega)]
    print(
        f"perfusion feedback {scheme}: T {exact_t:.10g} K, Omega {exact_omega:.10g}; "
        f"T errors {errors_t} rates {rates_t}; Omega errors {errors_omega} rates {rates_omega}"
    )
    assert rates_t[-1] == pytest.approx(order, abs=0.15)
    assert rates_omega[-1] == pytest.approx(order, abs=0.15)


T_EQ = T_A + 10.0  # K: equilibrium of the undamaged tissue with the source Q


def _uniform_end(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    name: str,
    options: str,
    end: float,
    dt: float,
    parameters: str = "",
) -> tuple[float, float]:
    """(T, Omega) at ``end`` of the insulated slab with the source, from the equilibrium."""
    report = _run(
        write_model,
        shared_dir,
        name,
        options=options,
        parameters=parameters,
        body=SOURCE,
        end=end,
        dt=dt,
    )
    assert report.ok, [str(p) for p in report.problems]
    low, high = _last(report, "temperature", end)
    omega_low, omega_high = _last(report, "thermal_damage", end)
    assert high - low < 1e-9
    assert omega_high - omega_low < 1e-12
    return high, omega_high


def test_exponential_perfusion_is_exp_minus_the_predicted_damage(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    # One backward Euler step of dt from the equilibrium: the damage predicted at
    # the new level is Omega* = dt k(T_eq), exactly, and the step's balance
    # rho c_p (T1 - T_eq) / dt = Q - h_0 f (T1 - T_a) gives the perfusion fraction f.
    dt = END
    predicted = dt * _rate(T_EQ)
    assert 1.0 < predicted < 2.0
    t_1, omega_1 = _uniform_end(
        write_model,
        shared_dir,
        "exponential_one_step",
        "thermal_damage: arrhenius, perfusion_damage: exponential",
        dt,
        dt,
    )
    fraction = (Q - RHO * C_P * (t_1 - T_EQ) / dt) / (H_0 * (t_1 - T_A))
    print(
        f"exponential: Omega* {predicted:.12g}, fraction {fraction:.15g} vs "
        f"{math.exp(-predicted):.15g}; T1 {t_1:.12g} K"
    )
    assert t_1 > T_EQ + 1.0  # the perfusion fell, the tissue heated up
    assert fraction == pytest.approx(math.exp(-predicted), rel=1e-9)
    assert omega_1 == pytest.approx(0.5 * dt * (_rate(T_EQ) + _rate(t_1)), rel=1e-10)


@pytest.mark.parametrize(
    ("critical", "parameters"), [(1.0, ""), (2.0, "      stasis_damage: 2\n")]
)
def test_stasis_stops_the_perfusion_once_the_damage_reaches_the_critical_value(
    critical: float,
    parameters: str,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    # From the equilibrium, T stays at T_eq while the perfusion flows, so the
    # damage grows as k(T_eq) t, exactly. The perfusion stops in the step at whose
    # end the (predicted, here exact) damage reaches Omega_c; from then on
    # (backward Euler) the tissue heats at Q / (rho c_p) exactly, whatever the
    # damage does.
    dt, end = 10.0, 500.0
    rate = _rate(T_EQ)
    steps = math.ceil(critical / (rate * dt) - 1e-12)  # first n with n dt k >= Omega_c
    stop = steps * dt
    assert stop < end - 3 * dt
    assert abs(critical / (rate * dt) - round(critical / (rate * dt))) > 0.05  # clear switch
    t_end, _ = _uniform_end(
        write_model,
        shared_dir,
        f"stasis_{round(critical)}",
        "thermal_damage: arrhenius, perfusion_damage: stasis",
        end,
        dt,
        parameters,
    )
    expected = T_EQ + Q / (RHO * C_P) * (end - stop + dt)
    print(
        f"stasis Omega_c {critical:g}: stopped in the step ending at {stop:g} s "
        f"(Omega = {rate * stop:.4f}); T {t_end:.12g} vs {expected:.12g} K"
    )
    assert t_end == pytest.approx(expected, abs=1e-8)


def test_stasis_below_the_critical_damage_keeps_the_perfusion(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    end = 0.8 / _rate(T_EQ)  # Omega = 0.8 < 1 at the end
    t_end, omega = _uniform_end(
        write_model,
        shared_dir,
        "stasis_below",
        "thermal_damage: arrhenius, perfusion_damage: stasis",
        end,
        end / 8,
    )
    assert omega == pytest.approx(0.8, rel=1e-10)
    assert t_end == pytest.approx(T_EQ, abs=1e-9)  # still the undamaged equilibrium


def test_feedback_without_damage_is_refused(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    report = _run(
        write_model, shared_dir, "refused", options="perfusion_damage: exponential", body=SOURCE
    )
    assert not report.ok
    assert any("thermal_damage: arrhenius" in str(p) for p in report.problems), report.problems
