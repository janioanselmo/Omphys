"""A layered ``interval`` primitive (ADR 0020, answer 6): mesh, interfaces and a steady wall.

- Three layers (10, 20 and 30 mm, ``max_size`` 2 mm): each region has the
  cells and the length of its layer, the mesh is conforming (one vertex more
  than cells) and an interface between consecutive layers is exactly one
  facet, a point at the junction, on every process; layers that do not touch
  are refused.
- ``omphys run`` on a two-layer wall (copper 10 mm, steel 20 mm) between
  fixed temperatures, without interfaces declared: perfect contact is the
  default, so the temperature is piecewise linear and P1 is exact at the
  nodes, the junction included.

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
import yaml

from omphys.application.ports.simulation import MeshedGeometry, SimulationError
from omphys.infrastructure.gmsh.mesher import GmshMesher
from omphys.interfaces.api import run, validate

pytestmark = pytest.mark.integration

MESH_MODEL = """\
schema_version: 1
name: {name}
geometry:
  space: 1d
  regions: [copper, steel, brick]
  boundaries: [hot, cold]
  interfaces:
{interfaces}
  source:
    primitive: interval
    origin: [5 mm]
    layers: {{copper: 10 mm, steel: 20 mm, brick: 30 mm}}
    sides: {{hot: xmin, cold: xmax}}
mesh: {{max_size: 2 mm}}
materials:
  m: {{regions: [copper, steel, brick], properties: {{thermal_conductivity: 1 W/(m*K)}}}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: [hot], temperature: 300 K}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""


def _mesh(write_model: Callable[[str, str], Path], name: str, interfaces: str) -> MeshedGeometry:
    text = MESH_MODEL.format(name=name, interfaces="    " + interfaces.replace("\n", "\n    "))
    path = write_model(name, text)
    report = validate(path)
    assert report.model is not None, [str(p) for p in report.problems]
    source = yaml.safe_load(path.read_text(encoding="utf-8"))["geometry"]["source"]
    return GmshMesher().mesh(report.model, source, path.parent)


def _region(meshed: MeshedGeometry, name: str) -> tuple[int, float, float, float]:
    """Cells, total length (m) and extent (m) of a region, over all processes."""
    import numpy as np
    from mpi4py import MPI

    data = meshed.handle
    mesh, comm = data.mesh, data.mesh.comm
    owned = mesh.topology.index_map(1).size_local
    cells = data.cell_tags.find(meshed.region_tags[name])
    cells = cells[cells < owned]
    x = mesh.geometry.x[mesh.geometry.dofmaps[0][cells]][:, :, 0]
    length = comm.allreduce(float(np.abs(x[:, 1] - x[:, 0]).sum()), op=MPI.SUM)
    low = comm.allreduce(float(x.min()) if x.size else np.inf, op=MPI.MIN)
    high = comm.allreduce(float(x.max()) if x.size else -np.inf, op=MPI.MAX)
    return comm.allreduce(int(cells.size), op=MPI.SUM), length, low, high


def _points(meshed: MeshedGeometry, tag: int) -> list[float]:
    """x (m) of the facets (points) tagged ``tag`` and owned, gathered from every process."""
    from dolfinx.mesh import entities_to_geometry

    data = meshed.handle
    mesh = data.mesh
    owned = mesh.topology.index_map(0).size_local
    facets = data.facet_tags.find(tag)
    facets = facets[facets < owned]
    nodes = entities_to_geometry(mesh, 0, facets).reshape(-1)
    mine = [float(x) for x in mesh.geometry.x[nodes, 0]]
    return sorted(x for local in mesh.comm.allgather(mine) for x in local)


