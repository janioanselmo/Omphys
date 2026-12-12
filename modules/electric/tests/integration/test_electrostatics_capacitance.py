"""Maxwell capacitance matrix of electrostatics (ADR 0049, decision 5, verification 7).

The conditions with a fixed or floating potential name a ``terminal``; the run
reports ``C_ij``, the charge on terminal ``i`` with terminal ``j`` at 1 V and the
others at 0 V, in ``engine.matrices`` and ``<stem>_capacitance_matrix.csv``.

- Parallel plates (1D, 2D, 3D): ``C = c [[1, -1], [-1, 1]]``, ``c = eps A / d``,
  in F/m^2, F/m and F; the two-terminal capacitance ``c``; P1 to round-off.
- Three dielectric layers in series (1D): one terminal against an unnamed
  ground gives ``[[c_s]]``; both plates as terminals, the rows add up to zero.
- Coaxial cylinders: plane 2D annulus ``C' = 2 pi eps / ln(b / a)`` (F/m), its
  rate under refinement (the circles are polygons); 2d_axisymmetric with a
  straight section ``C = 2 pi eps H / ln(b / a)`` (F).
- Concentric spheres (2d_axisymmetric): ``4 pi eps a b / (b - a)``.
- Three concentric conductors (a metal shell left out of the physics): the
  closed-form tridiagonal matrix, ``C_13 = 0`` (shielding) and rows adding up to
  zero; with the shell floating and not a terminal, the series capacitance.
- Two equal wires in a grounded box (plane 2D, mirror symmetry): ``C_11 = C_22``
  to the mesh, ``C_12 = C_21`` to round-off; with the box as a third terminal the
  rows add up to zero and the wires' block is unchanged.

Symmetry ``|C_ij - C_ji|`` is checked to 1e-12 relative everywhere. Each check
holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import csv
import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

EPS0 = 8.8541878188e-12  # F/m
EPS_R = 4.0
D = 0.01  # m, gap of the plates
SYMMETRY = 1e-12


def _solve(path: Path, out: Path) -> Any:
    report = run(path, out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    return report.result


def _matrix(result: Any) -> dict[str, Any]:
    """The capacitance matrix entry of the run's manifest."""
    [entry] = [m for m in result.info["matrices"] if m["name"] == "capacitance_matrix"]
    assert entry["physics"] == "es"
    assert entry["symmetry_error"] < SYMMETRY
    return entry


def _csv(path: Path) -> list[list[str]]:
    """Rows of a CSV file read on rank 0, given to every process."""
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    rows = None
    if comm.rank == 0:
        with path.open(encoding="utf-8", newline="") as stream:
            rows = list(csv.reader(stream))
    found: list[list[str]] = comm.bcast(rows, root=0)
    return found


def _close(found: list[list[float]], expected: list[list[float]], rel: float) -> None:
    scale = max(abs(x) for row in expected for x in row)
    for got, want in zip(found, expected, strict=True):
        assert got == pytest.approx(want, rel=rel, abs=rel * scale)


