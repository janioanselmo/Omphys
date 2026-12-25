"""Transformations of a shape of ``geometry.source.shapes`` (ADR 0066, stage 2).

A shape is made where its own fields put it, then rotated, mirrored, moved and repeated, in
this order whatever the order of the keys::

    hole:
      primitive: cylinder
      radius: 3 mm
      height: 1 cm
      rotate: {angle: 90 deg, axis: x, center: [0 m, 0 m, 0 m]}
      mirror: {normal: z, point: [0 m, 0 m, 0 m]}
      move: [1 cm, 2.5 cm, 0 cm]
      repeat: {count: 4, step: [2 cm, 0 cm, 0 cm]}      # also {count, angle, axis, center}

Every one is a rigid motion, kept as a matrix and an offset, in metres, which map points both
ways: the sides of a shape are tested in its own axes (:mod:`.csg`).

No Gmsh here but in :meth:`Motion.place`, which takes the module.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from omphys.application.dto.convert import quantity
from omphys.application.ports.documents import Location, dotted
from omphys.application.ports.simulation import SimulationError
from omphys.domain.shared import DomainError
from omphys.infrastructure.gmsh.locations import meters

Length = str | float
"""A length with its unit, e.g. ``"2 cm"``."""

Angle = str
"""An angle with its unit, e.g. ``"30 deg"``."""

Direction = Literal["x", "y", "z"] | list[float]
"""An axis by name, or a vector with one number per axis of the space (any length but zero)."""

TRANSFORMS = ("rotate", "mirror", "move", "repeat")
"""The transformation keys of a shape, in the order they are applied."""

MAX_REPEATS = 3
"""A shape is repeated in up to this many directions (a line, a grid, a block)."""

Vector = tuple[float, float, float]
_IDENTITY = (1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0)
_FULL_TURN = 2 * math.pi
_ANGLE_TOLERANCE = 1e-9
_SMALL_SINE = 1e-8
"""Below this sine a turn is taken for none or for half a turn (an error below 1e-8 rad)."""


class RotateSource(BaseModel):
    """Turn a shape by ``angle`` about an axis through ``center``.

    In 2d and 2d_axisymmetric the axis is normal to the plane and is not given; a positive
    angle is counter-clockwise. In 3d, ``axis`` is ``x``, ``y``, ``z`` (the default) or a
    vector, and the turn follows the right-hand rule. ``center`` defaults to the origin.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    angle: Angle
    axis: Direction | None = None
    center: list[Length] | None = None


class MirrorSource(BaseModel):
    """Reflect a shape across the plane through ``point`` with the given ``normal``.

    In 2d the plane is a line and in 1d a point. The shape itself is replaced by its image.
    ``point`` defaults to the origin.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    normal: Direction
    point: list[Length] | None = None


class RepeatSource(BaseModel):
    """Make ``count`` copies of a shape, the shape itself being the first.

    Along a line, each copy is ``step`` after the one before. Around an axis, each is turned
    by ``angle`` from the one before, about ``axis`` through ``center`` (as in ``rotate``).
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    count: int = Field(ge=1)
    step: list[Length] | None = None
    angle: Angle | None = None
    axis: Direction | None = None
    center: list[Length] | None = None


