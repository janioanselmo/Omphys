"""The heat of an electrical contact in ``joule_heating`` (ADR 0018, ADR 0020, PR 8).

A contact dissipates ``q_c = J^2 R_c`` (W/m^2) on its interface; the coupling deposits
half of it on each side.

- 1D, bar, contact, bar, ends at 300 K: exact temperatures of both sides, from the heat
  balance of each side (each bar is a parabola), with and without a thermal resistance
  on the same interface, as ``electrical_contact`` and as ``thin_resistive_layer``,
  whichever region comes first; the electric power equals the heat that leaves.
- The same with sigma(T): two-way coupled, power balance at convergence.
- Electric and thermal contacts on different interfaces of three bars.
- MMS, 2D, both fields with a jump: L2 rates p + 1 (P1 2, P2 3).
- Transient, insulated: the stored heat is the electric energy, ``U J t``.
- The electric physics in one step, stationary or transient, and the heat in the next: the
  held potential gives the heat of the contact too.
- Conductors under an insulation without current (the electric physics on part of the
  regions): the balance holds, in 2D.
- A state variable solved with the temperature (ADR 0042) that the broken potential reads.
- Refused with a message: the monolithic strategy.

Each check holds under ``mpirun -n 2``.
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

S_1, S_2, K_1, K_2 = 5000.0, 1000.0, 20.0, 5.0  # S/m, W/(m K)
L_1, L_2, U, R_C, R_TH, T_0 = 0.01, 0.02, 0.1, 1.0e-5, 2.0e-3, 300.0

ELECTRIC = "{type: electrical_contact, boundaries: joint, contact_resistance: 1e-5 ohm*m^2}"
LAYER = (
    "{type: thin_resistive_layer, boundaries: joint, thickness: 10 um, "
    "electrical_conductivity: 1 S/m}"
)
THERMAL = "      - {type: thermal_contact, boundaries: joint, contact_resistance: 2e-3 m^2*K/W}\n"

BARS = """\
schema_version: 1
name: bars
geometry:
  space: 1d
  regions: [first, second]
  boundaries: [terminal, earth]
  interfaces:
    joint: {between: [first, second]}
  source:
    primitive: interval
    layers: {first: 10 mm, second: 20 mm}
    sides: {terminal: xmin, earth: xmax}
mesh: {max_size: 2.5 mm}
materials:
  m1:
    regions: first
    properties:
      electrical_conductivity: 5000 S/m
      thermal_conductivity: 20 W/(m*K)
      density: 1000 kg/m^3
      heat_capacity: 500 J/(kg*K)
  m2:
    regions: second
    properties:
      electrical_conductivity: 1000 S/m
      thermal_conductivity: 5 W/(m*K)
      density: 1000 kg/m^3
      heat_capacity: 500 J/(kg*K)
physics:
  electric:
    type: electric_currents
    boundary_conditions:
      - {type: electric_potential, boundaries: terminal, electric_potential: 0.1 V}
      - {type: ground, boundaries: earth}
      - ELECTRIC
  heat:
    type: heat_transfer
    discretization: {degree: 2}
    boundary_conditions:
      - {type: temperature, boundaries: [terminal, earth], temperature: 300 K}
THERMAL
couplings:
  joule: {type: joule_heating, physics: {electric: electric, heat: heat}}
studies:
  main: {steps: [{type: stationary}]}
probes:
  before: {point: [9.999999 mm]}
  after: {point: [10.000001 mm]}
  inside: {point: [4 mm]}
