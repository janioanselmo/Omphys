"""What the handles of a shape read and write, without Qt nor VTK (ADR 0066)."""

from __future__ import annotations

import math
from typing import Any

import pytest

from omphys_gui.model.builder import SHAPES
from omphys_gui.model.document import ModelDocument
from omphys_gui.model.placing import (
    TURN,
    Handle,
    Point,
    Pose,
    between,
    centre,
    changed,
    dragged,
    handles,
    rounded,
    step,
    typed,
    write,
)

BLOCK: dict[str, Any] = {"primitive": "box", "size": ["4 cm", "2 cm", "1 cm"]}
MIDDLE = (0.02, 0.01, 0.005)
POINTS: tuple[Point, ...] = ((0.0, 0.0, 0.0), (0.04, 0.0, 0.0), (0.01, 0.02, 0.01))


def _motion(shape: dict[str, Any], count: int) -> Any:
    """Return the motion that a run gives to the shape."""
    from omphys.infrastructure.gmsh import csg, transforms

    spec = csg.ShapeSource.model_validate(shape)
    motions, _ = transforms.read_motions(
        spec.rotate, spec.mirror, spec.move, spec.repeat, count, ()
    )
    return motions[0] if motions else transforms.Motion()


TURNED = {"rotate": {"angle": "30 deg", "center": ["1 cm", "0 cm", "0 cm"], "axis": [1, 1, 0]}}
MIRRORED = {"mirror": {"normal": [1, 0, 1], "point": ["0 cm", "0 cm", "5 mm"]}}
MOVED = {"move": ["1 cm", "0 cm", "-20 mm"]}


@pytest.mark.parametrize(
    "placed", [MOVED, TURNED, MIRRORED, TURNED | MIRRORED, TURNED | MIRRORED | MOVED]
)
def test_the_outline_goes_where_a_run_puts_the_shape(placed: dict[str, Any]) -> None:
    pose = between(BLOCK, BLOCK | placed, "3d")
    assert pose is not None
    motion = _motion(BLOCK | placed, 3)
    for point in POINTS:
        assert pose.of(point) == pytest.approx(motion.apply(point), abs=1e-12)
    back = between(BLOCK | placed, BLOCK, "3d")
    assert back is not None
    assert back.of(pose.of(MIDDLE)) == pytest.approx(MIDDLE, abs=1e-12)


@pytest.mark.parametrize("before", [{}, MOVED, MIRRORED, MIRRORED | MOVED, TURNED | MIRRORED])
def test_a_turn_by_the_arc_goes_the_way_it_is_dragged(before: dict[str, Any]) -> None:
    """In a mirror too, about the centre shown and by the right-hand rule of its axis."""
    shape = BLOCK | before
    placed = _motion(shape, 3)
    middle = placed.apply(MIDDLE)
    arc = handles(shape, "3d")[-1]
    about = centre(shape, "3d", middle)
    assert arc.name == TURN and arc.drags and about is not None
    number = dragged(arc, math.radians(41), 5)
    assert float(number) == arc.number + 40
    new = shape | changed(shape, "3d", TURN, f"{number} deg", middle)
    after = _motion(new, 3)
    assert after.apply(placed.inverse(about)) == pytest.approx(about, abs=1e-9)
    # A point off the axis turns by 40 degrees about it.
    side = next(v for v in ((1.0, 0, 0), (0, 1.0, 0)) if abs(math.sumprod(v, arc.axis)) < 0.9)
    along = math.sumprod(side, arc.axis)
    across = [s - along * a for s, a in zip(side, arc.axis, strict=True)]
    a, b, c = arc.axis
    x, y, z = across
    third = (b * z - c * y, c * x - a * z, a * y - b * x)
    cos, sin = math.cos(math.radians(40)), math.sin(math.radians(40))
    wanted = [o + cos * v + sin * w for o, v, w in zip(about, across, third, strict=True)]
    start = placed.inverse([o + v for o, v in zip(about, across, strict=True)])
    assert after.apply(start) == pytest.approx(wanted, abs=1e-6)


