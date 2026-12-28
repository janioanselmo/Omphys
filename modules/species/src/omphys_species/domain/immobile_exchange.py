r"""Exchange of a diluted species with an immobile form of it, held at every point (ADR 0061).

The source ``immobile_exchange`` gives the medium a finite number of places where the species
stays: traps, adsorption sites, binding sites. With :math:`c` the concentration of the species
and :math:`c_t` that of its immobile form, both in mol per m³ of medium,

.. math::

    \frac{\partial c_t}{\partial t} = r = k \, c^+ (n - c_t) - p \, c_t,
    \qquad c^+ = \max(c, 0),

and the species loses :math:`r`. :math:`n` is the capacity (mol/m³), :math:`k` the capture
constant (m³/(mol·s)) and :math:`p` the release constant (1/s). In a stationary step
:math:`r = 0`, so the source leaves the species' equation and

.. math::

    c_t = \frac{k c^+ n}{k c^+ + p}

(the value the point had where :math:`k c^+ = p = 0`). :math:`c_t` is a state variable
(ADR 0042) the source brings (:class:`~omphys.domain.physics.SourceState`).
"""

from __future__ import annotations

from collections.abc import Iterable

from omphys.domain.expressions import (
    Binary,
    Conditional,
    Dependence,
    Expression,
    Literal,
    Node,
    Variable,
)
from omphys.domain.geometry import Space
from omphys.domain.physics import (
    Finding,
    ParameterKind,
    ParameterSpec,
    PhysicsSetup,
    Source,
    SourceState,
    SourceType,
    StateLaw,
)
from omphys.domain.physics.parameters import ParameterValue
from omphys.domain.shared import Identifier, Quantity

IMMOBILE_EXCHANGE = Identifier("immobile_exchange")
"""Name of the source type."""
UNIT = "mol/m**3"
ANYWHERE = frozenset({Dependence.SPACE, Dependence.TIME, Dependence.FIELD})


def _node(value: ParameterValue) -> Node:
    if isinstance(value, Expression):
        return value.root
    return Literal(value.si_value, value.dimension, 0, 0)


def _binary(left: Node, operator: str, right: Node) -> Binary:
    return Binary(operator, left, right, 0, 0, 0)


def _law(source: Source, field: str, name: str) -> StateLaw:
    """Return the equation of the immobile concentration ``name`` of a source."""
    p = source.parameters
    n, k, release = (
        _node(p.value(key)) for key in ("capacity", "capture_constant", "release_constant")
    )
    zero = Literal(0.0, Quantity.of(0, UNIT).dimension, 0, 0)
    mobile, held = Variable(field, 0, 0), Variable(name, 0, 0)
    # not max(c, 0), whose derivative vanishes at c = 0, where an empty medium starts
    positive = Conditional(_binary(mobile, "<", zero), zero, mobile, 0, 0)
    capture = _binary(k, "*", positive)
    taken = _binary(capture, "*", _binary(n, "-", held))
    rate = _binary(taken, "-", _binary(release, "*", held))
    total = _binary(capture, "+", release)
    none = Literal(0.0, Quantity.of(0, "1/s").dimension, 0, 0)
    balance = _binary(_binary(capture, "*", n), "/", total)
    steady = Conditional(_binary(total, ">", none), balance, held, 0, 0)
    initial = (
        p.value("initial_concentration")
        if "initial_concentration" in p
        else Quantity.of(0, "mol/m**3")
    )
    return StateLaw(
        Expression(rate, f"k*{field}*(n - {name}) - p*{name}"),
        initial,
        Expression(steady, f"k*{field}*n/(k*{field} + p)"),
    )


def _spec(name: str, unit: str, description: str, **kw: object) -> ParameterSpec:
    return ParameterSpec(Identifier(name), unit, description=description, **kw)  # type: ignore[arg-type]


IMMOBILE_EXCHANGE_SOURCE = SourceType(
    IMMOBILE_EXCHANGE,
    (
        _spec(
            "capacity",
            UNIT,
            "Capacity n: the largest immobile concentration (places per volume).",
            minimum=Quantity.of(0, UNIT),
            varies_in=ANYWHERE,
        ),
        _spec(
            "capture_constant",
            "m**3/(mol*s)",
            "Capture constant k: the species is held at k c (n - c_t).",
            minimum=Quantity.of(0, "m**3/(mol*s)"),
            varies_in=ANYWHERE,
        ),
        _spec(
            "release_constant",
            "1/s",
            "Release constant p: the immobile species is given back at p c_t (0: never).",
            minimum=Quantity.of(0, "1/s"),
            varies_in=ANYWHERE,
        ),
        _spec(
            "initial_concentration",
            UNIT,
            "Immobile concentration c_t at the start; 0 when not given.",
            required=False,
            minimum=Quantity.of(0, UNIT),
            varies_in=frozenset({Dependence.SPACE}),
        ),
        _spec(
            "field",
            "",
            "Name of the immobile concentration in expressions and results; the species' "
            "field followed by _immobile when not given.",
            required=False,
            kind=ParameterKind.IDENTIFIER,
        ),
    ),
    description=(
        "Reversible exchange with an immobile form of the species of finite capacity (traps, "
        "sorption sites): k c (n - c_t) - p c_t leaves the species and stays at the point. In "
        "a stationary step it is at equilibrium."
    ),
    state=SourceState(Identifier("field"), "immobile", UNIT, _law),
    title="Exchange with an immobile form",
    synonyms=("sorption", "adsorption", "binding", "trap"),
)


def immobile_exchange_rules(setup: PhysicsSetup, space: Space) -> Iterable[Finding]:
    """Report an exchange that starts over its capacity or whose values read an immobile one."""
    held = {str(state.name) for state in setup.source_states()}
    for index, source in enumerate(setup.sources):
        if source.type != IMMOBILE_EXCHANGE:
            continue
        p = source.parameters
        for name, value in p.varying:
            if read := sorted(held & set(value.fields)):
                yield Finding(
                    f"source {source.type}: {name} reads {', '.join(read)}; the values of an "
                    "exchange may not depend on an immobile concentration of the same species",
                    ("sources", index, str(name)),
                )
        if "initial_concentration" not in p:
            continue
        initial, capacity = p.value("initial_concentration"), p.value("capacity")
        if (
            isinstance(initial, Quantity)
            and isinstance(capacity, Quantity)
            and initial.si_value > capacity.si_value
        ):
            yield Finding(
                f"source {source.type}: initial_concentration ({initial}) is greater than "
                f"capacity ({capacity})",
                ("sources", index, "initial_concentration"),
            )
