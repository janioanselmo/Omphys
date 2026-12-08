"""How a physics is discretised: the finite-element degree of its fields (ADR 0017)."""

from __future__ import annotations

from dataclasses import dataclass

from omphys.domain.shared import InvariantViolationError

DEFAULT_DEGREE = 1
"""Degree of a physics whose model gives no ``discretization`` (P1)."""


def check_degree(degree: object, *, what: str = "element degree") -> int:
    """Return ``degree`` if it is a whole number of at least 1.

    Raises
    ------
    InvariantViolationError
        If it is not an ``int`` (``bool`` is refused) or is below 1.
    """
    if isinstance(degree, bool) or not isinstance(degree, int):
        msg = f"{what} must be a whole number, got {degree!r}"
        raise InvariantViolationError(msg)
    if degree < 1:
        msg = f"{what} must be at least 1, got {degree}"
        raise InvariantViolationError(msg)
    return degree


@dataclass(frozen=True, slots=True)
class Discretization:
    """Finite elements of a physics' fields: Lagrange (continuous) elements of ``degree``.

    Degree 1 is P1 (linear elements), 2 is P2 (quadratic), and so on. The
    Lagrange family is implied for now; a ``family`` field can be added with
    that default when a physics needs another one. Which degrees a physics
    accepts is stated by its :class:`~omphys.domain.physics.PhysicsInterface`
    (``degrees``) and checked by the setup.

    Parameters
    ----------
    degree : int, optional
        Polynomial degree of the fields, at least 1; 1 (P1) by default.

    Raises
    ------
    InvariantViolationError
        If the degree is not a whole number of at least 1.
    """

    degree: int = DEFAULT_DEGREE

    def __post_init__(self) -> None:
        """Validate the degree."""
        check_degree(self.degree)

    def __str__(self) -> str:
        """Return the usual short name, e.g. ``P2``."""
        return f"P{self.degree}"
