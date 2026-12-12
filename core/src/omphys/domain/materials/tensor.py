"""Anisotropic material properties: symmetric second-order tensors (RF-08, ADR 0048).

A property that conducts differently along different directions (a fibre
composite, muscle, a crystal) is a symmetric matrix ``K``; the flux law keeps the
shape ``q = -K grad(u)``. It is given in one of two forms:

- :class:`TensorModel`: the full matrix, in the model's coordinates, constants;
- :class:`PrincipalModel`: the principal values (each a scalar property model:
  constant, table or expression) along local axes, and an :class:`Orientation`
  that places those axes in the model, ``K = R diag(k_1, ..., k_d) R^T`` with the
  local axes as the columns of ``R``.

Which properties may be tensors is declared by the physics
(``ParameterSpec.tensor``); the checks that depend on the model's space (shape,
1D, axisymmetric) are made by the model (ADR 0048, section 4). Everything here
is pure Python: no numpy.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from omphys.domain.materials.property import (
    ConstantModel,
    ExpressionModel,
    TabulatedModel,
)
from omphys.domain.shared import Identifier, InvariantViolationError, Quantity, UnitError

if TYPE_CHECKING:  # the expressions package imports the materials one (Extrapolation)
    from omphys.domain.expressions import Expression

ScalarModel = ConstantModel | TabulatedModel | ExpressionModel
"""A scalar property model: a constant, a table or an expression (ADR 0045)."""

Matrix = tuple[tuple[float, ...], ...]
"""A small dense matrix, by rows."""

SYMMETRY_TOLERANCE = 1e-12
"""Relative tolerance of the symmetry check: ``|K_ij - K_ji| <= tol * max|K|``."""

ORTHOGONALITY_TOLERANCE = 1e-8
"""Largest departure from a right angle between constant local axes, in rad."""


def _is_expression(value: object) -> bool:
    from omphys.domain.expressions import Expression

    return isinstance(value, Expression)


def _angle_value(value: Quantity | Expression, what: str) -> Quantity | Expression:
    """Check an angle: a dimensionless (rad) quantity, or an expression (checked by the model)."""
    if isinstance(value, Quantity) and value.si_unit not in ("", "rad"):
        msg = f"{what} must be an angle (e.g. '30 deg' or '0.5 rad'), got {value}"
        raise UnitError(msg)
    return value


def _vector(values: Iterable[float | Expression], what: str) -> tuple[float | Expression, ...]:
    vector = tuple(
        value if _is_expression(value) else float(value)  # type: ignore[arg-type]
        for value in values
    )
    if len(vector) != 3:
        msg = f"{what} needs three components (x, y, z), got {len(vector)}"
        raise InvariantViolationError(msg)
    return vector


def _norm(vector: tuple[float, ...]) -> float:
    return math.sqrt(sum(c * c for c in vector))


def _cross(a: tuple[float, ...], b: tuple[float, ...]) -> tuple[float, float, float]:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _columns(*columns: tuple[float, ...]) -> Matrix:
    """Matrix whose columns are the given vectors."""
    return tuple(tuple(c[i] for c in columns) for i in range(len(columns[0])))


def _product(a: Matrix, b: Matrix) -> Matrix:
    return tuple(
        tuple(sum(a[i][k] * b[k][j] for k in range(len(b))) for j in range(len(b[0])))
        for i in range(len(a))
    )


def rotated(rotation: Matrix, values: tuple[float, ...]) -> Matrix:
    """Return ``R diag(values) R^T``: principal values along the columns of ``R``.

    Parameters
    ----------
    rotation : Matrix
        ``d x d`` matrix whose columns are the (unit) local axes.
    values : tuple of float
        The ``d`` principal values.
    """
    n = len(values)
    return tuple(
        tuple(sum(rotation[i][k] * values[k] * rotation[j][k] for k in range(n)) for j in range(n))
        for i in range(n)
    )


@dataclass(frozen=True, slots=True)
class Identity:
    """No rotation: the local axes are the model's axes (orthotropic, aligned with them)."""

    @property
    def expressions(self) -> tuple[Expression, ...]:
        """Expressions among the components: none."""
        return ()

    def rotation(self, dimension: int) -> Matrix:
        """Return the ``dimension x dimension`` identity."""
        return tuple(
            tuple(1.0 if i == j else 0.0 for j in range(dimension)) for i in range(dimension)
        )

    def describe(self) -> dict[str, object]:
        """Entry for the run manifest."""
        return {"identity": True}


