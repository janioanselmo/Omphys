"""Model-level constraints between boundaries: periodic and antiperiodic conditions (ADR 0052).

A periodic condition ties the field on the *target* boundaries to the field on
the *source* boundaries through a geometric map ``x_t = g(x_s)``:
``u(x_t) = s * u(x_s)``, with ``s = 1`` (periodic) or ``s = -1``
(antiperiodic); a rotation also turns a vector field, ``u(x_t) = s R u(x_s)``.
It changes the space a field lives in rather than adding a boundary term, and it
is shared by every physics on the two sides, so it is declared once in the model
(``constraints:``), not per physics. The map is a :class:`Translation`
(``x_t = x_s + t``) or a :class:`Rotation` about a centre
(``x_t = R (x_s - c) + c``).

Lengths are stored in m and angles in rad. How the constraint is imposed
(``dolfinx_mpc``) is the solver backend's business.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from omphys.domain.shared import Identifier, InvariantViolationError, Quantity

Affine = tuple[float, ...]
"""A 4x4 affine map of 3D points, 16 numbers row by row (the last row ``0 0 0 1``)."""


def _lengths(owner: str, what: str, values: tuple[Quantity, ...]) -> tuple[float, ...]:
    if not 1 <= len(values) <= 3:
        msg = f"{owner}: {what} needs 1 to 3 components, got {len(values)}"
        raise InvariantViolationError(msg)
    for value in values:
        value.require_dimension("m", name=f"{owner} {what} component")
    return tuple(value.si_value for value in values)


def _padded(values: tuple[float, ...]) -> tuple[float, float, float]:
    x, y, z = (*values, 0.0, 0.0, 0.0)[:3]
    return (x, y, z)


@dataclass(frozen=True, slots=True)
class Translation:
    """A translation from the source to the target: ``x_target = x_source + vector``.

    Parameters
    ----------
    vector : tuple of Quantity
        Lengths, one per coordinate of the model's space; not all zero.

    Raises
    ------
    UnitError
        If a component is not a length.
    InvariantViolationError
        If there are not 1 to 3 components, or every one is zero.
    """

    vector: tuple[Quantity, ...]

    def __post_init__(self) -> None:
        """Validate the invariants."""
        object.__setattr__(self, "vector", tuple(self.vector))
        values = _lengths("translation", "vector", self.vector)
        if not any(values):
            msg = "translation: the vector is zero; the source and the target would coincide"
            raise InvariantViolationError(msg)

    @property
    def dimension(self) -> int:
        """Number of components."""
        return len(self.vector)

    @property
    def si_vector(self) -> tuple[float, ...]:
        """The vector, in m."""
        return tuple(value.si_value for value in self.vector)

    def affine(self) -> Affine:
        """Return the map as a 4x4 affine matrix of 3D points (missing components zero)."""
        tx, ty, tz = _padded(self.si_vector)
        return (1.0, 0.0, 0.0, tx, 0.0, 1.0, 0.0, ty, 0.0, 0.0, 1.0, tz, 0.0, 0.0, 0.0, 1.0)

    def apply(self, point: tuple[float, ...]) -> tuple[float, ...]:
        """Map a source point (m) to the target; the point has the vector's dimension."""
        return tuple(p + t for p, t in zip(point, self.si_vector, strict=True))