def test_layers_become_regions_and_interfaces(write_model: Callable[[str, str], Path]) -> None:
    meshed = _mesh(
        write_model,
        "layers_mesh",
        "copper_steel: {between: [copper, steel]}\nsteel_brick: {between: [brick, steel]}",
    )
    assert meshed.cells == 5 + 10 + 15
    assert meshed.vertices == meshed.cells + 1  # conforming: the layers share their ends
    expected = {
        "copper": (5, 0.005, 0.015),
        "steel": (10, 0.015, 0.035),
        "brick": (15, 0.035, 0.065),
    }
    for name, (cells, start, end) in expected.items():
        count, length, low, high = _region(meshed, name)
        assert count == cells
        assert length == pytest.approx(end - start, rel=1e-12)
        assert (low, high) == (pytest.approx(start, abs=1e-15), pytest.approx(end, abs=1e-15))
    for name, x in (("copper_steel", 0.015), ("steel_brick", 0.035)):
        tag = meshed.interface_tags[name]
        assert tag not in meshed.boundary_tags.values()
        assert meshed.report["interfaces"][name]["facets"] == 1
        assert _points(meshed, tag) == [pytest.approx(x, abs=1e-15)]
    assert meshed.report["interfaces"]["steel_brick"]["between"] == ["brick", "steel"]
    assert _points(meshed, meshed.boundary_tags["hot"]) == [pytest.approx(0.005, abs=1e-15)]
    assert _points(meshed, meshed.boundary_tags["cold"]) == [pytest.approx(0.065, abs=1e-15)]


def test_layers_that_do_not_touch_have_no_interface(
    write_model: Callable[[str, str], Path],
) -> None:
    with pytest.raises(SimulationError, match="interface gap: no facet between copper and brick"):
        _mesh(write_model, "layers_gap", "gap: {between: [copper, brick]}")


WALL = """\
schema_version: 1
name: layered_wall
geometry:
  space: 1d
  regions: [copper, steel]
  boundaries: [hot, cold]
  source:
    primitive: interval
    layers: {copper: 10 mm, steel: 20 mm}
    sides: {hot: xmin, cold: xmax}
mesh: {max_size: 2.5 mm}
materials:
  copper: {regions: copper, properties: {thermal_conductivity: 400 W/(m*K)}}
  steel: {regions: steel, properties: {thermal_conductivity: 16 W/(m*K)}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: hot, temperature: 400 K}
      - {type: temperature, boundaries: cold, temperature: 300 K}
studies:
  steady: {steps: [{type: stationary}]}
probes:
  junction: {point: [10 mm]}
  across: {line: {from: [0 mm], to: [30 mm], points: 31}}
"""

K_COPPER, K_STEEL = 400.0, 16.0  # W/(m*K)
D_COPPER, D_STEEL = 0.010, 0.020  # m
T_HOT, T_COLD = 400.0, 300.0  # K
FLUX = (T_HOT - T_COLD) / (D_COPPER / K_COPPER + D_STEEL / K_STEEL)  # W/m^2
T_JUNCTION = T_HOT - FLUX * D_COPPER / K_COPPER  # 398.0392... K


def _exact(x: float) -> float:
    """Piecewise-linear temperature (K) of the wall in perfect contact, at x (m)."""
    if x <= D_COPPER:
        return T_HOT - FLUX * x / K_COPPER
    return T_JUNCTION - FLUX * (x - D_COPPER) / K_STEEL


def test_two_layer_wall_in_perfect_contact(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    report = run(write_model("layered_wall", WALL), shared_dir / "out")
    assert report.ok, [str(p) for p in report.problems]
    [field] = report.result.fields if report.result else []
    assert field.maximum == pytest.approx(T_HOT, rel=1e-12)
    assert field.minimum == pytest.approx(T_COLD, rel=1e-12)
    probes = {entry["probe"]: entry for entry in report.manifest["probes"]}
    assert probes["junction"]["value"] == pytest.approx(T_JUNCTION, abs=1e-9)
    assert pytest.approx(398.0392156862745, rel=1e-15) == T_JUNCTION
    # P1 is exact on each linear piece, so between nodes too.
    across = probes["across"]
    assert across["points"] == 31
    assert (across["min"], across["max"]) == (pytest.approx(T_COLD), pytest.approx(T_HOT))
    csv_rows = _rows(shared_dir / "out" / "steady_heat_probes.csv")
    line = [row for row in csv_rows if row["probe"] == "across"]
    assert len(line) == 31
    for row in line:
        x = float(row["x [m]"])
        assert float(row["temperature [K]"]) == pytest.approx(_exact(x), abs=1e-9)


def _rows(path: Path) -> list[dict[str, str]]:
    """Read a probe CSV file on rank 0 and give its rows to every process."""
    import csv

    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    rows = None
    if comm.rank == 0:
        with path.open(encoding="utf-8", newline="") as stream:
            rows = list(csv.DictReader(stream))
    result: list[dict[str, str]] = comm.bcast(rows, root=0)
    return result
