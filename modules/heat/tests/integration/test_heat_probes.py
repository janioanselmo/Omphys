"""Probes (ADR 0019): the temperature sampled at points and along lines.

Checks, also run under ``mpirun -n 2`` (points on the boundary between two
partitions must be counted once):

- Wall with a uniform source between two faces at the same temperature, in
  1D, 2D and 3D, P2 and P3: T = T_0 + Q x (L - x) / (2 k) is in the element
  space, so the values at the probes equal it to round-off, also at points
  on the outer faces and at mesh nodes.
- Solid cylinder with a source (2d_axisymmetric, P2):
  T = T_s + Q (R^2 - r^2) / (4 k) along a radius, from the axis to the skin.
- Transient: the CSV has the instants of the XDMF file (start, every
  ``output_every`` steps and the end); it starts at the initial temperature,
  and its last values are those of the manifest.
- A point outside the mesh stops the run before solving, naming the probe.
"""

from __future__ import annotations

import csv
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

K = 14.9  # W/(m*K)
L = 0.1  # m
Q = 1.0e5  # W/m^3
T_0 = 293.15  # K

WALL = """\
schema_version: 1
name: {name}
geometry:
  space: {space}
  regions: [wall]
  boundaries: [left, right]
  source:
    primitive: {primitive}
    size: {size}
    sides: {{left: xmin, right: xmax}}
mesh: {{max_size: 2 cm}}
materials:
  steel:
    regions: wall
    properties:
      thermal_conductivity: {k} W/(m*K)
      density: 7800 kg/m^3
      heat_capacity: 500 J/(kg*K)
physics:
  heat:
    type: heat_transfer
    discretization: {{degree: {degree}}}
    boundary_conditions:
      - {{type: temperature, boundaries: [left, right], temperature: {t0} K}}
    sources: [{{type: heat_source, power_density: {q} W/m^3}}]
    initial: {{temperature: {t0} K}}
studies:
  main: {{steps: [{step}]}}
probes:
{probes}
"""

GEOMETRIES = {  # primitive, size, coordinates of the probes after x (mm)
    "1d": ("interval", "[10 cm]", ""),
    "2d": ("rectangle", "[10 cm, 4 cm]", ", 20 mm"),
    "3d": ("box", "[10 cm, 4 cm, 4 cm]", ", 20 mm, 13 mm"),
}


def _wall(
    name: str,
    space: str,
    probes: list[str],
    degree: int = 2,
    step: str = "{type: stationary}",
) -> str:
    primitive, size, _ = GEOMETRIES[space]
    return WALL.format(
        name=name,
        space=space,
        primitive=primitive,
        size=size,
        k=K,
        degree=degree,
        t0=T_0,
        q=Q,
        step=step,
        probes="\n".join(f"  {p}" for p in probes),
    )


def _exact(x: float) -> float:
    return T_0 + Q * x * (L - x) / (2 * K)


def _rows(path: Path) -> list[dict[str, str]]:
    """Read a probe CSV file on rank 0 and give its rows to every process."""
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    rows = None
    if comm.rank == 0:
        with path.open(encoding="utf-8", newline="") as stream:
            rows = list(csv.DictReader(stream))
    result: list[dict[str, str]] = comm.bcast(rows, root=0)
    return result


def _run(path: Path, out: Path) -> Any:
    report = run(path, out)
    assert report.ok, [str(p) for p in report.problems]
    return report


