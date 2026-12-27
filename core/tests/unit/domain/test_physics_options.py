"""Physics options (ADR 0034): a choice among named alternatives, made once per setup.

Tested with a toy physics: the core must not ship concrete physics.
"""

from __future__ import annotations

import pytest

from omphys.domain.physics import (
    FieldVariable,
    ParameterSpec,
    PhysicsInterface,
    PhysicsOption,
    PhysicsSetup,
)
from omphys.domain.shared import Identifier, InvariantViolationError, UnknownEntityError

i = Identifier
LAW = PhysicsOption(i("law"), ("plain", "fancy"), "plain", description="Which law.")
TOY = PhysicsInterface(i("toy"), (FieldVariable(i("temperature"), "K"),), options=(LAW,))


def test_an_option_needs_valid_choices_and_a_default_among_them() -> None:
    assert LAW.choices == ("plain", "fancy")
    LAW.check("fancy")
    with pytest.raises(InvariantViolationError, match="at least one choice"):
        PhysicsOption(i("law"), (), "plain")
    with pytest.raises(InvariantViolationError, match="lowercase names, got Fancy"):
        PhysicsOption(i("law"), ("plain", "Fancy"), "plain")
    with pytest.raises(InvariantViolationError, match="repeats a choice"):
        PhysicsOption(i("law"), ("plain", "plain"), "plain")
    with pytest.raises(InvariantViolationError, match="default odd is not one of plain, fancy"):
        PhysicsOption(i("law"), ("plain", "fancy"), "odd")
    with pytest.raises(InvariantViolationError, match="toy: option law is 'odd'; choose one of"):
        LAW.check("odd", context="toy")


def test_the_interface_finds_its_options_by_name() -> None:
    assert TOY.option("law") is LAW
    assert TOY.option(i("law")) is LAW
    with pytest.raises(UnknownEntityError, match="has no option mode \\(options: law\\)"):
        TOY.option("mode")
    bare = PhysicsInterface(i("bare"), (FieldVariable(i("temperature"), "K"),))
    with pytest.raises(UnknownEntityError, match="options: none"):
        bare.option("law")
    with pytest.raises(InvariantViolationError, match="repeats options: law"):
        PhysicsInterface(i("toy"), (FieldVariable(i("temperature"), "K"),), options=(LAW, LAW))


def test_a_setup_takes_the_choice_or_the_default() -> None:
    assert PhysicsSetup(i("t"), TOY).option("law") == "plain"
    assert PhysicsSetup(i("t"), TOY, options=((i("law"), "fancy"),)).option("law") == "fancy"


def test_a_setup_refuses_unknown_options_bad_choices_and_repeats() -> None:
    with pytest.raises(UnknownEntityError, match="has no option mode"):
        PhysicsSetup(i("t"), TOY, options=((i("mode"), "plain"),))
    with pytest.raises(InvariantViolationError, match="physics t: option law is 'odd'"):
        PhysicsSetup(i("t"), TOY, options=((i("law"), "odd"),))
    with pytest.raises(InvariantViolationError, match="gives options more than once: law"):
        PhysicsSetup(i("t"), TOY, options=((i("law"), "plain"), (i("law"), "fancy")))


FORMULATION = PhysicsOption(
    i("formulation"), ("static", "timed"), "static", time_dependent=("timed",)
)


def test_a_time_dependent_choice_must_be_a_choice() -> None:
    assert FORMULATION.time_dependent == ("timed",)
    with pytest.raises(InvariantViolationError, match="time_dependent choices odd are not"):
        PhysicsOption(i("law"), ("plain", "fancy"), "plain", time_dependent=("odd",))


def test_a_mixed_choice_must_be_a_choice() -> None:
    with pytest.raises(InvariantViolationError, match="mixed choices odd are not"):
        PhysicsOption(i("law"), ("plain", "fancy"), "plain", mixed=("odd",))


def test_a_not_adaptive_choice_must_be_a_choice() -> None:
    with pytest.raises(InvariantViolationError, match="not_adaptive choices odd are not"):
        PhysicsOption(i("law"), ("plain", "fancy"), "plain", not_adaptive=("odd",))
    with pytest.raises(InvariantViolationError, match="not_adaptive_transient choices odd are"):
        PhysicsOption(i("law"), ("plain", "fancy"), "plain", not_adaptive_transient=("odd",))


def test_a_time_dependent_choice_gives_a_quasi_static_physics_a_time_derivative() -> None:
    stored = ParameterSpec(i("capacity"), "J/K", required=False, needed_by_transient=True)
    field = (FieldVariable(i("temperature"), "K"),)
    with pytest.raises(InvariantViolationError, match="is quasi-static, so no property"):
        PhysicsInterface(i("toy"), field, material_properties=(stored,), quasi_static=True)
    timed = PhysicsInterface(
        i("toy"),
        field,
        material_properties=(stored,),
        quasi_static=True,
        options=(FORMULATION,),
    )
    assert PhysicsSetup(i("t"), timed).quasi_static
    chosen = PhysicsSetup(i("t"), timed, options=((i("formulation"), "timed"),))
    assert not chosen.quasi_static
    plain = PhysicsInterface(i("toy"), field, options=(FORMULATION,))  # not quasi-static
    assert not PhysicsSetup(i("t"), plain).quasi_static
