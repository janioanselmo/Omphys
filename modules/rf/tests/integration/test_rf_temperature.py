r"""A wave whose material follows the temperature that the wave itself makes (ADR 0072).

The references do not use the elements: a plane wave and the heat of a slab, each integrated on
its own in one dimension, and a uniform field whose temperature follows a scalar equation.
Peak values, time factor :math:`e^{+j \omega t}`.
"""

from __future__ import annotations

import csv
import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from omphys.interfaces.api import run
from omphys_rf.domain.constants import LIGHT_SPEED, MU_0

pytestmark = pytest.mark.integration

Write = Callable[[str, str], Path]
OMEGA = 2 * math.pi * 1e10
EPS_0 = 1 / (MU_0 * LIGHT_SPEED**2)
START = 300.0


def _run(write_model: Write, name: str, text: str) -> tuple[Path, dict[str, Any]]:
    path = write_model(name, text)
    report = run(path, path.parent / name)
    assert report.ok, [str(p) for p in report.problems]
    return path.parent / name, report.manifest


def _probes(folder: Path, name: str) -> dict[tuple[str, float], float]:
    """Values of a field by probe and time (0 in a stationary step)."""
    from mpi4py import MPI

    found = None
    if MPI.COMM_WORLD.rank == 0:
        with (folder / "main_heat_probes.csv").open(encoding="utf-8", newline="") as stream:
            found = {
                (row["probe"], float(row.get("time [s]") or 0)): float(row[name])
                for row in csv.DictReader(stream)
            }
    values = MPI.COMM_WORLD.bcast(found)
    assert values
    return values


def _coupling(manifest: dict[str, Any]) -> dict[str, Any]:
    (entry,) = [e for e in manifest["engine"]["coupling"] if "iterations" in e]
    return dict(entry)


def _total(manifest: dict[str, Any], name: str) -> float:
    found = manifest.get("region_quantities", []) + [
        q for e in manifest["engine"].get("coupling", []) for q in e.get("quantities", [])
    ]
    (value,) = [q["value"] for q in found if q["name"] == name and q["region"] is None]
    return float(value)


# A plane wave between plates: a sheet of current, air, and a slab against a metal. The heat is
# solved in the slab only, held at 300 K at the metal and cooled by the air at the other face.
SOURCE, GAP, SLAB, SIDE = 2e-3, 3e-3, 8e-3, 3e-3
CURRENT, K, H = 2.5e3, 0.8, 200.0
RISES, LOSSES = (0.0, 40.0, 100.0, 400.0), (0.4, 0.8, 1.2, 1.8)
SIGMA, SLOPE_SIGMA, SLOPE_EPS = 0.05, 1e-3, 0.02
PLATES = f"""\
schema_version: 1
name: slab
geometry:
  space: 3d
  regions: [source, air, slab]
  boundaries: [front, back, plates, sides, around]
  interfaces: {{face: {{between: [air, slab]}}}}
  source:
    shapes:
      s:
        primitive: box
        size: [{SOURCE} m, {SIDE} m, {SIDE} m]
        origin: [-{SOURCE} m, 0 m, 0 m]
      a: {{primitive: box, size: [{GAP} m, {SIDE} m, {SIDE} m]}}
      l: {{primitive: box, size: [{SLAB} m, {SIDE} m, {SIDE} m], origin: [{GAP} m, 0 m, 0 m]}}
    regions: {{source: s, air: a, slab: l}}
    boundaries:
      front: s.xmin
      back: l.xmax
      plates: [s.zmin, s.zmax, a.zmin, a.zmax, l.zmin, l.zmax]
      sides: [s.ymin, s.ymax, a.ymin, a.ymax, l.ymin, l.ymax]
      around: []
mesh: {{max_size: SIZE}}
materials:
  air: {{regions: [source, air], properties: {{relative_permittivity: 1}}}}
  slab:
    regions: slab
    properties:
      thermal_conductivity: {K} W/(m*K)
WAVE
physics:
  waves:
    type: electromagnetic_waves
    parameters: {{frequency: 10 GHz}}
    boundary_conditions:
      - {{type: perfect_electric_conductor, boundaries: [plates, back]}}
      - {{type: perfect_magnetic_conductor, boundaries: [front, sides]}}
    sources:
      - {{type: current_density, regions: source, current_density_real_z: {CURRENT} A/m^2}}
  heat:
    type: heat_transfer
    regions: slab
    discretization: {{degree: 2}}
    initial: {{temperature: {START} K}}
    boundary_conditions:
      - {{type: temperature, boundaries: back, temperature: {START} K}}
      - type: convection
        boundaries: face
        heat_transfer_coefficient: {H} W/(m^2*K)
        external_temperature: {START} K
couplings:
  microwave:
    type: electromagnetic_heating
    physics: {{electric: waves, heat: heat}}
studies:
  main: {{steps: [{{type: stationary, coupling: {{tolerance: 1e-9, max_iterations: 60}}}}]}}
probes:
  p0: {{point: [{GAP + 0.01 * SLAB} m, 1.4 mm, 1.6 mm]}}
  p1: {{point: [{GAP + 0.3 * SLAB} m, 1.4 mm, 1.6 mm]}}
  p2: {{point: [{GAP + 0.6 * SLAB} m, 1.4 mm, 1.6 mm]}}
""".replace(
    "  boundaries: [front, back, plates, sides, around]",
    "  boundaries: [front, back, plates, sides]",
).replace("      around: []\n", "")
WARM = f"""\
      relative_permittivity: {{expression: "5 + {SLOPE_EPS}[1/K] * (temperature - {START}[K])"}}
      dielectric_loss:
        table:
          temperature: [{", ".join(f"{START + r} K" for r in RISES)}]
          value: {list(LOSSES)}
      electrical_conductivity:
        expression: "{SIGMA}[S/m] + {SLOPE_SIGMA}[S/m/K] * (temperature - {START}[K])\""""
