"""Shapes that are turned, mirrored, moved and repeated (ADR 0066, stage 2).

Areas, volumes, the place of each side and the faces a boundary takes are compared with
exact values, in 2D, axisymmetric and 3D. Only Gmsh is needed: no dolfinx.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import pytest
import yaml

from omphys.application.ports.preview import NO_TAG, FaceSides, GeometryPreview
from omphys.interfaces.api import preview, validate

pytestmark = pytest.mark.integration

try:
    import gmsh
except (ImportError, OSError) as error:  # OSError: the wheel misses a system library
    pytest.skip(f"Gmsh does not load here: {error}", allow_module_level=True)


def _write(
    folder: Path,
    space: str,
    shapes: dict[str, Any],
    regions: dict[str, Any],
    boundaries: dict[str, Any] | None = None,
) -> Path:
    model = {
        "schema_version": 1,
        "name": "moved",
        "geometry": {
            "space": space,
            "regions": list(regions),
            "boundaries": list(boundaries or {}),
            "source": {"shapes": shapes, "regions": regions, "boundaries": boundaries or {}},
        },
    }
    path = folder / "model.yaml"
    path.write_text(yaml.safe_dump(model, sort_keys=False), encoding="utf-8")
    return path


def _preview(folder: Path, space: str, *parts: Any) -> GeometryPreview:
    report = preview(_write(folder, space, *parts), geometry_only=True)
    assert report.ok and report.preview is not None, [str(p) for p in report.problems]
    return report.preview


def _problem(folder: Path, space: str, *parts: Any) -> str:
    report = preview(_write(folder, space, *parts), geometry_only=True)
    assert not report.ok
    return " | ".join(str(problem) for problem in report.problems)


def _outer(shown: GeometryPreview) -> list[FaceSides]:
    return [face for face in shown.faces if not face.interface]


def _sizes(shown: GeometryPreview) -> dict[str, float]:
    """Total size of the outer faces that each side holds whole."""
    total: dict[str, float] = {}
    for face in _outer(shown):
        for side in face.sides:
            total[side] = total.get(side, 0.0) + face.size
    return total


def _middle(shown: GeometryPreview, entities: set[int]) -> tuple[float, ...]:
    """Centre of the box of some faces, from the points of their cells (m)."""
    points = [
        shown.points[node]
        for cell, entity, d in zip(shown.cells, shown.entity, shown.cell_dimension, strict=True)
        if d == shown.dimension - 1 and entity in entities
        for node in cell
    ]
    assert points
    return tuple((min(x) + max(x)) / 2 for x in zip(*points, strict=True))


def _where(shown: GeometryPreview, side: str) -> tuple[float, ...]:
    """Centre of the box of the outer faces that a side holds whole."""
    return _middle(shown, {face.entity for face in _outer(shown) if side in face.sides})


def _taken(shown: GeometryPreview, boundary: str) -> set[int]:
    tag = shown.boundary_tags[boundary]
    return {e for e, b in zip(shown.entity, shown.boundary, strict=True) if b == tag}


def _rectangle(x: float, y: float, dx: float, dy: float, **more: Any) -> dict[str, Any]:
    return {
        "primitive": "rectangle",
        "origin": [f"{x} m", f"{y} m"],
        "size": [f"{dx} m", f"{dy} m"],
        **more,
    }


def _box(*v: float, **more: Any) -> dict[str, Any]:
    return {
        "primitive": "box",
        "origin": [f"{x} m" for x in v[:3]],
        "size": [f"{x} m" for x in v[3:]],
        **more,
    }


# ----------------------------------------------------------------------------- 2D


def test_a_turned_plate_keeps_its_side_names(tmp_path: Path) -> None:
    turn = {"rotate": {"angle": "30 deg", "center": ["2 m", "1 m"]}}
    shapes = {
        "plate": _rectangle(0, 0, 4, 2, **turn),
        "hole": {"primitive": "disk", "radius": "0.5 m", "center": ["2 m", "1 m"]},
    }
    regions = {"body": {"difference": ["plate", "hole"]}}
    shown = _preview(tmp_path, "2d", shapes, regions, {"right": "plate.xmax"})
    assert shown.report["regions"]["body"]["area_m2"] == pytest.approx(8 - math.pi / 4, rel=1e-12)
    assert _sizes(shown) == pytest.approx(
        {
            "plate.xmin": 2,
            "plate.xmax": 2,
            "plate.ymin": 4,
            "plate.ymax": 4,
            "hole.outer": math.pi,
        }
    )
    c, s = math.cos(math.pi / 6), math.sin(math.pi / 6)
    assert _where(shown, "plate.xmax") == pytest.approx((2 + 2 * c, 1 + 2 * s, 0))
    assert _where(shown, "plate.ymax") == pytest.approx((2 - s, 1 + c, 0))
    assert _where(shown, "plate.xmin") == pytest.approx((2 - 2 * c, 1 - 2 * s, 0))
    # The boundary takes the face that the preview says lies on the side.
    assert shown.report["boundaries"]["right"]["length_m"] == pytest.approx(2)
    assert _middle(shown, _taken(shown, "right")) == pytest.approx((2 + 2 * c, 1 + 2 * s, 0))


def test_a_quarter_turn_swaps_the_sides(tmp_path: Path) -> None:
    """A 4 x 2 plate turned 90 degrees about the origin lies at -2 <= x <= 0, 0 <= y <= 4."""
    shapes = {"plate": _rectangle(0, 0, 4, 2, rotate={"angle": "0.25 turn"})}
    shown = _preview(tmp_path, "2d", shapes, {"body": "plate"})
    assert _where(shown, "plate.xmax") == pytest.approx((-1, 4, 0))
    assert _where(shown, "plate.ymax") == pytest.approx((-2, 2, 0))
    assert _where(shown, "plate.ymin") == pytest.approx((0, 2, 0), abs=1e-12)
    assert _sizes(shown) == pytest.approx(
        {"plate.xmin": 2, "plate.xmax": 2, "plate.ymin": 4, "plate.ymax": 4}
    )


def _signed_area(shown: GeometryPreview) -> float:
    total = 0.0
    for cell, d in zip(shown.cells, shown.cell_dimension, strict=True):
        if d == 2:
            p, q, r = (shown.points[node] for node in cell)
            total += ((q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])) / 2
    return total


def test_a_mirrored_plate_swaps_its_sides_and_keeps_its_orientation(tmp_path: Path) -> None:
    """A plate at 1 <= x <= 3 mirrored across x = 0 lies at -3 <= x <= -1."""
    plain = _preview(tmp_path, "2d", {"plate": _rectangle(1, 0, 2, 1)}, {"body": "plate"})
    mirror = {"mirror": {"normal": "x"}, "move": ["0 m", "0.5 m"]}
    shapes = {"plate": _rectangle(1, 0, 2, 1, **mirror)}
    shown = _preview(tmp_path, "2d", shapes, {"body": "plate"}, {"far": "plate.xmax"})
    assert shown.report["regions"]["body"]["area_m2"] == pytest.approx(2, rel=1e-12)
    assert _where(shown, "plate.xmax") == pytest.approx((-3, 1, 0))
    assert _where(shown, "plate.xmin") == pytest.approx((-1, 1, 0))
    assert _where(shown, "plate.ymax") == pytest.approx((-2, 1.5, 0))
    assert _middle(shown, _taken(shown, "far")) == pytest.approx((-3, 1, 0))
    assert _signed_area(plain) == pytest.approx(2)
    assert _signed_area(shown) == pytest.approx(2)  # counter-clockwise triangles, as before


def test_a_mirror_across_an_oblique_line(tmp_path: Path) -> None:
    """Across the line y = x a point (x, y) goes to (y, x)."""
    mirror = {"mirror": {"normal": [1, -1]}}
    shapes = {"plate": _rectangle(1, 0, 2, 1, **mirror)}
    shown = _preview(tmp_path, "2d", shapes, {"body": "plate"})
    assert _where(shown, "plate.xmax") == pytest.approx((0.5, 3, 0))
    assert _where(shown, "plate.ymin") == pytest.approx((0, 2, 0), abs=1e-12)
    assert _signed_area(shown) == pytest.approx(2)


def test_the_union_merges_the_aligned_sides_of_moved_shapes(tmp_path: Path) -> None:
    """Two plates side by side, one of them mirrored into place and the other turned."""
    shapes = {
        "left": _rectangle(0, 0, 1, 1, mirror={"normal": "x", "point": ["0.5 m", "0 m"]}),
        "right": _rectangle(0, 0, 1, 2, rotate={"angle": "-90 deg"}, move=["1 m", "1 m"]),
    }
    regions = {"body": {"union": ["left", "right"]}}
    shown = _preview(tmp_path, "2d", shapes, regions)
    assert shown.report["regions"]["body"]["area_m2"] == pytest.approx(3, rel=1e-12)
    assert sum(face.size for face in _outer(shown)) == pytest.approx(8)
    # The bottom is the bottom of the mirrored plate and the left of the turned one.
    merged = next(face for face in shown.faces if "left.ymin" in face.partial)
    assert merged.sides == () and merged.joint and merged.size == pytest.approx(3)
    assert merged.partial == ("left.ymin", "right.xmax")
    named = _preview(tmp_path, "2d", shapes, regions, {"base": list(merged.partial)})
    assert named.report["boundaries"]["base"]["edges"] == 1
    apart = _preview(tmp_path, "2d", shapes, regions, {"base": "right.xmax"})
    assert _sizes(apart)["left.ymin"] == pytest.approx(1)
    assert _sizes(apart)["right.xmax"] == pytest.approx(2)
    assert apart.report["boundaries"]["base"]["length_m"] == pytest.approx(2)
    assert _middle(apart, _taken(apart, "base")) == pytest.approx((2, 0, 0), abs=1e-9)
    # The mirrored plate's xmax is the outer end, at x = 0.
    assert _where(apart, "left.xmax") == pytest.approx((0, 0.5, 0), abs=1e-9)


SIDES_2D = ("xmin", "xmax", "ymin", "ymax")
ROUND = 0.03
"""How far the box of the mesh of a hole may be from the hole's own, in m (a tenth of 0.3 m)."""


