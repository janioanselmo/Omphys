"""Volume measure on the nodes of an element (ADR 0061), on every cell the meshes use."""

import math
from types import SimpleNamespace
from typing import Any

import pytest

from omphys.infrastructure.fenicsx.context import WeightedMeasure
from omphys.infrastructure.fenicsx.nodal_measure import nodal_measure

pytest.importorskip("dolfinx")

pytestmark = pytest.mark.integration


def _context(cell: str, axisymmetric: bool = False) -> Any:
    """Two cells or so in each direction, in one region, with what the measure asks for."""
    import numpy as np
    import ufl
    from dolfinx import fem, mesh
    from mpi4py import MPI

    comm, kind = MPI.COMM_WORLD, getattr(mesh.CellType, cell)
    if cell == "interval":
        domain = mesh.create_unit_interval(comm, 4)
    elif cell in ("triangle", "quadrilateral"):
        domain = mesh.create_unit_square(comm, 3, 3, kind)
    else:
        domain = mesh.create_unit_cube(comm, 2, 2, 2, kind)
    cells = domain.topology.index_map(domain.topology.dim)
    every = np.arange(cells.size_local + cells.num_ghosts, dtype=np.int32)
    tags = mesh.meshtags(domain, domain.topology.dim, every, np.full(len(every), 7, np.int32))
    plain = ufl.Measure("dx", domain=domain, subdomain_data=tags)

    def dx(_: Any = ()) -> Any:
        radius = ufl.SpatialCoordinate(domain)[0]
        return WeightedMeasure(plain((7,)), 2 * math.pi * radius) if axisymmetric else plain((7,))

    return SimpleNamespace(
        mesh=domain, cell_tags=tags, region_tag=lambda _: 7, dx=dx, form=lambda f: fem.form(f)
    )


@pytest.mark.parametrize("degree", [1, 2])
@pytest.mark.parametrize(
    "cell",
    ["interval", "triangle", "triangle_rz", "quadrilateral", "tetrahedron", "hexahedron"],
)
def test_it_integrates_the_functions_of_the_element(cell: str, degree: int) -> None:
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    context = _context(cell.removesuffix("_rz"), axisymmetric=cell.endswith("_rz"))
    space = fem.functionspace(context.mesh, ("DG", degree))
    over = nodal_measure(context, space, ["all"])
    if (cell, degree) == ("tetrahedron", 2):  # a negative weight at the vertices
        assert over is None
        return
    assert over is not None
    x = ufl.SpatialCoordinate(context.mesh)
    # a function of the space, not smooth: its values at the nodes are all that matters
    stored = fem.Function(space)
    points = space.element.interpolation_points
    stored.interpolate(fem.Expression(sum(xi**degree for xi in x) + ufl.sin(9 * x[0]), points))

    def integral(form: Any) -> float:
        local = fem.assemble_scalar(context.form(form))
        return float(MPI.COMM_WORLD.allreduce(local, op=MPI.SUM))

    exact, nodal = integral(stored * context.dx()), integral(stored * over(["all"]))
    # the vertices of a P2 triangle have no weight: 2 pi r gives them one, which is left out
    assert nodal == pytest.approx(
        exact, rel=2e-2 if (cell, degree) == ("triangle_rz", 2) else 1e-12
    )
