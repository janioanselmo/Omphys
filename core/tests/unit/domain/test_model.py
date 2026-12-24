"""Tests for the SimulationModel aggregate, using a toy heat-like physics defined here."""

from dataclasses import replace

import pytest

from omphys.domain.geometry import Boundary, Geometry, Region, Space
from omphys.domain.materials import (
    ConstantModel,
    Material,
    MaterialId,
    Property,
    Reference,
    TabulatedModel,
)
from omphys.domain.model import MaterialAssignment, ModelValidationError, SimulationModel
from omphys.domain.physics import (
    BoundaryCondition,
    BoundaryConditionKind,
    BoundaryConditionType,
    Dynamics,
    FieldVariable,
    InitialCondition,
    Parameters,
    ParameterSpec,
    PhysicsInterface,
    PhysicsSetup,
    Source,
    SourceType,
)
from omphys.domain.shared import Identifier, InvariantViolationError, Quantity, UnknownEntityError
from omphys.domain.study import (
    Eigenfrequency,
    Eigenvalue,
    Stationary,
    Study,
    TimeScheme,
    TimeSpan,
    Transient,
)


def i(name: str) -> Identifier:
    return Identifier(name)


def q(text: str) -> Quantity:
    return Quantity.parse(text)


TOY = PhysicsInterface(
    name=i("toy_heat"),
    variables=(FieldVariable(i("temperature"), "K"),),
    boundary_condition_types=(
        BoundaryConditionType(
            i("temperature"),
            BoundaryConditionKind.DIRICHLET,
            (ParameterSpec(i("temperature"), "K"),),
        ),
    ),
    source_types=(SourceType(i("heat_source"), (ParameterSpec(i("power_density"), "W/m**3"),)),),
    material_properties=(
        ParameterSpec(i("thermal_conductivity"), "W/(m*K)", minimum=q("0 W/(m*K)")),
        ParameterSpec(i("heat_capacity"), "J/(kg*K)", required=False),
    ),
)

GEOMETRY = Geometry(
    Space.SOLID,
    regions=(Region(i("tissue")), Region(i("electrode"))),
    boundaries=(Boundary(i("tip")), Boundary(i("ground"))),
)

REF = Reference(i("book"), "Author, Title, 2020.")


def material(path: str, **props: str) -> Material:
    return Material(
        MaterialId(path),
        path,
        tuple(Property(i(k), ConstantModel(q(v)), i("book")) for k, v in props.items()),
        (REF,),
    )


LIVER = material("bio/liver", thermal_conductivity="0.52 W/(m*K)")
STEEL = material("metals/steel", thermal_conductivity="16 W/(m*K)")


def everywhere(mat: Material) -> tuple[MaterialAssignment, ...]:
    return (MaterialAssignment(i("all"), mat, (i("tissue"), i("electrode"))),)


def heat(**overrides: object) -> PhysicsSetup:
    fields: dict[str, object] = {
        "label": i("heat"),
        "interface": TOY,
        "boundary_conditions": (
            BoundaryCondition(
                i("temperature"), (i("ground"),), Parameters.of({"temperature": q("37 degC")})
            ),
        ),
    }
    fields.update(overrides)
    return PhysicsSetup(**fields)  # type: ignore[arg-type]


def model(**overrides: object) -> SimulationModel:
    fields: dict[str, object] = {
        "name": i("ablation"),
        "geometry": GEOMETRY,
        "materials": (
            MaterialAssignment(i("liver"), LIVER, (i("tissue"),)),
            MaterialAssignment(i("probe"), STEEL, (i("electrode"),)),
        ),
        "physics": (heat(),),
        "studies": (Study(i("main"), (Stationary(),)),),
    }
    fields.update(overrides)
    return SimulationModel(**fields)  # type: ignore[arg-type]


def problems_of(**overrides: object) -> tuple[str, ...]:
    with pytest.raises(ModelValidationError) as info:
        model(**overrides)
    return info.value.problems


# ----------------------------------------------------------------- happy path


def test_valid_model() -> None:
    m = model()
    assert m.material_of("tissue") == LIVER
    assert m.material_of(i("electrode")) == STEEL
    assert m.physics_setup("heat").interface is TOY
    assert m.regions_of(m.physics[0]) == (i("tissue"), i("electrode"))
    assert m.mesh.geometric_order == 1


