"""Shapes made from an outline, built by Gmsh (ADR 0066, stage 3).

Areas and volumes are compared with formulas (Pappus for the solids of revolution), and every
side with the size and place of the face it must hold, in 2D, axisymmetric and 3D, before and
after booleans and transformations. Only Gmsh is needed: no dolfinx.
"""

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any

import pytest
import yaml

from omphys.application.ports.preview import FaceSides, GeometryPreview
from omphys.interfaces.api import preview

pytestmark = pytest.mark.integration

try:
    import gmsh
except (ImportError, OSError) as error:  # OSError: the wheel misses a system library
    pytest.skip(f"Gmsh does not load here: {error}", allow_module_level=True)

Shapes = dict[str, dict[str, Any]]


def _write(folder: Path, space: str, shapes: Shapes, regions: Any, boundaries: Any) -> Path:
    model = {
        "schema_version": 1,
        "name": "outlined",
        "geometry": {
            "space": space,
            "regions": list(regions),
            "boundaries": list(boundaries),
            "source": {"shapes": shapes, "regions": regions, "boundaries": boundaries},
        },
    }
    path = folder / "model.yaml"
    path.write_text(yaml.safe_dump(model, sort_keys=False), encoding="utf-8")
    return path


def _preview(
    folder: Path, space: str, shapes: Shapes, regions: Any = None, boundaries: Any = None
) -> GeometryPreview:
    """Build the shapes; without regions, the first one is the region ``body``."""
    regions = regions or {"body": next(iter(shapes))}
    path = _write(folder, space, shapes, regions, boundaries or {})
    report = preview(path, geometry_only=True)
    assert report.ok and report.preview is not None, [str(p) for p in report.problems]
    return report.preview


def _problem(folder: Path, space: str, shapes: Shapes, regions: Any, boundaries: Any) -> str:
    report = preview(_write(folder, space, shapes, regions, boundaries), geometry_only=True)
    assert not report.ok
    return " | ".join(str(problem) for problem in report.problems)


def _outer(shown: GeometryPreview) -> list[FaceSides]:
    return [face for face in shown.faces if not face.interface]


def _sizes(shown: GeometryPreview) -> dict[str, float]:
    """Size of the outer face of each side; every outer face must be of one side only."""
    sizes: dict[str, float] = {}
    for face in _outer(shown):
        [side] = face.sides
        assert face.partial == ()
        sizes[side] = sizes.get(side, 0.0) + face.size
    return sizes


def _where(shown: GeometryPreview, side: str) -> tuple[float, ...]:
    """Centre of the box of the outer faces of a side, from the points of their cells (m)."""
    entities = {face.entity for face in _outer(shown) if side in face.sides}
    points = [
        shown.points[node]
        for cell, entity, d in zip(shown.cells, shown.entity, shown.cell_dimension, strict=True)
        if d == shown.dimension - 1 and entity in entities
        for node in cell
    ]
    assert points, side
    return tuple((min(x) + max(x)) / 2 for x in zip(*points, strict=True))


def _measure(shown: GeometryPreview, key: str, region: str = "body") -> float:
    return float(shown.report["regions"][region][key])


def _signed_area(shown: GeometryPreview) -> float:
    total = 0.0
    for cell, d in zip(shown.cells, shown.cell_dimension, strict=True):
        if d == 2:
            p, q, r = (shown.points[node] for node in cell)
            total += ((q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])) / 2
    return total


def _m(*points: tuple[float, float]) -> list[list[str]]:
    return [[f"{x} m", f"{y} m"] for x, y in points]


def _to(
    x: float, y: float, name: str = "", through: tuple[float, float] | None = None
) -> dict[str, Any]:
    segment: dict[str, Any] = {"to": [f"{x} m", f"{y} m"]}
    if through:
        segment["through"] = [f"{x} m" for x in through]
    return {**segment, "name": name} if name else segment


L_POINTS = [(0, 0), (3, 0), (3, 1), (1, 1), (1, 2), (0, 2)]
L_LENGTHS = {"side1": 3, "side2": 1, "side3": 2, "side4": 1, "side5": 1, "side6": 2}


