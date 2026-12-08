"""Expressions and tables as parameter and initial values (ADR 0015): physics and model rules."""

import pytest

from omphys.domain.expressions import Dependence, Expression, ExpressionError, Table
from omphys.domain.geometry import Boundary, Geometry, Region, Space
from omphys.domain.materials import (
    ConstantModel,
    Extrapolation,
    Material,
    MaterialId,
    Property,
    Reference,
)
from omphys.domain.model import MaterialAssignment, ModelValidationError, SimulationModel
from omphys.domain.physics import (
    BoundaryCondition,
    BoundaryConditionKind,
    BoundaryConditionType,
    FieldVariable,
    InitialCondition,
    Parameters,
    ParameterSpec,
    PhysicsInterface,
    PhysicsSetup,
    Source,
    SourceType,
    check_initial_value,
    dependence_listing,
)
from omphys.domain.shared import Identifier, InvariantViolationError, Quantity, UnitError
from omphys.domain.study import Stationary, Study, TimeSpan, Transient

SPACE_TIME = frozenset({Dependence.SPACE, Dependence.TIME})
ANYTHING = frozenset(Dependence)


def i(name: str) -> Identifier:
    return Identifier(name)


def q(text: str) -> Quantity:
    return Quantity.parse(text)


def e(text: str) -> Expression:
    return Expression.parse(text)


def time_table(*points: str, extrapolation: Extrapolation = Extrapolation.CONSTANT) -> Expression:
    values = tuple(q(f"{n} W/m^3") for n in range(len(points)))
    return Expression.tabulated(
        Table("time", tuple(q(p) for p in points), values, extrapolation=extrapolation)
    )


TOY = PhysicsInterface(
    name=i("toy_heat"),
    variables=(
        FieldVariable(i("temperature"), "K", initial_varies_in=frozenset({Dependence.SPACE})),
    ),
    boundary_condition_types=(
        BoundaryConditionType(
            i("temperature"),
            BoundaryConditionKind.DIRICHLET,
            (ParameterSpec(i("temperature"), "K", varies_in=SPACE_TIME),),
        ),
        BoundaryConditionType(
            i("radiation"),
            BoundaryConditionKind.ROBIN,
            (
                ParameterSpec(
                    i("emissivity"),
                    "",
                    minimum=Quantity.dimensionless(0),
                    maximum=Quantity.dimensionless(1),
                    varies_in=ANYTHING,
                ),
                ParameterSpec(i("ambient_temperature"), "K"),  # constant only
            ),
        ),
    ),
    source_types=(
        SourceType(
            i("heat_source"), (ParameterSpec(i("power_density"), "W/m**3", varies_in=ANYTHING),)
        ),
    ),
)


# ----------------------------------------------------------------- ParameterSpec


def test_varies_in_is_empty_by_default_and_a_frozenset() -> None:
    assert ParameterSpec(i("p"), "K").varies_in == frozenset()
    spec = ParameterSpec(i("p"), "K", varies_in={Dependence.TIME})  # type: ignore[arg-type]
    assert spec.varies_in == frozenset({Dependence.TIME})


def test_a_constant_only_parameter_refuses_expressions() -> None:
    spec = ParameterSpec(i("ambient_temperature"), "K")
    with pytest.raises(ExpressionError, match="bc: ambient_temperature must be a constant value"):
        spec.check(e("300[K]"), context="bc")
    with pytest.raises(ExpressionError, match="does not take expressions or tables"):
        spec.check(time_table("0 s", "1 s"))


def test_expression_with_the_wrong_dimension_marks_the_whole_text() -> None:
    spec = ParameterSpec(i("temperature"), "K", varies_in=SPACE_TIME)
    with pytest.raises(ExpressionError) as caught:
        spec.check(e("5[K/min]*t*t"))
    assert caught.value.message == (
        "temperature must have the dimension of 'K' (K), the expression gives s*K"
    )
    assert caught.value.column == 1
    assert caught.value.excerpt.splitlines()[1] == "^" * len("5[K/min]*t*t")


def test_dependence_outside_varies_in_points_at_the_variable() -> None:
    spec = ParameterSpec(i("temperature"), "K", varies_in=SPACE_TIME)
    scope = TOY.scope()
    spec.check(e("300[K] + 1[K/m]*x + 1[K/s]*t"), scope=scope)
    with pytest.raises(ExpressionError) as caught:
        spec.check(e("300[K] + 0.1*temperature"), scope=scope)
    assert caught.value.message == (
        "temperature cannot vary in field; it may vary in: space, time"
    )
    assert caught.value.column == 14


