from pathlib import Path

import pytest

from omphys.domain.expressions import Dependence
from omphys.domain.geometry import Space
from omphys.domain.physics import (
    BoundaryCondition,
    BoundaryConditionKind,
    Parameters,
    PhysicsSetup,
    Placement,
)
from omphys.domain.shared import Identifier, InvariantViolationError, Quantity, UnitError
from omphys.infrastructure.plugins import EntryPointPhysicsCatalog
from omphys.interfaces.api import validate
from omphys_electric import MANIFEST
from omphys_electric.domain import ELECTRIC_CURRENTS, electroquasistatic

EXAMPLE = Path(__file__).parents[3] / "examples" / "electric" / "busbar" / "model.yaml"
JOINT = EXAMPLE.parents[1] / "busbar_joint" / "model.yaml"


def test_interface_matches_manifest_and_entry_point() -> None:
    assert str(ELECTRIC_CURRENTS.name) in MANIFEST.physics
    assert EntryPointPhysicsCatalog().get("electric_currents") is ELECTRIC_CURRENTS


def test_variables_conditions_sources_and_properties() -> None:
    potential = ELECTRIC_CURRENTS.variable("electric_potential")
    assert potential.dimension == Quantity.of(1, "V").dimension
    kinds = {str(b.name): b.kind for b in ELECTRIC_CURRENTS.boundary_condition_types}
    assert kinds == {
        "electric_potential": BoundaryConditionKind.DIRICHLET,
        "ground": BoundaryConditionKind.DIRICHLET,
        "normal_current_density": BoundaryConditionKind.NEUMANN,
        "total_current": BoundaryConditionKind.NEUMANN,
        "electrical_contact": BoundaryConditionKind.CONTACT,
        "thin_resistive_layer": BoundaryConditionKind.CONTACT,
    }
    placements = {str(b.name): b.placement for b in ELECTRIC_CURRENTS.boundary_condition_types}
    assert placements["normal_current_density"] is Placement.OUTER
    assert placements["ground"] is Placement.ANY
    assert not ELECTRIC_CURRENTS.boundary_condition_type("ground").parameters
    [source] = ELECTRIC_CURRENTS.source_types
    assert str(source.name) == "current_source"
    assert source.parameters[0].unit == "A/m**3"
    sigma, _ = ELECTRIC_CURRENTS.material_properties
    assert str(sigma.name) == "electrical_conductivity" and sigma.required
    sigma.check(Quantity.of(5.8e7, "S/m"))
    assert ELECTRIC_CURRENTS.degrees == (1, 2, 3)


def test_quasi_static_unless_electroquasistatic() -> None:
    assert ELECTRIC_CURRENTS.quasi_static
    _, eps = ELECTRIC_CURRENTS.material_properties
    assert str(eps.name) == "relative_permittivity" and eps.unit == ""
    assert not eps.required and eps.needed_by_transient
    eps.check(Quantity.dimensionless(80))
    with pytest.raises(InvariantViolationError, match="relative_permittivity must be greater"):
        eps.check(Quantity.dimensionless(0))
    option = ELECTRIC_CURRENTS.option("formulation")
    assert option.choices == ("quasi_static", "electroquasistatic")
    assert option.default == "quasi_static"
    assert option.time_dependent == ("electroquasistatic",)
    assert option.not_adaptive_transient == ("electroquasistatic",)  # ADR 0071
    plain = PhysicsSetup(Identifier("e"), ELECTRIC_CURRENTS)
    assert plain.quasi_static and not electroquasistatic(plain)
    eqs = PhysicsSetup(
        Identifier("e"),
        ELECTRIC_CURRENTS,
        options=((Identifier("formulation"), "electroquasistatic"),),
    )
    assert not eqs.quasi_static and electroquasistatic(eqs)


def test_electroquasistatic_refuses_contact_conditions() -> None:
    contact = BoundaryCondition(
        Identifier("electrical_contact"),
        (Identifier("joint"),),
        Parameters.of({"contact_resistance": Quantity.of(1e-6, "ohm*m**2")}),
    )
    options = ((Identifier("formulation"), "electroquasistatic"),)
    setup = PhysicsSetup(
        Identifier("e"), ELECTRIC_CURRENTS, boundary_conditions=(contact,), options=options
    )
    [rule] = ELECTRIC_CURRENTS.rules
    [finding] = rule(setup, Space.PLANE)
    assert "not solved with formulation electroquasistatic" in finding.message
    assert finding.path == ("boundary_conditions", 0, "type")
    plain = PhysicsSetup(Identifier("e"), ELECTRIC_CURRENTS, boundary_conditions=(contact,))
    assert not list(rule(plain, Space.PLANE))


def test_conductivity_must_not_be_negative() -> None:
    sigma, _ = ELECTRIC_CURRENTS.material_properties
    with pytest.raises(InvariantViolationError, match="electrical_conductivity must be at least"):
        sigma.check(Quantity.of(-1, "S/m"))


def test_wrong_dimension_is_reported_in_named_units() -> None:
    sigma, _ = ELECTRIC_CURRENTS.material_properties
    with pytest.raises(UnitError, match=r"must have the dimension of 'S/m', got 2 ohm\*m$"):
        sigma.check(Quantity.of(2, "ohm*m"))
    [potential] = ELECTRIC_CURRENTS.boundary_condition_type("electric_potential").parameters
    with pytest.raises(UnitError, match=r"got 5 W$"):
        potential.check(Quantity.of(5, "W"))


