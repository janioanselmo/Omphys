"""What a run says of a mesh too coarse for its flow, and of an eddy at the outlet (ADR 0086).

The study of the limits is in ``docs/theory/laminar-flow.md``. Holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import RunReport

pytestmark = pytest.mark.integration

Solve = Callable[[str, str], tuple[RunReport, dict[str, Any]]]

CAVITY = Path(__file__).parents[4] / "examples" / "flow" / "lid_driven_cavity" / "model.yaml"
COARSE, BACK = "the mesh is too coarse for this flow", "fluid comes back in through"

CHANNEL = """\
schema_version: 1
name: channel
geometry:
  space: 2d
  regions: [fluid]
  boundaries: [inlet, outlet, walls]
  source:
    primitive: rectangle
    size: [{length} m, {height} m]
    sides: {{inlet: xmin, outlet: xmax, walls: [ymin, ymax]}}
mesh: {{max_size: {size} m}}
materials:
  m: {{regions: fluid, properties: {{density: 1 kg/m^3, dynamic_viscosity: {viscosity!r} Pa*s}}}}
physics:
  flow:
    type: laminar_flow
    boundary_conditions:
      - {{type: wall, boundaries: walls}}
      - {{type: outlet, boundaries: outlet}}
      - type: inlet_velocity
        boundaries: inlet
        velocity_x: {{expression: "{profile}"}}
studies: {{main: {{steps: [{{type: stationary}}]}}}}
output: {{formats: []}}
"""
STEP = "if(y > 1[m], 6*(y/1[m] - 1)*(2 - y/1[m]), 0)*1[m/s]"


def _notes(report: RunReport) -> list[str]:
    assert report.result is not None
    notes = [str(note) for note in report.result.info.get("notes", [])]
    return [note for note in notes if COARSE in note or BACK in note]


def _cavity(reynolds: float, cells: int) -> str:
    text = CAVITY.read_text(encoding="utf-8").split("probes:")[0]
    text = text.replace("viscosity: 1 mPa*s", f"viscosity: {0.1 / reynolds!r} Pa*s")
    solver = "{type: stationary, solver: {picard_iterations: 60}}"
    return text.replace("0.25 mm", f"{10 / cells!r} mm").replace("{type: stationary}", solver)


def test_a_cavity_whose_mesh_is_too_coarse(solve: Solve) -> None:
    """At Re 5000 with 20 cells per side the velocity is wrong by a quarter of the lid's."""
    report, _ = solve("coarse", _cavity(5000, 20))
    [note] = _notes(report)
    print(note)
    assert COARSE in note and "region fluid" in note and "mesh.refinements" in note


@pytest.mark.parametrize(("reynolds", "cells"), [(100, 10), (400, 20)])
def test_the_corners_of_the_lid_are_not_told(solve: Solve, reynolds: float, cells: int) -> None:
    """The velocity jumps there, and no mesh has cells small enough."""
    report, _ = solve("cavity", _cavity(reynolds, cells))
    assert _notes(report) == []


def test_a_flow_that_the_elements_hold(solve: Solve) -> None:
    """One cell across the channel, with a Reynolds number of 1000 in it, and the exact flow."""
    profile = "6*y*(1[m]-y)/1[m]^2*1[m/s]"
    how = {"length": 4, "height": 1, "size": 1.0, "viscosity": 1e-3, "profile": profile}
    report, _ = solve("channel", CHANNEL.format(**how))
    assert _notes(report) == []


def test_an_eddy_at_the_outlet(solve: Solve) -> None:
    """Two solutions, on this mesh and on finer ones: neither is that of a longer channel."""
    how = {"height": 2, "size": 0.25, "viscosity": 1 / 400, "profile": STEP}
    report, _ = solve("short", CHANNEL.format(length=12, **how))
    [note] = _notes(report)
    print(note)
    assert "comes back in through outlet" in note and "further downstream" in note
    how = {**how, "viscosity": 1 / 100}
    report, _ = solve("slower", CHANNEL.format(length=12, **how))
    assert _notes(report) == []


