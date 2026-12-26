"""A species that dissolves differently in two regions: ``partition`` (ADR 0070; rule 6).

Everything goes through ``omphys run`` and holds under ``mpirun -n 2``.

- **Permeation through two layers** with solubilities S_a and S_b, K = S_a / S_b, fixed
  concentrations on the outer faces: each layer is linear and the flux is
  N = (c_1 - K c_2) / (L_a / D_a + K L_b / D_b), plus 1 / k in the denominator with a finite
  transfer coefficient. K from 1e-4 to 1e4, either order of ``between``, P1 and P2.
- **K from a computed temperature**: the same wall, K(T) at the temperature of the face, the
  temperature solved in the same step.
- **D(c) in one layer** (Newton's method), against the Kirchhoff transform.
- **MMS in 2D** with K = 0.1 and D 1 and 0.01 m^2/s: rates P1 -> 2, P2 -> 3.
- **Closed box in time**: the amount is constant and the end state is c_a = K c_b, with both
  schemes, from a start far from equilibrium.
- **A layer without diffusion** behind a partition stays as it was.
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

Rows = Callable[[Path], list[dict[str, str]]]
Write = Callable[[str, str], Path]
C = "concentration [mol/m**3]"
D_A, D_B, L_A, L_B = 2e-9, 5e-10, 0.010, 0.020
C_1, C_2 = 3.0, 0.5

WALL = """\
schema_version: 1
name: wall
geometry:
  space: 1d
  regions: [a, b]
  boundaries: [left, right]
  interfaces:
    face: {between: [BETWEEN]}
  source:
    primitive: interval
    layers: {a: 10 mm, b: 20 mm}
    sides: {left: xmin, right: xmax}
mesh: {max_size: 2 mm}
materials:
  a: {regions: a, properties: {thermal_conductivity: 2 W/(m*K), diffusivity: 2e-9 m^2/s}}
  b: {regions: b, properties: {thermal_conductivity: 40 W/(m*K), diffusivity: 5e-10 m^2/s}}
physics:
HEAT
  species:
    type: species_transport
    discretization: {degree: DEGREE}
    boundary_conditions:
      - {type: concentration, boundaries: left, concentration: 3 mol/m^3}
      - {type: concentration, boundaries: right, concentration: 0.5 mol/m^3}
      - {type: partition, boundaries: face, partition_coefficient: RATIO}
SOURCES
studies:
  main: {steps: [{type: stationary}]}
probes:
  a: {line: {from: [0 mm], to: [9.999 mm], points: 7}}
  b: {line: {from: [10.001 mm], to: [30 mm], points: 7}}
"""


def _run(path: Path, out: Path) -> tuple[dict[str, float], dict[tuple[str, str], float], Any]:
    """Run a model; return the outer molar flows, those through the interface and the report."""
    report = run(path, out)
    assert report.ok, [str(p) for p in report.problems]
    entries = [
        e for e in report.manifest["boundary_quantities"] if e["physics"].startswith("species")
    ]
    outer = {e["boundary"]: e["value"] for e in entries if "from" not in e}
    return outer, {(e["from"], e["to"]): e["value"] for e in entries if "from" in e}, report


def _flux(ratio: float, resistance: float = 0.0) -> float:
    """Flux through the wall, in mol/(m^2 s), for K = c_a / c_b; ``resistance`` in s/m."""
    return (C_1 - ratio * C_2) / (L_A / D_A + ratio * L_B / D_B + resistance)


def _wall(ratio: str, between: str = "a, b", degree: int = 1, **parts: str) -> str:
    text = WALL.replace("BETWEEN", between).replace("DEGREE", str(degree)).replace("RATIO", ratio)
    for name in ("HEAT", "SOURCES"):
        text = text.replace(name + "\n", parts.get(name, ""))
    return text


@pytest.mark.parametrize(
    ("ratio", "between", "degree", "k"),
    [
        (0.2, "a, b", 1, None),
        (0.2, "b, a", 2, None),
        (1e4, "a, b", 1, None),
        (1e-4, "a, b", 2, None),
        (0.2, "a, b", 2, 1e-7),
        (0.2, "b, a", 1, 1e-7),
    ],
)
def test_permeation_through_two_layers(
    ratio: float,
    between: str,
    degree: int,
    k: float | None,
    write_model: Write,
    shared_dir: Path,
    probe_rows: Rows,
) -> None:
    swapped = between == "b, a"
    given = repr(1 / ratio if swapped else ratio)
    if k is not None:
        given += f", transfer_coefficient: {k} m/s"
    name = f"wall_{ratio}_{between[0]}_{degree}_{k is None}"
    out = shared_dir / name
    outer, sides, _ = _run(write_model(name, _wall(given, between, degree)), out)
    # k acts on the concentration of the first region: N = k (c_b - c_a / K) if swapped
    resistance = 0.0 if k is None else (ratio if swapped else 1.0) / k
    flux = _flux(ratio, resistance)
    # an equilibrium face leaves c_a - K c_b at about h / (1e6 L) of what drives the flux,
    # c_1 - K c_2: relative to that, not to a side's own value, which K may make far smaller
    tolerance = 1e-6 if k is None else 1e-9
    assert outer["right"] == pytest.approx(flux, rel=tolerance)
    assert outer["left"] == pytest.approx(-flux, rel=tolerance)
    assert sides["a", "b"] == pytest.approx(flux, rel=tolerance)
    assert sides["b", "a"] == pytest.approx(-flux, rel=tolerance)
    assert next(iter(sides))[0] == between[0]
    for row in probe_rows(out / "main_species_probes.csv"):
        x = float(row["x [m]"])
        exact = C_1 - flux * x / D_A if x < L_A else C_2 + flux * (L_A + L_B - x) / D_B
        driving = max(C_1, ratio * C_2) / (1.0 if x < L_A else ratio)
        assert float(row[C]) == pytest.approx(exact, abs=2 * tolerance * driving), row


HEAT = """\
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: left, temperature: 900 K}
      - {type: temperature, boundaries: right, temperature: 300 K}
