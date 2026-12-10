"""Physics-level parameters (ADR 0027 section 2): values given once per physics setup.

Tested with a toy physics: the core must not ship concrete physics.
"""

from __future__ import annotations

import pytest

from omphys.domain.expressions import Dependence, Expression
from omphys.domain.physics import (
    FieldVariable,
    ParameterKind,
    Parameters,
    ParameterSpec,
    PhysicsInterface,
    PhysicsSetup,
)
from omphys.domain.shared import (
    Identifier,
    InvariantViolationError,
    Quantity,
    UnitError,
    UnknownEntityError,
)

i = Identifier
q = Quantity.parse
FIELD = (FieldVariable(i("temperature"), "K"),)
REFERENCE = ParameterSpec(i("reference_temperature"), "K", description="Reference.")
RATE = ParameterSpec(
    i("rate"),
    "1/s",
    required=False,
    minimum=Quantity.of(0, "1/s"),
    default=Quantity.of(2, "1/s"),
)
SPEED = ParameterSpec(i("speed"), "m/s", required=False, varies_in=frozenset({Dependence.SPACE}))
TOY = PhysicsInterface(i("toy"), FIELD, parameters=(REFERENCE, RATE, SPEED))


def setup(**values: Quantity | Expression) -> PhysicsSetup:
    return PhysicsSetup(i("t"), TOY, parameters=Parameters.of(values))


def test_a_default_belongs_to_an_optional_parameter_and_meets_its_specification() -> None:
    assert RATE.default == Quantity.of(2, "1/s")
    with pytest.raises(InvariantViolationError, match="only an optional parameter takes"):
        ParameterSpec(i("rate"), "1/s", default=Quantity.of(2, "1/s"))
    with pytest.raises(InvariantViolationError, match="default: rate must be at least 0"):
        ParameterSpec(
            i("rate"),
            "1/s",
            required=False,
            minimum=Quantity.of(0, "1/s"),
            default=Quantity.of(-1, "1/s"),
        )
    with pytest.raises(UnitError, match="default: rate must have the dimension"):
        ParameterSpec(i("rate"), "1/s", required=False, default=Quantity.of(1, "m"))
    with pytest.raises(InvariantViolationError, match="takes no default"):
        ParameterSpec(
            i("zone"),
            "",
            required=False,
            kind=ParameterKind.IDENTIFIER,
            default=Quantity.dimensionless(1),
        )


def test_the_interface_finds_its_parameters_by_name() -> None:
    assert TOY.parameter("rate") is RATE
    assert TOY.parameter(i("reference_temperature")) is REFERENCE
    with pytest.raises(UnknownEntityError, match="no parameter 'mass' \\(parameters: "):
        TOY.parameter("mass")
    with pytest.raises(UnknownEntityError, match="parameters: none"):
        PhysicsInterface(i("bare"), FIELD).parameter("rate")
    with pytest.raises(InvariantViolationError, match="repeats parameters: rate"):
        PhysicsInterface(i("toy"), FIELD, parameters=(RATE, RATE))
    stored = ParameterSpec(i("c"), "J/K", required=False, needed_by_transient=True)
    with pytest.raises(InvariantViolationError, match="needed_by_transient is for material"):
        PhysicsInterface(i("toy"), FIELD, parameters=(stored,))


def test_a_setup_reads_the_value_given_else_the_default_else_none() -> None:
    given = setup(reference_temperature=q("37 degC"), rate=q("5 1/s"))
    reference = given.parameter("reference_temperature")
    assert isinstance(reference, Quantity)
    assert reference.si_value == pytest.approx(310.15)
    assert given.parameter("rate") == q("5 1/s")
    assert given.parameter("speed") is None
    defaulted = setup(reference_temperature=q("300 K"))
    assert defaulted.parameter("rate") == Quantity.of(2, "1/s")
    with pytest.raises(UnknownEntityError, match="no parameter 'mass'"):
        defaulted.parameter("mass")


def test_a_setup_checks_names_presence_units_bounds_and_expressions() -> None:
    with pytest.raises(InvariantViolationError, match="physics t, parameters: missing parameters"):
        setup()
    with pytest.raises(InvariantViolationError, match="unknown parameters mass"):
        setup(reference_temperature=q("300 K"), mass=q("1 kg"))
    with pytest.raises(UnitError, match="reference_temperature must have the dimension"):
        setup(reference_temperature=q("3 m"))
    with pytest.raises(InvariantViolationError, match="rate must be at least 0"):
        setup(reference_temperature=q("300 K"), rate=q("-1 1/s"))
    varying = setup(reference_temperature=q("300 K"), speed=Expression.parse("0.1[m/s]*x/1[m]"))
    assert isinstance(varying.parameter("speed"), Expression)
    with pytest.raises(Exception, match="does not take expressions"):
        setup(reference_temperature=Expression.parse("300[K] + 1[K/s]*t"))


def test_parameters_are_values_of_the_setup_for_the_model_checks() -> None:
    varying = setup(reference_temperature=q("300 K"), speed=Expression.parse("0.1[m/s]*x/1[m]"))
    paths = [v.path for v in varying.values()]
    assert ("parameters", "reference_temperature") in paths
    assert [v.path for v in varying.varying_values] == [("parameters", "speed")]
    assert varying.varying_values[0].owner == "physics parameter"