def _slot(x: float, y: float) -> dict[str, Any]:
    """A slot 4 m between centres and 1 m of radius; its lowest left corner at (x, y)."""
    return {
        "start": [f"{x} m", f"{y} m"],
        "segments": [
            _to(x + 4, y, "base"),
            _to(x + 4, y + 2, "right", (x + 5, y + 1)),
            _to(x, y + 2, "top"),
            _to(x, y, "left", (x - 1, y + 1)),
        ],
    }


# ----------------------------------------------------------------------------- 2D


@pytest.mark.parametrize("clockwise", [False, True])
def test_a_polygon(tmp_path: Path, clockwise: bool) -> None:
    points = L_POINTS[::-1] if clockwise else L_POINTS
    shown = _preview(tmp_path, "2d", {"ell": {"primitive": "polygon", "points": _m(*points)}})
    assert _measure(shown, "area_m2") == pytest.approx(4, rel=1e-12)
    assert _signed_area(shown) == pytest.approx(4)  # its cells are not inverted
    if clockwise:  # side1 is from (0, 2) to (1, 2), and so on
        assert _where(shown, "ell.side1") == pytest.approx((0.5, 2, 0))
        assert _where(shown, "ell.side6") == pytest.approx((0, 1, 0), abs=1e-12)
        return
    assert _sizes(shown) == pytest.approx({f"ell.{k}": v for k, v in L_LENGTHS.items()})
    assert _where(shown, "ell.side3") == pytest.approx((2, 1, 0))
    assert _where(shown, "ell.side4") == pytest.approx((1, 1.5, 0))


def test_a_profile_with_arcs_and_names(tmp_path: Path) -> None:
    slot = {"primitive": "profile", **_slot(0, 0)}
    names = {"round": ["slot.right", "slot.left"], "flat": "slot.top"}
    shown = _preview(tmp_path, "2d", {"slot": slot}, None, names)
    assert _measure(shown, "area_m2") == pytest.approx(8 + math.pi, rel=1e-12)
    assert _sizes(shown) == pytest.approx(
        {"slot.base": 4, "slot.right": math.pi, "slot.top": 4, "slot.left": math.pi}
    )
    assert _where(shown, "slot.right") == pytest.approx((4.5, 1, 0), abs=0.05)
    assert shown.report["boundaries"]["round"]["length_m"] == pytest.approx(2 * math.pi)
    assert shown.report["boundaries"]["flat"]["edges"] == 1


def test_an_arc_of_more_than_half_a_turn(tmp_path: Path) -> None:
    """A disk of radius 1 m with a quarter cut off by its chord."""
    pac = {
        "primitive": "profile",
        "start": ["1 m", "0 m"],
        "segments": [_to(0, -1, "round", (-1, 0)), _to(1, 0, "cut")],
    }
    shown = _preview(tmp_path, "2d", {"pac": pac})
    assert _measure(shown, "area_m2") == pytest.approx(0.75 * math.pi + 0.5, rel=1e-12)
    assert _sizes(shown) == pytest.approx({"pac.round": 1.5 * math.pi, "pac.cut": math.sqrt(2)})


def test_aligned_segments_of_one_outline_stay_apart(tmp_path: Path) -> None:
    """A point in the middle of the bottom: half of it hot, half of it not."""
    points = _m((0, 0), (1, 0), (3, 0), (3, 1), (0, 1))
    shapes = {"plate": {"primitive": "polygon", "points": points}}
    shown = _preview(tmp_path, "2d", shapes, None, {"hot": "plate.side1"})
    assert shown.report["boundaries"]["hot"]["length_m"] == pytest.approx(1)
    assert _sizes(shown)["plate.side2"] == pytest.approx(2)


