r"""The losses of a wave as a source of heat, against closed solutions (ADR 0072).

Time factor :math:`e^{+j \omega t}`, peak values:
:math:`Q = (\omega \varepsilon_0 \varepsilon'' + \sigma) |E|^2 / 2`. The coupling
``electromagnetic_heating`` is of ``omphys-multiphysics``.
"""

from __future__ import annotations

import cmath
import csv
import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from omphys.interfaces.api import run
from omphys_rf.domain.constants import LIGHT_SPEED, MU_0, surface_resistance

pytestmark = pytest.mark.integration

Write = Callable[[str, str], Path]
OMEGA = 2 * math.pi * 1e10
EPS_0 = 1 / (MU_0 * LIGHT_SPEED**2)


def _run(write_model: Write, name: str, text: str) -> tuple[Path, dict[str, Any]]:
    path = write_model(name, text)
    report = run(path, path.parent / name)
    assert report.ok, [str(p) for p in report.problems]
    return path.parent / name, report.manifest


def _quantities(manifest: dict[str, Any]) -> list[dict[str, Any]]:
    """Quantities of the regions of the physics, and of the couplings."""
    coupled = [q for entry in manifest["engine"].get("coupling", []) for q in entry["quantities"]]
    return manifest.get("region_quantities", []) + coupled


def _powers(manifest: dict[str, Any], name: str) -> dict[str | None, float]:
    """Last value of a quantity of the manifest, by region (``None``: the total)."""
    return {q["region"]: q["value"] for q in _quantities(manifest) if q["name"] == name}


def _rises(folder: Path) -> dict[str, float]:
    """Temperature above 300 K at each probe, at the last instant."""
    from mpi4py import MPI

    found = None
    if MPI.COMM_WORLD.rank == 0:
        path = folder / "main_heat_probes.csv"
        with path.open(encoding="utf-8", newline="") as stream:
            found = {
                row["probe"]: float(row["temperature [K]"]) - 300 for row in csv.DictReader(stream)
            }
    rises: dict[str, float] = MPI.COMM_WORLD.bcast(found, root=0)
    return rises


# A box with a magnetic conductor all around and a current density proportional to the complex
# permittivity of each half: the field is the same everywhere, E = J / (-j w eps0 eps).
LOSS, SIZE, K, RHO_CP = 0.5, 0.01, 2.0, 2e6
PEAK = 5e3  # V/m
Q = OMEGA * EPS_0 * LOSS * PEAK**2 / 2
BOX = f"""\
schema_version: 1
name: box
geometry:
  space: 3d
  regions: [lossy, cold]
  boundaries: [left, right, sides]
  interfaces: {{joint: {{between: [lossy, cold]}}}}
  source:
    shapes:
      a: {{primitive: box, size: [1 cm, 5 mm, 5 mm]}}
      b: {{primitive: box, size: [1 cm, 5 mm, 5 mm], origin: [1 cm, 0 cm, 0 cm]}}
    regions: {{lossy: a, cold: b}}
    boundaries:
      left: a.xmin
      right: b.xmax
      sides: [a.ymin, a.ymax, a.zmin, a.zmax, b.ymin, b.ymax, b.zmin, b.zmax]
mesh: {{max_size: 2.5 mm}}
materials:
  lossy:
    regions: lossy
    properties:
      relative_permittivity: 3
      dielectric_loss: {LOSS}
      thermal_conductivity: {K} W/(m*K)
      density: 1000 kg/m^3
      heat_capacity: {RHO_CP / 1000} J/(kg*K)
  cold:
    regions: cold
    properties:
      relative_permittivity: 3
      thermal_conductivity: {K} W/(m*K)
      density: 1000 kg/m^3
      heat_capacity: {RHO_CP / 1000} J/(kg*K)
physics:
  waves:
    type: electromagnetic_waves
    discretization: {{degree: 1}}
    parameters: {{frequency: 10 GHz}}
    boundary_conditions:
      - {{type: perfect_magnetic_conductor, boundaries: [left, right, sides]}}
    sources:
      - type: current_density
        regions: [lossy, cold]
        current_density_imag_z: {-3 * OMEGA * EPS_0 * PEAK} A/m^2
      - type: current_density
        regions: lossy
        current_density_real_z: {-LOSS * OMEGA * EPS_0 * PEAK} A/m^2
  heat:
    type: heat_transfer
    discretization: {{degree: 2}}
HEAT
couplings:
  microwave:
    type: electromagnetic_heating
    physics: {{electric: waves, heat: heat}}
DUTY
studies:
  main:
    steps:
STEPS
probes:
  left: {{point: [2.5 mm, 2.5 mm, 2.5 mm]}}
  middle: {{point: [7.5 mm, 2.5 mm, 2.5 mm]}}
  right: {{point: [15 mm, 2.5 mm, 2.5 mm]}}
"""


