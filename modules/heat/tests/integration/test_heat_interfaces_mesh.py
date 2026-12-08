"""Interfaces between regions on the mesh (ADR 0020, PR 2): every source, serial and MPI.

The meshers tag the facets between two regions after distribution, from the
cell tags, so each check here is the same with ``mpirun -n 2``: facet
counts, areas (lengths in 2D) and ``∫ 1 dS`` over the interface, which loses
the facets on a process boundary unless the mesh is ghosted across shared
facets (``GhostMode.shared_facet``).

- STEP, a plate under an insulation layer: every shared face by default
  (10 mm x 10 mm); the insulation split in two solids, one interface on each
  half, selected with ``box``; selectors on outer faces, regions that do not
  touch and a boundary on a shared face are refused on every process.
- Gmsh mesh file, two rectangles side by side: the shared edge by default
  and by a physical group; a group on the outer edge is refused.
- STL, two cubes sharing a face: by default and by ``plane``.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml

from omphys.application.ports.simulation import MeshedGeometry, SimulationError
from omphys.infrastructure.gmsh.mesher import GmshMesher
from omphys.interfaces.api import validate

pytestmark = pytest.mark.integration

Box = tuple[str, tuple[float, ...], tuple[float, ...]]

MODEL = """\
schema_version: 1
name: {name}
geometry:
  space: {space}
  regions: [{regions}]
  boundaries: [{boundaries}]
  interfaces:
{interfaces}
  source:
{source}
mesh: {{max_size: {size}}}
materials:
  m: {{regions: [{regions}], properties: {{thermal_conductivity: 1 W/(m*K)}}}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: [{first_boundary}], temperature: 300 K}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""


def _indent(text: str, spaces: int) -> str:
    return "\n".join(" " * spaces + line for line in text.strip().splitlines())


def _mesh(
    write_model: Callable[[str, str], Path],
    name: str,
    *,
    interfaces: str,
    source: str,
    regions: str = "plate, insulation",
    boundaries: str = "heated",
    space: str = "3d",
    size: str = "2.5 mm",
) -> MeshedGeometry:
    text = MODEL.format(
        name=name,
        space=space,
        regions=regions,
        boundaries=boundaries,
        interfaces=_indent(interfaces, 4),
        source=_indent(source, 4),
        size=size,
        first_boundary=boundaries.split(",")[0],
    )
    path = write_model(name, text)
    report = validate(path)
    assert report.model is not None, [str(p) for p in report.problems]
    source_doc = yaml.safe_load(path.read_text(encoding="utf-8"))["geometry"]["source"]
    return GmshMesher().mesh(report.model, source_doc, path.parent)


def _integral(meshed: MeshedGeometry, measure: str, tag: int) -> float:
    """``∫ 1`` over the facets tagged ``tag``, with ``dS`` (interior) or ``ds`` (exterior)."""
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    data = meshed.handle
    dm = ufl.Measure(measure, domain=data.mesh, subdomain_data=data.facet_tags)
    one = fem.Constant(data.mesh, 1.0)
    form = fem.form(one * dm(tag) if measure == "ds" else one("+") * dm(tag))
    return float(data.mesh.comm.allreduce(fem.assemble_scalar(form), op=MPI.SUM))


def _tagged(meshed: MeshedGeometry, tag: int) -> int:
    """Number of owned facets with ``tag``, over all processes."""
    from mpi4py import MPI

    data = meshed.handle
    owned = data.mesh.topology.index_map(data.mesh.topology.dim - 1).size_local
    facets = data.facet_tags.find(tag)
    return int(data.mesh.comm.allreduce(int((facets < owned).sum()), op=MPI.SUM))


# ----------------------------------------------------------------------------- STEP

LAYERS: list[Box] = [
    ("Plate", (0, 0, 0), (10, 10, 1)),
    ("Insulation", (0, 0, 1), (10, 10, 2)),
]
SPLIT: list[Box] = [
    ("Plate", (0, 0, 0), (10, 10, 1)),
    ("Left", (0, 0, 1), (5, 10, 2)),
    ("Right", (5, 0, 1), (5, 10, 2)),
]
STEP_SOURCE = """\
cad: {cad}
regions: {regions}
boundaries:
  heated: {{plane: {{z: 0 m}}}}
"""


def test_step_interface_takes_every_shared_face(
    step_file: Callable[[str, list[Box]], Path], write_model: Callable[[str, str], Path]
) -> None:
    cad = step_file("layers_if", LAYERS)
    meshed = _mesh(
        write_model,
        "layers_if",
        interfaces="joint: {between: [plate, insulation]}",
        source=STEP_SOURCE.format(cad=cad.name, regions="{plate: Plate, insulation: Insulation}"),
    )
    tag = meshed.interface_tags["joint"]
    assert tag not in meshed.boundary_tags.values()
    entry = meshed.report["interfaces"]["joint"]
    assert entry["between"] == ["plate", "insulation"]
    assert "selector" not in entry
    assert entry["area_m2"] == pytest.approx(1e-4, rel=1e-12)
    assert entry["facets"] == _tagged(meshed, tag) > 0
    assert _integral(meshed, "dS", tag) == pytest.approx(1e-4, rel=1e-12)
    # The outer boundary keeps its facets and tag.
    assert _integral(meshed, "ds", meshed.boundary_tags["heated"]) == pytest.approx(1e-4)


