"""A derived field computed from several fields where it is read (ADR 0079).

The norm of the vector (x - 1/2, y - 1/4), which has a kink inside a cell: exact at the nodes, at
probes between them, in the cell values of XDMF and at the nodes of VTK. Its mean is that of the
norm, not that of the straight lines between the nodes. Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pytest

from omphys.domain.geometry import Space
from omphys.domain.results import OutputFormat, PointProbe
from omphys.domain.shared import Identifier, Quantity
from omphys.infrastructure.fenicsx import Combination, DerivedField
from omphys.infrastructure.fenicsx.output import FieldOutput, value_range
from omphys.infrastructure.fenicsx.probes import ProbePoints

pytestmark = pytest.mark.integration

pytest.importorskip("dolfinx")

CENTRE = (0.5, 0.25)


def _norm(a: Any, b: Any) -> Any:
    return (a**2 + b**2) ** 0.5


def _exact(x: Any) -> Any:
    return np.hypot(x[0] - CENTRE[0], x[1] - CENTRE[1])


def _derived(family: str, degree: int, cells: int = 3) -> tuple[Any, DerivedField]:
    from dolfinx import fem, mesh
    from mpi4py import MPI

    square = mesh.create_unit_square(MPI.COMM_WORLD, cells, cells)
    space = fem.functionspace(square, (family, degree))
    parts = []
    for axis, centre in enumerate(CENTRE):
        part = fem.Function(space)
        part.interpolate(lambda x, axis=axis, centre=centre: x[axis] - centre)
        parts.append(part)
    return square, DerivedField.combined("distance", "m", Combination(tuple(parts), _norm))


@pytest.mark.parametrize(("family", "degree"), [("Lagrange", 1), ("Lagrange", 2), ("DG", 1)])
def test_the_rule_is_applied_where_the_value_is_read(family: str, degree: int) -> None:
    square, item = _derived(family, degree)
    assert item.combination is not None
    space = item.function.function_space
    nodes = space.tabulate_dof_coordinates().T
    assert np.allclose(item.function.x.array, _exact(nodes), rtol=0, atol=1e-14)
    low, high = value_range(item.function)
    assert low >= 0
    assert high == pytest.approx(float(np.hypot(0.5, 0.75)), abs=1e-14)
    places = [CENTRE, (0.51, 0.26), (0.4, 0.3), (0.9, 0.05)]
    probes = tuple(
        PointProbe(Identifier(f"p{k}"), tuple(Quantity(v, "m") for v in place))
        for k, place in enumerate(places)
    )
    points = ProbePoints(square, probes, Space("2d"))
    values = item.combination.at_points(points.evaluate)[:, 0]
    assert np.allclose(values, [_exact(p) for p in places], rtol=0, atol=1e-14)
    assert points.evaluate(item.function)[0, 0] > 0.05  # the field of the nodes is not exact


def test_the_mean_is_that_of_the_value_itself() -> None:
    from dolfinx import fem
    from mpi4py import MPI
    from ufl import dx

    _, fine = _derived("Lagrange", 1, 64)
    _, item = _derived("Lagrange", 1)
    assert item.combination is not None and fine.combination is not None

    def mean(integrand: Any, degree: int) -> float:
        local = fem.assemble_scalar(fem.form(integrand * dx(degree=degree)))
        return float(MPI.COMM_WORLD.allreduce(local))

    exact = mean(fine.combination.expression(), 8)
    assert mean(item.combination.expression(), 8) == pytest.approx(exact, rel=2e-3)
    assert mean(item.function, 8) > exact * 1.02


@pytest.mark.parametrize(("family", "degree"), [("Lagrange", 2), ("DG", 1), ("DG", 2)])
def test_the_files_hold_the_value_at_their_own_places(
    family: str, degree: int, tmp_path: Path
) -> None:
    from mpi4py import MPI

    pv = pytest.importorskip("pyvista")
    reader_module = pytest.importorskip("vtkmodules.vtkIOXdmf3")
    world = MPI.COMM_WORLD
    folder = Path(world.bcast(str(tmp_path), root=0))
    _, item = _derived(family, degree)
    item.function.name = item.name  # as the backend does
    both = (OutputFormat.XDMF, OutputFormat.VTK)
    with FieldOutput(folder, "f", item.function.function_space, item.name, both) as output:
        output.write(item.function, 0.0, item.combination)
    world.barrier()
    grids = [pv.read(file) for file in output.files if file.suffix == ".vtu"]
    for grid in grids:
        assert np.allclose(grid.point_data["distance"], _exact(grid.points.T), atol=1e-14)
    if family == "DG":
        reader = reader_module.vtkXdmf3Reader()
        reader.SetFileName(str(folder / "f.xdmf"))
        reader.UpdateInformation()
        reader.UpdateTimeStep(0.0)
        grid = pv.wrap(reader.GetOutputDataObject(0)).copy()
        middles = grid.cell_centers().points.T
        assert np.allclose(grid.cell_data["distance"], _exact(middles), rtol=0, atol=1e-6)
