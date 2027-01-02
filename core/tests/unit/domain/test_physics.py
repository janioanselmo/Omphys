"""Tests for the physics abstractions, using a toy heat-like physics defined here.

The core must not ship concrete physics, so the example interface lives in the test.
"""

import pytest

from omphys.domain.physics import (
    BoundaryCondition,
    BoundaryConditionKind,
    BoundaryConditionType,
    Discretization,
    FieldRank,
    FieldVariable,
    InitialCondition,
    Parameters,
    ParameterSpec,
    PhysicsInterface,
    PhysicsSetup,
    Source,
    SourceType,
    check_parameters,
)
from omphys.domain.physics.variables import initial_target
from omphys.domain.shared import (
    Identifier,
    InvariantViolationError,
    Quantity,
    UnitError,
    UnknownEntityError,
)


def i(name: str) -> Identifier:
    return Identifier(name)


def q(text: str) -> Quantity:
    return Quantity.parse(text)


def spec(name: str, unit: str, **kw: object) -> ParameterSpec:
    return ParameterSpec(i(name), unit, **kw)  # type: ignore[arg-type]


TOY = PhysicsInterface(
    name=i("toy_heat"),
    variables=(FieldVariable(i("temperature"), "K"),),
    boundary_condition_types=(
        BoundaryConditionType(
            i("temperature"), BoundaryConditionKind.DIRICHLET, (spec("temperature", "K"),)
        ),
        BoundaryConditionType(
            i("heat_flux"), BoundaryConditionKind.NEUMANN, (spec("heat_flux", "W/m**2"),)
        ),
        BoundaryConditionType(
            i("convection"),
            BoundaryConditionKind.ROBIN,
            (
                spec("heat_transfer_coefficient", "W/(m**2*K)", minimum=q("0 W/(m**2*K)")),
                spec("external_temperature", "K"),
            ),
        ),
        BoundaryConditionType(
            i("radiation"),
            BoundaryConditionKind.ROBIN,
            (
                spec("emissivity", "", minimum=q("0"), maximum=q("1")),
                spec("ambient_temperature", "K", required=False),
            ),
        ),
    ),
    source_types=(SourceType(i("heat_source"), (spec("power_density", "W/m**3"),)),),
    material_properties=(spec("thermal_conductivity", "W/(m*K)"),),
)


def bc(type_: str, boundaries: tuple[str, ...], **params: str) -> BoundaryCondition:
    return BoundaryCondition(
        i(type_),
        tuple(i(b) for b in boundaries),
        Parameters.of({k: q(v) for k, v in params.items()}),
    )


def heat_source(*regions: str, power: str = "1 W/m**3") -> Source:
    return Source(
        i("heat_source"),
        tuple(i(r) for r in regions),
        Parameters.of({"power_density": q(power)}),
    )


def setup(**overrides: object) -> PhysicsSetup:
    fields: dict[str, object] = {"label": i("heat"), "interface": TOY}
    fields.update(overrides)
    return PhysicsSetup(**fields)  # type: ignore[arg-type]


# ----------------------------------------------------------------- ParameterSpec / Parameters


def test_parameter_spec_checks_dimension_and_bounds() -> None:
    emissivity = spec("emissivity", "", minimum=q("0"), maximum=q("1"))
    emissivity.check(q("0.9"))
    with pytest.raises(InvariantViolationError, match="at most 1"):
        emissivity.check(q("1.5"))
    with pytest.raises(InvariantViolationError, match="at least 0"):
        emissivity.check(q("-0.1"))
    with pytest.raises(UnitError, match="bc: emissivity must have the dimension"):
        emissivity.check(q("1 m"), context="bc")


def test_parameter_spec_accepts_compatible_units() -> None:
    spec("h", "W/(m**2*K)").check(q("10 W/(m**2*degC)"))
    spec("t", "K").check(q("20 degC"))


@pytest.mark.parametrize(
    ("kw", "error"),
    [
        ({"unit": "blorp"}, UnitError),
        ({"unit": "K", "minimum": q("1 m")}, UnitError),
        ({"unit": "K", "minimum": q("10 K"), "maximum": q("1 K")}, InvariantViolationError),
        ({"unit": "K", "needed_by_transient": True}, InvariantViolationError),
    ],
)
def test_parameter_spec_invariants(kw: dict[str, object], error: type) -> None:
    with pytest.raises(error):
        ParameterSpec(i("x"), **kw)  # type: ignore[arg-type]


