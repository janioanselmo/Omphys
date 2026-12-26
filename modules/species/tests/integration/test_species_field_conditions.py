"""Boundary conditions that read fields, and no diffusion (CLAUDE.md, rule 6).

Everything goes through ``omphys run`` and holds under ``mpirun -n 2``.

**Molar flux that reads the concentration** (recombination, ``-K_r c^2``, Newton's method):

- slab fed at a fixed concentration: D (c0 - c_L) / L = K_r c_L^2;
- slab with a uniform production and recombination on both faces, no fixed value anywhere:
  each face lets R L / 2 out;
- MMS in 2D, c = 2 + x^2 cos(pi y): rates P1 -> 2, P2 -> 3.

**Fixed concentration that reads a temperature** (Sieverts' law, c = K_s(T) sqrt(p)):

- wall whose hot face is at a temperature the heat equation gives (convection), solved in the
  same step, and in an earlier one; the species in one of two layers only, the temperature in
  both; a temperature broken by a thermal contact, of which the species takes its own side;
- MMS in 2D, c = a T^3 on every side, T linear: rates P1 -> 2, P2 -> 3;
- c = a T(t) with a uniform T that rises, both in time, exact with either scheme;
- a heat source that reads the concentration, so that the two physics iterate.

**A diffusivity of zero in a transient step**: each point decays on its own; a front carried
by a flow, with SUPG.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from itertools import pairwise
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

Rows = Callable[[Path], list[dict[str, str]]]
Write = Callable[[str, str], Path]
C = "concentration [mol/m**3]"
T = "temperature [K]"


def _run(path: Path, out: Path) -> dict[tuple[str, str], float]:
    """Run a model; return the boundary quantities by (physics, boundary)."""
    report = run(path, out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    return {(q.physics, q.boundary): q.value for q in report.result.boundary_quantities}


SLAB = """\
schema_version: 1
name: slab
geometry:
  space: 1d
  regions: [slab]
  boundaries: [left, right]
  source: {primitive: interval, size: [0.5 m], sides: {left: xmin, right: xmax}}
mesh: {max_size: 0.05 m}
materials:
  m: {regions: slab, properties: {diffusivity: 0.2 m^2/s}}
physics:
  species:
    type: species_transport
    discretization: {degree: DEGREE}
    boundary_conditions:
CONDITIONS
studies:
  main: {steps: [{type: stationary}]}
probes:
  line: {line: {from: [0 m], to: [0.5 m], points: 11}}
"""
RECOMBINATION = (
    '{type: molar_flux, boundaries: SIDE, molar_flux: {expression: "-3[m^4/mol/s]*'
    'concentration^2"}}'
)


@pytest.mark.parametrize("degree", [1, 2])
def test_recombination_at_a_face(
    degree: int, write_model: Write, shared_dir: Path, probe_rows: Rows
) -> None:
    conditions = "\n".join(
        f"      - {c}"
        for c in (
            "{type: concentration, boundaries: left, concentration: 4 mol/m^3}",
            RECOMBINATION.replace("SIDE", "right"),
        )
    )
    text = SLAB.replace("DEGREE", str(degree)).replace("CONDITIONS", conditions)
    out = shared_dir / f"recombination_{degree}"
    flows = _run(write_model(f"recombination_{degree}", text), out)
    conductance, constant = 0.2 / 0.5, 3.0
    face = (-conductance + math.sqrt(conductance**2 + 4 * constant * conductance * 4.0)) / (
        2 * constant
    )
    for row in probe_rows(out / "main_species_probes.csv"):
        exact = 4.0 + (face - 4.0) * float(row["x [m]"]) / 0.5
        assert float(row[C]) == pytest.approx(exact, rel=1e-9)
    assert flows["species", "right"] == pytest.approx(constant * face**2, rel=1e-9)
    assert flows["species", "left"] == pytest.approx(-constant * face**2, rel=1e-9)


def test_recombination_on_every_face(
    write_model: Write, shared_dir: Path, probe_rows: Rows
) -> None:
    conditions = f"      - {RECOMBINATION.replace('SIDE', '[left, right]')}\n    sources:\n"
    conditions += "      - {type: species_source, production_rate: 1200 mol/(m^3*s)}"
    text = SLAB.replace("DEGREE", "2").replace("CONDITIONS", conditions)
    out = shared_dir / "implanted"
    flows = _run(write_model("implanted", text), out)
    each = 1200 * 0.5 / 2
    assert flows["species", "left"] == pytest.approx(each, rel=1e-9)
    assert flows["species", "right"] == pytest.approx(each, rel=1e-9)
    face = math.sqrt(each / 3.0)
    for row in probe_rows(out / "main_species_probes.csv"):
        x = float(row["x [m]"])
        exact = face + 1200 / (2 * 0.2) * x * (0.5 - x)
        assert float(row[C]) == pytest.approx(exact, rel=1e-9)


SQUARE = """\
schema_version: 1
name: mms
geometry:
  space: 2d
  regions: [square]
  boundaries: [left, right, others]
  source:
    primitive: rectangle
    size: [1 m, 1 m]
    sides: {left: xmin, right: xmax, others: [ymin, ymax]}