def test_table_dependence_outside_varies_in_has_no_column() -> None:
    spec = ParameterSpec(i("power_density"), "W/m**3", varies_in=frozenset({Dependence.SPACE}))
    with pytest.raises(ExpressionError, match="src: power_density cannot vary in time") as c:
        spec.check(time_table("0 s", "1 s"), context="src")
    assert c.value.column is None


def test_table_values_are_bound_checked_but_expressions_are_not() -> None:
    spec = TOY.boundary_condition_types[1].parameters[0]  # emissivity in [0, 1]
    spec.check(e("2"))  # not provable statically (ADR 0015, answer 5)
    good = Table("time", (q("0 s"), q("1 s")), (q("0.2"), q("0.9")))
    spec.check(Expression.tabulated(good))
    bad = Table("time", (q("0 s"), q("1 s")), (q("0.2"), q("1.5")))
    with pytest.raises(InvariantViolationError, match=r"emissivity must be at most 1, got 1.5"):
        spec.check(Expression.tabulated(bad), context="radiation")


def test_table_with_the_wrong_value_dimension() -> None:
    spec = ParameterSpec(i("power_density"), "W/m**3", varies_in=ANYTHING)
    bad = Table("time", (q("0 s"), q("1 s")), (q("1 K"), q("2 K")))
    with pytest.raises(ExpressionError, match="its values have K") as caught:
        spec.check(Expression.tabulated(bad))
    assert caught.value.column is None


def test_dependence_listing() -> None:
    assert dependence_listing(frozenset()) == "nothing"
    assert dependence_listing(ANYTHING) == "space, time, field"


# ----------------------------------------------------------------- Parameters


def test_get_returns_constants_and_refuses_expressions() -> None:
    params = Parameters.of({"temperature": e("300[K] + 1[K/s]*t"), "other": q("1 K")})
    assert params.get("other") == q("1 K")
    with pytest.raises(InvariantViolationError, match="parameter temperature is not constant"):
        params.get("temperature")
    value = params.value("temperature")
    assert isinstance(value, Expression)
    assert value.text == "300[K] + 1[K/s]*t"
    assert params.value("other") == q("1 K")
    assert [str(name) for name, _ in params.varying] == ["temperature"]


# ----------------------------------------------------------------- PhysicsSetup


def setup(**overrides: object) -> PhysicsSetup:
    fields: dict[str, object] = {
        "label": i("heat"),
        "interface": TOY,
        "boundary_conditions": (
            BoundaryCondition(
                i("temperature"),
                (i("hot"),),
                Parameters.of({"temperature": e("min(20[degC] + 5[K/min]*t, 80[degC])")}),
            ),
        ),
    }
    fields.update(overrides)
    return PhysicsSetup(**fields)  # type: ignore[arg-type]


def test_setup_accepts_expressions_in_its_fields() -> None:
    s = setup(
        sources=(
            Source(
                i("heat_source"),
                parameters=Parameters.of({"power_density": e("1[W/(m^3*K)]*temperature")}),
            ),
        ),
        initial_conditions=(InitialCondition(i("temperature"), e("300[K] + 1[K/m]*z")),),
    )
    assert [(v.path, v.owner) for v in s.varying_values] == [
        (("boundary_conditions", 0, "temperature"), "boundary condition temperature"),
        (("sources", 0, "power_density"), "source heat_source"),
        (("initial", "temperature"), "initial value"),
    ]


def test_setup_reports_unknown_fields_in_expressions() -> None:
    params = Parameters.of({"power_density": e("1[W/(m^3*K)] * pressure")})
    with pytest.raises(ExpressionError, match="unknown variable 'pressure'"):
        setup(sources=(Source(i("heat_source"), parameters=params),))


def test_constant_values_are_not_varying() -> None:
    s = setup(
        boundary_conditions=(
            BoundaryCondition(
                i("temperature"), (i("hot"),), Parameters.of({"temperature": q("300 K")})
            ),
        ),
        initial_conditions=(InitialCondition(i("temperature"), q("300 K")),),
    )
    assert len(list(s.values())) == 2
    assert s.varying_values == ()


