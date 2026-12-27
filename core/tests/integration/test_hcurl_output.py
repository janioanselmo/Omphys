"""Files, probes and ranges of a field in H(curl) or H(div), whose components jump.

- XDMF and VTK, read back, hold the field at the cell centres and at each cell's own nodes,
  exactly on straight cells, with the jump of the normal component between two regions.
- The VTX file is given the same copy. (No reader of it is installed here.)
- On curved cells the copy converges faster than the field itself, and a note says that it is
  not exact; the probes read the field itself.
- A run writes, samples and summarises a derived field of a Nédélec space.
- Lagrange fields take no copy.

Each check also holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import csv
import math
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from omphys.domain.geometry import Space
from omphys.domain.results import OutputFormat, PointProbe
from omphys.domain.shared import Identifier, Quantity
from omphys.infrastructure.fenicsx.output import FieldOutput, broken_copy, value_range
from omphys.infrastructure.fenicsx.probes import ProbePoints

pytestmark = pytest.mark.integration

pytest.importorskip("dolfinx")

BOTH = (OutputFormat.XDMF, OutputFormat.VTK)


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    """A folder seen by every MPI process (rank 0's ``tmp_path``)."""
    from mpi4py import MPI

    return Path(MPI.COMM_WORLD.bcast(str(tmp_path), root=0))


def _exact(x: Any) -> Any:
    """A field of the lowest Nédélec space on each side of x = 1/2, where only E_x jumps."""
    left = np.where(x[0] < 0.5, 3.0, 1.0)
    return np.stack((left, 1.0 + x[2], 2.0 - x[1]))


def _field(degree: int, family: str = "N1curl") -> Any:
    """The field above on a cube of four cells per side, so x = 1/2 is a plane of facets."""
    from dolfinx import fem, mesh
    from mpi4py import MPI

    cube = mesh.create_unit_cube(MPI.COMM_WORLD, 4, 4, 4)
    function = fem.Function(fem.functionspace(cube, (family, degree)), name="E")
    imap = cube.topology.index_map(3)
    cells = np.arange(imap.size_local + imap.num_ghosts, dtype=np.int32)
    left = mesh.compute_midpoints(cube, 3, cells)[:, 0] < 0.5
    for side, value in ((left, 3.0), (~left, 1.0)):

        def on_side(x: Any, value: float = value) -> Any:
            return np.stack((np.full(x.shape[1], value), 1.0 + x[2], 2.0 - x[1]))

        function.interpolate(on_side, cells0=cells[side])
    function.x.scatter_forward()
    return function


def _vtk_pieces(files: tuple[Path, ...]) -> list[Any]:
    """The grids of the ``.vtu`` files, read back."""
    pv = pytest.importorskip("pyvista")
    return [pv.read(file) for file in files if file.suffix == ".vtu"]


def _xdmf_grid(file: Path) -> Any:
    """The grid of the first instant of an XDMF file, read back."""
    pv = pytest.importorskip("pyvista")
    reader_module = pytest.importorskip("vtkmodules.vtkIOXdmf3")
    reader = reader_module.vtkXdmf3Reader()
    reader.SetFileName(str(file))
    reader.UpdateInformation()
    reader.UpdateTimeStep(0.0)
    # Copied: the arrays belong to the reader.
    return pv.wrap(reader.GetOutputDataObject(0)).copy()


@pytest.mark.parametrize("degree", [1, 2])
def test_files_hold_the_field_with_its_jump(folder: Path, degree: int) -> None:
    from mpi4py import MPI

    field = _field(degree)
    with FieldOutput(folder, "field", field.function_space, "E", BOTH) as output:
        output.write(field)
    assert output.note is None  # exact
    MPI.COMM_WORLD.barrier()
    assert all(file.exists() for file in output.files)
    assert folder / "field.bp" in output.files  # XDMF alone loses what varies in a cell

    grid = _xdmf_grid(folder / "field.xdmf")
    centres = grid.cell_centers().points
    np.testing.assert_allclose(grid.cell_data["E"], _exact(centres.T).T, atol=1e-6)

    sides = set()
    for piece in _vtk_pieces(output.files):
        for cell in range(piece.n_cells):
            ids = piece.get_cell(cell).point_ids
            points = piece.points[ids]
            left = points[:, 0].mean() < 0.5
            expected = _exact(points.T).T
            expected[:, 0] = 3.0 if left else 1.0  # the cell's own value at x = 1/2
            np.testing.assert_allclose(piece.point_data["E"][ids], expected, atol=1e-10)
            sides.update((left, float(v)) for v in piece.point_data["E"][ids, 0].round(6))
    assert sides == {(True, 3.0), (False, 1.0)}


def test_vtx_gets_the_field_without_loss(folder: Path) -> None:
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    field = _field(2)
    field.interpolate(lambda x: np.stack((x[1] * x[2], x[0] * x[2], x[0] + x[1] ** 2)))
    with FieldOutput(folder, "field", field.function_space, "E") as output:
        output.write(field)
        written = output._vtx_field
        error = fem.assemble_scalar(fem.form(ufl.inner(written - field, written - field) * ufl.dx))
    assert field.function_space.mesh.comm.allreduce(error, op=MPI.SUM) < 1e-24


def test_a_field_of_h_div_is_copied_too() -> None:
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    field = _field(1, "RT")
    copy = broken_copy(field.function_space, "D")
    assert copy is not None
    copy.interpolate(field)
    error = fem.assemble_scalar(fem.form(ufl.inner(copy - field, copy - field) * ufl.dx))
    assert field.function_space.mesh.comm.allreduce(error, op=MPI.SUM) < 1e-24


def test_the_range_is_that_of_the_values_not_of_the_moments() -> None:
    low, high = value_range(_field(1))
    assert (low, high) == pytest.approx((1.0, 3.0))


@pytest.mark.parametrize("element", [("Lagrange", 1), ("Lagrange", 2, (3,)), ("DG", 0, (3, 3))])
def test_lagrange_fields_take_no_copy(element: Any) -> None:
    from dolfinx import fem

    space = fem.functionspace(_field(1).function_space.mesh, element)
    assert broken_copy(space, "u") is None


def test_no_formats_write_no_files(folder: Path) -> None:
    field = _field(1)
    with FieldOutput(folder, "field", field.function_space, "E", ()) as output:
        output.write(field)
    assert output.files == ()
    assert output.note is None


def _ball(size: float) -> Any:
    """A ball of radius 1 in second-order cells of about ``size``."""
    gmsh = pytest.importorskip("gmsh")
    from dolfinx.io import gmsh as gmshio
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    gmsh.initialize(interruptible=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        if comm.rank == 0:
            ball = gmsh.model.occ.addSphere(0, 0, 0, 1)
            gmsh.model.occ.synchronize()
            gmsh.model.addPhysicalGroup(3, [ball], 1)
            gmsh.option.setNumber("Mesh.MeshSizeMax", size)
            gmsh.option.setNumber("Mesh.MeshSizeMin", size)
            gmsh.model.mesh.generate(3)
            gmsh.model.mesh.setOrder(2)
        return gmshio.model_to_mesh(gmsh.model, comm, 0, gdim=3).mesh
    finally:
        gmsh.finalize()


def _smooth(x: Any) -> Any:
    return np.stack((np.sin(x[1]), np.cos(x[2] + x[0]), np.sin(x[0] * x[1])))


def test_curved_cells(folder: Path) -> None:
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    copied, own = [], []
    for size in (0.8, 0.4):
        mesh = _ball(size)
        field = fem.Function(fem.functionspace(mesh, ("N1curl", 2)), name="E")
        field.interpolate(_smooth)
        x = ufl.SpatialCoordinate(mesh)
        exact = ufl.as_vector((ufl.sin(x[1]), ufl.cos(x[2] + x[0]), ufl.sin(x[0] * x[1])))
        copy = broken_copy(field.function_space, "E")
        assert copy is not None
        copy.interpolate(field)
        dx = ufl.dx(metadata={"quadrature_degree": 8})
        for errors, other in ((copied, copy), (own, exact)):
            square = fem.assemble_scalar(fem.form(ufl.inner(field - other, field - other) * dx))
            errors.append(math.sqrt(mesh.comm.allreduce(square, op=MPI.SUM)))
    assert 0 < copied[1] < 0.2 * own[1]  # below the error of the field itself
    assert math.log2(copied[0] / copied[1]) > math.log2(own[0] / own[1])

    with FieldOutput(folder, "curved", field.function_space, "E", BOTH) as output:
        output.write(field)
    assert output.note is not None
    assert "curved cells" in output.note
    MPI.COMM_WORLD.barrier()
    assert all(file.exists() for file in output.files)


def test_probes_read_the_field_itself_on_curved_cells() -> None:
    """A constant is the gradient of a second-order function, so it is in the space."""
    from dolfinx import fem

    mesh = _ball(0.8)
    constant = (1.0, -2.0, 3.0)
    field = fem.Function(fem.functionspace(mesh, ("N1curl", 2)))
    field.interpolate(lambda x: np.outer(constant, np.ones(x.shape[1])))
    places = ((0.0, 0.2, -0.1), (0.3, 0.2, -0.1), (0.0, 0.0, 0.99), (0.57, 0.57, 0.57))
    probes = tuple(
        PointProbe(Identifier(f"p{k}"), tuple(Quantity.of(c, "m") for c in place))
        for k, place in enumerate(places)
    )
    values = ProbePoints(mesh, probes, Space.SOLID).evaluate(field)
    np.testing.assert_allclose(values, [constant] * len(places), atol=1e-11)


def test_a_run_writes_a_derived_field_of_a_nedelec_space(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pytest.importorskip("omphys_heat")
    pytest.importorskip("gmsh")
    import yaml
    from mpi4py import MPI

    from omphys.infrastructure.fenicsx.backend import load_formulation
    from omphys.infrastructure.fenicsx.context import DerivedField
    from omphys.interfaces.api import run

    def rotation(context: Any, setup: Any, u: Any) -> list[DerivedField]:
        from dolfinx import fem

        function = fem.Function(context.function_space(("N1curl", 1)))
        function.interpolate(lambda x: np.stack((-x[1], x[0])))
        return [DerivedField("rotation", "m", function)]

    formulation = load_formulation("heat_transfer")
    monkeypatch.setattr(type(formulation), "derived_fields", staticmethod(rotation), raising=False)
    model = {
        "schema_version": 1,
        "name": "disc",
        "geometry": {
            "space": "2d",
            "regions": ["disc"],
            "boundaries": ["rim"],
            "source": {"primitive": "disk", "radius": "1 m", "sides": {"rim": "outer"}},
        },
        "mesh": {"max_size": "0.3 m", "geometric_order": 2},
        "materials": {
            "solid": {"regions": "disc", "properties": {"thermal_conductivity": "1 W/(m*K)"}}
        },
        "physics": {
            "heat": {
                "type": "heat_transfer",
                "boundary_conditions": [
                    {"type": "temperature", "boundaries": "rim", "temperature": "300 K"}
                ],
            }
        },
        "studies": {"steady": {"steps": [{"type": "stationary"}]}},
        "output": {"formats": ["xdmf", "vtk"]},
        "probes": {"p": {"point": ["0.25 m", "0.5 m"]}},
    }
    path = folder / "model.yaml"
    if MPI.COMM_WORLD.rank == 0:
        path.write_text(yaml.safe_dump(model), encoding="utf-8")
    MPI.COMM_WORLD.barrier()
    report = run(path, folder / "out")
    assert report.ok, [str(problem) for problem in report.problems]
    result = report.result
    assert result is not None
    [found] = [f for f in result.fields if f.name == "rotation"]
    assert (found.minimum, found.maximum) == pytest.approx((-1.0, 1.0), abs=1e-2)
    assert {f.suffix for f in found.files} == {".xdmf", ".bp", ".pvd"}
    assert sum("curved cells" in note for note in result.info["notes"]) == 1
    MPI.COMM_WORLD.barrier()
    with (folder / "out" / "steady_heat_rotation_probes.csv").open(encoding="utf-8") as stream:
        [row] = csv.DictReader(stream)
    assert float(row["rotation[0] [m]"]) == pytest.approx(-0.5, abs=1e-12)
    assert float(row["rotation[1] [m]"]) == pytest.approx(0.25, abs=1e-12)
