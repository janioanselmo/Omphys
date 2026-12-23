"""STL geometry end to end: closed shells as solids, named solids as regions, errors.

- A box slab with fixed temperatures on two planes: the temperature is linear
  in z, so P1 is exact at the probes (ASCII and binary STL).
- Two named solids (one file, or one file each) sharing a face: a layered
  wall, heated through z = 0 and held at 300 K at z = 3 mm; the temperature is
  piecewise linear and T_max = T_cold + q (L1/k1 + L2/k2).
- A many-sided prism held at two temperatures at its ends: its side is one
  face around the axis (a tube), which Gmsh must split to mesh; the mesh
  cuts across the side facets, so the temperature is only close to linear,
  while the volume and end areas reported come from the facets exactly.
- A cylinder meshed and written by Gmsh: its facets tilt off the axis, so the
  temperature is only close to linear, and the volume is a bit smaller.
- Open surfaces, overlapping solids, a face between solids taken as a
  boundary, missing units and selectors that match nothing are reported on
  every MPI process.
"""

from __future__ import annotations

import math
import struct
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import cad_entities, run

pytestmark = pytest.mark.integration

Point = tuple[float, float, float]
Triangle = tuple[Point, Point, Point]


def box_facets(low: Point, high: Point) -> list[Triangle]:
    """Twelve outward facets of a box; faces of touching boxes share the same diagonal."""
    (x0, y0, z0), (x1, y1, z1) = low, high
    v = [(x, y, z) for z in (z0, z1) for y in (y0, y1) for x in (x0, x1)]
    quads = [(0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5)]
    return [t for a, b, c, d in quads for t in ((v[a], v[b], v[c]), (v[a], v[c], v[d]))]


def prism_facets(sides: int, radius: float, length: float) -> list[Triangle]:
    """A regular polygon of ``sides`` around the z axis, extruded from z = 0 to ``length``.

    Its side facets are parallel to z, so a temperature that varies along z
    only is exact for it, whatever the number of sides.
    """
    ring = [
        (radius * math.cos(2 * math.pi * k / sides), radius * math.sin(2 * math.pi * k / sides))
        for k in range(sides)
    ]
    facets: list[Triangle] = []
    for k in range(sides):
        (x0, y0), (x1, y1) = ring[k], ring[(k + 1) % sides]
        facets.append(((0, 0, 0), (x1, y1, 0), (x0, y0, 0)))
        facets.append(((0, 0, length), (x0, y0, length), (x1, y1, length)))
        facets.append(((x0, y0, 0), (x1, y1, 0), (x1, y1, length)))
        facets.append(((x0, y0, 0), (x1, y1, length), (x0, y0, length)))
    return facets


def ascii_stl(solids: list[tuple[str, list[Triangle]]]) -> str:
    lines = []
    for name, facets in solids:
        lines.append(f"solid {name}")
        for facet in facets:
            lines += ["  facet normal 0 0 0", "    outer loop"]
            lines += [f"      vertex {x:.9g} {y:.9g} {z:.9g}" for x, y, z in facet]
            lines += ["    endloop", "  endfacet"]
        lines.append(f"endsolid {name}")
    return "\n".join(lines) + "\n"


def binary_stl(facets: list[Triangle]) -> bytes:
    data = bytearray(b"binary STL written by the Omphys tests".ljust(80))
    data += struct.pack("<I", len(facets))
    for facet in facets:
        data += struct.pack("<12fH", 0, 0, 0, *(c for p in facet for c in p), 0)
    return bytes(data)


@pytest.fixture
def write_file(shared_dir: Path) -> Callable[[str, str | bytes], Path]:
    """Write a file once (rank 0) and return its path on every process."""
    from mpi4py import MPI

    def write(name: str, content: str | bytes) -> Path:
        path = shared_dir / name
        if MPI.COMM_WORLD.rank == 0:
            if isinstance(content, bytes):
                path.write_bytes(content)
            else:
                path.write_text(content, encoding="ascii")
        MPI.COMM_WORLD.barrier()
        return path

    return write