def test_a_mirrored_profile_is_exact(tmp_path: Path) -> None:
    """No symmetry of its own: its points are mirrored, not its surfaces."""
    moves = {"mirror": {"normal": "x"}, "rotate": {"angle": "90 deg"}, "move": ["0 m", "1 m"]}
    ell = {"primitive": "polygon", "points": _m(*L_POINTS), **moves}
    shown = _preview(tmp_path, "2d", {"ell": ell})
    assert _measure(shown, "area_m2") == pytest.approx(4, rel=1e-12)
    assert _signed_area(shown) == pytest.approx(4)
    assert _sizes(shown) == pytest.approx({f"ell.{k}": v for k, v in L_LENGTHS.items()})
    # (x, y) turns to (-y, x), mirrors to (y, x) and moves to (y, x + 1).
    assert _where(shown, "ell.side1") == pytest.approx((0, 2.5, 0), abs=1e-12)
    assert _where(shown, "ell.side2") == pytest.approx((0.5, 4, 0))
    assert _where(shown, "ell.side3") == pytest.approx((1, 3, 0))
    assert _where(shown, "ell.side5") == pytest.approx((2, 1.5, 0))


def test_profiles_in_booleans_and_copies(tmp_path: Path) -> None:
    """Three slots, one after the other, cut out of a plate."""
    slot = {"primitive": "profile", **_slot(2, 1), "repeat": {"count": 3, "step": ["7 m", "0 m"]}}
    plate = {"primitive": "polygon", "points": _m((0, 0), (22, 0), (22, 4), (0, 4))}
    names = {"slots": ["slot.base", "slot.right", "slot.top", "slot.left"], "one": "plate.side2"}
    shown = _preview(
        tmp_path,
        "2d",
        {"plate": plate, "slot": slot},
        {"body": {"difference": ["plate", "slot"]}},
        names,
    )
    area = 88 - 3 * (8 + math.pi)
    assert _measure(shown, "area_m2") == pytest.approx(area, rel=1e-12)
    assert shown.report["boundaries"]["slots"]["edges"] == 12
    assert shown.report["boundaries"]["slots"]["length_m"] == pytest.approx(3 * (8 + 2 * math.pi))
    assert _where(shown, "slot[2].top") == pytest.approx((11, 3, 0))
    assert len(_sizes(shown)) == 16


def test_a_union_of_profiles_with_aligned_sides(tmp_path: Path) -> None:
    shapes = {
        "a": {"primitive": "polygon", "points": _m((0, 0), (2, 0), (2, 1), (0, 1))},
        "b": {"primitive": "polygon", "points": _m((2, 0), (3, 0), (4, 2), (2, 1))},
    }
    regions = {"body": {"union": ["a", "b"]}}
    names = {"first": "a.side1", "second": "b.side1"}
    shown = _preview(tmp_path, "2d", shapes, regions, names)
    assert shown.report["boundaries"]["first"]["length_m"] == pytest.approx(2)
    assert shown.report["boundaries"]["second"]["length_m"] == pytest.approx(1)
    both = _preview(tmp_path, "2d", shapes, regions, {"base": ["a.side1", "b.side1"]})
    assert both.report["boundaries"]["base"]["edges"] == 1


def test_a_listed_side_without_a_face_is_an_error(tmp_path: Path) -> None:
    """The bottom of the plate is cut away with what is under it."""
    shapes: Shapes = {
        "plate": {"primitive": "polygon", "points": _m((0, 0), (4, 0), (4, 2), (0, 2))},
        "low": {"primitive": "rectangle", "size": ["6 m", "1 m"], "origin": ["-1 m", "-0.5 m"]},
    }
    regions = {"body": {"difference": ["plate", "low"]}}
    names = {"rim": ["plate.side1", "plate.side3"]}
    message = _problem(tmp_path, "2d", shapes, regions, names)
    assert "no part of plate.side1 is left on the result" in message
    message = _problem(tmp_path, "2d", shapes, regions, {"rim": "plate.side1"})
    assert "no outer edge on plate.side1" in message


def test_two_regions_share_the_side_of_a_profile(tmp_path: Path) -> None:
    shapes: Shapes = {
        "plate": {"primitive": "rectangle", "size": ["8 m", "4 m"], "origin": ["-2 m", "-1 m"]},
        "slot": {"primitive": "profile", **_slot(0, 0)},
    }
    regions = {"body": {"difference": ["plate", "slot"]}, "fill": "slot"}
    shown = _preview(tmp_path, "2d", shapes, regions)
    between = {side for face in shown.faces if face.interface for side in face.sides}
    assert between == {"slot.base", "slot.right", "slot.top", "slot.left"}
    assert _measure(shown, "area_m2", "fill") == pytest.approx(8 + math.pi, rel=1e-12)


