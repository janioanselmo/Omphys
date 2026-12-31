"""What the data that change in time ask of the time steps: tables and expressions in ``t``.

A time step only sees its data at its ends. Two things follow, and this module works them out
from the model alone, without a mesh:

- **Adaptive steps** (ADR 0023) judge a step by the solutions at its end and middle, so a pulse
  that starts and ends between those instants goes unseen. :func:`with_stops` gives the controller
  the instants where the data bend or jump, and no step passes one of them
  (:attr:`~omphys.domain.study.AdaptiveStepping.land_on`).
- **Fixed steps** do not move. :func:`time_findings` says which stretch of the data the steps miss
  or count several times. It also says when two transient steps in a row read the same data from
  the start, because the time of a step starts at ``span.start``.

**What is recognised.** :func:`curves` rewrites a value as straight pieces in time: a table, and an
expression made of ``t``, numbers, tables in time, ``+ - * /``, ``abs``, ``min``, ``max`` and
``if``, while the result stays straight between its bends. Where the whole is not such a curve (it
reads a field, or it is a product of two ramps), its parts are: the condition of
``if(t < 5[s], k1, k2)`` counts even if ``k1`` reads the temperature. A smooth pulse such as
``exp(-((t - a)/b)^2)`` has no bend and is not recognised.

**Which bends.** A measured table may have thousands of points. The instants kept are those of the
polyline simplification of Douglas and Peucker (1973), taken from the largest departure down: the
point farthest from the straight line between its kept neighbours is the next one kept. It ends
when nothing departs more than :data:`STRAIGHT` of the range of the curve, or at :data:`MOST_STOPS`
instants. A finely sampled smooth curve then keeps few points, and a pulse is kept however short,
because the departure is measured in the value and not in the time.

Pure Python.
"""

from __future__ import annotations

import heapq
import math
import operator
from bisect import bisect_left, bisect_right
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, replace
from itertools import pairwise
from typing import TYPE_CHECKING

from omphys.domain.expressions import (
    TABLE_TIME,
    TIME,
    Binary,
    Call,
    Conditional,
    Expression,
    Interpolation,
    Literal,
    Node,
    Table,
    Unary,
    Variable,
)
from omphys.domain.expressions.nodes import children
from omphys.domain.materials import ExpressionModel, scalar_parts
from omphys.domain.physics import Finding, Severity, ValuedSpecification
from omphys.domain.shared import Identifier
from omphys.domain.study import Step, TimeScheme, Transient

if TYPE_CHECKING:
    from omphys.domain.model import SimulationModel

MOST_STOPS = 200
"""Most instants one value makes the adaptive steps end at, in one step of a study."""

STRAIGHT = 1e-3
"""Departure from a straight line, relative to the range of the curve, that is no bend."""

NOTICEABLE = 0.05
"""Smallest height of a stretch, relative to the range of the curve, that is worth a message."""

WRONG = 0.4
"""Relative error of the integral of a stretch, as the steps see it, that is worth a message.

A pulse of two steps or more passes; one of a step, seen as none or as two, does not.
"""

SAME = 1e-9
"""Two instants closer than this fraction of the step are the same."""

STARTUP_STEPS = 2
"""Steps Crank-Nicolson starts with, each as two backward Euler halves."""


