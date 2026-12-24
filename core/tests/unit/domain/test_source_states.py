"""Sources that bring a state variable to their physics (ADR 0061)."""

from dataclasses import replace

import pytest

from omphys.domain.expressions import Binary, Expression, Table, Variable
from omphys.domain.physics import (
    FieldVariable,
    ParameterKind,
    ParameterSpec,
    PhysicsInterface,
    PhysicsSetup,
    Source,
    SourceState,
    SourceType,
    StateCoupling,
    StateLaw,
)
from omphys.domain.physics.parameters import Parameters
from omphys.domain.shared import Identifier, InvariantViolationError, Quantity

NAME = ParameterSpec(Identifier("field"), "", required=False, kind=ParameterKind.IDENTIFIER)
STATE = SourceState(
    Identifier("field"),
    "held",
    "K",
    lambda source, field, name: StateLaw(
        Expression.parse(f"({field} - {name})/1[s]"),
        Quantity.of(0, "K"),
        Expression.parse(field),
    ),
)
HOLD = SourceType(Identifier("hold"), (NAME,), state=STATE)
PHYSICS = PhysicsInterface(
    Identifier("p"), (FieldVariable(Identifier("u"), "K"),), source_types=(HOLD,)
)


def _setup(*sources: Source) -> PhysicsSetup:
    return PhysicsSetup(Identifier("one"), PHYSICS, sources=sources)


def test_each_source_brings_its_variable() -> None:
    named = Parameters.of({"field": Identifier("kept")})
    setup = _setup(
        Source(Identifier("hold")), Source(Identifier("hold"), (Identifier("a"),), named)
    )
    first, second = setup.source_states()
    assert (str(first.name), str(second.name)) == ("u_held", "kept")
    assert (first.regions, second.regions) == ((), (Identifier("a"),))
    assert first.coupling is StateCoupling.IMPLICIT
    assert second.origin == ("physics", "one", "sources", 1)
    assert str(second.rate) == "(u - kept)/1[s]" and str(second.steady) == "u"


def test_no_variable_without_such_a_source() -> None:
    assert _setup().source_states() == ()


@pytest.mark.parametrize(
    "parameters",
    [(), (replace(NAME, required=True),), (ParameterSpec(Identifier("field"), "K"),)],
)
def test_the_name_must_be_an_optional_identifier(parameters: tuple[ParameterSpec, ...]) -> None:
    with pytest.raises(InvariantViolationError, match="optional identifier parameter"):
        SourceType(Identifier("hold"), parameters, state=STATE)


def test_a_table_inside_an_expression_is_a_variable_of_it() -> None:
    values = (Quantity.of(1, "K"), Quantity.of(2, "K"))
    table = Table("time", (Quantity.of(0, "s"), Quantity.of(1, "s")), values)
    built = Expression(Binary("+", table, Variable("u", 0, 0), 0, 0, 0))
    assert built.variables == ("time", "u")
