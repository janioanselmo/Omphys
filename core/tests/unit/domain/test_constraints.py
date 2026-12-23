"""Periodic constraints as value objects (ADR 0052)."""

from __future__ import annotations

import math

import pytest

from omphys.domain.physics import PeriodicConstraint, Rotation, Translation
from omphys.domain.shared import DomainError, Identifier, InvariantViolationError, Quantity


def i(name: str) -> Identifier:
    return Identifier(name)


def m(value: float) -> Quantity:
    return Quantity.of(value, "m")


def test_translation_maps_source_to_target() -> None:
    shift = Translation((Quantity.parse("1 cm"), m(0)))
    assert shift.dimension == 2
    assert shift.si_vector == pytest.approx((0.01, 0.0))
    assert shift.apply((0.0, 0.5)) == pytest.approx((0.01, 0.5))
    assert shift.affine() == pytest.approx((1, 0, 0, 0.01, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1))


@pytest.mark.parametrize(
    ("vector", "message"),
    [
        ((m(0), m(0)), "the vector is zero"),
        ((), "1 to 3 components"),
        ((m(1),) * 4, "1 to 3 components"),
    ],
)
def test_translation_problems(vector: tuple[Quantity, ...], message: str) -> None:
    with pytest.raises(InvariantViolationError, match=message):
        Translation(vector)


def test_translation_needs_lengths() -> None:
    with pytest.raises(DomainError, match="must have the dimension"):
        Translation((Quantity.of(1, "s"),))


def test_rotation_in_2d_about_a_center() -> None:
    quarter = Rotation(Quantity.parse("90 deg"), (m(1), m(0)))
    assert quarter.dimension == 2
    assert quarter.apply((2.0, 0.0)) == pytest.approx((1.0, 1.0))
    matrix = quarter.affine()
    assert matrix[12:] == (0.0, 0.0, 0.0, 1.0)
    assert matrix[10] == pytest.approx(1.0)  # z untouched


def test_rotation_in_3d_about_an_axis() -> None:
    turn = Rotation(Quantity.dimensionless(math.pi / 2), (m(0), m(0), m(0)), (1, 0, 0))
    assert turn.apply((0.0, 1.0, 0.0)) == pytest.approx((0.0, 0.0, 1.0))
    assert turn.apply((5.0, 0.0, 0.0)) == pytest.approx((5.0, 0.0, 0.0))
    scaled = Rotation(Quantity.dimensionless(math.pi / 2), (m(0), m(0), m(0)), (2, 0, 0))
    assert scaled.affine() == pytest.approx(turn.affine())  # the axis is normalised


@pytest.mark.parametrize(
    ("angle", "center", "axis", "message"),
    [
        (Quantity.of(1, "m"), (m(0), m(0)), None, "must be an angle"),
        (Quantity.dimensionless(0), (m(0), m(0)), None, "angle is zero"),
        (Quantity.dimensionless(1), (m(0),), None, "2 \\(2d\\) or 3"),
        (Quantity.dimensionless(1), (m(0), m(0)), (0, 0, 1), "leave out axis"),
        (Quantity.dimensionless(1), (m(0), m(0), m(0)), None, "needs an axis"),
        (Quantity.dimensionless(1), (m(0), m(0), m(0)), (0, 0, 0), "nonzero direction"),
    ],
)
def test_rotation_problems(
    angle: Quantity,
    center: tuple[Quantity, ...],
    axis: tuple[float, ...] | None,
    message: str,
) -> None:
    with pytest.raises(InvariantViolationError, match=message):
        Rotation(angle, center, axis)


def test_periodic_constraint() -> None:
    cell = PeriodicConstraint(
        i("cell_x"), [i("left")], [i("right")], Translation((m(1), m(0))), [i("heat")]
    )
    assert cell.source == (i("left"),)
    assert cell.boundaries == (i("left"), i("right"))
    assert cell.scale == 1.0
    assert cell.applies_to("heat")
    assert not cell.applies_to("flow")
    every = PeriodicConstraint(
        i("anti"), (i("a"),), (i("b"),), Translation((m(1),)), antiperiodic=True
    )
    assert every.scale == -1.0
    assert every.applies_to("anything")


@pytest.mark.parametrize(
    ("source", "target", "physics", "message"),
    [
        ((), ("b",), (), "source names no boundary"),
        (("a",), (), (), "target names no boundary"),
        (("a", "a"), ("b",), (), "source lists a name more than once"),
        (("a",), ("b",), ("heat", "heat"), "physics lists a name more than once"),
        (("a", "b"), ("b",), (), "b is both a source and a target"),
    ],
)
def test_periodic_constraint_problems(
    source: tuple[str, ...], target: tuple[str, ...], physics: tuple[str, ...], message: str
) -> None:
    with pytest.raises(InvariantViolationError, match=message):
        PeriodicConstraint(
            i("cell"),
            tuple(map(i, source)),
            tuple(map(i, target)),
            Translation((m(1),)),
            tuple(map(i, physics)),
        )


@pytest.mark.parametrize(
    ("degrees", "antiperiodic", "scalar", "vector"),
    [
        (None, False, False, False),
        (None, True, True, True),
        (60, False, False, False),
        (60, True, True, True),
        (180, True, True, False),
        (-180, True, True, False),
    ],
)
def test_which_constraints_leave_no_constant_free(
    degrees: float | None, antiperiodic: bool, scalar: bool, vector: bool
) -> None:
    transform = (
        Translation((m(1), m(0)))
        if degrees is None
        else Rotation(Quantity.parse(f"{degrees} deg"), (m(0), m(0)))
    )
    cell = PeriodicConstraint(
        i("cell"), (i("a"),), (i("b"),), transform, antiperiodic=antiperiodic
    )
    assert cell.fixes_constants(vector=False) is scalar
    assert cell.fixes_constants(vector=True) is vector
