"""Conduction on a mesh of another program is that on the ``.msh`` of the same mesh (ADR 0060).

Two solids of different conductivity, one a cylinder, heated from below and cooled by
convection on top. Gmsh writes the mesh, in cm, to each format. Also under ``mpirun -n 2``.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.infrastructure.io.geometry_files import HashedGeometryFiles
from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

pytest.importorskip("vtkmodules")

MODEL = """\
schema_version: 1
name: two-solids
geometry:
  space: 3d
  regions: [base, top]
  boundaries: [hot, cold]
  source: {source}
materials:
  steel: {{regions: base, properties: {{thermal_conductivity: 16 W/(m*K)}}}}
  copper: {{regions: top, properties: {{thermal_conductivity: 400 W/(m*K)}}}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: hot, temperature: 400 K}}
      - type: convection
        boundaries: cold
        heat_transfer_coefficient: 5000 W/(m^2*K)
        external_temperature: 300 K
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
        occ.addBox(-1, -1, 0, 2, 2, 1)
        occ.addCylinder(0, 0, 1, 0, 0, 1, 0.7)
        occ.fragment([(3, 1)], [(3, 2)])
        occ.synchronize()
        solids = sorted((occ.getCenterOfMass(3, t)[2], t) for _, t in gmsh.model.getEntities(3))
        faces = {round(occ.getCenterOfMass(2, t)[2], 6): t for _, t in gmsh.model.getEntities(2)}
        groups = {"base": solids[0][1], "top": solids[1][1]}
        groups |= {"hot": faces[0.0], "cold": faces[2.0]}
        for name, tag in groups.items():
            dim = 3 if name in ("base", "top") else 2
            groups[name] = gmsh.model.addPhysicalGroup(dim, [tag], name=name)
        gmsh.option.setNumber("Mesh.MeshSizeMax", 0.6)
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
        source: dict[str, Any] = {"mesh": f"m.{suffix}", "unit": "cm"}
        if suffix in ("bdf", "vtk", "vtu"):
            source["regions"] = {n: str(groups[n]) for n in ("base", "top")}
            source["boundaries"] = {n: str(groups[n]) for n in ("hot", "cold")}
        text = MODEL.format(source=str(source).replace("'", '"'))
        report = run(write_model(suffix, text), shared_dir / suffix)
        assert report.ok, [str(p) for p in report.problems]
        assert report.result is not None
        [field] = report.result.fields
        flows = [q.value for q in report.result.boundary_quantities]
        assert flows
        values[suffix] = [field.minimum, field.maximum, *flows]
        assert report.manifest["mesh"]["cells"] > 50
    assert values["msh"][0] < 399  # there is a gradient
    for suffix, found in values.items():
        tolerance = 1e-8 if suffix == "bdf" else 1e-10  # Gmsh writes it with 10 digits
        assert found == pytest.approx(values["msh"], rel=tolerance), suffix


@pytest.mark.parametrize("order", [1, 2])
def test_the_mesh_that_dolfinx_writes(
    write_model: Callable[[str, str], Path], shared_dir: Path, order: int
) -> None:
    """The ``.msh``, written by dolfinx to XDMF (by both processes under MPI), solves the same."""
    pytest.importorskip("h5py")
    from dolfinx.io import XDMFFile
    from dolfinx.io import gmsh as gmshio
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    groups = comm.bcast(_write_meshes(shared_dir, order) if comm.rank == 0 else None, root=0)
    data = gmshio.read_from_msh(shared_dir / "m.msh", comm, 0, gdim=3)
    data.mesh.topology.create_connectivity(2, 3)
    with XDMFFile(comm, str(shared_dir / "m.xdmf"), "w") as file:
        file.write_mesh(data.mesh)
        file.write_meshtags(data.cell_tags, data.mesh.geometry)
        file.write_meshtags(data.facet_tags, data.mesh.geometry)
    values = []
    for suffix in ("msh", "xdmf"):
        source: dict[str, Any] = {"mesh": f"m.{suffix}", "unit": "cm"}
        if suffix == "xdmf":
            source["regions"] = {n: str(groups[n]) for n in ("base", "top")}
            source["boundaries"] = {n: str(groups[n]) for n in ("hot", "cold")}
        text = MODEL.format(source=str(source).replace("'", '"'))
        report = run(write_model(suffix, text), shared_dir / suffix)
        assert report.ok, [str(p) for p in report.problems]
        assert report.result is not None
        [field] = report.result.fields
        flows = [q.value for q in report.result.boundary_quantities]
        assert flows
        values.append([field.minimum, field.maximum, *flows])
    assert values[0][0] < 399  # there is a gradient
    assert values[1] == pytest.approx(values[0], rel=1e-10)
    [data_file] = report.manifest["geometry"]["data_files"]
    assert Path(data_file["file"]).name == "m.h5"
    now = HashedGeometryFiles().inputs({"mesh": "m.xdmf"}, shared_dir)  # what a sweep compares
    assert now.files == (("m.xdmf", report.manifest["geometry"]["sha256"]),)
    assert now.data_files == (("m.h5", data_file["sha256"]),)


