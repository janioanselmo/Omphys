r"""Arrhenius thermal damage of ``bioheat`` against closed forms (ADR 0032 item 5.2, ADR 0038).

Through ``omphys run``, with Henriques' skin parameters (A = 3.1e98 1/s,
E_a = 628 kJ/mol; illustrative) and the damage read from the run manifest
(its range at the end of each step; the temperature is uniform, so is Omega):

- **constant temperature** (tissue at the arterial temperature, insulated):
  :math:`\Omega = A e^{-E_a/(RT)} t` to round-off, nodal (P1, P2) and cellwise;
  also across two transient steps (the damage continues from the first) and in
  a coupled cluster (``joule_heating`` with no voltage, so the coupled path of
  the backend advances it);
- **linear ramp** :math:`T = T_0 + b t` (no perfusion, a uniform source
  :math:`\rho c_p b` and both faces at :math:`T_0 + b t`: backward Euler is then
  exact): the trapezoidal rule converges at order 2 to the closed form of the
  exponential integral;
- **warming by the blood** with adaptive steps (ADR 0023), whose size the temperature alone
  sets: :math:`T = T_a + (T_0 - T_a) e^{-\beta t}`, and the damage is the integral of its rate,
  by Simpson's rule on a fine grid. A first step far too large makes the run reject attempts,
  which must add nothing to the damage;
- a damage asked for without any tissue parameter is refused.

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from itertools import pairwise
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

A, E_A = 3.1e98, 6.28e5  # 1/s, J/mol
RHO, C_P = 1109.0, 3391.0  # kg/m^3, J/(kg*K)

MODEL = """\
schema_version: 1
name: {name}
geometry:
  space: 1d
  regions: [skin]
  boundaries: [surface, core]
  source: {{primitive: interval, size: [10 mm], sides: {{surface: xmin, core: xmax}}}}
mesh: {{max_size: 1 mm}}
materials:
  skin:
    regions: skin
    properties:
      thermal_conductivity: 0.37 W/(m*K)
      density: 1109 kg/m^3
      heat_capacity: 3391 J/(kg*K)
      blood_perfusion_rate: {perfusion}
{damage}{extra_materials}physics:
  tissue:
    type: bioheat
    discretization: {{degree: {degree}}}
    options: {{thermal_damage: arrhenius, damage_field: {field}}}
    parameters:
      blood_density: 1050 kg/m^3
      blood_heat_capacity: 3617 J/(kg*K)
      arterial_temperature: {arterial}
{tissue}    initial: {{temperature: {start}}}
{extra_physics}studies:
  main:
    steps:
{steps}"""

DAMAGE = """\
      damage_frequency_factor: 3.1e98 1/s
      damage_activation_energy: 628 kJ/mol
"""


def _step(end: float, dt: float, start: float = 0.0) -> str:
    return (
        f"      - {{type: transient, span: {{start: {start!r} s, end: {end!r} s, "
        f"step: {dt!r} s}}, scheme: backward_euler}}\n"
    )


def _model(name: str, steps: str, **given: Any) -> str:
    values: dict[str, Any] = {
        "perfusion": "1e-3 1/s",
        "damage": DAMAGE,
        "extra_materials": "",
        "degree": 1,
        "field": "nodal",
        "arterial": "50 degC",
        "tissue": "",
        "start": "50 degC",
        "extra_physics": "",
    }
    values.update(given)
    return MODEL.format(name=name, steps=steps, **values)


def _damage(
    write_model: Callable[[str, str], Path], shared_dir: Path, name: str, text: str
) -> list[dict[str, Any]]:
    """Run the model; return the manifest's ``thermal_damage`` entries, in time order."""
    out = shared_dir / name
    report = run(write_model(name, text), out)
    assert report.ok, [str(p) for p in report.problems]
    entries = [e for e in report.manifest["fields"] if e["name"] == "thermal_damage"]
    assert entries, report.manifest["fields"]
    assert all(e["physics"] == "tissue" and e["unit"] == "1" for e in entries)
    stem = "main_step1_tissue" if (out / "main_step1_tissue.xdmf").exists() else "main_tissue"
    assert (out / f"{stem}_thermal_damage.xdmf").exists(), sorted(p.name for p in out.iterdir())
    return sorted(entries, key=lambda e: e["time"])


@pytest.mark.parametrize(("degree", "field"), [(1, "nodal"), (2, "nodal"), (1, "cellwise")])
def test_constant_temperature_is_exact(
    degree: int,
    field: str,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    damage_reference: SimpleNamespace,
) -> None:
    name = f"constant_p{degree}_{field}"
    [entry] = _damage(
        write_model,
        shared_dir,
        name,
        _model(name, _step(600.0, 60.0), degree=degree, field=field),
    )
    exact = damage_reference.constant(A, E_A, 50.0 + 273.15, 600.0)
    print(f"{name}: Omega {entry['min']:.15g} .. {entry['max']:.15g}, exact {exact:.15g}")
    assert 0.1 < exact < 10
    assert entry["time"] == pytest.approx(600.0)
    assert entry["min"] == pytest.approx(exact, rel=1e-10)
    assert entry["max"] == pytest.approx(exact, rel=1e-10)