@dataclass(frozen=True, slots=True)
class Angle2D:
    """In-plane orientation (2D and axisymmetric): axis 1 rotated from x (or r) towards y (or z).

    Parameters
    ----------
    angle : Quantity or Expression
        Counter-clockwise angle from the first coordinate axis to the local axis 1;
        a dimensionless quantity (any pint angle unit, stored in rad) or an
        expression of the coordinates (in rad).

    Raises
    ------
    UnitError
        If the angle is a quantity that is not an angle.
    """

    angle: Quantity | Expression

    def __post_init__(self) -> None:
        """Validate the invariants."""
        _angle_value(self.angle, "orientation angle")

    @property
    def expressions(self) -> tuple[Expression, ...]:
        """The angle, if it is an expression."""
        return () if isinstance(self.angle, Quantity) else (self.angle,)

    def rotation(self, dimension: int = 2) -> Matrix:
        """Return the 2 x 2 rotation (columns: local axes 1 and 2); the angle must be constant."""
        if not isinstance(self.angle, Quantity):
            msg = "the rotation of an orientation that varies in space is built by the solver"
            raise InvariantViolationError(msg)
        c, s = math.cos(self.angle.si_value), math.sin(self.angle.si_value)
        return ((c, -s), (s, c))

    def describe(self) -> dict[str, object]:
        """Entry for the run manifest (the angle in rad, or the expression)."""
        if isinstance(self.angle, Quantity):
            return {"angle_rad": self.angle.si_value}
        return {"angle": str(self.angle)}


@dataclass(frozen=True, slots=True)
class Axes3D:
    """3D orientation by two local axes in the model's coordinates; ``e3 = e1 x e2``.

    Parameters
    ----------
    e1, e2 : tuple of (float or Expression)
        Direction of the local axes 1 and 2 (dimensionless, three components;
        normalised by the code). Components may be expressions of the
        coordinates (a fibre field); then their orthogonality is the user's
        responsibility.

    Raises
    ------
    InvariantViolationError
        If a vector does not have three components, or constant vectors are
        zero or not orthogonal within :data:`ORTHOGONALITY_TOLERANCE`.
    """

    e1: tuple[float | Expression, ...]
    e2: tuple[float | Expression, ...]

    def __post_init__(self) -> None:
        """Validate the invariants."""
        object.__setattr__(self, "e1", _vector(self.e1, "orientation axis e1"))
        object.__setattr__(self, "e2", _vector(self.e2, "orientation axis e2"))
        for name, vector in (("e1", self.e1), ("e2", self.e2)):
            if not any(_is_expression(c) for c in vector) and _norm(vector) == 0:  # type: ignore[arg-type]
                msg = f"orientation axis {name} is the zero vector"
                raise InvariantViolationError(msg)
        if self.is_constant:
            a, b = self._unit("e1"), self._unit("e2")
            cosine = sum(x * y for x, y in zip(a, b, strict=True))
            if abs(cosine) > math.sin(ORTHOGONALITY_TOLERANCE):
                degrees = math.degrees(math.acos(max(-1.0, min(1.0, cosine))))
                msg = (
                    f"orientation axes e1 and e2 must be orthogonal; they make "
                    f"{degrees:.6g} deg (they are not corrected silently)"
                )
                raise InvariantViolationError(msg)

    @property
    def is_constant(self) -> bool:
        """Whether every component is a number."""
        return not self.expressions

    @property
    def expressions(self) -> tuple[Expression, ...]:
        """Components given as expressions."""
        return tuple(c for c in (*self.e1, *self.e2) if _is_expression(c))  # type: ignore[misc]

    def _unit(self, name: str) -> tuple[float, ...]:
        vector: tuple[float, ...] = getattr(self, name)
        length = _norm(vector)
        return tuple(c / length for c in vector)

    def rotation(self, dimension: int = 3) -> Matrix:
        """Return the 3 x 3 rotation (columns: e1, e2, e3, normalised); constant axes only."""
        if not self.is_constant:
            msg = "the rotation of an orientation that varies in space is built by the solver"
            raise InvariantViolationError(msg)
        a, b = self._unit("e1"), self._unit("e2")
        return _columns(a, b, _cross(a, b))

    def describe(self) -> dict[str, object]:
        """Entry for the run manifest."""
        return {
            "axes": {
                name: [c if isinstance(c, float) else str(c) for c in vector]
                for name, vector in (("e1", self.e1), ("e2", self.e2))
            }
        }


