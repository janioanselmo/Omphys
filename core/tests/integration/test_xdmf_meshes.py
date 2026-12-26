"""XDMF meshes with their data in HDF5, as dolfinx writes them (ADR 0060). Needs h5py.

- The mesh of two solids that Gmsh makes, written by dolfinx with its cell and facet tags, has
  the same cells, regions and boundaries, node by node, for orders 1 and 2.
- Data that is missing, or is not what the XML declares, is refused.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from omphys.infrastructure.gmsh.imported import load_imported
from omphys.infrastructure.gmsh.meshfile import mesh_groups
from omphys.infrastructure.io.meshes import read_mesh
from omphys.infrastructure.io.meshes.imported import MeshFileError

pytestmark = pytest.mark.integration

pytest.importorskip("dolfinx")  # first: the unit runners have gmsh without its libraries
gmsh = pytest.importorskip("gmsh")
h5py = pytest.importorskip("h5py")

Content = dict[tuple[int, str], set[frozenset[tuple[float, ...]]]]


@pytest.fixture
def session() -> Iterator[Any]:
    """Gmsh, started for the test."""
    gmsh.initialize()
    gmsh.option.setNumber("General.Terminal", 0)
    yield gmsh
    gmsh.finalize()


def _content() -> Content:
    """Elements of each physical group, by its number, each as the places of its nodes."""
    tags, x, _ = gmsh.model.mesh.getNodes()
    places = {int(t): tuple(x[3 * i : 3 * i + 3].round(9) + 0.0) for i, t in enumerate(tags)}
    content: Content = {}
    for dim, tag in gmsh.model.getPhysicalGroups():
        elements = content.setdefault((dim, gmsh.model.getPhysicalName(dim, tag)), set())
        for entity in gmsh.model.getEntitiesForPhysicalGroup(dim, tag):
            for kind, _, nodes in zip(*gmsh.model.mesh.getElements(dim, entity), strict=True):
                n = gmsh.model.mesh.getElementProperties(kind)[3]
                elements |= {
                    frozenset(places[int(k)] for k in nodes[i : i + n])
                    for i in range(0, len(nodes), n)
                }
    return content


def _write(path: Path, order: int, field: bool = True) -> None:
    """Mesh a cylinder on a box and write it with dolfinx: mesh, tags and a field in time."""
    from dolfinx import fem
    from dolfinx.io import XDMFFile
    from dolfinx.io import gmsh as gmshio
    from mpi4py import MPI

    occ = gmsh.model.occ
    occ.addBox(-1, -1, 0, 2, 2, 1)
    occ.addCylinder(0, 0, 1, 0, 0, 1, 0.7)
    occ.fragment([(3, 1)], [(3, 2)])
    occ.synchronize()
    solids = sorted((occ.getCenterOfMass(3, t)[2], t) for _, t in gmsh.model.getEntities(3))
    faces = {round(occ.getCenterOfMass(2, t)[2], 6): t for _, t in gmsh.model.getEntities(2)}
    for number, dim, entity in (
        (1, 3, solids[0][1]),
        (2, 3, solids[1][1]),
        (11, 2, faces[0.0]),
        (12, 2, faces[2.0]),
    ):
        gmsh.model.addPhysicalGroup(dim, [entity], number, name=str(number))
    gmsh.option.setNumber("Mesh.MeshSizeMax", 0.8)
    gmsh.model.mesh.generate(3)
    gmsh.model.mesh.setOrder(order)
    data = gmshio.model_to_mesh(gmsh.model, MPI.COMM_SELF, 0, gdim=3)
    data.mesh.topology.create_connectivity(2, 3)
    with XDMFFile(MPI.COMM_SELF, str(path), "w") as file:
        file.write_mesh(data.mesh)
        file.write_meshtags(data.cell_tags, data.mesh.geometry)
        file.write_meshtags(data.facet_tags, data.mesh.geometry)
        if field:
            u = fem.Function(fem.functionspace(data.mesh, ("Lagrange", order)), name="T")
            file.write_function(u, 0.0)
            file.write_function(u, 1.0)


@pytest.mark.parametrize("order", [1, 2])
def test_the_mesh_that_dolfinx_wrote(session: Any, tmp_path: Path, order: int) -> None:
    _write(tmp_path / "m.xdmf", order)
    expected = _content()
    assert set(expected) == {(3, "1"), (3, "2"), (2, "11"), (2, "12")}
    gmsh.clear()
    mesh = load_imported(gmsh, tmp_path / "m.xdmf", 3)
    assert _content() == expected
    assert mesh.skipped == {"time series": 1}
    assert mesh.data_files == [(tmp_path / "m.h5").resolve()]
    for kind in gmsh.model.mesh.getElementTypes(3):  # the middle nodes are on their edges
        points, _ = gmsh.model.mesh.getIntegrationPoints(kind, "Gauss4")
        _, determinants, _ = gmsh.model.mesh.getJacobians(kind, points)
        assert min(determinants) > 0


def test_the_groups_are_listed(session: Any, tmp_path: Path) -> None:
    _write(tmp_path / "m.xdmf", 1)
    expected = {key: len(found) for key, found in _content().items()}
    gmsh.finalize()  # mesh_groups has a session of its own
    assert {(g.dim, g.name): g.elements for g in mesh_groups(tmp_path / "m.xdmf")} == expected
    gmsh.initialize()  # for the fixture to end


MESH = """\
<Xdmf Version="3.0"><Domain><Grid Name="Grid">
<Geometry GeometryType="XY"><DataItem Dimensions="4 2" Format="HDF">m.h5:/x</DataItem></Geometry>
<Topology TopologyType="Triangle" NumberOfElements="2">
<DataItem Dimensions="2 3" Format="HDF">m.h5:/cells/nodes</DataItem></Topology>
<Attribute Name="a" Center="Cell">
<DataItem Dimensions="2" Format="HDF">m.h5:/a</DataItem></Attribute>
<Attribute Name="b" Center="Cell">
<DataItem Dimensions="2" Format="HDF">m.h5:/b</DataItem></Attribute>
</Grid></Domain></Xdmf>
"""


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    """A folder with a square of two triangles in ``m.xdmf`` and ``m.h5``."""
    with h5py.File(tmp_path / "m.h5", "w") as file:
        file["x"] = [[0.0, 0.0], [1.0, 0.0], [1.0, 1.0], [0.0, 1.0]]
        file.create_dataset("cells/nodes", data=[[0, 1, 2], [0, 2, 3]], compression="gzip")
        file["a"] = [5, 6]
        file["b"] = [0.5, 1.5]
    with h5py.File(tmp_path / "other.h5", "w") as file:
        file["x"] = [[0.0, 0.0], [2.0, 0.0], [2.0, 2.0], [0.0, 2.0]]
    (tmp_path / "m.xdmf").write_text(MESH, encoding="utf-8")
    return tmp_path


def test_the_data_says_which_arrays_are_integer(folder: Path) -> None:
    """The XML says no type here, as dolfinx leaves it out."""
    mesh = read_mesh(folder / "m.xdmf")
    assert mesh.groups == {"5": [0], "6": [1]}
    assert mesh.points[2] == (1.0, 1.0, 0.0)


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ("m.h5:/x", "m.h5:/y", "m.h5 has no dataset /y"),
        ("m.h5:/x", "m.h5:/cells", "/cells of m.h5 is not a dataset"),
        ('"4 2"', '"3 2"', "the geometry should be 3 x 2 and its data is 4 x 2"),
        ('"4 2"', '"9 2"', "the geometry should be 9 x 2 and its data is 4 x 2"),
        ("m.h5:/cells/nodes", "m.h5:/real", "the topology of Grid has data of type float64"),
        ("m.h5:/x", "m.h5:/link", "/link of m.h5 has its data in another file"),
        ("m.h5:/x", "m.xdmf:/x", "cannot read m.xdmf"),
    ],
)
def test_data_that_is_not_as_declared(folder: Path, old: str, new: str, message: str) -> None:
    with h5py.File(folder / "m.h5", "a") as file:
        file["real"] = [[0.0, 1.0, 2.0], [0.0, 2.0, 3.0]]
        file["link"] = h5py.ExternalLink("other.h5", "/x")
    assert old in MESH
    (folder / "m.xdmf").write_text(MESH.replace(old, new, 1), encoding="utf-8")
    with pytest.raises(MeshFileError, match=message):
        read_mesh(folder / "m.xdmf")