# ----------------------------------------------------------------------------- axisymmetric


def test_a_section_and_its_revolved_volume(tmp_path: Path) -> None:
    """A cone of radius 3 m and height 4 m: one side along the axis."""
    cone = {"primitive": "polygon", "points": _m((0, 0), (3, 0), (0, 4))}
    shapes = {"cone": cone}
    shown = _preview(tmp_path, "2d_axisymmetric", shapes, None, {"skin": "cone.side2"})
    assert _measure(shown, "revolved_volume_m3") == pytest.approx(math.pi * 9 * 4 / 3, rel=1e-12)
    skin = shown.report["boundaries"]["skin"]
    assert skin["revolved_area_m2"] == pytest.approx(math.pi * 3 * 5, rel=1e-12)
    assert _sizes(shown) == pytest.approx({"cone.side1": 3, "cone.side2": 5, "cone.side3": 4})
    assert _where(shown, "cone.side3") == pytest.approx((0, 2, 0), abs=1e-12)


def test_a_mirrored_section(tmp_path: Path) -> None:
    cone = {
        "primitive": "polygon",
        "points": _m((0, 0), (3, 0), (0, 4)),
        "mirror": {"normal": "y"},
    }
    shown = _preview(tmp_path, "2d_axisymmetric", {"cone": cone})
    assert _measure(shown, "revolved_volume_m3") == pytest.approx(12 * math.pi, rel=1e-12)
    assert _where(shown, "cone.side2") == pytest.approx((1.5, -2, 0))
    assert min(p[0] for p in shown.points) == pytest.approx(0, abs=1e-12)


# ----------------------------------------------------------------------------- 3D


def test_an_extruded_polygon(tmp_path: Path) -> None:
    beam = {"primitive": "extrude", "points": _m(*L_POINTS), "height": "5 m"}
    shown = _preview(tmp_path, "3d", {"beam": beam}, None, {"foot": "beam.start"})
    assert _measure(shown, "volume_m3") == pytest.approx(20, rel=1e-12)
    assert _sizes(shown) == pytest.approx(
        {**{f"beam.{k}": 5 * v for k, v in L_LENGTHS.items()}, "beam.start": 4, "beam.end": 4}
    )
    assert _where(shown, "beam.start") == pytest.approx((1.5, 1, 0), abs=1e-12)
    assert _where(shown, "beam.end") == pytest.approx((1.5, 1, 5))
    assert _where(shown, "beam.side4") == pytest.approx((1, 1.5, 2.5))
    assert shown.report["boundaries"]["foot"]["area_m2"] == pytest.approx(4)


def test_an_extruded_profile_turned_mirrored_and_repeated(tmp_path: Path) -> None:
    beam = {
        "primitive": "extrude",
        **_slot(1, 0),
        "height": "3 m",
        "rotate": {"angle": "90 deg", "axis": "x"},
        "mirror": {"normal": [1, 0, 0]},
        "repeat": {"count": 2, "step": ["0 m", "10 m", "0 m"]},
    }
    shown = _preview(tmp_path, "3d", {"beam": beam})
    area = 8 + math.pi
    assert _measure(shown, "volume_m3") == pytest.approx(2 * 3 * area, rel=1e-12)
    each = {
        "base": 12,
        "right": 3 * math.pi,
        "top": 12,
        "left": 3 * math.pi,
        "start": area,
        "end": area,
    }
    assert _sizes(shown) == pytest.approx(
        {f"beam[{k}].{side}": size for k in (1, 2) for side, size in each.items()}
    )
    # (x, y, z) turns to (x, -z, y) and mirrors to (-x, -z, y).
    assert _where(shown, "beam[1].end") == pytest.approx((-3, -3, 1), abs=0.05)
    assert _where(shown, "beam[2].start") == pytest.approx((-3, 10, 1), abs=0.05)
    assert _where(shown, "beam[1].right") == pytest.approx((-5.5, -1.5, 1), abs=0.05)
    assert _where(shown, "beam[1].top") == pytest.approx((-3, -1.5, 2))