def test_unknown_physics_label() -> None:
    with pytest.raises(UnknownEntityError, match="unknown physics 'flow'; physics: heat"):
        model().physics_setup("flow")


def test_physics_restricted_to_some_regions_needs_material_only_there() -> None:
    m = model(
        materials=(MaterialAssignment(i("liver"), LIVER, (i("tissue"),)),),
        physics=(heat(regions=(i("tissue"),)),),
    )
    assert m.material_of("electrode") is None
    assert m.regions_of(m.physics[0]) == (i("tissue"),)


def test_physics_without_material_properties_needs_no_material() -> None:
    bare = PhysicsInterface(i("bare"), (FieldVariable(i("u"), ""),))
    assert model(materials=(), physics=(PhysicsSetup(i("p"), bare),))


def test_tabulated_property_is_checked_value_by_value() -> None:
    table = TabulatedModel(
        i("temperature"), (q("300 K"), q("400 K")), (q("1 W/(m*K)"), q("-1 W/(m*K)"))
    )
    bad = Material(
        MaterialId("x/bad"),
        "Bad",
        (Property(i("thermal_conductivity"), table, i("book")),),
        (REF,),
    )
    problems = problems_of(
        materials=(MaterialAssignment(i("m"), bad, (i("tissue"), i("electrode"))),)
    )
    assert any("thermal_conductivity must be at least" in p for p in problems)


def test_transient_with_initial_values() -> None:
    span = TimeSpan(end=q("60 s"), step=q("1 s"))
    m = model(
        physics=(heat(initial_conditions=(InitialCondition(i("temperature"), q("37 degC")),)),),
        studies=(Study(i("main"), (Transient(span),)),),
    )
    assert m.studies[0].steps[0] == Transient(span)


def test_transient_after_stationary_needs_no_initial_value() -> None:
    span = TimeSpan(end=q("60 s"), step=q("1 s"))
    assert model(studies=(Study(i("main"), (Stationary(), Transient(span))),))


# ----------------------------------------------------------------- problems


def test_collects_every_problem_at_once() -> None:
    problems = problems_of(
        materials=(MaterialAssignment(i("liver"), LIVER, (i("tisue"),)),),
        physics=(
            heat(
                boundary_conditions=(
                    BoundaryCondition(
                        i("temperature"), (i("tipp"),), Parameters.of({"temperature": q("300 K")})
                    ),
                )
            ),
        ),
        studies=(Study(i("main"), (Stationary(physics=(i("flow"),)),)),),
    )
    text = "\n".join(problems)
    assert "material assignment liver: unknown region tisue; regions: tissue, electrode" in text
    assert "physics heat: unknown boundary tipp; boundaries: tip, ground" in text
    assert "region tissue has no material (needs thermal_conductivity)" in text
    assert "region electrode has no material" in text
    assert "study main, step 1: unknown physics flow; physics: heat" in text
    assert len(problems) == 5


def test_error_message_lists_problems() -> None:
    with pytest.raises(ModelValidationError, match=r"2 problem\(s\):\n- the model needs at least"):
        model(physics=(), studies=())
    assert issubclass(ModelValidationError, InvariantViolationError)


def test_repeated_labels() -> None:
    problems = problems_of(
        physics=(heat(), heat()),
        studies=(Study(i("s"), (Stationary(),)), Study(i("s"), (Stationary(),))),
        materials=(
            MaterialAssignment(i("m"), LIVER, (i("tissue"),)),
            MaterialAssignment(i("m"), STEEL, (i("electrode"),)),
        ),
    )
    assert "repeated material assignment labels: m" in problems
    assert "repeated physics labels: heat" in problems
    assert "repeated study names: s" in problems


def test_region_with_two_materials() -> None:
    problems = problems_of(
        materials=(
            MaterialAssignment(i("liver"), LIVER, (i("tissue"), i("electrode"))),
            MaterialAssignment(i("probe"), STEEL, (i("electrode"),)),
        )
    )
    assert problems == ("region electrode has more than one material: liver, probe",)


def test_unknown_regions_in_physics_and_sources() -> None:
    problems = problems_of(
        physics=(
            heat(
                regions=(i("tissue"), i("bone")),
                sources=(
                    Source(
                        i("heat_source"),
                        (i("bone"),),
                        Parameters.of({"power_density": q("1 W/m**3")}),
                    ),
                ),
            ),
        )
    )
    assert problems == ("physics heat: unknown region bone; regions: tissue, electrode",)