@pytest.mark.parametrize("kind", ["triangle", "quadrilateral", "tetrahedron", "hexahedron"])
@pytest.mark.parametrize("axisymmetric", [False, True])
def test_the_numbers_against_assembled_forms(kind: str, axisymmetric: bool) -> None:
    """The divergence in each cell and the flow through a side, on curved cells."""
    import numpy as np
    import ufl
    from dolfinx import fem, mesh
    from mpi4py import MPI

    from omphys.infrastructure.fenicsx.velocity_measures import (
        REGULAR,
        cell_divergences,
        crossing,
    )

    comm = MPI.COMM_WORLD
    cell = mesh.CellType[kind]
    solid = kind in ("tetrahedron", "hexahedron")
    if solid and axisymmetric:
        pytest.skip("a 2D model")
    flat = (
        mesh.create_unit_cube(comm, 3, 3, 3, cell)
        if solid
        else mesh.create_unit_square(comm, 4, 4, cell)
    )
    size = flat.geometry.dim
    domain = _curved(flat, kind)
    V = fem.functionspace(domain, ("Lagrange", 2, (size,)))  # noqa: N806
    u = fem.Function(V)
    u.interpolate(lambda x: np.array([np.sin(3 * x[1]) + x[0] ** 2, x[0] * x[1], x[0]][:size]))
    u.x.scatter_forward()
    x = ufl.SpatialCoordinate(domain)
    around = 2 * ufl.pi * x[0] if axisymmetric else 1.0
    divergence = ufl.div(u) + (u[0] / x[0] if axisymmetric else 0)
    w = ufl.TestFunction(fem.functionspace(domain, ("DG", 0)))
    dx = ufl.dx(domain=domain, metadata={"quadrature_degree": 8})
    owned = domain.topology.index_map(domain.topology.dim).size_local

    def by_cell(what: Any) -> Any:
        return fem.assemble_vector(fem.form(what * around * w * dx)).array[:owned]

    tags = np.arange(owned)
    volumes, sizes, squares, divergences, kept, middles = cell_divergences(u, tags, axisymmetric)
    print(kind, abs(divergences * volumes / by_cell(divergence**2) - 1).max(initial=0.0))
    assert volumes == pytest.approx(by_cell(1.0 + 0 * u[0]), rel=1e-3)
    assert divergences * volumes == pytest.approx(by_cell(divergence**2), rel=1e-3, abs=1e-9)
    assert squares * volumes == pytest.approx(by_cell(ufl.inner(u, u)), rel=1e-3, abs=1e-9)
    if not axisymmetric:
        assert sizes**size == pytest.approx(REGULAR[kind] * volumes)
    assert (kept == tags).all() and len(sizes) == len(middles) == owned

    dim = domain.topology.dim
    domain.topology.create_connectivity(dim - 1, dim)
    facets = mesh.exterior_facet_indices(domain.topology)
    ds = ufl.ds(domain=domain, metadata={"quadrature_degree": 8})
    through = ufl.dot(u, ufl.FacetNormal(domain)) * around
    expected = [
        fem.assemble_scalar(fem.form(ufl.max_value(sign * through, 0) * ds)) for sign in (-1, 1)
    ]
    found = comm.allreduce(np.array(crossing(u, facets, axisymmetric)))
    assert found == pytest.approx(comm.allreduce(np.array(expected)), rel=2e-3)
    assert math.isclose(
        found[1] - found[0], comm.allreduce(expected[1] - expected[0]), rel_tol=1e-3
    )


def _curved(flat: Any, kind: str) -> Any:
    """Return the mesh with second-order cells, whose sides are bent."""
    import basix.ufl
    import numpy as np
    from dolfinx import mesh

    size = flat.geometry.dim
    element = basix.ufl.element("Lagrange", kind, 2, shape=(size,))
    from dolfinx import fem

    V = fem.functionspace(flat, ("Lagrange", 2, (size,)))  # noqa: N806
    bent = fem.Function(V)
    bent.interpolate(
        lambda x: np.array(
            [1 + x[0] + 0.1 * np.sin(2 * x[1]), x[1] + 0.1 * np.sin(2 * x[0]), x[2]][:size]
        )
    )
    bent.x.scatter_forward()
    owned = flat.topology.index_map(flat.topology.dim).size_local
    dofs = V.dofmap.index_map
    cells = dofs.local_to_global(V.dofmap.list[:owned].ravel().astype(np.int32)).reshape(owned, -1)
    points = bent.x.array.reshape(-1, size)[: dofs.size_local]
    return mesh.create_mesh(flat.comm, cells, element, points)
