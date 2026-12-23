"""Elasticity on a mesh of another program is that on the ``.msh`` of the same mesh (ADR 0060).

A bar of two materials, fixed at one end and loaded across at the other; Gmsh writes the
mesh to each format. Also under ``mpirun -n 2``.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

pytest.importorskip("vtkmodules")

MODEL = """\
schema_version: 1
name: bar
geometry:
  space: 3d
  regions: [root, tip]
  boundaries: [wall, end]
  source: {source}
materials:
  steel: {{regions: root, properties: {{youngs_modulus: 200 GPa, poissons_ratio: 0.3}}}}
  copper: {{regions: tip, properties: {{youngs_modulus: 110 GPa, poissons_ratio: 0.34}}}}
physics:
  solid:
    type: solid_mechanics
    boundary_conditions:
      - {{type: fixed, boundaries: wall}}
      - {{type: traction, boundaries: end, traction_x: 5 MPa, traction_z: 1 MPa}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""


def _to_vtu(folder: Path) -> None:
    """Write ``m.vtk`` as ``m.vtu`` with VTK; Gmsh does not write it."""
    from vtkmodules.vtkIOLegacy import vtkUnstructuredGridReader
    from vtkmodules.vtkIOXML import vtkXMLUnstructuredGridWriter

    reader, writer = vtkUnstructuredGridReader(), vtkXMLUnstructuredGridWriter()
    reader.ReadAllScalarsOn()
    reader.SetFileName(str(folder / "m.vtk"))
    writer.SetInputConnection(reader.GetOutputPort())
    writer.SetFileName(str(folder / "m.vtu"))
    assert writer.Write() == 1


def _write_meshes(folder: Path, order: int) -> dict[str, int]:
    """Write the mesh to every format; return the number of each group."""
    import gmsh

    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        occ = gmsh.model.occ
        occ.addBox(0, 0, 0, 20, 10, 10)
        occ.addBox(20, 0, 0, 30, 10, 10)
        occ.fragment([(3, 1)], [(3, 2)])
        occ.synchronize()
        solids = sorted((occ.getCenterOfMass(3, t)[0], t) for _, t in gmsh.model.getEntities(3))
        faces = {round(occ.getCenterOfMass(2, t)[0], 6): t for _, t in gmsh.model.getEntities(2)}
        groups = {"root": solids[0][1], "tip": solids[1][1]}
        groups |= {"wall": faces[0.0], "end": faces[50.0]}
        for name, tag in groups.items():
            dim = 3 if name in ("root", "tip") else 2
            groups[name] = gmsh.model.addPhysicalGroup(dim, [tag], name=name)
        gmsh.option.setNumber("Mesh.MeshSizeMax", 6)
        gmsh.model.mesh.generate(3)
        gmsh.model.mesh.setOrder(order)
        gmsh.write(str(folder / "m.msh"))
        gmsh.write(str(folder / "m.inp"))
        gmsh.option.setNumber("Mesh.SaveElementTagType", 2)  # the number of the group
        gmsh.option.setNumber("Mesh.BdfFieldFormat", 2)  # large fields
        gmsh.write(str(folder / "m.bdf"))
        gmsh.option.setNumber("Mesh.SaveAll", 1)
        gmsh.write(str(folder / "m.vtk"))
        _to_vtu(folder)
        return groups
    finally:
        gmsh.finalize()


@pytest.mark.parametrize("order", [1, 2])
def test_the_solution_does_not_depend_on_the_format(
    write_model: Callable[[str, str], Path], shared_dir: Path, order: int
) -> None:
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    groups = comm.bcast(_write_meshes(shared_dir, order) if comm.rank == 0 else None, root=0)
    values: dict[str, list[float]] = {}
    for suffix in ("msh", "inp", "bdf", "vtk", "vtu"):
        source: dict[str, Any] = {"mesh": f"m.{suffix}", "unit": "mm"}
        if suffix in ("bdf", "vtk", "vtu"):
            source["regions"] = {n: str(groups[n]) for n in ("root", "tip")}
            source["boundaries"] = {n: str(groups[n]) for n in ("wall", "end")}
        text = MODEL.format(source=str(source).replace("'", '"'))
        report = run(write_model(suffix, text), shared_dir / suffix)
        assert report.ok, [str(p) for p in report.problems]
        assert report.result is not None
        values[suffix] = [f.maximum for f in report.result.fields]
    assert values["msh"][0] > 1e-7  # it bends
    for suffix, found in values.items():
        tolerance = 1e-7 if suffix == "bdf" else 1e-8  # Gmsh writes it with 10 digits
        assert found == pytest.approx(values["msh"], rel=tolerance), suffix