@dataclass(frozen=True, slots=True)
class Curve:
    """A value made of straight pieces in time, over the span of a step.

    Parameters
    ----------
    knots : tuple of float
        Ends of the pieces, in s, strictly increasing: the start of the span, the bends and jumps,
        the end of the span.
    after, before : tuple of float
        For each piece, its value (SI) right after its start and right before its end. They
        differ from those of the neighbouring pieces where the value jumps.
    """

    knots: tuple[float, ...]
    after: tuple[float, ...]
    before: tuple[float, ...]

    @property
    def span(self) -> float:
        """Difference between the largest and the smallest value."""
        values = (*self.after, *self.before)
        return max(values) - min(values)

    def on(self, knots: Sequence[float]) -> Curve:
        """Return the same curve with more knots; ``knots`` includes its own."""
        if len(knots) == len(self.knots):
            return self
        after, before = [], []
        piece = 0
        for a, b in pairwise(knots):
            while self.knots[piece + 1] <= a:
                piece += 1
            after.append(self._inside(piece, a))
            before.append(self._inside(piece, b))
        return Curve(tuple(knots), tuple(after), tuple(before))

    def _inside(self, piece: int, t: float) -> float:
        a, b = self.knots[piece], self.knots[piece + 1]
        low, high = self.after[piece], self.before[piece]
        if t <= a or low == high:
            return low
        return high if t >= b else low + (high - low) * (t - a) / (b - a)


Operation = Callable[..., float]

_ARITHMETIC: dict[str, Operation] = {
    "+": operator.add,
    "-": operator.sub,
    "*": operator.mul,
    "/": operator.truediv,
    "^": operator.pow,
}
_CONDITIONS: dict[str, Operation] = {
    "<": lambda a, b: float(a < b),
    "<=": lambda a, b: float(a <= b),
    ">": lambda a, b: float(a > b),
    ">=": lambda a, b: float(a >= b),
    "and": lambda a, b: float(bool(a) and bool(b)),
    "or": lambda a, b: float(bool(a) or bool(b)),
}
_FUNCTIONS: dict[str, Operation] = {
    "min": min,
    "max": max,
    "abs": abs,
    "norm": abs,
    "sqrt": math.sqrt,
    "exp": math.exp,
    "log": math.log,
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "tanh": math.tanh,
    "atan2": math.atan2,
}


def _chosen(condition: float, if_true: float, if_false: float) -> float:
    return if_true if condition else if_false


def _operation(node: Node) -> Operation | None:
    """Return what a node does with the values of its children."""
    if isinstance(node, Unary):
        return operator.neg if node.operator == "-" else lambda a: float(not a)
    if isinstance(node, Binary):
        return _ARITHMETIC.get(node.operator) or _CONDITIONS.get(node.operator)
    if isinstance(node, Call):
        return _FUNCTIONS.get(node.function)
    return _chosen if isinstance(node, Conditional) else None


def _table_curve(table: Table, start: float, end: float) -> Curve:
    """Return a table in time as a curve; its end values are held outside its points."""
    xs = [p.si_value for p in table.points]
    ys = [v.si_value for v in table.values]
    knots, after, before = [start], [], []
    held = table.interpolation is Interpolation.PREVIOUS
    for x in (*(x for x in xs if start < x < end), end):
        a = knots[-1]
        i = bisect_right(xs, a) - 1  # the piece from a on
        if i < 0:
            low = high = ys[0]
        elif i >= len(xs) - 1:
            low = high = ys[-1]
        elif held:
            low = high = ys[i]
        else:
            slope = (ys[i + 1] - ys[i]) / (xs[i + 1] - xs[i])
            low = ys[i] + slope * (a - xs[i])
            high = ys[i + 1] if x == xs[i + 1] else ys[i] + slope * (x - xs[i])
        knots.append(x)
        after.append(low)
        before.append(high)
    return Curve(tuple(knots), tuple(after), tuple(before))


def _together(found: Sequence[Curve]) -> list[Curve]:
    """Return the curves on the union of their knots."""
    knots = sorted({t for curve in found for t in curve.knots})
    return [curve.on(knots) for curve in found]


def _split_where_equal(a: Curve, b: Curve) -> list[Curve]:
    """Return two curves on common knots, with one more wherever they cross inside a piece."""
    a, b = _together([a, b])
    knots = set(a.knots)
    for i, (start, end) in enumerate(pairwise(a.knots)):
        low, high = a.after[i] - b.after[i], a.before[i] - b.before[i]
        if low * high < 0:
            knots.add(start + (end - start) * low / (low - high))
    ordered = sorted(knots)
    return [a.on(ordered), b.on(ordered)]


