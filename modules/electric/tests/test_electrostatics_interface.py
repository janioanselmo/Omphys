"""The electrostatics physics (ADR 0049): domain description and published formulation."""

from __future__ import annotations

from importlib.metadata import entry_points

import pytest

from omphys.domain.geometry import Space
from omphys.domain.physics import (
    BoundaryCondition,
    BoundaryConditionKind,
    Parameters,
    PhysicsSetup,
    Placement,
)
from omphys.domain.shared import Identifier, InvariantViolationError, Quantity, UnitError
from omphys.domain.study import Stationary, TimeSpan, Transient
from omphys.infrastructure.plugins import EntryPointPhysicsCatalog
from omphys_electric import MANIFEST
from omphys_electric.domain import (
    ELECTROSTATICS,
    floating_conductors,
    reports_forces,
    terminals,
)
from omphys_electric.infrastructure.fenicsx import (
    ELECTROSTATICS_FENICSX,
    ElectrostaticsFenicsxFormulation,
)
from omphys_electric.infrastructure.fenicsx.electrostatics import (
    CAPACITANCE_UNITS,
    CHARGE_UNITS,
    ENERGY_UNITS,
    _charge,
)
from omphys_electric.infrastructure.fenicsx.maxwell_force import FORCE_UNITS


def _condition(
    kind: str, boundaries: tuple[str, ...], **values: Quantity | Identifier
) -> BoundaryCondition:
    return BoundaryCondition(
        Identifier(kind),
        tuple(Identifier(b) for b in boundaries),
        Parameters.of(values),
    )


def _setup(*conditions: BoundaryCondition) -> PhysicsSetup:
    return PhysicsSetup(Identifier("es"), ELECTROSTATICS, boundary_conditions=conditions)


def test_interface_matches_manifest_and_entry_points() -> None:
    assert str(ELECTROSTATICS.name) in MANIFEST.physics
    assert EntryPointPhysicsCatalog().get("electrostatics") is ELECTROSTATICS
    [ep] = [ep for ep in entry_points(group="omphys.fenicsx") if ep.name == "electrostatics"]
    assert ep.load() is ELECTROSTATICS_FENICSX


def test_variables_conditions_sources_and_permittivity() -> None:
    potential = ELECTROSTATICS.variable("electric_potential")
    assert potential.dimension == Quantity.of(1, "V").dimension
    assert ELECTROSTATICS.renamable_field and ELECTROSTATICS.quasi_static
    kinds = {str(b.name): b.kind for b in ELECTROSTATICS.boundary_condition_types}
    assert kinds == {
        "electric_potential": BoundaryConditionKind.DIRICHLET,
        "ground": BoundaryConditionKind.DIRICHLET,
        "zero_charge": BoundaryConditionKind.NEUMANN,
        "surface_charge_density": BoundaryConditionKind.NEUMANN,
        "floating_potential": BoundaryConditionKind.DIRICHLET,
        "thin_dielectric_layer": BoundaryConditionKind.CONTACT,
    }
    placements = {str(b.name): b.placement for b in ELECTROSTATICS.boundary_condition_types}
    assert placements["surface_charge_density"] is Placement.ANY
    assert placements["floating_potential"] is Placement.OUTER
    assert placements["zero_charge"] is Placement.OUTER
    assert placements["thin_dielectric_layer"] is Placement.INTERFACE
    thickness, eps_l = ELECTROSTATICS.boundary_condition_type("thin_dielectric_layer").parameters
    thickness.check(Quantity.of(50, "nm"))
    for spec, zero in ((thickness, Quantity.of(0, "m")), (eps_l, Quantity.dimensionless(0))):
        with pytest.raises(InvariantViolationError, match="must be greater"):
            spec.check(zero)
    [rho_s] = ELECTROSTATICS.boundary_condition_type("surface_charge_density").parameters
    rho_s.check(Quantity.of(1e-6, "C/m**2"))
    with pytest.raises(UnitError):
        rho_s.check(Quantity.of(1e-6, "C/m**3"))
    charge, terminal = ELECTROSTATICS.boundary_condition_type("floating_potential").parameters
    assert str(terminal.name) == "terminal" and terminal.is_identifier
    assert not charge.required and charge.default == Quantity.of(0, "C")
    [source] = ELECTROSTATICS.source_types
    assert str(source.name) == "space_charge_density"
    assert source.parameters[0].unit == "C/m**3"
    [eps] = ELECTROSTATICS.material_properties
    assert str(eps.name) == "relative_permittivity" and eps.required and eps.unit == ""
    eps.check(Quantity.dimensionless(2.1))
    with pytest.raises(InvariantViolationError, match="relative_permittivity must be greater"):
        eps.check(Quantity.dimensionless(0))
    assert ELECTROSTATICS.degrees == (1, 2, 3)


def test_an_essential_condition_excludes_others_on_the_same_boundary() -> None:
    with pytest.raises(InvariantViolationError, match="essential condition"):
        _setup(
            _condition("ground", ("plate",)),
            _condition("floating_potential", ("plate",)),
        )


def test_floating_conductor_needs_a_fixed_potential_elsewhere() -> None:
    lone = _setup(_condition("floating_potential", ("body",), charge=Quantity.of(1e-9, "C")))
    assert floating_conductors(lone) == 1
    rule = ELECTROSTATICS.rules[0]
    [finding] = rule(lone, Space.SOLID)
    assert "needs an electric_potential or a ground" in finding.message
    grounded = _setup(
        _condition("floating_potential", ("body",)), _condition("ground", ("shield",))
    )
    assert not list(rule(grounded, Space.SOLID))
    assert not list(rule(_setup(_condition("ground", ("shield",))), Space.SOLID))