def _box(heat: str, duty: str, steps: str) -> str:
    return BOX.replace("HEAT", heat).replace("DUTY", duty).replace("STEPS", steps)


def test_a_uniform_field_with_a_contact(write_model: Write) -> None:
    """A stationary temperature that jumps, and half of the box without losses."""
    resistance = 5e-3  # m2 K / W
    folder, manifest = _run(
        write_model,
        "contact",
        _box(
            "    boundary_conditions:\n"
            "      - {type: temperature, boundaries: [left, right], temperature: 300 K}\n"
            f"      - {{type: thermal_contact, boundaries: joint, "
            f"contact_resistance: {resistance} m^2*K/W}}",
            "    duty_factor: 0.25",
            "      - {type: stationary}",
        ),
    )
    heat = 0.25 * Q
    through = heat * SIZE**2 / (2 * K) / (resistance + 2 * SIZE / K)
    slope = (heat * SIZE - through) / K
    rises = _rises(folder)
    for name, x in (("left", 2.5e-3), ("middle", 7.5e-3)):
        assert rises[name] == pytest.approx(slope * x - heat * x * x / (2 * K), rel=1e-7)
    assert rises["right"] == pytest.approx(through * SIZE / 2 / K, rel=1e-7)
    volume = SIZE * 25e-6
    assert _powers(manifest, "dissipated_power") == pytest.approx(
        {"lossy": Q * volume, "cold": 0, None: Q * volume}, rel=1e-8, abs=1e-12
    )
    assert _powers(manifest, "electromagnetic_power") == pytest.approx(
        {"lossy": heat * volume, "cold": 0, None: heat * volume}, rel=1e-8, abs=1e-12
    )
    (density,) = [f for f in manifest["fields"] if f["name"] == "dissipated_power_density"]
    assert density["unit"] == "W/m^3"
    assert density["max"] == pytest.approx(Q, rel=1e-8)
    notes = [n for n in manifest["engine"]["notes"] if "does not heat there" in n]
    assert len(notes) == 1 and "microwave: no losses in cold (" in notes[0]
    about = {q["name"]: q.get("description", "") for q in _quantities(manifest)}
    assert "with the duty_factor of the coupling" in about["electromagnetic_power"]


def test_a_moving_medium_takes_the_heat_as_it_takes_a_source(write_model: Write) -> None:
    """The stabilisation of the transport tests the heat of the wave as a given one.

    Left out of it, the rise at the probes was 2 to 13 % away.
    """
    moving = (
        "    boundary_conditions: [{type: temperature, boundaries: left, temperature: 300 K}]\n"
        "    sources:\n      - {type: advection, velocity_x: 1 cm/s}"
    )
    text = _box(moving, "", "      - {type: stationary}")
    folder, _ = _run(write_model, "wave", text)
    rises = _rises(folder)
    coupling = text[text.index("couplings:") : text.index("studies:")]
    given = f"{moving}\n      - {{type: heat_source, regions: lossy, power_density: {Q!r} W/m^3}}"
    folder, _ = _run(write_model, "given", text.replace(coupling, "").replace(moving, given))
    print(rises, _rises(folder))
    assert rises == pytest.approx(_rises(folder), rel=1e-8)


def test_a_conductivity_heats_as_a_dielectric_loss(write_model: Write) -> None:
    """The same box with sigma = w eps0 eps'', the temperature of living tissue, at rest."""
    folder, manifest = _run(
        write_model,
        "tissue",
        _box(
            "    regions: lossy\n"
            "    parameters:\n"
            "      blood_density: 1000 kg/m^3\n"
            "      blood_heat_capacity: 4000 J/(kg*K)\n"
            "      arterial_temperature: 300 K",
            "",
            "      - {type: stationary}",
        )
        .replace("type: heat_transfer", "type: bioheat")
        .replace(
            f"dielectric_loss: {LOSS}", f"electrical_conductivity: {OMEGA * EPS_0 * LOSS} S/m"
        )
        .replace(
            "  cold:\n    regions", "      blood_perfusion_rate: 0.05 1/s\n  cold:\n    regions"
        )
        .replace("  right: {point: [15 mm, 2.5 mm, 2.5 mm]}\n", ""),
    )
    rises = _rises(folder)
    for name in ("left", "middle"):  # insulated: the blood takes all the heat
        assert rises[name] == pytest.approx(Q / (1000 * 4000 * 0.05), rel=1e-7)
    assert _powers(manifest, "dissipated_power")["lossy"] == pytest.approx(
        Q * SIZE * 25e-6, rel=1e-8
    )


