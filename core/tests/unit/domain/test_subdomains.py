"""A physics on part of the regions, in the domain (ADR 0025, section 2).

A Petri dish in miniature: heat everywhere (medium, electrode, dish) and the
electric currents only in the medium and the electrode. The dish faces of the
medium are a one-sided interface for the electric physics.
"""

from __future__ import annotations

from copy import copy

import pytest

from omphys.application.dto.convert import subdomain_notes
from omphys.application.ports.simulation import SimulationError
from omphys.domain.expressions import Dependence, Expression
from omphys.domain.geometry import Boundary, Geometry, Region, Space
from omphys.domain.materials import (
    ConstantModel,
    Material,
    MaterialId,
    Property,
    Reference,
    TabulatedModel,
)
from omphys.domain.model import FaceRole, MaterialAssignment, ModelValidationError, SimulationModel
from omphys.domain.physics import (
    BoundaryCondition,
    BoundaryConditionKind,
    BoundaryConditionType,
    FieldVariable,
    Parameters,
    ParameterSpec,
    PhysicsInterface,
    PhysicsSetup,
    Placement,
    Source,
    SourceType,
)
from omphys.domain.shared import Identifier, Quantity
from omphys.domain.study import Stationary, Study
from omphys.infrastructure.fenicsx.backend import _Subdomains

ANYTHING = frozenset(Dependence)


def i(name: str) -> Identifier:
    return Identifier(name)


def q(text: str) -> Quantity:
    return Quantity.parse(text)


HEAT = PhysicsInterface(
    name=i("toy_heat"),
    variables=(FieldVariable(i("temperature"), "K"),),
    boundary_condition_types=(
        BoundaryConditionType(
            i("temperature"),
            BoundaryConditionKind.DIRICHLET,
            (ParameterSpec(i("temperature"), "K"),),
            placement=Placement.ANY,
        ),
        BoundaryConditionType(
            i("heat_flux"),
            BoundaryConditionKind.NEUMANN,
            (ParameterSpec(i("heat_flux"), "W/m**2", varies_in=ANYTHING),),
        ),
        BoundaryConditionType(
            i("surface_source"),
            BoundaryConditionKind.NEUMANN,
            (ParameterSpec(i("heat_flux"), "W/m**2"),),
            placement=Placement.INTERFACE,
        ),
    ),
    source_types=(
        SourceType(i("heat_source"), (ParameterSpec(i("power"), "W/m**3", varies_in=ANYTHING),)),
    ),
    material_properties=(ParameterSpec(i("thermal_conductivity"), "W/(m*K)"),),
)

ELECTRIC = PhysicsInterface(
    name=i("toy_electric"),
    variables=(FieldVariable(i("electric_potential"), "V"),),
    boundary_condition_types=(
        BoundaryConditionType(
            i("potential"),
            BoundaryConditionKind.DIRICHLET,
            (ParameterSpec(i("electric_potential"), "V", varies_in=ANYTHING),),
        ),
        BoundaryConditionType(
            i("current_density"),
            BoundaryConditionKind.NEUMANN,
            (ParameterSpec(i("current_density"), "A/m**2", varies_in=ANYTHING),),
            placement=Placement.ANY,
        ),
        BoundaryConditionType(
            i("contact_film"),
            BoundaryConditionKind.ROBIN,
            (ParameterSpec(i("conductance"), "S/m**2"),),
            placement=Placement.INTERFACE,
        ),
    ),
    source_types=(
        SourceType(
            i("current_source"), (ParameterSpec(i("current"), "A/m**3", varies_in=ANYTHING),)
        ),
    ),
    material_properties=(ParameterSpec(i("electrical_conductivity"), "S/m"),),
    quasi_static=True,
)

GEOMETRY = Geometry(
    Space.SOLID,
    (Region(i("medium")), Region(i("electrode")), Region(i("dish"))),
    (
        Boundary(i("top")),
        Boundary(i("bottom")),
        Boundary(i("wet_wall"), sides=(i("medium"), i("dish"))),
        Boundary(i("wetted"), sides=(i("electrode"), i("medium"))),
        Boundary(i("holder"), sides=(i("dish"), i("electrode"))),
    ),
)
TABLE_IN_T = TabulatedModel(i("temperature"), (q("300 K"), q("400 K")), (q("1 S/m"), q("2 S/m")))


def material(name: str, sigma: ConstantModel | TabulatedModel | None = None) -> Material:
    properties = [Property(i("thermal_conductivity"), ConstantModel(q("1 W/(m*K)")), i("book"))]
    if sigma is not None:
        properties.append(Property(i("electrical_conductivity"), sigma, i("book")))
    return Material(
        MaterialId(f"test/{name}"),
        name,
        tuple(properties),
        (Reference(i("book"), "Author, Title, 2020."),),
    )


def bc(type_: str, *boundaries: str, **values: str | Expression) -> BoundaryCondition:
    given = {k: q(v) if isinstance(v, str) else v for k, v in values.items()}
    return BoundaryCondition(i(type_), tuple(i(b) for b in boundaries), Parameters.of(given))