def test_a_ring_against_pappus(tmp_path: Path) -> None:
    """The slot, 1 m to 7 m from the axis: its centre goes round a circle of radius 4 m."""
    ring = {"primitive": "revolve", **_slot(2, 0)}
    shown = _preview(tmp_path, "3d", {"ring": ring})
    volume = 2 * math.pi * 4 * (8 + math.pi)
    assert _measure(shown, "volume_m3") == pytest.approx(volume, rel=1e-9)
    # The centre of a half circle of radius 1 is 2/pi from its middle.
    assert _sizes(shown) == pytest.approx(
        {
            "ring.base": 2 * math.pi * 4 * 4,
            "ring.top": 2 * math.pi * 4 * 4,
            "ring.right": 2 * math.pi * (6 + 2 / math.pi) * math.pi,
            "ring.left": 2 * math.pi * (2 - 2 / math.pi) * math.pi,
        }
    )
    assert _where(shown, "ring.top") == pytest.approx((0, 0, 2), abs=0.1)


@pytest.mark.parametrize("angle", [30, 90, 180, 270])
def test_part_of_a_turn(tmp_path: Path, angle: int) -> None:
    turn = math.radians(angle)
    points = _m((1, 0), (3, 0), (3, 1), (1, 1))
    part = {"primitive": "revolve", "points": points, "angle": f"{angle} deg"}
    names = {"cuts": ["part.start", "part.end"]}
    shown = _preview(tmp_path, "3d", {"part": part}, None, names)
    assert _measure(shown, "volume_m3") == pytest.approx(turn * 2 * 2, rel=1e-9)
    assert _sizes(shown) == pytest.approx(
        {
            "part.side1": 4 * turn,
            "part.side2": 3 * turn,
            "part.side3": 4 * turn,
            "part.side4": turn,
            "part.start": 2,
            "part.end": 2,
        }
    )
    assert _where(shown, "part.start") == pytest.approx((2, 0, 0.5), abs=1e-9)
    end = (2 * math.cos(turn), 2 * math.sin(turn), 0.5)
    assert _where(shown, "part.end") == pytest.approx(end, abs=1e-9)
    assert shown.report["boundaries"]["cuts"]["faces"] == 2


def test_a_vase_that_reaches_the_axis(tmp_path: Path) -> None:
    """A cone on a cylinder, with half a ball under it: the axis is no face."""
    vase = {
        "primitive": "revolve",
        "start": ["0 m", "-1 m"],
        "segments": [
            _to(1, 0, "bowl", (math.sqrt(0.5), -math.sqrt(0.5))),
            _to(1, 2, "wall"),
            _to(0, 3, "roof"),
            _to(0, -1),
        ],
    }
    shown = _preview(tmp_path, "3d", {"vase": vase})
    volume = math.pi * (2 / 3 + 2 + 1 / 3)
    assert _measure(shown, "volume_m3") == pytest.approx(volume, rel=1e-9)
    assert _sizes(shown) == pytest.approx(
        {
            "vase.bowl": 2 * math.pi,
            "vase.wall": 4 * math.pi,
            "vase.roof": math.pi * math.sqrt(2),
        }
    )
    regions = {"body": "vase"}
    message = _problem(tmp_path, "3d", {"vase": vase}, regions, {"b": "vase.side4"})
    assert "vase.side4 is on the axis of the revolve" in message


