from pathlib import Path

import pytest

from omphys.domain.expressions import Dependence
from omphys.domain.physics import BoundaryConditionKind, Placement
from omphys.domain.shared import InvariantViolationError, Quantity, UnitError
from omphys.infrastructure.plugins import EntryPointPhysicsCatalog
from omphys_species import MANIFEST
from omphys_species.domain import SPECIES_TRANSPORT
from omphys_species.domain.species_transport import (
    DEFAULT_STREAMLINE_STABILIZATION,
    VELOCITY_COMPONENTS,
)

EXAMPLE = Path(__file__).parents[3] / "examples" / "species" / "reactive_channel" / "model.yaml"


def test_interface_matches_manifest_and_entry_point() -> None:
    assert str(SPECIES_TRANSPORT.name) in MANIFEST.physics
    assert EntryPointPhysicsCatalog().get("species_transport") is SPECIES_TRANSPORT


def test_variable_conditions_sources_and_property() -> None:
    concentration = SPECIES_TRANSPORT.variable("concentration")
    assert concentration.dimension == Quantity.of(1, "mol/m**3").dimension
    assert concentration.si_symbol == "mol/m**3"
    kinds = {str(b.name): b.kind for b in SPECIES_TRANSPORT.boundary_condition_types}
    assert kinds == {
        "concentration": BoundaryConditionKind.DIRICHLET,
        "molar_flux": BoundaryConditionKind.NEUMANN,
        "mass_transfer": BoundaryConditionKind.ROBIN,
        "outflow": BoundaryConditionKind.ROBIN,
        "partition": BoundaryConditionKind.CONTACT,
    }
    placements = {str(b.name): b.placement for b in SPECIES_TRANSPORT.boundary_condition_types}
    assert placements["concentration"] is Placement.ANY
    assert placements["outflow"] is Placement.OUTER
    assert placements["partition"] is Placement.INTERFACE
    assert not SPECIES_TRANSPORT.boundary_condition_type("outflow").parameters
    sources = {str(s.name): s for s in SPECIES_TRANSPORT.source_types}
    assert set(sources) == {
        "advection",
        "diffusion",
        "reaction",
        "power_law_reaction",
        "michaelis_menten",
        "species_source",
        "immobile_exchange",
    }
    advection = {str(p.name): p for p in sources["advection"].parameters}
    assert set(advection) == {*VELOCITY_COMPONENTS, "streamline_stabilization"}
    assert not any(p.required for p in advection.values())
    [diffusivity] = SPECIES_TRANSPORT.material_properties
    assert str(diffusivity.name) == "diffusivity" and diffusivity.required
    diffusivity.check(Quantity.of(2e-9, "m**2/s"))
    assert SPECIES_TRANSPORT.degrees == (1, 2)
    assert not SPECIES_TRANSPORT.quasi_static


def test_bounds() -> None:
    [diffusivity] = SPECIES_TRANSPORT.material_properties
    with pytest.raises(InvariantViolationError, match="diffusivity"):
        diffusivity.check(Quantity.of(-1, "m**2/s"))
    diffusivity.check(Quantity.of(0, "m**2/s"))  # the model refuses it in some cases
    assert "immobile_exchange" in diffusivity.zero_needs_storage
    [rate] = SPECIES_TRANSPORT.source_type("reaction").parameters
    with pytest.raises(InvariantViolationError, match="rate_constant"):
        rate.check(Quantity.of(-1, "1/s"))
    supg = SPECIES_TRANSPORT.source_type("advection").parameters[-1]
    with pytest.raises(InvariantViolationError, match="streamline_stabilization"):
        supg.check(Quantity.dimensionless(3))


def test_supg_is_on_by_default() -> None:
    supg = SPECIES_TRANSPORT.source_type("advection").parameters[-1]
    assert DEFAULT_STREAMLINE_STABILIZATION == 1.0
    supg.check(Quantity.dimensionless(DEFAULT_STREAMLINE_STABILIZATION))
    assert "default" in supg.description