"""


def test_partition_at_a_computed_temperature(write_model: Write, shared_dir: Path) -> None:
    ratio = '{expression: "4*exp(-1500[K]/temperature)"}'
    outer, _, _ = _run(write_model("hot_wall", _wall(ratio, HEAT=HEAT)), shared_dir / "hot_wall")
    temperature = 900 - 600 * (0.01 / 2) / (0.01 / 2 + 0.02 / 40)
    exact = _flux(4 * math.exp(-1500 / temperature))
    assert outer["right"] == pytest.approx(exact, rel=1e-6)
    assert outer["left"] == pytest.approx(-exact, rel=1e-6)


def test_diffusivity_of_the_concentration(write_model: Write, shared_dir: Path) -> None:
    """D_a = 2e-9 (1 + c_a) m^2/s; the value at the face makes the two fluxes equal."""
    source = (
        "    sources:\n      - {type: diffusion, regions: a, diffusivity: "
        '{expression: "2e-9[m^2/s]*(1 + concentration/1[mol/m^3])"}}\n'
    )
    outer, _, _ = _run(write_model("curved", _wall("0.2", SOURCES=source)), shared_dir / "curved")
    g_a, g_b = D_A / L_A, D_B / (0.2 * L_B)
    low, high = 0.0, C_1
    for _ in range(200):
        face = (low + high) / 2
        excess = g_a * (C_1 + C_1**2 / 2 - face - face**2 / 2) - g_b * (face - 0.2 * C_2)
        low, high = (face, high) if excess > 0 else (low, face)
    assert outer["right"] == pytest.approx(g_b * (low - 0.2 * C_2), rel=1e-6)


SQUARES = """\
schema_version: 1
name: squares
geometry:
  space: 2d
  regions: [a, b]
  boundaries: [left, right]
  interfaces:
    face: {between: [a, b]}
  source:
    mesh: squares.msh
materials:
  a: {regions: a, properties: {diffusivity: 1 m^2/s}}
  b: {regions: b, properties: {diffusivity: 0.01 m^2/s}}
physics:
  species:
    type: species_transport
    discretization: {degree: DEGREE}
    boundary_conditions:
      - {type: concentration, boundaries: left, concentration: 0.2 mol/m^3}
      - type: concentration
        boundaries: right
        concentration: {expression: "2[mol/m^3] + 11[mol/m^3]*cos(pi*y/1[m])"}
      - {type: partition, boundaries: face, partition_coefficient: 0.1}
    sources:
      - type: species_source
        regions: a
        production_rate: {expression: "0.1[mol/m^3/s]*pi^2*(x/1[m])*cos(pi*y/1[m])"}
      - type: species_source
        regions: b
        production_rate:
          expression: "0.01[mol/m^3/s]*pi^2*cos(pi*y/1[m])*(1 + 10*(x/1[m] - 1))"
studies:
  main: {steps: [{type: stationary}]}
probes:
  a: {line: {from: [0.05 m, 0.07 m], to: [0.99 m, 0.93 m], points: 61}}
  b: {line: {from: [1.01 m, 0.04 m], to: [1.95 m, 0.89 m], points: 61}}