@dataclass(frozen=True, slots=True)
class Motion:
    """A rigid motion of space, ``x -> matrix @ x + offset``.

    Parameters
    ----------
    matrix : tuple of float
        The nine entries of the orthogonal matrix, row by row.
    offset : tuple of float
        The translation, in m.
    """

    matrix: tuple[float, ...] = _IDENTITY
    offset: Vector = (0.0, 0.0, 0.0)

    def _then(self, m: Sequence[float], b: Vector) -> Motion:
        a = self.matrix
        matrix = tuple(
            sum(m[3 * i + k] * a[3 * k + j] for k in range(3)) for i in range(3) for j in range(3)
        )
        moved = _times(m, self.offset)
        return Motion(matrix, (moved[0] + b[0], moved[1] + b[1], moved[2] + b[2]))

    def moved(self, by: Vector) -> Motion:
        """Return this motion followed by a translation of ``by`` (m)."""
        return self._then(_IDENTITY, by)

    def rotated(self, angle: float, axis: Vector, center: Vector) -> Motion:
        """Return this motion followed by a turn of ``angle`` (rad) about a unit ``axis``."""
        x, y, z = axis
        c, s = math.cos(angle), math.sin(angle)
        t = 1 - c
        m = (
            c + t * x * x,
            t * x * y - s * z,
            t * x * z + s * y,
            t * x * y + s * z,
            c + t * y * y,
            t * y * z - s * x,
            t * x * z - s * y,
            t * y * z + s * x,
            c + t * z * z,
        )
        turned = _times(m, center)
        return self._then(m, (center[0] - turned[0], center[1] - turned[1], center[2] - turned[2]))

    def mirrored(self, normal: Vector, point: Vector) -> Motion:
        """Return this motion followed by a reflection across the plane through ``point``.

        ``normal`` is a unit vector.
        """
        n = normal
        m = tuple((i == j) - 2 * n[i] * n[j] for i in range(3) for j in range(3))
        along = sum(a * b for a, b in zip(n, point, strict=True))
        return self._then(m, (2 * along * n[0], 2 * along * n[1], 2 * along * n[2]))

    def followed_by(self, other: Motion) -> Motion:
        """Return this motion followed by ``other``."""
        return self._then(other.matrix, other.offset)

    @property
    def flips(self) -> bool:
        """Whether the motion reverses the orientation (an odd number of reflections)."""
        a = self.matrix
        return (
            a[0] * (a[4] * a[8] - a[5] * a[7])
            - a[1] * (a[3] * a[8] - a[5] * a[6])
            + a[2] * (a[3] * a[7] - a[4] * a[6])
        ) < 0

    def apply(self, point: Sequence[float]) -> Vector:
        """Return the image of a point (x, y, z in m)."""
        p = _times(self.matrix, _three(point))
        return (p[0] + self.offset[0], p[1] + self.offset[1], p[2] + self.offset[2])

    def inverse(self, point: Sequence[float]) -> Vector:
        """Return the point (m) whose image is ``point``."""
        p = _three(point)
        d = (p[0] - self.offset[0], p[1] - self.offset[1], p[2] - self.offset[2])
        a = self.matrix
        return (
            a[0] * d[0] + a[3] * d[1] + a[6] * d[2],
            a[1] * d[0] + a[4] * d[1] + a[7] * d[2],
            a[2] * d[0] + a[5] * d[1] + a[8] * d[2],
        )

    def turn(self) -> tuple[Vector, float]:
        """Return the unit axis and the angle (rad, 0 to pi) of the matrix of a motion.

        Only for one that keeps the orientation (:attr:`flips` false).
        """
        a = self.matrix
        v = (a[7] - a[5], a[2] - a[6], a[3] - a[1])
        sine = math.hypot(*v) / 2
        cosine = (a[0] + a[4] + a[8] - 1) / 2
        if sine > _SMALL_SINE:
            return (v[0] / (2 * sine), v[1] / (2 * sine), v[2] / (2 * sine)), math.atan2(
                sine, cosine
            )
        if cosine > 0:
            return (0.0, 0.0, 1.0), 0.0
        # Half a turn: matrix = 2 n n^T - 1, so a column of matrix + 1 is along the axis.
        columns = [(a[j] + (j == 0), a[3 + j] + (j == 1), a[6 + j] + (j == 2)) for j in range(3)]
        longest = max(columns, key=lambda column: math.hypot(*column))
        length = math.hypot(*longest)
        return (longest[0] / length, longest[1] / length, longest[2] / length), math.pi

    def place(self, gmsh: Any, entities: list[tuple[int, int]]) -> None:
        """Apply the motion to entities of the Gmsh model (OpenCASCADE), in place.

        Only a turn and a translation are used, which keep lines, planes, circles, cylinders
        and spheres exact; a reflection does not (measured, Gmsh 4.15: the faces come out as
        splines). So a motion that flips is not placed here: the caller first reflects the
        shape onto itself (:meth:`omphys.infrastructure.gmsh.csg.Shape.add`).
        """
        if self.flips:  # pragma: no cover - a caller's mistake
            msg = "a reflection cannot be placed; compose it with one of the shape first"
            raise ValueError(msg)
        occ = gmsh.model.occ
        axis, angle = self.turn()
        if angle:
            occ.rotate(entities, 0.0, 0.0, 0.0, *axis, angle)
        if any(self.offset):
            occ.translate(entities, *self.offset)