def test_a_mirrored_revolve_is_exact(tmp_path: Path) -> None:
    """A cone pointing up, turned to point along x and mirrored to point along -x."""
    cone = {
        "primitive": "revolve",
        "points": _m((0, 0), (1, 0), (0, 3)),
        "angle": "90 deg",
        "rotate": {"angle": "90 deg", "axis": "y"},
        "mirror": {"normal": "x"},
    }
    shown = _preview(tmp_path, "3d", {"cone": cone})
    assert _measure(shown, "volume_m3") == pytest.approx(math.pi / 4, rel=1e-9)
    assert _sizes(shown) == pytest.approx(
        {
            "cone.side1": math.pi / 4,
            "cone.side2": math.pi * math.sqrt(10) / 4,
            "cone.start": 1.5,
            "cone.end": 1.5,
        }
    )
    # (x, y, z) turns to (z, y, -x) and mirrors to (-z, y, -x).
    assert _where(shown, "cone.side1") == pytest.approx((0, 0.5, -0.5), abs=0.01)
    assert _where(shown, "cone.start") == pytest.approx((-1.5, 0, -0.5), abs=1e-6)
    assert _where(shown, "cone.end") == pytest.approx((-1.5, 0.5, 0), abs=1e-6)


def test_solids_from_outlines_in_booleans(tmp_path: Path) -> None:
    """A revolved pipe through an extruded block: what is left, and what the pipe fills."""
    shapes: Shapes = {
        "block": {
            "primitive": "extrude",
            "points": _m((-2, -2), (2, -2), (2, 2), (-2, 2)),
            "height": "3 m",
        },
        "pin": {"primitive": "revolve", "points": _m((0, 0), (1, 0), (1, 3), (0, 3))},
    }
    regions = {"body": {"difference": ["block", "pin"]}, "core": "pin"}
    shown = _preview(tmp_path, "3d", shapes, regions, {"foot": "block.start", "tip": "pin.side3"})
    assert _measure(shown, "volume_m3") == pytest.approx(48 - 3 * math.pi, rel=1e-9)
    assert _measure(shown, "volume_m3", "core") == pytest.approx(3 * math.pi, rel=1e-9)
    [between] = [face for face in shown.faces if face.interface]
    assert between.sides == ("pin.side2",) and between.size == pytest.approx(6 * math.pi)
    # The end of the pin is flush with the block: two sides hold it, the pin's whole.
    assert shown.report["boundaries"]["tip"]["area_m2"] == pytest.approx(math.pi)


@pytest.mark.parametrize("mirror", [{}, {"mirror": {"normal": "z"}}])
def test_the_solids_mesh_with_positive_cells(tmp_path: Path, mirror: dict[str, Any]) -> None:
    """The volume of the cells is that of the solid, less what flat cells miss of the curves."""
    from omphys.domain.geometry import Space
    from omphys.infrastructure.gmsh.csg import ShapeSource, build_shape

    solids = {
        "ring": ({"primitive": "revolve", **_slot(2, 0)}, 2 * math.pi * 4 * (8 + math.pi)),
        "part": (
            {"primitive": "revolve", "points": _m(*L_POINTS), "angle": "70 deg"},
            math.radians(70) * (4.5 + 0.5),
        ),
        "beam": ({"primitive": "extrude", **_slot(0, 0), "height": "2 m"}, 2 * (8 + math.pi)),
    }
    for name, (fields, volume) in solids.items():
        spec = ShapeSource.model_validate({**fields, **mirror})
        shape = build_shape(spec, Space.SOLID, ("geometry", "source", "shapes", name))
        gmsh.initialize()
        try:
            gmsh.option.setNumber("General.Terminal", 0)
            gmsh.option.setNumber("Mesh.MeshSizeMax", 0.6)
            [(_, tag)] = shape.add(gmsh)
            gmsh.model.occ.synchronize()
            assert gmsh.model.getEntities(3) == [(3, tag)]
            above = [gmsh.model.getAdjacencies(2, t)[0] for _, t in gmsh.model.getEntities(2)]
            assert all(len(up) == 1 for up in above)  # no face is left over from the outline
            assert gmsh.model.occ.getMass(3, tag) == pytest.approx(volume, rel=1e-9)
            gmsh.model.mesh.generate(3)
            _, determinants, _ = gmsh.model.mesh.getJacobians(4, [0.25, 0.25, 0.25])
            assert min(determinants) > 0
            assert sum(determinants) / 6 == pytest.approx(volume, rel=0.03)
        finally:
            gmsh.finalize()