PLACES = {"p0": 0.01, "p1": 0.3, "p2": 0.6}


def _permittivity(rise: Any) -> Any:
    """Complex relative permittivity of the slab, with its conductivity."""
    loss = np.interp(rise, RISES, LOSSES)
    sigma = SIGMA + SLOPE_SIGMA * rise
    return 5 + SLOPE_EPS * rise - 1j * (loss + sigma / OMEGA / EPS_0)


def _slab(follow: bool = True, cells: int = 4000) -> tuple[Callable[[float], float], float]:
    """Temperature rise at a depth and power per area (W/m2), in one dimension.

    The wave by fourth-order Runge-Kutta steps from the metal, where the field is zero, with the
    rise linear in each cell; the heat by the trapezoidal rule. They are repeated until the rise
    stands still. ``follow`` false keeps the properties of 300 K.
    """
    k0, step = OMEGA / LIGHT_SPEED, SLAB / cells
    rise = np.zeros(cells + 1)
    for _ in range(200):
        seen = rise if follow else np.zeros(cells + 1)
        nodes = k0**2 * _permittivity(seen)
        middle = k0**2 * _permittivity((seen[1:] + seen[:-1]) / 2)
        field = np.zeros(cells + 1, dtype=complex)  # at the depth i * step from the free face
        value, slope = 0j, 1 + 0j
        for i in range(cells, 0, -1):  # E'' = -k^2 E, from the metal towards the wave
            k1, m1 = slope, -nodes[i] * value
            k2, m2 = slope + step / 2 * m1, -middle[i - 1] * (value + step / 2 * k1)
            k3, m3 = slope + step / 2 * m2, -middle[i - 1] * (value + step / 2 * k2)
            k4, m4 = slope + step * m3, -nodes[i - 1] * (value + step * k3)
            value += step / 6 * (k1 + 2 * k2 + 2 * k3 + k4)
            slope += step / 6 * (m1 + 2 * m2 + 2 * m3 + m4)
            field[i - 1] = value
        # through the air to the sheet, E = driven + c cos(k0 (x - front)), so E' = 0 in front
        c, s = math.cos(k0 * GAP), math.sin(k0 * GAP)
        there, tilt = value * c + slope / k0 * s, -value * k0 * s + slope * c  # tilt: -dE/dx
        driven = 1j * OMEGA * MU_0 * CURRENT / k0**2
        t = k0 * SOURCE
        # size * there = driven + a cos t; size * tilt = a k0 sin t
        size, _ = np.linalg.solve(
            np.array([[there, -math.cos(t)], [tilt, -k0 * math.sin(t)]]), np.array([driven, 0])
        )
        heat = -OMEGA * EPS_0 * _permittivity(seen).imag * abs(size * field) ** 2 / 2
        # -K T'' = Q, K T' = H T at the face and T = 0 at the metal
        flux = np.concatenate([[0], np.cumsum((heat[1:] + heat[:-1]) / 2) * step])
        drop = np.concatenate([[0], np.cumsum((flux[1:] + flux[:-1]) / 2) * step]) / K
        face = drop[-1] / (1 + H * SLAB / K)
        depth = np.linspace(0, SLAB, cells + 1)
        new = face * (1 + H * depth / K) - drop
        moved = float(np.abs(new - rise).max())
        rise = new
        if moved < 1e-10 * float(rise.max()):
            break
    else:
        raise AssertionError("the reference did not settle")
    return lambda share: float(np.interp(share * SLAB, depth, rise)), float(flux[-1])