"""


def _bars(contact: str = ELECTRIC, thermal: str = THERMAL) -> str:
    return BARS.replace("ELECTRIC", contact).replace("THERMAL\n", thermal)


def _run(
    name: str, text: str, write_model: Callable[[str, str], Path], shared_dir: Path
) -> tuple[Any, Path]:
    out = shared_dir / f"{name}_out"
    report = run(write_model(name, text), out)
    assert report.ok, [str(p) for p in report.problems]
    return report, out


def _outer(report: Any, name: str) -> dict[str, float]:
    """Flows out through the outer boundaries."""
    entries = report.manifest["boundary_quantities"]
    return {e["boundary"]: e["value"] for e in entries if e["name"] == name and "from" not in e}


def _balance(report: Any, terminal: str, voltage: float) -> tuple[float, float]:
    """Electric power given at the terminal, and heat that leaves."""
    power = -voltage * _outer(report, "current")[terminal]
    return power, sum(_outer(report, "heat_flow").values())


@pytest.mark.parametrize(
    ("contact", "thermal", "between"),
    [
        (ELECTRIC, THERMAL, "first, second"),
        (ELECTRIC, THERMAL, "second, first"),
        (ELECTRIC, "", "first, second"),
        (LAYER, THERMAL, "first, second"),
    ],
    ids=["resistance", "swapped", "perfect", "layer"],
)
def test_bars_in_series_are_exact(
    contact: str,
    thermal: str,
    between: str,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    """Each side takes ``J^2 R_c / 2``; the heat crossing is ``(T_a - T_b) / R_th``."""
    text = _bars(contact, thermal).replace("between: [first, second]", f"between: [{between}]")
    report, out = _run("bars", text, write_model, shared_dir)
    _check_bars(report, probe_rows(out / "main_heat_probes.csv"), thermal=bool(thermal))


def _check_bars(report: Any, rows: list[dict[str, str]], *, thermal: bool) -> None:
    """Check the temperatures, the power balance and the contact power at the end of a run."""
    j = U / (L_1 / S_1 + R_C + L_2 / S_2)
    q_1, q_2, half = j**2 / S_1, j**2 / S_2, j**2 * R_C / 2
    g_1, g_2 = K_1 / L_1, K_2 / L_2
    # rises a, b above 300 K; heat reaching the joint in the first bar: q1 L1/2 - g1 a
    if thermal:
        #  q1 L1/2 - g1 a + half = (a - b)/R_th = g2 b - q2 L2/2 - half
        h = 1 / R_TH
        load_a, load_b = q_1 * L_1 / 2 + half, q_2 * L_2 / 2 + half
        det = (g_1 + h) * (g_2 + h) - h * h
        a = ((g_2 + h) * load_a + h * load_b) / det
        b = ((g_1 + h) * load_b + h * load_a) / det
    else:
        a = b = (q_1 * L_1 / 2 + q_2 * L_2 / 2 + 2 * half) / (g_1 + g_2)
    values = {r["probe"]: float(r["temperature [K]"]) for r in rows}
    x = 0.004
    print(f"rises: {a:.6f} K and {b:.6f} K, contact {2 * half:.6g} W/m^2")
    assert half * 2 > 0.1 * U * j  # the contact counts
    assert values["before"] - T_0 == pytest.approx(a, abs=1e-4)  # 1 nm from the joint
    assert values["after"] - T_0 == pytest.approx(b, abs=1e-4)
    inside = a * x / L_1 + q_1 / (2 * K_1) * x * (L_1 - x)
    assert values["inside"] - T_0 == pytest.approx(inside, abs=1e-9)
    power, heat = _balance(report, "terminal", U)
    assert power == pytest.approx(U * j, rel=1e-11)
    assert heat == pytest.approx(power, rel=1e-10)
    [found] = [
        e["value"] for e in report.manifest["boundary_quantities"] if e["name"] == "contact_power"
    ]
    assert found == pytest.approx(j**2 * R_C, rel=1e-10)


@pytest.mark.parametrize("thermal", [THERMAL, ""], ids=["resistance", "perfect"])
@pytest.mark.parametrize(
    "electric",
    ["type: stationary", "type: transient, span: {end: 2 s, step: 1 s}"],
    ids=["stationary", "transient"],
)
def test_the_heat_in_a_step_after_the_potential(
    electric: str,
    thermal: str,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    """The same temperatures as in one step: ``U J`` = 312.5 W/m^2, the contact's 97.7 included.

    The transient step ramps the potential to 0.1 V: the heat takes its end.
    """
    text = _bars(thermal=thermal).replace(
        "steps: [{type: stationary}]",
        f"steps: [{{{electric}, physics: [electric]}}, {{type: stationary, physics: [heat]}}]",
    )
    if "transient" in electric:
        text = text.replace(
            "electric_potential: 0.1 V", 'electric_potential: {expression: "0.05[V/s]*t"}'
        )
    report, out = _run("apart", text, write_model, shared_dir)
    [heat] = out.glob("*_heat_probes.csv")
    _check_bars(report, probe_rows(heat), thermal=bool(thermal))
    power, leaving = _balance(report, "terminal", U)
    print(f"electric power {power:.10g} W/m^2, heat that leaves {leaving:.10g} W/m^2")
    assert leaving == pytest.approx(312.5, rel=1e-9)


@pytest.mark.parametrize("thermal", [THERMAL, ""], ids=["resistance", "perfect"])
def test_conductivity_in_the_temperature_keeps_the_balance(
    thermal: str, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """sigma(T): the potential, broken, and the temperature are iterated together."""
    table = "{table: {temperature: [300 K, 400 K], value: [1000 S/m, 500 S/m]}}"
    text = _bars(thermal=thermal).replace(
        "electrical_conductivity: 1000 S/m", f"electrical_conductivity: {table}"
    )
    text = text.replace("electric_potential: 0.1 V", "electric_potential: 1 V")  # some 20 K
    text = text.replace(
        "studies:\n  main: {steps: [{type: stationary}]}",
        "studies:\n  main:\n    steps:\n      - type: stationary\n"
        "        coupling: {tolerance: 1e-11, max_iterations: 60}",
    )
    report, _ = _run("two_way", text, write_model, shared_dir)
    power, heat = _balance(report, "terminal", 1.0)
    assert power < 0.98 * 1.0**2 / (L_1 / S_1 + R_C + L_2 / S_2)  # hotter, less conductive
    assert heat == pytest.approx(power, rel=1e-9)
    [coupling] = report.result.info["coupling"]
    assert coupling["groups"] == [["electric", "heat"]]
    assert coupling["iterations"] > 1


def test_contacts_on_different_interfaces(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """The heat falls on an interface inside a continuity group of the temperature."""
    text = (
        _bars(thermal=THERMAL.replace("joint", "seam"))
        .replace("regions: [first, second]", "regions: [first, second, third]", 1)
        .replace(
            "joint: {between: [first, second]}",
            "joint: {between: [first, second]}\n    seam: {between: [second, third]}",
        )
        .replace("second: 20 mm}", "second: 20 mm, third: 5 mm}")
        .replace("regions: second", "regions: [second, third]")
    )
    report, _ = _run("three", text, write_model, shared_dir)
    j = U / (L_1 / S_1 + R_C + (L_2 + 0.005) / S_2)
    power, heat = _balance(report, "terminal", U)
    assert power == pytest.approx(U * j, rel=1e-11)
    assert heat == pytest.approx(power, rel=1e-10)


@pytest.mark.parametrize("scheme", ["backward_euler", "crank_nicolson"])
@pytest.mark.parametrize("thermal", [THERMAL, ""], ids=["resistance", "perfect"])
def test_insulated_bars_store_the_electric_energy(
    scheme: str, thermal: str, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    text = _bars(thermal=thermal).replace(
        "      - {type: temperature, boundaries: [terminal, earth], temperature: 300 K}\n",
        "" if thermal else "      []\n",
    )
    text = text.replace("couplings:\n", "    initial: {temperature: 300 K}\ncouplings:\n")
    text = text.replace(
        "{type: stationary}",
        f"{{type: transient, scheme: {scheme}, span: {{end: 10 s, step: 1 s}}}}",
    )
    text += (
        "output:\n  region_integrals:\n    stored:\n"
        '      expression: "500000[J/(m^3*K)]*(temperature - 300[K])"\n'
    )
    report, _ = _run("stored", text, write_model, shared_dir)
    j = U / (L_1 / S_1 + R_C + L_2 / S_2)
    entries = report.manifest["region_quantities"]
    totals = {e["time"]: e["value"] for e in entries if e["name"] == "stored" and not e["region"]}
    assert totals[max(totals)] == pytest.approx(U * j * 10.0, rel=1e-9)


@pytest.mark.parametrize(
    ("rate", "allowed"),
    [("5[1/s]*(RISE - y1)", 1e-9), ("5[1/s]*(RISE - y1 - y1^2)", 1e-4)],
    ids=["affine", "quadratic"],
)
def test_the_broken_potential_reads_an_implicit_state_variable(
    rate: str, allowed: float, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """One stiff step: heat and variable together store ``U J dt``, with J at the new y.

    The variable takes heat (500 kJ/m^3 per unit) and raises the conductivity of the first
    bar; it is eliminated in the heat equation and read by the potential's sub-meshes. The
    affine balance holds to the tolerance of the group (1e-11), the other to the
    interpolation's error.
    """
    rate = rate.replace("RISE", "(temperature - 300[K])/1[K]")
    text = _bars(thermal="").replace(
        "      - {type: temperature, boundaries: [terminal, earth], temperature: 300 K}\n",
        "      []\n",
    )
    text = text.replace(
        "couplings:\n",
        "    sources:\n      - type: heat_source\n        regions: [first, second]\n"
        f'        power_density: {{expression: "-500000[J/m^3]*({rate})"}}\n'
        "    initial: {temperature: 300 K}\n"
        "state_variables:\n"
        f'  y1: {{physics: heat, rate: "{rate}", initial: 0, coupling: implicit}}\n'
        "couplings:\n",
    )
    text = text.replace(
        "electrical_conductivity: 5000 S/m",
        'electrical_conductivity: {expression: "5000[S/m]*(1 + 20*y1)"}',
    )
    text = text.replace(
        "{type: stationary}",
        "{type: transient, scheme: backward_euler, span: {end: 10 s, step: 10 s}, "
        "coupling: {tolerance: 1e-11, max_iterations: 60}}",
    )
    text += (
        "output:\n  region_integrals:\n    stored:\n"
        '      expression: "500000[J/m^3]*((temperature - 300[K])/1[K] + y1)"\n'
    )
    report, _ = _run("reads_state", text, write_model, shared_dir)
    entries = report.manifest["region_quantities"]
    totals = {e["time"]: e["value"] for e in entries if e["name"] == "stored" and not e["region"]}
    power = -U * _outer(report, "current")["terminal"]
    cold = U * U / (L_1 / S_1 + R_C + L_2 / S_2)
    print(f"broken reads y: power {power} (at y = 0 {cold}), stored {totals[max(totals)] / 10}")
    assert power > 1.02 * cold  # the new y counts
    assert totals[max(totals)] == pytest.approx(power * 10.0, rel=allowed)


# ----------------------------------------------------------------------------- 2D


def _rectangles(path: Path, size: float, boxes: dict[str, tuple[float, ...]]) -> None:
    """Rectangles ``(x, y, dx, dy)`` in m, joined, in a ``.msh``: ``west``, ``east``, ``rest``."""
    import gmsh
    from mpi4py import MPI

    if MPI.COMM_WORLD.rank == 0:
        gmsh.initialize()
        try:
            gmsh.option.setNumber("General.Terminal", 0)
            occ = gmsh.model.occ
            tags = [occ.addRectangle(x, y, 0, dx, dy) for x, y, dx, dy in boxes.values()]
            occ.fragment([(2, tags[0])], [(2, t) for t in tags[1:]])
            occ.synchronize()
            for tag, name in zip(tags, boxes, strict=True):
                gmsh.model.addPhysicalGroup(2, [tag], name=name)
            edges = {
                t: (len(gmsh.model.getAdjacencies(1, t)[0]), occ.getCenterOfMass(1, t))
                for _, t in gmsh.model.getEntities(1)
            }
            outer = [t for t, (n, _) in edges.items() if n == 1]
            west = [t for t in outer if edges[t][1][0] < 1e-9 and edges[t][1][1] < 1]
            east = [t for t in outer if edges[t][1][0] > 2 - 1e-9 and edges[t][1][1] < 1]
            rest = [t for t in outer if t not in west + east]
            for name, chosen in (("west", west), ("east", east), ("rest", rest)):
                gmsh.model.addPhysicalGroup(1, chosen, name=name)
            gmsh.option.setNumber("Mesh.CharacteristicLengthMax", size)
            gmsh.model.mesh.generate(2)
            gmsh.write(str(path))
        finally:
            gmsh.finalize()
    MPI.COMM_WORLD.barrier()


# V_a = 10 x s, V_b = s (15 + 10/3 (x - 1)), s = sin(pi y): J_n = -10 s, jump -5 s, and
# q_c = 50 s^2. T_a = 300 + 10 x s^2, T_b = 300 + s^2 (7 - 20 (x - 1)) with k = 1 and 2: the
# heat -10 s^2 + q_c/2 = 15 s^2 = (T_a - T_b)/0.2 crosses, and 15 s^2 + q_c/2 = 40 s^2 leaves.
MMS = """\
schema_version: 1
name: mms
geometry:
  space: 2d
  regions: [left, right]
  boundaries: [west, east, rest]
  interfaces:
    joint: {between: [left, right]}
  source: {mesh: MESH}
