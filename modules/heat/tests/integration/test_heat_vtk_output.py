"""VTK output (ADR 0021): ``<stem>.pvd`` + ``.pvtu``/``.vtu``, for ParaView and FreeCAD FEM.

The model asks for it with ``output: {formats: [...]}``. The files are read
back with the standard library (dolfinx writes ASCII VTK XML): the collection
must list one parallel grid per instant written to XDMF, with the times in s,
each grid one ``.vtu`` piece per MPI process, and the pieces the field at the
mesh nodes. The wall's temperature is quadratic in x: P2 reproduces it, and
so does P1 at the nodes of a 1D mesh, so the values are checked against the
exact solution to round-off. Also run under ``mpirun -n 2``.
"""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

K = 14.9  # W/(m*K)
L = 0.1  # m
Q = 1.0e5  # W/m^3
C = 273.15
T0 = 20 + C  # K

WALL = """\
schema_version: 1
name: {name}
geometry:
  space: {space}
  regions: [wall]
  boundaries: [left, right]
  source: {source}
mesh: {{max_size: {size}}}
materials:
  steel:
    regions: wall
    properties:
      thermal_conductivity: {k} W/(m*K)
      density: {rho} kg/m^3
      heat_capacity: 1 J/(kg*K)
physics:
  heat:
    type: heat_transfer
    discretization: {{degree: {degree}}}
    boundary_conditions:
      - {{type: temperature, boundaries: [left, right], temperature: 20 degC}}
    sources:
      - {{type: heat_source, regions: wall, power_density: {q} W/m^3}}
    initial: {{temperature: 20 degC}}
studies:
  main: {{steps: [{step}]}}
output: {{formats: {formats}}}
"""

INTERVAL = "{primitive: interval, size: [10 cm], sides: {left: xmin, right: xmax}}"
BOX = "{primitive: box, size: [10 cm, 2 cm, 2 cm], sides: {left: xmin, right: xmax}}"


def wall(name: str, **values: object) -> str:
    fields: dict[str, object] = {
        "name": name,
        "space": "1d",
        "source": INTERVAL,
        "size": "1 cm",
        "k": K,
        "rho": 7900,
        "q": Q,
        "degree": 1,
        "step": "{type: stationary}",
        "formats": "[xdmf, vtk]",
    }
    fields.update(values)
    return WALL.format(**fields)


def exact(x: np.ndarray) -> np.ndarray:
    """Steady temperature of the wall, T0 + Q x (L - x) / (2 k), quadratic in x."""
    return T0 + Q * x * (L - x) / (2 * K)


def _processes() -> int:
    from mpi4py import MPI

    return int(MPI.COMM_WORLD.size)


def _array(element: ET.Element, name: str | None) -> np.ndarray:
    """An ASCII ``DataArray`` below ``element`` (the unnamed one if ``name`` is None)."""
    for array in element.iter("DataArray"):
        if array.get("Name") == name:
            assert array.get("format") == "ascii"
            return np.array((array.text or "").split(), dtype=np.float64)
    msg = f"no DataArray {name!r}"
    raise AssertionError(msg)


Instant = tuple[float, Path, list[Path], np.ndarray, np.ndarray]
"""An instant of a ``.pvd``: time (s), grid, pieces, points (n x 3, m) and values."""


def read_pvd(pvd: Path, field: str) -> list[Instant]:
    """Read a ``.pvd`` written by dolfinx: per instant its time, grid, pieces, points and values.

    Points (n x 3, m) and values come from every piece, ghost nodes included.
    """
    instants = []
    for dataset in ET.parse(pvd).getroot().iter("DataSet"):
        grid = pvd.parent / str(dataset.get("file"))
        root = ET.parse(grid).getroot()
        assert root.get("type") == "PUnstructuredGrid"
        names = [a.get("Name") for a in root.iter("PDataArray")]
        assert field in names
        pieces = [pvd.parent / str(p.get("Source")) for p in root.iter("Piece")]
        points, values = [], []
        for piece in pieces:
            data = ET.parse(piece).getroot()
            points.append(_array(next(data.iter("Points")), None).reshape(-1, 3))
            values.append(_array(next(data.iter("PointData")), field))
        instants.append(
            (
                float(str(dataset.get("timestep"))),
                grid,
                pieces,
                np.concatenate(points),
                np.concatenate(values),
            )
        )
    return instants


def _xdmf_times(xdmf: Path) -> list[float]:
    return [float(t) for t in re.findall(r'<Time Value="([^"]+)"', xdmf.read_text("utf-8"))]


def _vtk_files(out: Path, stem: str, instants: int) -> tuple[Path, ...]:
    files = [out / f"{stem}.pvd"]
    for k in range(instants):
        files.append(out / f"{stem}{k:06d}.pvtu")
        files.extend(out / f"{stem}_p{rank}_{k:06d}.vtu" for rank in range(_processes()))
    return tuple(files)


