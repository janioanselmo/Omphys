"""Interfaces between regions in the domain: geometry, condition placement and rules (ADR 0020)."""

from __future__ import annotations

from dataclasses import replace

import pytest

from omphys.domain.expressions import Dependence, Expression
from omphys.domain.geometry import Boundary, Geometry, Region, Space
from omphys.domain.materials import ConstantModel, Material, MaterialId, Property, Reference
from omphys.domain.model import MaterialAssignment, ModelValidationError, SimulationModel
from omphys.domain.physics import (
    BoundaryCondition,
    BoundaryConditionKind,
    BoundaryConditionType,
    FieldRank,
    FieldVariable,
    Parameters,
    ParameterSpec,
    PhysicsInterface,
    PhysicsSetup,
    Placement,
)
from omphys.domain.shared import Identifier, InvariantViolationError, Quantity
from omphys.domain.study import (
    Eigenfrequency,
    LinearSolver,
    SolverSettings,
    Stationary,
    Study,
)

ANYTHING = frozenset(Dependence)


def i(name: str) -> Identifier:
    return Identifier(name)


def q(text: str) -> Quantity:
    return Quantity.parse(text)


def interface(name: str, first: str, second: str, *, restricted: bool = False) -> Boundary:
    return Boundary(i(name), sides=(i(first), i(second)), restricted=restricted)


# ------------------------------------------------------------------ Boundary


def test_outer_boundary_has_no_sides() -> None:
    outer = Boundary(i("top"))
    assert outer.sides is None
    assert not outer.is_interface
    assert not outer.restricted


def test_interface_keeps_its_ordered_sides() -> None:
    joint = interface("joint", "block", "plate")
    assert joint.is_interface
    assert joint.sides == (i("block"), i("plate"))
    assert joint != interface("joint", "plate", "block")  # the order is the orientation


def test_interface_sides_are_stored_as_a_tuple() -> None:
    joint = Boundary(i("joint"), sides=[i("a"), i("b")])  # type: ignore[arg-type]
    assert joint.sides == (i("a"), i("b"))


@pytest.mark.parametrize(
    ("sides", "message"),
    [
        ((i("a"), i("a")), "two different regions, got a twice"),
        ((i("a"),), "exactly two regions, got 1"),
        ((i("a"), i("b"), i("c")), "exactly two regions, got 3"),
    ],
)
def test_interface_sides_must_be_two_different_regions(
    sides: tuple[Identifier, ...], message: str
) -> None:
    with pytest.raises(InvariantViolationError, match=message):
        Boundary(i("joint"), sides=sides)  # type: ignore[arg-type]


def test_only_an_interface_can_be_restricted() -> None:
    assert interface("joint", "a", "b", restricted=True).restricted
    with pytest.raises(InvariantViolationError, match="only an interface"):
        Boundary(i("top"), restricted=True)


# ------------------------------------------------------------------ Geometry


def geometry(*boundaries: Boundary) -> Geometry:
    regions = (Region(i("block")), Region(i("plate")), Region(i("lid")))
    return Geometry(Space.SOLID, regions, boundaries)


def test_geometry_lists_interfaces_apart_from_outer_boundaries() -> None:
    g = geometry(Boundary(i("top")), interface("joint", "block", "plate"), Boundary(i("cold")))
    assert g.boundary_names == (i("top"), i("joint"), i("cold"))
    assert g.interface_names == (i("joint"),)
    assert g.interfaces == (interface("joint", "block", "plate"),)
    assert g.has_boundary("joint")
    assert g.boundary("joint").is_interface


def test_geometry_without_interfaces() -> None:
    assert geometry(Boundary(i("top"))).interfaces == ()


def test_interface_must_be_between_declared_regions() -> None:  # rule 1
    with pytest.raises(InvariantViolationError, match=r"unknown region\(s\) bolt; regions: "):
        geometry(interface("joint", "block", "bolt"))


@pytest.mark.parametrize("swap", [False, True])
def test_two_interfaces_on_the_same_regions_need_selectors(swap: bool) -> None:  # rule 1
    second = ("plate", "block") if swap else ("block", "plate")
    with pytest.raises(InvariantViolationError, match="all between block and plate"):
        geometry(interface("left", "block", "plate"), interface("right", *second))
    with pytest.raises(InvariantViolationError, match=r"geometry.source.interfaces"):
        geometry(interface("left", "block", "plate", restricted=True), interface("right", *second))
    g = geometry(
        interface("left", "block", "plate", restricted=True),
        interface("right", *second, restricted=True),
    )
    assert g.interface_names == (i("left"), i("right"))


def test_interfaces_on_different_regions_need_no_selector() -> None:
    g = geometry(interface("a", "block", "plate"), interface("b", "plate", "lid"))
    assert len(g.interfaces) == 2


