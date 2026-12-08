"""Tests for the dimension checker, dependences, warnings and tables (ADR 0015)."""

from fractions import Fraction

import pytest

from omphys.domain.expressions import (
    Dependence,
    Expression,
    ExpressionError,
    Interpolation,
    Scope,
    Table,
    check,
    constant_value,
)
from omphys.domain.materials import Extrapolation
from omphys.domain.shared import (
    DIMENSIONLESS,
    Dimension,
    InvariantViolationError,
    Quantity,
    UnitError,
)

KELVIN = Dimension(temperature=Fraction(1))
METRE = Dimension(length=Fraction(1))
SECOND = Dimension(time=Fraction(1))
SCOPE_3D = Scope.of({"temperature": KELVIN}, ("x", "y", "z"))
SCOPE_2D = Scope.of({"temperature": KELVIN}, ("x", "y"))
SCOPE_AXI = Scope.of({"temperature": KELVIN}, ("r", "z"))


def dim(unit: str) -> Dimension:
    return Quantity.of(1, unit, difference=True).dimension


def checked(text: str, scope: Scope = SCOPE_3D):  # type: ignore[no-untyped-def]
    return check(Expression.parse(text), scope)


def q(text: str) -> Quantity:
    return Quantity.parse(text)


# ----------------------------------------------------------------- dimensions


@pytest.mark.parametrize(
    ("text", "unit"),
    [
        ("min(20[degC] + 5[K/min]*t, 80[degC])", "K"),
        ("2[MW/m^2] * exp(-((x - 5[cm])^2 + (y - 5[cm])^2) / (1[cm])^2)", "W/m^2"),
        ("1.32[W/(m^1.75*K^1.25)] * (abs(temperature - 20[degC]) / 0.1[m])^0.25", "W/(m^2*K)"),
        ("20[degC] + 10[K/m]*z", "K"),
        ("sqrt(x^2 + y^2)", "m"),
        ("(1[m^2])^0.5", "m"),
        ("x^(1/2) * x^(1/2)", "m"),
        ("x^-1", "1/m"),
        ("x^(2*2)", "m^4"),
        ("atan2(y, x)", ""),
        ("sin(2*pi*t/10[s])", ""),
        ("log(temperature/1[K])", ""),
        ("tanh(x/1[m]) + cos(1) + tan(0)", ""),
        ("if(t < 1[min] and temperature > 300[K], 1[W/m^3], 0[W/m^3])", "W/m^3"),
        ("max(x, y, z)", "m"),
        ("-x", "m"),
        ("2^(t/1[s])", ""),
        ("pi", ""),
    ],
)
def test_dimension_of_valid_expressions(text: str, unit: str) -> None:
    assert checked(text).dimension == dim(unit)


@pytest.mark.parametrize(
    ("text", "column", "message"),
    [
        ("20[degC] + 5[K/min]", 10, "cannot add K and K/s"),
        ("x - t", 3, "cannot subtract s from m"),
        ("x < t", 3, "cannot compare m with s"),
        ("exp(-t/tau)", 8, "unknown variable 'tau'"),
        ("exp(t)", 5, "the argument of exp must be dimensionless, got s"),
        ("log(temperature)", 5, "the argument of log must be dimensionless, got K"),
        ("sin(x)", 5, "the argument of sin must be dimensionless"),
        ("x^y", 3, "an exponent must be dimensionless, got m"),
        ("x^(t/1[s])", 4, "the exponent must be a constant number"),
        ("min(x, t)", 8, "the arguments of min must have the same dimension, got m and s"),
        ("atan2(y, t)", 10, "the arguments of atan2 must have the same dimension"),
        ("if(t < 1[s], 1[m], 1[s])", 20, "the two values of if must have the same dimension"),
        ("if(1, 2, 3)", 4, "expected a condition"),
        ("(x < 1[m]) + 1", 2, "a condition (true or false) cannot be used as a number"),
        ("not x", 5, "expected a condition"),
        ("1 and t < 1[s]", 1, "expected a condition"),
        ("x < 1[m]", 1, "a condition (true or false) cannot be used as a number"),
        ("1/(2-2)", 2, "division by zero"),
        ("time", 1, "time is written t in expressions"),
        ("pressure", 1, "unknown variable 'pressure'; variables: x, y, z, t, temperature"),
    ],
)
def test_dimension_errors_point_at_the_problem(text: str, column: int, message: str) -> None:
    with pytest.raises(ExpressionError) as caught:
        checked(text)
    assert message in caught.value.message
    assert caught.value.column == column


