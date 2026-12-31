"""A scalar computed from several fields where it is read (ADR 0079).

A norm or a root has a kink where it is zero, so a polynomial fitted to it goes below zero there.
The fields it is computed from have none. :class:`Combination` keeps those fields and the rule
that joins them, and the rule is applied to their values at each place: at the nodes of a space, at
a probe, at the quadrature points of an integral. The core does not know what the fields are.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class Combination:
    """Scalar fields of one space and the rule that joins their values into one.

    Parameters
    ----------
    parts : tuple
        Scalar dolfinx functions, all of the same function space.
    rule : callable
        Takes one value per part, in order, and returns the combined value. It is called with
        numpy arrays and with UFL expressions, so it may only use ``+ - * / **`` and numbers.
    """

    parts: tuple[Any, ...]
    rule: Callable[..., Any]

    def expression(self) -> Any:
        """Return the combined value as a UFL expression, for integrals."""
        return self.rule(*self.parts)

    def nodal(self) -> Any:
        """Return a function of the parts' space with the combined values at its nodes."""
        from dolfinx import fem

        function = fem.Function(self.parts[0].function_space)
        function.x.array[:] = self.rule(*(part.x.array for part in self.parts))
        return function

    def interpolate_into(self, target: Any) -> None:
        """Set ``target``, a Lagrange function of the same mesh, to the values at its own nodes."""
        values = []
        for part in self.parts:
            target.interpolate(part)
            values.append(target.x.array.copy())
        target.x.array[:] = self.rule(*values)

    def at_points(self, evaluate: Callable[[Any], Any]) -> Any:
        """Return the combined values at some points; ``evaluate`` gives a function's there."""
        return self.rule(*(evaluate(part) for part in self.parts))