def test_parameter_spec_needed_by_transient() -> None:
    assert not spec("k", "W/(m*K)").needed_by_transient
    rho = spec("rho", "kg/m**3", required=False, needed_by_transient=True)
    assert rho.needed_by_transient
    assert not rho.required
    with pytest.raises(InvariantViolationError, match="only to optional parameters"):
        spec("rho", "kg/m**3", needed_by_transient=True)


def test_parameters_behave_like_a_small_mapping() -> None:
    params = Parameters.of({"b": q("2 m"), i("a"): q("1 m")})
    assert params.names == (i("a"), i("b"))
    assert list(params) == [i("a"), i("b")]
    assert len(params) == 2
    assert "a" in params
    assert i("b") in params
    assert "c" not in params
    assert 3 not in params
    assert params.get("b") == q("2 m")
    assert params == Parameters.of({"a": q("1 m"), "b": q("2 m")})
    assert len(Parameters()) == 0


def test_parameters_unknown_name() -> None:
    with pytest.raises(UnknownEntityError, match="no parameter 'z'; given: a"):
        Parameters.of({"a": q("1 m")}).get("z")


def test_parameters_reject_repeats() -> None:
    with pytest.raises(InvariantViolationError, match="more than once"):
        Parameters(((i("a"), q("1 m")), (i("a"), q("2 m"))))


def test_check_parameters() -> None:
    specs = (spec("a", "m"), spec("b", "s", required=False))
    check_parameters(Parameters.of({"a": q("1 m")}), specs, context="ctx")
    with pytest.raises(InvariantViolationError, match="ctx: missing parameters a"):
        check_parameters(Parameters.of({"b": q("1 s")}), specs, context="ctx")
    with pytest.raises(InvariantViolationError, match="unknown parameters c; accepted: a, b"):
        check_parameters(Parameters.of({"a": q("1 m"), "c": q("1 m")}), specs, context="ctx")
    with pytest.raises(UnitError):
        check_parameters(Parameters.of({"a": q("1 s")}), specs, context="ctx")


# ----------------------------------------------------------------- Variables and conditions


def test_field_variable() -> None:
    temperature = FieldVariable(i("temperature"), "degC")
    assert temperature.si_unit == "K"
    assert temperature.rank is FieldRank.SCALAR
    assert FieldVariable(i("displacement"), "mm", FieldRank.VECTOR).si_unit == "m"
    with pytest.raises(UnitError):
        FieldVariable(i("x"), "blorp")


def test_field_variable_time_order() -> None:
    assert FieldVariable(i("temperature"), "K").time_order == 1
    assert FieldVariable(i("u"), "m", FieldRank.VECTOR, time_order=2).time_order == 2
    assert FieldVariable(i("p"), "Pa", time_order=0).rate is None  # algebraic (ADR 0033)
    for wrong in (-1, 3, 1.0, True):
        with pytest.raises(InvariantViolationError, match="time_order must be 0, 1 or 2"):
            FieldVariable(i("u"), "m", time_order=wrong)  # type: ignore[arg-type]


def test_a_total_and_its_density_do_not_share_a_boundary() -> None:
    def kind(name: str, unit: str, of: str | None = None) -> BoundaryConditionType:
        return BoundaryConditionType(
            i(name),
            BoundaryConditionKind.NEUMANN,
            (spec("value", unit),),
            total_of=None if of is None else i(of),
        )

    def physics(*types: BoundaryConditionType) -> PhysicsInterface:
        return PhysicsInterface(
            name=i("toy"),
            variables=(FieldVariable(i("temperature"), "K"),),
            boundary_condition_types=types,
        )

    def given(name: str, unit: str, *boundaries: str) -> BoundaryCondition:
        names = tuple(i(b) for b in boundaries)
        return BoundaryCondition(i(name), names, Parameters.of({"value": q(f"1 {unit}")}))

    toy = physics(kind("flux", "W/m**2"), kind("power", "W", "flux"))
    PhysicsSetup(
        i("toy"),
        toy,
        boundary_conditions=(given("flux", "W/m**2", "a"), given("power", "W", "b", "c")),
    )
    with pytest.raises(InvariantViolationError, match="boundary b has power and also flux; give"):
        PhysicsSetup(
            i("toy"),
            toy,
            boundary_conditions=(given("flux", "W/m**2", "a", "b"), given("power", "W", "b")),
        )
    for of in ("nothing", "power"):
        with pytest.raises(InvariantViolationError, match=f"power is the total of {of}, which"):
            physics(kind("power", "W", of))