# --------------------------------------------------------------------- plates
PLATES = """\
schema_version: 1
name: {name}
geometry:
  space: {space}
  regions: [gap]
  boundaries: [terminal, ground_plate]
  source:
    primitive: {primitive}
    size: {size}
    sides: {{terminal: xmin, ground_plate: xmax}}
mesh: {{max_size: {max_size}}}
materials:
  m: {{regions: gap, properties: {{relative_permittivity: {eps_r}}}}}
physics:
  es:
    type: electrostatics
    boundary_conditions:
      - {{type: electric_potential, boundaries: terminal, electric_potential: 100 V,
          terminal: top}}
      - {{type: ground, boundaries: ground_plate, terminal: bottom}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""
GEOMETRIES = {  # primitive, size, max_size, area (1 in 1D, depth 1 m in 2D)
    "1d": ("interval", "[1 cm]", "1 mm", 1.0),
    "2d": ("rectangle", "[1 cm, 4 cm]", "2 mm", 0.04),
    "3d": ("box", "[1 cm, 4 cm, 2 cm]", "4 mm", 0.04 * 0.02),
}
UNIT = {"1d": "F/m^2", "2d": "F/m", "3d": "F"}


@pytest.mark.parametrize("space", ["1d", "2d", "3d"])
def test_parallel_plates(
    space: str, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    primitive, size, max_size, area = GEOMETRIES[space]
    name = f"cplates_{space}"
    text = PLATES.format(
        name=name, space=space, primitive=primitive, size=size, max_size=max_size, eps_r=EPS_R
    )
    out = shared_dir / name
    result = _solve(write_model(name, text), out)
    c = EPS0 * EPS_R * area / D
    entry = _matrix(result)
    print(f"plates {space}: C {entry['values']!r}, exact {c!r}")
    assert entry["unit"] == UNIT[space]
    assert entry["rows"] == entry["columns"] == ["top", "bottom"]
    assert entry["terminals"] == {"top": ["terminal"], "bottom": ["ground_plate"]}
    _close(entry["values"], [[c, -c], [-c, c]], 1e-10)
    assert entry["two_terminal_capacitance"] == pytest.approx(c, rel=1e-10)
    assert entry["mutual_capacitance"][0][1] == pytest.approx(c, rel=1e-10)
    assert entry["ground_capacitance"] == pytest.approx([0, 0], abs=1e-10 * c)
    rows = _csv(out / "main_es_capacitance_matrix.csv")
    assert rows[0] == ["row", f"top [{UNIT[space]}]", f"bottom [{UNIT[space]}]"]
    assert [float(x) for x in rows[1][1:]] == entry["values"][0]
    assert Path(entry["file"]) == out / "main_es_capacitance_matrix.csv"
    assert any(str(f).endswith("capacitance_matrix.csv") for f in result.files)
    charges = {q.boundary: q.value for q in result.boundary_quantities}  # unchanged solve
    assert charges["terminal"] == pytest.approx(100 * c, rel=1e-10)


# --------------------------------------------------------------------- layers
LAYERS = """\
schema_version: 1
name: {name}
geometry:
  space: 1d
  regions: [first, second, third]
  boundaries: [left, right]
  source:
    primitive: interval
    layers: {{first: 1 mm, second: 3 mm, third: 2 mm}}
    sides: {{left: xmin, right: xmax}}
mesh: {{max_size: 0.25 mm}}
materials:
  a: {{regions: first, properties: {{relative_permittivity: 2}}}}
  b: {{regions: second, properties: {{relative_permittivity: 5}}}}
  c: {{regions: third, properties: {{relative_permittivity: 3}}}}
