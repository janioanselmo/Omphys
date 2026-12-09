"""Tests for the coupling domain (ADR 0018): roles, interfaces, setups, groups and settings."""

import pytest

from omphys.domain.coupling import (
    CouplingInterface,
    CouplingRole,
    CouplingSetup,
    RoleField,
    coupled_groups,
)
from omphys.domain.physics import FieldVariable, Parameters, ParameterSpec
from omphys.domain.shared import Identifier, InvariantViolationError, Quantity
from omphys.domain.study import (
    CouplingAcceleration,
    CouplingSettings,
    CouplingStrategy,
    Stationary,
    Study,
)


def i(name: str) -> Identifier:
    return Identifier(name)


ELECTRIC = CouplingRole(
    i("electric"),
    (FieldVariable(i("electric_potential"), "V"),),
    material_properties=(ParameterSpec(i("electrical_conductivity"), "S/m"),),
)
HEAT = CouplingRole(i("heat"), (FieldVariable(i("temperature"), "K"),), residual_unit="W/m^3")
JOULE = CouplingInterface(
    i("joule_heating"),
    (ELECTRIC, HEAT),
    writes=(i("heat"),),
    reads=(RoleField(i("electric"), i("electric_potential")),),
)


def setup(**bindings: str) -> CouplingSetup:
    return CouplingSetup(
        i("joule"), JOULE, tuple((i(role), i(label)) for role, label in bindings.items())
    )


# ------------------------------------------------------------------ roles


def test_role_field_lookup() -> None:
    assert HEAT.field("temperature").unit == "K"
    with pytest.raises(InvariantViolationError, match="has no field 'pressure'"):
        HEAT.field("pressure")


def test_role_needs_a_field() -> None:
    with pytest.raises(InvariantViolationError, match="needs at least one field"):
        CouplingRole(i("empty"), ())


def test_role_rejects_repeated_fields() -> None:
    t = FieldVariable(i("temperature"), "K")
    with pytest.raises(InvariantViolationError, match="repeats fields: temperature"):
        CouplingRole(i("heat"), (t, t))


# ------------------------------------------------------------- interfaces


def test_interface_role_lookup_and_text() -> None:
    assert JOULE.role("heat") is HEAT
    assert str(JOULE.reads[0]) == "electric.electric_potential"
    with pytest.raises(InvariantViolationError, match="has no role 'solid'"):
        JOULE.role("solid")


def test_written_role_declares_its_residual_unit() -> None:
    with pytest.raises(InvariantViolationError, match="must declare"):
        CouplingInterface(i("bad"), (ELECTRIC, HEAT), writes=(i("electric"),))


def test_interface_writes_somewhere() -> None:
    with pytest.raises(InvariantViolationError, match="must write into at least one role"):
        CouplingInterface(i("bad"), (ELECTRIC, HEAT), writes=())


# ------------------------------------------------------------------ setups


def test_setup_binds_each_role_once() -> None:
    joule = setup(electric="current", heat="thermal")
    assert joule.physics_of("heat") == i("thermal")
    assert set(joule.physics) == {i("current"), i("thermal")}


@pytest.mark.parametrize(
    ("bindings", "message"),
    [
        ({"electric": "a"}, "role heat is not bound"),
        ({"electric": "a", "heat": "b", "solid": "c"}, "has no role solid"),
        ({"electric": "a", "heat": "a"}, "binds physics a to more than one role"),
    ],
)
def test_setup_rejects_bad_bindings(bindings: dict[str, str], message: str) -> None:
    with pytest.raises(InvariantViolationError, match=message):
        setup(**bindings)


def test_setup_rejects_unknown_parameters() -> None:
    with pytest.raises(InvariantViolationError):
        CouplingSetup(
            i("joule"),
            JOULE,
            ((i("electric"), i("a")), (i("heat"), i("b"))),
            parameters=Parameters.of({"factor": Quantity.of(2, "")}),
        )


# ------------------------------------------------------------------- graph


def test_groups_are_strongly_connected_and_ordered() -> None:
    # a and b read each other (one group), c reads b; ties follow the order given, so d
    # (free) comes first and c waits for its group.
    needs = {"a": {"b"}, "b": {"a"}, "c": {"b"}}
    assert coupled_groups(["c", "d", "a", "b"], needs) == (("d",), ("a", "b"), ("c",))


def test_one_way_chain_is_ordered_upstream_first() -> None:
    assert coupled_groups(["heat", "electric"], {"heat": {"electric"}}) == (
        ("electric",),
        ("heat",),
    )


def test_needs_outside_the_nodes_are_ignored() -> None:
    assert coupled_groups(["a"], {"a": {"held"}}) == (("a",),)


# ---------------------------------------------------------------- settings


def test_coupling_settings_defaults_and_limits() -> None:
    settings = CouplingSettings()
    assert (settings.tolerance, settings.max_iterations, settings.relaxation) == (1e-6, 30, 1.0)
    with pytest.raises(InvariantViolationError):
        CouplingSettings(tolerance=0.0)
    with pytest.raises(InvariantViolationError):
        CouplingSettings(max_iterations=0)
    with pytest.raises(InvariantViolationError):
        CouplingSettings(relaxation=1.5)


def test_coupling_acceleration_defaults_and_limits() -> None:
    settings = CouplingSettings()
    assert (settings.acceleration, settings.history) == (CouplingAcceleration.NONE, 5)
    anderson = CouplingSettings(acceleration=CouplingAcceleration.ANDERSON, history=2)
    assert anderson.history == 2
    with pytest.raises(InvariantViolationError):
        CouplingSettings(history=0)
    with pytest.raises(InvariantViolationError):
        CouplingSettings(history=2.0)  # type: ignore[arg-type]


def test_step_strategy_overrides_the_study() -> None:
    step = Stationary(coupling_strategy=CouplingStrategy.SEGREGATED)
    study = Study(i("main"), (step, Stationary()), coupling_strategy=CouplingStrategy.MONOLITHIC)
    assert study.strategy_of(step) is CouplingStrategy.SEGREGATED
    assert study.strategy_of(study.steps[1]) is CouplingStrategy.MONOLITHIC