def test_damage_continues_across_steps(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    damage_reference: SimpleNamespace,
) -> None:
    steps = _step(300.0, 30.0) + _step(600.0, 60.0, start=300.0)
    entries = _damage(write_model, shared_dir, "two_steps", _model("two_steps", steps))
    first, second = entries
    assert first["max"] == pytest.approx(
        damage_reference.constant(A, E_A, 323.15, 300.0), rel=1e-10
    )
    assert second["max"] == pytest.approx(
        damage_reference.constant(A, E_A, 323.15, 600.0), rel=1e-10
    )


def test_coupled_cluster_advances_the_damage(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    damage_reference: SimpleNamespace,
) -> None:
    extra_materials = "      electrical_conductivity: 0.2 S/m\n"
    extra_physics = """\
  electric:
    type: electric_currents
    boundary_conditions:
      - {type: ground, boundaries: [surface, core]}
couplings:
  joule:
    type: joule_heating
    physics: {electric: electric, heat: tissue}
"""
    text = _model(
        "coupled",
        _step(600.0, 60.0),
        extra_materials=extra_materials,
        extra_physics=extra_physics,
    )
    [entry] = _damage(write_model, shared_dir, "coupled", text)
    exact = damage_reference.constant(A, E_A, 323.15, 600.0)
    assert entry["min"] == pytest.approx(exact, rel=1e-10)
    assert entry["max"] == pytest.approx(exact, rel=1e-10)


def test_linear_ramp_converges_at_order_two(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    damage_reference: SimpleNamespace,
) -> None:
    start, rate, end = 310.15, 20.0 / 600.0, 600.0  # K, K/s, s: 37 to 57 degC
    wall = f'{{expression: "{start!r}[K] + {rate!r}[K/s]*t"}}'
    tissue = (
        "    boundary_conditions:\n"
        f"      - {{type: temperature, boundaries: [surface, core], temperature: {wall}}}\n"
        "    sources:\n"
        f"      - {{type: heat_source, regions: skin, "
        f"power_density: {RHO * C_P * rate!r} W/m^3}}\n"
    )
    exact = damage_reference.ramp(A, E_A, start, rate, end)
    errors = []
    for dt in (60.0, 30.0, 15.0):
        name = f"ramp_{round(dt)}"
        [entry] = _damage(
            write_model,
            shared_dir,
            name,
            _model(
                name,
                _step(end, dt),
                perfusion="0 1/s",
                arterial="37 degC",
                start=f"{start!r} K",
                tissue=tissue,
            ),
        )
        assert entry["max"] - entry["min"] <= 1e-12 * entry["max"]  # uniform
        errors.append(abs(entry["max"] - exact) / exact)
    rates = [math.log2(a / b) for a, b in pairwise(errors)]
    print(f"ramp: Omega {exact:.6g}; relative errors {errors}; rates {rates}")
    assert all(r == pytest.approx(2.0, abs=0.05) for r in rates)


@pytest.mark.parametrize(
    ("scheme", "tolerances", "order"),
    [("backward_euler", (1e-5, 1e-6, 1e-7), 1), ("crank_nicolson", (1e-7, 1e-8, 1e-9), 2)],
)
def test_adaptive_steps_converge_to_the_integral_of_the_damage(
    scheme: str,
    tolerances: tuple[float, ...],
    order: int,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    """Analytic temperature; the damage falls with it, as the tolerance to the p/(p + 1)."""
    import numpy as np

    start, blood, end = 310.15, 330.15, 600.0  # K, K, s: 37 degC, warmed towards 57 degC
    beta = 5e-3 * 1050.0 * 3617.0 / (RHO * C_P)  # 1/s
    t = np.linspace(0.0, end, 20001)
    kelvin = blood + (start - blood) * np.exp(-beta * t)
    rate = np.exp(math.log(A) - E_A / (8.314462618 * kelvin))
    weights = np.ones_like(t)
    weights[1:-1:2], weights[2:-1:2] = 4.0, 2.0
    exact = float(weights @ rate) * (t[1] - t[0]) / 3
    errors = []
    for tolerance in tolerances:
        name = f"adaptive_{scheme}_{tolerance:g}"
        step = (
            f"      - {{type: transient, span: {{end: {end!r} s, step: {end!r} s}}, "
            f"scheme: {scheme}, adaptive: {{tolerance: {tolerance}, initial_step: 300 s}}}}\n"
        )
        text = _model(
            name, step, perfusion="5e-3 1/s", arterial=f"{blood!r} K", start=f"{start!r} K"
        )
        report = run(write_model(name, text), shared_dir / name)
        assert report.ok and report.result is not None, [str(p) for p in report.problems]
        assert report.result.info["time_steps_rejected"] > 0
        [entry] = [e for e in report.manifest["fields"] if e["name"] == "thermal_damage"]
        errors.append(abs(entry["max"] - exact) / exact)
    ratio = math.log(tolerances[0] / tolerances[1])
    rates = [math.log(a / b) / ratio for a, b in pairwise(errors)]
    print(f"adaptive {scheme}: Omega {exact:.6g}; relative errors {errors}; exponents {rates}")
    assert rates[-1] == pytest.approx(order / (order + 1), abs=0.1)


def test_damage_without_tissue_parameters_is_refused(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    name = "no_parameters"
    report = run(write_model(name, _model(name, _step(60.0, 30.0), damage="")), shared_dir / name)
    assert not report.ok
    assert any("damage_frequency_factor" in str(p) for p in report.problems), [
        str(p) for p in report.problems
    ]