def test_a_revolved_line_almost_square_to_the_axis(tmp_path: Path) -> None:
    """OpenCASCADE may make its face a plane or a cone: the side is found either way."""
    for rise in (0, 1e-12, 1e-9, 1e-7, 1e-5):
        points = _m((1, 0), (2, 0), (2, 1 + rise), (1, 1))
        shown = _preview(tmp_path, "3d", {"ring": {"primitive": "revolve", "points": points}})
        sizes = _sizes(shown)
        assert set(sizes) == {f"ring.side{k}" for k in (1, 2, 3, 4)}
        assert sizes["ring.side3"] == pytest.approx(3 * math.pi, rel=1e-4)


def test_an_outline_of_micrometres(tmp_path: Path) -> None:
    """A channel 50 by 20 micrometres, turned round an axis 100 micrometres away."""
    points = [["100 um", "0 um"], ["150 um", "0 um"], ["150 um", "20 um"], ["100 um", "20 um"]]
    ring = {"primitive": "revolve", "points": points}
    shown = _preview(tmp_path, "3d", {"ring": ring}, None, {"wall": "ring.side2"})
    volume = 2 * math.pi * 125e-6 * 50e-6 * 20e-6
    assert _measure(shown, "volume_m3") == pytest.approx(volume, rel=1e-9)
    assert len(_sizes(shown)) == 4


WRITTEN = """\
schema_version: 1
name: written
parameters: {w: 4 cm, h: 2 cm}
geometry:
  space: 2d
  regions: [body]
  boundaries: [arch, base]
  source:
    shapes:
      door:
        primitive: profile
        start: [0 cm, 0 cm]
        segments:
          - {to: [$w, 0 cm], name: base}
          - {to: [$w, $h]}
          - {to: [0 cm, $h], through: [$(w/2), $(h + w/2)], name: arch}
          - {to: [0 cm, 0 cm]}
    regions: {body: door}
    boundaries: {arch: door.arch, base: door.base}
"""


def test_an_outline_with_parameters_and_the_line_of_an_error(tmp_path: Path) -> None:
    path = tmp_path / "model.yaml"
    path.write_text(WRITTEN, encoding="utf-8")
    for width in (4, 6):
        report = preview(path, geometry_only=True, parameters={"w": f"{width} cm"})
        assert report.preview is not None, [str(p) for p in report.problems]
        area = (2 * width + math.pi * width**2 / 8) * 1e-4
        assert _measure(report.preview, "area_m2") == pytest.approx(area, rel=1e-9)
    path.write_text(WRITTEN.replace("- {to: [$w, $h]}", "- {to: [-1 cm, $h]}"), encoding="utf-8")
    [problem] = preview(path, geometry_only=True).problems
    assert "crosses or touches" in str(problem)
    assert f"{path}:16:" in str(problem) or f"{path}:17:" in str(problem)


def test_the_examples_of_the_guide(tmp_path: Path) -> None:
    page = Path(__file__).parents[3] / "docs" / "how-to" / "build-a-geometry-from-shapes.md"
    blocks = re.findall(r"```yaml\n(.*?)```", page.read_text(encoding="utf-8"), re.DOTALL)
    flat, solid = [b for b in blocks if "segments:" in b]
    path = tmp_path / "model.yaml"
    path.write_text(f"schema_version: 1\nname: guide\n{flat}", encoding="utf-8")
    shown = preview(path, geometry_only=True).preview
    assert shown is not None
    assert _measure(shown, "area_m2", "bracket") == pytest.approx(10e-4)
    assert _measure(shown, "area_m2", "door") == pytest.approx((12 + 2 * math.pi) * 1e-4)
    path.write_text(f"schema_version: 1\nname: guide\n{solid}", encoding="utf-8")
    shown = preview(path, geometry_only=True).preview
    assert shown is not None
    assert _measure(shown, "volume_m3", "beam") == pytest.approx(200e-6)
    volume = math.pi * (9 * 6 - 6.25 * 5) * 1e-6
    assert _measure(shown, "volume_m3", "cup") == pytest.approx(volume)
    assert shown.report["boundaries"]["inside"]["faces"] == 2
