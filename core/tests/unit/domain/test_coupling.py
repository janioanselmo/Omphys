"""Tests for the coupling domain (ADR 0018): roles, interfaces, setups, groups and settings."""

from typing import Any

import pytest

from omphys.domain.coupling import (
    CouplingData,
    CouplingDataFile,
    CouplingInterface,
    CouplingRole,
    CouplingSetup,
    RoleField,
    coupled_groups,
)
from omphys.domain.physics import (
    FieldVariable,
    Finding,
    Parameters,
    ParameterSpec,
    PhysicsInterface,
)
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


# ------------------------------------------- roles of several physics, data and rules (ADR 0064)


def _rule(coupling: CouplingSetup) -> list[Finding]:
    names = coupling.members_of("species")
    return [] if "A" in names else [Finding("A is missing", ("physics", "species"))]


CONCENTRATION = FieldVariable(i("concentration"), "mol/m^3")
MANY = CouplingRole(i("species"), (CONCENTRATION,), residual_unit="mol/(m^3*s)", several=True)
WARM = CouplingRole(
    i("heat"), (FieldVariable(i("temperature"), "K"),), residual_unit="W/m^3", optional=True
)
MIX = CouplingInterface(
    i("mix"),
    (MANY, WARM),
    writes=(i("species"), i("heat")),
    reads=(RoleField(i("species"), i("concentration")), RoleField(i("heat"), i("temperature"))),
    data_file=CouplingDataFile(i("file"), dict),
    rules=(_rule,),
)
DATA = CouplingData("mix.yml", "0" * 64, {})


def mix(species: dict[str, str], heat: str | None = None, **more: Any) -> CouplingSetup:
    members = tuple((i("species"), key, i(label)) for key, label in species.items())
    bindings = () if heat is None else ((i("heat"), i(heat)),)
    return CouplingSetup(i("mix"), MIX, bindings, **{"members": members, "data": DATA, **more})


def test_a_role_of_several_physics_has_a_slot_for_each() -> None:
    setup = mix({"A": "c_a", "OH-": "c_oh"}, heat="warm")
    assert [slot.name for slot in setup.slots] == ["species.A", "species.OH-", "heat"]
    assert setup.physics == setup.targets == (i("c_a"), i("c_oh"), i("warm"))
    assert setup.physics_of("species.OH-") == i("c_oh")
    assert setup.members_of("species") == {"A": i("c_a"), "OH-": i("c_oh")}
    assert setup.findings() == ()


def test_an_optional_role_may_be_left_out() -> None:
    setup = mix({"B": "c_b"})
    assert setup.targets == (i("c_b"),)
    assert not setup.binds("heat")
    assert [f.message for f in setup.findings()] == ["A is missing"]
    with pytest.raises(InvariantViolationError, match="has no role 'heat'"):
        setup.physics_of("heat")


def test_the_physics_of_a_role_of_several_is_matched_by_dimension() -> None:
    def physics(*fields: FieldVariable) -> PhysicsInterface:
        return PhysicsInterface(i("any"), fields)

    named = FieldVariable(i("c_a"), "mol/L")
    other = FieldVariable(i("temperature"), "K")
    assert MANY.solved_by(CONCENTRATION, physics(other, named)) is named
    assert MANY.solved_by(CONCENTRATION, physics(other)) is None
    assert MANY.solved_by(CONCENTRATION, physics(named, CONCENTRATION)) is None  # which one?
    assert WARM.solved_by(other, physics(named, other)) is other
    assert WARM.solved_by(other, physics(FieldVariable(i("t"), "K"))) is None


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ({"species": {}}, "role species is not bound"),
        ({"species": {"A": "c", "B": "c"}}, "more than one role: species.A, species.B"),
        ({"species": {"A": "c"}, "heat": "c"}, "more than one role: species.A, heat"),
        ({"species": {"A": "c"}, "data": None}, "missing file, the file it reads"),
    ],
)
def test_bad_bindings_of_several_physics(arguments: dict[str, Any], message: str) -> None:
    with pytest.raises(InvariantViolationError, match=message):
        mix(**arguments)


def test_one_and_several_are_not_mixed_up() -> None:
    with pytest.raises(InvariantViolationError, match="role species takes several physics"):
        CouplingSetup(i("mix"), MIX, ((i("species"), i("c")),), data=DATA)
    with pytest.raises(InvariantViolationError, match="role heat takes one physics"):
        mix({"A": "c"}, members=((i("species"), "A", i("c")), (i("heat"), "x", i("t"))))
    with pytest.raises(InvariantViolationError, match=r"binds more than once: species\.A"):
        mix({}, members=((i("species"), "A", i("c")), (i("species"), "A", i("d"))))
    with pytest.raises(InvariantViolationError, match="joule_heating reads no data file"):
        CouplingSetup(i("j"), JOULE, ((i("electric"), i("a")), (i("heat"), i("b"))), data=DATA)


def test_a_role_of_several_physics_has_one_field() -> None:
    with pytest.raises(InvariantViolationError, match="so it has one field"):
        CouplingRole(i("r"), (CONCENTRATION, FieldVariable(i("t"), "K")), several=True)


def test_the_data_file_is_not_a_parameter_too() -> None:
    with pytest.raises(InvariantViolationError, match="file is its data file"):
        CouplingInterface(
            i("bad"),
            (MANY,),
            writes=(i("species"),),
            parameters=(ParameterSpec(i("file"), "K"),),
            data_file=CouplingDataFile(i("file"), dict),
        )