def _holes(repeat: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    hole = {"primitive": "disk", "radius": "0.3 m", "center": ["1 m", "1.5 m"], "repeat": repeat}
    shapes = {"plate": _rectangle(0, 0, 10, 5), "hole": hole}
    return shapes, {"body": {"difference": ["plate", "hole"]}}


def test_a_side_of_a_repeated_shape_is_that_of_every_copy(tmp_path: Path) -> None:
    shapes, regions = _holes({"count": 4, "step": ["2 m", "0 m"]})
    rim = 2 * math.pi * 0.3
    shown = _preview(tmp_path, "2d", shapes, regions, {"holes": "hole.outer"})
    area = 50 - 4 * math.pi * 0.09
    assert shown.report["regions"]["body"]["area_m2"] == pytest.approx(area, rel=1e-12)
    assert shown.report["shapes"]["hole"] == {"primitive": "disk", "copies": 4}
    assert shown.report["boundaries"]["holes"]["length_m"] == pytest.approx(4 * rim)
    assert len(_taken(shown, "holes")) == 4
    assert _sizes(shown) == pytest.approx(
        {
            **{f"hole[{k}].outer": rim for k in (1, 2, 3, 4)},
            **{f"plate.{side}": 10 if side[0] == "y" else 5 for side in SIDES_2D},
        }
    )
    for k in (1, 2, 3, 4):
        assert _where(shown, f"hole[{k}].outer") == pytest.approx((2 * k - 1, 1.5, 0), abs=ROUND)


def test_one_copy_of_a_repeated_shape_can_be_named(tmp_path: Path) -> None:
    shapes, regions = _holes({"count": 4, "step": ["2 m", "0 m"]})
    names = {"third": "hole[3].outer", "others": ["hole[1].outer", "hole[2].outer"]}
    shown = _preview(tmp_path, "2d", shapes, regions, names)
    assert _middle(shown, _taken(shown, "third")) == pytest.approx((5, 1.5, 0), abs=ROUND)
    assert _middle(shown, _taken(shown, "others")) == pytest.approx((2, 1.5, 0), abs=ROUND)
    assert shown.report["unselected_outer_edges"] == 5  # the plate's four and the last hole


def test_two_repeats_make_a_grid(tmp_path: Path) -> None:
    grid = [{"count": 3, "step": ["2 m", "0 m"]}, {"count": 2, "step": ["0 m", "2 m"]}]
    shapes, regions = _holes(grid)
    shown = _preview(tmp_path, "2d", shapes, regions, {"one": "hole[3,2].outer"})
    area = 50 - 6 * math.pi * 0.09
    assert shown.report["regions"]["body"]["area_m2"] == pytest.approx(area, rel=1e-12)
    assert _middle(shown, _taken(shown, "one")) == pytest.approx((5, 3.5, 0), abs=ROUND)
    assert _where(shown, "hole[1,2].outer") == pytest.approx((1, 3.5, 0), abs=ROUND)
    assert _where(shown, "hole[2,1].outer") == pytest.approx((3, 1.5, 0), abs=ROUND)


def test_copies_around_a_centre(tmp_path: Path) -> None:
    """Six holes on a circle of radius 1 m about the middle of a disk."""
    around = {"count": 6, "angle": "60 deg", "center": ["0 m", "0 m"]}
    shapes = {
        "plate": {"primitive": "disk", "radius": "2 m"},
        "hole": {"primitive": "disk", "radius": "0.2 m", "center": ["1 m", "0 m"]},
    }
    shapes["hole"]["repeat"] = around
    shown = _preview(tmp_path, "2d", shapes, {"body": {"difference": ["plate", "hole"]}})
    area = math.pi * (4 - 6 * 0.04)
    assert shown.report["regions"]["body"]["area_m2"] == pytest.approx(area, rel=1e-12)
    for k in range(6):
        angle = k * math.pi / 3
        centre = (math.cos(angle), math.sin(angle), 0)
        assert _where(shown, f"hole[{k + 1}].outer") == pytest.approx(centre, abs=0.02)


def test_a_copy_with_no_face_is_an_error_only_when_named(tmp_path: Path) -> None:
    """The fifth hole falls outside the plate: all of them is fine, that one is not."""
    shapes, regions = _holes({"count": 5, "step": ["2.5 m", "0 m"]})
    shown = _preview(tmp_path, "2d", shapes, regions, {"holes": "hole.outer"})
    assert len(_taken(shown, "holes")) == 4
    message = _problem(tmp_path, "2d", shapes, regions, {"holes": "hole[5].outer"})
    assert "no outer edge on hole[5].outer" in message
    both = {"holes": ["hole[1].outer", "hole[5].outer"]}
    message = _problem(tmp_path, "2d", shapes, regions, both)
    assert "no part of hole[5].outer is left on the result" in message
    # A side that no copy has on the result is still an error.
    shapes["hole"]["center"] = ["20 m", "1.5 m"]
    both = {"holes": ["plate.xmin", "hole.outer"]}
    message = _problem(tmp_path, "2d", shapes, regions, both)
    assert "no part of hole.outer is left on the result" in message


def test_overlapping_copies_are_one_region(tmp_path: Path) -> None:
    """Three unit squares, each half a side after the other: 2 m x 1 m."""
    shapes = {"tile": _rectangle(0, 0, 1, 1, repeat={"count": 3, "step": ["0.5 m", "0 m"]})}
    shown = _preview(tmp_path, "2d", shapes, {"body": "tile"}, {"end": "tile[3].xmax"})
    assert shown.report["regions"]["body"]["area_m2"] == pytest.approx(2, rel=1e-12)
    assert sum(face.size for face in _outer(shown)) == pytest.approx(6)
    assert _middle(shown, _taken(shown, "end")) == pytest.approx((2, 0.5, 0))


def test_a_moved_shape_in_no_region_is_shown_where_it_is(tmp_path: Path) -> None:
    shapes, regions = _holes({"count": 2, "step": ["2 m", "0 m"]})
    alone = _preview(tmp_path, "2d", shapes, regions)
    new = _rectangle(0, 0, 1, 1, move=["20 m", "0 m"], repeat={"count": 3, "step": ["2 m", "0 m"]})
    shown = _preview(tmp_path, "2d", {**shapes, "new": new}, regions)
    assert shown.faces == alone.faces
    assert shown.cells[: len(alone.cells)] == alone.cells
    assert len(shown.unused["new"]) == 3
    assert max(p[0] for p in shown.points) == pytest.approx(25)
    assert {*shown.region[len(alone.cells) :]} == {NO_TAG}


WRITTEN = """\
schema_version: 1
name: written
parameters: {pitch: 2 m, tilt: 90 deg}
geometry:
  space: 2d
  regions: [body]
  boundaries: [second, others, top]
  source:
    shapes:
      plate: {primitive: rectangle, size: [10 m, 5 m], rotate: {angle: $tilt}}
      hole:
        primitive: disk
        radius: 0.3 m
        center: [1 m, 1.5 m]
        rotate: {angle: $tilt, center: [0 m, 0 m]}
        repeat: {count: 4, step: [0 m, $pitch]}
    regions:
      body: {difference: [plate, hole]}
    boundaries:
      second: hole[2].outer
      others: ["hole[1].outer", "hole[3].outer", "hole[4].outer"]
      top: plate.xmax
"""


def test_the_keys_as_written_in_a_file_with_parameters(tmp_path: Path) -> None:
    """The plate and its row of holes, turned to stand: -5 <= x <= 0, 0 <= y <= 10."""
    path = tmp_path / "model.yaml"
    path.write_text(WRITTEN, encoding="utf-8")
    report = preview(path, geometry_only=True)
    assert report.ok and report.preview is not None, [str(p) for p in report.problems]
    shown = report.preview
    area = 50 - 4 * math.pi * 0.09
    assert shown.report["regions"]["body"]["area_m2"] == pytest.approx(area, rel=1e-12)
    assert _middle(shown, _taken(shown, "second")) == pytest.approx((-1.5, 3, 0), abs=ROUND)
    assert _middle(shown, _taken(shown, "others")) == pytest.approx((-1.5, 4, 0), abs=ROUND)
    assert _middle(shown, _taken(shown, "top")) == pytest.approx((-2.5, 10, 0))
    wider = preview(path, geometry_only=True, parameters={"pitch": "2.5 m"})
    assert wider.preview is not None, [str(p) for p in wider.problems]
    assert _middle(wider.preview, _taken(wider.preview, "second")) == pytest.approx(
        (-1.5, 3.5, 0), abs=ROUND
    )


def test_an_error_of_a_transformation_has_its_line(tmp_path: Path) -> None:
    path = tmp_path / "model.yaml"
    path.write_text(WRITTEN.replace("step: [0 m, $pitch]", "step: [0 m, 0 m]"), encoding="utf-8")
    report = preview(path, geometry_only=True)
    [problem] = report.problems
    assert "repeat.step must not be zero" in str(problem)
    assert f"{path}:16:" in str(problem)  # the line of repeat


# ----------------------------------------------------------------------------- axisymmetric


def test_a_turned_section_and_its_revolved_sizes(tmp_path: Path) -> None:
    """A square at 1 <= r <= 2 turned 90 degrees about (1, 0) lies at 0 <= r <= 1: a cylinder."""
    turn = {"rotate": {"angle": "90 deg", "center": ["1 m", "0 m"]}}
    shapes = {"bar": _rectangle(1, 0, 1, 1, **turn)}
    names = {"top": "bar.xmax", "skin": "bar.ymin"}
    shown = _preview(tmp_path, "2d_axisymmetric", shapes, {"body": "bar"}, names)
    body = shown.report["regions"]["body"]
    assert body["area_m2"] == pytest.approx(1, rel=1e-12)
    assert body["revolved_volume_m3"] == pytest.approx(math.pi, rel=1e-12)
    assert shown.report["boundaries"]["top"]["revolved_area_m2"] == pytest.approx(math.pi)
    assert shown.report["boundaries"]["skin"]["revolved_area_m2"] == pytest.approx(2 * math.pi)
    assert _middle(shown, _taken(shown, "top")) == pytest.approx((0.5, 1, 0))
    assert _middle(shown, _taken(shown, "skin")) == pytest.approx((1, 0.5, 0))
    assert _where(shown, "bar.ymax") == pytest.approx((0, 0.5, 0), abs=1e-12)  # on the axis
    assert _where(shown, "bar.xmin") == pytest.approx((0.5, 0, 0), abs=1e-12)


def test_a_ball_on_the_axis_is_mirrored_and_repeated_along_it(tmp_path: Path) -> None:
    ball = {
        "primitive": "disk",
        "radius": "1 m",
        "center": ["0 m", "2 m"],
        "mirror": {"normal": "y"},
        "repeat": {"count": 2, "step": ["0 m", "-3 m"]},
    }
    shown = _preview(tmp_path, "2d_axisymmetric", {"ball": ball}, {"body": "ball"})
    body = shown.report["regions"]["body"]
    assert body["revolved_volume_m3"] == pytest.approx(2 * 4 * math.pi / 3, rel=1e-9)
    assert _sizes(shown) == pytest.approx(
        {
            "ball[1].outer": math.pi,
            "ball[1].axis": 2,
            "ball[2].outer": math.pi,
            "ball[2].axis": 2,
        }
    )
    assert _where(shown, "ball[1].axis") == pytest.approx((0, -2, 0), abs=1e-12)
    assert _where(shown, "ball[2].outer") == pytest.approx((0.5, -5, 0), abs=0.05)
    assert min(p[0] for p in shown.points) == pytest.approx(0, abs=1e-12)


def test_a_torus_section_repeated_along_the_axis(tmp_path: Path) -> None:
    """Pappus: a disk of radius a centred at r = R sweeps 2 pi R pi a^2."""
    ring = {"primitive": "disk", "radius": "0.5 m", "center": ["2 m", "0 m"]}
    ring["repeat"] = {"count": 3, "step": ["0 m", "2 m"]}
    names = {"last": "ring[3].outer"}
    shown = _preview(tmp_path, "2d_axisymmetric", {"ring": ring}, {"body": "ring"}, names)
    volume = 3 * 2 * math.pi * 2 * math.pi * 0.25
    assert shown.report["regions"]["body"]["revolved_volume_m3"] == pytest.approx(volume)
    assert _middle(shown, _taken(shown, "last")) == pytest.approx((2, 4, 0), abs=0.05)
    area = 2 * math.pi * 2 * 2 * math.pi * 0.5
    assert shown.report["boundaries"]["last"]["revolved_area_m2"] == pytest.approx(area)


# ----------------------------------------------------------------------------- 3D


def _plate_with_holes() -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """The example of ADR 0066."""
    shapes = {
        "block": {"primitive": "box", "size": ["10 cm", "5 cm", "1 cm"]},
        "hole": {
            "primitive": "cylinder",
            "radius": "3 mm",
            "height": "1 cm",
            "origin": ["1 cm", "2.5 cm", "0 cm"],
            "repeat": {"count": 4, "step": ["2 cm", "0 cm", "0 cm"]},
        },
    }
    regions = {"plate": {"difference": ["block", "hole"]}}
    return shapes, regions, {"holes": "hole.outer", "base": "block.zmin"}


def test_a_plate_with_four_holes(tmp_path: Path) -> None:
    shown = _preview(tmp_path, "3d", *_plate_with_holes())
    bore = math.pi * 3e-3**2
    volume = 0.1 * 0.05 * 0.01 - 4 * bore * 0.01
    assert shown.report["regions"]["plate"]["volume_m3"] == pytest.approx(volume, rel=1e-9)
    holes, base = shown.report["boundaries"]["holes"], shown.report["boundaries"]["base"]
    assert holes["area_m2"] == pytest.approx(4 * 2 * math.pi * 3e-3 * 0.01, rel=1e-9)
    assert holes["faces"] == 4
    assert base["area_m2"] == pytest.approx(0.1 * 0.05 - 4 * bore, rel=1e-9)
    assert _where(shown, "hole[3].outer") == pytest.approx((0.05, 0.025, 0.005), abs=3e-4)
    assert _middle(shown, _taken(shown, "holes")) == pytest.approx((0.04, 0.025, 0.005), abs=3e-4)


def test_a_turned_drilled_block(tmp_path: Path) -> None:
    """A 4 x 2 x 1 block and its hole, turned 90 degrees about z: -2 <= x <= 0, 0 <= y <= 4."""
    turn = {"rotate": {"angle": "90 deg", "axis": "z"}}
    hole = {"primitive": "cylinder", "radius": "0.5 m", "height": "1 m", **turn}
    hole["origin"] = ["2 m", "1 m", "0 m"]
    shapes = {"block": _box(0, 0, 0, 4, 2, 1, **turn), "hole": hole}
    regions = {"body": {"difference": ["block", "hole"]}}
    shown = _preview(tmp_path, "3d", shapes, regions, {"end": "block.xmax", "bore": "hole.outer"})
    volume = 8 - math.pi / 4
    assert shown.report["regions"]["body"]["volume_m3"] == pytest.approx(volume, rel=1e-9)
    cap = math.pi / 4
    assert _sizes(shown) == pytest.approx(
        {
            "block.xmin": 2,
            "block.xmax": 2,
            "block.ymin": 4,
            "block.ymax": 4,
            "block.zmin": 8 - cap,
            "block.zmax": 8 - cap,
            "hole.outer": math.pi,
        }
    )
    assert _middle(shown, _taken(shown, "end")) == pytest.approx((-1, 4, 0.5))
    assert _middle(shown, _taken(shown, "bore")) == pytest.approx((-1, 2, 0.5), abs=0.05)
    assert _where(shown, "block.ymax") == pytest.approx((-2, 2, 0.5))
    assert _where(shown, "block.zmax") == pytest.approx((-1, 2, 1))


def _tube() -> dict[str, Any]:
    """A tube along z, 1 <= z <= 3; turned about x, mirrored across y = 0 and moved.

    The turn takes z to y and y to -z, so the tube lies at -3 <= y <= -1; the mirror puts it
    at 1 <= y <= 3, its bottom at y = 1; the move raises it by 5 m.
    """
    return {
        "primitive": "cylinder",
        "radius": "1 m",
        "inner_radius": "0.5 m",
        "height": "2 m",
        "origin": ["0 m", "0 m", "1 m"],
        "rotate": {"angle": "90 deg", "axis": "x"},
        "mirror": {"normal": "y"},
        "move": ["0 m", "0 m", "5 m"],
    }


def test_a_turned_mirrored_and_moved_tube(tmp_path: Path) -> None:
    names = {"near": "tube.bottom", "far": "tube.top", "bore": "tube.inner"}
    shown = _preview(tmp_path, "3d", {"tube": _tube()}, {"body": "tube"}, names)
    # Exact to rounding: the surfaces are still a cylinder and planes, not splines.
    volume = math.pi * (1 - 0.25) * 2
    assert shown.report["regions"]["body"]["volume_m3"] == pytest.approx(volume, rel=1e-12)
    ring = math.pi * 0.75
    assert shown.report["boundaries"]["near"]["area_m2"] == pytest.approx(ring, rel=1e-12)
    assert _middle(shown, _taken(shown, "near")) == pytest.approx((0, 1, 5), abs=0.05)
    assert _middle(shown, _taken(shown, "far")) == pytest.approx((0, 3, 5), abs=0.05)
    assert _middle(shown, _taken(shown, "bore")) == pytest.approx((0, 2, 5), abs=0.05)
    assert shown.report["boundaries"]["bore"]["area_m2"] == pytest.approx(2 * math.pi, rel=1e-12)
    assert _sizes(shown)["tube.outer"] == pytest.approx(4 * math.pi)


def test_a_box_turned_about_an_oblique_axis(tmp_path: Path) -> None:
    """A third of a turn about (1, 1, 1) takes x to y, y to z and z to x."""
    turn = {"rotate": {"angle": "120 deg", "axis": [1, 1, 1]}}
    shown = _preview(tmp_path, "3d", {"block": _box(0, 0, 0, 1, 2, 3, **turn)}, {"body": "block"})
    assert shown.report["regions"]["body"]["volume_m3"] == pytest.approx(6, rel=1e-12)
    assert _where(shown, "block.xmax") == pytest.approx((1.5, 1, 1))  # now at y = 1
    assert _where(shown, "block.ymax") == pytest.approx((1.5, 0.5, 2))  # now at z = 2
    assert _where(shown, "block.zmax") == pytest.approx((3, 0.5, 1))  # now at x = 3
    assert _sizes(shown)["block.zmax"] == pytest.approx(2)


def test_copies_around_an_axis_in_3d(tmp_path: Path) -> None:
    """Four bolt holes around the axis of a flange."""
    hole = {
        "primitive": "cylinder",
        "radius": "0.1 m",
        "height": "0.5 m",
        "origin": ["0.7 m", "0 m", "0 m"],
        "repeat": {"count": 4, "angle": "90 deg", "axis": "z"},
    }
    shapes = {"disc": {"primitive": "cylinder", "radius": "1 m", "height": "0.5 m"}, "hole": hole}
    regions = {"flange": {"difference": ["disc", "hole"]}}
    shown = _preview(tmp_path, "3d", shapes, regions, {"west": "hole[3].outer"})
    volume = math.pi * 0.5 * (1 - 4 * 0.01)
    assert shown.report["regions"]["flange"]["volume_m3"] == pytest.approx(volume, rel=1e-9)
    assert _middle(shown, _taken(shown, "west")) == pytest.approx((-0.7, 0, 0.25), abs=0.01)
    assert _where(shown, "hole[2].outer") == pytest.approx((0, 0.7, 0.25), abs=0.01)


def test_a_mirrored_solid_meshes_with_positive_cells(tmp_path: Path) -> None:
    """The cells of a mirrored body are not inverted."""
    from omphys.infrastructure.gmsh.csg import GmshCsgMesher

    shapes = {"tube": _tube(), "block": _box(-2, 1, 4, 4, 2, 2, mirror={"normal": [1, 0, 1]})}
    # The block goes to -6 <= x <= -4, 1 <= y <= 3, -2 <= z <= 2, clear of the tube.
    path = _write(tmp_path, "3d", shapes, {"a": "tube", "b": "block"}, {"end": "block.xmax"})
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    document["materials"] = {
        "steel": {"regions": ["a", "b"], "properties": {"thermal_conductivity": "16 W/(m*K)"}}
    }
    fixed = {"type": "temperature", "boundaries": ["end"], "temperature": "100 degC"}
    document["physics"] = {"heat": {"type": "heat_transfer", "boundary_conditions": [fixed]}}
    document["studies"] = {"main": {"steps": [{"type": "stationary"}]}}
    path.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")
    report = validate(path)
    assert report.model is not None, [str(p) for p in report.problems]
    source = document["geometry"]["source"]
    plan = GmshCsgMesher().plan(report.model, source, tmp_path)
    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        built = plan.build(gmsh, 3)
        assert built["regions"]["b"]["volume_m3"] == pytest.approx(16, rel=1e-12)
        assert built["boundaries"]["end"]["area_m2"] == pytest.approx(4, rel=1e-12)
        end = gmsh.model.getEntitiesForPhysicalGroup(2, 1)
        assert gmsh.model.occ.getCenterOfMass(2, end[0]) == pytest.approx((-5, 2, -2))
        box = gmsh.model.getBoundingBox(-1, -1)
        assert box[0] == pytest.approx(-6, abs=1e-6) and box[2] == pytest.approx(-2, abs=1e-6)
        kinds = {gmsh.model.getType(2, tag) for _, tag in gmsh.model.getEntities(2)}
        assert kinds == {"Plane", "Cylinder"}
        count = 0
        for kind in gmsh.model.mesh.getElementTypes(3):
            _, determinants, _ = gmsh.model.mesh.getJacobians(kind, [0.25, 0.25, 0.25])
            count += len(determinants)
            assert min(determinants) > 0
        assert count > 0
    finally:
        gmsh.finalize()