def test_a_slab_that_absorbs_more_as_it_warms(write_model: Write) -> None:
    """Against the wave and the heat integrated on their own, in one dimension."""
    rise, power = _slab()
    cold, cold_power = _slab(follow=False)
    text = PLATES.replace("WAVE", WARM).replace("SIZE", "1.5 mm")
    folder, manifest = _run(write_model, "warm", text)
    found = {p: v - START for (p, _), v in _probes(folder, "temperature [K]").items()}
    exact = {p: rise(share) for p, share in PLACES.items()}
    taken = _total(manifest, "electromagnetic_power")
    entry = _coupling(manifest)
    print(f"rises {found}, exact {exact}; W/m2 {taken / SIDE**2}, exact {power}, cold "
          f"{cold_power}; {entry['iterations']} sweeps")  # fmt: skip
    # the case is far from that of constant properties
    assert abs(cold(0.3) - rise(0.3)) > 0.1 * rise(0.3)
    assert taken / SIDE**2 == pytest.approx(power, rel=3e-3)
    for place, value in exact.items():
        assert found[place] == pytest.approx(value, rel=3e-3)
    # what is absorbed leaves by the metal and by the air
    out = sum(q["value"] for q in manifest["boundary_quantities"] if q["name"] == "heat_flow")
    assert abs(out) == pytest.approx(taken, rel=1e-7)
    assert _total(manifest, "dissipated_power") == pytest.approx(taken, rel=1e-9)
    notes = manifest["engine"]["notes"]
    (note,) = [n for n in notes if "cells per wavelength" in n]
    assert note.endswith("(with the temperature at the end of the step)")


def test_a_flat_table_is_a_constant(write_model: Write) -> None:
    """The coupled loop and the wave solved once give the same."""
    rows = {
        "table": "      relative_permittivity: 5\n      dielectric_loss: "
        f"{{table: {{temperature: [{START} K, 900 K], value: [0.6, 0.6]}}}}",
        "constant": "      relative_permittivity: 5\n      dielectric_loss: 0.6",
    }
    found, powers = {}, {}
    for name, given in rows.items():
        text = PLATES.replace("WAVE", given).replace("SIZE", "3 mm")
        folder, manifest = _run(write_model, name, text)
        found[name] = _probes(folder, "temperature [K]")
        powers[name] = _total(manifest, "electromagnetic_power")
    assert found["table"] == pytest.approx(found["constant"], rel=1e-10)
    assert powers["table"] == pytest.approx(powers["constant"], rel=1e-9)


# A box with magnetic conductors all around and a uniform current: the field is uniform,
# E = J / (-j w eps0 eps), and so is the temperature of an insulated box.
RHO_CP, REAL, DENSITY = 2e6, 3.0, 8e3
BOX = f"""\
schema_version: 1
name: box
geometry:
  space: 3d
  regions: [load]
  boundaries: [all]
  source:
    shapes:
      a: {{primitive: box, size: [4 mm, 3 mm, 3 mm]}}
    regions: {{load: a}}
    boundaries: {{all: [a.xmin, a.xmax, a.ymin, a.ymax, a.zmin, a.zmax]}}
mesh: {{max_size: 2 mm}}
materials:
  load:
    regions: load
    properties:
      relative_permittivity: {REAL}
      dielectric_loss: {{expression: "LOSS"}}
      thermal_conductivity: 1 W/(m*K)
      density: 1000 kg/m^3
      heat_capacity: {RHO_CP / 1000} J/(kg*K)
physics:
  waves:
    type: electromagnetic_waves
    discretization: {{degree: 1}}
    parameters: {{frequency: 10 GHz}}
    boundary_conditions: [{{type: perfect_magnetic_conductor, boundaries: all}}]
    sources: [{{type: current_density, current_density_real_z: {DENSITY} A/m^2}}]
  heat:
    type: heat_transfer
    initial: {{temperature: {START} K}}
CONDITIONS
couplings:
  microwave:
    type: electromagnetic_heating
    physics: {{electric: waves, heat: heat}}
    duty_factor: {{expression: "min(t / 20[s], 1)"}}
studies:
  main:
    steps: [STEP]
probes: {{middle: {{point: [2 mm, 1.4 mm, 1.6 mm]}}}}
"""


