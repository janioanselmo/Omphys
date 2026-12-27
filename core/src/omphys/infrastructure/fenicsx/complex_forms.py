r"""Forms with a real and an imaginary part, solved with real numbers (ADR 0072).

A time-harmonic problem has complex coefficients and one complex field :math:`u = u_r + i u_i`.
PETSc is built here with real numbers, so a formulation writes its forms as
:class:`ComplexPair` and :func:`complex_blocks` turns them into a block system of two real fields.

With a *bilinear* form :math:`a = a_r + i a_i` (no factor is conjugated) and a linear form
:math:`L = L_r + i L_i`, and the second row multiplied by -1,

.. math::

    \begin{bmatrix} A_r & -A_i \\ -A_i & -A_r \end{bmatrix}
    \begin{bmatrix} u_r \\ u_i \end{bmatrix} =
    \begin{bmatrix} b_r \\ -b_i \end{bmatrix},

which is symmetric when :math:`a(u, v) = a(v, u)`, though never positive definite: see
:mod:`~omphys.infrastructure.fenicsx.symmetric` for its factorisation. The sign of :math:`i` in
the time factor is the formulation's choice; nothing here depends on it, or on a physics.

dolfinx and ufl are imported inside the functions.
"""

from __future__ import annotations

import operator
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

__all__ = ["ComplexBlocks", "ComplexPair", "complex_blocks"]


@dataclass(frozen=True, slots=True, eq=False)
class ComplexPair:
    """The real and the imaginary part of a coefficient, a field or a form.

    A part that is ``None`` is zero and adds no term. Numbers, UFL expressions and measures take
    part in the operations as they are; a Python ``complex`` is split.

    Parameters
    ----------
    real, imag : Any
        UFL expressions, UFL forms or numbers of the same shape.
    """

    real: Any = None
    imag: Any = None

    def __add__(self, other: Any) -> ComplexPair:
        """Return the sum."""
        other = _pair(other)
        return ComplexPair(_sum(self.real, other.real), _sum(self.imag, other.imag))

    __radd__ = __add__

    def __neg__(self) -> ComplexPair:
        """Return the opposite."""
        return self.map(operator.neg)

    def __sub__(self, other: Any) -> ComplexPair:
        """Return the difference."""
        return self + -_pair(other)

    def __rsub__(self, other: Any) -> ComplexPair:
        """Return the difference."""
        return _pair(other) + -self

    def __mul__(self, other: Any) -> ComplexPair:
        """Return the product."""
        return self.product(operator.mul, other)

    def __rmul__(self, other: Any) -> ComplexPair:
        """Return the product."""
        return _pair(other).product(operator.mul, self)

    def product(self, operation: Callable[[Any, Any], Any], other: Any) -> ComplexPair:
        """Return ``operation(self, other)``, an operation linear in both, e.g. ``ufl.inner``.

        Neither factor is conjugated.
        """
        other = _pair(other)

        def term(a: Any, b: Any) -> Any:
            return None if a is None or b is None else operation(a, b)

        crossed = term(self.imag, other.imag)
        return ComplexPair(
            _sum(term(self.real, other.real), None if crossed is None else -crossed),
            _sum(term(self.real, other.imag), term(self.imag, other.real)),
        )

    def map(self, operation: Callable[[Any], Any]) -> ComplexPair:
        """Apply a linear operation with real coefficients to both parts, e.g. ``ufl.curl``."""
        return ComplexPair(
            *(None if part is None else operation(part) for part in (self.real, self.imag))
        )

    def reciprocal(self) -> ComplexPair:
        """Return one over a scalar."""
        if self.imag is None:
            return ComplexPair(1 / self.real)
        squared = _sum(None if self.real is None else self.real**2, self.imag**2)
        return ComplexPair(
            None if self.real is None else self.real / squared, -self.imag / squared
        )


@dataclass(slots=True)
class ComplexBlocks:
    """The two real fields of a complex one, as ``FieldForms`` takes them.

    Parameters
    ----------
    spaces : list
        The spaces of the real and of the imaginary part. They differ, so that a Dirichlet
        condition belongs to one part: give each its own, on its own space.
    a : list of list
        UFL bilinear forms; ``None`` for the blocks of an imaginary part that is zero.
    L : list
        UFL linear form of each row.
    """

    spaces: list[Any]
    a: list[list[Any | None]]
    L: list[Any]


def complex_blocks(
    space: Any, a: Callable[[Any, Any], Any], load: Callable[[Any], Any]
) -> ComplexBlocks:
    """Return the block system of ``a(u, v) = load(v)`` for a complex ``u`` (module docstring).

    Parameters
    ----------
    space : dolfinx.fem.FunctionSpace
        The space of each part.
    a : callable
        ``a(u, v)`` returns the bilinear form of a real trial and a real test function: a
        :class:`ComplexPair` of UFL forms, or one real form. It is called once per block.
    load : callable
        ``load(v)`` returns the linear form, likewise.
    """
    import numpy as np
    import ufl
    from dolfinx import fem

    spaces = [space, space.clone()]
    trials = [ufl.TrialFunction(s) for s in spaces]
    tests = [ufl.TestFunction(s) for s in spaces]
    zero = fem.Constant(space.mesh, 0.0)
    none = fem.Constant(space.mesh, np.zeros(tests[0].ufl_shape))

    def block(row: int, column: int) -> Any | None:
        u, v = trials[column], tests[row]
        form = _pair(a(u, v))
        if row != column:
            return None if _empty(form.imag) else -form.imag
        # a zero one keeps the diagonal, which prescribed values need
        real = zero * ufl.inner(u, v) * ufl.dx if _empty(form.real) else form.real
        return -real if row else real

    def right(row: int) -> Any:
        v = tests[row]
        form = _pair(load(v))
        part = form.imag if row else form.real
        if _empty(part):
            return ufl.inner(none, v) * ufl.dx
        return -part if row else part

    rows = (0, 1)
    return ComplexBlocks(
        spaces, [[block(i, j) for j in rows] for i in rows], [right(i) for i in rows]
    )


def _pair(value: Any) -> ComplexPair:
    """Return a value as a pair."""
    if isinstance(value, ComplexPair):
        return value
    if isinstance(value, complex):
        return ComplexPair(value.real, value.imag)
    return ComplexPair(value)


def _sum(a: Any, b: Any) -> Any:
    """Return the sum of two parts, ``None`` being zero."""
    if a is None or b is None:
        return b if a is None else a
    return a + b


def _empty(form: Any) -> bool:
    """Whether a part of a form has no integral."""
    return form is None or isinstance(form, int | float) or form.empty()