def test_stationary_writes_a_pvd_next_to_the_xdmf_file(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    # 3D, P2: the field is interpolated to the mesh nodes, where it is exact.
    model = wall("vtk_steady", space="3d", source=BOX, size="1 cm", degree=2)
    out = shared_dir / "out"
    report = run(write_model("vtk_steady", model), out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None

    xdmf = out / "main_heat.xdmf"
    vtk = _vtk_files(out, "main_heat", 1)
    expected = (xdmf, xdmf.with_suffix(".h5"), xdmf.with_suffix(".bp"), *vtk)
    if report.result.info.get("notes"):  # dolfinx without ADIOS2: no .bp folder
        expected = (xdmf, xdmf.with_suffix(".h5"), *vtk)
    expected += (out / "vtk_steady_names.npz",)
    assert report.result.files == expected
    assert all(f.exists() for f in report.result.files)
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["files"] == [str(f) for f in expected]

    [(time, grid, pieces, points, values)] = read_pvd(vtk[0], "temperature")
    assert time == 0.0 == _xdmf_times(xdmf)[0]
    assert grid == vtk[1]
    assert pieces == list(vtk[2:])
    assert points[:, 0].min() == pytest.approx(0.0, abs=1e-12)
    assert points[:, 0].max() == pytest.approx(L)
    np.testing.assert_allclose(values, exact(points[:, 0]), rtol=1e-10)
    [field] = report.result.fields
    assert values.max() <= field.maximum * (1 + 1e-12)


def test_transient_vtk_alone_has_the_xdmf_instants(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    # With rho c_p = 1 J/(m^3*K) the wall settles (time constant ~7e-5 s) well before 1 s.
    step = "{type: transient, span: {end: 1 s, step: 0.1 s}, output_every: 4}"
    model = wall("vtk_transient", rho=1, step=step, formats="vtk")
    out = shared_dir / "out"
    report = run(write_model("vtk_transient", model), out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None

    vtk = _vtk_files(out, "main_heat", 4)
    assert report.result.files == (*vtk, out / "vtk_transient_names.npz")  # no XDMF file
    assert not (out / "main_heat.xdmf").exists()
    assert all(f.is_file() for f in vtk)

    instants = read_pvd(vtk[0], "temperature")
    # The start, steps 4 and 8, and the last step (10): the instants XDMF would get.
    assert [t for t, *_ in instants] == pytest.approx([0.0, 0.4, 0.8, 1.0])
    _, _, _, points, first = instants[0]
    assert np.unique(np.round(points[:, 0], 12)).size == 11
    np.testing.assert_array_equal(first, T0)  # the initial condition
    for _, _, _, points, values in instants[1:]:
        # P1 Galerkin in 1D is exact at the nodes.
        np.testing.assert_allclose(values, exact(points[:, 0]), rtol=1e-10)


def test_vtk_holds_the_solution_and_vtk_reads_it(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    pv = pytest.importorskip("pyvista")
    from mpi4py import MPI

    step = "{type: transient, span: {end: 0.3 ms, step: 0.1 ms}}"
    model = wall("vtk_vs_xdmf", rho=1, step=step)
    out = shared_dir / "out"
    report = run(write_model("vtk_vs_xdmf", model), out)
    assert report.ok, [str(p) for p in report.problems]
    xdmf = out / "main_heat.xdmf"
    instants = read_pvd(out / "main_heat.pvd", "temperature")
    assert [t for t, *_ in instants] == pytest.approx(_xdmf_times(xdmf))
    _, _, _, points, values = instants[-1]
    if MPI.COMM_WORLD.rank != 0:
        return
    # PyVista (VTK) reads the collection as ParaView and FreeCAD do.
    reader = pv.get_reader(str(out / "main_heat.pvd"))
    assert reader.time_values == pytest.approx([t for t, *_ in instants])
    reader.set_active_time_value(reader.time_values[-1])
    grid = reader.read()[0]
    by_x = dict(zip(np.round(grid.points[:, 0], 12), grid.point_data["temperature"], strict=True))
    for x, value in zip(np.round(points[:, 0], 12), values, strict=True):
        assert by_x[x] == pytest.approx(value, rel=1e-14)
    # P1 values at the nodes are the solution itself: the same range as the summary.
    assert report.result is not None
    [field] = report.result.fields
    assert field.time == pytest.approx(3e-4)
    assert values.min() == pytest.approx(field.minimum, rel=1e-14)
    assert values.max() == pytest.approx(field.maximum, rel=1e-14)
    # Not settled yet: the values are between T0 and the steady ones.
    assert T0 < values.max() < exact(np.array([L / 2]))[0]