def _is_flat(curve: Curve, piece: int) -> bool:
    return curve.after[piece] == curve.before[piece]


def _apply(node: Node, parts: list[Curve]) -> Curve | None:
    """Return the curve of a node from those of its children; ``None`` if it is not straight."""
    action = _operation(node)
    if action is None:
        return None
    name = getattr(node, "operator", getattr(node, "function", ""))
    if name in ("min", "max"):
        result = parts[0]
        for part in parts[1:]:
            result = _pieces(action, _split_where_equal(result, part))
        return result
    if name in ("abs", "norm"):
        whole = parts[0]
        zero = Curve((whole.knots[0], whole.knots[-1]), (0.0,), (0.0,))
        return _pieces(action, _split_where_equal(whole, zero)[:1])
    if name in ("<", "<=", ">", ">="):
        left, right = _split_where_equal(*parts)
        held = [
            action((left.after[i] + left.before[i]) / 2, (right.after[i] + right.before[i]) / 2)
            for i in range(len(left.after))
        ]
        return Curve(left.knots, tuple(held), tuple(held))
    parts = _together(parts)
    linear = isinstance(node, Unary | Conditional) or name in ("+", "-", "and", "or")
    if not linear:
        for piece in range(len(parts[0].after)):
            sloped = [i for i, part in enumerate(parts) if not _is_flat(part, piece)]
            one_factor = name == "*" and len(sloped) < 2
            if sloped and not one_factor and not (name == "/" and sloped == [0]):
                return None
    return _pieces(action, parts)


def _pieces(action: Operation, parts: Sequence[Curve]) -> Curve:
    """Apply an operation to the ends of each piece of curves on the same knots."""
    after = tuple(action(*values) for values in zip(*(p.after for p in parts), strict=True))
    before = tuple(action(*values) for values in zip(*(p.before for p in parts), strict=True))
    return Curve(parts[0].knots, after, before)


def curves(expression: Expression, start: float, end: float) -> list[tuple[Node, Curve]]:
    """Return the parts of a value that are made of straight pieces in time, as large as possible.

    Parameters
    ----------
    expression : Expression
        The value; it may also read coordinates and fields.
    start, end : float
        The span of the step, in s.

    Returns
    -------
    list of (Node, Curve)
        Each part and its curve, in SI units. Only those with a bend or a jump inside the span.
    """
    found: list[tuple[Node, Curve]] = []

    def keep(node: Node, curve: Curve | None) -> None:
        if curve is not None and len(curve.knots) > 2 and curve.span > 0:
            found.append((node, curve))

    def visit(node: Node) -> Curve | None:
        if isinstance(node, Literal):
            return Curve((start, end), (node.value,), (node.value,))
        if isinstance(node, Variable):
            return Curve((start, end), (start,), (end,)) if node.name == TIME else None
        if isinstance(node, Table):
            return _table_curve(node, start, end) if node.variable == TABLE_TIME else None
        below = children(node)
        parts = [visit(child) for child in below]
        known = [part for part in parts if part is not None]
        if below and len(known) == len(parts):
            try:
                whole = _apply(node, known)
            except (ArithmeticError, ValueError, TypeError):  # log(0), (-1)^0.5: not a curve
                whole = None
            if whole is not None:
                values = (*whole.after, *whole.before)
                if all(isinstance(v, int | float) and math.isfinite(v) for v in values):
                    return whole
        for child, part in zip(below, parts, strict=True):
            keep(child, part)
        return None

    keep(expression.root, visit(expression.root))
    return found