@pytest.mark.parametrize("strategy", ["segregated", "monolithic"])
def test_a_generator_that_changes_in_time(strategy: str, write_model: Write) -> None:
    """Insulated and uniform: two steps of backward Euler, of D(t) = t / 10 s at their ends."""
    _, manifest = _run(
        write_model,
        f"transient_{strategy}",
        _box(
            "    regions: lossy\n    initial: {temperature: 300 K}",
            '    duty_factor: {expression: "t / 10[s]"}',
            "      - {type: stationary, physics: waves}\n"
            "      - {type: transient, physics: heat, coupling_strategy: STRATEGY,\n"
            "         span: {end: 10 s, step: 5 s}}".replace("STRATEGY", strategy),
        ).replace("  right: {point: [15 mm, 2.5 mm, 2.5 mm]}\n", ""),
    )
    # the heat is that of the wave of the earlier step, not zero
    last = [f for f in manifest["fields"] if f["name"] == "temperature"][-1]
    assert last["min"] - 300 == pytest.approx(Q * 7.5 / RHO_CP, rel=1e-7)
    assert last["max"] - 300 == pytest.approx(Q * 7.5 / RHO_CP, rel=1e-7)
    assert _powers(manifest, "electromagnetic_power")["lossy"] == pytest.approx(
        Q * SIZE * 25e-6, rel=1e-8
    )


# A guide with a load against a short circuit, and an insulating wall behind the short. The air
# only conducts, at the temperature of the walls of the test.
A, B = 22.86e-3, 10.16e-3
AIR, LOAD, WALL = 0.012, 0.01, 0.005
EPS, K_AIR, K_LOAD, K_WALL = 4 - 1j, 0.03, 0.5, 0.1
GUIDE = f"""\
schema_version: 1
name: load
geometry:
  space: 3d
  regions: [air, load, wall]
  boundaries: [inlet, back, metal]
  interfaces: {{short: {{between: [load, wall]}}}}
  source:
    shapes:
      a: {{primitive: box, size: [{AIR} m, {A} m, {B} m]}}
      l: {{primitive: box, size: [{LOAD} m, {A} m, {B} m], origin: [{AIR} m, 0 m, 0 m]}}
      w: {{primitive: box, size: [{WALL} m, {A} m, {B} m], origin: [{AIR + LOAD} m, 0 m, 0 m]}}
    regions: {{air: a, load: l, wall: w}}
    boundaries:
      inlet: a.xmin
      back: w.xmax
      metal: [a.ymin, a.ymax, a.zmin, a.zmax, l.ymin, l.ymax, l.zmin, l.zmax]
mesh: {{max_size: SIZE}}
materials:
  air:
    regions: air
    properties: {{relative_permittivity: 1, thermal_conductivity: {K_AIR} W/(m*K)}}
  load:
    regions: load
    properties:
      relative_permittivity: {EPS.real}
      dielectric_loss: {-EPS.imag}
      thermal_conductivity: {K_LOAD} W/(m*K)
  wall: {{regions: wall, properties: {{thermal_conductivity: {K_WALL} W/(m*K)}}}}
physics:
  waves:
    type: electromagnetic_waves
    regions: [air, load]
    parameters: {{frequency: 10 GHz}}
    boundary_conditions:
      - {{type: perfect_electric_conductor, boundaries: [metal, short]}}
      - {{type: port, boundaries: inlet, number: 1, incident_power: 1 W}}
  heat:
    type: heat_transfer
    discretization: {{degree: 2}}
    boundary_conditions:
      - {{type: temperature, boundaries: [inlet, back], temperature: 300 K}}
couplings:
  microwave:
    type: electromagnetic_heating
    physics: {{electric: waves, heat: heat}}
studies:
  main: {{steps: [{{type: stationary}}]}}
probes:
"""
POINTS = {
    f"p{i}{j}": (AIR + LOAD - s, y)
    for i, s in enumerate((0.013, 0.008, 0.005, 0.002, -0.0025))
    for j, y in enumerate((A / 2, A / 5))
}


