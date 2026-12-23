"""The declarative part of ``laminar_flow``: fields, conditions and the rules of a setup."""

from __future__ import annotations

import pytest

from omphys.domain.geometry import Space
from omphys.domain.physics import (
    BoundaryCondition,
    BoundaryConditionKind,
    Discretization,
    FieldRank,
    Parameters,
    PhysicsSetup,
)
from omphys.domain.shared import Identifier, InvariantViolationError, Quantity
from omphys.infrastructure.fenicsx.fields import (
    field_key,
    has_several_fields,
    refuse_several_fields,
)
from omphys.infrastructure.plugins import EntryPointPhysicsCatalog
from omphys_flow import MANIFEST
from omphys_flow.domain import LAMINAR_FLOW, components
from omphys_flow.infrastructure.fenicsx.formulation import FLOW_UNITS, FORCE_UNITS


def _condition(kind: str, boundary: str, **values: str) -> BoundaryCondition:
    parameters = Parameters.of({k: Quantity.parse(v) for k, v in values.items()})
    return BoundaryCondition(Identifier(kind), (Identifier(boundary),), parameters)


def _setup(*conditions: BoundaryCondition) -> PhysicsSetup:
    return PhysicsSetup(
        Identifier("flow"),
        LAMINAR_FLOW,
        boundary_conditions=conditions,
        discretization=Discretization(2),
    )


def _messages(space: Space, *conditions: BoundaryCondition) -> str:
    setup = _setup(*conditions)
    return " | ".join(f.message for rule in LAMINAR_FLOW.rules for f in rule(setup, space))


def test_interface_matches_manifest_and_entry_point() -> None:
    assert str(LAMINAR_FLOW.name) in MANIFEST.physics
    assert EntryPointPhysicsCatalog().get("laminar_flow") is LAMINAR_FLOW


def test_fields_conditions_and_materials() -> None:
    velocity, pressure = LAMINAR_FLOW.variables
    assert (str(velocity.name), velocity.rank) == ("velocity", FieldRank.VECTOR)
    assert (str(pressure.name), pressure.si_symbol) == ("pressure", "Pa")
    kinds = {str(b.name): b.kind for b in LAMINAR_FLOW.boundary_condition_types}
    essential = {n for n, k in kinds.items() if k is BoundaryConditionKind.DIRICHLET}
    assert essential == {"wall", "inlet_velocity", "symmetry", "slip"}
    assert set(kinds) - essential == {"outlet", "pressure", "pressure_point"}
    required = {str(m.name): m.required for m in LAMINAR_FLOW.material_properties}
    assert required == {"dynamic_viscosity": True, "density": False}
    assert LAMINAR_FLOW.degrees == (2, 3)


def test_viscosity_must_be_positive() -> None:
    viscosity = LAMINAR_FLOW.material_properties[0]
    with pytest.raises(InvariantViolationError, match="dynamic_viscosity"):
        viscosity.check(Quantity.of(0, "Pa*s"))


def test_components_follow_the_space() -> None:
    assert components(Space.PLANE) == ("x", "y")
    assert components(Space.AXISYMMETRIC) == ("r", "z")
    with pytest.raises(InvariantViolationError, match="not 1d"):
        components(Space.LINE)


def test_a_correct_setup_has_no_findings() -> None:
    assert not _messages(
        Space.PLANE,
        _condition("inlet_velocity", "a", normal_velocity="1 cm/s"),
        _condition("outlet", "b"),
        _condition("wall", "c", wall_velocity_x="1 m/s"),
    )


@pytest.mark.parametrize(
    ("conditions", "message"),
    [
        ([_condition("inlet_velocity", "a", velocity_z="1 m/s")], "components of a 2d"),
        ([_condition("inlet_velocity", "a")], "gives no velocity"),
        (
            [_condition("inlet_velocity", "a", velocity_x="1 m/s", normal_velocity="1 m/s")],
            "one or the other",
        ),
        ([_condition("outlet", "a"), _condition("pressure", "a", pressure="1 Pa")], "keep one"),
        ([_condition("pressure_point", "a", point_x="1 m")], "needs point_y"),
        (
            [_condition("pressure_point", b, point_x="1 m", point_y="1 m") for b in "ab"],
            "more than one pressure_point",
        ),
    ],
)
def test_rules(conditions: list[BoundaryCondition], message: str) -> None:
    assert message in _messages(Space.PLANE, *conditions)


def test_one_dimensional_model_is_refused() -> None:
    assert "not 1d" in _messages(Space.LINE)


def test_units_of_the_boundary_quantities() -> None:
    for measure, unit in FLOW_UNITS.items():
        assert Quantity.of(1, f"m/s*{measure.replace('^', '**')}").has_dimension_of(unit)
    for measure, unit in FORCE_UNITS.items():
        assert Quantity.of(1, f"Pa*{measure.replace('^', '**')}").has_dimension_of(unit)


def test_several_fields_are_refused_where_one_is_solved() -> None:
    from omphys.application.ports.simulation import SimulationError

    setup = _setup()
    assert has_several_fields(setup)
    assert field_key("flow", "pressure") == "flow.field.pressure"
    with pytest.raises(SimulationError, match=r"velocity, pressure.*in a coupled group"):
        refuse_several_fields(setup, "in a coupled group")