def test_the_adr_error_example() -> None:
    with pytest.raises(ExpressionError) as caught:
        checked("20[degC] + 5[K/min]")
    assert str(caught.value) == "column 10: cannot add K and K/s"
    assert caught.value.excerpt == "20[degC] + 5[K/min]\n         ^"


def test_coordinates_follow_the_space() -> None:
    assert checked("x + y", SCOPE_2D).dimension == METRE
    assert checked("r * z", SCOPE_AXI).dimension == METRE**2
    with pytest.raises(ExpressionError, match="coordinate z does not exist in this model") as c:
        checked("x + z", SCOPE_2D)
    assert c.value.column == 5
    with pytest.raises(ExpressionError, match="coordinates: r, z"):
        checked("x", SCOPE_AXI)


def test_fields_must_be_in_the_scope() -> None:
    with pytest.raises(ExpressionError, match="unknown variable 'temperature'"):
        check(Expression.parse("temperature"))


# ----------------------------------------------------------------- dependences


@pytest.mark.parametrize(
    ("text", "dependences"),
    [
        ("20[degC]", set()),
        ("pi * 2", set()),
        ("x + y", {Dependence.SPACE}),
        ("t * 1[m/s]", {Dependence.TIME}),
        ("temperature", {Dependence.FIELD}),
        ("if(t < 1[s], x, z)", {Dependence.SPACE, Dependence.TIME}),
        ("temperature * x / t", {Dependence.SPACE, Dependence.TIME, Dependence.FIELD}),
    ],
)
def test_dependences(text: str, dependences: set[Dependence]) -> None:
    assert checked(text).depends_on == frozenset(dependences)
    assert Expression.parse(text).depends_on() == frozenset(dependences)


def test_variables_and_fields() -> None:
    e = Expression.parse("temperature * x / t + temperature * pi")
    assert e.variables == ("t", "temperature", "x")
    assert e.fields == ("temperature",)


def test_constant_value() -> None:
    assert constant_value(Expression.parse("2 * 3[m] + 1[cm]")) == pytest.approx(6.01)
    assert constant_value(Expression.parse("min(1, 2) + sqrt(4) + exp(0)")) == pytest.approx(4)
    assert constant_value(Expression.parse("x")) is None
    assert constant_value(Expression.parse("exp(1000)")) is None  # overflow: not folded
    assert constant_value(Expression.parse("(-8)^(1/3)")) is None  # not real


# ----------------------------------------------------------------- [degC] warnings


@pytest.mark.parametrize(
    ("text", "column"),
    [
        ("temperature + 5[degC]", 15),
        ("5[degC] + temperature", 1),
        ("20[degC] + 5[degC]", 12),
        ("5[K/min]*t - 20[degC]", 14),
        ("max(temperature, 20[degC]) + 5[degF]", 30),
    ],
)
def test_absolute_literal_added_to_a_temperature_warns(text: str, column: int) -> None:
    (warning,) = checked(text).warnings
    assert warning.column == column
    assert "is an absolute temperature" in warning.message
    assert "[K] or" in warning.message and "[delta_deg" in warning.message
    assert warning.excerpt.splitlines()[1].index("^") == column - 1


@pytest.mark.parametrize(
    "text",
    [
        "20[degC] + 5[K/min]*t",
        "temperature - 20[degC]",
        "20[degC] - temperature",
        "temperature + 5[K]",
        "temperature + 5[delta_degC]",
        "min(20[degC] + 5[K/min]*t, 80[degC])",
        "20[degC] + 10[K/m]*z",
        "1[W/(m^2*K)] * (temperature - 20[degC])",
    ],
)
def test_intended_temperature_expressions_do_not_warn(text: str) -> None:
    assert checked(text).warnings == ()