materials:
  a:
    regions: left
    properties: {electrical_conductivity: 1 S/m, thermal_conductivity: 1 W/(m*K)}
  b:
    regions: right
    properties: {electrical_conductivity: 3 S/m, thermal_conductivity: 2 W/(m*K)}
physics:
  electric:
    type: electric_currents
    discretization: {degree: DEGREE}
    boundary_conditions:
      - type: electric_potential
        boundaries: [west, east, rest]
        electric_potential: {expression: "EXACT_V"}
      - {type: electrical_contact, boundaries: joint, contact_resistance: 0.5 ohm*m^2}
    sources:
      - type: current_source
        regions: left
        current_source: {expression: "pi^2*VA*1[A/m^3]"}
      - type: current_source
        regions: right
        current_source: {expression: "3*pi^2*VB*1[A/m^3]"}
  heat:
    type: heat_transfer
    discretization: {degree: DEGREE}
    boundary_conditions:
      - type: temperature
        boundaries: [west, east, rest]
        temperature: {expression: "EXACT_T"}
      - {type: thermal_contact, boundaries: joint, contact_resistance: 0.2 m^2*K/W}
    sources:
      - type: heat_source
        regions: left
        power_density: {expression: "(-CURVE*10*X - GRAD_A)*1[W/m^3]"}
      - type: heat_source
        regions: right
        power_density: {expression: "(-2*CURVE*(7 - 20*(X - 1)) - 3*GRAD_B)*1[W/m^3]"}