def test_step_interfaces_restricted_by_box(
    step_file: Callable[[str, list[Box]], Path], write_model: Callable[[str, str], Path]
) -> None:
    cad = step_file("split_if", SPLIT)
    source = STEP_SOURCE.format(
        cad=cad.name, regions="{plate: Plate, insulation: [Left, Right]}"
    ) + (
        "interfaces:\n"
        "  west: {box: [[0 m, 0 m, 1 mm], [5 mm, 10 mm, 1 mm]]}\n"
        "  east: {box: [[5 mm, 0 m, 1 mm], [10 mm, 10 mm, 1 mm]]}\n"
    )
    meshed = _mesh(
        write_model,
        "split_if",
        interfaces="west: {between: [plate, insulation]}\neast: {between: [insulation, plate]}",
        source=source,
    )
    west = meshed.report["interfaces"]["west"]
    assert west["selector"] == {"box": [["0 m", "0 m", "1 mm"], ["5 mm", "10 mm", "1 mm"]]}
    for name in ("west", "east"):
        entry = meshed.report["interfaces"][name]
        assert entry["area_m2"] == pytest.approx(5e-5, rel=1e-12)
        assert _integral(meshed, "dS", meshed.interface_tags[name]) == pytest.approx(5e-5)
    assert meshed.report["interfaces"]["east"]["between"] == ["insulation", "plate"]


def test_step_selector_off_the_interface_is_refused(
    step_file: Callable[[str, list[Box]], Path], write_model: Callable[[str, str], Path]
) -> None:
    cad = step_file("off_if", LAYERS)
    source = STEP_SOURCE.format(cad=cad.name, regions="{plate: Plate, insulation: Insulation}") + (
        "interfaces:\n  joint: {plane: {z: 0 m}}\n"
    )
    with pytest.raises(SimulationError, match=r"interface joint: no CAD face between plate"):
        _mesh(
            write_model,
            "off_if",
            interfaces="joint: {between: [plate, insulation]}",
            source=source,
        )


def test_step_regions_that_do_not_touch_are_refused(
    step_file: Callable[[str, list[Box]], Path], write_model: Callable[[str, str], Path]
) -> None:
    cad = step_file(
        "apart_if", [("Plate", (0, 0, 0), (10, 10, 1)), ("Lid", (0, 0, 3), (10, 10, 1))]
    )
    with pytest.raises(
        SimulationError, match=r"interface joint: no facet between plate and lid; they share no"
    ):
        _mesh(
            write_model,
            "apart_if",
            regions="plate, lid",
            interfaces="joint: {between: [plate, lid]}",
            source=STEP_SOURCE.format(cad=cad.name, regions="{plate: Plate, lid: Lid}"),
        )


def test_step_boundary_on_a_shared_face_points_to_interfaces(
    step_file: Callable[[str, list[Box]], Path], write_model: Callable[[str, str], Path]
) -> None:
    cad = step_file("inner_if", LAYERS)
    source = STEP_SOURCE.format(
        cad=cad.name, regions="{plate: Plate, insulation: Insulation}"
    ).replace("heated: {plane: {z: 0 m}}", "heated: {plane: {z: 1 mm}}")
    with pytest.raises(SimulationError, match=r"declare a face between two regions under"):
        _mesh(
            write_model,
            "inner_if",
            interfaces="joint: {between: [plate, insulation]}",
            source=source,
        )


# ----------------------------------------------------------------------------- mesh file


def _two_rectangles(path: Path) -> None:
    """Rectangles 0..10 and 10..20 mm by 5 mm: left, right, seam (x = 10), edge (x = 0), top."""
    import gmsh

    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.add("two")
        a = gmsh.model.occ.addRectangle(0, 0, 0, 0.010, 0.005)
        b = gmsh.model.occ.addRectangle(0.010, 0, 0, 0.010, 0.005)
        gmsh.model.occ.fragment([(2, a)], [(2, b)])
        gmsh.model.occ.synchronize()
        gmsh.model.addPhysicalGroup(2, [a], name="left")
        gmsh.model.addPhysicalGroup(2, [b], name="right")
        lines = {
            tag: gmsh.model.occ.getCenterOfMass(1, tag) for _, tag in gmsh.model.getEntities(1)
        }
        seam = [t for t, c in lines.items() if abs(c[0] - 0.010) < 1e-9]
        edge = [t for t, c in lines.items() if abs(c[0]) < 1e-9]
        gmsh.model.addPhysicalGroup(1, seam, name="seam")
        gmsh.model.addPhysicalGroup(1, edge, name="edge")
        top = [t for t, c in lines.items() if abs(c[1] - 0.005) < 1e-9]
        gmsh.model.addPhysicalGroup(1, top, name="top")
        gmsh.option.setNumber("Mesh.CharacteristicLengthMax", 0.001)
        gmsh.model.mesh.generate(2)
        gmsh.write(str(path))
    finally:
        gmsh.finalize()