@dataclass(frozen=True, slots=True)
class EulerZYX:
    """3D orientation by intrinsic rotations about z, then the new y, then the new x (Z-Y'-X'').

    ``R = R_z(alpha) R_y(beta) R_x(gamma)`` ("yaw, pitch, roll"); the columns of ``R``
    are the local axes in the model's coordinates.

    Parameters
    ----------
    alpha, beta, gamma : Quantity or Expression
        The angles (dimensionless quantities, in rad once stored), or
        expressions of the coordinates.

    Raises
    ------
    UnitError
        If an angle is a quantity that is not an angle.
    """

    alpha: Quantity | Expression
    beta: Quantity | Expression
    gamma: Quantity | Expression

    def __post_init__(self) -> None:
        """Validate the invariants."""
        for name in ("alpha", "beta", "gamma"):
            _angle_value(getattr(self, name), f"orientation angle {name}")

    @property
    def angles(self) -> tuple[Quantity | Expression, ...]:
        """``(alpha, beta, gamma)``."""
        return (self.alpha, self.beta, self.gamma)

    @property
    def expressions(self) -> tuple[Expression, ...]:
        """Angles given as expressions."""
        return tuple(a for a in self.angles if not isinstance(a, Quantity))

    def rotation(self, dimension: int = 3) -> Matrix:
        """Return ``R_z(alpha) R_y(beta) R_x(gamma)``; constant angles only."""
        if self.expressions:
            msg = "the rotation of an orientation that varies in space is built by the solver"
            raise InvariantViolationError(msg)
        a, b, g = (angle.si_value for angle in self.angles)  # type: ignore[union-attr]
        rz = ((math.cos(a), -math.sin(a), 0.0), (math.sin(a), math.cos(a), 0.0), (0.0, 0.0, 1.0))
        ry = ((math.cos(b), 0.0, math.sin(b)), (0.0, 1.0, 0.0), (-math.sin(b), 0.0, math.cos(b)))
        rx = ((1.0, 0.0, 0.0), (0.0, math.cos(g), -math.sin(g)), (0.0, math.sin(g), math.cos(g)))
        return _product(_product(rz, ry), rx)

    def describe(self) -> dict[str, object]:
        """Entry for the run manifest."""
        return {
            "angles_zyx": [a.si_value if isinstance(a, Quantity) else str(a) for a in self.angles]
        }


Orientation = Identity | Angle2D | Axes3D | EulerZYX
"""Where the local axes of a material point in the model (ADR 0048, section 2)."""

PLANE_ORIENTATIONS = (Identity, Angle2D)
"""Orientations of a 2D or axisymmetric model."""

SPACE_ORIENTATIONS = (Identity, Axes3D, EulerZYX)
"""Orientations of a 3D model."""


