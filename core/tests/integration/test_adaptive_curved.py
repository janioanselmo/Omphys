"""Refined meshes on geometries with curved sides (ADR 0062): the new nodes go onto the sides.

Checked on the coordinates, with no solve: every node of a curved boundary is at its radius,
flat sides stay flat and the volume tends to the exact one. Rates of convergence are in
``modules/heat/tests/integration/test_heat_adaptive_curved.py``. Serial and ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import pytest

from omphys.application.ports.simulation import MeshedGeometry, SimulationError
from omphys.domain.geometry import (
    AdaptiveRefinement,
    Boundary,
    Geometry,
    MeshSize,
    MeshSpec,
    Region,
    Space,
)
from omphys.domain.model import SimulationModel
from omphys.domain.shared import Identifier
from omphys.infrastructure.fenicsx.adaptive import _measures, refine_mesh, refined_quality
from omphys.infrastructure.fenicsx.curved_sides import curve_cells, follow_sides, largest_gap
from omphys.infrastructure.gmsh.mesher import GmshMesher

pytestmark = pytest.mark.integration

pytest.importorskip("dolfinx")
pytest.importorskip("gmsh")


def _mesh(
    space: Space,
    source: dict[str, Any],
    regions: list[str],
    boundaries: list[str],
    size: float,
    joints: dict[str, tuple[str, str]] | None = None,
    folder: Path | None = None,
) -> MeshedGeometry:
    names = [Boundary(Identifier(name)) for name in boundaries]
    for name, (one, other) in (joints or {}).items():
        names.append(Boundary(Identifier(name), sides=(Identifier(one), Identifier(other))))
    geometry = Geometry(space, tuple(Region(Identifier(r)) for r in regions), tuple(names))
    spec = MeshSpec(max_size=MeshSize.parse(f"{size} m"), adaptive=AdaptiveRefinement(0.1))
    model = SimulationModel.geometry_only(Identifier("part"), geometry, spec)
    return GmshMesher().mesh(model, source, folder or Path())


def _refined(first: MeshedGeometry, rounds: int) -> tuple[MeshedGeometry, int, float]:
    """Split every cell with a corner at x > 0, some times; return the nodes left and the gap."""
    import numpy as np

    mesh, left = first, 0
    comm = first.handle.mesh.comm
    with first.shape.projector(comm) as projector:
        for _ in range(rounds):
            grid = mesh.handle.mesh
            owned = grid.topology.index_map(grid.topology.dim).size_local
            corners = grid.geometry.x[grid.geometry.dofmaps[0][:owned]]
            marked = np.flatnonzero(corners[:, :, 0].max(axis=1) > 0).astype(np.int32)
            mesh = refine_mesh(mesh, marked)
            _, left = follow_sides(mesh, projector)
        return mesh, left, largest_gap(mesh, projector)


def _nodes(mesh: MeshedGeometry, name: str) -> Any:
    """Coordinates of the nodes of a boundary or interface, on every process."""
    import numpy as np
    from dolfinx.mesh import entities_to_geometry

    data = mesh.handle
    facets = data.facet_tags.find({**mesh.boundary_tags, **mesh.interface_tags}[name])
    side = data.mesh.topology.dim - 1
    points = np.empty((0, 3))
    if len(facets):
        dofs = np.unique(entities_to_geometry(data.mesh, side, facets))
        points = data.mesh.geometry.x[dofs]
    found = np.concatenate(data.mesh.comm.allgather(points))
    assert len(found)
    return found


def test_a_cylinder_keeps_its_ends_flat_and_its_rims_round() -> None:
    import numpy as np

    source = {
        "primitive": "cylinder",
        "radius": "1 m",
        "height": "1 m",
        "inner_radius": "0.4 m",
        "sides": {"wall": "outer", "bore": "inner", "top": "top"},
    }
    first = _mesh(Space.SOLID, source, ["pipe"], ["wall", "bore", "top"], 0.3)
    last, left, gap = _refined(first, 1)
    assert left == 0
    for name, radius in (("wall", 1.0), ("bore", 0.4)):
        assert np.hypot(*_nodes(last, name)[:, :2].T) == pytest.approx(radius, abs=1e-9)
    top = _nodes(last, "top")
    assert top[:, 2] == pytest.approx(1.0, abs=1e-12)
    assert np.hypot(*top[:, :2].T).max() == pytest.approx(1.0, abs=1e-9)  # the rim
    exact = math.pi * (1 - 0.4**2)
    before, after = (abs(_measures(m)["pipe"] / exact - 1) for m in (first, last))
    assert after < 0.7 * before  # the half at x < 0 is still coarse
    assert 0 < gap < 0.2
    assert refined_quality(last)["sicn"]["min"] >= 0.1


def test_the_faces_between_shells_are_followed_too() -> None:
    import numpy as np

    source = {
        "primitive": "sphere",
        "layers": {"core": "0.5 m", "shell": "0.5 m"},
        "sides": {"skin": "outer"},
    }
    first = _mesh(
        Space.SOLID, source, ["core", "shell"], ["skin"], 0.25, {"joint": ("core", "shell")}
    )
    last, left, _ = _refined(first, 1)
    assert left == 0
    assert last.cells > 2 * first.cells
    for name, radius in (("skin", 1.0), ("joint", 0.5)):
        assert np.linalg.norm(_nodes(last, name), axis=1) == pytest.approx(radius, abs=1e-9)


def test_a_half_disk_on_the_axis_converges_to_its_area() -> None:
    import numpy as np

    source = {"primitive": "disk", "radius": "1 m", "sides": {"rim": "outer", "axis": "axis"}}
    first = _mesh(Space.AXISYMMETRIC, source, ["ball"], ["rim", "axis"], 0.5)
    last, left, gap = _refined(first, 4)
    assert left == 0
    assert np.hypot(*_nodes(last, "rim")[:, :2].T) == pytest.approx(1.0, abs=1e-12)
    assert _nodes(last, "axis")[:, 0] == pytest.approx(0.0, abs=1e-15)
    before, after = (abs(_measures(m)["ball"] / (math.pi / 2) - 1) for m in (first, last))
    assert after == pytest.approx(before / 4**4, rel=0.05)  # second order in the size
    assert 0 < gap < 1e-3


def _volume(mesh: MeshedGeometry) -> float:
    """Volume of the cells as they are, curved or not (area in 2D)."""
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    grid = mesh.handle.mesh
    local = fem.assemble_scalar(fem.form(fem.Constant(grid, 1.0) * ufl.dx(domain=grid)))
    return float(grid.comm.allreduce(local, op=MPI.SUM))


def test_curved_cells_between_shells() -> None:
    """The same cells with a node on the sphere in the middle of each edge that is on it."""
    import numpy as np

    source = {
        "primitive": "sphere",
        "layers": {"core": "0.5 m", "shell": "0.5 m"},
        "sides": {"skin": "outer"},
    }
    first = _mesh(
        Space.SOLID, source, ["core", "shell"], ["skin"], 0.3, {"joint": ("core", "shell")}
    )
    grid = first.handle.mesh
    before = grid.geometry.x.copy()
    with first.shape.projector(grid.comm) as projector:
        curved, straight = curve_cells(first, projector)
        gaps = [largest_gap(mesh, projector) for mesh in (first, curved)]
    assert np.array_equal(grid.geometry.x, before)
    assert straight == 0
    assert curved.handle.mesh.topology.index_map(3).size_global == first.cells
    assert curved.handle.cell_tags is first.handle.cell_tags
    for name, radius in (("skin", 1.0), ("joint", 0.5)):
        assert np.linalg.norm(_nodes(curved, name), axis=1) == pytest.approx(radius, abs=1e-9)
    exact = 4 * math.pi / 3
    errors = [abs(_volume(mesh) / exact - 1) for mesh in (first, curved)]
    assert errors[1] < errors[0] / 20
    assert 0 < gaps[1] < gaps[0] / 10


def test_a_curved_cell_that_would_fold_stays_straight() -> None:
    """A wall thinner than the bulge of its cells."""
    import numpy as np

    source = {
        "primitive": "annulus",
        "inner_radius": "0.95 m",
        "outer_radius": "1 m",
        "sides": {"wall": "outer"},
    }
    first = _mesh(Space.PLANE, source, ["ring"], ["wall"], 0.6)
    with first.shape.projector(first.handle.mesh.comm) as projector:
        curved, straight = curve_cells(first, projector)
    assert 0 < straight < first.cells
    grid = curved.handle.mesh
    cells = grid.geometry.x[
        grid.geometry.dofmaps[0][: grid.topology.index_map(2).size_local]
    ]  # P2 shape functions at some points of each cell: the Jacobian keeps its sign
    signs = []
    for x, y in ((0.0, 0.0), (1.0, 0.0), (0.0, 1.0), (0.5, 0.5), (0.5, 0.0), (0.0, 0.5)):
        z = 1 - x - y
        along = [1 - 4 * z, 4 * x - 1, 0, 4 * y, -4 * y, 4 * (z - x)]
        up = [1 - 4 * z, 0, 4 * y - 1, 4 * x, 4 * (z - y), -4 * x]
        one, other = (np.einsum("nki,k->ni", cells, np.array(d)) for d in (along, up))
        signs.append(np.sign(one[:, 0] * other[:, 1] - one[:, 1] * other[:, 0]))
    assert all(np.array_equal(sign, signs[0]) for sign in signs)


def _step(path: Path, radius: float) -> None:
    """A plate, 40 x 40 x 5 mm, with a hole along an oblique axis, in a STEP file."""
    import gmsh
    from mpi4py import MPI

    if MPI.COMM_WORLD.rank == 0:
        gmsh.initialize()
        try:
            gmsh.option.setNumber("General.Terminal", 0)
            gmsh.option.setString("Geometry.OCCTargetUnit", "MM")  # an import may have left M
            occ = gmsh.model.occ
            plate = occ.addBox(-20, -20, 0, 40, 40, 5)
            hole = occ.addCylinder(-2, 0, -5, 4, 0, 15, radius)
            occ.cut([(3, plate)], [(3, hole)])
            occ.synchronize()
            gmsh.write(str(path))
        finally:
            gmsh.finalize()
    MPI.COMM_WORLD.barrier()


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    from mpi4py import MPI

    return Path(MPI.COMM_WORLD.bcast(str(tmp_path), root=0))


def test_a_cad_file(folder: Path) -> None:
    """The hole is cut by the faces of the plate: its rims are ellipses."""
    import numpy as np

    _step(folder / "plate.step", 8.0)
    box = {"box": [["-15 mm", "-15 mm", "-10 mm"], ["15 mm", "15 mm", "15 mm"]]}
    source = {"cad": "plate.step", "boundaries": {"hole": box}}
    first = _mesh(Space.SOLID, source, ["plate"], ["hole"], 0.008, folder=folder)
    last, left, gap = _refined(first, 2)
    nodes = _nodes(last, "hole") * 1000 - [-2, 0, -5]
    axis = np.array([4, 0, 15]) / math.hypot(4, 15)
    away = np.linalg.norm(np.cross(nodes, axis), axis=1)
    assert left == 0
    assert away == pytest.approx(8.0, abs=1e-6)
    rim = nodes[np.abs(nodes[:, 2] - 5) < 1e-6]
    assert len(rim) > len(nodes) / 10  # on the face of the plate and on the hole at once
    assert 0 < gap < 1e-3


def test_a_file_that_changed_is_refused(folder: Path) -> None:
    _step(folder / "plate.step", 8.0)
    source = {"cad": "plate.step"}
    first = _mesh(Space.SOLID, source, ["plate"], [], 0.01, folder=folder)
    _step(folder / "plate.step", 9.0)
    with (
        pytest.raises(SimulationError, match="did its file change"),
        first.shape.projector(first.handle.mesh.comm),
    ):
        pass


def test_no_cell_is_folded_in_a_wall_thinner_than_the_cells() -> None:
    """Nodes whose move would fold a cell stay on the chord, and are counted."""
    import numpy as np

    source = {
        "primitive": "annulus",
        "inner_radius": "0.99 m",
        "outer_radius": "1 m",
        "sides": {"wall": "outer"},
    }
    first = _mesh(Space.PLANE, source, ["ring"], ["wall"], 0.6)
    grid = first.handle.mesh
    owned = grid.topology.index_map(2).size_local
    finer = refine_mesh(first, np.arange(owned, dtype=np.int32))

    def signs() -> Any:
        geometry = finer.handle.mesh.geometry
        cells = geometry.dofmaps[0][: finer.handle.mesh.topology.index_map(2).size_local]
        corners = geometry.x[cells][:, :, :2]
        return np.sign(np.linalg.det(corners[:, 1:] - corners[:, :1]))

    before = signs()
    with first.shape.projector(grid.comm) as projector:
        moved, left = follow_sides(finer, projector)
    assert left > 0
    assert moved + left == first.cells  # one new node on each outer or inner chord
    assert np.array_equal(signs(), before)
    assert refined_quality(finer)["sicn"]["min"] > 0


def test_nothing_to_follow_on_flat_sides() -> None:
    source = {"primitive": "box", "size": ["1 m", "1 m", "1 m"], "sides": {"left": "xmin"}}
    assert _mesh(Space.SOLID, source, ["cube"], ["left"], 0.5).shape is None


@pytest.mark.parametrize("primitive", ["disk", "rectangle"])
def test_a_geometry_that_names_no_boundary(primitive: str) -> None:
    """It has no facet tags: refining it raised an ``AttributeError``."""
    size: dict[str, Any] = {"radius": "1 m"} if primitive == "disk" else {"size": ["1 m", "1 m"]}
    first = _mesh(Space.PLANE, {"primitive": primitive, **size}, ["body"], [], 0.5)
    last = refine_mesh(first, _near_the_origin(first))
    assert last.cells > first.cells
    assert _measures(last) == pytest.approx(_measures(first), rel=1e-12)


def _near_the_origin(mesh: MeshedGeometry) -> Any:
    """Every cell this process owns with a corner within 0.6 m of the origin."""
    import numpy as np

    grid = mesh.handle.mesh
    owned = grid.topology.index_map(2).size_local
    corners = grid.geometry.x[grid.geometry.dofmaps[0][:owned]]
    return np.flatnonzero(np.linalg.norm(corners, axis=2).min(axis=1) < 0.6).astype(np.int32)