MODEL = """\
schema_version: 1
name: {name}
geometry:
  space: 3d
  regions: [{regions}]
  boundaries: [{boundaries}]
  source:
{source}
mesh: {{max_size: {size}}}
materials:
{materials}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
{conditions}
studies:
  main: {{steps: [{{type: stationary}}]}}
probes:
  low: {{point: [{probe}]}}
"""

ONE = "  m: {regions: block, properties: {thermal_conductivity: 16 W/(m*K)}}"
TWO = """\
  metal: {regions: plate, properties: {thermal_conductivity: 400 W/(m*K)}}
  foam: {regions: insulation, properties: {thermal_conductivity: 0.04 W/(m*K)}}"""
FIXED = """\
      - {type: temperature, boundaries: hot, temperature: 400 K}
      - {type: temperature, boundaries: cold, temperature: 300 K}"""
HEATED = """\
      - {type: heat_flux, boundaries: heated, heat_flux: 1000 W/m^2}
      - {type: temperature, boundaries: cooled, temperature: 300 K}"""


def _model(
    name: str,
    source: str,
    *,
    layered: bool = False,
    size: str = "2 mm",
    probe: str = "5 mm, 5 mm, 1 mm",
) -> str:
    indented = "\n".join(f"    {line}" for line in source.strip().splitlines())
    return MODEL.format(
        name=name,
        regions="plate, insulation" if layered else "block",
        boundaries="heated, cooled" if layered else "hot, cold",
        source=indented,
        size=size,
        materials=TWO if layered else ONE,
        conditions=HEATED if layered else FIXED,
        probe=probe,
    )


def _run(path: Path, out: Path) -> dict:
    report = run(path, out)
    assert report.ok, [str(p) for p in report.problems]
    return report.manifest


def _probe(manifest: dict, name: str = "low") -> float:
    [entry] = [e for e in manifest["probes"] if e["probe"] == name]
    value: float = entry["value"]
    return value


SLAB = box_facets((0, 0, 0), (10, 10, 4))
SLAB_SOURCE = """\
cad: {cad}
unit: mm
boundaries:
  cold: {{plane: {{z: 0 m}}}}
  hot: {{box: [[0 m, 0 m, 4 mm], [10 mm, 10 mm, 4 mm]]}}
"""