def test_missing_and_ill_dimensioned_material_properties() -> None:
    weird = material("x/weird", thermal_conductivity="5 W/m")
    empty = material("x/empty")
    problems = problems_of(
        materials=(
            MaterialAssignment(i("a"), weird, (i("tissue"),)),
            MaterialAssignment(i("b"), empty, (i("electrode"),)),
        )
    )
    assert any(
        p.startswith("physics heat: material x/weird in region tissue: thermal_conductivity must")
        for p in problems
    )
    assert (
        "physics heat: material x/empty in region electrode lacks thermal_conductivity" in problems
    )
    assert len(problems) == 2


def test_optional_material_property_is_checked_when_present() -> None:
    odd = material("x/odd", thermal_conductivity="1 W/(m*K)", heat_capacity="1 m")
    problems = problems_of(
        materials=(MaterialAssignment(i("a"), odd, (i("tissue"), i("electrode"))),)
    )
    assert any("heat_capacity must have the dimension" in p for p in problems)


def test_transient_without_initial_value() -> None:
    span = TimeSpan(end=q("60 s"), step=q("1 s"))
    problems = problems_of(studies=(Study(i("main"), (Transient(span),)),))
    assert problems == (
        "study main, step 1: physics heat needs an initial value for temperature "
        "(or a previous step that solves it)",
    )


def test_second_order_field_starts_at_rest() -> None:
    span = TimeSpan(end=q("60 s"), step=q("1 s"))
    inertial = replace(TOY, variables=(FieldVariable(i("temperature"), "K", time_order=2),))
    built = model(
        physics=(heat(interface=inertial),), studies=(Study(i("main"), (Transient(span),)),)
    )
    assert built.physics[0].interface.variables[0].time_order == 2


def test_dynamics_setting_chooses_the_inertia_of_a_second_order_field() -> None:
    inertial = replace(TOY, variables=(FieldVariable(i("temperature"), "K", time_order=2),))
    assert not heat(interface=inertial).quasi_static
    assert heat(interface=inertial, dynamics=Dynamics.QUASI_STATIC).quasi_static
    static = replace(inertial, quasi_static=True)
    assert heat(interface=static).quasi_static
    assert not heat(interface=static, dynamics=Dynamics.DYNAMIC).quasi_static


def test_dynamics_setting_needs_a_second_order_field() -> None:
    with pytest.raises(InvariantViolationError, match="dynamics applies to fields with a second"):
        heat(dynamics=Dynamics.DYNAMIC)


def test_generalized_alpha_is_refused_for_first_order_fields() -> None:
    span = TimeSpan(end=q("60 s"), step=q("1 s"))
    step = Transient(span, scheme=TimeScheme.GENERALIZED_ALPHA)
    problems = problems_of(studies=(Study(i("main"), (Stationary(), step)),))
    assert problems == (
        "study main, step 2: scheme generalized_alpha is for second-order fields; physics "
        "heat has first-order fields: choose backward_euler or crank_nicolson "
        "(second-order fields always use generalized-alpha)",
    )


def test_schemes_of_a_physics_with_an_algebraic_field() -> None:
    """The pressure of a flow (ADR 0033): no initial value, no Crank-Nicolson, and BDF2."""
    span = TimeSpan(end=q("60 s"), step=q("1 s"))
    flow = replace(
        TOY,
        variables=(
            FieldVariable(i("temperature"), "K"),
            FieldVariable(i("multiplier"), "Pa", time_order=0),
        ),
    )

    def problems(scheme: TimeScheme, interface: PhysicsInterface) -> str:
        steps = (Stationary(), Transient(span, scheme=scheme))
        try:
            model(physics=(heat(interface=interface),), studies=(Study(i("main"), steps),))
        except ModelValidationError as error:
            return " ".join(error.problems)
        return ""

    alone = (Transient(span),)
    text = " ".join(
        problems_of(physics=(heat(interface=flow),), studies=(Study(i("main"), alone),))
    )
    assert "initial value for temperature (or" in text
    assert problems(TimeScheme.BACKWARD_EULER, flow) == ""
    assert problems(TimeScheme.BDF2, flow) == ""
    assert "choose backward_euler or bdf2" in problems(TimeScheme.CRANK_NICOLSON, flow)
    assert problems(TimeScheme.CRANK_NICOLSON, TOY) == ""
    assert "bdf2 is not available for physics heat yet" in problems(TimeScheme.BDF2, TOY)