def test_a_new_turn_is_about_the_middle_and_a_move_in_the_unit_of_the_shape() -> None:
    disk = {"primitive": "rectangle", "size": ["40 mm", "20 mm"]}
    assert changed(disk, "2d", TURN, "30 deg", (0.02, 0.01, 0.0)) == {
        "rotate": {"angle": "30 deg", "center": ["20 mm", "10 mm"]}
    }
    assert changed(disk, "2d", "y", "5 mm") == {"move": ["0 mm", "5 mm"]}
    pin = {"primitive": "cylinder", "radius": "3 mm", "height": "1 cm"}
    new = changed(pin, "3d", TURN, "30 deg", (0.0, 0.0, 0.005))
    assert new["rotate"]["axis"] == "x"  # about its own axis nothing would be seen
    assert [handle.name for handle in handles(disk, "2d_axisymmetric")] == ["x", "y", TURN]
    assert [handle.name for handle in handles({"size": ["1 cm"]}, "1d")] == ["x"]


def test_a_parameter_is_never_written_over() -> None:
    shape = BLOCK | {"move": ["1 cm", "$d", "$(d / 2)"], "rotate": {"angle": "$a"}}
    x, y, z, turn = handles(shape, "3d")
    assert x.drags and not (y.drags or z.drags or turn.drags)
    assert "$d" in y.locked and "$a" in turn.locked
    new = shape | changed(shape, "3d", "x", "2 cm")
    assert new["move"] == ["2 cm", "$d", "$(d / 2)"]
    assert between(shape, new, "3d") == Pose(offset=(0.01, 0.0, 0.0))
    arc = handles(BLOCK | {"move": ["0 cm", "$d", "0 cm"]}, "3d")[-1]
    assert not arc.locked and "type the angle" in arc.hidden


def test_what_cannot_be_read_is_left_to_the_form() -> None:
    for wrong in ({"move": "1 cm"}, {"move": ["1 cm"]}, {"move": ["1 s", "2", "x"]}):
        assert not any(h.drags for h in handles(BLOCK | wrong, "3d") if h.name != TURN)
    assert not handles(BLOCK | {"rotate": 3}, "3d")[-1].drags
    round_one = {"primitive": "sphere", "radius": "1 cm"}
    assert "stays the same" in handles(round_one, "3d")[-1].hidden


def test_the_steps_are_round_numbers_of_the_unit() -> None:
    x = Handle("x", "1 cm", 1.0, "cm")
    steps = [step(x, size) for size in (1e-5, 2e-4, 4e-4, 1e-3)]
    assert steps == [0.005, 0.1, 0.2, 0.5]
    assert dragged(x, 0.00231, 0.1) == "1.2"
    assert dragged(x, -0.01, 0.1) == "0"
    assert step(Handle(TURN, "1 rad", 1.0, "rad"), 1.0) == 0.1
    assert rounded((0.0099971, 0.02, -1e-9), 0.006) == (0.01, 0.02, 0.0)


def test_only_what_changes_is_written() -> None:
    text = (
        "geometry:\n  space: 3d\n  source:\n    shapes:\n      block:\n"
        "        primitive: box\n        size: [4 cm, 2 cm, 1 cm]  # as bought\n"
        "        move: [1 cm, $d, 0 cm]  # to the hole\n"
        "        rotate: {angle: 10 deg, axis: y}  # tilted\n"
    )
    document = ModelDocument(text)
    path = (*SHAPES, "block")
    shape = document.value(path)
    write(document, path, changed(shape, "3d", "x", "2 cm"))
    write(document, path, changed(shape, "3d", TURN, "15 deg", MIDDLE))
    wanted = text.replace("[1 cm, $d", "[2 cm, $d").replace("10 deg", "15 deg")
    assert ModelDocument(document.text).data == ModelDocument(wanted).data
    assert all(comment in document.text for comment in ("# as bought", "# to", "# tilted"))


@pytest.mark.parametrize(
    ("text", "written"),
    [
        ("2,5", "2.5 cm"),
        ("2,5 mm", "2.5 mm"),
        ("-0,125", "-0.125 cm"),
        ("2,5e-3 m", "2.5e-3 m"),
        ("1,500", "1,500"),  # 1.5 or 1500: the check of the model asks
        ("1.000,5", "1.000,5"),
        ("1,2,3", "1,2,3"),
        ("$(max(a,2))", "$(max(a,2))"),
    ],
)
def test_a_decimal_comma_is_read(text: str, written: str) -> None:
    assert typed(Handle("x", "1 cm", 1.0, "cm"), text) == written
