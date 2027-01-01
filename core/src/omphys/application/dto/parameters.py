"""Model parameters and sweeps in the document (ADR 0031): resolve them before the schema.

:func:`resolve_parameters` reads the ``parameters`` block, applies overrides
(a point of a sweep, or ``--set``), and returns a copy of the parsed document
in which

- every value written ``$name`` or ``$(expression)`` is replaced by the value
  (``"0.1 m"``; a number when dimensionless), and
- every ``{expression: "..."}`` (and a ``verification.solution`` or a state
  variable's ``rate`` written as text) has the parameter names replaced by
  literals (``(0.1[m])``),

so the rest of the pipeline (schema, conversion, geometry adapters, modules)
sees ordinary constants. The ``sweep`` block is read here too. Nothing in the
document changes shape, so lines found by the reader still apply.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError

from omphys.application.dto.convert import Problem, quantity
from omphys.application.dto.keys import described_errors
from omphys.application.dto.schema import RangeDoc, SweepDoc
from omphys.application.ports.documents import Location
from omphys.domain.shared import DomainError, Quantity, angle_power
from omphys.domain.sweep import (
    REFERENCE,
    Combination,
    ModelParameter,
    Sweep,
    SweepAxis,
    angle_of,
    check_against,
    check_parameter_name,
    evaluate,
    quantity_text,
    radians_of,
    substitute,
)

PARAMETERS_KEY = "parameters"
SWEEP_KEY = "sweep"
EXPRESSION_KEY = "expression"
STATES_KEY = "state_variables"
STATE_EXPRESSIONS = ("rate", "maximum")
"""Keys of a state variable (ADR 0042, 0068) that are expressions written as plain text."""
EVENTS_KEY = "events"
FEATURE_ANGLE: Location = ("geometry", "source", "feature_angle")
"""The one angle that a bare number may give, in degrees; any other needs its unit."""
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


@dataclass(frozen=True, slots=True)
class Resolution:
    """Outcome of :func:`resolve_parameters`.

    Parameters
    ----------
    data : Any
        The document with every parameter reference replaced; the input
        itself when there are problems.
    parameters : tuple of ModelParameter
        The parameters with the values used (overrides applied), in order.
    declared : tuple of ModelParameter
        The parameters as the file declares them (no overrides).
    sweep : Sweep or None
        The ``sweep`` block, when there is one.
    problems : tuple of Problem
        Every problem, located in the document.
    angular : mapping of Location to (Location, float)
        The calculated values that are an angle over a time: where each one is written (there, or
        in the sweep of the parameter it uses) and its size in rad/s. The document has them in
        1/s, as it drops the angle, but they are no frequency in Hz.
    """

    data: Any
    parameters: tuple[ModelParameter, ...] = ()
    declared: tuple[ModelParameter, ...] = ()
    sweep: Sweep | None = None
    problems: tuple[Problem, ...] = field(default_factory=tuple)
    angular: Mapping[Location, tuple[Location, float]] = field(default_factory=dict)

    @property
    def values(self) -> dict[str, Quantity]:
        """The parameter values used, by name."""
        return {p.name: p.value for p in self.parameters}


def parameter_value(
    raw: Any, known: Mapping[str, Quantity], *, difference: bool = False
) -> Quantity:
    """Read a value that may refer to parameters: ``$name``, ``$(expression)`` or a constant.

    Raises
    ------
    DomainError
        If the value is malformed, refers to an unknown parameter or has bad units.
    """
    if isinstance(raw, str) and raw.lstrip().startswith("$"):
        return _reference(raw, known)
    if difference and isinstance(raw, str):
        return Quantity.parse(raw, difference=True)
    return quantity(raw)


def declared_values(data: Mapping[str, Any]) -> dict[str, Quantity]:
    """Return the values of the ``parameters`` of a parsed document that can be read, by name."""
    raw = data.get(PARAMETERS_KEY)
    declared = _read_parameters(dict(raw), {})[0] if isinstance(raw, Mapping) else []
    return {p.name: p.value for p in declared}


def resolve_parameters(data: Any, overrides: Mapping[str, Quantity] | None = None) -> Resolution:
    """Resolve the parameters of a parsed model document.

    Parameters
    ----------
    data : Any
        The parsed document (mappings, lists, strings and numbers).
    overrides : mapping of str to Quantity, optional
        Values that replace those of the file (a sweep point, ``--set``); each
        must name a declared parameter and have its dimension. A parameter
        defined from others (``$(...)``) is computed from the overridden ones.

    Returns
    -------
    Resolution
        The resolved document, the parameters, the sweep and the problems.
    """
    overrides = dict(overrides or {})
    if not isinstance(data, dict):
        return Resolution(data)
    raw = data.get(PARAMETERS_KEY, {})
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        problem = Problem("parameters must be a mapping of names to values", (PARAMETERS_KEY,))
        return Resolution(data, problems=(problem,))
    declared, used, problems = _read_parameters(raw, overrides)
    sweep, sweep_problems = _read_sweep(data.get(SWEEP_KEY), declared)
    problems.extend(sweep_problems)
    if problems:
        return Resolution(data, problems=tuple(problems))
    values = {p.name: p.value for p in used}
    resolved = {
        key: value
        if key in (PARAMETERS_KEY, SWEEP_KEY)
        else _walk(value, (key,), values, problems)
        for key, value in data.items()
    }
    problems.extend(_radians_for_degrees(data, raw, values, resolved))
    if used:
        resolved[PARAMETERS_KEY] = {p.name: quantity_text(p.value) for p in used}
    if problems:
        return Resolution(data, problems=tuple(problems))
    angles = _angles(raw, values)
    places = {k: v for k, v in data.items() if k not in (PARAMETERS_KEY, SWEEP_KEY)}
    angular = {
        place: (place, value.si_value) for place, value in _angular(places, (), values, angles)
    }
    swept = data[SWEEP_KEY].get(PARAMETERS_KEY) or {} if sweep is not None else {}
    for name, given in swept.items():
        wrong = next(_angular(given, (SWEEP_KEY, PARAMETERS_KEY, name), values, angles), None)
        if wrong is None:
            continue
        for place, _ in _angular(places, (), values, {**angles, name: 1.0}):
            angular.setdefault(place, (wrong[0], wrong[1].si_value))
    return Resolution(resolved, tuple(used), tuple(declared), sweep, angular=angular)


def _at(data: Any, location: Location) -> Any:
    """Return what a document has at a place, ``None`` when it has nothing."""
    for key in location:
        data = data.get(key) if isinstance(data, dict) else None
    return data


def _radians_for_degrees(
    data: Any, raw: Mapping[Any, Any], values: Mapping[str, Quantity], resolved: Any
) -> Iterator[Problem]:
    """Refuse a calculated number that is in radians, as ``$(pi/4)``, where degrees are read."""
    text = _at(data, FEATURE_ANGLE)
    if not isinstance(text, str) or isinstance(_at(resolved, FEATURE_ANGLE), str):
        return  # a plain number, or a value with its unit
    radians: dict[str, float] = {}
    for name, given in (*raw.items(), ("", text)):
        found = REFERENCE.match(given) if isinstance(given, str) else None
        if found is None:
            radians[str(name)] = angle_power(values[str(name)].si_unit)
        elif found["name"] is not None:
            radians[str(name)] = radians[found["name"]]
        else:
            radians[str(name)] = radians_of(found["expression"], values, radians)
    if radians[""]:
        msg = (
            f"{text} is a number in radians, and one without a unit is read in degrees here: "
            "give the angle its unit, as in 40 deg or $(2*20[deg])"
        )
        yield Problem(msg, FEATURE_ANGLE)


def _angles(raw: Mapping[Any, Any], values: Mapping[str, Quantity]) -> dict[str, float]:
    """Return the power of the angle in each parameter, in order: 1 for one in rpm."""
    angles: dict[str, float] = {}
    for name, text in raw.items():
        found = REFERENCE.match(text) if isinstance(text, str) else None
        angles[str(name)] = (
            angle_power(values[str(name)].si_unit)
            if found is None
            else _angle_in(found, values, angles)
        )
    return angles


def _angle_in(
    found: re.Match[str], values: Mapping[str, Quantity], angles: Mapping[str, float]
) -> float:
    if found["name"] is not None:
        return angles[found["name"]]
    return angle_of(found["expression"], values, angles)


def _angular(
    item: Any, location: Location, values: Mapping[str, Quantity], angles: Mapping[str, float]
) -> Iterator[tuple[Location, Quantity]]:
    """Give the references that are an angle over a time, and lost the angle on the way."""
    if isinstance(item, dict):
        for key, inside in item.items():
            yield from _angular(inside, (*location, key), values, angles)
    elif isinstance(item, list):
        for i, inside in enumerate(item):
            yield from _angular(inside, (*location, i), values, angles)
    elif isinstance(item, str) and (found := REFERENCE.match(item)) is not None:
        try:
            value = _reference(item, values)
        except DomainError:
            return  # the text of an expression, which is not a reference and has its own check
        if value.si_unit == "1/s" and _angle_in(found, values, angles) == 1:
            yield location, value


def _read_parameters(
    raw: dict[Any, Any], overrides: dict[str, Quantity]
) -> tuple[list[ModelParameter], list[ModelParameter], list[Problem]]:
    """Return the declared and used values of every parameter, in order, and the problems."""
    problems: list[Problem] = []
    declared: dict[str, Quantity] = {}
    used: dict[str, Quantity] = {}
    broken: set[str] = set()
    for name, text in raw.items():
        location: Location = (PARAMETERS_KEY, str(name))
        reference = isinstance(text, str) and text.lstrip().startswith("$")
        if reference and broken & set(_NAME.findall(text)):
            broken.add(str(name))  # built on a parameter already reported
            continue
        try:
            check_parameter_name(str(name))
            value = parameter_value(text, declared)
            used_value = parameter_value(text, used) if name not in overrides else overrides[name]
        except DomainError as error:
            problems.append(Problem.of(error, location))
            broken.add(str(name))
            continue
        if used_value.si_unit != value.si_unit:
            msg = (
                f"parameter {name} is declared in {value.dimension}, but is given a value in "
                f"{used_value.dimension} ({used_value})"
            )
            problems.append(Problem(msg, location))
            used_value = value  # go on with the declared value, so nothing else is reported
        declared[str(name)] = value
        used[str(name)] = used_value
    for name in overrides:
        if name not in raw:
            known = ", ".join(map(str, raw)) or "none"
            msg = f"no parameter {name!r} to set; parameters: {known}"
            problems.append(Problem(msg, (PARAMETERS_KEY,)))
    return (
        [ModelParameter(n, v) for n, v in declared.items()],
        [ModelParameter(n, v) for n, v in used.items()],
        problems,
    )


def _read_sweep(raw: Any, declared: list[ModelParameter]) -> tuple[Sweep | None, list[Problem]]:
    """Read the sweep block, checked against the declared parameters."""
    if raw is None:
        return None, []
    try:
        doc = SweepDoc.model_validate(raw)
    except ValidationError as error:
        return None, [
            Problem(message, (SWEEP_KEY, *location))
            for location, message in described_errors(error.errors(), SweepDoc)
        ]
    known = {p.name: p.value for p in declared}
    axes = []
    problems = []
    for name, values in doc.parameters.items():
        location: Location = (SWEEP_KEY, PARAMETERS_KEY, name)
        try:
            axes.append(_axis(name, values, known))
        except DomainError as error:
            problems.append(Problem.of(error, location))
    if problems:
        return None, problems
    try:
        sweep = Sweep(tuple(axes), Combination(doc.combine), tuple(doc.results))
        check_against(sweep, known)
    except DomainError as error:
        return None, [Problem.of(error, (SWEEP_KEY,))]
    return sweep, []


def _axis(name: str, values: list[Any] | RangeDoc, known: Mapping[str, Quantity]) -> SweepAxis:
    """One swept parameter's values: a list or a range."""
    if isinstance(values, list):
        return SweepAxis(name, tuple(parameter_value(v, known) for v in values))
    start = parameter_value(values.start, known)
    stop = parameter_value(values.stop, known)
    if values.num is not None:
        return SweepAxis.linspace(name, start, stop, values.num, log=values.scale == "log")
    assert values.step is not None  # the schema asks for num or step
    step = parameter_value(values.step, known, difference=True)
    return SweepAxis.stepped(name, start, stop, step)