def _three(point: Sequence[float]) -> Vector:
    p = [float(v) for v in point[:3]] + [0.0] * (3 - len(point))
    return (p[0], p[1], p[2])


def _times(m: Sequence[float], v: Vector) -> Vector:
    return (
        m[0] * v[0] + m[1] * v[1] + m[2] * v[2],
        m[3] * v[0] + m[4] * v[1] + m[5] * v[2],
        m[6] * v[0] + m[7] * v[1] + m[8] * v[2],
    )


# --------------------------------------------------------------------------- reading


def _vector(values: list[Length] | None, dim: int, where: Location) -> Vector:
    """Read ``dim`` lengths (m) as a point or displacement of space; the origin when absent."""
    if values is None:
        return (0.0, 0.0, 0.0)
    if len(values) != dim:
        msg = f"{dotted(where)} needs {dim} value(s), got {len(values)}"
        raise SimulationError(msg, where)
    return _three([meters(v, (*where, i)) for i, v in enumerate(values)])


def radians(value: object, where: Location) -> float:
    """Read an angle, in rad.

    Raises
    ------
    SimulationError
        If it is not an angle with its unit (``30 deg``, ``0.5 rad``, ``0.25 turn``).
    """
    try:
        if not isinstance(value, str):
            msg = f"{dotted(where)} must be an angle with its unit, such as '30 deg', got {value}"
            raise SimulationError(msg, where)
        return quantity(value).require_dimension("rad", name=dotted(where)).si_value
    except DomainError as error:
        raise SimulationError(str(error), where) from error


def _direction(value: Direction, dim: int, where: Location) -> Vector:
    """Read an axis or a normal as a unit vector of a ``dim``-dimensional space."""
    if isinstance(value, str):
        index = "xyz".index(value)
        if index >= dim:
            axes = ", ".join("xyz"[:dim])
            msg = f"{dotted(where)}: there is no {value} axis in {dim}d (axes: {axes})"
            raise SimulationError(msg, where)
        return _three([float(i == index) for i in range(3)])
    if len(value) != dim:
        msg = f"{dotted(where)} needs {dim} number(s), one per axis, got {len(value)}"
        raise SimulationError(msg, where)
    length = math.hypot(*value)
    if not math.isfinite(length) or length <= 0:
        msg = f"{dotted(where)} must not be the zero vector, got {value}"
        raise SimulationError(msg, where)
    return _three([v / length for v in value])


def _turn(
    spec: RotateSource | RepeatSource, dim: int, what: str, where: Location
) -> tuple[float, Vector, Vector]:
    """Read the angle (rad), the unit axis and the centre (m) of a rotation."""
    if dim == 1:
        msg = f"{dotted(where)}: a shape cannot be turned in 1d; {what}"
        raise SimulationError(msg, where)
    angle = radians(spec.angle, (*where, "angle"))
    if dim == 2:
        if spec.axis is not None:
            msg = (
                f"{dotted(where)}.axis does not apply in 2d: the shape turns in its plane, "
                "about center"
            )
            raise SimulationError(msg, (*where, "axis"))
        axis = (0.0, 0.0, 1.0)
    else:
        axis = _direction(spec.axis or "z", 3, (*where, "axis"))
    return angle, axis, _vector(spec.center, dim, (*where, "center"))