def test_floating_conductor_only_in_stationary_steps() -> None:
    setup = _setup(_condition("floating_potential", ("body",)), _condition("ground", ("shield",)))
    rule = ELECTROSTATICS.step_rules[0]
    assert not list(rule(setup, Stationary()))
    step = Transient(TimeSpan(end=Quantity.of(1, "s"), step=Quantity.of(0.1, "s")))
    [finding] = rule(setup, step)
    assert "stationary steps only" in finding.message
    assert finding.path == ("boundary_conditions", 0, "type")


def test_thin_layer_without_floating_conductors_terminals_or_time() -> None:
    layer = _condition(
        "thin_dielectric_layer",
        ("film",),
        thickness=Quantity.of(1, "um"),
        relative_permittivity=Quantity.dimensionless(3.9),
    )
    rule, step_rule = ELECTROSTATICS.rules[1], ELECTROSTATICS.step_rules[1]
    alone = _setup(_condition("ground", ("shield",)), layer)
    assert not list(rule(alone, Space.SOLID))
    assert not list(step_rule(alone, Stationary()))
    step = Transient(TimeSpan(end=Quantity.of(1, "s"), step=Quantity.of(0.1, "s")))
    [finding] = step_rule(alone, step)
    assert "stationary steps only" in finding.message
    assert finding.path == ("boundary_conditions", 1, "type")
    mixed = _setup(
        layer,
        _condition("ground", ("shield",), terminal=Identifier("a")),
        _condition("floating_potential", ("plate",)),
    )
    terminal, floating = rule(mixed, Space.SOLID)
    assert "a terminal" in terminal.message
    assert terminal.path == ("boundary_conditions", 1, "terminal")
    assert "a floating_potential" in floating.message
    without = _setup(_condition("floating_potential", ("plate",)))
    assert not list(rule(without, Space.SOLID))


def test_formulation_units_and_defaults() -> None:
    assert isinstance(ELECTROSTATICS_FENICSX, ElectrostaticsFenicsxFormulation)
    assert ELECTROSTATICS_FENICSX.degree is None
    assert ELECTROSTATICS_FENICSX.supports_axisymmetric
    with pytest.raises(ValueError, match="degree must be at least 1"):
        ElectrostaticsFenicsxFormulation(0)
    assert CHARGE_UNITS == {"m^2": "C", "m": "C/m", "1": "C/m^2"}
    assert ENERGY_UNITS == {"m^3": "J", "m^2": "J/m", "m": "J/m^2"}
    assert _charge(_condition("floating_potential", ("b",))) == 0.0
    given = _condition("floating_potential", ("b",), charge=Quantity.of(2, "nC"))
    assert _charge(given) == pytest.approx(2e-9)
    for method in ("derived_fields", "boundary_quantities", "region_quantities", "nonlinear"):
        assert callable(getattr(ELECTROSTATICS_FENICSX, method))


def test_terminals_gather_the_conditions_that_name_them() -> None:
    setup = _setup(
        _condition(
            "electric_potential",
            ("top",),
            electric_potential=Quantity.of(5, "V"),
            terminal=Identifier("a"),
        ),
        _condition("ground", ("bottom", "side"), terminal=Identifier("b")),
        _condition("floating_potential", ("inner",), terminal=Identifier("a")),
        _condition("ground", ("shield",)),
        _condition("floating_potential", ("plate",)),
    )
    assert terminals(setup) == (
        ("a", (Identifier("top"), Identifier("inner"))),
        ("b", (Identifier("bottom"), Identifier("side"))),
    )
    assert terminals(_setup(_condition("ground", ("bottom",)))) == ()


def test_terminal_only_on_fixed_or_floating_potentials() -> None:
    for kind in ("electric_potential", "ground", "floating_potential"):
        names = {str(p.name) for p in ELECTROSTATICS.boundary_condition_type(kind).parameters}
        assert "terminal" in names
    with pytest.raises(InvariantViolationError, match="terminal"):
        _setup(_condition("zero_charge", ("side",), terminal=Identifier("a")))


def test_capacitance_units_follow_the_charge() -> None:
    assert CAPACITANCE_UNITS == {"m^2": "F", "m": "F/m", "1": "F/m^2"}
    for measure, unit in CAPACITANCE_UNITS.items():
        farad = Quantity.of(1, unit.replace("^", "**"))
        per_volt = Quantity.of(1, f"({CHARGE_UNITS[measure].replace('^', '**')})/V")
        assert farad.dimension == per_volt.dimension


def test_maxwell_force_is_an_option_off_by_default() -> None:
    [option] = ELECTROSTATICS.options
    assert (str(option.name), option.choices, option.default) == (
        "maxwell_force",
        ("none", "conductors"),
        "none",
    )
    assert not reports_forces(_setup(_condition("ground", ("shield",))))
    asked = PhysicsSetup(
        Identifier("es"),
        ELECTROSTATICS,
        boundary_conditions=(_condition("ground", ("shield",)),),
        options=((Identifier("maxwell_force"), "conductors"),),
    )
    assert reports_forces(asked)
    assert FORCE_UNITS == {"m^2": "N", "m": "N/m", "1": "N/m^2"}