def _reference(text: str, values: Mapping[str, Quantity]) -> Quantity:
    """Value of ``$name`` or ``$(expression)``."""
    match = REFERENCE.match(text)
    if match is None:
        msg = (
            f"cannot read {text!r}: a parameter is written $name or $(expression), "
            "e.g. $L or $(L/10), as the whole value"
        )
        raise DomainError(msg)
    name = match["name"]
    if name is not None:
        if name not in values:
            known = ", ".join(values) or "none"
            msg = f"unknown parameter {name!r}; parameters: {known}"
            raise DomainError(msg)
        return values[name]
    return evaluate(match["expression"], values)


def _is_property(location: Location) -> bool:
    """Whether a block is a property of a material."""
    return len(location) == 4 and location[0] == "materials" and location[2] == "properties"


def _is_expression(text: str) -> bool:
    """Whether what a law is given (ADR 0068) is an expression, not a value or a reference."""
    if text.lstrip().startswith("$"):
        return False
    try:
        Quantity.parse(text)
    except DomainError:
        return True
    return False


def _walk(
    value: Any, location: Location, values: Mapping[str, Quantity], problems: list[Problem]
) -> Any:
    """Return a copy of ``value`` with every parameter reference replaced."""
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            where = (*location, key)
            if isinstance(item, str) and (
                key == EXPRESSION_KEY
                or (location == ("verification",) and key == "solution")
                or (len(location) == 2 and location[0] == STATES_KEY and key in STATE_EXPRESSIONS)
                or (len(location) == 2 and location[0] == EVENTS_KEY and key == "value")
                or (_is_property(location) and "model" in value and _is_expression(item))
            ):
                out[key] = _expression(item, where, values, problems)
            else:
                out[key] = _walk(item, where, values, problems)
        return out
    if isinstance(value, list):
        return [_walk(item, (*location, i), values, problems) for i, item in enumerate(value)]
    if isinstance(value, str) and value.lstrip().startswith("$"):
        try:
            return quantity_text(_reference(value, values))
        except DomainError as error:
            problems.append(Problem.of(error, location))
            return value
    return value


def _expression(
    text: str, location: Location, values: Mapping[str, Quantity], problems: list[Problem]
) -> str:
    """Return an expression with the parameter names replaced by their values."""
    if not values:
        return text
    try:
        return substitute(text, values)
    except DomainError as error:
        problems.append(Problem.of(error, location))
        return text