def value_at(node: Node, t: float, tables: dict[int, tuple[list[float], list[float]]]) -> float:
    """Value (SI) of a part that :func:`curves` returned, at an instant, as the solver has it.

    ``tables`` keeps the points of the tables met, by the ``id`` of their node, between calls.
    """
    if isinstance(node, Literal):
        return node.value
    if isinstance(node, Variable):
        return t
    if isinstance(node, Table):
        if id(node) not in tables:
            tables[id(node)] = (
                [p.si_value for p in node.points],
                [v.si_value for v in node.values],
            )
        xs, ys = tables[id(node)]
        i = bisect_right(xs, t) - 1
        if i < 0 or i >= len(xs) - 1:
            return ys[0] if i < 0 else ys[-1]
        if node.interpolation is Interpolation.PREVIOUS:
            return ys[i]
        return ys[i] + (ys[i + 1] - ys[i]) / (xs[i + 1] - xs[i]) * (t - xs[i])
    action = _operation(node)
    assert action is not None  # curves() has applied it
    return action(*(value_at(child, t, tables) for child in children(node)))


# ---------------------------------------------------------------- bends


@dataclass(frozen=True, slots=True)
class Bends:
    """The instants where a curve bends or jumps, the ones that matter most (module docstring).

    Parameters
    ----------
    instants : tuple of float
        In s, sorted, inside the span.
    left_out : float
        Largest departure of the curve from straight lines between them, relative to its range.
    """

    instants: tuple[float, ...]
    left_out: float


def bends(curve: Curve, most: int = MOST_STOPS, straight: float = STRAIGHT) -> Bends:
    """Return the bends of a curve, by the size of their departure from a straight line.

    Parameters
    ----------
    curve : Curve
        The curve.
    most : int, optional
        Largest number of instants.
    straight : float, optional
        Departure, relative to the range of the curve, that is not a bend.
    """
    xs: list[float] = []
    ys: list[float] = []
    for i, (a, b) in enumerate(pairwise(curve.knots)):
        if not xs or ys[-1] != curve.after[i]:  # the start, or a jump: two points at one instant
            xs.append(a)
            ys.append(curve.after[i])
        xs.append(b)
        ys.append(curve.before[i])
    span = curve.span
    kept: set[float] = set()
    if span == 0:
        return Bends((), 0.0)
    waiting: list[tuple[float, int, int, int]] = []

    def look(first: int, last: int) -> None:
        """Queue the point between two kept ones that is farthest from their straight line."""
        if last - first < 2:
            return
        x, y = xs[first], ys[first]
        slope = (ys[last] - y) / (xs[last] - x)
        gap, at = max((abs(ys[i] - y - slope * (xs[i] - x)), -i) for i in range(first + 1, last))
        heapq.heappush(waiting, (-gap / span, -at, first, last))

    look(0, len(xs) - 1)
    while waiting and -waiting[0][0] > straight:
        gap, at, first, last = waiting[0]
        inside = curve.knots[0] < xs[at] < curve.knots[-1]
        if inside and xs[at] not in kept and len(kept) >= most:
            return Bends(tuple(sorted(kept)), -gap)
        heapq.heappop(waiting)
        if inside:
            kept.add(xs[at])
        look(first, at)
        look(at, last)
    return Bends(tuple(sorted(kept)), -waiting[0][0] if waiting else 0.0)


# ---------------------------------------------------------------- fixed steps


@dataclass(frozen=True, slots=True)
class Stretch:
    """A rise or fall of a curve that fixed steps do not follow.

    Parameters
    ----------
    start, end : float
        Where it is, in s.
    counted : float
        Its integral as the steps see it, divided by the true one: 0 if they miss it.
    """

    start: float
    end: float
    counted: float


def solved_instants(step: Transient, *, inertia: bool = False) -> tuple[list[float], list[float]]:
    """Return the instants of a step with fixed steps, and how each of them weighs its end.

    The weight is that of the data at the end of the step, the rest being that at its start:
    1 for backward Euler and BDF2, 1/2 for Crank-Nicolson and for the fields with inertia.
    """
    times = list(step.span.times)
    if inertia:
        return times, [0.5] * (len(times) - 1)
    if step.scheme is not TimeScheme.CRANK_NICOLSON:
        return times, [1.0] * (len(times) - 1)
    started = min(STARTUP_STEPS, len(times) - 1)
    halves = [t for a, b in pairwise(times[: started + 1]) for t in (a, a + (b - a) / 2)]
    rest = times[started:]
    return [*halves, *rest], [1.0] * len(halves) + [0.5] * (len(rest) - 1)