def test_boundary_condition_kind() -> None:
    assert BoundaryConditionKind.DIRICHLET.is_essential
    assert not BoundaryConditionKind.NEUMANN.is_essential
    assert not BoundaryConditionKind.ROBIN.is_essential


def test_boundary_condition_needs_unique_boundaries() -> None:
    with pytest.raises(InvariantViolationError, match="at least one boundary"):
        BoundaryCondition(i("temperature"), ())
    with pytest.raises(InvariantViolationError, match="boundary more than once"):
        BoundaryCondition(i("temperature"), (i("a"), i("a")))


def test_source_regions_unique() -> None:
    assert Source(i("heat_source")).regions == ()
    with pytest.raises(InvariantViolationError, match="region more than once"):
        Source(i("heat_source"), (i("a"), i("a")))


def test_types_reject_repeated_parameters() -> None:
    with pytest.raises(InvariantViolationError, match="parameter more than once"):
        BoundaryConditionType(
            i("x"), BoundaryConditionKind.NEUMANN, (spec("a", "m"), spec("a", "m"))
        )
    with pytest.raises(InvariantViolationError, match="parameter more than once"):
        SourceType(i("x"), (spec("a", "m"), spec("a", "m")))


# ----------------------------------------------------------------- PhysicsInterface


def test_interface_lookups() -> None:
    assert TOY.variable("temperature").unit == "K"
    assert TOY.boundary_condition_type("convection").kind is BoundaryConditionKind.ROBIN
    assert TOY.source_type("heat_source").name == i("heat_source")


def test_interface_unknown_names_list_options() -> None:
    with pytest.raises(UnknownEntityError, match="no field 'pressure'; fields: temperature"):
        TOY.variable("pressure")
    with pytest.raises(UnknownEntityError, match="available: temperature, heat_flux, conv"):
        TOY.boundary_condition_type("symmetry")
    with pytest.raises(UnknownEntityError, match="no source 'joule'; available: heat_source"):
        TOY.source_type("joule")


def test_interface_needs_a_variable() -> None:
    with pytest.raises(InvariantViolationError, match="at least one field variable"):
        PhysicsInterface(i("empty"), ())


def test_interface_rejects_repeated_names() -> None:
    with pytest.raises(InvariantViolationError, match="repeats field variables: t"):
        PhysicsInterface(i("p"), [FieldVariable(i("t"), "K"), FieldVariable(i("t"), "K")])
    with pytest.raises(InvariantViolationError, match="repeats material properties: k"):
        PhysicsInterface(
            i("p"),
            (FieldVariable(i("t"), "K"),),
            material_properties=[spec("k", "W")] * 2,
        )


def test_quasi_static_interface_has_no_transient_property() -> None:
    variables = (FieldVariable(i("v"), "V"),)
    assert not PhysicsInterface(i("p"), variables).quasi_static
    assert PhysicsInterface(i("p"), variables, quasi_static=True).quasi_static
    stored = spec("density", "kg/m**3", required=False, needed_by_transient=True)
    with pytest.raises(InvariantViolationError, match=r"quasi-static, so no property.*density"):
        PhysicsInterface(i("p"), variables, material_properties=(stored,), quasi_static=True)


# ----------------------------------------------------------------- PhysicsSetup