def _load() -> tuple[float, Callable[[float, float], float]]:
    r"""Power absorbed (W) and temperature rise at ``(x, y)``, for 1 W coming in.

    In the load, at a depth s from the short, :math:`E_z = S \sin(\beta s) \sin(\pi y / a)`, so
    with :math:`\beta = p - jq`, :math:`Q = G (\cosh 2qs - \cos 2ps)(1 - \cos Ky)`,
    :math:`K = 2 \pi / a`. The temperature is :math:`f_0(s) - f_1(s) \cos Ky`.
    """
    k0 = OMEGA / LIGHT_SPEED
    outside = math.sqrt(k0**2 - (math.pi / A) ** 2)
    inside = cmath.sqrt(k0**2 * EPS - (math.pi / A) ** 2)
    incident = math.sqrt(4 * OMEGA * MU_0 / (outside * A * B))
    waves = cmath.sin(inside * LOAD) - 1j * inside / outside * cmath.cos(inside * LOAD)
    size = 2 * incident / abs(waves)
    p, q = inside.real, abs(inside.imag)
    g = OMEGA * EPS_0 * -EPS.imag * size**2 / 8
    power = g * A * B * (math.sinh(2 * q * LOAD) / (2 * q) - math.sin(2 * p * LOAD) / (2 * p))

    def mode(k: float) -> Callable[[float], float]:
        def particular(s: float) -> tuple[float, float]:
            grow, turn = 4 * q * q - k * k, 4 * p * p + k * k
            value = math.cosh(2 * q * s) / grow + math.cos(2 * p * s) / turn
            slope = 2 * q * math.sinh(2 * q * s) / grow - 2 * p * math.sin(2 * p * s) / turn
            return -g / K_LOAD * value, -g / K_LOAD * slope

        def free(s: float) -> list[tuple[float, float]]:
            """The solutions without a source, cosh(ks) and sinh(ks)/k, with their slopes."""
            if not k:
                return [(1, 0), (s, 1)]
            grow, turn = math.cosh(k * s), math.sinh(k * s)
            return [(grow, k * turn), (turn / k, grow)]

        def leak(conductivity: float, depth: float) -> float:
            """Slope over value at a face, where the rise goes to zero over a depth beyond."""
            return conductivity / K_LOAD * (k / math.tanh(k * depth) if k else 1 / depth)

        matrix, right = [], []
        for s, sign, rate in ((0.0, 1, leak(K_WALL, WALL)), (LOAD, -1, leak(K_AIR, AIR))):
            matrix.append([sign * slope - rate * value for value, slope in free(s)])
            value, slope = particular(s)
            right.append(rate * value - sign * slope)
        c = np.linalg.solve(np.array(matrix), np.array(right))

        def inside_load(s: float) -> float:
            return float(
                particular(s)[0] + sum(a * f for a, (f, _) in zip(c, free(s), strict=True))
            )

        def value(s: float) -> float:
            if 0 <= s <= LOAD:
                return inside_load(s)
            face, depth, left = (0.0, WALL, WALL + s) if s < 0 else (LOAD, AIR, AIR + LOAD - s)
            share = math.sinh(k * left) / math.sinh(k * depth) if k else left / depth
            return inside_load(face) * share

        return value

    wide = 2 * math.pi / A
    f0, f1 = mode(0), mode(wide)

    def rise(x: float, y: float) -> float:
        s = AIR + LOAD - x
        return f0(s) - f1(s) * math.cos(wide * y)

    return power, rise