def symmetric_eigenvalues(matrix: Matrix) -> tuple[float, ...]:
    """Eigenvalues of a symmetric 2 x 2 or 3 x 3 matrix, ascending, in closed form.

    Raises
    ------
    InvariantViolationError
        For another size.
    """
    n = len(matrix)
    if n == 2:
        (a00, a01), (_, a11) = matrix
        mean, half = 0.5 * (a00 + a11), math.hypot(0.5 * (a00 - a11), a01)
        return (mean - half, mean + half)
    if n != 3:
        msg = f"eigenvalues of a {n} x {n} matrix are not supported"
        raise InvariantViolationError(msg)
    a = matrix
    off = a[0][1] ** 2 + a[0][2] ** 2 + a[1][2] ** 2
    if off == 0:
        return tuple(sorted(a[i][i] for i in range(3)))
    q = (a[0][0] + a[1][1] + a[2][2]) / 3
    p = math.sqrt(((a[0][0] - q) ** 2 + (a[1][1] - q) ** 2 + (a[2][2] - q) ** 2 + 2 * off) / 6)
    b = [[(a[i][j] - (q if i == j else 0.0)) / p for j in range(3)] for i in range(3)]
    det = (
        b[0][0] * (b[1][1] * b[2][2] - b[1][2] * b[2][1])
        - b[0][1] * (b[1][0] * b[2][2] - b[1][2] * b[2][0])
        + b[0][2] * (b[1][0] * b[2][1] - b[1][1] * b[2][0])
    )
    phi = math.acos(max(-1.0, min(1.0, det / 2))) / 3
    largest = q + 2 * p * math.cos(phi)
    smallest = q + 2 * p * math.cos(phi + 2 * math.pi / 3)
    return (smallest, 3 * q - largest - smallest, largest)


@dataclass(frozen=True, slots=True)
class TensorModel:
    """A property given as a full symmetric matrix of constants, in the model's coordinates.

    Parameters
    ----------
    components : tuple of tuple of ConstantModel
        A square ``d x d`` matrix (``d`` 2 or 3), by rows, all of one dimension.

    Raises
    ------
    InvariantViolationError
        If the matrix is not square, not 2 x 2 or 3 x 3, or not symmetric within
        :data:`SYMMETRY_TOLERANCE` (the entry is named).
    UnitError
        If the components mix dimensions.
    """

    components: tuple[tuple[ConstantModel, ...], ...]

    def __post_init__(self) -> None:
        """Validate the invariants."""
        rows = tuple(tuple(row) for row in self.components)
        object.__setattr__(self, "components", rows)
        n = len(rows)
        if n not in (2, 3) or any(len(row) != n for row in rows):
            shape = " x ".join(str(len(row)) for row in rows) or "empty"
            msg = f"a tensor is a square 2 x 2 or 3 x 3 matrix, got rows of {shape}"
            raise InvariantViolationError(msg)
        if len({c.si_unit for row in rows for c in row}) > 1:
            msg = "the components of a tensor mix different dimensions"
            raise UnitError(msg)
        matrix = self.matrix
        largest = max(abs(x) for row in matrix for x in row)
        for i in range(n):
            for j in range(i + 1, n):
                if abs(matrix[i][j] - matrix[j][i]) > SYMMETRY_TOLERANCE * largest:
                    msg = (
                        f"a tensor must be symmetric: entry ({i + 1}, {j + 1}) is "
                        f"{rows[i][j].value} and ({j + 1}, {i + 1}) is {rows[j][i].value}"
                    )
                    raise InvariantViolationError(msg)

    @property
    def size(self) -> int:
        """``d``, the number of rows."""
        return len(self.components)

    @property
    def matrix(self) -> Matrix:
        """The components in SI."""
        return tuple(tuple(c.value.si_value for c in row) for row in self.components)

    @property
    def si_unit(self) -> str:
        """SI base unit of the components."""
        return self.components[0][0].si_unit

    @property
    def variables(self) -> tuple[Identifier, ...]:
        """Variables the property depends on: none (constants, ADR 0048 open question 1)."""
        return ()

    @property
    def scalars(self) -> tuple[ScalarModel, ...]:
        """Every component, by rows."""
        return tuple(c for row in self.components for c in row)

    def eigenvalues(self) -> tuple[float, ...]:
        """Eigenvalues in SI, ascending."""
        return symmetric_eigenvalues(self.matrix)

    def describe(self) -> dict[str, object]:
        """Entry for the run manifest: the matrix in SI."""
        return {"tensor": [list(row) for row in self.matrix], "si_unit": self.si_unit}


