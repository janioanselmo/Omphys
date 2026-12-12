"""Anisotropic material properties in the domain (ADR 0048): tensors, principal values, axes."""

from __future__ import annotations

import math

import pytest

from omphys.domain.expressions import Expression
from omphys.domain.materials import (
    Angle2D,
    Axes3D,
    ConstantModel,
    EulerZYX,
    Identity,
    PrincipalModel,
    Property,
    TabulatedModel,
    TensorModel,
    scalar_parts,
    symmetric_eigenvalues,
)
from omphys.domain.physics import ParameterKind, ParameterSpec
from omphys.domain.shared import Identifier, InvariantViolationError, Quantity, UnitError


def k(value: float) -> ConstantModel:
    return ConstantModel(Quantity.of(value, "W/(m*K)"))


def tensor(*rows: tuple[float, ...]) -> TensorModel:
    return TensorModel(tuple(tuple(k(x) for x in row) for row in rows))


def test_a_full_tensor_is_stored_in_si_and_is_symmetric() -> None:
    model = tensor((12, 3, 0), (3, 8, 0), (0, 0, 5))
    assert model.size == 3
    assert model.matrix[0][1] == 3.0
    assert model.si_unit == k(1).si_unit
    assert model.variables == ()
    assert len(scalar_parts(model)) == 9


def test_a_non_symmetric_tensor_is_refused_naming_the_entry() -> None:
    with pytest.raises(InvariantViolationError, match=r"entry \(1, 2\)"):
        tensor((1, 2), (3, 4))


def test_round_off_asymmetry_is_accepted() -> None:
    tensor((1, 2), (2 + 1e-15, 4))


@pytest.mark.parametrize("rows", [((1, 0),), ((1, 0, 0), (0, 1, 0)), ((1,),)])
def test_a_tensor_must_be_square_2_or_3(rows: tuple[tuple[float, ...], ...]) -> None:
    with pytest.raises(InvariantViolationError, match="square"):
        tensor(*rows)


def test_a_tensor_may_not_mix_dimensions() -> None:
    with pytest.raises(UnitError, match="mix"):
        TensorModel(((k(1), k(0)), (k(0), ConstantModel(Quantity.of(1, "S/m")))))


@pytest.mark.parametrize(
    "matrix",
    [
        ((2.0, 1.0), (1.0, 3.0)),
        ((12.0, 3.0, 0.0), (3.0, 8.0, 0.0), (0.0, 0.0, 5.0)),
        ((4.0, 1.0, -2.0), (1.0, 2.0, 0.5), (-2.0, 0.5, 3.0)),
        ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
    ],
)
def test_eigenvalues_in_closed_form(matrix: tuple[tuple[float, ...], ...]) -> None:
    values = symmetric_eigenvalues(matrix)
    n = len(matrix)
    assert sum(values) == pytest.approx(sum(matrix[i][i] for i in range(n)))
    for value in values:  # det(A - lambda I) = 0
        shifted = [[matrix[i][j] - (value if i == j else 0) for j in range(n)] for i in range(n)]
        if n == 2:
            det = shifted[0][0] * shifted[1][1] - shifted[0][1] ** 2
        else:
            a = shifted
            det = (
                a[0][0] * (a[1][1] * a[2][2] - a[1][2] * a[2][1])
                - a[0][1] * (a[1][0] * a[2][2] - a[1][2] * a[2][0])
                + a[0][2] * (a[1][0] * a[2][1] - a[1][1] * a[2][0])
            )
        assert det == pytest.approx(0, abs=1e-9)
    assert list(values) == sorted(values)


def test_principal_values_rotated_by_an_angle() -> None:
    model = PrincipalModel((k(10), k(1)), Angle2D(Quantity.of(30, "deg")))
    c, s = math.cos(math.pi / 6), math.sin(math.pi / 6)
    matrix = model.matrix(2)
    assert matrix[0][0] == pytest.approx(10 * c * c + s * s)
    assert matrix[1][1] == pytest.approx(10 * s * s + c * c)
    assert matrix[0][1] == pytest.approx(9 * c * s)
    assert matrix[0][1] == matrix[1][0]