def test_quasi_static_physics_needs_no_initial_value() -> None:
    span = TimeSpan(end=q("60 s"), step=q("1 s"))
    static = heat(interface=replace(TOY, quasi_static=True))
    built = model(physics=(static,), studies=(Study(i("main"), (Transient(span),)),))
    assert built.physics[0].interface.quasi_static


def test_previous_step_must_solve_the_same_physics() -> None:
    other = PhysicsSetup(i("other"), PhysicsInterface(i("bare"), (FieldVariable(i("u"), ""),)))
    span = TimeSpan(end=q("60 s"), step=q("1 s"))
    problems = problems_of(
        physics=(heat(), other),
        studies=(
            Study(
                i("main"),
                (Stationary(physics=(i("other"),)), Transient(span, physics=(i("heat"),))),
            ),
        ),
    )
    assert problems == (
        "study main, step 2: physics heat needs an initial value for temperature "
        "(or a previous step that solves it)",
    )


def test_material_assignment_invariants() -> None:
    with pytest.raises(InvariantViolationError, match="at least one region"):
        MaterialAssignment(i("m"), LIVER, ())
    with pytest.raises(InvariantViolationError, match="repeats regions: a"):
        MaterialAssignment(i("m"), LIVER, (i("a"), i("a")))


# ----------------------------------------------------------------- needed by transient steps

TRANSIENT_TOY = replace(
    TOY,
    material_properties=(
        *TOY.material_properties,
        ParameterSpec(i("density"), "kg/m**3", required=False, needed_by_transient=True),
    ),
)
SPAN = TimeSpan(end=q("60 s"), step=q("1 s"))
WARM = (InitialCondition(i("temperature"), q("37 degC")),)


def transient_heat() -> PhysicsSetup:
    return heat(interface=TRANSIENT_TOY, initial_conditions=WARM)


def test_transient_step_needs_flagged_properties() -> None:
    problems = problems_of(
        physics=(transient_heat(),), studies=(Study(i("main"), (Transient(SPAN),)),)
    )
    assert problems == (
        "study main, step 1: physics heat: material bio/liver in region tissue lacks density "
        "(needed by transient steps)",
        "study main, step 1: physics heat: material metals/steel in region electrode lacks "
        "density (needed by transient steps)",
    )


def test_stationary_steps_do_not_need_flagged_properties() -> None:
    assert model(physics=(transient_heat(),), studies=(Study(i("main"), (Stationary(),)),))


def test_flagged_property_present_is_accepted() -> None:
    dense = material("x/dense", thermal_conductivity="1 W/(m*K)", density="1000 kg/m**3")
    assert model(
        materials=everywhere(dense),
        physics=(transient_heat(),),
        studies=(Study(i("main"), (Transient(SPAN),)),),
    )


def test_flagged_property_reported_once_across_steps_and_studies() -> None:
    problems = problems_of(
        materials=everywhere(LIVER),
        physics=(transient_heat(),),
        studies=(
            Study(i("a"), (Stationary(), Transient(SPAN), Transient(SPAN))),
            Study(i("b"), (Transient(SPAN),)),
        ),
    )
    assert problems == (
        "study a, step 2: physics heat: material bio/liver in region tissue lacks density "
        "(needed by transient steps)",
        "study a, step 2: physics heat: material bio/liver in region electrode lacks density "
        "(needed by transient steps)",
    )


def test_flagged_property_only_for_physics_in_the_transient_step() -> None:
    other = PhysicsSetup(i("other"), PhysicsInterface(i("bare"), (FieldVariable(i("u"), ""),)))
    assert model(
        physics=(transient_heat(), replace(other, initial_conditions=())),
        studies=(Study(i("main"), (Stationary(), Transient(SPAN, physics=(i("other"),)))),),
    )


def test_region_without_material_is_not_reported_twice() -> None:
    problems = problems_of(
        materials=(MaterialAssignment(i("liver"), LIVER, (i("tissue"),)),),
        physics=(transient_heat(),),
        studies=(Study(i("main"), (Transient(SPAN),)),),
    )
    assert problems == (
        "physics heat: region electrode has no material (needs thermal_conductivity)",
        "study main, step 1: physics heat: material bio/liver in region tissue lacks density "
        "(needed by transient steps)",
    )