physics:
  es:
    type: electrostatics
    discretization: {{degree: 2}}
    boundary_conditions:
      - {{type: electric_potential, boundaries: left, electric_potential: 10 V, terminal: a}}
      - {{type: ground, boundaries: right{right}}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""


@pytest.mark.parametrize("both", [False, True])
def test_layered_dielectric(
    both: bool, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    name = f"clayers_{both}".lower()
    text = LAYERS.format(name=name, right=", terminal: b" if both else "")
    result = _solve(write_model(name, text), shared_dir / name)
    series = 1 / sum(d / (EPS0 * e) for d, e in ((1e-3, 2.0), (3e-3, 5.0), (2e-3, 3.0)))
    entry = _matrix(result)
    print(f"layers both={both}: C {entry['values']!r}, exact {series!r}")
    assert entry["unit"] == "F/m^2"
    if both:
        _close(entry["values"], [[series, -series], [-series, series]], 1e-10)
        assert entry["ground_capacitance"] == pytest.approx([0, 0], abs=1e-10 * series)
        assert entry["two_terminal_capacitance"] == pytest.approx(series, rel=1e-10)
    else:
        assert entry["rows"] == ["a"]
        assert entry["values"] == [[pytest.approx(series, rel=1e-10)]]
        assert entry["ground_capacitance"] == [pytest.approx(series, rel=1e-10)]
        assert "two_terminal_capacitance" not in entry


# -------------------------------------------------------------------- coaxial
PLANE_COAX = """\
schema_version: 1
name: {name}
geometry:
  space: 2d
  regions: [dielectric]
  boundaries: [inner, outer]
  source:
    primitive: annulus
    inner_radius: 1 mm
    outer_radius: 3 mm
    sides: {{inner: inner, outer: outer}}
mesh: {{max_size: {size} mm}}
materials:
  m: {{regions: dielectric, properties: {{relative_permittivity: {eps_r}}}}}
physics:
  es:
    type: electrostatics
    discretization: {{degree: 2}}
    boundary_conditions:
      - {{type: electric_potential, boundaries: inner, electric_potential: 1 V, terminal: core}}
      - {{type: ground, boundaries: outer, terminal: shield}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""


def test_plane_coaxial(write_model: Callable[[str, str], Path], shared_dir: Path) -> None:
    exact = 2 * math.pi * EPS0 * EPS_R / math.log(3.0)  # F/m
    errors = []
    for size in (0.4, 0.2):
        name = f"ccoax_plane_{size}".replace(".", "_")
        text = PLANE_COAX.format(name=name, size=size, eps_r=EPS_R)
        entry = _matrix(_solve(write_model(name, text), shared_dir / name))
        assert entry["unit"] == "F/m"
        [[c11, c12], [c21, c22]] = entry["values"]
        assert c12 == pytest.approx(c21, rel=SYMMETRY)
        assert c11 + c12 == pytest.approx(0, abs=1e-10 * c11)
        assert c22 == pytest.approx(c11, rel=1e-10)  # Gauss: the shield takes all the flux
        errors.append(abs(c11 / exact - 1))
        print(f"plane coax h={size} mm P2: C' {c11!r} F/m, exact {exact!r}, {errors[-1]:.2e}")
    assert errors[1] < 3e-3
    assert math.log2(errors[0] / errors[1]) > 1.8  # polygonal circles: second order


AXI_COAX = """\
schema_version: 1
name: ccoax_axi
geometry:
  space: 2d_axisymmetric
  regions: [dielectric]
  boundaries: [inner, outer, ends]
  source:
    primitive: rectangle
    origin: [1 mm, 0 m]
    size: [4 mm, 2 mm]
    sides: {{inner: xmin, outer: xmax, ends: [ymin, ymax]}}
mesh: {{max_size: 0.25 mm}}
materials:
  m: {{regions: dielectric, properties: {{relative_permittivity: {eps_r}}}}}
physics:
  es:
    type: electrostatics
    discretization: {{degree: 2}}
    boundary_conditions:
      - {{type: electric_potential, boundaries: inner, electric_potential: 5 V, terminal: core}}
      - {{type: ground, boundaries: outer}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""


def test_axisymmetric_coaxial(write_model: Callable[[str, str], Path], shared_dir: Path) -> None:
    result = _solve(
        write_model("ccoax_axi", AXI_COAX.format(eps_r=EPS_R)), shared_dir / "ccoax_axi"
    )
    exact = 2 * math.pi * EPS0 * EPS_R * 2e-3 / math.log(5.0)  # F, height 2 mm
    entry = _matrix(result)
    [[c11]] = entry["values"]
    print(f"axisymmetric coax P2: C {c11!r} F, exact {exact!r}, {c11 / exact - 1:.2e}")
    assert entry["unit"] == "F"
    assert c11 == pytest.approx(exact, rel=5e-6)


# -------------------------------------------------------------------- spheres
SPHERES = """\
schema_version: 1
name: cspheres
geometry:
  space: 2d_axisymmetric
  regions: [shell]
  boundaries: [inner, outer]
  source:
    primitive: annulus
    inner_radius: 1 mm
    outer_radius: 2 mm
    sides: {{inner: inner, outer: outer}}
mesh: {{max_size: 0.05 mm}}
materials:
  m: {{regions: shell, properties: {{relative_permittivity: {eps_r}}}}}
physics:
  es:
    type: electrostatics
    discretization: {{degree: 2}}
    boundary_conditions:
      - {{type: ground, boundaries: inner, terminal: inner}}
      - {{type: ground, boundaries: outer, terminal: outer}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""


def test_concentric_spheres(write_model: Callable[[str, str], Path], shared_dir: Path) -> None:
    result = _solve(write_model("cspheres", SPHERES.format(eps_r=EPS_R)), shared_dir / "cspheres")
    a, b = 1e-3, 2e-3
    c = 4 * math.pi * EPS0 * EPS_R * a * b / (b - a)
    entry = _matrix(result)
    print(f"spheres P2: C {entry['values']!r}, exact {c!r}")
    assert entry["unit"] == "F"
    _close(entry["values"], [[c, -c], [-c, c]], 1e-3)
    assert entry["ground_capacitance"] == pytest.approx([0, 0], abs=1e-10 * c)
    assert entry["two_terminal_capacitance"] == pytest.approx(c, rel=1e-3)


THREE_SPHERES = """\
schema_version: 1
name: {name}
geometry:
  space: 2d_axisymmetric
  regions: [first, metal, second]
  boundaries: [inner, outer]
  interfaces:
    metal_in: {{between: [first, metal]}}
    metal_out: {{between: [metal, second]}}
  source:
    primitive: disk
    inner_radius: 1 mm
    layers: {{first: 1 mm, metal: 0.5 mm, second: 1.5 mm}}
    sides: {{inner: inner, outer: outer}}
mesh: {{max_size: 0.06 mm}}
materials:
  d1: {{regions: first, properties: {{relative_permittivity: 2}}}}
  metal: {{regions: metal, properties: {{electrical_conductivity: 5.8e7 S/m}}}}
  d2: {{regions: second, properties: {{relative_permittivity: 3}}}}
physics:
  es:
    type: electrostatics
    regions: [first, second]
    discretization: {{degree: 2}}
    boundary_conditions:
      - {{type: electric_potential, boundaries: inner, electric_potential: 1 V, terminal: inner}}
      - {{type: {middle}, boundaries: [metal_in, metal_out]{middle_terminal}}}
      - {{type: ground, boundaries: outer, terminal: outer}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""
R1, R2, R3, R4 = 1e-3, 2e-3, 2.5e-3, 4e-3  # m: inner, metal (in, out), outer


def _shell(eps_r: float, a: float, b: float) -> float:
    return 4 * math.pi * EPS0 * eps_r * a * b / (b - a)


def test_three_concentric_conductors(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    text = THREE_SPHERES.format(name="cthree", middle="ground", middle_terminal=", terminal: mid")
    entry = _matrix(_solve(write_model("cthree", text), shared_dir / "cthree"))
    c1, c2 = _shell(2.0, R1, R2), _shell(3.0, R3, R4)
    expected = [[c1, -c1, 0.0], [-c1, c1 + c2, -c2], [0.0, -c2, c2]]
    print(f"three spheres P2: C {entry['values']!r}, exact {expected!r}")
    assert entry["rows"] == ["inner", "mid", "outer"]
    assert entry["terminals"]["mid"] == ["metal_in", "metal_out"]
    _close(entry["values"], expected, 2e-3)
    values = entry["values"]
    scale = max(abs(x) for row in values for x in row)
    assert values[0][2] == pytest.approx(0, abs=1e-12 * scale)  # shielded by the middle shell
    assert values[2][0] == pytest.approx(0, abs=1e-12 * scale)
    for row in values:  # the outer conductor encloses the others
        assert sum(row) == pytest.approx(0, abs=1e-10 * scale)
    assert "two_terminal_capacitance" not in entry


def test_floating_shell_between_two_terminals(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    text = THREE_SPHERES.format(name="cfloat", middle="floating_potential", middle_terminal="")
    entry = _matrix(_solve(write_model("cfloat", text), shared_dir / "cfloat"))
    c1, c2 = _shell(2.0, R1, R2), _shell(3.0, R3, R4)
    series = c1 * c2 / (c1 + c2)
    print(f"floating shell P2: C {entry['values']!r}, series {series!r}")
    assert entry["rows"] == ["inner", "outer"]
    _close(entry["values"], [[series, -series], [-series, series]], 2e-3)
    assert entry["two_terminal_capacitance"] == pytest.approx(series, rel=2e-3)


# --------------------------------------------------------------- two wires
WIRES = """\
schema_version: 1
name: {name}
geometry:
  space: 2d
  regions: [air]
  boundaries: [box, wire_1, wire_2]
  source:
    shapes:
      board: {{primitive: rectangle, size: [10 mm, 6 mm]}}
      left: {{primitive: disk, radius: 0.5 mm, center: [3.5 mm, 3 mm]}}
      right: {{primitive: disk, radius: 0.5 mm, center: [6.5 mm, 3 mm]}}
    regions:
      air: {{difference: [board, {{union: [left, right]}}]}}
    boundaries:
      box: [board.xmin, board.xmax, board.ymin, board.ymax]
      wire_1: [left.outer]
      wire_2: [right.outer]
mesh: {{max_size: 0.15 mm}}
materials:
  air: {{regions: air, properties: {{relative_permittivity: 1}}}}
physics:
  es:
    type: electrostatics
    discretization: {{degree: 2}}
    boundary_conditions:
      - {{type: electric_potential, boundaries: wire_1, electric_potential: 1 V, terminal: w1}}
      - {{type: ground, boundaries: wire_2, terminal: w2}}
      - {{type: ground, boundaries: box{box}}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""


def test_two_wires_in_a_grounded_box(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    two = _matrix(
        _solve(write_model("cwires2", WIRES.format(name="cwires2", box="")), shared_dir / "cw2")
    )
    [[c11, c12], [c21, c22]] = two["values"]
    print(f"two wires: C {two['values']!r}")
    assert two["unit"] == "F/m"
    assert c22 == pytest.approx(c11, rel=2e-3)  # mirror symmetry, up to the mesh
    assert c12 == pytest.approx(c21, rel=SYMMETRY)
    assert c12 < 0 < c11
    assert all(g > 0 for g in two["ground_capacitance"])  # to the box
    three = _matrix(
        _solve(
            write_model("cwires3", WIRES.format(name="cwires3", box=", terminal: box")),
            shared_dir / "cw3",
        )
    )
    values = three["values"]
    print(f"two wires and the box: C {values!r}")
    assert three["rows"] == ["w1", "w2", "box"]
    scale = max(abs(x) for row in values for x in row)
    for row in values:  # the box encloses the wires
        assert sum(row) == pytest.approx(0, abs=1e-10 * scale)
    _close([row[:2] for row in values[:2]], two["values"], 1e-12)  # same mesh, same block
    assert values[0][2] == pytest.approx(values[1][2], rel=2e-3)


# ------------------------------------------------------------------- refusal
def test_refused_with_a_permittivity_of_the_potential(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    reads_v = "relative_permittivity: {expression: '2 + electric_potential/1[V]'}}"
    text = LAYERS.format(name="cnonlinear", right="").replace("relative_permittivity: 2}", reads_v)
    report = run(write_model("cnonlinear", text), shared_dir / "cnonlinear")
    assert not report.ok
    assert "capacitance matrix" in " ".join(str(p) for p in report.problems)
