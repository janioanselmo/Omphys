"""Heat on second-order (curved) cells, ``mesh.geometric_order: 2``, on a disc and a sphere.

The exact temperature of a disc or ball of radius R = 1 m with the source
``q = 4 (d + 2) k A r^2 / R^4`` and its surface at T_0 is ``T_0 + A (1 - r^4 / R^4)``
(d = 2, 3). The surface condition is applied where the mesh has its surface, so
straight cells carry the error of the polygon, O(h^2), whatever the degree of
the field; curved ones recover the orders of P2: 3 in L2 and 2 in H1.

Also here, each on curved cells: a physics on part of the regions (its
sub-mesh), contact between two regions with a jump (one sub-mesh per group), probes
between a chord and its arc and next to a curved interface, the XDMF, VTX and VTK
files, SUPG's cell size and the refusal of surface-to-surface
radiation (``omphys verify`` is with the ``pde`` module's tests).

Each check also holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import csv
import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.infrastructure.fenicsx.backend import FenicsxSolverBackend
from omphys.infrastructure.gmsh.mesher import GmshMesher
from omphys.interfaces.api import run, validate

pytestmark = pytest.mark.integration

T_0, A = 300.0, 100.0

BALL = """\
schema_version: 1
name: ball
geometry:
  space: {dim}d
  regions: [ball]
  boundaries: [skin]
  source: {{primitive: {primitive}, radius: 1 m, sides: {{skin: outer}}}}
mesh: {{max_size: {h} m, geometric_order: {order}}}
materials:
  steel: {{regions: ball, properties: {{thermal_conductivity: 10 W/(m*K)}}}}