def test_valid_setup() -> None:
    heat = setup(
        regions=[i("tissue"), i("electrode")],
        boundary_conditions=[
            bc("temperature", ("inlet",), temperature="37 degC"),
            bc(
                "convection",
                ("skin", "wall"),
                heat_transfer_coefficient="10 W/(m**2*K)",
                external_temperature="20 degC",
            ),
            bc("radiation", ("skin",), emissivity="0.9"),
        ],
        sources=[heat_source("tissue", power="1 MW/m**3")],
        initial_conditions=[InitialCondition(i("temperature"), q("37 degC"))],
    )
    assert heat.referenced_boundaries == (i("inlet"), i("skin"), i("wall"))
    assert heat.referenced_regions == (i("electrode"), i("tissue"))
    assert isinstance(heat.boundary_conditions, tuple)


def test_empty_setup_is_valid() -> None:
    heat = setup()
    assert heat.referenced_boundaries == ()
    assert heat.referenced_regions == ()


def test_source_regions_count_as_referenced() -> None:
    heat = setup(sources=[heat_source("core", power="1 W/m**3")])
    assert heat.referenced_regions == (i("core"),)


def test_unknown_boundary_condition_type() -> None:
    with pytest.raises(UnknownEntityError, match="no boundary condition 'symmetry'"):
        setup(boundary_conditions=[bc("symmetry", ("a",))])


def test_boundary_condition_parameters_are_checked() -> None:
    with pytest.raises(InvariantViolationError, match="convection: missing"):
        setup(
            boundary_conditions=[
                bc("convection", ("a",), heat_transfer_coefficient="1 W/(m**2*K)")
            ]
        )
    with pytest.raises(UnitError, match="temperature must have the dimension"):
        setup(boundary_conditions=[bc("temperature", ("a",), temperature="5 m")])
    with pytest.raises(InvariantViolationError, match="emissivity must be at most 1"):
        setup(boundary_conditions=[bc("radiation", ("a",), emissivity="2")])


def test_essential_condition_excludes_others_on_the_same_boundary() -> None:
    with pytest.raises(
        InvariantViolationError,
        match="essential condition temperature and also heat_flux",
    ):
        setup(
            boundary_conditions=[
                bc("temperature", ("a",), temperature="300 K"),
                bc("heat_flux", ("a", "b"), heat_flux="1 W/m**2"),
            ]
        )


def test_same_condition_type_twice_on_a_boundary() -> None:
    with pytest.raises(InvariantViolationError, match="boundary a gets heat_flux more than once"):
        setup(
            boundary_conditions=[
                bc("heat_flux", ("a",), heat_flux="1 W/m**2"),
                bc("heat_flux", ("a",), heat_flux="2 W/m**2"),
            ]
        )


def test_natural_conditions_may_combine() -> None:
    setup(
        boundary_conditions=[
            bc("heat_flux", ("a",), heat_flux="1 W/m**2"),
            bc("radiation", ("a",), emissivity="0.5"),
        ]
    )


def test_unknown_source_type() -> None:
    with pytest.raises(UnknownEntityError, match="no source 'joule'"):
        setup(sources=[Source(i("joule"))])


def test_source_parameters_are_checked() -> None:
    with pytest.raises(
        InvariantViolationError, match="heat_source: missing parameters power_density"
    ):
        setup(sources=[Source(i("heat_source"))])


def test_source_must_stay_inside_physics_regions() -> None:
    with pytest.raises(InvariantViolationError, match="bone are outside the physics regions"):
        setup(
            regions=[i("tissue")],
            sources=[heat_source("bone", power="1 W/m**3")],
        )


def test_setup_rejects_repeated_regions() -> None:
    with pytest.raises(InvariantViolationError, match="regions more than once: a"):
        setup(regions=[i("a"), i("a")])


def test_initial_conditions() -> None:
    with pytest.raises(UnknownEntityError, match="no field 'pressure'"):
        setup(initial_conditions=[InitialCondition(i("pressure"), q("1 bar"))])
    with pytest.raises(UnitError, match="initial temperature must have the dimension"):
        setup(initial_conditions=[InitialCondition(i("temperature"), q("1 m"))])
    with pytest.raises(InvariantViolationError, match="initial value for temperature"):
        setup(
            initial_conditions=[
                InitialCondition(i("temperature"), q("300 K")),
                InitialCondition(i("temperature"), q("310 K")),
            ]
        )


# ----------------------------------------------------------------- Discretization (ADR 0017)


