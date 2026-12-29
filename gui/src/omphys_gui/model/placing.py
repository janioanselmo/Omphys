"""Moving and turning a shape by handles of the view: what they read and write (ADR 0066).

A shape has an arrow for each axis of the model, for ``move``, and an arc, for ``rotate``. Here is
what each one is now, where the arc goes, and the values it writes: rounded, in the unit that the
file has, and never over a parameter (``$d``). The transformations keep their order, so an arrow
moves the shape along the axes of the model also when it is turned or mirrored, and the arc turns
it in place, before the mirror and the move. No Qt and no VTK.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from copy import deepcopy
from dataclasses import dataclass, replace
from typing import Any

from omphys_gui.model.document import KeyPath, ModelDocument
from omphys_gui.model.geometry import flow
from omphys_gui.model.language import tr
from omphys_gui.model.transforms import dimension, document_space, length_unit
from omphys_gui.model.units import convert, split_quantity

TURN = "turn"
"""The name of the arc; an arrow has that of its axis."""

AXES = ("x", "y", "z")
TURN_STEPS: Mapping[str, float] = {"deg": 5, "degree": 5, "degrees": 5, "rad": 0.1, "turn": 0.01}
"""The step of an angle, in each unit."""

STEP_PX = 4
"""A move goes in steps of about this many pixels, or more: 1, 2 or 5 of a power of ten."""

_DECIMAL_COMMA = re.compile(r"([+-]?\d+),(\d+)((?:[eE][+-]?\d+)?(?:\s*[^\d\s.,$][^,$]*)?)$")
"""A number with one comma and no point, its decimals, and an exponent or a unit after it."""

Point = tuple[float, float, float]
_ORIGIN: Point = (0.0, 0.0, 0.0)


@dataclass(frozen=True, slots=True)
class Handle:
    """A handle of a shape.

    Parameters
    ----------
    name : str
        ``x``, ``y``, ``z`` or :data:`TURN`.
    text : str
        The value as the file has it, or the one of a shape without it (``0 cm``).
    number : float
        The value, in its unit.
    unit : str
        The unit it is written in.
    axis : Point
        The way of an arrow; the axis of an arc, by the right-hand rule.
    locked : str
        Why the value is not to be changed here; empty when it is.
    hidden : str
        Why there is nothing to drag, though a value may be typed; empty when there is.
    """

    name: str
    text: str
    number: float = 0.0
    unit: str = ""
    axis: Point = _ORIGIN
    locked: str = ""
    hidden: str = ""

    @property
    def drags(self) -> bool:
        """Whether it can be dragged."""
        return not self.locked and not self.hidden

    def to_si(self, number: float) -> float:
        """Return a value in its unit in m, or in rad."""
        return number * _factor(self.unit, "rad" if self.name == TURN else "m")


@dataclass(frozen=True, slots=True)
class Pose:
    """A rigid motion, ``x -> matrix @ x + offset`` (m), the matrix row by row."""

    matrix: tuple[Point, Point, Point] = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
    offset: Point = _ORIGIN

    def __matmul__(self, first: Pose) -> Pose:
        """Return ``first`` followed by this motion."""
        a, b = self.matrix, first.matrix
        rows = [
            (
                sum(a[i][k] * b[k][0] for k in range(3)),
                sum(a[i][k] * b[k][1] for k in range(3)),
                sum(a[i][k] * b[k][2] for k in range(3)),
            )
            for i in range(3)
        ]
        return Pose((rows[0], rows[1], rows[2]), self.of(first.offset))

    def of(self, point: Point) -> Point:
        """Return the image of a point."""
        x, y, z = (
            sum(r * p for r, p in zip(row, point, strict=True)) + o
            for row, o in zip(self.matrix, self.offset, strict=True)
        )
        return x, y, z

    def inverse(self) -> Pose:
        """Return the motion that undoes this one."""
        a = self.matrix
        turned = Pose(
            (
                (a[0][0], a[1][0], a[2][0]),
                (a[0][1], a[1][1], a[2][1]),
                (a[0][2], a[1][2], a[2][2]),
            )
        )
        x, y, z = turned.of(self.offset)
        return Pose(turned.matrix, (-x, -y, -z))


# ---------------------------------------------------------------------- reading
def handles(shape: Mapping[str, Any], space: Any) -> tuple[Handle, ...]:
    """Return the handles of a shape: an arrow for each axis of the space, and the arc.

    Parameters
    ----------
    shape : Mapping
        The shape, as the model file has it.
    space : str
        The model's ``geometry.space``.
    """
    count = dimension(space)
    move = shape.get("move")
    unit = length_unit(shape)
    found = []
    for place in range(count):
        axis = _unit_vector(place)
        if move is None:
            found.append(Handle(AXES[place], f"0 {unit}", 0.0, unit, axis))
        elif isinstance(move, Sequence) and not isinstance(move, str) and len(move) == count:
            found.append(_read(AXES[place], move[place], unit, axis))
        else:
            reason = tr("Correct the move of this shape in the form first")
            found.append(Handle(AXES[place], "", locked=reason))
    if count > 1:
        found.append(_arc(shape, count))
    return tuple(found)


def _read(name: str, value: Any, unit: str, axis: Point) -> Handle:
    text = str(value)
    split = split_quantity(value)
    if split is None:
        what = tr("It is a parameter or an expression ({0}): change it in the form")
        return Handle(name, text, axis=axis, locked=what.format(text))
    number = float(split.number)
    if not split.unit and number == 0:
        return Handle(name, f"0 {unit}", 0.0, unit, axis)
    if not split.unit or not convert("1", split.unit, "rad" if name == TURN else "m"):
        return Handle(name, text, axis=axis, locked=tr("Correct its unit in the form first"))
    return Handle(name, text, number, split.unit, axis)


def _arc(shape: Mapping[str, Any], count: int) -> Handle:
    rotate = shape.get("rotate")
    if rotate is not None and not isinstance(rotate, Mapping):
        return Handle(TURN, "", locked=tr("Correct the rotation of this shape in the form first"))
    angle = (rotate or {}).get("angle", "0 deg")
    way = _arc_axis(shape, count)
    handle = _read(TURN, angle, "deg", way or _ORIGIN)
    if handle.locked:
        return handle
    hidden = ""
    if not handle.number and shape.get("primitive") in ("disk", "annulus", "sphere"):
        hidden = tr("Turned about its centre, this shape stays the same")
    elif way is None or _pose(shape, count) is None:
        hidden = tr("Its place depends on a parameter: type the angle instead")
    return replace(handle, hidden=hidden)


def _arc_axis(shape: Mapping[str, Any], count: int) -> Point | None:
    """Return the axis of the turn as the model shows it: in a mirror it goes the other way."""
    axis, mirror = _axis(shape, count), _mirror(shape, count)
    if axis is None or mirror is None:
        return None
    way = -1.0 if shape.get("mirror") is not None else 1.0
    x, y, z = Pose(mirror.matrix).of(axis)
    return way * x, way * y, way * z


def centre(shape: Mapping[str, Any], space: Any, middle: Point) -> Point | None:
    """Return the point that the arc turns the shape about, in the model (m).

    Parameters
    ----------
    shape : Mapping
        The shape.
    space : str
        The model's ``geometry.space``.
    middle : Point
        The middle of the shape in the model, which a shape that is not turned yet turns about.
    """
    count = dimension(space)
    if _free(shape):
        return middle
    after = _after(shape, count)
    own = _point((shape.get("rotate") or {}).get("center"), count)
    return after.of(own) if after is not None and own is not None else None


def between(old: Mapping[str, Any], new: Mapping[str, Any], space: Any) -> Pose | None:
    """Return the motion that takes a shape from one placing to another.

    ``None`` when it depends on a parameter. A coordinate of ``move`` that is the same in both
    does not matter while the shape is only moved.
    """
    count = dimension(space)
    if all(old.get(key) == new.get(key) for key in ("rotate", "mirror")):
        by = [0.0, 0.0, 0.0]
        none = [0] * count
        a, b = (_listed(shape.get("move", none), count) for shape in (old, new))
        if a is None or b is None:
            return Pose() if old.get("move") == new.get("move") else None
        for place, (first, last) in enumerate(zip(a, b, strict=True)):
            if first == last:
                continue
            start, end = _metres(first), _metres(last)
            if start is None or end is None:
                return None
            by[place] = end - start
        return Pose(offset=(by[0], by[1], by[2]))
    first_pose, last_pose = _pose(old, count), _pose(new, count)
    if first_pose is None or last_pose is None:
        return None
    return last_pose @ first_pose.inverse()


def _pose(shape: Mapping[str, Any], count: int) -> Pose | None:
    """Return the motion of ``rotate``, ``mirror`` and ``move``, in this order."""
    after = _after(shape, count)
    rotate = shape.get("rotate")
    if after is None or rotate is None:
        return after
    if not isinstance(rotate, Mapping):
        return None
    angle = _si(rotate.get("angle"), "rad")
    axis, point = _axis(shape, count), _point(rotate.get("center"), count)
    if angle is None or axis is None or point is None:
        return None
    return after @ _about(axis, angle, point)


def _after(shape: Mapping[str, Any], count: int) -> Pose | None:
    """Return the motion of what comes after ``rotate``."""
    mirror, move = _mirror(shape, count), _point(shape.get("move"), count)
    return Pose(offset=move) @ mirror if mirror is not None and move is not None else None


def _mirror(shape: Mapping[str, Any], count: int) -> Pose | None:
    mirror = shape.get("mirror")
    if mirror is None:
        return Pose()
    if not isinstance(mirror, Mapping):
        return None
    n, point = _direction(mirror.get("normal"), count), _point(mirror.get("point"), count)
    if n is None or point is None:
        return None
    rows = [tuple((i == j) - 2 * n[i] * n[j] for j in range(3)) for i in range(3)]
    along = 2 * sum(a * b for a, b in zip(n, point, strict=True))
    return Pose((rows[0], rows[1], rows[2]), (along * n[0], along * n[1], along * n[2]))  # type: ignore[arg-type]


def _about(axis: Point, angle: float, point: Point) -> Pose:
    x, y, z = axis
    c, s = math.cos(angle), math.sin(angle)
    t = 1 - c
    turned = Pose(
        (
            (c + t * x * x, t * x * y - s * z, t * x * z + s * y),
            (t * x * y + s * z, c + t * y * y, t * y * z - s * x),
            (t * x * z - s * y, t * y * z + s * x, c + t * z * z),
        )
    )
    image = turned.of(point)
    return Pose(turned.matrix, (point[0] - image[0], point[1] - image[1], point[2] - image[2]))


def _free(shape: Mapping[str, Any]) -> bool:
    """Whether the shape is not turned yet, and no centre was chosen for it."""
    rotate = shape.get("rotate")
    if rotate is None:
        return True
    return "center" not in rotate and _si(rotate.get("angle"), "rad") == 0


def _axis(shape: Mapping[str, Any], count: int) -> Point | None:
    if count < 3:
        return _unit_vector(2)
    return _direction((shape.get("rotate") or {}).get("axis", _own_axis(shape)), 3)


def _own_axis(shape: Mapping[str, Any]) -> str:
    """Return the axis of a new turn: z, or x for a round body that z would not change."""
    if not _free(shape):
        return "z"  # what the file means without the key
    kind, along = shape.get("primitive"), shape.get("axis", "z")
    return "x" if kind in ("cylinder", "revolve") and along == "z" else "z"


def _direction(value: Any, count: int) -> Point | None:
    if value in AXES[:count]:
        return _unit_vector(AXES.index(value))
    numbers = _listed(value, count)
    if numbers is None or not all(isinstance(n, int | float) for n in numbers):
        return None
    length = math.hypot(*numbers)
    if not length:
        return None
    x, y, z = [n / length for n in numbers] + [0.0] * (3 - count)
    return x, y, z


def _point(value: Any, count: int) -> Point | None:
    """Read a point or a displacement (m); the origin when it is not given."""
    if value is None:
        return _ORIGIN
    numbers = [_metres(item) for item in _listed(value, count) or (None,)]
    found = [n for n in numbers if n is not None]
    if len(found) != count:
        return None
    x, y, z = found + [0.0] * (3 - count)
    return x, y, z


def _listed(value: Any, count: int) -> list[Any] | None:
    is_list = isinstance(value, Sequence) and not isinstance(value, str)
    return list(value) if is_list and len(value) == count else None


def _metres(value: Any) -> float | None:
    return _si(value, "m")


def _si(value: Any, unit: str) -> float | None:
    split = split_quantity(value)
    if split is None:
        return None
    if not split.unit:
        return 0.0 if float(split.number) == 0 else None
    converted = convert(split.number, split.unit, unit)
    return float(converted) if converted is not None else None


def _factor(unit: str, to: str) -> float:
    return float(convert("1", unit, to) or 1)


def _unit_vector(place: int) -> Point:
    return (float(place == 0), float(place == 1), float(place == 2))


# ---------------------------------------------------------------------- writing
def step(handle: Handle, per_pixel: float) -> float:
    """Return the step of a handle, in its unit.

    Parameters
    ----------
    handle : Handle
        The handle.
    per_pixel : float
        How many metres a pixel of the view is, where the shape is.

    Examples
    --------
    >>> step(Handle("x", "1 cm", 1, "cm"), 0.0002), step(Handle("turn", "0 deg", 0, "deg"), 0.0002)
    (0.1, 5)
    """
    if handle.name == TURN:
        return TURN_STEPS.get(handle.unit, 5 * _factor("deg", handle.unit))
    return round_step(STEP_PX * per_pixel / _factor(handle.unit, "m"))


def round_step(least: float) -> float:
    """Return the first of 1, 2 or 5 times a power of ten that is not below ``least``.

    Examples
    --------
    >>> round_step(0.013), round_step(3), round_step(5)
    (0.02, 5.0, 5.0)
    """
    power = 10.0 ** math.floor(math.log10(least))
    size = next(n * power for n in (1, 2, 5, 10) if n * power >= least * (1 - 1e-9))
    return float(f"{size:.1g}")


def dragged(handle: Handle, by: float, step: float) -> str:
    """Return the number of a handle dragged by ``by`` (m, or rad): a multiple of its step.

    Examples
    --------
    >>> dragged(Handle("x", "1 cm", 1, "cm"), 0.00512, 0.1)
    '1.5'
    """
    end = handle.number + by / handle.to_si(1)
    return f"{round(end / step) * step:.10g}"


def typed(handle: Handle, text: str) -> str:
    """Return what to write for a text typed: a number takes the unit of the handle.

    A decimal comma becomes a point. ``1,500``, which may be 1.5 or 1500, stays as it is typed,
    and the check of the model asks for a number.

    Examples
    --------
    >>> typed(Handle("x", "1 cm", 1, "cm"), "2.5"), typed(Handle("x", "1 cm", 1, "cm"), "$d")
    ('2.5 cm', '$d')
    >>> typed(Handle("x", "1 cm", 1, "cm"), "2,5"), typed(Handle("x", "1 cm", 1, "cm"), "2,5 mm")
    ('2.5 cm', '2.5 mm')
    """
    text = text.strip()
    comma = _DECIMAL_COMMA.match(text)
    if comma is not None and (len(comma[2]) != 3 or not int(comma[1])):
        text = f"{comma[1]}.{comma[2]}{comma[3]}"
    split = split_quantity(text)
    return f"{split.number} {handle.unit}" if split is not None and not split.unit else text


def changed(
    shape: Mapping[str, Any], space: Any, name: str, value: str, middle: Point | None = None
) -> dict[str, Any]:
    """Return ``move`` or ``rotate`` of a shape with another value of a handle.

    Parameters
    ----------
    shape : Mapping
        The shape.
    space : str
        The model's ``geometry.space``.
    name : str
        The handle.
    value : str
        Its new value, with its unit.
    middle : Point, optional
        The middle of the shape in the model (m). A shape not turned yet turns about it; without
        it, about the origin.

    Returns
    -------
    dict
        The key, ``move`` or ``rotate``, and its new value.
    """
    count = dimension(space)
    if name != TURN:
        unit = length_unit(shape)
        move = _listed(shape.get("move"), count) or [f"0 {unit}"] * count
        move[AXES.index(name)] = value
        return {"move": move}
    rotate = {str(key): deepcopy(item) for key, item in (shape.get("rotate") or {}).items()}
    if count == 3 and "axis" not in rotate and (own := _own_axis(shape)) != "z":
        rotate["axis"] = own
    after = _after(shape, count)
    if _free(shape) and middle is not None and after is not None:
        point = after.inverse().of(middle)[:count]
        if any(abs(item) > 1e-9 for item in point):
            unit = length_unit(shape)
            rotate["center"] = [f"{item / _factor(unit, 'm'):.6g} {unit}" for item in point]
    return {"rotate": {"angle": value, **{k: v for k, v in rotate.items() if k != "angle"}}}


def write(document: ModelDocument, path: KeyPath, new: Mapping[str, Any]) -> None:
    """Write what :func:`changed` gave: only what is different, so the comments stay."""
    for key, value in new.items():
        old = document.value((*path, key))
        if old is None:
            document.set_value((*path, key), flow(value))
        elif isinstance(value, Mapping):
            for name, item in value.items():
                if old.get(name) != item:
                    is_list = isinstance(item, list)
                    document.set_value((*path, key, name), flow(item) if is_list else item)
        else:
            for place, item in enumerate(value):
                if old[place] != item:
                    document.set_value((*path, key, place), item)


def rounded(point: Point, size: float) -> Point:
    """Round a point read from the mesh to a hundredth of the size of the shape, or finer."""
    if size <= 0:
        return point
    digits = 2 - math.floor(math.log10(size))
    x, y, z = (round(item, digits) + 0.0 for item in point)
    return x, y, z


def of_document(document: ModelDocument, path: KeyPath) -> tuple[dict[str, Any], str]:
    """Return a copy of a shape of the model, and the model's space."""
    value = document.value(path)
    shape = deepcopy(dict(value)) if isinstance(value, Mapping) else {}
    return shape, str(document_space(document) or "3d")