@pytest.mark.parametrize("space", ["1d", "2d"])
def test_a_wall_of_two_layers_made_in_dolfinx(
    write_model: Callable[[str, str], Path], shared_dir: Path, space: str
) -> None:
    """Meshed and tagged with dolfinx alone: the flux is that of the resistances in series."""
    pytest.importorskip("h5py")
    import numpy as np
    from dolfinx import mesh as dmesh
    from dolfinx.io import XDMFFile
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    if space == "1d":
        wall = dmesh.create_unit_interval(comm, 8)
    else:
        wall = dmesh.create_unit_square(comm, 8, 3)
    dim = wall.topology.dim
    wall.topology.create_connectivity(dim - 1, dim)
    cells = np.arange(wall.topology.index_map(dim).size_local, dtype=np.int32)
    layer = np.where(dmesh.compute_midpoints(wall, dim, cells)[:, 0] < 0.5, 1, 2)
    ends = [
        dmesh.locate_entities_boundary(wall, dim - 1, lambda x, at=at: np.isclose(x[0], at))
        for at in (0.0, 1.0)
    ]
    facets = np.concatenate(ends).astype(np.int32)
    sides = np.repeat([1, 2], [len(e) for e in ends])  # the numbers of the layers, on purpose
    order = np.argsort(facets)
    with XDMFFile(comm, str(shared_dir / "w.xdmf"), "w") as file:
        file.write_mesh(wall)
        for name, d, entities, numbers in (
            ("layers", dim, cells, layer),
            ("sides", dim - 1, facets[order], sides[order]),
        ):
            tags = dmesh.meshtags(wall, d, entities, numbers.astype(np.int32))
            tags.name = name
            file.write_meshtags(tags, wall.geometry)
    point = "0.5 m" if space == "1d" else "0.5 m, 0.5 m"
    groups = '{base: "1", top: "2"}, boundaries: {hot: "1", cold: "2"}'
    text = f"""\
schema_version: 1
name: wall
geometry:
  space: {space}
  regions: [base, top]
  boundaries: [hot, cold]
  source: {{mesh: w.xdmf, unit: m, regions: {groups}}}
materials:
  a: {{regions: base, properties: {{thermal_conductivity: 1 W/(m*K)}}}}
  b: {{regions: top, properties: {{thermal_conductivity: 3 W/(m*K)}}}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: hot, temperature: 400 K}}
      - {{type: temperature, boundaries: cold, temperature: 300 K}}
studies:
  main: {{steps: [{{type: stationary}}]}}
probes:
  middle: {{point: [{point}]}}
"""
    report = run(write_model("wall", text), shared_dir / "wall")
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    flux = 100 / (0.5 / 1 + 0.5 / 3)
    flows = [abs(q.value) for q in report.result.boundary_quantities]
    assert flows == pytest.approx([flux] * len(flows), rel=1e-10)
    assert len(flows) >= 2
    [probe] = report.result.probes
    assert probe.minimum == pytest.approx(400 - flux * 0.5, rel=1e-10)