def test_discretization_defaults_to_p1() -> None:
    assert Discretization().degree == 1
    assert str(Discretization(3)) == "P3"
    assert Discretization(2) == Discretization(2)


def test_discretization_quadrature_degree() -> None:
    assert Discretization(2).quadrature_degree is None
    assert Discretization(2, quadrature_degree=4).quadrature_degree == 4
    assert Discretization(2, quadrature_degree=4) != Discretization(2)
    with pytest.raises(InvariantViolationError, match="quadrature degree must be at least 1"):
        Discretization(2, quadrature_degree=0)


@pytest.mark.parametrize(
    ("degree", "message"),
    [
        (0, "element degree must be at least 1, got 0"),
        (-1, "at least 1"),
        (2.0, "element degree must be a whole number, got 2.0"),
        (True, "whole number, got True"),
        ("2", "whole number, got '2'"),
    ],
)
def test_discretization_rejects_bad_degrees(degree: object, message: str) -> None:
    with pytest.raises(InvariantViolationError, match=message):
        Discretization(degree)  # type: ignore[arg-type]


def test_interface_offers_p1_by_default() -> None:
    assert TOY.degrees == (1,)
    TOY.check_discretization(Discretization())
    with pytest.raises(
        InvariantViolationError,
        match=r"physics heat: physics toy_heat does not offer element degree 2; degrees: 1$",
    ):
        TOY.check_discretization(Discretization(2), context="physics heat")


@pytest.mark.parametrize(
    ("degrees", "message"),
    [
        ((), "must offer at least one element degree"),
        ((1, 0), "p: element degree must be at least 1, got 0"),
        ((1, 1.5), "p: element degree must be a whole number"),
        ((1, 2, 2), "repeats element degrees: 2"),
    ],
)
def test_interface_degrees_invariants(degrees: tuple[int, ...], message: str) -> None:
    with pytest.raises(InvariantViolationError, match=message):
        PhysicsInterface(i("p"), (FieldVariable(i("t"), "K"),), degrees=degrees)


def test_setup_checks_the_degree_against_the_interface() -> None:
    assert setup().discretization == Discretization(1)
    wide = PhysicsInterface(
        i("toy_heat"), (FieldVariable(i("temperature"), "K"),), degrees=[3, 1, 2]
    )
    assert wide.degrees == (3, 1, 2)
    assert setup(interface=wide, discretization=Discretization(3)).discretization.degree == 3
    with pytest.raises(
        InvariantViolationError,
        match="physics heat: physics toy_heat does not offer element degree 4; degrees: 1, 2, 3",
    ):
        setup(interface=wide, discretization=Discretization(4))
    with pytest.raises(InvariantViolationError, match="does not offer element degree 2"):
        setup(discretization=Discretization(2))


def test_initial_targets_of_fields_components_and_rates() -> None:
    u = FieldVariable(i("u"), "m", FieldRank.VECTOR, time_order=2)
    theta = FieldVariable(i("theta"), "K")
    variables = (u, theta)
    whole = initial_target(variables, "u")
    assert (whole.variable, whole.rate, whole.component, whole.unit) == (u, False, None, "m")
    component = initial_target(variables, "u_y")
    assert (component.rate, component.component) == (False, "y")
    assert u.rate == i("u_rate")
    rate = initial_target(variables, "u_rate_z")
    assert (rate.rate, rate.component, rate.unit) == (True, "z", "(m)/s")
    assert theta.rate is None
    named = FieldVariable(i("d"), "m", FieldRank.VECTOR, time_order=2, rate_name=i("speed"))
    assert initial_target((named,), "speed_x").rate
    with pytest.raises(UnknownEntityError, match="no field 'theta_x'"):
        initial_target(variables, "theta_x")  # a scalar has no components
    with pytest.raises(UnknownEntityError, match="no field 'theta_rate'"):
        initial_target(variables, "theta_rate")  # nor a first-order field a rate
    with pytest.raises(UnknownEntityError, match="no field 'u_w'"):
        initial_target(variables, "u_w")
    with pytest.raises(InvariantViolationError, match="only a second-order field"):
        FieldVariable(i("t"), "K", rate_name=i("t_dot"))