def unseen_stretch(
    node: Node, curve: Curve, times: Sequence[float], weights: Sequence[float]
) -> Stretch | None:
    """Return the stretch of a curve that fixed steps follow worst, or ``None`` if they do.

    Around each bend that falls inside a step, windows of one, two and three steps are compared:
    in each, what the curve does beyond its values at both ends of the window (a pulse up or
    down) is integrated exactly and as the steps see it. A jump or a ramp between two instants
    is not beyond them: the step is late by a part of its length there, as with any data.

    Parameters
    ----------
    node, curve : Node, Curve
        From :func:`curves`.
    times, weights : sequence of float
        From :func:`solved_instants`.
    """
    span = curve.span
    last = len(times) - 1
    windows: set[tuple[int, int]] = set()
    for t in curve.knots[1:-1]:
        n = bisect_right(times, t) - 1
        if not 0 <= n < last:
            continue
        slack = SAME * (times[n + 1] - times[n])
        if t - times[n] <= slack or times[n + 1] - t <= slack:
            continue
        for steps in (1, 2, 3):
            windows.update((s, s + steps) for s in range(max(0, n - steps + 1), n + 1))
    known: dict[int, float] = {}
    tables: dict[int, tuple[list[float], list[float]]] = {}

    def at(index: int) -> float:
        if index not in known:
            known[index] = value_at(node, times[index], tables)
        return known[index]

    worst, found = 0.0, None
    for first, final in sorted(windows):
        if final > last:
            continue
        ends = (at(first), at(final))
        for sign, bound in ((1.0, max(ends)), (-1.0, min(ends))):
            area, height, start, end = _beyond(curve, times[first], times[final], sign, bound)
            if height <= NOTICEABLE * span:
                continue
            over = [max(sign * (at(i) - bound), 0.0) for i in range(first, final + 1)]
            seen = sum(
                (times[first + i + 1] - times[first + i])
                * (weights[first + i] * over[i + 1] + (1 - weights[first + i]) * over[i])
                for i in range(final - first)
            )
            error = abs(seen - area)
            if error > WRONG * max(seen, area) and error > worst * (1 + SAME):
                worst, found = error, Stretch(start, end, seen / area)
    return found


def _beyond(
    curve: Curve, start: float, end: float, sign: float, bound: float
) -> tuple[float, float, float, float]:
    """Integrate what a curve has beyond a bound: the area, the height, both ends."""
    area = height = 0.0
    first, final = end, start
    piece = max(bisect_right(curve.knots, start) - 1, 0)
    stop = bisect_left(curve.knots, end)
    for i in range(piece, min(stop, len(curve.after))):
        a, b = max(curve.knots[i], start), min(curve.knots[i + 1], end)
        low = sign * (curve._inside(i, a) - bound)
        high = sign * (curve._inside(i, b) - bound)
        if low <= 0 and high <= 0:
            continue
        if low * high < 0:  # only the part beyond the bound
            crossing = a + (b - a) * low / (low - high)
            a, b = (crossing, b) if high > 0 else (a, crossing)
            low, high = max(low, 0.0), max(high, 0.0)
        area += (low + high) / 2 * (b - a)
        height = max(height, low, high)
        first, final = min(first, a), max(final, b)
    return area, height, first, final


# ---------------------------------------------------------------- the model