def test_the_warning_suggests_a_difference() -> None:
    (warning,) = checked("temperature + 5[degC]").warnings
    assert warning.message == (
        "5[degC] is an absolute temperature (278.15 K) added to another absolute temperature; "
        "for a difference write 5[K] or 5[delta_degC]"
    )
    assert str(warning).startswith("column 15: ")


# ----------------------------------------------------------------- tables


def table(variable: str = "time", **kw: object) -> Table:
    points = kw.pop("points", (q("0 s"), q("30 s"), q("1 min")))
    values = kw.pop("values", (q("0 W/m^3"), q("1 MW/m^3"), q("0 W/m^3")))
    return Table(variable, points, values, **kw)  # type: ignore[arg-type]


def test_table_in_time() -> None:
    t = table(interpolation=Interpolation.PREVIOUS, extrapolation=Extrapolation.ERROR)
    e = Expression.tabulated(t)
    assert e.table is t
    assert e.text == ""
    assert str(e) == "table in time (3 points)"
    result = check(e, SCOPE_3D)
    assert result.dimension == dim("W/m^3")
    assert result.depends_on == {Dependence.TIME}
    assert constant_value(e) is None


def test_table_in_a_field_and_in_a_coordinate() -> None:
    in_field = table("temperature", points=(q("300 K"), q("400 K"), q("500 K")))
    assert check(Expression.tabulated(in_field), SCOPE_3D).depends_on == {Dependence.FIELD}
    in_x = table("x", points=(q("0 m"), q("1 cm"), q("2 cm")))
    assert check(Expression.tabulated(in_x), SCOPE_3D).depends_on == {Dependence.SPACE}


@pytest.mark.parametrize(
    ("variable", "points", "message"),
    [
        ("t", None, "written time"),
        ("pressure", None, "a table cannot be in 'pressure'; it may be in: time, x, y, z"),
        ("z", None, "must have the dimension m, got 0 s"),
        ("time", (q("0 m"), q("1 m"), q("2 m")), "must have the dimension s"),
    ],
)
def test_table_variable_errors(variable: str, points: object, message: str) -> None:
    t = table(variable) if points is None else table(variable, points=points)
    with pytest.raises(ExpressionError) as caught:
        check(Expression.tabulated(t), SCOPE_3D)
    assert message in str(caught.value)
    assert caught.value.column is None


def test_z_table_in_a_2d_model_is_refused() -> None:
    t = table("z", points=(q("0 m"), q("1 m"), q("2 m")))
    with pytest.raises(ExpressionError, match="a table cannot be in 'z'"):
        check(Expression.tabulated(t), SCOPE_2D)


@pytest.mark.parametrize(
    ("kw", "error", "message"),
    [
        ({"points": (q("0 s"),), "values": (q("1 W/m^3"),)}, InvariantViolationError, "two"),
        ({"values": (q("1 W/m^3"), q("2 W/m^3"))}, InvariantViolationError, "3 points but 2"),
        ({"points": (q("0 s"), q("2 s"), q("1 s"))}, InvariantViolationError, "increasing"),
        ({"points": (q("0 s"), q("0 s"), q("1 s"))}, InvariantViolationError, "increasing"),
        ({"points": (q("0 s"), q("1 m"), q("2 s"))}, UnitError, "points"),
        ({"values": (q("1 W/m^3"), q("1 K"), q("1 W/m^3"))}, UnitError, "values"),
    ],
)
def test_table_invariants(kw: dict[str, object], error: type[Exception], message: str) -> None:
    with pytest.raises(error, match=message):
        table(**kw)


def test_dimensionless_table() -> None:
    t = table(values=(Quantity.dimensionless(0.1), Quantity.dimensionless(0.9), q("0.5")))
    assert check(Expression.tabulated(t)).dimension == DIMENSIONLESS
