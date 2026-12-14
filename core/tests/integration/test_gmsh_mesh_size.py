"""``mesh.max_size`` and ``mesh.min_size`` reach Gmsh for primitives and CAD files.

OpenCASCADE points carry no mesh size, so Gmsh gives them a tenth of the
bounding-box diagonal; before the fix a ``max_size`` above that left the mesh
as it was. The meshes here are tiny: a 1 x 0.5 x 0.1 m box, whose default size
is about 0.11 m.
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path
from typing import Any, cast

import pytest

from omphys.application.ports.simulation import MeshedGeometry
from omphys.domain.geometry import Boundary, Geometry, MeshSize, MeshSpec, Region, Space
from omphys.domain.model import SimulationModel
from omphys.domain.shared import Identifier, Quantity

pytestmark = pytest.mark.integration

pytest.importorskip("dolfinx")
pytest.importorskip("gmsh")

SIZE = (1.0, 0.5, 0.1)
"""The box, in m; its default Gmsh mesh size is diagonal / 10 = 0.11 m."""

MAX_SIZES = (0.05, 0.1, 0.2, 0.4, 0.8)
"""In m; the last three are above the old cap."""


@dataclass(frozen=True, slots=True)
class _Model:
    """What the Gmsh meshers read from a model: its name, geometry and mesh settings."""

    name: Identifier
    geometry: Geometry
    mesh: MeshSpec
    constraints: tuple[object, ...] = ()  # periodic constraints (ADR 0052): none


def _model(max_size: float | None, min_size: float | None = None) -> SimulationModel:
    def size(value: float | None) -> MeshSize | None:
        return None if value is None else MeshSize(Quantity(value, "m"))

    geometry = Geometry(Space.SOLID, (Region(Identifier("body")),), (Boundary(Identifier("hot")),))
    spec = MeshSpec(size(max_size), size(min_size))
    return cast("SimulationModel", _Model(Identifier("sizes"), geometry, spec))


def _longest_edge(meshed: MeshedGeometry) -> float:
    """The longest cell edge of the mesh, over every MPI process (m)."""
    import numpy as np
    from mpi4py import MPI

    mesh: Any = meshed.handle.mesh
    cells = mesh.topology.index_map(mesh.topology.dim).size_local
    corners = mesh.geometry.x[mesh.geometry.dofmaps[0][:cells]]  # cells x 4 x 3 (P1 tetrahedra)
    local = 0.0
    for i in range(4):
        for j in range(i + 1, 4):
            lengths = np.linalg.norm(corners[:, i] - corners[:, j], axis=1)
            local = max(local, float(lengths.max(initial=0.0)))
    longest: float = mesh.comm.allreduce(local, op=MPI.MAX)
    return longest


def _primitive(max_size: float | None, min_size: float | None = None) -> MeshedGeometry:
    from omphys.infrastructure.gmsh.primitives import GmshPrimitiveMesher

    source = {
        "primitive": "box",
        "size": [f"{value} m" for value in SIZE],
        "sides": {"hot": "zmin"},
    }
    return GmshPrimitiveMesher().mesh(_model(max_size, min_size), source, Path())


@pytest.fixture(scope="module")
def step_box(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The same box as a STEP file in metres, written on rank 0 and seen by every process."""
    import gmsh
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    folder = tmp_path_factory.mktemp("step") if comm.rank == 0 else None
    path = Path(comm.bcast(str(folder) if folder else None, root=0)) / "box.step"
    if comm.rank == 0:
        gmsh.initialize()
        try:
            gmsh.option.setNumber("General.Terminal", 0)
            gmsh.option.setString("Geometry.OCCTargetUnit", "M")
            gmsh.model.occ.addBox(0, 0, 0, *SIZE)
            gmsh.model.occ.synchronize()
            gmsh.write(str(path))
        finally:
            gmsh.finalize()
    comm.barrier()
    return path


def _cad(path: Path, max_size: float | None) -> MeshedGeometry:
    from omphys.infrastructure.gmsh.cad import GmshCadMesher

    source = {
        "cad": str(path),
        "regions": {"body": {"box": [["-1 m", "-1 m", "-1 m"], ["2 m", "2 m", "2 m"]]}},
        "boundaries": {"hot": {"plane": {"z": "0 m"}}},
    }
    return GmshCadMesher().mesh(_model(max_size), source, path.parent)


def _assert_coarsens(meshes: list[MeshedGeometry]) -> None:
    cells = [meshed.cells for meshed in meshes]
    edges = [_longest_edge(meshed) for meshed in meshes]
    assert all(a > b for a, b in pairwise(cells)), cells
    assert all(a < b for a, b in pairwise(edges)), edges
    # The longest edge of a tetrahedral mesh is up to about twice the target size.
    for edge, max_size in zip(edges, MAX_SIZES, strict=True):
        assert edge <= 2.5 * max_size, (edge, max_size)
    # Gmsh's default (0.11 m) gives edges under 0.2 m: the last mesh is well past it.
    assert edges[-1] > 0.5, edges


def test_primitive_box_coarsens_past_the_default_size() -> None:
    _assert_coarsens([_primitive(max_size) for max_size in MAX_SIZES])


def test_step_box_coarsens_past_the_default_size(step_box: Path) -> None:
    _assert_coarsens([_cad(step_box, max_size) for max_size in MAX_SIZES])


def test_without_max_size_gmsh_default_applies_and_min_size_coarsens() -> None:
    """Without ``max_size`` the size is Gmsh's default; ``min_size`` alone raises it."""
    default = _primitive(None)
    assert _longest_edge(default) < 0.2
    coarse = _primitive(None, min_size=0.4)
    assert coarse.cells < default.cells
    assert _longest_edge(coarse) > 0.3