@dataclass(frozen=True, slots=True)
class TimeValue:
    """A value of the model that reads the time.

    Parameters
    ----------
    where : str
        What it is, for messages (``"physics heat, boundary condition heat_flux: heat_flux"``).
    path : tuple of str or int
        Where it is in the model file.
    expression : Expression
        The value.
    """

    where: str
    path: tuple[str | int, ...]
    expression: Expression

    @property
    def kind(self) -> str:
        """``"table"`` or ``"expression"``."""
        return "expression" if self.expression.table is None else "table"


def time_values(model: SimulationModel, labels: Iterable[Identifier | str]) -> list[TimeValue]:
    """Return the values that read the time while a transient step solves some physics.

    Parameters of the physics, of its conditions and of its sources, the coefficients of a
    configurable physics, the properties of its materials, the rates of its state variables and
    the parameters of the couplings that write into it. Initial values are left out.
    """
    wanted = [model.physics_setup(label) for label in labels]
    found: dict[tuple[str | int, ...], TimeValue] = {}

    def add(where: str, path: tuple[str | int, ...], value: object) -> None:
        if isinstance(value, Expression) and {TIME, TABLE_TIME} & set(value.variables):
            found.setdefault(path, TimeValue(where, path, value))

    couplings = {
        str(c.label): c for setup in wanted for c in model.couplings_into(setup.label)
    }.values()
    for setup in wanted:
        base = ("physics", str(setup.label))
        for item in setup.varying_values:
            if item.path[0] != "initial":
                where = f"physics {setup.label}, {item.owner}: {item.name}"
                add(where, (*base, *item.path), item.value)
        if isinstance(setup.specification, ValuedSpecification):
            for at, name, value in setup.specification.equation_values():
                add(f"physics {setup.label}: {name}", (*base, *at), value)
        for state in model.state_variables_of(setup.label):
            if not state.origin:  # one of a source reads the source's own values
                key, definition = state.definition
                at = ("state_variables", str(state.name), key)
                add(f"state variable {state.name}: {key}", at, definition)
        read = [spec.name for spec in setup.interface.material_properties]
        read += [
            spec.name
            for coupling in couplings
            for slot in coupling.slots
            for spec in slot.role.material_properties
        ]
        for region in model.regions_of(setup):
            material = model.material_of(region)
            if material is None:
                continue
            for quantity in dict.fromkeys(read):
                if not material.has_property(quantity):
                    continue
                parts = scalar_parts(material.get_property(quantity).model)
                for number, part in enumerate(parts):
                    if isinstance(part, ExpressionModel):
                        at = model.property_path(region, quantity)
                        if len(parts) > 1:  # the principal values of a tensor
                            at = (*at, number)
                        add(f"material {material.id}: {quantity}", at, part.expression)
    for coupling in couplings:
        for parameter, value in coupling.parameters.items:
            at = ("couplings", str(coupling.label), str(parameter))
            add(f"coupling {coupling.label}: {parameter}", at, value)
    return list(found.values())


def with_stops(model: SimulationModel, step: Step, labels: Iterable[Identifier | str]) -> Step:
    """Return an adaptive step whose controller ends steps where the data of ``labels`` bend.

    Any other step, and one whose data have no bend in time, is returned as it is.
    """
    if not isinstance(step, Transient) or step.adaptive is None:
        return step
    start, end = step.span.start.si_value, step.span.end.si_value
    instants = {
        t
        for value in time_values(model, labels)
        for _, curve in curves(value.expression, start, end)
        for t in bends(curve).instants
    }
    if not instants:
        return step
    return replace(step, adaptive=replace(step.adaptive, land_on=tuple(sorted(instants))))


