"""The preview says which sides of the shapes hold each face, named or not (ADR 0066).

The sizes are compared with exact ones: the outer faces listed must add up to the outer
surface. Then each side listed is given to a boundary, which must take the same faces.
Only Gmsh is needed: no dolfinx.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import pytest
import yaml

from omphys.application.ports.preview import NO_TAG, FaceSides, GeometryPreview
from omphys.interfaces.api import preview

pytestmark = pytest.mark.integration

try:
    import gmsh  # noqa: F401
except (ImportError, OSError) as error:  # OSError: the wheel misses a system library
    pytest.skip(f"Gmsh does not load here: {error}", allow_module_level=True)


def _preview(
    folder: Path,
    space: str,
    shapes: dict[str, Any],
    regions: dict[str, Any],
    boundaries: dict[str, Any] | None = None,
) -> GeometryPreview:
    model = {
        "schema_version": 1,
        "name": "faces",
        "geometry": {
            "space": space,
            "regions": list(regions),
            "boundaries": list(boundaries or {}),
            "source": {"shapes": shapes, "regions": regions, "boundaries": boundaries or {}},
        },
    }
    path = folder / "model.yaml"
    path.write_text(yaml.safe_dump(model, sort_keys=False), encoding="utf-8")
    report = preview(path, geometry_only=True)
    assert report.ok and report.preview is not None, [str(p) for p in report.problems]
    return report.preview


def _outer(shown: GeometryPreview) -> list[FaceSides]:
    return [face for face in shown.faces if not face.interface]


def _sizes(shown: GeometryPreview) -> dict[str, float]:
    """Total size of the outer faces that each side holds whole."""
    total: dict[str, float] = {}
    for face in _outer(shown):
        for side in face.sides:
            total[side] = total.get(side, 0.0) + face.size
    return total


def _rectangle(x: float, y: float, dx: float, dy: float) -> dict[str, Any]:
    return {
        "primitive": "rectangle",
        "origin": [f"{x} m", f"{y} m"],
        "size": [f"{dx} m", f"{dy} m"],
    }


def _box(x: float, y: float, z: float, dx: float, dy: float, dz: float) -> dict[str, Any]:
    return {
        "primitive": "box",
        "origin": [f"{x} m", f"{y} m", f"{z} m"],
        "size": [f"{dx} m", f"{dy} m", f"{dz} m"],
    }


def _bar() -> tuple[dict[str, Any], dict[str, Any], float]:
    shapes = {
        "rod": {"primitive": "interval", "size": ["1 m"]},
        "wire": {"primitive": "interval", "size": ["2 m"], "origin": ["1 m"]},
    }
    return shapes, {"a": "rod", "b": "wire"}, 2.0


def _plate() -> tuple[dict[str, Any], dict[str, Any], float]:
    shapes = {
        "plate": _rectangle(0, 0, 4, 2),
        "hole": {"primitive": "disk", "radius": "0.5 m", "center": ["2 m", "1 m"]},
    }
    return shapes, {"body": {"difference": ["plate", "hole"]}}, 12 + math.pi


def _shell() -> tuple[dict[str, Any], dict[str, Any], float]:
    """A hollow sphere: two half circles and the two pieces of the axis, in the half plane."""
    shapes = {
        "ball": {"primitive": "sphere", "radius": "2 m"},
        "hole": {"primitive": "sphere", "radius": "1 m"},
    }
    flat = {name: {**shape, "primitive": "disk"} for name, shape in shapes.items()}
    return flat, {"shell": {"difference": ["ball", "hole"]}}, 3 * math.pi + 2


def _drilled() -> tuple[dict[str, Any], dict[str, Any], float]:
    shapes = {
        "block": _box(0, 0, 0, 4, 2, 1),
        "hole": {
            "primitive": "cylinder",
            "radius": "0.5 m",
            "height": "1 m",
            "origin": ["2 m", "1 m", "0 m"],
        },
    }
    return shapes, {"body": {"difference": ["block", "hole"]}}, 28 - math.pi / 2 + math.pi


CASES = {"1d": _bar, "2d": _plate, "2d_axisymmetric": _shell, "3d": _drilled}


@pytest.mark.parametrize("space", list(CASES))
def test_the_outer_faces_add_up_to_the_outer_surface(space: str, tmp_path: Path) -> None:
    shapes, regions, surface = CASES[space]()
    shown = _preview(tmp_path, space, shapes, regions)
    assert sum(face.size for face in _outer(shown)) == pytest.approx(surface, rel=1e-9)
    assert all(face.sides and not face.partial and not face.joint for face in _outer(shown))
    facets = {
        entity
        for entity, d in zip(shown.entity, shown.cell_dimension, strict=True)
        if d == shown.dimension - 1
    }
    assert {face.entity for face in shown.faces} == facets  # every one, though none is named
    assert set(shown.boundary) == {NO_TAG}


@pytest.mark.parametrize("space", list(CASES))
def test_a_boundary_with_the_side_listed_takes_the_face(space: str, tmp_path: Path) -> None:
    shapes, regions, _ = CASES[space]()
    listed = _outer(_preview(tmp_path, space, shapes, regions))
    sides = sorted({side for face in listed for side in face.sides})
    boundaries = {side.replace(".", "_"): side for side in sides}
    shown = _preview(tmp_path, space, shapes, regions, boundaries)
    for name, side in boundaries.items():
        tag = shown.boundary_tags[name]
        taken = {e for e, b in zip(shown.entity, shown.boundary, strict=True) if b == tag}
        assert taken == {face.entity for face in listed if side in face.sides}, side


def test_the_sides_of_a_drilled_block(tmp_path: Path) -> None:
    shapes, regions, _ = _drilled()
    hole = math.pi / 4
    assert _sizes(_preview(tmp_path, "3d", shapes, regions)) == pytest.approx(
        {
            "block.xmin": 2,
            "block.xmax": 2,
            "block.ymin": 4,
            "block.ymax": 4,
            "block.zmin": 8 - hole,
            "block.zmax": 8 - hole,
            "hole.outer": math.pi,
        }
    )


def test_the_axis_is_a_side_in_2d_axisymmetric(tmp_path: Path) -> None:
    """The axis of the ball, less the hole's, is a side; the hole's is not on the result."""
    shapes, regions, _ = _shell()
    sizes = _sizes(_preview(tmp_path, "2d_axisymmetric", shapes, regions))
    assert sizes == pytest.approx(
        {"ball.outer": 2 * math.pi, "hole.outer": math.pi, "ball.axis": 2}
    )


@pytest.mark.parametrize("space", ["2d", "3d"])
def test_the_aligned_sides_of_a_union_hold_the_merged_face_together(
    space: str, tmp_path: Path
) -> None:
    if space == "2d":
        shapes = {"left": _rectangle(0, 0, 1, 1), "right": _rectangle(1, 0, 2, 1)}
        surface = 8.0
    else:
        shapes = {"left": _box(0, 0, 0, 1, 1, 1), "right": _box(1, 0, 0, 2, 1, 1)}
        surface = 14.0
    regions = {"body": {"union": ["left", "right"]}}
    shown = _preview(tmp_path, space, shapes, regions)
    assert sum(face.size for face in _outer(shown)) == pytest.approx(surface)
    merged = next(face for face in shown.faces if "left.ymin" in face.partial)
    assert merged.sides == () and merged.joint and merged.size == pytest.approx(3)
    assert merged.partial == ("left.ymin", "right.ymin")
    # A boundary with both takes it whole.
    named = _preview(tmp_path, space, shapes, regions, {"base": list(merged.partial)})
    assert named.report["boundaries"]["base"]["edges" if space == "2d" else "faces"] == 1
    # With one of the two, the pieces are kept apart and each has its own side.
    apart = _preview(tmp_path, space, shapes, regions, {"base": "left.ymin"})
    assert sum(face.size for face in _outer(apart)) == pytest.approx(surface)
    assert not any(face.joint for face in apart.faces)
    assert _sizes(apart)["left.ymin"] == pytest.approx(1)
    assert _sizes(apart)["right.ymin"] == pytest.approx(2)


@pytest.mark.parametrize("space", ["1d", "2d", "3d"])
def test_a_face_between_two_regions_is_an_interface(space: str, tmp_path: Path) -> None:
    if space == "1d":
        shapes, regions, surface = _bar()
        between = 1.0
    elif space == "2d":
        shapes = {"rod": _rectangle(0, 0, 1, 1), "wire": _rectangle(1, 0, 2, 1)}
        regions, surface, between = {"a": "rod", "b": "wire"}, 8.0, 1.0
    else:
        shapes = {"rod": _box(0, 0, 0, 1, 1, 1), "wire": _box(1, 0, 0, 2, 1, 1)}
        regions, surface, between = {"a": "rod", "b": "wire"}, 14.0, 1.0
    shown = _preview(tmp_path, space, shapes, regions)
    [joint] = [face for face in shown.faces if face.interface]
    assert joint.regions == ("a", "b")
    assert joint.sides == ("rod.xmax", "wire.xmin")
    assert joint.size == pytest.approx(between)
    assert sum(face.size for face in _outer(shown)) == pytest.approx(surface)
    assert {face.regions for face in _outer(shown)} == {("a",), ("b",)}


def test_coplanar_shapes_that_share_a_face_both_name_it(tmp_path: Path) -> None:
    shapes = {"tall": _rectangle(0, 0, 1, 3), "wide": _rectangle(0, 0, 3, 1)}
    shown = _preview(tmp_path, "2d", shapes, {"body": {"intersection": ["tall", "wide"]}})
    held = {face.sides for face in shown.faces}
    assert held == {
        ("tall.xmin", "wide.xmin"),
        ("tall.ymin", "wide.ymin"),
        ("tall.xmax",),
        ("wide.ymax",),
    }


def test_a_primitive_alone_has_no_shape_to_name(tmp_path: Path) -> None:
    path = tmp_path / "model.yaml"
    path.write_text(
        "schema_version: 1\nname: disk\ngeometry:\n  space: 2d\n  regions: [body]\n"
        "  boundaries: [rim]\n"
        "  source: {primitive: disk, radius: 1 m, sides: {rim: outer}}\n",
        encoding="utf-8",
    )
    report = preview(path, geometry_only=True)
    assert report.preview is not None and report.preview.faces == ()


WAITING: dict[str, tuple[dict[str, Any], int]] = {
    # space: (a shape in no region, crossing the others; its entities)
    "1d": ({"primitive": "interval", "size": ["9 m"], "origin": ["0.5 m"]}, 1),
    "2d": (_rectangle(0.5, 0.5, 9, 9), 1),
    "2d_axisymmetric": ({"primitive": "disk", "radius": "9 m", "center": ["0 m", "1 m"]}, 1),
    "3d": (_box(0.5, 0.5, 0.5, 9, 9, 9), 6),
}


@pytest.mark.parametrize("space", list(WAITING))
def test_a_shape_in_no_region_is_shown_apart(tmp_path: Path, space: str) -> None:
    shapes, regions, _ = {
        "1d": _bar,
        "2d": _plate,
        "2d_axisymmetric": _shell,
        "3d": _drilled,
    }[space]()
    alone = _preview(tmp_path, space, shapes, regions)
    waiting, count = WAITING[space]
    shown = _preview(tmp_path, space, {"new": waiting, **shapes}, regions)

    # The regions, their mesh and their faces are the ones of the model without the shape.
    size = len(alone.cells)
    assert alone.unused == {}
    assert shown.cells[:size] == alone.cells
    assert shown.points[: len(alone.points)] == alone.points
    assert shown.entity[:size] == alone.entity
    assert shown.faces == alone.faces
    assert shown.names("region") == alone.names("region")

    # Its cells come after them, with entities of their own and no name.
    [(name, entities)] = shown.unused.items()
    assert name == "new" and len(entities) == count
    top = min(shown.dimension, 2)
    assert set(shown.cell_dimension[size:]) == {top}
    assert set(shown.entity[size:]) == set(entities)
    assert not {e for e, d in zip(alone.entity, alone.cell_dimension, strict=True) if d == top} & {
        *entities
    }
    assert {*shown.region[size:], *shown.boundary[size:], *shown.interface[size:]} == {NO_TAG}
    assert max(p[0] for p in shown.points) == pytest.approx(9.0 if "axi" in space else 9.5)
    assert shown.report["unused_shapes"] == ["new"]


def test_two_shapes_in_no_region_have_different_entities(tmp_path: Path) -> None:
    shapes, regions, _ = _plate()
    more = {"one": _rectangle(5, 0, 1, 1), "two": _rectangle(5, 0, 1, 1)}
    shown = _preview(tmp_path, "2d", {**shapes, **more}, regions)
    assert list(shown.unused) == ["one", "two"]
    assert len({entity for tags in shown.unused.values() for entity in tags}) == 2