@pytest.mark.parametrize("degree", [2, 3])
@pytest.mark.parametrize("space", ["1d", "2d", "3d"])
def test_wall_with_source_at_points_and_lines(
    space: str, degree: int, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    rest = GEOMETRIES[space][2]
    probes = [
        f"middle: {{point: [50 mm{rest}]}}",
        f"off_node: {{point: [37.3 mm{rest}]}}",
        f"face: {{point: [0 mm{rest}]}}",
        f"across: {{line: {{from: [0 mm{rest}], to: [100 mm{rest}], points: 21}}}}",
    ]
    name = f"probes_{space}_p{degree}"
    out = shared_dir / name
    report = _run(write_model(name, _wall(name, space, probes, degree)), out)
    csv_file = out / "main_heat_probes.csv"
    assert csv_file in report.result.files
    rows = _rows(csv_file)
    coordinates = ["x [m]", "y [m]", "z [m]"][: int(space[0])]
    assert list(rows[0]) == ["time [s]", "probe", "index", *coordinates, "temperature [K]"]
    assert len(rows) == 3 + 21  # each point once, also in parallel
    for row in rows:
        x = float(row["x [m]"])
        assert float(row["temperature [K]"]) == pytest.approx(_exact(x), abs=1e-8)
        assert float(row["time [s]"]) == 0.0
    line = [r for r in rows if r["probe"] == "across"]
    assert [int(r["index"]) for r in line] == list(range(21))
    assert [float(r["x [m]"]) for r in line] == pytest.approx([k * 0.005 for k in range(21)])
    entries = {e["probe"]: e for e in report.manifest["probes"]}
    assert entries["middle"]["value"] == pytest.approx(_exact(0.05), abs=1e-8)
    assert entries["middle"]["kind"] == "point"
    assert entries["middle"]["unit"] == "K"
    assert entries["middle"]["point"][0] == pytest.approx(0.05)
    assert "time" not in entries["middle"]
    assert entries["across"]["points"] == 21
    assert entries["across"]["min"] == pytest.approx(T_0, abs=1e-8)
    assert entries["across"]["max"] == pytest.approx(_exact(0.05), abs=1e-8)
    assert entries["across"]["from"][0] == 0.0
    assert entries["across"]["to"][0] == pytest.approx(0.1)


CYLINDER = """\
schema_version: 1
name: probes_axi
geometry:
  space: 2d_axisymmetric
  regions: [rod]
  boundaries: [skin]
  source:
    primitive: rectangle
    size: [{radius} m, 0.1 m]
    sides: {{skin: xmax}}
mesh: {{max_size: 5 mm}}
materials:
  m: {{regions: rod, properties: {{thermal_conductivity: {k} W/(m*K)}}}}
physics:
  heat:
    type: heat_transfer
    discretization: {{degree: 2}}
    boundary_conditions:
      - {{type: temperature, boundaries: skin, temperature: {t0} K}}
    sources: [{{type: heat_source, power_density: {q} W/m^3}}]
studies:
  main: {{steps: [{{type: stationary}}]}}
probes:
  radius: {{line: {{from: [0 m, 0.05 m], to: [{radius} m, 0.05 m], points: 11}}}}
  axis: {{point: [0 mm, 30 mm]}}
"""


def test_axisymmetric_cylinder(write_model: Callable[[str, str], Path], shared_dir: Path) -> None:
    radius = 0.02
    model = CYLINDER.format(radius=radius, k=K, t0=T_0, q=Q)
    out = shared_dir / "axi"
    report = _run(write_model("probes_axi", model), out)
    rows = _rows(out / "main_heat_probes.csv")
    assert list(rows[0])[3:] == ["r [m]", "z [m]", "temperature [K]"]
    assert len(rows) == 12
    for row in rows:
        r = float(row["r [m]"])
        expected = T_0 + Q * (radius**2 - r**2) / (4 * K)
        assert float(row["temperature [K]"]) == pytest.approx(expected, abs=1e-8)
    (axis,) = [e for e in report.manifest["probes"] if e["probe"] == "axis"]
    assert axis["value"] == pytest.approx(T_0 + Q * radius**2 / (4 * K), abs=1e-8)


def test_transient_instants(write_model: Callable[[str, str], Path], shared_dir: Path) -> None:
    step = "{type: transient, span: {end: 10 s, step: 1 s}, output_every: 3}"
    probes = [
        "middle: {point: [50 mm, 20 mm]}",
        "across: {line: {from: [0 cm, 2 cm], to: [10 cm, 2 cm], points: 5}}",
    ]
    out = shared_dir / "transient"
    report = _run(
        write_model("probes_transient", _wall("probes_transient", "2d", probes, 1, step)), out
    )
    rows = _rows(out / "main_heat_probes.csv")
    times = sorted({float(r["time [s]"]) for r in rows})
    assert times == pytest.approx([0.0, 3.0, 6.0, 9.0, 10.0])
    assert len(rows) == 5 * 6
    first = [float(r["temperature [K]"]) for r in rows if float(r["time [s]"]) == 0.0]
    assert first == pytest.approx([T_0] * 6)
    last = {
        (r["probe"], int(r["index"])): float(r["temperature [K]"])
        for r in rows
        if float(r["time [s]"]) == 10.0
    }
    assert last[("middle", 0)] > T_0
    entries = {e["probe"]: e for e in report.manifest["probes"]}
    assert entries["middle"]["time"] == 10.0
    assert entries["middle"]["value"] == last[("middle", 0)]
    across = [v for (name, _), v in last.items() if name == "across"]
    assert entries["across"]["min"] == min(across)
    assert entries["across"]["max"] == max(across)
    (summary,) = [p for p in report.result.probes if p.probe == "middle"]
    assert (summary.study, summary.step, summary.physics, summary.field) == (
        "main",
        1,
        "heat",
        "temperature",
    )


def test_point_outside_the_mesh(write_model: Callable[[str, str], Path], shared_dir: Path) -> None:
    probes = ["inside: {point: [5 cm, 2 cm]}", "far: {point: [20 cm, 2 cm]}"]
    report = run(
        write_model("probes_outside", _wall("probes_outside", "2d", probes)), shared_dir / "o"
    )
    assert not report.ok
    assert report.result is None
    (problem,) = report.problems
    assert "probe far" in str(problem)
    assert "outside the mesh" in str(problem)
    assert "inside" not in str(problem).replace("inside or on", "")