def heat(*conditions: BoundaryCondition, regions: tuple[str, ...] = ()) -> PhysicsSetup:
    return PhysicsSetup(
        i("heat"),
        HEAT,
        tuple(i(r) for r in regions),
        (bc("temperature", "bottom", temperature="300 K"), *conditions),
    )


def electric(
    *conditions: BoundaryCondition,
    regions: tuple[str, ...] = ("medium", "electrode"),
    sources: tuple[Source, ...] = (),
) -> PhysicsSetup:
    return PhysicsSetup(
        i("electric"),
        ELECTRIC,
        tuple(i(r) for r in regions),
        (bc("potential", "top", electric_potential="1 V"), *conditions),
        sources,
        other_fields=(FieldVariable(i("temperature"), "K"),),
    )


def model(
    *setups: PhysicsSetup, sigma_medium: ConstantModel | TabulatedModel | None = None
) -> SimulationModel:
    sigma = ConstantModel(q("1 S/m"))
    return SimulationModel(
        i("dish_case"),
        GEOMETRY,
        (
            MaterialAssignment(
                i("medium"), material("medium", sigma_medium or sigma), (i("medium"),)
            ),
            MaterialAssignment(i("platinum"), material("platinum", sigma), (i("electrode"),)),
            MaterialAssignment(i("plastic"), material("plastic"), (i("dish"),)),
        ),
        setups,
        (Study(i("main"), (Stationary(),)),),
    )


def problems_of(*setups: PhysicsSetup, **kw: ConstantModel | TabulatedModel) -> dict[str, tuple]:
    with pytest.raises(ModelValidationError) as info:
        model(*setups, **kw)
    return dict(zip(info.value.problems, info.value.paths, strict=True))


# ------------------------------------------------------------------ queries


def test_whole_domain_and_face_roles() -> None:
    m = model(heat(), electric())
    h, e = m.physics
    assert m.is_whole_domain(h)
    assert not m.is_whole_domain(e)
    assert m.face_role(h, "top") is FaceRole.OUTER
    assert m.face_role(h, "wet_wall") is FaceRole.INTERNAL
    assert m.face_role(e, "top") is FaceRole.OUTER
    assert m.face_role(e, "wetted") is FaceRole.INTERNAL
    assert m.face_role(e, "wet_wall") is FaceRole.ONE_SIDED
    assert m.face_role(e, "holder") is FaceRole.ONE_SIDED
    assert m.inner_side(e, "wet_wall") == i("medium")
    assert m.inner_side(e, "holder") == i("electrode")
    assert m.inner_side(e, "wetted") is None
    assert m.one_sided_interfaces(e) == (
        (i("wet_wall"), i("medium")),
        (i("holder"), i("electrode")),
    )
    assert m.one_sided_interfaces(h) == ()
    assert FaceRole.ONE_SIDED.is_outer and FaceRole.OUTER.is_outer
    assert not FaceRole.INTERNAL.is_outer and not FaceRole.OUTSIDE.is_outer


def test_listing_every_region_is_the_whole_domain() -> None:
    m = model(heat(regions=("dish", "medium", "electrode")))
    assert m.is_whole_domain(m.physics[0])


def test_an_interface_outside_every_region_of_the_physics() -> None:
    m = model(heat(), electric(regions=("medium",)))
    assert m.face_role(m.physics[1], "holder") is FaceRole.OUTSIDE


# ------------------------------------------------------------------ rule 1 (placement)


def test_outer_types_go_on_one_sided_interfaces() -> None:  # C1, answer 4
    model(heat(), electric(bc("potential", "wet_wall", electric_potential="0 V")))


def test_any_types_go_on_one_sided_and_internal_interfaces() -> None:
    model(
        heat(),
        electric(
            bc("current_density", "holder", current_density="5 A/m**2"),
            bc("current_density", "wetted", current_density="5 A/m**2"),
        ),
    )


def test_interface_types_on_a_one_sided_interface_keep_rule_5() -> None:
    problems = problems_of(
        heat(), electric(bc("contact_film", "wet_wall", conductance="1 S/m**2"))
    )
    assert problems == {
        "physics electric, boundary condition contact_film: interface wet_wall is between "
        "medium and dish, but physics electric does not cover dish": (
            "physics",
            "electric",
            "boundary_conditions",
            1,
            "boundaries",
        )
    }


def test_outer_types_stay_off_internal_interfaces() -> None:
    problems = problems_of(heat(), electric(bc("potential", "wetted", electric_potential="0 V")))
    [message] = problems
    assert (
        "wetted is an interface between two regions, but this condition applies only to outer"
        in (message)
    )


def test_a_condition_on_an_interface_outside_the_physics() -> None:
    problems = problems_of(
        heat(),
        electric(bc("current_density", "holder", current_density="1 A/m**2"), regions=("medium",)),
    )
    assert problems == {
        "physics electric, boundary condition current_density: interface holder lies between "
        "dish and electrode, outside the regions of physics electric (medium)": (
            "physics",
            "electric",
            "boundary_conditions",
            1,
            "boundaries",
        )
    }