def _heat(rise: float) -> float:
    """Heat (W/m3) of the box at a temperature rise."""
    loss = 0.5 + 0.01 * rise
    return DENSITY**2 / (OMEGA * EPS_0) * loss / (REAL**2 + loss**2) / 2


@pytest.mark.parametrize("scheme", ["backward_euler", "bdf2"])
def test_the_temperature_of_a_uniform_field_in_time(scheme: str, write_model: Write) -> None:
    """Every step against the scalar equation of the same scheme, to the tolerance of the loop."""
    dt, steps = 10.0, 8
    text = (
        BOX.replace("LOSS", f"0.5 + 0.01[1/K] * (temperature - {START}[K])")
        .replace("CONDITIONS\n", "")
        .replace(
            "STEP",
            f"{{type: transient, scheme: {scheme}, span: {{end: {dt * steps} s, step: {dt} s}}, "
            "coupling: {tolerance: 1e-10, max_iterations: 60}}",
        )
    )
    folder, manifest = _run(write_model, scheme, text)
    exact = [0.0]
    for n in range(1, steps + 1):
        new, last, before = (
            (1.0, 1.0, 0.0) if scheme == "backward_euler" or n == 1 else (1.5, 2, 0.5)
        )
        old = last * exact[-1] - (before * exact[-2] if before else 0.0)
        duty, rise = min(n * dt / 20, 1), exact[-1]
        for _ in range(200):
            rise = (old + dt * duty * _heat(rise) / RHO_CP) / new
        exact.append(rise)
    found = _probes(folder, "temperature [K]")
    print(f"{scheme}: exact {exact}, found {found}")
    assert exact[-1] > 50 and _heat(exact[-1]) > 1.3 * _heat(0)
    assert len(found) == steps + 1
    for n, rise in enumerate(exact):
        assert found["middle", n * dt] - START == pytest.approx(rise, rel=1e-7, abs=1e-7)
    assert _total(manifest, "dissipated_power") == pytest.approx(
        _heat(exact[-1]) * 36e-9, rel=1e-7
    )


def test_a_runaway_is_an_error(write_model: Write) -> None:
    """Losses that grow faster than the cooling: no stable state near, and no result given."""
    text = (
        BOX.replace("LOSS", f"0.5 * exp((temperature - {START}[K]) / 5[K])")
        .replace(
            "CONDITIONS",
            "    boundary_conditions:\n      - {type: convection, boundaries: all, "
            f"heat_transfer_coefficient: 10 W/(m^2*K), external_temperature: {START} K}}",
        )
        .replace('{expression: "min(t / 20[s], 1)"}', "1")
        .replace("STEP", "{type: stationary}")
    )
    path = write_model("runaway", text)
    report = run(path, path.parent / "runaway")
    said = " ".join(str(p) for p in report.problems)
    print(said)
    assert not report.ok
    assert "converge" in said and "heat" in said


def test_a_port_beside_a_material_that_changes(write_model: Write) -> None:
    """Refused by the run, which knows what the port touches."""
    text = (
        BOX.replace("LOSS", f"0.5 + 0.01[1/K] * (temperature - {START}[K])")
        .replace("[all]", "[inlet, metal]")
        .replace("{all: [a.xmin, a.xmax,", "{inlet: a.xmin, metal: [a.xmax,")
        .replace("size: [4 mm, 3 mm, 3 mm]", "size: [4 mm, 30 mm, 3 mm]")
        .replace(
            "[{type: perfect_magnetic_conductor, boundaries: all}]",
            "[{type: perfect_electric_conductor, boundaries: metal}, "
            "{type: port, boundaries: inlet, number: 1, incident_power: 1 W}]",
        )
        .replace(
            f"    sources: [{{type: current_density, current_density_real_z: {DENSITY} A/m^2}}]\n",
            "",
        )
        .replace(
            "CONDITIONS",
            "    boundary_conditions:\n"
            "      - {type: temperature, boundaries: metal, temperature: 300 K}",
        )
        .replace('{expression: "min(t / 20[s], 1)"}', "1")
        .replace("STEP", "{type: stationary}")
    )
    path = write_model("port", text)
    report = run(path, path.parent / "port")
    said = " ".join(str(p) for p in report.problems)
    assert not report.ok
    assert "port inlet: the material of region load, behind it, reads temperature" in said, said