couplings:
  joule: {type: joule_heating, physics: {electric: electric, heat: heat}}
studies:
  main: {steps: [{type: stationary}]}
output:
  region_integrals:
    error_v: {expression: "(electric_potential - EXACT_V)^2"}
    error_t: {expression: "(temperature - EXACT_T)^2"}
"""
_S = "sin(pi*Y)"
_TERMS = {
    "EXACT_V": "if(X < 1, VA, VB)*1[V]",
    "EXACT_T": f"(300[K] + {_S}^2*if(X < 1, 10*X, 7 - 20*(X - 1))*1[K])",
    "GRAD_A": f"(100*{_S}^2 + (10*pi*X*cos(pi*Y))^2)",
    "GRAD_B": f"((10/3*{_S})^2 + (pi*cos(pi*Y)*(15 + 10/3*(X - 1)))^2)",
    "CURVE": "(2*pi^2*cos(2*pi*Y))",  # second derivative of sin^2(pi y)
    "VA": f"(10*X*{_S})",
    "VB": f"({_S}*(15 + 10/3*(X - 1)))",
    "X": "(x/1[m])",
    "Y": "(y/1[m])",
}


@pytest.mark.parametrize("degree", [1, 2])
def test_mms_with_both_fields_broken(
    degree: int, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    errors: dict[str, list[float]] = {"error_v": [], "error_t": []}
    sizes = (0.2, 0.1, 0.05)
    for index, size in enumerate(sizes):
        name = f"mms_{degree}_{index}"
        boxes = {"left": (0.0, 0.0, 1.0, 1.0), "right": (1.0, 0.0, 1.0, 1.0)}
        _rectangles(shared_dir / f"{name}.msh", size, boxes)
        text = MMS.replace("MESH", f"{name}.msh").replace("DEGREE", str(degree))
        for key, value in _TERMS.items():
            text = text.replace(key, value)
        report, _ = _run(name, text, write_model, shared_dir)
        entries = report.manifest["region_quantities"]
        for key, found in errors.items():
            [total] = [e["value"] for e in entries if e["name"] == key and e["region"] is None]
            found.append(math.sqrt(total))
    for key, found in errors.items():
        rates = [math.log2(a / b) for a, b in pairwise(found)]
        print(f"P{degree} {key}: {found} rates {rates}")
        assert rates[-1] > degree + 1 - 0.25


COVERED = """\
schema_version: 1
name: covered
geometry:
  space: 2d
  regions: [left, right, cover]
  boundaries: [west, east, rest]
  interfaces:
    joint: {between: [left, right]}
  source: {mesh: covered.msh}