def test_a_load_and_a_wall_out_of_the_wave(write_model: Write) -> None:
    """The wave in the air and the load, the heat in every region."""
    absorbed, rise = _load()
    text = GUIDE + "".join(
        f"  {name}: {{point: [{x} m, {y} m, {0.4 * B} m]}}\n" for name, (x, y) in POINTS.items()
    )
    folder, manifest = _run(write_model, "load", text.replace("SIZE", "2.5 mm"))
    power = _powers(manifest, "dissipated_power")
    values = {q["name"]: q["value"] for q in manifest["region_quantities"]}
    # all that does not come back is heat: of the discrete solution, so to round-off
    back = values["s_11_modulus"] ** 2 + values["port_1_other_modes"]
    assert power["load"] == pytest.approx(1 - back, rel=1e-6)
    assert power[None] == pytest.approx(power["load"]) and power["air"] == pytest.approx(0)
    assert _powers(manifest, "electromagnetic_power") == pytest.approx(
        {"air": 0, "load": power["load"], None: power["load"]}, rel=1e-8, abs=1e-12
    )
    found = _rises(folder)
    exact = {name: rise(*point) for name, point in POINTS.items()}
    worst = max(abs(found[n] - exact[n]) for n in POINTS) / max(exact.values())
    print(f"exact power {absorbed:.6f} W, found {power['load']:.6f}; rises {exact}, worst {worst}")
    assert power["load"] == pytest.approx(absorbed, rel=5e-3)
    assert worst < 5e-3
    # what is absorbed leaves by the two ends at 300 K
    out = sum(
        q["value"]
        for q in manifest["boundary_quantities"]
        if q["name"] == "heat_flow" and q["boundary"] in ("inlet", "back")
    )
    assert abs(out) == pytest.approx(power["load"], rel=1e-6)


WALLS = "surface_impedance, boundaries: metal, electrical_conductivity: 1e5 S/m"


def _of_walls(manifest: dict[str, Any]) -> tuple[float, dict[str | None, float]]:
    """Power the walls take, and the heat that each gives to the temperature."""
    taken = sum(
        q["value"] for q in manifest["boundary_quantities"] if q["name"] == "wall_dissipated_power"
    )
    (entry,) = manifest["engine"]["coupling"]
    given = {
        q["boundary"]: q["value"]
        for q in entry["quantities"]
        if q["name"] == "electromagnetic_wall_power"
    }
    return taken, given


@pytest.mark.parametrize("regions", ["", "\n    regions: load"])
def test_the_walls_of_a_guide_heat_it(regions: str, write_model: Write) -> None:
    """An outer boundary, with losses inside too: what enters the temperature leaves it."""
    text = GUIDE.replace("SIZE", "6 mm").replace("probes:\n", "")
    text = text.replace(
        "      - {type: perfect_electric_conductor, boundaries: [metal, short]}",
        "      - {type: perfect_electric_conductor, boundaries: short}\n"
        f"      - {{type: {WALLS}}}",
    ).replace("heat: heat}", "heat: heat}\n    duty_factor: 0.5" + regions)
    name = "part" if regions else "whole"
    _, manifest = _run(write_model, f"walls_{name}", text)
    power, given = _of_walls(manifest)
    values = {q["name"]: q["value"] for q in manifest["region_quantities"]}
    back = values["s_11_modulus"] ** 2 + values["port_1_other_modes"]
    inside = _powers(manifest, "dissipated_power")[None]
    assert power > 1e-3 and inside > 0.1
    assert inside + power + back == pytest.approx(1, abs=1e-5)
    heat = _powers(manifest, "electromagnetic_power")[None]
    assert heat == pytest.approx(inside / 2, rel=1e-9)
    assert set(given) == {"metal", None} and given["metal"] == given[None]
    notes = [n for n in manifest["engine"]["notes"] if "not given to the temperature" in n]
    if regions:  # the walls of the air are left out, and the run says how much that is
        assert 0 < given["metal"] < 0.99 * power / 2
        missing = power - 2 * given["metal"]
        (note,) = notes
        assert f"of the {power:.4g} W that the wall metal takes from the wave" in note
        assert f"{missing:.4g} W are not given" in note
    else:
        assert not notes
        assert given["metal"] == pytest.approx(power / 2, rel=1e-9)
    out = sum(
        q["value"]
        for q in manifest["boundary_quantities"]
        if q["name"] == "heat_flow" and q["boundary"] in ("inlet", "back")
    )
    assert abs(out) == pytest.approx(heat + given["metal"], rel=1e-6)