"""


def _write_squares(folder: Path, n: int) -> None:
    """Two unit squares side by side as a ``.msh`` with named groups (rank 0)."""
    import gmsh
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    if comm.rank == 0:
        gmsh.initialize()
        gmsh.option.setNumber("General.Terminal", 0)
        first = gmsh.model.occ.addRectangle(0, 0, 0, 1, 1)
        second = gmsh.model.occ.addRectangle(1, 0, 0, 1, 1)
        gmsh.model.occ.fragment([(2, first)], [(2, second)])
        gmsh.model.occ.synchronize()
        for name, dim, box in (
            ("a", 2, (-0.1, 1.1)),
            ("b", 2, (0.9, 2.1)),
            ("left", 1, (-0.1, 0.1)),
            ("right", 1, (1.9, 2.1)),
        ):
            found = gmsh.model.getEntitiesInBoundingBox(box[0], -1, -1, box[1], 2, 1, dim)
            gmsh.model.addPhysicalGroup(dim, [tag for _, tag in found], name=name)
        gmsh.option.setNumber("Mesh.MeshSizeMax", 1 / n)
        gmsh.option.setNumber("Mesh.MeshSizeMin", 1 / n)
        gmsh.model.mesh.generate(2)
        gmsh.write(str(folder / "squares.msh"))
        gmsh.finalize()
    comm.Barrier()


@pytest.mark.parametrize("degree", [1, 2])
def test_manufactured_solution(
    degree: int, write_model: Write, shared_dir: Path, probe_rows: Rows
) -> None:
    """c_a = K (2 + x cos(pi y)), c_b = 2 + cos(pi y) (1 + r (x - 1)), r = D_a K / D_b = 10."""

    def exact(x: float, y: float) -> float:
        wave = math.cos(math.pi * y)
        return 0.1 * (2 + x * wave) if x < 1 else 2 + wave * (1 + 10 * (x - 1))

    errors = []
    for n in (8, 16, 32):
        _write_squares(shared_dir, n)
        out = shared_dir / f"squares_{degree}_{n}"
        path = write_model(f"squares_{degree}_{n}", SQUARES.replace("DEGREE", str(degree)))
        _run(path, out)
        squares = []
        for r in probe_rows(out / "main_species_probes.csv"):
            x, y = float(r["x [m]"]), float(r["y [m]"])
            scale = 0.1 if x < 1 else 1.0  # both sides weigh alike
            squares.append(((float(r[C]) - exact(x, y)) / scale) ** 2)
        errors.append(math.sqrt(sum(squares) / len(squares)))
    rates = [math.log2(a / b) for a, b in pairwise(errors)]
    print(degree, errors, rates)
    assert math.log2(errors[0] / errors[2]) / 2 == pytest.approx(degree + 1, abs=0.35), errors


BOX = """\
schema_version: 1
name: box
geometry:
  space: 1d
  regions: [a, b]
  boundaries: [ends]
  interfaces:
    face: {between: [a, b]}
  source:
    primitive: interval
    layers: {a: 1 m, b: 2 m}
    sides: {ends: [xmin, xmax]}
mesh: {max_size: 0.1 m}
materials:
  a: {regions: a, properties: {diffusivity: 1 m^2/s}}
  b: {regions: b, properties: {diffusivity: D_B m^2/s}}
physics:
  species:
    type: species_transport
    initial: {concentration: {expression: "4[mol/m^3] - 1[mol/m^4]*x"}}
    boundary_conditions:
      - {type: partition, boundaries: face, partition_coefficient: 5}
studies:
  main:
    steps: [{type: transient, span: {end: 40 s, step: 0.2 s}, scheme: SCHEME}]
probes:
  a: {line: {from: [0 m], to: [1 m], points: 11}}
  b: {line: {from: [1.0000001 m], to: [3 m], points: 21}}
"""


def _amounts(rows: list[dict[str, str]]) -> dict[float, tuple[float, float]]:
    """Amount of each layer at each instant: the trapezium rule at the nodes (P1: exact)."""
    amounts: dict[float, tuple[float, float]] = {}
    for time in sorted({float(r["time [s]"]) for r in rows}):
        pair = []
        for probe in ("a", "b"):
            values = [
                float(r[C]) for r in rows if r["probe"] == probe and float(r["time [s]"]) == time
            ]
            pair.append(0.1 * (sum(values) - (values[0] + values[-1]) / 2))
        amounts[time] = (pair[0], pair[1])
    return amounts


@pytest.mark.parametrize("scheme", ["backward_euler", "crank_nicolson"])
def test_closed_box_keeps_its_amount_and_reaches_equilibrium(
    scheme: str, write_model: Write, shared_dir: Path, probe_rows: Rows
) -> None:
    out = shared_dir / f"box_{scheme}"
    text = BOX.replace("D_B", "0.5").replace("SCHEME", scheme)
    _run(write_model(f"box_{scheme}", text), out)
    rows = probe_rows(out / "main_species_probes.csv")
    amounts = _amounts(rows)
    total = 3.5 + 4.0
    assert len(amounts) > 50
    for a, b in amounts.values():
        assert a + b == pytest.approx(total, rel=1e-6)
    # c_a = 5 c_b: 5 c_b + 2 c_b = 7.5
    end = amounts[max(amounts)]
    assert end == pytest.approx((5 * total / 7, 2 * total / 7), rel=1e-5)
    assert min(float(r[C]) for r in rows) > 0


def test_a_layer_without_diffusion_stays_as_it_was(
    write_model: Write, shared_dir: Path, probe_rows: Rows
) -> None:
    out = shared_dir / "still_layer"
    text = BOX.replace("D_B", "0").replace("SCHEME", "backward_euler")
    outer, sides, _ = _run(write_model("still_layer", text), out)
    assert all(abs(value) < 1e-12 for value in (*outer.values(), *sides.values()))
    rows = probe_rows(out / "main_species_probes.csv")
    for r in rows:
        if r["probe"] == "b":
            assert float(r[C]) == pytest.approx(4 - float(r["x [m]"]), abs=1e-6)
    a, _ = _amounts(rows)[40.0]
    assert a == pytest.approx(3.5, rel=1e-9)