materials:
  bars:
    regions: [left, right]
    properties: {electrical_conductivity: 2 S/m, thermal_conductivity: 3 W/(m*K)}
  cover: {regions: cover, properties: {thermal_conductivity: 0.5 W/(m*K)}}
physics:
  electric:
    type: electric_currents
    regions: [left, right]
    boundary_conditions:
      - {type: electric_potential, boundaries: west, electric_potential: 2 V}
      - {type: ground, boundaries: east}
      - {type: electrical_contact, boundaries: joint, contact_resistance: 0.5 ohm*m^2}
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: rest, temperature: 300 K}
couplings:
  joule: {type: joule_heating, physics: {electric: electric, heat: heat}}
studies:
  main: {steps: [{type: stationary}]}
"""


def test_current_in_part_of_the_regions(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    boxes = {
        "left": (0.0, 0.0, 1.0, 1.0),
        "right": (1.0, 0.0, 1.0, 1.0),
        "cover": (0.0, 1.0, 2.0, 0.5),
    }
    _rectangles(shared_dir / "covered.msh", 0.15, boxes)
    report, _ = _run("covered", COVERED, write_model, shared_dir)
    power, heat = _balance(report, "west", 2.0)
    assert power == pytest.approx(2.0**2 / (0.5 + 0.5 + 0.5), rel=1e-10)  # W/m
    assert heat == pytest.approx(power, rel=1e-9)


def test_a_monolithic_group_is_refused(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    table = "{table: {temperature: [300 K, 400 K], value: [5000 S/m, 2500 S/m]}}"
    text = _bars().replace(
        "electrical_conductivity: 5000 S/m", f"electrical_conductivity: {table}"
    )
    text = text.replace(
        "{steps: [{type: stationary}]}",
        "{coupling_strategy: monolithic, steps: [{type: stationary}]}",
    )
    report = run(write_model("monolithic", text), shared_dir / "monolithic_out")
    assert not report.ok
    assert "not solved in a monolithic group" in " ".join(str(p) for p in report.problems)