# A plane wave in air between plates, against a block of metal in which only the heat is solved.
SOURCE, GAP, METAL, SIDE = 2e-3, 8e-3, 5e-3, 3e-3
CURRENT, SIGMA, K_METAL, K_GAS = 1e5, 1e4, 0.5, 0.03
PLATES = f"""\
schema_version: 1
name: plates
geometry:
  space: 3d
  regions: [source, air, metal]
  boundaries: [front, back, plates, sides]
  interfaces: {{wall: {{between: BETWEEN}}}}
  source:
    shapes:
      s:
        primitive: box
        size: [{SOURCE} m, {SIDE} m, {SIDE} m]
        origin: [-{SOURCE} m, 0 m, 0 m]
      a: {{primitive: box, size: [{GAP} m, {SIDE} m, {SIDE} m]}}
      m: {{primitive: box, size: [{METAL} m, {SIDE} m, {SIDE} m], origin: [{GAP} m, 0 m, 0 m]}}
    regions: {{source: s, air: a, metal: m}}
    boundaries:
      front: s.xmin
      back: m.xmax
      plates: [s.zmin, s.zmax, a.zmin, a.zmax]
      sides: [s.ymin, s.ymax, a.ymin, a.ymax]
mesh: {{max_size: 1.5 mm}}
materials:
  air:
    regions: [source, air]
    properties: {{relative_permittivity: 1, thermal_conductivity: {K_GAS} W/(m*K)}}
  metal: {{regions: metal, properties: {{thermal_conductivity: {K_METAL} W/(m*K)}}}}
physics:
  waves:
    type: electromagnetic_waves
    regions: [source, air]
    parameters: {{frequency: 10 GHz}}
    boundary_conditions:
      - {{type: perfect_electric_conductor, boundaries: plates}}
      - {{type: perfect_magnetic_conductor, boundaries: [front, sides]}}
      - {{type: surface_impedance, boundaries: wall, electrical_conductivity: {SIGMA} S/m}}
    sources:
      - type: current_density
        regions: source
        current_density_real_z: {CURRENT} A/m^2
  heat:
    type: heat_transfer
    boundary_conditions:
HEAT
couplings:
  microwave:
    type: electromagnetic_heating
    physics: {{electric: waves, heat: heat}}
    duty_factor: 0.25
studies:
  main: {{steps: [{{type: stationary}}]}}
probes:
  air: {{point: [2 mm, 1.5 mm, 1.5 mm]}}
  metal: {{point: [{GAP + METAL / 2} m, 1.5 mm, 1.5 mm]}}
"""


def _flux_into_the_wall() -> float:
    """Mean power per area (W/m2) that the block takes: the wave in one dimension."""
    k, wall = OMEGA / LIGHT_SPEED, (1 + 1j) * surface_resistance(OMEGA, SIGMA)
    driven = 1j * OMEGA * MU_0 * CURRENT / k**2
    # driven + a cos(k (x + t)) in the source, b cos(kx) + c sin(kx) in the air
    t, d, g = k * SOURCE, k * GAP, 1j * OMEGA * MU_0 / wall
    matrix = [
        [cmath.cos(t), -1, 0],
        [-k * cmath.sin(t), 0, -k],
        [
            0,
            -k * cmath.sin(d) + g * cmath.cos(d),
            k * cmath.cos(d) + g * cmath.sin(d),
        ],
    ]
    _, b, c = np.linalg.solve(np.array(matrix), np.array([-driven, 0, 0]))
    return float((1 / wall).real * abs(b * cmath.cos(d) + c * cmath.sin(d)) ** 2 / 2)


@pytest.mark.parametrize("between", ["[air, metal]", "[metal, air]"])
@pytest.mark.parametrize("contact", [False, True])
def test_a_metal_heated_by_its_surface(contact: bool, between: str, write_model: Write) -> None:
    """All the heat of the surface goes through the block, and the air stays at its face."""
    heat = "      - {type: temperature, boundaries: back, temperature: 300 K}"
    if contact:  # the heat is of the metal: none of it crosses the joint
        heat += (
            "\n      - {type: thermal_contact, boundaries: wall, contact_resistance: 1 m^2*K/W}"
        )
    folder, manifest = _run(
        write_model,
        f"metal_{contact}_{between[1:4]}",
        PLATES.replace("BETWEEN", between).replace("HEAT", heat),
    )
    exact = _flux_into_the_wall()
    power, given = _of_walls(manifest)
    print(f"flux {power / SIDE**2} W/m2, exact {exact}")
    assert power == pytest.approx(exact * SIDE**2, rel=1e-3)
    assert given == pytest.approx({"wall": power / 4, None: power / 4}, rel=1e-9)
    face = power / 4 / SIDE**2 * METAL / K_METAL
    rises = _rises(folder)
    assert face > 0.01
    assert rises["metal"] == pytest.approx(face / 2, rel=1e-4)
    assert rises["air"] == pytest.approx(face, rel=1e-4)
    # only the wall has losses, and the run says that the wave heats nothing inside
    assert "electromagnetic_power" not in {q["name"] for q in _quantities(manifest)}
    assert [n for n in manifest["engine"]["notes"] if "no losses in source, air" in n]
