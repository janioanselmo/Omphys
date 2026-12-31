"""Long expressions of the time alone, worked out once per instant and not at every point.

A table in time becomes a tree of conditions (:func:`~.expressions.interpolate_table`), and the C
code of a table of 2000 points takes a minute to compile. Its value is the same at every point of
the mesh. The forms keep the tree while they are written, so the old time level of a scheme is
the same expression with another clock (``ufl.replace``). Right before a form is compiled,
:func:`settled` puts a constant in the place of each such piece, and the clock it reads sets the
constant again each time it is set itself.

A clock is a :func:`clock`, a dolfinx constant that knows what follows it. A piece that reads any
other constant, two clocks or something that is not simple arithmetic stays in the form: that
costs time to compile and changes no number.

dolfinx and UFL are imported inside the functions.
"""

from __future__ import annotations

from collections.abc import Callable
from functools import cache
from typing import Any

MANY = 32
"""Conditions from which on a piece is worked out here; a shorter one compiles in no time."""

_Program = tuple[Any, ...]
"""An expression of the time as nested tuples: hashable, and with no reference to its clock.

A cycle would leave the release of the mesh to the garbage collector, which runs at a time of its
own on each process.
"""


@cache
def _clock_type() -> Any:
    from dolfinx import fem

    class Clock(fem.Constant):  # type: ignore[misc]
        """A time, in s, that sets the constants that follow it."""

        def __init__(self, domain: Any, value: Any) -> None:
            super().__init__(domain, value)
            self.followers: dict[_Program, Any] = {}

        @property
        def value(self) -> Any:
            """The time, in s."""
            return self._cpp_object.value

        @value.setter
        def value(self, new: Any) -> None:
            fem.Constant.value.fset(self, new)
            now = float(self._cpp_object.value)
            for program, constant in self.followers.items():
                constant.value = _run(program, now)

    return Clock


def clock(mesh: Any, value: float = 0.0) -> Any:
    """Return a dolfinx constant that holds a time (s), for the forms on ``mesh``.

    To be set through ``value``, as the backend does; every time of a scheme (the new level, the
    old one, that of the loads) is one.
    """
    from dolfinx import default_scalar_type

    return _clock_type()(mesh, default_scalar_type(value))


def settled(form: Any) -> Any:
    """Return ``form`` with a constant in the place of each long expression of one clock.

    ``form`` is a UFL form or expression, or lists of them (``None`` among them); what has no such
    expression is returned as it is.
    """
    import ufl

    if isinstance(form, list | tuple):
        return [settled(part) for part in form]
    if isinstance(form, ufl.Form):
        roots = [integral.integrand() for integral in form.integrals()]
    elif isinstance(form, ufl.core.expr.Expr):
        roots = [form]
    else:
        return form
    pieces: dict[Any, Any] = {}
    for root in roots:
        _collect(root, pieces)
    return ufl.replace(form, pieces) if pieces else form


def _collect(root: Any, pieces: dict[Any, Any]) -> None:
    """Add to ``pieces`` the constant of each long expression of one clock in ``root``."""
    from ufl.classes import Conditional
    from ufl.corealg.traversal import unique_post_traversal

    reads: dict[Any, Any] = {}  # the clock of each expression of one; None of numbers alone
    conditions: dict[Any, int] = {}
    if not any(isinstance(e, Conditional) for e in unique_post_traversal(root)):
        return
    for e in unique_post_traversal(root):
        if e.ufl_operands:
            if type(e) not in _operations() or not all(o in reads for o in e.ufl_operands):
                continue
            clocks = {id(c): c for o in e.ufl_operands if (c := reads[o]) is not None}
            if len(clocks) > 1:
                continue
            reads[e] = next(iter(clocks.values()), None)
            conditions[e] = isinstance(e, Conditional) + sum(conditions[o] for o in e.ufl_operands)
        elif _number(e) is not None:
            reads[e], conditions[e] = None, 0
        elif isinstance(e, _clock_type()):
            reads[e], conditions[e] = e, 0
    waiting, seen = [root], set()
    while waiting:
        e = waiting.pop()
        if e in seen:
            continue
        seen.add(e)
        if conditions.get(e, 0) >= MANY and reads[e] is not None and not _is_condition(e):
            if e not in pieces:
                pieces[e] = _follower(reads[e], e)
        else:
            waiting.extend(e.ufl_operands)


def _follower(followed: Any, expression: Any) -> Any:
    """Return the constant that holds ``expression`` at the time of the clock it reads."""
    from dolfinx import default_scalar_type, fem

    program = _program(expression)
    if program not in followed.followers:
        now = _run(program, float(followed.value))
        followed.followers[program] = fem.Constant(followed.ufl_domain(), default_scalar_type(now))
    return followed.followers[program]


def _number(expression: Any) -> float | None:
    """Return the value of a real number of UFL, else ``None``."""
    from ufl.classes import RealValue, Zero

    if isinstance(expression, RealValue):
        return float(expression)
    if isinstance(expression, Zero) and not expression.ufl_shape:
        return None if expression.ufl_free_indices else 0.0
    return None


def _is_condition(expression: Any) -> bool:
    from ufl.classes import Condition

    return isinstance(expression, Condition)


@cache
def _operations() -> dict[Any, str]:
    """Return the operations worked out here: those of C, in the same precision."""
    from ufl import classes

    return {
        classes.Sum: "+",
        classes.Product: "*",
        classes.Division: "/",
        classes.Conditional: "if",
        classes.LT: "<",
        classes.LE: "<=",
        classes.GT: ">",
        classes.GE: ">=",
        classes.AndCondition: "and",
        classes.OrCondition: "or",
        classes.NotCondition: "not",
    }


def _program(expression: Any) -> _Program:
    """Translate an expression of one clock into nested tuples."""
    from ufl.corealg.traversal import unique_post_traversal

    done: dict[Any, _Program] = {}
    for e in unique_post_traversal(expression):
        if e.ufl_operands:
            done[e] = (_operations()[type(e)], *(done[o] for o in e.ufl_operands))
        else:
            number = _number(e)
            done[e] = ("t",) if number is None else ("number", number)
    return done[expression]


_BINARY: dict[str, Callable[[Any, Any], Any]] = {
    "+": lambda a, b: a + b,
    "*": lambda a, b: a * b,
    "/": lambda a, b: _divide(a, b),
    "<": lambda a, b: a < b,
    "<=": lambda a, b: a <= b,
    ">": lambda a, b: a > b,
    ">=": lambda a, b: a >= b,
}


def _divide(a: float, b: float) -> float:
    """Divide as C does: by zero, infinite or not a number."""
    import numpy as np

    with np.errstate(all="ignore"):
        return float(np.divide(a, b))


def _run(program: _Program, now: float) -> Any:
    """Work out a program at the time ``now``; of a condition, only the side that counts."""
    kind = program[0]
    if kind == "number":
        return program[1]
    if kind == "t":
        return now
    if kind == "if":
        return _run(program[2] if _run(program[1], now) else program[3], now)
    if kind == "not":
        return not _run(program[1], now)
    if kind == "and":
        return _run(program[1], now) and _run(program[2], now)
    if kind == "or":
        return _run(program[1], now) or _run(program[2], now)
    return _BINARY[kind](_run(program[1], now), _run(program[2], now))