def _repeat(spec: RepeatSource, dim: int, where: Location) -> list[Motion]:
    """Return the motion of each copy of one ``repeat``, the first being the identity."""
    line, around = spec.step is not None, spec.angle is not None
    if line == around:
        msg = (
            f"{dotted(where)} takes count and either step (copies along a line) or angle "
            "(copies around an axis, with axis and center)"
        )
        raise SimulationError(msg, where)
    copies = [Motion()]
    if line:
        for extra in ("axis", "center"):
            if getattr(spec, extra) is not None:
                msg = f"{dotted(where)}.{extra} does not apply to copies along a line (step)"
                raise SimulationError(msg, (*where, extra))
        step = _vector(spec.step, dim, (*where, "step"))
        if spec.count > 1 and not any(step):
            msg = f"{dotted(where)}.step must not be zero: the copies would coincide"
            raise SimulationError(msg, (*where, "step"))
        for _ in range(spec.count - 1):
            copies.append(copies[-1].moved(step))
        return copies
    angle, axis, center = _turn(spec, dim, "repeat it along a line, with step", where)
    if spec.count > 1 and abs(angle) <= _ANGLE_TOLERANCE:
        msg = f"{dotted(where)}.angle must not be zero: the copies would coincide"
        raise SimulationError(msg, (*where, "angle"))
    if (spec.count - 1) * abs(angle) >= _FULL_TURN - _ANGLE_TOLERANCE:
        msg = (
            f"{dotted(where)}: {spec.count} copies {spec.angle} apart go round a full turn, "
            "back onto the first ones; lower count or angle"
        )
        raise SimulationError(msg, where)
    for _ in range(spec.count - 1):
        copies.append(copies[-1].rotated(angle, axis, center))
    return copies


def read_motions(
    rotate: RotateSource | None,
    mirror: MirrorSource | None,
    move: list[Length] | None,
    repeat: RepeatSource | list[RepeatSource] | None,
    dim: int,
    where: Location,
) -> tuple[tuple[Motion, ...], tuple[int, ...]]:
    """Read the transformations of a shape.

    Parameters
    ----------
    rotate, mirror, move, repeat
        The keys of the shape, as checked by the schema; ``None`` when absent.
    dim : int
        Dimension of the space: points and vectors have this many values.
    where : Location
        Location of the shape in the model file.

    Returns
    -------
    tuple
        The motion of each copy, and the count of each ``repeat`` (empty when the shape is
        not repeated). With two repeats the copies come as ``[1,1]``, ``[1,2]``... The motions
        are empty when no key is given.

    Raises
    ------
    SimulationError
        If a value has no unit of length or angle, a point or vector has the wrong number of
        values, an axis or a step is zero, a key does not apply in this space, or the copies
        of a repeat would coincide.
    """
    if rotate is None and mirror is None and move is None and repeat is None:
        return (), ()
    base = Motion()
    if rotate is not None:
        place = (*where, "rotate")
        angle, axis, center = _turn(rotate, dim, "mirror or move it", place)
        base = base.rotated(angle, axis, center)
    if mirror is not None:
        place = (*where, "mirror")
        normal = _direction(mirror.normal, dim, (*place, "normal"))
        base = base.mirrored(normal, _vector(mirror.point, dim, (*place, "point")))
    if move is not None:
        base = base.moved(_vector(move, dim, (*where, "move")))
    if repeat is None:
        return (base,), ()
    several = isinstance(repeat, list)
    specs = repeat if isinstance(repeat, list) else [repeat]
    each = [
        _repeat(spec, dim, (*where, "repeat", i) if several else (*where, "repeat"))
        for i, spec in enumerate(specs)
    ]
    motions = []
    for combination in itertools.product(*each):
        motion = base
        for copy in combination:
            motion = motion.followed_by(copy)
        motions.append(motion)
    return tuple(motions), tuple(spec.count for spec in specs)


def copy_suffixes(repeats: Sequence[int]) -> list[str]:
    """Return what follows a shape's name for each copy: ``[1]``, ``[2]``... or ``[1,1]``..."""
    if not repeats:
        return [""]
    ranges = [range(1, count + 1) for count in repeats]
    return [f"[{','.join(map(str, index))}]" for index in itertools.product(*ranges)]
