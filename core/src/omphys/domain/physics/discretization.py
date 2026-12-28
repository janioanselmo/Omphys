"""How a physics is discretised: the finite-element degree of its fields (ADR 0017).

Besides the degree, a physics may accept named blocks of numerical settings of
its own methods under ``discretization`` (for instance the view factor and
patch settings of surface-to-surface radiation, ADR 0022): it declares each
block with a :class:`DiscretizationSection`, whose ``read`` turns the block
written in the model file into a settings object. The core stores the object
without knowing what is in it.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from omphys.domain.shared import Identifier, InvariantViolationError
from omphys.domain.shared.titles import check_title

DEFAULT_DEGREE = 1
"""Degree of a physics whose model gives no ``discretization`` (P1)."""


class SettingsError(InvariantViolationError):
    """A block of settings is wrong, at ``path`` inside the block.

    Parameters
    ----------
    message : str
        What is wrong.
    path : tuple of str or int, optional
        Keys and indices inside the block (e.g. ``("patches", "size")``), so the
        problem is reported at its own field; empty for the block as a whole.
    """

    def __init__(self, message: str, path: tuple[str | int, ...] = ()) -> None:
        self.path = tuple(path)
        super().__init__(message)


SettingsReader = Callable[[object], object]
"""Turns a block of settings, as written in the model file, into a settings object.

It receives the raw value (a mapping of plain YAML values, normally) and raises
:class:`SettingsError` with the path of the offending key.
"""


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
class DiscretizationSection:
    """A block of numerical settings a physics accepts under ``discretization``.

    Parameters
    ----------
    name : Identifier
        Key of the block in the model file (e.g. ``surface_to_surface``).
    read : SettingsReader
        Builds the settings object from the block; raises :class:`SettingsError`.
    description : str, optional
        One line.
    title : str, optional
        What a person reads for ``name``; made from it when empty.
    """

    name: Identifier
    read: SettingsReader
    description: str = ""
    title: str = ""

    def __post_init__(self) -> None:
        """Check the title."""
        check_title(self.title, f"discretization section {self.name}")


@dataclass(frozen=True, slots=True)
class Discretization:
    """Degree and numerical settings of a physics' finite elements.

    Degree 1 is linear elements, 2 is quadratic, and so on. The family is the
    choice of the physics' formulation, not of the model: Lagrange for most, Nédélec for
    an electric field in H(curl), several for a flow. The run records the
    elements it used under ``engine.elements`` of the manifest. Which degrees a physics
    accepts is stated by its :class:`~omphys.domain.physics.PhysicsInterface`
    (``degrees``) and checked by the setup, as are the names of the sections.

    Parameters
    ----------
    degree : int, optional
        Polynomial degree of the fields, at least 1; 1 (P1) by default.
    quadrature_degree : int, optional
        Degree of the quadrature of every integral of the physics, at least 1.
        By default (``None``) the degree of each integrand is estimated, which
        is exact for polynomial integrands but grows with every nested
        non-polynomial function (a conductivity ``exp`` of a gradient): fixing
        it bounds the cost of such forms (e.g. ``2 * degree`` for a P2 field).
    sections : tuple of (Identifier, object), optional
        Settings blocks of the physics' own methods, already read by their
        :class:`DiscretizationSection`; unique names, sorted.

    Raises
    ------
    InvariantViolationError
        If a degree is not a whole number of at least 1, or a section repeats.
    """

    degree: int = DEFAULT_DEGREE
    sections: tuple[tuple[Identifier, object], ...] = ()
    quadrature_degree: int | None = None

    def __post_init__(self) -> None:
        """Validate the degrees and the section names."""
        check_degree(self.degree)
        if self.quadrature_degree is not None:
            check_degree(self.quadrature_degree, what="quadrature degree")
        names = [name for name, _ in self.sections]
        if len(set(names)) != len(names):
            msg = "a discretization section is given more than once"
            raise InvariantViolationError(msg)
        object.__setattr__(self, "sections", tuple(sorted(self.sections, key=lambda s: s[0])))

    def section(self, name: Identifier | str) -> object | None:
        """Return the settings of a section, or ``None`` if the model did not give it."""
        wanted = Identifier(str(name))
        return next((value for key, value in self.sections if key == wanted), None)

    def __str__(self) -> str:
        """Return the short name of Lagrange elements of the degree, e.g. ``P2``."""
        return f"P{self.degree}"