def test_one_sided_values_may_depend_on_the_field() -> None:
    # Only one side has the field: the value is not ambiguous (ADR 0020 rule 6 is for both).
    flux = Expression.parse("electric_potential * 1[A/(m^2*V)]")
    model(heat(), electric(bc("current_density", "wet_wall", current_density=flux)))
    problems = problems_of(heat(), electric(bc("current_density", "wetted", current_density=flux)))
    [message] = problems
    assert "current_density on an interface may vary in space and time, but not" in message


# ------------------------------------------------------------------ rule 3 (reads, X1)


def test_a_table_in_a_field_solved_elsewhere_is_refused() -> None:
    # sigma(T) of the medium, with heat only in the dish and the electrode.
    problems = problems_of(
        heat(regions=("dish", "electrode")), electric(), sigma_medium=TABLE_IN_T
    )
    assert problems == {
        "physics electric: material test/medium in region medium: electrical_conductivity is "
        "tabulated in temperature, which physics heat solves only in dish, electrode": (
            "materials",
            "medium",
            "properties",
            "electrical_conductivity",
        )
    }


def test_a_table_in_a_field_solved_there_is_accepted() -> None:
    model(heat(), electric(), sigma_medium=TABLE_IN_T)
    model(heat(regions=("medium", "electrode")), electric(), sigma_medium=TABLE_IN_T)


def test_an_expression_read_outside_the_field_is_refused() -> None:
    current = Expression.parse("1[A/(m^3*K)] * temperature")
    source = Source(i("current_source"), (i("electrode"),), Parameters.of({"current": current}))
    problems = problems_of(heat(regions=("medium", "dish")), electric(sources=(source,)))
    assert problems == {
        "physics electric, source current_source: current reads temperature in electrode, but "
        "temperature is solved by physics heat only in medium, dish": (
            "physics",
            "electric",
            "sources",
            0,
            "current",
        )
    }


def test_an_expression_on_a_one_sided_interface_reads_its_inner_side() -> None:
    flux = Expression.parse("1[A/(m^2*K)] * temperature")
    condition = bc("current_density", "holder", current_density=flux)  # inner side: electrode
    model(heat(), electric(condition))
    [message] = problems_of(heat(regions=("electrode", "dish")), electric(condition))
    assert "two different parts of the regions" in message  # not that it is read outside
    problems = problems_of(heat(regions=("medium", "dish")), electric(condition))
    [message] = problems
    assert "current_density reads temperature in electrode" in message


def test_an_expression_on_an_outer_boundary_waits_for_the_mesh() -> None:
    flux = Expression.parse("1[A/(m^2*K)] * temperature")
    condition = bc("current_density", "bottom", current_density=flux)
    model(heat(regions=("medium", "electrode")), electric(condition))
    [message] = problems_of(heat(regions=("medium",)), electric(condition))
    assert "two different parts of the regions" in message  # known without the mesh


def _on_two_parts(steps: tuple[Stationary, ...] = (Stationary(),)) -> tuple[str, SimulationModel]:
    """Return the refusal of a field read from another part of the regions, and its model."""
    flux = Expression.parse("1[A/(m^2*K)] * temperature")
    condition = bc("current_density", "holder", current_density=flux)
    problems = problems_of(heat(regions=("electrode", "dish")), electric(condition))
    [(message, path)] = problems.items()
    assert path == ("physics", "electric", "boundary_conditions", 1, "current_density")
    valid = copy(model(heat(), electric(condition)))
    parts = (heat(regions=("electrode", "dish")), electric(condition))
    object.__setattr__(valid, "physics", parts)  # what the constructor refuses
    object.__setattr__(valid, "studies", (Study(i("main"), steps),))
    return message, valid


def test_physics_on_two_parts_are_refused_as_by_the_run() -> None:
    message, invalid = _on_two_parts()
    assert message == (
        "physics electric (on electrode, medium) reads temperature of physics heat "
        "(on dish, electrode) through boundary condition current_density: current_density: "
        "physics on two different parts of the regions cannot read each other's fields yet; "
        "put one of them on every region (ADR 0025)"
    )
    run = _Subdomains.__new__(_Subdomains)
    run.model = invalid
    with pytest.raises(SimulationError) as error:
        run.crosses(["electric"])
    assert str(error.value) == message
    assert not run.crosses(["heat"])  # it reads nothing


def test_a_reader_that_no_step_solves_is_not_refused() -> None:
    _, unsolved = _on_two_parts((Stationary(physics=(i("heat"),)),))
    assert unsolved._check_parts() == []


# ------------------------------------------------------------------ validation notes


def test_notes_list_the_regions_when_some_physics_is_restricted() -> None:
    m = model(heat(), electric())
    notes = [(n.message, n.location) for n in subdomain_notes(m)]
    assert notes == [
        ("physics heat: every region", ("physics", "heat")),
        (
            "physics electric: regions medium, electrode only (solved on a sub-mesh); one-sided "
            "interfaces (outer faces for it): wet_wall (side medium), holder (side electrode)",
            ("physics", "electric", "regions"),
        ),
    ]


def test_no_notes_when_every_physics_is_everywhere() -> None:
    assert subdomain_notes(model(heat())) == []
