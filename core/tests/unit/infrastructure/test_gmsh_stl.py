"""STL sources: the source section, reading STL files and checking the solids (no Gmsh)."""

from __future__ import annotations

import math
import struct
from pathlib import Path
from typing import Any

import pytest

from omphys.application.dto.selectors import BoxSelector, PlaneSelector
from omphys.application.ports.simulation import SimulationError
from omphys.domain.model import SimulationModel
from omphys.infrastructure.gmsh.mesher import GmshMesher
from omphys.infrastructure.gmsh.stl import (
    StlSolid,
    assemble,
    euler_characteristic,
    is_stl,
    parse_stl_source,
    read_stl,
    segment_crosses,
    stl_inventory,
    winding_number,
)
from omphys.interfaces.api import cad_entities, validate
from omphys.interfaces.cli.main import _mapping_lines

Point = tuple[float, float, float]
Triangle = tuple[Point, Point, Point]

TEMPLATE = """\
schema_version: 2
name: part
geometry: {{space: {space}, regions: [plate, foam], boundaries: [hot, cold]}}
materials:
  steel: {{regions: [plate, foam], properties: {{thermal_conductivity: 16 W/(m*K)}}}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: [hot], temperature: 100 degC}}
      - {{type: temperature, boundaries: [cold], temperature: 0 degC}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""


def _model(tmp_path: Path, space: str = "3d") -> SimulationModel:
    path = tmp_path / "model.yaml"
    path.write_text(TEMPLATE.format(space=space), encoding="utf-8")
    report = validate(path)
    assert report.model is not None, [str(p) for p in report.problems]
    return report.model


def box(low: Point, high: Point) -> list[Triangle]:
    """Twelve outward facets of a box."""
    (x0, y0, z0), (x1, y1, z1) = low, high
    v = [(x, y, z) for z in (z0, z1) for y in (y0, y1) for x in (x0, x1)]
    quads = [(0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5)]
    return [t for a, b, c, d in quads for t in ((v[a], v[b], v[c]), (v[a], v[c], v[d]))]


def ascii_stl(solids: list[tuple[str, list[Triangle]]]) -> str:
    lines = []
    for name, facets in solids:
        lines.append(f"solid {name}".rstrip())
        for facet in facets:
            lines += ["facet normal 0 0 1", "outer loop"]
            lines += [f"vertex {x} {y} {z}" for x, y, z in facet]
            lines += ["endloop", "endfacet"]
        lines.append(f"endsolid {name}".rstrip())
    return "\n".join(lines) + "\n"


@pytest.fixture
def stl(tmp_path: Path) -> Path:
    path = tmp_path / "part.stl"
    path.write_text(ascii_stl([("Plate", box((0, 0, 0), (10, 10, 1)))]), encoding="ascii")
    return path


SOURCE: dict[str, Any] = {
    "cad": "part.stl",
    "unit": "mm",
    "regions": {
        "plate": "Plate",
        "foam": {"box": [["0 m", "0 m", "1 mm"], ["1 m", "1 m", "3 mm"]]},
    },
    "boundaries": {"hot": {"plane": {"z": "0 m"}}, "cold": {"box": [[0, 0, 0], [1, 1, 1]]}},
}


def test_stl_files_are_recognised_by_their_suffix() -> None:
    assert is_stl("part.stl")
    assert is_stl("PART.STL")
    assert is_stl(["a.stl", "b.stl"])
    assert not is_stl("part.step")
    assert not is_stl(["a.stl", "b.step"])
    assert not is_stl([])
    assert not is_stl(None)


def test_valid_source_is_parsed(tmp_path: Path, stl: Path) -> None:
    parsed = parse_stl_source(_model(tmp_path), SOURCE, tmp_path)
    assert parsed.paths == (stl,)
    assert parsed.scale == pytest.approx(1e-3)
    assert parsed.feature_angle == pytest.approx(math.radians(40))
    assert parsed.spec.regions["plate"] == "Plate"
    assert isinstance(parsed.spec.regions["foam"], BoxSelector)
    assert isinstance(parsed.spec.boundaries["hot"], PlaneSelector)


def test_several_files_and_the_feature_angle(tmp_path: Path, stl: Path) -> None:
    other = tmp_path / "foam.stl"
    other.write_text(stl.read_text(encoding="ascii"), encoding="ascii")
    source = {**SOURCE, "cad": ["part.stl", str(other)], "feature_angle": "30 deg"}
    parsed = parse_stl_source(_model(tmp_path), source, tmp_path)
    assert parsed.paths == (stl, other)
    assert parsed.feature_angle == pytest.approx(math.radians(30))
    parsed = parse_stl_source(_model(tmp_path), {**SOURCE, "feature_angle": "pi/9"}, tmp_path)
    assert parsed.feature_angle == pytest.approx(math.radians(20))
    calculated = {**SOURCE, "feature_angle": {"expression": "20*(pi/180)"}}
    assert parse_stl_source(_model(tmp_path), calculated, tmp_path).feature_angle == math.radians(
        20
    )


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"unit": None}, "unit is required for STL"),
        ({"unit": "kg"}, "geometry.source.unit"),
        ({"cad": "missing.stl"}, "file not found"),
        ({"cad": []}, "geometry.source.cad"),
        ({"feature_angle": "200 deg"}, "between 0 and 180 deg"),
        ({"feature_angle": "3 m"}, "feature_angle"),
        ({"feature_angle": 40}, "feature_angle: 40 has no unit"),
        ({"feature_angle": {"expression": "x"}}, "must be a constant"),
        ({"regions": {"shell": "Shell"}}, "names undeclared regions: shell"),
        ({"boundaries": {"side": {"plane": {"x": "0 m"}}}}, "names undeclared boundaries: side"),
        ({"boundaries": {"hot": {"line": {"x": "0 m"}}}}, "line selects edges of 2d models"),
        ({"boundaries": {"hot": {"box": [["0 m", "0 m"], ["1 m", "1 m"]]}}}, "three coordinates"),
        ({"colour": "red"}, "geometry.source.colour"),
    ],
)
def test_invalid_sources(change: dict[str, Any], message: str, tmp_path: Path, stl: Path) -> None:
    source = {key: value for key, value in {**SOURCE, **change}.items() if value is not None}
    with pytest.raises(SimulationError, match=message):
        parse_stl_source(_model(tmp_path), source, tmp_path)


@pytest.mark.parametrize("space", ["1d", "2d", "2d_axisymmetric"])
def test_stl_geometry_is_3d_only(space: str, tmp_path: Path, stl: Path) -> None:
    with pytest.raises(SimulationError, match=f"needs space 3d, not {space}"):
        parse_stl_source(_model(tmp_path, space), SOURCE, tmp_path)


def test_mesher_sends_stl_sources_to_the_stl_mesher(tmp_path: Path, stl: Path) -> None:
    with pytest.raises(SimulationError, match="unit is required for STL"):
        GmshMesher().mesh(_model(tmp_path), {"cad": "part.stl"}, tmp_path)


def test_ascii_solids_keep_their_names(tmp_path: Path) -> None:
    path = tmp_path / "pair.stl"
    facets = box((0, 0, 0), (1, 1, 1))
    path.write_text(ascii_stl([("Plate one", facets), ("", facets[:2])]), encoding="ascii")
    first, second = read_stl(path)
    assert first.name == "Plate one"
    assert len(first.facets) == 12
    assert first.facets[0] == ((0.0, 0.0, 0.0), (0.0, 1.0, 0.0), (1.0, 1.0, 0.0))
    assert second.name == "pair"  # no name: the file stem
    assert len(second.facets) == 2


def test_binary_files_are_read(tmp_path: Path) -> None:
    facets = box((0, 0, 0), (2, 1, 1))
    data = bytearray(b"solid but binary".ljust(80))
    data += struct.pack("<I", len(facets))
    for facet in facets:
        data += struct.pack("<12fH", 0, 0, 0, *(c for p in facet for c in p), 0)
    path = tmp_path / "block.stl"
    path.write_bytes(bytes(data))
    [solid] = read_stl(path)
    assert solid.name == "block"
    assert solid.facets == tuple(facets)


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("solid a\nfacet normal 0 0 1\nouter loop\nvertex 0 0 0\nendloop\n", "needs 3 vertices"),
        ("solid a\nvertex 0 0 x\n", "line 2: bad vertex"),
        ("vertex 0 0 0\n", "outside a solid"),
        ("solid a\nsolid b\n", "missing 'endsolid'"),
        ("endsolid a\n", "without 'solid'"),
        ("solid a\n", "has no 'endsolid'"),
        ("ply\nformat ascii 1.0\n", "unexpected 'ply'"),
        ("solid a\nendsolid a\n", "has no facet"),
    ],
)
def test_malformed_files(text: str, message: str, tmp_path: Path) -> None:
    path = tmp_path / "bad.stl"
    path.write_text(text, encoding="ascii")
    with pytest.raises(SimulationError, match=message):
        read_stl(path)


def test_a_closed_box_is_one_shell_with_its_volume() -> None:
    geometry = assemble([StlSolid("Plate", tuple(box((0, 0, 0), (10, 10, 1))))], 1e-3)
    assert geometry.names == ("Plate",)
    assert len(geometry.points) == 8
    assert len(geometry.facets) == 12
    [shell] = geometry.shells
    assert shell.volume == pytest.approx(1e-7, rel=1e-12)
    assert geometry.area(range(12)) == pytest.approx(2e-4 + 4e-5, rel=1e-12)
    assert geometry.solid_box(0) == ((0.0, 0.0, 0.0), (0.01, 0.01, 0.001))


def test_touching_solids_share_their_common_facets() -> None:
    plate = StlSolid("plate", tuple(box((0, 0, 0), (10, 10, 1))))
    foam = StlSolid("foam", tuple(box((0, 0, 1), (10, 10, 3))))
    geometry = assemble([plate, foam], 1.0)
    assert len(geometry.points) == 12
    assert len(geometry.facets) == 22  # the two facets of the common face once
    shared = [o for o in geometry.owners if len(o) == 2]
    assert shared == [(0, 1), (0, 1)]
    assert [s.volume for s in geometry.shells] == pytest.approx([100.0, 200.0])


def test_orientation_and_degenerate_facets_are_tolerated() -> None:
    facets = box((0, 0, 0), (1, 2, 3))
    a, b, c = facets[5]
    facets[5] = (b, a, c)  # one facet turned inside out
    facets.append(((0, 0, 0), (0, 0, 0), (1, 1, 1)))  # collapsed to a line
    [shell] = assemble([StlSolid("s", tuple(facets))], 1.0).shells
    assert shell.volume == pytest.approx(6.0)
    reversed_box = [(a, c, b) for a, b, c in box((0, 0, 0), (1, 2, 3))]
    [shell] = assemble([StlSolid("s", tuple(reversed_box))], 1.0).shells
    assert shell.volume == pytest.approx(6.0)


def test_separate_bodies_in_one_solid_are_separate_shells() -> None:
    facets = box((0, 0, 0), (1, 1, 1)) + box((2, 0, 0), (3, 1, 1))
    geometry = assemble([StlSolid("pair", tuple(facets))], 1.0)
    assert [(s.solid, len(s.facets), s.volume) for s in geometry.shells] == [
        (0, 12, pytest.approx(1.0)),
        (0, 12, pytest.approx(1.0)),
    ]


@pytest.mark.parametrize(
    ("solids", "message"),
    [
        ([("open", box((0, 0, 0), (1, 1, 1))[:-1])], "open is not closed"),
        (
            [("bow", box((0, 0, 0), (1, 1, 1)) + box((1, 1, 0), (2, 2, 1)))],
            "bow is not manifold",
        ),
        ([("twice", box((0, 0, 0), (1, 1, 1)) * 2)], "twice repeats the facet"),
        (
            [
                ("a", box((0, 0, 0), (1, 1, 1))),
                ("b", box((0, 0, 1), (1, 1, 2))),
                ("c", box((0, 0, 1), (1, 1, 2))),
            ],
            "in more than two solids",
        ),
        (
            [("outer", box((0, 0, 0), (4, 4, 4))), ("inner", box((1, 1, 1), (2, 2, 2)))],
            "solids outer and inner overlap",
        ),
        (
            [("a", box((0, 0, 0), (2, 2, 2))), ("b", box((1, 1, 1), (3, 3, 3)))],
            "overlap",
        ),
        (
            [("x", box((0, 4, 0), (10, 6, 2))), ("y", box((4, 0, 1), (6, 10, 3)))],
            "solids x and y overlap: their surfaces cross",
        ),
        (
            [("cross", box((0, 4, 0), (10, 6, 2)) + box((4, 0, 1), (6, 10, 3)))],
            "solid cross intersects itself",
        ),
        (
            [("hollow", box((0, 0, 0), (4, 4, 4)) + box((1, 1, 1), (2, 2, 2)))],
            "hollow has a closed surface inside another one",
        ),
        ([("flat", [((0, 0, 0), (0, 0, 0), (1, 1, 1))])], "no facet with three distinct"),
    ],
)
def test_bad_solids_are_refused(solids: list[tuple[str, list[Triangle]]], message: str) -> None:
    with pytest.raises(SimulationError, match=message):
        assemble([StlSolid(name, tuple(facets)) for name, facets in solids], 1.0)


def test_a_tetrahedron_is_the_smallest_closed_solid() -> None:
    p = [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)]
    tetra = [(p[0], p[2], p[1]), (p[0], p[1], p[3]), (p[1], p[2], p[3]), (p[0], p[3], p[2])]
    [shell] = assemble([StlSolid("t", tuple(tetra))], 1.0).shells
    assert shell.volume == pytest.approx(1 / 6)


def test_winding_number_inside_outside_and_on_the_surface() -> None:
    facets = box((0, 0, 0), (1, 1, 1))
    assert abs(winding_number((0.5, 0.5, 0.5), facets)) == pytest.approx(1.0)
    assert winding_number((2.0, 0.5, 0.5), facets) == pytest.approx(0.0, abs=1e-12)
    assert abs(winding_number((0.5, 0.5, 1.0), facets)) == pytest.approx(0.5)


def test_segment_crosses_only_through_the_inside() -> None:
    a, b, c = (0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)
    assert segment_crosses((0.2, 0.2, -1.0), (0.2, 0.2, 1.0), a, b, c)
    assert not segment_crosses((0.2, 0.2, 0.0), (0.2, 0.2, 1.0), a, b, c)  # ends on it
    assert not segment_crosses((0.5, 0.0, -1.0), (0.5, 0.0, 1.0), a, b, c)  # through an edge
    assert not segment_crosses((0.8, 0.8, -1.0), (0.8, 0.8, 1.0), a, b, c)  # beside it
    assert not segment_crosses((0.1, 0.1, 0.0), (0.3, 0.1, 0.0), a, b, c)  # in its plane
    assert not segment_crosses((0.2, 0.2, 0.5), (0.2, 0.2, 1.0), a, b, c)  # short of it


def test_euler_characteristic_tells_a_disk_from_a_tube() -> None:
    square = [(0, 1, 2), (0, 2, 3)]
    assert euler_characteristic(square) == 1
    tube = [(k, (k + 1) % 4, 4 + k) for k in range(4)] + [
        ((k + 1) % 4, 4 + (k + 1) % 4, 4 + k) for k in range(4)
    ]
    assert euler_characteristic(tube) == 0


def test_inventory_checks_the_file_and_unit_before_gmsh(tmp_path: Path, stl: Path) -> None:
    with pytest.raises(SimulationError, match="file not found"):
        stl_inventory(tmp_path / "none.stl", "mm")
    with pytest.raises(SimulationError, match="carries no unit"):
        cad_entities(stl)


def test_mapping_lines_for_stl_print_the_note() -> None:
    report = {
        "source": "cad",
        "format": "stl",
        "regions": {"rod": {"cad_names": ["Rod"], "solids": 1, "volume_m3": 1e-6}},
        "boundaries": {"hot": {"faces": 1, "area_m2": 1e-4}},
        "unselected_outer_faces": 0,
        "note": "STL geometry is faceted: the mesh follows the facets of the file",
    }
    assert _mapping_lines(report) == [
        "region rod: 1 solid(s) (Rod)",
        "boundary hot: 1 face(s), 0.0001 m^2",
        "STL geometry is faceted: the mesh follows the facets of the file",
    ]