@pytest.mark.parametrize("kind", ["ascii", "binary"])
def test_box_slab_is_linear(
    kind: str,
    write_file: Callable[[str, str | bytes], Path],
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    content = ascii_stl([("Block", SLAB)]) if kind == "ascii" else binary_stl(SLAB)
    cad = write_file(f"slab_{kind}.stl", content)
    name = f"slab_{kind}"
    manifest = _run(
        write_model(name, _model(name, SLAB_SOURCE.format(cad=cad.name))), shared_dir / name
    )
    assert _probe(manifest) == pytest.approx(325.0, rel=1e-10)

    geometry = manifest["geometry"]
    assert geometry["source"] == "cad"
    assert geometry["format"] == "stl"
    assert geometry["unit"] == "mm"
    assert len(geometry["sha256"]) == 64
    block = geometry["regions"]["block"]
    assert block["selector"] == "(all solids)"
    assert block["cad_names"] == ["Block" if kind == "ascii" else "slab_binary"]
    assert block["solids"] == 1
    assert block["volume_m3"] == pytest.approx(4e-7, rel=1e-9)
    for boundary in ("hot", "cold"):
        assert geometry["boundaries"][boundary]["faces"] == 1
        assert geometry["boundaries"][boundary]["area_m2"] == pytest.approx(1e-4, rel=1e-9)
    assert geometry["unselected_outer_faces"] == 4
    assert "faceted" in geometry["note"]


def test_max_size_refines_the_mesh(
    write_file: Callable[[str, str | bytes], Path],
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    cad = write_file("slab.stl", ascii_stl([("Block", SLAB)]))
    cells = []
    for size in ("4 mm", "1 mm"):
        name = f"slab_{size.split()[0]}mm"
        manifest = _run(
            write_model(name, _model(name, SLAB_SOURCE.format(cad=cad.name), size=size)),
            shared_dir / name,
        )
        cells.append(manifest["mesh"]["cells"])
    assert cells[1] > 8 * cells[0]


PLATE = box_facets((0, 0, 0), (10, 10, 1))
FOAM = box_facets((0, 0, 1), (10, 10, 3))
LAYERED_SOURCE = """\
cad: {cad}
unit: mm
boundaries:
  heated: {{plane: {{z: 0 m}}}}
  cooled: {{plane: {{z: 3 mm}}}}
"""
LAYERED_MAX = 300 + 1000 * (0.001 / 400 + 0.002 / 0.04)


@pytest.mark.parametrize("files", ["one", "two"])
def test_named_solids_make_a_layered_wall(
    files: str,
    write_file: Callable[[str, str | bytes], Path],
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    if files == "one":
        cad = write_file("layers.stl", ascii_stl([("plate", PLATE), ("insulation", FOAM)])).name
    else:
        write_file("plate.stl", ascii_stl([("plate", PLATE)]))
        write_file("foam.stl", ascii_stl([("insulation", FOAM)]))
        cad = "[plate.stl, foam.stl]"
    name = f"layers_{files}"
    model = _model(name, LAYERED_SOURCE.format(cad=cad), layered=True, probe="5 mm, 5 mm, 2 mm")
    report = run(write_model(name, model), shared_dir / name)
    assert report.ok, [str(p) for p in report.problems]
    [field] = report.result.fields if report.result else []
    assert field.minimum == pytest.approx(300, rel=1e-12)
    assert field.maximum == pytest.approx(LAYERED_MAX, rel=1e-9)
    assert _probe(report.manifest) == pytest.approx(300 + 1000 * 0.001 / 0.04, rel=1e-9)

    geometry = report.manifest["geometry"]
    assert geometry["regions"]["plate"]["cad_names"] == ["plate"]
    assert geometry["regions"]["plate"]["volume_m3"] == pytest.approx(1e-7, rel=1e-9)
    assert geometry["regions"]["insulation"]["volume_m3"] == pytest.approx(2e-7, rel=1e-9)
    assert geometry["unselected_outer_faces"] == 8
    if files == "two":
        assert [Path(f["file"]).name for f in geometry["files"]] == ["plate.stl", "foam.stl"]


CYLINDER_SOURCE = """cad: {cad}
unit: mm
boundaries:
  cold: {{plane: {{z: 0 m}}}}
  hot: {{plane: {{z: 20 mm}}}}
"""


def test_prism_with_a_curved_side(
    write_file: Callable[[str, str | bytes], Path],
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    """A 48-sided prism: its side is one face around the axis (a tube), split for meshing.

    The mesh nodes lie on the facets, but mesh faces cut across the edges
    between side facets, so the side is not exactly that of the prism and
    the temperature only close to linear; the ends are planar and exact.
    """
    sides, radius, length = 48, 5.0, 20.0
    cad = write_file("prism.stl", ascii_stl([("Rod", prism_facets(sides, radius, length))]))
    model = _model("prism", CYLINDER_SOURCE.format(cad=cad.name), probe="1 mm, 0 mm, 5 mm")
    manifest = _run(write_model("prism", model), shared_dir / "prism")
    assert _probe(manifest) == pytest.approx(325.0, abs=0.05)
    area = 0.5 * sides * radius**2 * math.sin(2 * math.pi / sides) * 1e-6  # m^2
    geometry = manifest["geometry"]
    assert geometry["regions"]["block"]["volume_m3"] == pytest.approx(area * 0.02, rel=1e-9)
    for boundary in ("hot", "cold"):  # Gmsh may split the ends when it splits the side
        assert geometry["boundaries"][boundary]["faces"] >= 1
        assert geometry["boundaries"][boundary]["area_m2"] == pytest.approx(area, rel=1e-9)


def test_faceted_cylinder_written_by_gmsh(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """Gmsh's surface mesh of a cylinder: facets tilted off the axis, so only close to linear."""
    import gmsh
    from mpi4py import MPI

    radius, length = 5.0, 20.0  # mm
    cad = shared_dir / "cylinder.stl"
    if MPI.COMM_WORLD.rank == 0:
        gmsh.initialize()
        try:
            gmsh.option.setNumber("General.Terminal", 0)
            gmsh.option.setString("Geometry.OCCTargetUnit", "MM")
            gmsh.model.occ.addCylinder(0, 0, 0, 0, 0, length, radius)
            gmsh.model.occ.synchronize()
            gmsh.option.setNumber("Mesh.MeshSizeMax", 1.0)
            gmsh.model.mesh.generate(2)
            gmsh.write(str(cad))
        finally:
            gmsh.finalize()
    MPI.COMM_WORLD.barrier()

    model = _model("cylinder", CYLINDER_SOURCE.format(cad=cad.name), probe="0 mm, 0 mm, 5 mm")
    manifest = _run(write_model("cylinder", model), shared_dir / "cylinder")
    assert _probe(manifest) == pytest.approx(325.0, abs=0.05)
    volume = manifest["geometry"]["regions"]["block"]["volume_m3"]
    exact = math.pi * radius**2 * length * 1e-9
    assert volume == pytest.approx(exact, rel=1e-2)
    assert volume < exact  # the facets lie inside the circle
    for boundary in ("hot", "cold"):
        assert manifest["geometry"]["boundaries"][boundary]["faces"] >= 1


def test_cad_entities_lists_solids_and_faces(
    write_file: Callable[[str, str | bytes], Path],
) -> None:
    cad = write_file("listed.stl", ascii_stl([("plate", PLATE), ("insulation", FOAM)]))
    entities = cad_entities(cad, "mm")
    solids = [e for e in entities if e.dim == 3]
    assert [e.name for e in solids] == ["plate", "insulation"]
    assert [e.size for e in solids] == pytest.approx([1e-7, 2e-7], rel=1e-9)
    faces = [e for e in entities if e.dim == 2]
    assert len(faces) == 11  # the shared face once
    assert sum(e.size for e in faces) == pytest.approx(2e-4 + 4e-5 + 8e-5 + 1e-4, rel=1e-9)
    assert max(e.high[2] for e in entities) == pytest.approx(0.003, rel=1e-12)


SHIFTED = box_facets((5, 5, 0.5), (15, 15, 2))
# Two crossing bars: they overlap, but no vertex of one lies inside the other.
BAR_X = box_facets((0, 4, 0), (10, 6, 2))
BAR_Y = box_facets((4, 0, 1), (6, 10, 3))


@pytest.mark.parametrize(
    ("solids", "change", "message"),
    [
        ([("plate", PLATE[:-1]), ("insulation", FOAM)], None, "plate is not closed"),
        ([("plate", PLATE), ("insulation", SHIFTED)], None, "overlap"),
        ([("plate", BAR_X), ("insulation", BAR_Y)], None, "surfaces cross"),
        (None, ("unit: mm\n", ""), "unit is required for STL"),
        (None, ("cooled: {plane: {z: 3 mm}}", "cooled: {plane: {z: 1 mm}}"), "between solids"),
        (None, ("cooled: {plane: {z: 3 mm}}", "cooled: Top"), "STL faces have no names"),
        (None, ("cooled: {plane: {z: 3 mm}}", "cooled: {plane: {z: 5 mm}}"), "no STL face"),
        (None, ("unit: mm", "unit: mm\nregions: {plate: Steel}"), "no STL solid matches"),
        (None, ("unit: mm", "unit: mm\nregions: {plate: [plate, insulation]}"), "both regions"),
        (None, ("cad: layers.stl", "cad: missing.stl"), "file not found"),
    ],
)
def test_problems_are_reported(
    solids: list[tuple[str, list[Triangle]]] | None,
    change: tuple[str, str] | None,
    message: str,
    write_file: Callable[[str, str | bytes], Path],
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    write_file("layers.stl", ascii_stl(solids or [("plate", PLATE), ("insulation", FOAM)]))
    source = LAYERED_SOURCE.format(cad="layers.stl")
    if change is not None:
        source = source.replace(*change)
    report = run(write_model("bad", _model("bad", source, layered=True)), shared_dir / "out")
    assert not report.ok
    [problem] = report.problems
    assert problem.location[:2] == ("geometry", "source")
    assert problem.line is not None
    assert message in str(problem)