def test_principal_values_take_tables_and_expressions() -> None:
    table = TabulatedModel(
        Identifier("temperature"),
        (Quantity.of(300, "K"), Quantity.of(400, "K")),
        (Quantity.of(1, "W/(m*K)"), Quantity.of(2, "W/(m*K)")),
    )
    model = PrincipalModel((table, k(1), k(1)))
    assert model.variables == (Identifier("temperature"),)
    assert not model.is_constant
    assert isinstance(model.orientation, Identity)
    with pytest.raises(InvariantViolationError, match="solver"):
        model.matrix(3)


def test_principal_values_count() -> None:
    with pytest.raises(InvariantViolationError, match="2 \\(2D\\) or 3"):
        PrincipalModel((k(1),))


def test_axisymmetric_three_values_keep_the_r_z_block() -> None:
    model = PrincipalModel((k(4), k(2), k(7)), Angle2D(Quantity.of(0, "rad")))
    assert model.matrix(2) == ((4.0, 0.0), (0.0, 2.0))


def test_axes_are_normalised_and_complete_a_right_handed_frame() -> None:
    axes = Axes3D((2.0, 0.0, 0.0), (0.0, 0.0, 3.0))
    rotation = axes.rotation()
    columns = [tuple(rotation[i][j] for i in range(3)) for j in range(3)]
    assert columns[0] == (1.0, 0.0, 0.0)
    assert columns[1] == (0.0, 0.0, 1.0)
    assert columns[2] == (0.0, -1.0, 0.0)  # e1 x e2


def test_non_orthogonal_axes_are_refused() -> None:
    with pytest.raises(InvariantViolationError, match="orthogonal"):
        Axes3D((1.0, 0.0, 0.0), (1.0, 1.0, 0.0))


def test_zero_or_short_axes_are_refused() -> None:
    with pytest.raises(InvariantViolationError, match="zero"):
        Axes3D((0.0, 0.0, 0.0), (0.0, 1.0, 0.0))
    with pytest.raises(InvariantViolationError, match="three"):
        Axes3D((1.0, 0.0), (0.0, 1.0, 0.0))


def test_axes_given_by_expressions_are_kept_for_the_solver() -> None:
    e1 = (Expression.parse("cos(atan2(y, x))"), Expression.parse("sin(atan2(y, x))"), 0.0)
    axes = Axes3D(e1, (0.0, 0.0, 1.0))
    assert len(axes.expressions) == 2
    assert not axes.is_constant
    with pytest.raises(InvariantViolationError, match="solver"):
        axes.rotation()


def test_euler_zyx_matches_the_product_of_rotations() -> None:
    euler = EulerZYX(Quantity.of(90, "deg"), Quantity.of(0, "deg"), Quantity.of(0, "deg"))
    rotation = euler.rotation()
    assert rotation[0][0] == pytest.approx(0, abs=1e-15)
    assert rotation[1][0] == pytest.approx(1)  # axis 1 along y after a quarter turn about z
    euler = EulerZYX(Quantity.of(0, "deg"), Quantity.of(90, "deg"), Quantity.of(0, "deg"))
    assert euler.rotation()[2][0] == pytest.approx(-1)  # about y: x goes to -z
    euler = EulerZYX(Quantity.of(30, "deg"), Quantity.of(20, "deg"), Quantity.of(10, "deg"))
    r = euler.rotation()
    for a in range(3):  # orthonormal columns
        for b in range(3):
            dot = sum(r[i][a] * r[i][b] for i in range(3))
            assert dot == pytest.approx(1.0 if a == b else 0.0, abs=1e-14)


def test_an_angle_must_be_an_angle() -> None:
    with pytest.raises(UnitError, match="angle"):
        Angle2D(Quantity.of(1, "m"))


def test_property_is_tensor() -> None:
    assert Property(Identifier("k"), tensor((1, 0), (0, 1)), Identifier("r")).is_tensor
    assert not Property(Identifier("k"), k(1), Identifier("r")).is_tensor


def test_an_identifier_parameter_is_never_a_tensor() -> None:
    with pytest.raises(InvariantViolationError, match="tensor"):
        ParameterSpec(Identifier("name"), "", kind=ParameterKind.IDENTIFIER, tensor=True)