mesh: {max_size: SIZE m}
materials:
  m:
    regions: square
    properties: {diffusivity: 0.2 m^2/s, thermal_conductivity: 2 W/(m*K)}
physics:
PHYSICS
studies:
  main: {steps: [{type: stationary}]}
probes:
  across: {line: {from: [0.03 m, 0.11 m], to: [0.97 m, 0.83 m], points: 61}}
  along: {line: {from: [0.96 m, 0.02 m], to: [0.71 m, 0.98 m], points: 61}}
"""
SURFACE = """\
  species:
    type: species_transport
    discretization: {degree: DEGREE}
    boundary_conditions:
      - {type: concentration, boundaries: left, concentration: 2 mol/m^3}
      - type: molar_flux
        boundaries: right
        molar_flux:
          expression: >-
            -3[m^4/mol/s]*concentration^2 + 0.4[mol/m^2/s]*cos(pi*y/1[m])
            + 3[m^4/mol/s]*(2[mol/m^3] + 1[mol/m^3]*cos(pi*y/1[m]))^2
    sources:
      - type: species_source
        production_rate:
          expression: "-0.2[mol/m^3/s]*cos(pi*y/1[m])*(2 - (pi*x/1[m])^2)"
"""
SIEVERTS = """\
  heat:
    type: heat_transfer
    discretization: {degree: DEGREE}
    boundary_conditions:
      - type: temperature
        boundaries: [left, right, others]
        temperature: {expression: "300[K] + 100[K/m]*x + 50[K/m]*y"}
  species:
    type: species_transport
    discretization: {degree: DEGREE}
    boundary_conditions:
      - type: concentration
        boundaries: [left, right, others]
        concentration: {expression: "1e-7[mol/m^3/K^3]*temperature^3"}
    sources:
      - type: species_source
        production_rate:
          expression: "-0.2[m^2/s]*6e-7[mol/m^3/K^3]*temperature*(12500[K^2/m^2])"
"""


def _surface(x: float, y: float) -> float:
    return 2 + x**2 * math.cos(math.pi * y)


def _sieverts(x: float, y: float) -> float:
    return float(1e-7 * (300 + 100 * x + 50 * y) ** 3)


@pytest.mark.parametrize("degree", [1, 2])
@pytest.mark.parametrize("case", ["surface", "sieverts"])
def test_manufactured_solution(
    case: str, degree: int, write_model: Write, shared_dir: Path, probe_rows: Rows
) -> None:
    physics, exact = (SURFACE, _surface) if case == "surface" else (SIEVERTS, _sieverts)
    sizes = (1 / 8, 1 / 16, 1 / 32)
    errors = []
    for n, size in enumerate(sizes):
        name = f"mms_{case}_{degree}_{n}"
        text = SQUARE.replace("PHYSICS", physics.rstrip()).replace("DEGREE", str(degree))
        out = shared_dir / name
        _run(write_model(name, text.replace("SIZE", str(size))), out)
        rows = probe_rows(out / "main_species_probes.csv")
        squares = [(float(r[C]) - exact(float(r["x [m]"]), float(r["y [m]"]))) ** 2 for r in rows]
        errors.append(math.sqrt(sum(squares) / len(squares)))
    rates = [math.log2(a / b) for a, b in pairwise(errors)]
    print(case, degree, errors, rates)
    assert rates[-1] == pytest.approx(degree + 1, abs=0.35), (errors, rates)


WALL = """\
schema_version: 1
name: wall
geometry:
  space: 1d
  regions: [cover, metal]
  boundaries: [hot, cold]
  interfaces:
    face: {between: [cover, metal]}
  source:
    primitive: interval
    layers: {cover: 10 mm, metal: 20 mm}
    sides: {hot: xmin, cold: xmax}