def test_initial_values_follow_initial_varies_in() -> None:
    variable = TOY.variables[0]
    check_initial_value(variable, e("300[K] + 1[K/m]*x"), scope=TOY.scope())
    with pytest.raises(ExpressionError, match="initial_temperature cannot vary in time"):
        check_initial_value(variable, e("300[K] + 1[K/s]*t"), scope=TOY.scope())
    with pytest.raises(UnitError, match="heat: initial temperature must have the dimension"):
        check_initial_value(variable, q("1 m"), context="heat")
    constant_only = FieldVariable(i("potential"), "V")
    with pytest.raises(ExpressionError, match="must be a constant value"):
        check_initial_value(constant_only, e("1[V]"))


def test_interface_scope() -> None:
    scope = TOY.scope(("x", "y"))
    assert scope.coordinates == ("x", "y")
    assert scope.names == ("x", "y", "t", "temperature")


# ----------------------------------------------------------------- SimulationModel


GEOMETRY = Geometry(Space.PLANE, (Region(i("plate")),), (Boundary(i("hot")),))
REF = Reference(i("book"), "Author, Title, 2020.")
PLATE = Material(
    MaterialId("m/plate"),
    "plate",
    (Property(i("thermal_conductivity"), ConstantModel(q("1 W/(m*K)")), i("book")),),
    (REF,),
)


def model(physics: PhysicsSetup, *steps: Stationary | Transient) -> SimulationModel:
    return SimulationModel(
        i("plate"),
        GEOMETRY,
        (MaterialAssignment(i("plate"), PLATE, (i("plate"),)),),
        (physics,),
        (Study(i("main"), steps or (Transient(TimeSpan(q("10 s"), q("1 s"))),)),),
    )


def problems(physics: PhysicsSetup, *steps: Stationary | Transient) -> list[tuple[str, object]]:
    with pytest.raises(ModelValidationError) as caught:
        model(physics, *steps)
    return list(zip(caught.value.problems, caught.value.paths, strict=True))


def initial() -> tuple[InitialCondition, ...]:
    return (InitialCondition(i("temperature"), q("300 K")),)


def test_model_accepts_time_dependence_in_a_transient_physics() -> None:
    model(setup(initial_conditions=initial()))


def test_model_reports_coordinates_outside_its_space() -> None:
    bc = BoundaryCondition(
        i("temperature"), (i("hot"),), Parameters.of({"temperature": e("300[K] + 1[K/m]*z")})
    )
    ((message, path),) = problems(setup(boundary_conditions=(bc,), initial_conditions=initial()))
    assert "physics heat, boundary condition temperature: temperature" in message
    assert "column 17: coordinate z does not exist in this model; coordinates: x, y" in message
    assert path == ("physics", "heat", "boundary_conditions", 0, "temperature")


def test_model_reports_time_dependence_without_a_transient_step() -> None:
    ((message, path),) = problems(setup(), Stationary())
    assert "varies in time, but no transient step solves physics heat" in message
    assert path == ("physics", "heat", "boundary_conditions", 0, "temperature")


def strict_source(*points: str) -> tuple[Source, ...]:
    table = time_table(*points, extrapolation=Extrapolation.ERROR)
    return (Source(i("heat_source"), parameters=Parameters.of({"power_density": table})),)


def test_time_table_with_error_extrapolation_must_cover_the_spans() -> None:
    model(setup(sources=strict_source("0 s", "10 s"), initial_conditions=initial()))
    ((message, path),) = problems(
        setup(sources=strict_source("0 s", "5 s"), initial_conditions=initial())
    )
    assert message == (
        "physics heat, source heat_source: power_density: its table covers 0 s to 5 s with "
        "extrapolation error, but study main, step 1 needs 0 s to 10 s"
    )
    assert path == ("physics", "heat", "sources", 0, "power_density")


def test_stationary_steps_use_the_end_of_the_previous_step() -> None:
    first = Transient(TimeSpan(q("10 s"), q("1 s")))
    physics = setup(sources=strict_source("0 s", "10 s"), initial_conditions=initial())
    model(physics, first, Stationary())  # t = 10 s, covered
    physics = setup(sources=strict_source("1 s", "10 s"), initial_conditions=initial())
    found = problems(physics, Stationary(), first)  # t = 0 s, then 0 s to 10 s
    assert [m.rsplit("needs ", 1)[1] for m, _ in found] == ["0 s to 0 s", "0 s to 10 s"]


def test_constant_extrapolation_needs_no_coverage() -> None:
    table = time_table("5 s", "6 s")
    sources = (Source(i("heat_source"), parameters=Parameters.of({"power_density": table})),)
    model(setup(sources=sources, initial_conditions=initial()))
