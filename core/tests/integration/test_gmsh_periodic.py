"""Periodic sides of Gmsh primitives get matching meshes (ADR 0052, decision 7).

The target side of each constraint is meshed as a copy of the source side moved
by the constraint's map, so every node of the target has one node of the source
at the mapped position: checked in Gmsh (``getPeriodicNodes``) and in the
distributed dolfinx mesh (serial and ``mpirun -n 2``).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from omphys.application.ports.simulation import SimulationError
from omphys.domain.model import SimulationModel
from omphys.infrastructure.fenicsx.constraints import require_constraints_support
from omphys.infrastructure.gmsh.primitives import GmshPrimitiveMesher
from omphys.interfaces.api import validate

pytestmark = pytest.mark.integration

pytest.importorskip("dolfinx")
pytest.importorskip("gmsh")

MODEL = """\
schema_version: 1
name: cell
geometry:
  space: 3d
  regions: [body]
  boundaries: [left, right, front, back, bottom, top]
  source:
    primitive: box
    size: [{lx} m, {ly} m, 0.3 m]
    origin: [0.1 m, -0.2 m, 0 m]
    sides: {{left: xmin, right: xmax, front: ymin, back: ymax, bottom: zmin, top: zmax}}
mesh: {{max_size: 0.11 m}}
constraints:
  cell_x: {{type: periodic, source: left, target: right, translation: [{lx} m, 0 m, 0 m]}}
  cell_y: {{type: periodic, source: front, target: back, translation: [0 m, {ly} m, 0 m]}}
materials:
  steel: {{regions: body, properties: {{thermal_conductivity: 16 W/(m*K)}}}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: [bottom], temperature: 100 degC}}
      - {{type: temperature, boundaries: [top], temperature: 0 degC}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""

LX, LY = 0.7, 0.45


def _model(tmp_path: Path) -> tuple[SimulationModel, dict[str, Any]]:
    path = tmp_path / "model.yaml"
    path.write_text(MODEL.format(lx=LX, ly=LY), encoding="utf-8")
    report = validate(path)
    assert report.model is not None, [str(p) for p in report.problems]
    import yaml

    source = yaml.safe_load(path.read_text(encoding="utf-8"))["geometry"]["source"]
    return report.model, source


def test_gmsh_pairs_the_nodes_of_periodic_faces(tmp_path: Path) -> None:
    import gmsh
    from mpi4py import MPI

    if MPI.COMM_WORLD.size > 1:
        pytest.skip("Gmsh is driven on one process here; the dolfinx test covers MPI")
    model, source = _model(tmp_path)
    plan = GmshPrimitiveMesher().plan(model, source, tmp_path)
    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        plan.build(gmsh, 2)
        found = 0
        for dim, tag in gmsh.model.getEntities(2):
            master, slaves, masters, affine = gmsh.model.mesh.getPeriodicNodes(dim, tag)
            if master == tag or not len(slaves):
                continue
            found += 1
            assert len(slaves) == len(masters)
            for slave, node in zip(slaves, masters, strict=True):
                at, _, _, _ = gmsh.model.mesh.getNode(int(slave))
                of, _, _, _ = gmsh.model.mesh.getNode(int(node))
                gap = [a - o for a, o in zip(at, of, strict=True)]
                assert gap == pytest.approx([LX, 0, 0], abs=1e-12) or gap == pytest.approx(
                    [0, LY, 0], abs=1e-12
                )
            assert affine[3] in (pytest.approx(LX), pytest.approx(0.0))
        assert found == 2  # right follows left, back follows front
    finally:
        gmsh.finalize()


def _side_points(mesh: Any, axis: int, value: float) -> Any:
    """Coordinates of the mesh nodes on the plane ``x[axis] = value``, from every process."""
    import numpy as np
    from mpi4py import MPI

    points = mesh.geometry.x[np.isclose(mesh.geometry.x[:, axis], value, atol=1e-10)]
    gathered = MPI.COMM_WORLD.allgather(points)
    every = np.vstack(gathered)
    return np.unique(np.round(every, 10), axis=0)


def test_the_dolfinx_mesh_matches_on_periodic_sides(tmp_path: Path) -> None:
    """The distributed mesh keeps the pairing (the Gmsh test is the one that needs setPeriodic:
    opposite faces of a box may happen to get congruent meshes without it)."""
    import numpy as np

    model, source = _model(tmp_path)
    meshed = GmshPrimitiveMesher().mesh(model, source, tmp_path)
    mesh = meshed.handle.mesh
    x0, y0 = 0.1, -0.2
    left = _side_points(mesh, 0, x0)
    right = _side_points(mesh, 0, x0 + LX)
    assert len(left) > 4
    shifted = np.unique(np.round(left + np.array([LX, 0.0, 0.0]), 10), axis=0)
    np.testing.assert_allclose(shifted, right, atol=1e-9)
    front = _side_points(mesh, 1, y0)
    back = _side_points(mesh, 1, y0 + LY)
    np.testing.assert_allclose(
        np.unique(np.round(front + np.array([0.0, LY, 0.0]), 10), axis=0), back, atol=1e-9
    )


def test_a_model_with_constraints_stops_before_the_solve(tmp_path: Path) -> None:
    pytest.importorskip("dolfinx_mpc")
    model, _ = _model(tmp_path)
    with pytest.raises(SimulationError, match="cell_x, cell_y: the model is valid, but solving"):
        require_constraints_support(model)