@dataclass(frozen=True, slots=True)
class Rotation:
    """A rotation from the source to the target: ``x_target = R (x_source - center) + center``.

    Parameters
    ----------
    angle : Quantity
        Rotation angle (dimensionless, in rad; ``"30 deg"`` is converted);
        not zero. Counter-clockwise about ``axis`` (right-hand rule).
    center : tuple of Quantity
        A point of the axis, lengths, one per coordinate of the model's space.
    axis : tuple of float, optional
        Direction of the axis, three components; only in 3D. ``None`` in 2D,
        where the rotation is about the out-of-plane axis.

    Raises
    ------
    UnitError
        If a centre component is not a length.
    InvariantViolationError
        If the angle has a unit other than an angle or is zero, the centre has
        not 2 or 3 components, the axis has not 3 components or is zero, or
        the axis is given with a 2D centre (or missing with a 3D one).
    """

    angle: Quantity
    center: tuple[Quantity, ...]
    axis: tuple[float, ...] | None = None

    def __post_init__(self) -> None:
        """Validate the invariants."""
        object.__setattr__(self, "center", tuple(self.center))
        if self.axis is not None:
            object.__setattr__(self, "axis", tuple(float(a) for a in self.axis))
        if not (self.angle.is_dimensionless or self.angle.has_dimension_of("rad")):
            msg = f"rotation: the angle must be an angle (e.g. '30 deg'), got {self.angle}"
            raise InvariantViolationError(msg)
        if self.angle.si_value == 0.0:
            msg = "rotation: the angle is zero; the source and the target would coincide"
            raise InvariantViolationError(msg)
        center = _lengths("rotation", "center", self.center)
        if len(center) not in (2, 3):
            msg = f"rotation: the center needs 2 (2d) or 3 (3d) coordinates, got {len(center)}"
            raise InvariantViolationError(msg)
        if len(center) == 2 and self.axis is not None:
            msg = "rotation: a 2d rotation is about the out-of-plane axis; leave out axis"
            raise InvariantViolationError(msg)
        if len(center) == 3:
            if self.axis is None or len(self.axis) != 3:
                msg = "rotation: a 3d rotation needs an axis of three components"
                raise InvariantViolationError(msg)
            if not all(math.isfinite(a) for a in self.axis) or not any(self.axis):
                msg = f"rotation: the axis must be a nonzero direction, got {list(self.axis)}"
                raise InvariantViolationError(msg)

    @property
    def dimension(self) -> int:
        """Number of coordinates of the centre (2 or 3)."""
        return len(self.center)

    @property
    def si_center(self) -> tuple[float, ...]:
        """The centre, in m."""
        return tuple(value.si_value for value in self.center)

    def _matrix(self) -> tuple[tuple[float, float, float], ...]:
        ux, uy, uz = self.axis if self.axis is not None else (0.0, 0.0, 1.0)
        norm = math.sqrt(ux * ux + uy * uy + uz * uz)
        ux, uy, uz = ux / norm, uy / norm, uz / norm
        c, s = math.cos(self.angle.si_value), math.sin(self.angle.si_value)
        k = 1.0 - c
        return (
            (c + ux * ux * k, ux * uy * k - uz * s, ux * uz * k + uy * s),
            (uy * ux * k + uz * s, c + uy * uy * k, uy * uz * k - ux * s),
            (uz * ux * k - uy * s, uz * uy * k + ux * s, c + uz * uz * k),
        )

    def affine(self) -> Affine:
        """Return the map as a 4x4 affine matrix of 3D points (a 2D centre at ``z = 0``)."""
        rows = self._matrix()
        center = _padded(self.si_center)
        out: list[float] = []
        for row, c in zip(rows, center, strict=True):
            shift = c - sum(r * x for r, x in zip(row, center, strict=True))
            out.extend((*row, shift))
        out.extend((0.0, 0.0, 0.0, 1.0))
        return tuple(out)

    def apply(self, point: tuple[float, ...]) -> tuple[float, ...]:
        """Map a source point (m) to the target; the point has the centre's dimension."""
        matrix = self.affine()
        x = _padded(point)
        mapped = tuple(
            sum(matrix[4 * i + j] * x[j] for j in range(3)) + matrix[4 * i + 3] for i in range(3)
        )
        return mapped[: len(point)]


Transform = Translation | Rotation
"""The geometric map of a periodic constraint, from the source to the target."""


@dataclass(frozen=True, slots=True)
class PeriodicConstraint:
    """A periodic (or antiperiodic) condition between two sets of outer boundaries.

    Parameters
    ----------
    name : Identifier
        Name of the constraint in the model.
    source : tuple of Identifier
        Independent side: outer boundaries whose values are kept.
    target : tuple of Identifier
        Dependent side: outer boundaries whose values follow the source.
    transform : Translation or Rotation
        Maps the source onto the target.
    physics : tuple of Identifier, optional
        Physics the constraint applies to; empty means every physics on both sides.
    antiperiodic : bool, optional
        ``u(target) = -u(source)`` instead of ``u(target) = u(source)`` (with the
        rotated ``R u(source)`` for a vector field and a rotation).

    Raises
    ------
    InvariantViolationError
        If a side is empty or lists a boundary twice, the two sides share a
        boundary, or a physics is listed twice.

    Notes
    -----
    Whether the boundaries and physics exist, the dimensions match the
    model's space and the conditions of each physics leave the two sides free
    is checked by :class:`~omphys.domain.model.SimulationModel`.
    """

    name: Identifier
    source: tuple[Identifier, ...]
    target: tuple[Identifier, ...]
    transform: Transform
    physics: tuple[Identifier, ...] = ()
    antiperiodic: bool = False

    def __post_init__(self) -> None:
        """Validate the invariants."""
        for attr in ("source", "target", "physics"):
            object.__setattr__(self, attr, tuple(getattr(self, attr)))
        where = f"constraint {self.name}"
        for what in ("source", "target", "physics"):
            names = getattr(self, what)
            if len(set(names)) != len(names):
                msg = f"{where}: {what} lists a name more than once"
                raise InvariantViolationError(msg)
        for what in ("source", "target"):
            if not getattr(self, what):
                msg = f"{where}: {what} names no boundary"
                raise InvariantViolationError(msg)
        shared = sorted(str(name) for name in set(self.source) & set(self.target))
        if shared:
            msg = f"{where}: {', '.join(shared)} is both a source and a target"
            raise InvariantViolationError(msg)

    @property
    def scale(self) -> float:
        """``1`` for a periodic constraint, ``-1`` for an antiperiodic one."""
        return -1.0 if self.antiperiodic else 1.0

    def fixes_constants(self, *, vector: bool) -> bool:
        """Whether the constraint alone leaves no constant (or rigid) field free.

        An antiperiodic constant is zero, and so is an antiperiodic rigid
        displacement, except about a half-turn, which reverses the vectors
        itself: the translations across its axis then remain.
        """
        if not self.antiperiodic:
            return False
        if not vector or isinstance(self.transform, Translation):
            return True
        return math.cos(self.transform.angle.si_value) > -1.0 + 1e-12

    @property
    def boundaries(self) -> tuple[Identifier, ...]:
        """Every boundary of both sides, source first."""
        return (*self.source, *self.target)

    def applies_to(self, label: Identifier | str) -> bool:
        """Whether the constraint is listed for a physics (every physics if none is listed)."""
        return not self.physics or Identifier(str(label)) in self.physics