mesh: {max_size: 2 mm}
materials:
  a: {regions: cover, properties: {thermal_conductivity: 2 W/(m*K), diffusivity: 1e-8 m^2/s}}
  b: {regions: metal, properties: {thermal_conductivity: 40 W/(m*K), diffusivity: 1e-8 m^2/s}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: convection, boundaries: hot, heat_transfer_coefficient: 200 W/(m^2*K),
         external_temperature: 900 K}
      - {type: temperature, boundaries: cold, temperature: 300 K}
CONTACT
  species:
    type: species_transport
WHERE
    boundary_conditions:
      - type: concentration
        boundaries: FACE
        concentration:
          expression: "2[mol/m^3/Pa^0.5]*exp(-3000[K]/temperature)*sqrt(400[Pa])"
      - {type: concentration, boundaries: cold, concentration: 0 mol/m^3}
studies:
  main: {steps: [STEPS]}
"""
RESISTANCE = "      - {type: thermal_contact, boundaries: face, contact_resistance: 1e-3 m^2*K/W}"
TOGETHER = "{type: stationary}"
APART = "{type: stationary, physics: [heat]}, {type: stationary, physics: [species]}"


@pytest.mark.parametrize(
    ("place", "contact", "steps"),
    [
        ("whole", False, TOGETHER),
        ("whole", False, APART),
        ("whole", True, TOGETHER),
        ("metal", False, TOGETHER),
        ("metal", False, APART),
        ("metal", True, TOGETHER),
    ],
)
def test_sieverts_law_at_a_computed_temperature(
    place: str, contact: bool, steps: str, write_model: Write, shared_dir: Path
) -> None:
    name = f"sieverts_{place}_{contact}_{len(steps)}"
    text = (
        WALL.replace("CONTACT\n", RESISTANCE + "\n" if contact else "")
        .replace("WHERE\n", "    regions: [metal]\n" if place == "metal" else "")
        .replace("FACE", "face" if place == "metal" else "hot")
        .replace("STEPS", steps)
    )
    flows = _run(write_model(name, text), shared_dir / name)
    resistances = [1 / 200, 0.01 / 2, 1e-3 if contact else 0.0, 0.02 / 40]
    q = 600 / sum(resistances)
    temperature = 900 - q * sum(resistances[: 3 if place == "metal" else 1])
    concentration = 2 * math.exp(-3000 / temperature) * 20
    exact = 1e-8 * concentration / (0.02 if place == "metal" else 0.03)
    assert flows["species", "cold"] == pytest.approx(exact, rel=1e-9)


RISING = """\
schema_version: 1
name: rising
geometry:
  space: 1d
  regions: [slab]
  boundaries: [ends]
  source: {primitive: interval, size: [1 m], sides: {ends: [xmin, xmax]}}
mesh: {max_size: 0.1 m}
materials:
  m:
    regions: slab
    properties:
      diffusivity: 1 m^2/s
      thermal_conductivity: 1 W/(m*K)
      density: 2 kg/m^3
      heat_capacity: 5 J/(kg*K)
physics:
  heat:
    type: heat_transfer
    initial: {temperature: 300 K}
    sources: [{type: heat_source, power_density: HEAT}]
  species:
    type: species_transport
    initial: {concentration: INITIAL mol/m^3}
    boundary_conditions:
      - {type: concentration, boundaries: ends,
         concentration: {expression: "0.01[mol/m^3/K]*temperature"}}
    sources: [{type: species_source, production_rate: 0.2 mol/(m^3*s)}]
studies:
  main:
    steps: [{type: transient, span: {end: 2 s, step: 0.1 s}, scheme: SCHEME}]
probes:
  line: {line: {from: [0 m], to: [1 m], points: 5}}
