"""A plate of two layers on ready-made meshes whose faces are named by place (ADR 0060).

The sides and the joint, where a surface heat source acts, are selected by plane (3D) or line
(2D). The solution is the analytic one, and that on the ``.msh`` with groups for the same
faces. Also under ``mpirun -n 2``.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

SIDE = 10.0  # mm
LAYERS = (2.0, 3.0)  # mm
CONDUCTIVITY = (1.0, 4.0)  # W/(m K)
HOT, COLD, SOURCE = 400.0, 300.0, 2e4  # K, K, W/m^2

MODEL = """\
schema_version: 1
name: two-layers
geometry:
  space: {space}
  regions: [base, top]
  boundaries: [hot, cold]
  interfaces: {{joint: {{between: [base, top]}}}}
  source: {source}
materials:
  a: {{regions: base, properties: {{thermal_conductivity: 1 W/(m*K)}}}}
  b: {{regions: top, properties: {{thermal_conductivity: 4 W/(m*K)}}}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: hot, temperature: 400 K}}
      - {{type: temperature, boundaries: cold, temperature: 300 K}}
      - {{type: surface_heat_source, boundaries: joint, heat_flux: 2e4 W/m^2}}
studies:
  main: {{steps: [{{type: stationary}}]}}
probes:
  joint: {{point: [{point}]}}
"""


def _write_meshes(folder: Path, dim: int, order: int) -> dict[str, int]:
    """Write the plate, in mm, to each format; return the number of each group."""
    import gmsh

    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        occ = gmsh.model.occ
        first, second = LAYERS
        if dim == 3:
            occ.addBox(0, 0, 0, SIDE, SIDE, first)
            occ.addBox(0, 0, first, SIDE, SIDE, second)
        else:
            occ.addRectangle(0, 0, 0, SIDE, first)
            occ.addRectangle(0, first, 0, SIDE, second)
        occ.fragment([(dim, 1)], [(dim, 2)])
        occ.synchronize()

        def height(d: int, tag: int) -> float:
            return round(float(occ.getCenterOfMass(d, tag)[dim - 1]), 6)

        bodies = sorted((height(dim, t), t) for _, t in gmsh.model.getEntities(dim))
        faces = {height(dim - 1, t): t for _, t in gmsh.model.getEntities(dim - 1)}
        groups = {"base": bodies[0][1], "top": bodies[1][1]}
        groups |= {"Hot": faces[0.0], "Joint": faces[first], "Cold": faces[first + second]}
        for name, tag in groups.items():
            d = dim if name in ("base", "top") else dim - 1
            groups[name] = gmsh.model.addPhysicalGroup(d, [tag], name=name)
        gmsh.option.setNumber("Mesh.MeshSizeMax", 2.0)
        gmsh.model.mesh.generate(dim)
        gmsh.model.mesh.setOrder(order)
        gmsh.write(str(folder / "m.msh"))
        gmsh.write(str(folder / "m.inp"))
        gmsh.option.setNumber("Mesh.SaveElementTagType", 2)  # the number of the group
        gmsh.option.setNumber("Mesh.BdfFieldFormat", 2)  # large fields
        gmsh.write(str(folder / "m.bdf"))
        gmsh.option.setNumber("Mesh.SaveAll", 1)
        gmsh.write(str(folder / "m.vtk"))
        return groups
    finally:
        gmsh.finalize()


@pytest.mark.parametrize("order", [1, 2])
@pytest.mark.parametrize("dim", [2, 3])
def test_two_layers(
    write_model: Callable[[str, str], Path], shared_dir: Path, dim: int, order: int
) -> None:
    pytest.importorskip("vtkmodules")
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    groups = comm.bcast(_write_meshes(shared_dir, dim, order) if comm.rank == 0 else None, root=0)
    kind, axis = ("plane", "z") if dim == 3 else ("line", "y")
    by_place = {
        "boundaries": {"hot": {kind: {axis: "0 m"}}, "cold": {kind: {axis: "0.5 cm"}}},
        "interfaces": {"joint": {kind: {axis: "2 mm"}}},
    }
    by_group = {
        "boundaries": {"hot": "Hot", "cold": "Cold"},
        "interfaces": {"joint": "Joint"},
    }
    values: dict[str, list[float]] = {}
    for case, suffix in (("groups", "msh"), *((s, s) for s in ("msh", "inp", "bdf", "vtk"))):
        source: dict[str, Any] = {"mesh": f"m.{suffix}", "unit": "mm"}
        source |= by_group if case == "groups" else by_place
        if suffix in ("bdf", "vtk"):
            source["regions"] = {n: str(groups[n]) for n in ("base", "top")}
        point = "3 mm, 4 mm, 2 mm" if dim == 3 else "3 mm, 2 mm"
        text = MODEL.format(space=f"{dim}d", source=str(source).replace("'", '"'), point=point)
        report = run(write_model(case, text), shared_dir / case)
        assert report.ok, [str(p) for p in report.problems]
        assert report.result is not None
        flows = [q.value for q in report.result.boundary_quantities]
        assert len(flows) >= 2
        [probe] = report.result.probes
        values[case] = [probe.minimum, *flows]
        geometry = report.manifest["geometry"]
        key, side = ("area_m2", 1e-4) if dim == 3 else ("length_m", 1e-2)
        for entry in (*geometry["boundaries"].values(), *geometry["interfaces"].values()):
            assert entry[key] == pytest.approx(side, rel=1e-8)
    conductance = [k / (1e-3 * d) for k, d in zip(CONDUCTIVITY, LAYERS, strict=True)]
    joint = (HOT * conductance[0] + COLD * conductance[1] + SOURCE) / sum(conductance)
    size = 1e-4 if dim == 3 else 1e-2  # m^2, or m (per metre of depth)
    exact = {(HOT - joint) * conductance[0] * size, (joint - COLD) * conductance[1] * size}
    for case, found in values.items():
        assert found[0] == pytest.approx(joint, rel=1e-8), case
        sides = {round(abs(v), 12) for v in found[1:]}
        for flow in exact:
            assert min(abs(v - abs(flow)) for v in sides) < 1e-6 * abs(flow), case
        assert found == pytest.approx(values["groups"], rel=1e-7), case