@dataclass(frozen=True, slots=True)
class PrincipalModel:
    """A property given by its principal values along local axes, and their orientation.

    Parameters
    ----------
    values : tuple of ScalarModel
        The 2 or 3 principal values, along the local axes 1, 2(, 3); each a
        constant, a table or an expression (ADR 0045), so ``k_1(T)`` works.
    orientation : Orientation, optional
        Where the local axes point; :class:`Identity` (the model's axes) by default.

    Raises
    ------
    InvariantViolationError
        If there are not 2 or 3 values.
    UnitError
        If the constant and tabulated values mix dimensions.
    """

    values: tuple[ScalarModel, ...]
    orientation: Orientation = field(default_factory=Identity)

    def __post_init__(self) -> None:
        """Validate the invariants."""
        object.__setattr__(self, "values", tuple(self.values))
        if len(self.values) not in (2, 3):
            msg = f"give 2 (2D) or 3 (3D) principal values, got {len(self.values)}"
            raise InvariantViolationError(msg)
        units = {v.si_unit for v in self.values if v.si_unit is not None}
        if len(units) > 1:
            msg = "the principal values of a property mix different dimensions"
            raise UnitError(msg)

    @property
    def size(self) -> int:
        """Number of principal values."""
        return len(self.values)

    @property
    def si_unit(self) -> str | None:
        """SI base unit of the values; ``None`` when all are expressions (ADR 0045)."""
        return next((v.si_unit for v in self.values if v.si_unit is not None), None)

    @property
    def variables(self) -> tuple[Identifier, ...]:
        """Variables the principal values depend on (the orientation reads only space)."""
        found: dict[Identifier, None] = {}
        for value in self.values:
            found.update(dict.fromkeys(value.variables))
        return tuple(found)

    @property
    def scalars(self) -> tuple[ScalarModel, ...]:
        """The principal values."""
        return self.values

    @property
    def is_constant(self) -> bool:
        """Whether the values are constants and the orientation does not vary in space."""
        return (
            all(isinstance(v, ConstantModel) for v in self.values)
            and not self.orientation.expressions
        )

    def with_orientation(self, orientation: Orientation) -> PrincipalModel:
        """Return a copy with another orientation."""
        return PrincipalModel(self.values, orientation)

    def matrix(self, dimension: int) -> Matrix:
        """Return the global matrix in SI, ``R diag(k) R^T``, for a constant model.

        Parameters
        ----------
        dimension : int
            Size of the gradient: 2 (plane or axisymmetric, the ``(r, z)`` block)
            or 3.

        Raises
        ------
        InvariantViolationError
            If the model is not constant.
        """
        if not self.is_constant:
            msg = "the matrix of a property that varies is built by the solver"
            raise InvariantViolationError(msg)
        values = tuple(v.value.si_value for v in self.values)  # type: ignore[union-attr]
        return rotated(self.orientation.rotation(dimension), values[:dimension])

    def describe(self) -> dict[str, object]:
        """Entry for the run manifest: the values as given and the orientation."""
        return {
            "principal": [
                v.value.si_value if isinstance(v, ConstantModel) else _scalar_text(v)
                for v in self.values
            ],
            "si_unit": self.si_unit,
            "orientation": self.orientation.describe(),
        }


def _scalar_text(model: ScalarModel) -> str:
    if isinstance(model, TabulatedModel):
        return f"table in {model.variable} ({len(model.points)} points)"
    if isinstance(model, ExpressionModel):
        return str(model.expression)
    return str(model.value)


TENSOR_MODELS = (TensorModel, PrincipalModel)
"""The anisotropic property models (for ``isinstance``)."""

PropertyModel = ConstantModel | TabulatedModel | ExpressionModel | TensorModel | PrincipalModel
"""How a property value is given: a scalar (constant, table, expression) or a tensor (ADR 0048)."""


def scalar_parts(model: PropertyModel) -> tuple[ScalarModel, ...]:
    """Return the scalar models of a property: itself, or its components or principal values."""
    if isinstance(model, TensorModel | PrincipalModel):
        return model.scalars
    return (model,)