"""


@pytest.mark.parametrize("scheme", ["backward_euler", "crank_nicolson"])
def test_fixed_concentration_follows_a_temperature_in_time(
    scheme: str, write_model: Write, shared_dir: Path, probe_rows: Rows
) -> None:
    text = RISING.replace("SCHEME", scheme).replace("INITIAL", "3").replace("HEAT", "200 W/m^3")
    out = shared_dir / f"rising_{scheme}"
    _run(write_model(f"rising_{scheme}", text), out)
    rows = probe_rows(out / "main_species_probes.csv")
    assert len(rows) > 5
    for row in rows:
        exact = 0.01 * (300 + 20 * float(row["time [s]"]))
        assert float(row[C]) == pytest.approx(exact, rel=1e-9), row


def test_two_way_coupling_iterates_to_the_condition(
    write_model: Write, shared_dir: Path, probe_rows: Rows
) -> None:
    """The heat source follows c, and c follows T on the ends: both uniform, dT/dt = 2 T/300."""
    heat = '{expression: "20/3*1[W/mol]*concentration"}'
    text = (
        RISING.replace("SCHEME", "crank_nicolson")
        .replace("INITIAL", "3")
        .replace("HEAT", heat)
        .replace("diffusivity: 1 m^2/s", "diffusivity: 1e6 m^2/s")
    )
    out = shared_dir / "two_way"
    _run(write_model("two_way", text), out)
    c = max(probe_rows(out / "main_species_probes.csv"), key=lambda r: float(r["time [s]"]))
    t = max(probe_rows(out / "main_heat_probes.csv"), key=lambda r: float(r["time [s]"]))
    assert float(c[C]) == pytest.approx(0.01 * float(t[T]), rel=1e-8)
    assert float(t[T]) == pytest.approx(300 * math.exp(2 * 2 / 300), rel=1e-5)


STILL = """\
schema_version: 1
name: still
geometry:
  space: 1d
  regions: [body]
  boundaries: [left, right]
  source: {primitive: interval, size: [1 m], sides: {left: xmin, right: xmax}}
mesh: {max_size: 0.02 m}
materials:
  m: {regions: body, properties: {diffusivity: 0 m^2/s}}
physics:
  species:
    type: species_transport
    discretization: {degree: 1}
    initial: {concentration: INITIAL}
CONDITIONS
    sources: [SOURCE]
studies:
  main:
    steps: [{type: transient, span: {end: 0.5 s, step: 0.005 s}, scheme: crank_nicolson}]
probes:
  line: {line: {from: [0 m], to: [1 m], points: 51}}
"""


def test_each_point_decays_on_its_own_without_diffusion(
    write_model: Write, shared_dir: Path, probe_rows: Rows
) -> None:
    text = (
        STILL.replace("INITIAL", '{expression: "1[mol/m^3] + 3[mol/m^4]*x"}')
        .replace("CONDITIONS\n", "")
        .replace("SOURCE", "{type: reaction, rate_constant: 2 1/s}")
    )
    out = shared_dir / "still"
    _run(write_model("still", text), out)
    rows = [r for r in probe_rows(out / "main_species_probes.csv") if float(r["time [s]"]) == 0.5]
    assert len(rows) == 51
    for row in rows:
        exact = (1 + 3 * float(row["x [m]"])) * math.exp(-1)
        assert float(row[C]) == pytest.approx(exact, rel=1e-4)


def test_a_flow_carries_a_profile_without_diffusion(
    write_model: Write, shared_dir: Path, probe_rows: Rows
) -> None:
    """A smooth hill moves with the flow; SUPG, whose parameter takes its limit h/(2u)."""
    text = (
        STILL.replace("INITIAL", '{expression: "1[mol/m^3]*exp(-((x - 0.25[m])/0.1[m])^2)"}')
        .replace(
            "CONDITIONS",
            "    boundary_conditions:\n"
            "      - {type: concentration, boundaries: left, concentration: 0 mol/m^3}\n"
            "      - {type: outflow, boundaries: right}",
        )
        .replace("SOURCE", "{type: advection, velocity_x: 1 m/s}")
    )
    out = shared_dir / "carried"
    _run(write_model("carried", text), out)
    rows = [r for r in probe_rows(out / "main_species_probes.csv") if float(r["time [s]"]) == 0.5]
    error = max(
        abs(float(r[C]) - math.exp(-(((float(r["x [m]"]) - 0.75) / 0.1) ** 2))) for r in rows
    )
    assert error < 0.02