def test_wrong_dimension_is_reported_in_named_units() -> None:
    [diffusivity] = SPECIES_TRANSPORT.material_properties
    with pytest.raises(UnitError, match=r"diffusivity must have .*, got 2e-09 m/s$"):
        diffusivity.check(Quantity.of(2e-9, "m/s"))


def test_varies_in_follows_adr_0015() -> None:
    space_time = {Dependence.SPACE, Dependence.TIME}
    declared = {
        (str(kind.name), str(p.name)): p.varies_in
        for kind in (*SPECIES_TRANSPORT.boundary_condition_types, *SPECIES_TRANSPORT.source_types)
        for p in kind.parameters
    }
    constant = {("advection", "streamline_stabilization")}
    for kind in ("power_law_reaction", "michaelis_menten"):
        constant |= {(kind, name) for name in ("activation_energy", "reference_temperature")}
    constant |= {
        ("power_law_reaction", "order"),
        ("power_law_reaction", "reference_concentration"),
        ("michaelis_menten", "michaelis_constant"),
    }
    with_field = {(kind, "temperature") for kind in ("power_law_reaction", "michaelis_menten")}
    with_field.add(("species_source", "production_rate"))  # reactions between species
    with_field |= {("concentration", "concentration"), ("molar_flux", "molar_flux")}
    with_field |= {("partition", f"{name}_coefficient") for name in ("partition", "transfer")}
    with_field |= {("advection", name) for name in VELOCITY_COMPONENTS}  # of a flow, ADR 0063
    with_field |= {
        ("immobile_exchange", name)
        for name in ("capacity", "capture_constant", "release_constant")
    }
    space_only = {("immobile_exchange", "initial_concentration")}
    constant.add(("immobile_exchange", "field"))  # a name
    space_field = {("diffusion", "diffusivity")}  # D(x), D(c), D(T); never D(t)
    assert all(not declared[key] for key in constant)
    assert all(declared[key] == {*space_time, Dependence.FIELD} for key in with_field)
    assert all(declared[key] == {Dependence.SPACE, Dependence.FIELD} for key in space_field)
    assert all(declared[key] == {Dependence.SPACE} for key in space_only)
    others = constant | with_field | space_field | space_only
    assert all(value == space_time for key, value in declared.items() if key not in others)


def test_diffusion_source_takes_a_concentration_dependent_expression() -> None:
    from omphys.domain.expressions import Expression, ExpressionError

    [diffusivity] = SPECIES_TRANSPORT.source_type("diffusion").parameters
    scope = SPECIES_TRANSPORT.scope()
    linear = Expression.parse("1e-9[m^2/s]*(1 + 0.5[m^3/mol]*concentration)")
    diffusivity.check(linear, scope=scope)
    with pytest.raises(ExpressionError, match="cannot vary in time"):
        diffusivity.check(Expression.parse("1e-9[m^2/s]*(1 + 1[1/s]*t)"), scope=scope)
    with pytest.raises(InvariantViolationError, match="diffusivity"):
        diffusivity.check(Quantity.of(-1, "m**2/s"))
    diffusivity.check(Quantity.of(0, "m**2/s"))  # the model refuses it in some cases
    assert "immobile_exchange" in diffusivity.zero_needs_storage


def test_example_validates_without_the_fem_engine() -> None:
    from omphys.interfaces.api import validate

    report = validate(EXAMPLE)
    assert report.ok, [str(p) for p in report.problems]


def test_transient_model_needs_only_the_diffusivity(tmp_path: Path) -> None:
    from omphys.interfaces.api import validate

    text = EXAMPLE.read_text(encoding="utf-8")
    steady = "      - type: stationary"
    assert steady in text
    transient = "      - {type: transient, span: {end: 10 s, step: 1 s}}"
    initial = "    initial: {concentration: 0 mol/m^3}\n\nstudies:"
    path = tmp_path / "transient.yaml"
    path.write_text(
        text.replace(steady, transient).replace("\nstudies:", f"\n{initial}", 1),
        encoding="utf-8",
    )
    report = validate(path)
    assert report.ok, [str(p) for p in report.problems]
