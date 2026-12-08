from omphys.domain.expressions import Dependence
from omphys.domain.physics import BoundaryConditionKind
from omphys.domain.shared import Quantity
from omphys.infrastructure.plugins import EntryPointPhysicsCatalog
from omphys_heat import MANIFEST
from omphys_heat.domain import HEAT_TRANSFER


def test_interface_matches_manifest_and_entry_point() -> None:
    assert str(HEAT_TRANSFER.name) in MANIFEST.physics
    assert EntryPointPhysicsCatalog().get("heat_transfer") is HEAT_TRANSFER


def test_variables_conditions_and_properties() -> None:
    assert HEAT_TRANSFER.variable("temperature").si_unit == "K"
    kinds = {str(b.name): b.kind for b in HEAT_TRANSFER.boundary_condition_types}
    assert kinds == {
        "temperature": BoundaryConditionKind.DIRICHLET,
        "heat_flux": BoundaryConditionKind.NEUMANN,
        "convection": BoundaryConditionKind.ROBIN,
        "radiation": BoundaryConditionKind.ROBIN,
    }
    required = {str(p.name) for p in HEAT_TRANSFER.material_properties if p.required}
    assert required == {"thermal_conductivity"}
    transient = {str(p.name) for p in HEAT_TRANSFER.material_properties if p.needed_by_transient}
    assert transient == {"density", "heat_capacity"}


def test_emissivity_is_bounded() -> None:
    radiation = HEAT_TRANSFER.boundary_condition_type("radiation")
    emissivity = next(p for p in radiation.parameters if str(p.name) == "emissivity")
    emissivity.check(Quantity.dimensionless(0.9))
    assert emissivity.maximum == Quantity.dimensionless(1)


def test_varies_in_follows_adr_0015() -> None:
    space, time, field = Dependence.SPACE, Dependence.TIME, Dependence.FIELD
    declared = {
        str(p.name): p.varies_in
        for kind in (*HEAT_TRANSFER.boundary_condition_types, *HEAT_TRANSFER.source_types)
        for p in kind.parameters
    }
    assert declared == {
        "temperature": {space, time},
        "heat_flux": {space, time, field},
        "power_density": {space, time, field},
        "heat_transfer_coefficient": {space, time, field},
        "external_temperature": {space, time, field},
        "emissivity": {space, time, field},
        "ambient_temperature": {space, time, field},
    }
    assert HEAT_TRANSFER.variable("temperature").initial_varies_in == {space}
    assert all(not p.varies_in for p in HEAT_TRANSFER.material_properties)
