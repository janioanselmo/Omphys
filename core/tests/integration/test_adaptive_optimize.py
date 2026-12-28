"""``mesh.optimize`` on refined meshes (ADR 0062): better cells between the same surfaces.

What the optimised meshes gain in a run is in
``modules/heat/tests/integration/test_heat_adaptive_optimize.py``. Serial and ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Iterator
from contextlib import contextmanager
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
from omphys.infrastructure.fenicsx import optimized
from omphys.infrastructure.fenicsx.adaptive import _measures, refine_mesh, refined_quality
from omphys.infrastructure.fenicsx.curved_sides import follow_sides
from omphys.infrastructure.gmsh.mesher import GmshMesher

pytestmark = pytest.mark.integration

pytest.importorskip("dolfinx")
pytest.importorskip("gmsh")

BALLS: dict[str, Any] = {
    "primitive": "sphere",
    "layers": {"inner": "0.5 m", "outer": "0.5 m"},
    "sides": {"skin": "outer"},
}
BLOCKS: dict[str, Any] = {
    "shapes": {
        "low": {"primitive": "box", "size": ["1 m", "1 m", "1 m"]},
        "high": {
            "primitive": "box",
            "size": ["1 m", "1 m", "1 m"],
            "origin": ["0 m", "0 m", "1 m"],
        },
    },
    "regions": {"inner": "low", "outer": "high"},
    "boundaries": {"skin": "high.zmax"},
}
"""Two regions with a named interface: with curved sides, and without any."""


@contextmanager
def _refined(source: dict[str, Any]) -> Iterator[tuple[MeshedGeometry, Any]]:
    """A mesh with the cells at x > 0 split twice, and the projector of its geometry."""
    import numpy as np

    names = (
        Boundary(Identifier("skin")),
        Boundary(Identifier("joint"), sides=(Identifier("inner"), Identifier("outer"))),
    )
    regions = (Region(Identifier("inner")), Region(Identifier("outer")))
    spec = MeshSpec(max_size=MeshSize.parse("0.3 m"), adaptive=AdaptiveRefinement(0.1))
    model = SimulationModel.geometry_only(
        Identifier("part"), Geometry(Space.SOLID, regions, names), spec
    )
    mesh = GmshMesher().mesh(model, source, Path())

    def split(mesh: MeshedGeometry, projector: Any) -> MeshedGeometry:
        grid = mesh.handle.mesh
        corners = grid.geometry.x[
            grid.geometry.dofmaps[0][: grid.topology.index_map(3).size_local]
        ]
        marked = np.flatnonzero(corners[:, :, 0].max(axis=1) > 0).astype(np.int32)
        finer = refine_mesh(mesh, marked)
        if finer.shape is not None:
            follow_sides(finer, projector)
        return finer

    if mesh.shape is None:
        yield split(split(mesh, None), None), None
        return
    with mesh.shape.projector(mesh.handle.mesh.comm) as projector:
        yield split(split(mesh, projector), projector), projector


def _facets(mesh: MeshedGeometry, tags: Any, tag: int) -> set[Any]:
    """Coordinates of the corners of each facet with a tag, from every process."""
    from dolfinx.mesh import entities_to_geometry

    grid = mesh.handle.mesh
    grid.topology.create_connectivity(2, 3)
    corners = entities_to_geometry(grid, 2, tags.find(tag))
    here = {
        tuple(sorted(tuple(x.round(12) + 0.0) for x in grid.geometry.x[facet]))
        for facet in corners
    }
    return set().union(*grid.comm.allgather(here))


@pytest.mark.parametrize("source", [BALLS, BLOCKS], ids=["balls", "blocks"])
def test_the_cells_improve_and_every_name_stays(source: dict[str, Any]) -> None:
    with _refined(source) as (mesh, projector):
        better = optimized.optimize_refined(mesh, 10**6)
        assert better is not None
        assert better.cells < 1.2 * mesh.cells
        names = {**mesh.boundary_tags, **mesh.interface_tags}
        assert set(names) == {"skin", "joint"}
        for tag in names.values():
            old, new = (_facets(m, m.handle.facet_tags, tag) for m in (mesh, better))
            assert old
            assert new == old
        assert _measures(better) == pytest.approx(_measures(mesh), rel=1e-12)
        before, after = (refined_quality(m)["sicn"] for m in (mesh, better))
        assert after["min"] >= before["min"]
        assert after["mean"] > before["mean"]

        # The run goes on from it: ghosts, tags and the sides of the geometry.
        grid = better.handle.mesh
        cells = grid.topology.index_map(3)
        assert len(better.handle.cell_tags.indices) == cells.size_local + cells.num_ghosts
        import numpy as np

        finer = refine_mesh(better, np.arange(cells.size_local, dtype=np.int32))
        if source is BLOCKS:
            assert better.shape is None
            assert _measures(finer) == pytest.approx(_measures(mesh), rel=1e-12)
            return
        follow_sides(finer, projector)
        for name, radius in (("skin", 1.0), ("joint", 0.5)):
            facets = _facets(finer, finer.handle.facet_tags, names[name])
            distances = {math.dist(x, (0, 0, 0)) for facet in facets for x in facet}
            assert min(distances) == pytest.approx(radius, rel=0.02)
            assert max(distances) == pytest.approx(radius, abs=1e-9)


def test_more_cells_than_the_limit_are_not_taken() -> None:
    with _refined(BLOCKS) as (mesh, _):
        assert optimized.optimize_refined(mesh, 10) is None


@pytest.mark.parametrize("fault", ["a facet is lost", "the worst cell is worse"])
def test_a_volume_that_gains_nothing_stays(monkeypatch: pytest.MonkeyPatch, fault: str) -> None:
    """Faults in one of the two volumes, then in both."""
    import numpy as np

    real = optimized._by_netgen
    broken = 1

    def faulty(gmsh: Any, whole: Any, facets: Any, volumes: Any, beside: Any) -> Any:
        x, found = real(gmsh, whole, facets, volumes, beside)
        for volume in range(broken):
            if fault == "a facet is lost":
                lost = np.flatnonzero((beside == volume).any(axis=1))[0]
                has = np.isin(found[volume], facets[lost]).sum(axis=1) == 3
                found[volume] = found[volume][~has]
            else:  # a flat cell more
                x = np.concatenate([x, x[found[volume][0]] * [1, 1, 1e-6]])
                new = np.arange(len(x) - 4, len(x))
                found[volume] = np.concatenate([found[volume], new[None]])
        return x, found

    monkeypatch.setattr(optimized, "_by_netgen", faulty)
    with _refined(BLOCKS) as (mesh, _):
        better = optimized.optimize_refined(mesh, 10**6)
        assert better is not None
        assert _measures(better) == pytest.approx(_measures(mesh), rel=1e-12)
        broken = 2
        assert optimized.optimize_refined(mesh, 10**6) is None


def test_a_failure_of_gmsh_reaches_every_process(monkeypatch: pytest.MonkeyPatch) -> None:
    """It runs on process 0 only: the others must not wait for it."""

    def fails(*_: Any) -> Any:
        raise RuntimeError("no volume")

    monkeypatch.setattr(optimized, "_by_netgen", fails)
    with (
        _refined(BALLS) as (mesh, _),
        pytest.raises(SimulationError, match="Gmsh failed: no volume"),
    ):
        optimized.optimize_refined(mesh, 10**6)