def test_problems_carry_their_path_in_the_model() -> None:
    with pytest.raises(ModelValidationError) as info:
        model(physics=(heat(regions=(i("bone"),)),))
    error = info.value
    assert len(error.paths) == len(error.problems)
    located = dict(zip(error.problems, error.paths, strict=True))
    assert located["physics heat: unknown region bone; regions: tissue, electrode"] == (
        "physics",
        "heat",
        "regions",
    )


def test_plain_messages_have_no_path() -> None:
    error = ModelValidationError(["something is wrong", ("elsewhere", ("studies", "s"))])
    assert error.problems == ("something is wrong", "elsewhere")
    assert error.paths == ((), ("studies", "s"))


def _tabulated(points: tuple[str, str]) -> Material:
    from omphys.domain.materials import TabulatedModel

    table = TabulatedModel(
        i("temperature"), tuple(q(p) for p in points), (q("10 W/(m*K)"), q("30 W/(m*K)"))
    )
    return Material(
        MaterialId("x/table"),
        "x/table",
        (Property(i("thermal_conductivity"), table, i("book")),),
        (REF,),
    )


def test_table_points_must_have_the_dimension_of_the_solved_variable() -> None:
    problems = problems_of(materials=everywhere(_tabulated(("0", "100"))))
    assert problems == (
        "physics heat: material x/table in region tissue: the table of thermal_conductivity is "
        "in temperature, which has the dimension of 'K', but its points are 0",
        "physics heat: material x/table in region electrode: the table of thermal_conductivity "
        "is in temperature, which has the dimension of 'K', but its points are 0",
    )


def test_table_in_kelvin_or_celsius_is_accepted() -> None:
    model(materials=everywhere(_tabulated(("250 K", "600 K"))))
    model(materials=everywhere(_tabulated(("0 degC", "100 degC"))))


# ----------------------------------------------------------------- eigenvalue steps (ADR 0028)


def test_eigenvalue_step_on_a_first_order_physics() -> None:
    dense = material("x/dense", thermal_conductivity="1 W/(m*K)", density="1000 kg/m**3")
    # an eigenvalue step needs the mass properties, and its modes are no initial state
    problems = problems_of(
        materials=everywhere(dense),
        physics=(heat(interface=TRANSIENT_TOY),),
        studies=(Study(i("main"), (Eigenvalue(), Transient(SPAN))),),
    )
    assert problems == (
        "study main, step 2: physics heat needs an initial value for temperature "
        "(or a previous step that solves it)",
    )
    assert model(
        materials=everywhere(dense),
        physics=(heat(interface=TRANSIENT_TOY),),
        studies=(Study(i("main"), (Eigenvalue(),)),),
    )


def test_eigenvalue_step_needs_the_mass_properties() -> None:
    problems = problems_of(
        materials=everywhere(LIVER),
        physics=(heat(interface=TRANSIENT_TOY),),
        studies=(Study(i("main"), (Eigenvalue(),)),),
    )
    assert problems == (
        "study main, step 1: physics heat: material bio/liver in region tissue lacks density "
        "(needed by eigenvalue steps)",
        "study main, step 1: physics heat: material bio/liver in region electrode lacks "
        "density (needed by eigenvalue steps)",
    )


def test_eigen_step_types_follow_the_time_order() -> None:
    problems = problems_of(studies=(Study(i("main"), (Eigenfrequency(),)),))
    assert problems == (
        "study main, step 1: physics heat has a first-order time derivative of temperature; "
        "use an eigenvalue step for it",
    )
    inertial = replace(TOY, variables=(FieldVariable(i("temperature"), "K", time_order=2),))
    problems = problems_of(
        physics=(heat(interface=inertial),), studies=(Study(i("main"), (Eigenvalue(),)),)
    )
    assert problems == (
        "study main, step 1: physics heat has a second-order time derivative of temperature; "
        "use an eigenfrequency step for it",
    )
    assert model(
        physics=(heat(interface=inertial),), studies=(Study(i("main"), (Eigenfrequency(),)),)
    )


def test_eigen_step_refuses_a_quasi_static_physics() -> None:
    static = heat(interface=replace(TOY, quasi_static=True))
    problems = problems_of(physics=(static,), studies=(Study(i("main"), (Eigenvalue(),)),))
    assert problems == (
        "study main, step 1: physics heat has no time derivative (quasi-static), so it has no "
        "eigenvalues",
    )