@pytest.mark.parametrize(
    ("boundaries", "message"),
    [
        ((interface("block", "plate", "lid"),), "both as region and boundary: block"),
        ((Boundary(i("joint")), interface("joint", "block", "plate")), "repeated boundary names"),
    ],
)
def test_names_are_one_namespace(boundaries: tuple[Boundary, ...], message: str) -> None:  # 2
    with pytest.raises(InvariantViolationError, match=message):
        geometry(*boundaries)


# ------------------------------------------------------------------ kinds and placements


def test_contact_kind_breaks_the_field() -> None:
    assert BoundaryConditionKind.CONTACT.breaks_field
    assert not BoundaryConditionKind.CONTACT.is_essential
    others = (BoundaryConditionKind.DIRICHLET, BoundaryConditionKind.NEUMANN)
    assert not any(kind.breaks_field for kind in (*others, BoundaryConditionKind.ROBIN))


@pytest.mark.parametrize(
    ("placement", "outer", "inner"),
    [
        (Placement.OUTER, True, False),
        (Placement.INTERFACE, False, True),
        (Placement.ANY, True, True),
    ],
)
def test_placement_allows(placement: Placement, outer: bool, inner: bool) -> None:
    assert placement.allows(interface=False) is outer
    assert placement.allows(interface=True) is inner


def test_condition_types_are_outer_by_default() -> None:
    bc_type = BoundaryConditionType(i("fix"), BoundaryConditionKind.DIRICHLET, ())
    assert bc_type.placement is Placement.OUTER


@pytest.mark.parametrize("placement", [Placement.OUTER, Placement.ANY])
def test_contact_type_goes_only_on_interfaces(placement: Placement) -> None:
    with pytest.raises(InvariantViolationError, match="only on interfaces"):
        BoundaryConditionType(i("contact"), BoundaryConditionKind.CONTACT, (), placement=placement)


# ------------------------------------------------------------------ toy physics

TOY = PhysicsInterface(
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
            i("convection"),
            BoundaryConditionKind.ROBIN,
            (ParameterSpec(i("heat_transfer_coefficient"), "W/(m**2*K)"),),
        ),
        BoundaryConditionType(
            i("surface_source"),
            BoundaryConditionKind.NEUMANN,
            (ParameterSpec(i("heat_flux"), "W/m**2", varies_in=ANYTHING),),
            placement=Placement.INTERFACE,
        ),
        BoundaryConditionType(
            i("film"),
            BoundaryConditionKind.ROBIN,
            (ParameterSpec(i("conductance"), "W/(m**2*K)", varies_in=ANYTHING),),
            placement=Placement.INTERFACE,
        ),
        BoundaryConditionType(
            i("contact"),
            BoundaryConditionKind.CONTACT,
            (ParameterSpec(i("resistance"), "m**2*K/W", varies_in=ANYTHING),),
            placement=Placement.INTERFACE,
        ),
        BoundaryConditionType(
            i("glue"),
            BoundaryConditionKind.CONTACT,
            (ParameterSpec(i("resistance"), "m**2*K/W"),),
            placement=Placement.INTERFACE,
        ),
    ),
)

VALUES = {
    "temperature": {"temperature": "20 degC"},
    "convection": {"heat_transfer_coefficient": "10 W/(m**2*K)"},
    "surface_source": {"heat_flux": "500 W/m**2"},
    "film": {"conductance": "100 W/(m**2*K)"},
    "contact": {"resistance": "2e-4 m**2*K/W"},
    "glue": {"resistance": "1e-4 m**2*K/W"},
}


def bc(type_: str, *boundaries: str, **values: str | Expression) -> BoundaryCondition:
    given: dict[str, Quantity | Expression] = {k: q(v) for k, v in VALUES[type_].items()}
    given.update({k: q(v) if isinstance(v, str) else v for k, v in values.items()})
    return BoundaryCondition(i(type_), tuple(i(b) for b in boundaries), Parameters.of(given))


def setup(*conditions: BoundaryCondition, regions: tuple[str, ...] = ()) -> PhysicsSetup:
    return PhysicsSetup(i("heat"), TOY, tuple(i(r) for r in regions), conditions)


# ------------------------------------------------------------------ rule 4 (PhysicsSetup)


def test_one_contact_condition_per_interface() -> None:
    with pytest.raises(InvariantViolationError, match="more than one contact condition"):
        setup(bc("contact", "joint"), bc("glue", "joint"))


def test_contact_excludes_a_surface_source() -> None:
    with pytest.raises(InvariantViolationError, match="contact condition contact and also"):
        setup(bc("contact", "joint"), bc("surface_source", "joint"))


def test_contact_excludes_a_fixed_value() -> None:
    with pytest.raises(InvariantViolationError, match="essential condition temperature"):
        setup(bc("contact", "joint"), bc("temperature", "joint"))


def test_contact_may_combine_with_other_kinds_and_other_interfaces() -> None:
    setup(bc("contact", "joint"), bc("film", "joint"), bc("surface_source", "other"))