physics:
  heat:
    type: heat_transfer
    discretization: {{degree: {degree}}}
    boundary_conditions:
      - {{type: temperature, boundaries: skin, temperature: 300 K}}
    sources:
      - {{type: heat_source, regions: ball, power_density: {{expression: "{source}"}}}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""


def _ball(dim: int, h: float, order: int, degree: int = 2) -> str:
    squares = " + ".join(f"({c}/1[m])^2" for c in "xyz"[:dim])
    return BALL.format(
        dim=dim,
        primitive="disk" if dim == 2 else "sphere",
        h=h,
        order=order,
        degree=degree,
        source=f"{4 * (dim + 2) * 10 * A}[W/m^3] * ({squares})",
    )


def _errors(path: Path, out: Path) -> tuple[float, float, float]:
    """L2 and H1 errors of the temperature, and the mean cell size ``N^(-1/d)``."""
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    report = validate(path)
    assert report.model is not None and report.document is not None, report.problems
    model = report.model
    mesh = GmshMesher().mesh(model, report.document.geometry.source, path.parent)
    states: dict[str, Any] = {}
    FenicsxSolverBackend()._solve_one(
        model, mesh, model.physics[0], model.studies[0].steps[0], out, "main_heat", states
    )
    u = states["heat"]
    domain = u.function_space.mesh
    x = ufl.SpatialCoordinate(domain)
    difference = u - (T_0 + A * (1 - ufl.dot(x, x) ** 2))
    dx = ufl.dx(domain=domain, metadata={"quadrature_degree": 10})

    def norm(integrand: Any) -> float:
        local = fem.assemble_scalar(fem.form(integrand * dx))
        return math.sqrt(domain.comm.allreduce(local, op=MPI.SUM))

    return (
        norm(difference**2),
        norm(ufl.inner(ufl.grad(difference), ufl.grad(difference))),
        mesh.cells ** (-1 / domain.topology.dim),
    )


def _rates(
    dim: int, order: int, sizes: tuple[float, float], write: Callable[[str, str], Path], out: Path
) -> tuple[float, float]:
    """Orders of convergence in L2 and H1 between two meshes."""
    found = [
        _errors(write(f"ball_{dim}d_{order}_{i}", _ball(dim, h, order)), out)
        for i, h in enumerate(sizes)
    ]
    (l2, h1, h), (fine_l2, fine_h1, fine_h) = found
    span = math.log(h / fine_h)
    return math.log(l2 / fine_l2) / span, math.log(h1 / fine_h1) / span


@pytest.mark.parametrize(("dim", "sizes"), [(2, (0.1, 0.05)), (3, (0.25, 0.125))])
def test_curved_cells_recover_the_orders_of_p2(
    dim: int, sizes: tuple[float, float], write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    l2, h1 = _rates(dim, 2, sizes, write_model, shared_dir)
    straight_l2, straight_h1 = _rates(dim, 1, sizes, write_model, shared_dir)
    assert l2 > 2.8
    assert h1 > 1.85
    assert straight_l2 < 2.3
    assert straight_h1 < 1.75


ROD, K_ROD, K_SHELL, Q, R_C = 0.5, 10.0, 2.0, 1000.0, 0.05

DISCS = """\
schema_version: 1
name: {name}
geometry:
  space: 2d
  regions: [rod, shell]
  boundaries: [skin]
  interfaces: {{joint: {{between: [rod, shell]}}}}
  source:
    shapes:
      large: {{primitive: disk, radius: 1 m}}
      small: {{primitive: disk, radius: 0.5 m}}
    regions: {{rod: small, shell: {{difference: [large, small]}}}}
    boundaries: {{skin: large.outer}}
mesh: {{max_size: 0.1 m, geometric_order: 2}}
materials:
  a: {{regions: rod, properties: {{thermal_conductivity: 10 W/(m*K)}}}}
  b: {{regions: shell, properties: {{thermal_conductivity: 2 W/(m*K)}}}}
physics:
  heat:
    type: heat_transfer
{regions}    discretization: {{degree: {degree}}}
    boundary_conditions:
{conditions}
    sources:
      - {{type: heat_source, regions: rod, power_density: 1000 W/m^3}}
studies:
  main: {{steps: [{{type: stationary}}]}}
output: {{formats: [xdmf, vtk]}}
probes:
  inner: {{line: {{from: [0.499 m, 0 m], to: [{cx} m, {cy} m], points: 41}}}}
{probes}"""


def _arc(radius: float, count: int = 48) -> str:
    """Point probes on a circle: its points lie on both sides of the chords of the cells."""
    lines = []
    for k in range(count):
        angle = 2 * math.pi * (k + 0.37) / count
        x, y = radius * math.cos(angle), radius * math.sin(angle)
        lines.append(f"  p{round(1e4 * radius)}_{k}: {{point: [{x!r} m, {y!r} m]}}\n")
    return "".join(lines)


def _discs(name: str, degree: int, conditions: list[str], radii: list[float], own: str) -> str:
    return DISCS.format(
        name=name,
        degree=degree,
        regions=f"    regions: {own}\n" if own else "",
        conditions="\n".join(f"      - {{{c}}}" for c in conditions),
        probes="".join(_arc(r) for r in radii),
        cx=0.499 * math.cos(2.0),
        cy=0.499 * math.sin(2.0),
    )


def _two_discs(r: float) -> float:
    """Exact temperature of the heated rod in the shell, with a contact resistance between."""
    if r > ROD:
        return T_0 + Q * ROD**2 / (2 * K_SHELL) * math.log(1 / r)
    face = T_0 + Q * ROD**2 / (2 * K_SHELL) * math.log(1 / ROD) + R_C * Q * ROD / 2
    return face + Q * (ROD**2 - r**2) / (4 * K_ROD)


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
def test_contact_on_a_curved_interface_with_probes_and_output(
    degree: int, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    conditions = [
        "type: temperature, boundaries: skin, temperature: 300 K",
        "type: thermal_contact, boundaries: joint, contact_resistance: 0.05 m^2*K/W",
    ]
    # The chords of 0.1 m cells pass up to 2.5e-3 m inside the arc: every radius within
    # that of an arc has points that the straight cell of their vertices leaves out.
    radii = [0.499, 0.501, 0.9995]
    name = f"discs_{degree}"
    out = shared_dir / name
    text = _discs(name, degree, conditions, radii, "")
    report = _run(write_model(name, text), out)
    rows = _rows(out / "main_heat_probes.csv")
    assert len(rows) == 41 + 3 * 48
    for row in rows:
        r = math.hypot(float(row["x [m]"]), float(row["y [m]"]))
        assert float(row["temperature [K]"]) == pytest.approx(_two_discs(r), abs=1.5e-2), row
    # The jump, 12.5 K, would show at once if a point had the value of the other side.
    assert report.manifest["geometry"]["interfaces"]["joint"]["length_m"] == pytest.approx(
        math.pi,
        rel=5e-6,  # the polygon: 2e-3
    )
    files = {p.name for p in report.result.files}
    assert {"main_heat_rod.xdmf", "main_heat_shell.xdmf", "main_heat.pvd"} <= files
    assert ("main_heat_rod.bp" in files) == (degree == 3)  # P2 is lossless in XDMF here
    points, values = _vtk(out, "main_heat")
    assert len(points)
    for (x, y, _), value in zip(points, values, strict=True):
        r = math.hypot(x, y)
        if abs(r - ROD) > 1e-3:  # on the interface the side is not in the coordinates
            assert value == pytest.approx(_two_discs(r), abs=1.5e-2)


def _vtk(out: Path, stem: str) -> tuple[list[tuple[float, ...]], list[float]]:
    """Points and values of the last ``.vtu`` piece of this process (ASCII XML)."""
    import xml.etree.ElementTree as ET

    from mpi4py import MPI

    MPI.COMM_WORLD.barrier()
    piece = sorted(out.glob(f"{stem}_p{MPI.COMM_WORLD.rank}_*.vtu"))[-1]
    root = ET.parse(piece).getroot()
    flat = [float(v) for v in (root.find(".//Points/DataArray").text or "").split()]  # type: ignore[union-attr]
    field = root.find(".//PointData/DataArray[@Name='temperature']")
    values = [float(v) for v in (field.text or "").split()]  # type: ignore[union-attr]
    points = [tuple(flat[i : i + 3]) for i in range(0, len(flat), 3)]
    return points, values


def test_physics_on_a_curved_region_only(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """A sub-mesh keeps the curved cells: the rod alone, its face held at 300 K."""
    conditions = ["type: temperature, boundaries: joint, temperature: 300 K"]
    text = _discs("rod_only", 2, conditions, [0.499, 0.501], "rod")
    out = shared_dir / "rod_only"
    _run(write_model("rod_only", text), out)
    inside = 0
    for row in _rows(out / "main_heat_probes.csv"):
        r = math.hypot(float(row["x [m]"]), float(row["y [m]"]))
        if r > ROD:
            assert row["temperature [K]"] == ""  # outside the sub-mesh
            continue
        inside += 1
        exact = T_0 + Q * (ROD**2 - r**2) / (4 * K_ROD)
        assert float(row["temperature [K]"]) == pytest.approx(exact, abs=1e-3)
    assert inside == 41 + 48


@pytest.mark.parametrize("degree", [1, 2])
def test_xdmf_holds_the_field_at_the_nodes_of_the_curved_mesh(
    degree: int, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    from mpi4py import MPI

    name = f"written_{degree}"
    out = shared_dir / name
    _run(write_model(name, _ball(2, 0.1, 2, degree)), out)
    if MPI.COMM_WORLD.rank != 0:
        return
    pytest.importorskip("vtk")  # the conda-forge build, with the Xdmf3 reader
    from vtk import vtkXdmf3Reader  # type: ignore[import-untyped]
    from vtk.util.numpy_support import vtk_to_numpy  # type: ignore[import-untyped]

    reader = vtkXdmf3Reader()
    reader.SetFileName(str(out / "main_heat.xdmf"))
    reader.UpdateInformation()
    for i in range(reader.GetNumberOfGrids()):
        reader.SetGridStatus(reader.GetGridName(i), 1)
    reader.UpdateTimeStep(0.0)
    grid = reader.GetOutputDataObject(0)
    while grid.IsA("vtkMultiBlockDataSet"):
        grid = grid.GetBlock(0)
    assert grid.GetCellType(0) == 22  # VTK_QUADRATIC_TRIANGLE
    points = vtk_to_numpy(grid.GetPoints().GetData())
    values = vtk_to_numpy(grid.GetPointData().GetArray("temperature")).ravel()
    assert len(points) == len(values)
    r2 = (points[:, :2] ** 2).sum(axis=1)
    assert abs(values - (T_0 + A * (1 - r2**2))).max() < (2.0 if degree == 1 else 0.02)


ADVECTION = """\
schema_version: 1
name: {name}
geometry:
  space: 2d
  regions: [disc]
  boundaries: [skin]
  source: {{primitive: disk, radius: 1 m, sides: {{skin: outer}}}}
mesh: {{max_size: {h} m, geometric_order: 2}}
materials:
  water:
    regions: disc
    properties: {{thermal_conductivity: 1 W/(m*K), density: 1 kg/m^3, heat_capacity: 1 J/(kg*K)}}
physics:
  heat:
    type: heat_transfer
    discretization: {{degree: 2}}
    boundary_conditions:
      - {{type: temperature, boundaries: skin, temperature: 300 K}}
    sources:
      - {{type: advection, regions: disc, velocity_x: 200 m/s, velocity_y: 0 m/s}}
      - {{type: heat_source, regions: disc, power_density: 200 W/m^3}}
studies:
  main: {{steps: [{{type: stationary}}]}}
probes:
  middle: {{point: [0 m, 0 m]}}
"""


def test_supg_has_a_cell_size_on_curved_cells(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """At a high Peclet number the middle is at 300 K + q x_in / (rho c u), here 301 K."""
    report = _run(write_model("wind", ADVECTION.format(name="wind", h=0.1)), shared_dir / "wind")
    [row] = _rows(shared_dir / "wind" / "main_heat_probes.csv")
    assert float(row["temperature [K]"]) == pytest.approx(301.0, abs=0.02)
    assert report.result.fields[0].minimum > 299.9


def test_surface_to_surface_radiation_is_refused(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    text = _ball(2, 0.2, 2).replace(
        "    sources:",
        "      - {type: surface_to_surface, boundaries: skin, emissivity: 0.8}\n    sources:",
    )
    report = run(write_model("oven", text), shared_dir / "oven")
    assert not report.ok
    assert "straight cells (mesh.geometric_order: 1)" in " ".join(map(str, report.problems))