@pytest.fixture
def two_rectangles(shared_dir: Path) -> Path:
    from mpi4py import MPI

    path = shared_dir / "two.msh"
    if MPI.COMM_WORLD.rank == 0:
        _two_rectangles(path)
    MPI.COMM_WORLD.barrier()
    return path


@pytest.mark.parametrize("selected", [False, True])
def test_mesh_file_interface(
    two_rectangles: Path, write_model: Callable[[str, str], Path], selected: bool
) -> None:
    source = f"mesh: {two_rectangles.name}\nboundaries: {{heated: edge}}\n"
    if selected:
        source += "interfaces: {joint: seam}\n"
    meshed = _mesh(
        write_model,
        f"two_{selected}",
        space="2d",
        regions="left, right",
        interfaces="joint: {between: [left, right]}",
        source=source,
        size="1 mm",
    )
    entry = meshed.report["interfaces"]["joint"]
    assert entry["length_m"] == pytest.approx(0.005, rel=1e-12)
    assert entry.get("selector") == (["seam"] if selected else None)
    assert _integral(meshed, "dS", meshed.interface_tags["joint"]) == pytest.approx(0.005)
    assert _integral(meshed, "ds", meshed.boundary_tags["heated"]) == pytest.approx(0.005)


@pytest.mark.parametrize(
    ("group", "message"),
    [
        (
            "top",
            r"interface joint: \d+ facet\(s\) selected by geometry.source.interfaces.joint "
            r"are not between left and right",
        ),
        ("edge", r"mesh entity \(1, \d+\) is in both boundary heated and interface joint"),
    ],
)
def test_mesh_file_group_off_the_interface_is_refused(
    two_rectangles: Path, write_model: Callable[[str, str], Path], group: str, message: str
) -> None:
    source = (
        f"mesh: {two_rectangles.name}\nboundaries: {{heated: edge}}\n"
        f"interfaces: {{joint: {group}}}\n"
    )
    with pytest.raises(SimulationError, match=message):
        _mesh(
            write_model,
            f"two_off_{group}",
            space="2d",
            regions="left, right",
            interfaces="joint: {between: [left, right]}",
            source=source,
            size="1 mm",
        )


# ----------------------------------------------------------------------------- STL

Point = tuple[float, float, float]


def _box_facets(low: Point, high: Point) -> list[tuple[Point, Point, Point]]:
    """Twelve outward facets of a box; faces of touching boxes share the same diagonal."""
    (x0, y0, z0), (x1, y1, z1) = low, high
    v = [(x, y, z) for z in (z0, z1) for y in (y0, y1) for x in (x0, x1)]
    quads = [(0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5)]
    return [t for a, b, c, d in quads for t in ((v[a], v[b], v[c]), (v[a], v[c], v[d]))]


@pytest.fixture
def two_cubes(shared_dir: Path) -> Path:
    from mpi4py import MPI

    path = shared_dir / "cubes.stl"
    if MPI.COMM_WORLD.rank == 0:
        lines: list[str] = []
        for name, low, high in (
            ("Lower", (0, 0, 0), (10, 10, 10)),
            ("Upper", (0, 0, 10), (10, 10, 20)),
        ):
            lines.append(f"solid {name}")
            for facet in _box_facets(low, high):
                lines += ["  facet normal 0 0 0", "    outer loop"]
                lines += [f"      vertex {x:g} {y:g} {z:g}" for x, y, z in facet]
                lines += ["    endloop", "  endfacet"]
            lines.append(f"endsolid {name}")
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    MPI.COMM_WORLD.barrier()
    return path


@pytest.mark.parametrize("selected", [False, True])
def test_stl_interface(
    two_cubes: Path, write_model: Callable[[str, str], Path], selected: bool
) -> None:
    source = (
        f"cad: {two_cubes.name}\nunit: mm\nregions: {{lower: Lower, upper: Upper}}\n"
        "boundaries: {heated: {plane: {z: 0 m}}}\n"
    )
    if selected:
        source += "interfaces: {joint: {plane: {z: 10 mm}}}\n"
    meshed = _mesh(
        write_model,
        f"cubes_{selected}",
        regions="lower, upper",
        interfaces="joint: {between: [upper, lower]}",
        source=source,
        size="4 mm",
    )
    entry: dict[str, Any] = meshed.report["interfaces"]["joint"]
    assert entry["between"] == ["upper", "lower"]
    assert entry["area_m2"] == pytest.approx(1e-4, rel=1e-12)
    assert _integral(meshed, "dS", meshed.interface_tags["joint"]) == pytest.approx(1e-4)