def time_findings(model: SimulationModel) -> tuple[Finding, ...]:
    """Say what the time steps of the model do not follow in its data (module docstring).

    Paths start at the root of the model file. A physics without a time derivative that is
    solved alone keeps nothing from one instant to the next, so its steps miss nothing.
    """
    found: dict[tuple[tuple[str | int, ...], str], Finding] = {}
    for study in model.studies:
        earlier: tuple[int, Transient, set[tuple[str | int, ...]]] | None = None
        for number, step in enumerate(study.steps, start=1):
            if not isinstance(step, Transient):
                continue
            where = f"study {study.name}, step {number}"
            read: list[TimeValue] = []
            for cluster in model.solve_order(step, model.solve_plan(study, step)):
                labels = [label for group in cluster for label in group]
                values = time_values(model, labels)
                read += values
                keeps = any(
                    not model.physics_setup(label).quasi_static or model.state_variables_of(label)
                    for label in labels
                )
                if values and keeps:
                    for value, message in _not_followed(model, step, labels, values):
                        finding = Finding(f"{where}: {message}", value.path, Severity.WARNING)
                        found.setdefault((value.path, message), finding)
            paths = {value.path for value in read}
            if earlier is not None and step.span.start.si_value < earlier[1].span.end.si_value:
                again = [value for value in read if value.path in earlier[2]]
                if again:
                    message = _restarted(where, step, earlier[0], earlier[1], again)
                    at = ("studies", str(study.name), "steps", number - 1)
                    found[at, message] = Finding(message, at, Severity.NOTE)
            earlier = (number, step, paths)
    return tuple(found.values())


def _not_followed(
    model: SimulationModel,
    step: Transient,
    labels: Sequence[Identifier],
    values: Sequence[TimeValue],
) -> Iterator[tuple[TimeValue, str]]:
    """Yield the values that the steps of some physics solved together do not follow."""
    setups = [model.physics_setup(label) for label in labels]
    alone = all(setup.quasi_static for setup in setups) and not model.solved_coupled(labels)
    adaptive = step.adaptive is not None and not alone  # it does not apply without a derivative
    inertia = all(setup.inertial or setup.quasi_static for setup in setups) and any(
        setup.inertial for setup in setups
    )
    start, end = step.span.start.si_value, step.span.end.si_value
    grid: tuple[list[float], list[float]] | None = None
    for value in values:
        parts = curves(value.expression, start, end)
        if not parts:
            continue
        if adaptive:
            left_out = max(bends(curve).left_out for _, curve in parts)
            if left_out > NOTICEABLE:
                yield (
                    value,
                    f"{value.where} bends more than {MOST_STOPS} times: the adaptive steps end at "
                    f"the {MOST_STOPS} instants that change it most, and between them it departs "
                    f"from a straight line by up to {left_out:.0%} of its range; set "
                    "adaptive.max_step to follow the rest",
                )
            continue
        if grid is None:
            grid = solved_instants(step, inertia=inertia)
        found = [s for node, curve in parts if (s := unseen_stretch(node, curve, *grid))]
        if not found:
            continue
        stretch = max(found, key=lambda s: abs(math.log(s.counted)) if s.counted else math.inf)
        effect = (
            f"counts it as {stretch.counted:.2g} times what it is"
            if stretch.counted
            else "does not see it"
        )
        remedy = "use a shorter step (a tenth of that stretch or less)"
        if not alone:
            remedy += f", or adaptive, whose steps end where the {value.kind} bends"
        yield (
            value,
            f"{value.where}: the time step of {step.span.step.si_value:g} s is too long for what "
            f"the {value.kind} does between {stretch.start:g} s and {stretch.end:g} s, and the "
            f"run {effect}; {remedy}",
        )


def _restarted(
    where: str, step: Transient, number: int, earlier: Transient, again: Sequence[TimeValue]
) -> str:
    """Say that the time went back between two transient steps that read the same data."""
    start, stopped = step.span.start.si_value, earlier.span.end.si_value
    listed = "; ".join(value.where for value in again[:3])
    more = f" and {len(again) - 3} more" if len(again) > 3 else ""
    length = step.span.duration
    return (
        f"{where}: its time starts at {start:g} s, although step {number} ended at {stopped:g} s, "
        f"so the data in time are read from {start:g} s again ({listed}{more}); to go on from "
        f"there, write span: start {stopped:g} s, end {stopped + length:g} s"
    )
