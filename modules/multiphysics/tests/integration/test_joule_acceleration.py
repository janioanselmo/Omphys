"""Aitken and Anderson acceleration of the segregated fixed point (ADR 0018), on Joule heating.

The Kohlrausch bar of ``test_joule_monolithic`` (sigma linear in T between
equipotential, isothermal electrodes; exact T as a function of V), 1D, P2,
loop tolerance 1e-11:

- moderate coupling (sigma falling with T): plain sweeps, constant
  relaxation, Aitken and Anderson give the same fields; both accelerations
  take fewer sweeps than plain sweeps;
- strong coupling (sigma rising with T, T - T0 up to 319 K in the middle):
  plain sweeps do not converge, constant under-relaxation needs many sweeps,
  Aitken and Anderson converge in far fewer, to the Kohlrausch relation.

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

T0, K = 300.0, 50.0  # K, W/(m K)

BAR = """\
schema_version: 1
name: {name}
geometry:
  space: 1d
  regions: [bar]
  boundaries: [terminal, ground_end]
  source: {{primitive: interval, size: [10 cm], sides: {{terminal: xmin, ground_end: xmax}}}}
mesh: {{max_size: 1 mm}}
materials:
  m:
    regions: bar
    properties:
      thermal_conductivity: 50 W/(m*K)
      electrical_conductivity:
        table: {{temperature: [300 K, {t1} K], value: [1e6 S/m, {s1} S/m]}}
physics:
  electric:
    type: electric_currents
    discretization: {{degree: 2}}
    boundary_conditions:
      - {{type: electric_potential, boundaries: terminal, electric_potential: {u} V}}
      - {{type: ground, boundaries: ground_end}}
  heat:
    type: heat_transfer
    discretization: {{degree: 2}}
    boundary_conditions:
      - {{type: temperature, boundaries: [terminal, ground_end], temperature: 300 K}}
couplings:
  joule: {{type: joule_heating, physics: {{electric: electric, heat: heat}}}}
studies:
  main:
    steps:
      - type: stationary
        coupling: {{tolerance: 1e-11, max_iterations: {sweeps}{settings}}}
        solver: {{relative_tolerance: 1e-12}}
probes:
  quarter: {{point: [2.5 cm]}}
  middle: {{point: [5 cm]}}
"""

MODERATE = (-0.004, 0.15)  # beta (1/K), U (V)
STRONG = (0.02, 0.2)  # sigma0 beta U^2 / (8 k) = 2: T - T0 = (e^2 - 1) / beta in the middle


def _kohlrausch(potential: float, beta: float, u: float) -> float:
    """T where the potential is V: k/(sigma0 beta) ln(1 + beta theta) = V (U - V) / 2."""
    return T0 + math.expm1(1e6 * beta * potential * (u - potential) / (2 * K)) / beta


def _bar(
    name: str,
    case: tuple[float, float],
    settings: str,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
    sweeps: int = 200,
) -> tuple[dict[str, tuple[float, float]] | None, dict[str, Any] | str]:
    """Run a bar; (V, T) by probe and the coupling report, or None and the problems."""
    beta, u = case
    t1 = 400.0 if beta < 0 else 1000.0  # the table must stay positive
    text = BAR.format(
        name=name,
        t1=t1,
        s1=1e6 * (1 + beta * (t1 - T0)),
        u=u,
        sweeps=sweeps,
        settings=settings,
    )
    out = shared_dir / name
    report = run(write_model(name, text), out)
    if not report.ok:
        return None, " ".join(str(p) for p in report.problems)
    assert report.result is not None
    potentials = {r["probe"]: r for r in probe_rows(out / "main_electric_probes.csv")}
    temperatures = {r["probe"]: r for r in probe_rows(out / "main_heat_probes.csv")}
    values = {
        probe: (
            float(potentials[probe]["electric_potential [V]"]),
            float(temperatures[probe]["temperature [K]"]),
        )
        for probe in potentials
    }
    entry: dict[str, Any] = report.result.info["coupling"][0]
    return values, entry


VARIANTS = {  # name: coupling settings
    "plain": "",
    "relaxed": ", relaxation: 0.5",
    "aitken": ", acceleration: aitken",
    "anderson": ", acceleration: anderson",
}


def test_moderate_coupling_needs_fewer_sweeps(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    beta, u = MODERATE
    sweeps: dict[str, int] = {}
    fields: dict[str, dict[str, tuple[float, float]]] = {}
    for variant, settings in VARIANTS.items():
        values, entry = _bar(
            f"moderate_{variant}", MODERATE, settings, write_model, shared_dir, probe_rows
        )
        assert values is not None, entry
        assert isinstance(entry, dict)
        sweeps[variant] = entry["iterations"]
        fields[variant] = values
        if variant in ("aitken", "anderson"):
            assert entry["acceleration"] == variant
    print(f"moderate coupling, sweeps: {sweeps}")
    for variant, values in fields.items():
        for probe, (v, t) in values.items():
            v_plain, t_plain = fields["plain"][probe]
            assert v == pytest.approx(v_plain, rel=1e-10), (variant, probe)
            assert t - T0 == pytest.approx(t_plain - T0, rel=1e-8), (variant, probe)
            assert t - T0 == pytest.approx(_kohlrausch(v, beta, u) - T0, rel=1e-6)
    assert sweeps["aitken"] < sweeps["plain"]
    assert sweeps["anderson"] < sweeps["plain"]


def test_strong_coupling_converges_with_acceleration(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    beta, u = STRONG
    sweeps: dict[str, int | None] = {}
    for variant, settings in VARIANTS.items():
        values, entry = _bar(
            f"strong_{variant}", STRONG, settings, write_model, shared_dir, probe_rows
        )
        if values is None:
            assert isinstance(entry, str)
            assert "the segregated loop did not converge in 200 iterations" in entry
            sweeps[variant] = None
            continue
        assert isinstance(entry, dict)
        sweeps[variant] = entry["iterations"]
        for probe, (v, t) in values.items():
            exact = _kohlrausch(v, beta, u)
            assert t - T0 == pytest.approx(exact - T0, rel=1e-4), (variant, probe)
        assert values["middle"][1] - T0 == pytest.approx((math.e**2 - 1) / beta, rel=1e-4)
    print(f"strong coupling, sweeps (None: not converged in 200): {sweeps}")
    assert sweeps["plain"] is None
    aitken, anderson, relaxed = sweeps["aitken"], sweeps["anderson"], sweeps["relaxed"]
    assert aitken is not None and anderson is not None
    if relaxed is not None:
        assert aitken < relaxed and anderson < relaxed
    assert anderson <= 40