def test_varies_in_follows_adr_0015() -> None:
    space, time = Dependence.SPACE, Dependence.TIME
    declared = {
        (str(kind.name), str(p.name)): p.varies_in
        for kind in (*ELECTRIC_CURRENTS.boundary_condition_types, *ELECTRIC_CURRENTS.source_types)
        for p in kind.parameters
    }
    assert declared == {
        ("electric_potential", "electric_potential"): {space, time},
        ("normal_current_density", "current_density"): {space, time},
        ("total_current", "current"): {time},
        ("current_source", "current_source"): {space, time},
        # On an interface, a value may not depend on the potential (ADR 0020, rule 6).
        ("electrical_contact", "contact_resistance"): {space, time},
        ("thin_resistive_layer", "thickness"): {space, time},
        ("thin_resistive_layer", "electrical_conductivity"): {space, time},
    }


def test_contacts_go_on_interfaces_and_break_the_potential() -> None:
    types = ELECTRIC_CURRENTS.boundary_condition_types
    breaking = [str(b.name) for b in types if b.kind.breaks_field]
    assert breaking == ["electrical_contact", "thin_resistive_layer"]
    assert all(
        ELECTRIC_CURRENTS.boundary_condition_type(name).placement is Placement.INTERFACE
        for name in breaking
    )


def test_electrical_contact_takes_a_positive_resistance_per_area() -> None:
    [resistance] = ELECTRIC_CURRENTS.boundary_condition_type("electrical_contact").parameters
    assert str(resistance.name) == "contact_resistance"
    resistance.check(Quantity.parse("1e-5 ohm*m**2"))
    resistance.check(Quantity.parse("0.1 ohm*cm**2"))
    with pytest.raises(InvariantViolationError, match="greater than 0"):
        resistance.check(Quantity.parse("0 ohm*m**2"))
    with pytest.raises(UnitError, match=r"got 2 ohm$"):
        resistance.check(Quantity.parse("2 ohm"))


def test_thin_resistive_layer_takes_a_thickness_and_a_conductivity() -> None:
    layer = ELECTRIC_CURRENTS.boundary_condition_type("thin_resistive_layer")
    thickness, sigma = layer.parameters
    assert (str(thickness.name), str(sigma.name)) == ("thickness", "electrical_conductivity")
    assert thickness.required and sigma.required
    thickness.check(Quantity.parse("10 um"))
    sigma.check(Quantity.parse("1 S/m"))
    for spec, zero in ((thickness, "0 m"), (sigma, "0 S/m")):
        with pytest.raises(InvariantViolationError, match="greater than 0"):
            spec.check(Quantity.parse(zero))


@pytest.mark.parametrize("example", [EXAMPLE, JOINT], ids=["busbar", "busbar_joint"])
def test_example_validates_without_the_fem_engine(example: Path) -> None:
    from omphys.interfaces.api import validate

    report = validate(example)
    assert report.ok, [str(p) for p in report.problems]


def test_transient_model_needs_no_initial_potential(tmp_path: Path) -> None:
    from omphys.interfaces.api import validate

    text = EXAMPLE.read_text(encoding="utf-8")
    steady = "      - type: stationary"
    assert steady in text
    transient = "      - {type: transient, span: {end: 1 s, step: 0.5 s}}"
    path = tmp_path / "transient.yaml"
    path.write_text(text.replace(steady, transient), encoding="utf-8")
    report = validate(path)
    assert report.ok, [str(p) for p in report.problems]


BARS = """\
schema_version: 1
name: bars
geometry:
  space: 1d
  regions: [first, second]
  boundaries: [terminal, earth]
  interfaces:
    joint: {between: [first, second]}
  source:
    primitive: interval
    layers: {first: 10 mm, second: 20 mm}
    sides: {terminal: xmin, earth: xmax}
mesh: {max_size: 2.5 mm}
materials:
  m: {regions: [first, second], properties: {electrical_conductivity: 1000 S/m}}
physics:
  electric:
    type: electric_currents
    boundary_conditions:
      - {type: electric_potential, boundaries: terminal, electric_potential: 1 V}
      - {type: ground, boundaries: earth}
      - {type: electrical_contact, boundaries: joint, contact_resistance: 1e-5 ohm*m^2}
global_variables:
  peak: {unit: V, initial: 0 V}
probes:
  here: {point: [1 mm]}
studies:
  main: {steps: [{type: transient, span: {end: 1 s, step: 0.5 s}}]}
"""
EVENT = """\
events:
  sample: {physics: electric, at: {times: [0.5 s]}, set: peak, value: electric_potential,
           probe: here}
"""


def test_a_contact_in_a_transient_step_is_valid_but_not_with_events(tmp_path: Path) -> None:
    """The step would pass over the events of a field broken on an interface (ADR 0043)."""
    path = tmp_path / "bars.yaml"
    path.write_text(BARS, encoding="utf-8")
    report = validate(path)
    assert report.ok, [str(p) for p in report.problems]
    path.write_text(BARS + EVENT, encoding="utf-8")
    [problem] = validate(path).problems
    assert "events are not available yet for a physics with a condition" in str(problem)
    stationary = BARS.replace(
        "{type: transient, span: {end: 1 s, step: 0.5 s}}", "{type: stationary}"
    )
    path.write_text(stationary + EVENT, encoding="utf-8")
    assert validate(path).ok  # events change nothing in a stationary step