# ------------------------------------------------------------------ rules 3, 5, 6 (model)

STEEL = Material(
    MaterialId("metals/steel"),
    "steel",
    (Property(i("thermal_conductivity"), ConstantModel(q("16 W/(m*K)")), i("book")),),
    (Reference(i("book"), "Author, Title, 2020."),),
)

GEOMETRY = Geometry(
    Space.PLANE,
    (Region(i("block")), Region(i("plate")), Region(i("lid"))),
    (
        Boundary(i("top")),
        Boundary(i("cold")),
        interface("joint", "block", "plate"),
        interface("seam", "plate", "lid"),
    ),
)


def model(*setups: PhysicsSetup) -> SimulationModel:
    return SimulationModel(
        i("case"),
        GEOMETRY,
        (MaterialAssignment(i("steel"), STEEL, GEOMETRY.region_names),),
        setups,
        (Study(i("main"), (Stationary(),)),),
    )


def located(*setups: PhysicsSetup) -> dict[str, tuple[str | int, ...]]:
    with pytest.raises(ModelValidationError) as info:
        model(*setups)
    return dict(zip(info.value.problems, info.value.paths, strict=True))


def test_conditions_in_their_places_are_accepted() -> None:
    m = model(
        setup(
            bc("temperature", "cold", "joint"),
            bc("convection", "top"),
            bc("surface_source", "seam"),
        )
    )
    assert m.geometry.interface_names == (i("joint"), i("seam"))


def test_outer_type_on_an_interface_is_located() -> None:  # rule 3
    problems = located(setup(bc("temperature", "cold"), bc("convection", "top", "joint")))
    path = ("physics", "heat", "boundary_conditions", 1, "boundaries")
    message = (
        "physics heat, boundary condition convection: joint is an interface between two "
        "regions, but this condition applies only to outer boundaries"
    )
    assert problems == {message: path}


def test_interface_type_on_an_outer_boundary_is_located() -> None:  # rule 3
    problems = located(setup(bc("surface_source", "joint", "top")))
    [(message, path)] = problems.items()
    assert "top is an outer boundary" in message
    assert "geometry.interfaces" in message
    assert path == ("physics", "heat", "boundary_conditions", 0, "boundaries")


def test_both_sides_of_an_interface_must_be_in_the_physics() -> None:  # rule 5
    with pytest.raises(ModelValidationError) as info:
        model(setup(bc("surface_source", "joint", "seam"), regions=("block", "plate")))
    assert info.value.problems == (
        "physics heat, boundary condition surface_source: interface seam is between plate "
        "and lid, but physics heat does not cover lid",
    )
    assert info.value.paths == (("physics", "heat", "boundary_conditions", 0, "boundaries"),)


def test_interfaces_without_conditions_need_no_physics_on_both_sides() -> None:
    model(setup(bc("temperature", "top"), regions=("block",)))


@pytest.mark.parametrize(
    ("type_", "name", "value"),
    [
        ("surface_source", "heat_flux", "temperature * 1[W/(m^2*K)]"),
        ("film", "conductance", "temperature * 1[W/(m^2*K^2)]"),
    ],
)
def test_interface_values_may_not_depend_on_the_field(  # rule 6
    type_: str, name: str, value: str
) -> None:
    condition = bc(type_, "joint", **{name: Expression.parse(value)})
    problems = located(setup(condition))
    [(message, path)] = problems.items()
    assert f"{name} on an interface may vary in space and time, but not with a solved" in message
    assert path == ("physics", "heat", "boundary_conditions", 0, name)


def test_interface_values_may_vary_in_space_and_time() -> None:  # rule 6
    flux = Expression.parse("500[W/m^2] * (1 + x / 1[m])")
    model(setup(bc("surface_source", "joint", heat_flux=flux)))


# ------------------------------------------------------------------ a vector field that jumps


def test_a_vector_field_that_jumps_is_solved_in_plain_stationary_steps() -> None:
    """The one rule of the validation and of the solver (``broken_vector_refusals``)."""
    scalar = setup(bc("contact", "joint"))
    [variable] = TOY.variables
    toy = replace(TOY, variables=(replace(variable, rank=FieldRank.VECTOR),))
    vector = replace(scalar, interface=toy)
    whole = replace(vector, boundary_conditions=(bc("film", "joint"),))
    iterative = Stationary(solver=SolverSettings(linear_solver=LinearSolver.ITERATIVE))
    checked = model(vector)
    assert checked.broken_vector_refusals(vector, Stationary()) == ()
    for free in (scalar, whole):  # a scalar field, and a vector one that does not jump
        assert checked.broken_vector_refusals(free, iterative) == ()
    [refused] = checked.broken_vector_refusals(vector, iterative)
    assert "linear_solver: iterative" in refused
    [refused] = checked.broken_vector_refusals(vector, Eigenfrequency(modes=1))
    assert "stationary and transient steps only" in refused
