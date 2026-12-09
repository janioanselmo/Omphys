from pathlib import Path

import pytest

from omphys.domain.expressions import Dependence
from omphys.domain.physics import BoundaryConditionKind, Placement
from omphys.domain.shared import InvariantViolationError, Quantity, UnitError
from omphys.infrastructure.plugins import EntryPointPhysicsCatalog
from omphys_electric import MANIFEST
from omphys_electric.domain import ELECTRIC_CURRENTS

EXAMPLE = Path(__file__).parents[3] / "examples" / "electric" / "busbar" / "model.yaml"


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
    }
    placements = {str(b.name): b.placement for b in ELECTRIC_CURRENTS.boundary_condition_types}
    assert placements["normal_current_density"] is Placement.OUTER
    assert placements["ground"] is Placement.ANY
    assert not ELECTRIC_CURRENTS.boundary_condition_type("ground").parameters
    [source] = ELECTRIC_CURRENTS.source_types
    assert str(source.name) == "current_source"
    assert source.parameters[0].unit == "A/m**3"
    [sigma] = ELECTRIC_CURRENTS.material_properties
    assert str(sigma.name) == "electrical_conductivity" and sigma.required
    sigma.check(Quantity.of(5.8e7, "S/m"))
    assert ELECTRIC_CURRENTS.degrees == (1, 2, 3)


def test_quasi_static_without_transient_properties() -> None:
    assert ELECTRIC_CURRENTS.quasi_static
    assert not any(p.needed_by_transient for p in ELECTRIC_CURRENTS.material_properties)


def test_conductivity_must_not_be_negative() -> None:
    [sigma] = ELECTRIC_CURRENTS.material_properties
    with pytest.raises(InvariantViolationError, match="electrical_conductivity must be at least"):
        sigma.check(Quantity.of(-1, "S/m"))


def test_wrong_dimension_is_reported_in_named_units() -> None:
    [sigma] = ELECTRIC_CURRENTS.material_properties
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
        ("current_source", "current_source"): {space, time},
    }


def test_example_validates_without_the_fem_engine() -> None:
    from omphys.interfaces.api import validate

    report = validate(EXAMPLE)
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
