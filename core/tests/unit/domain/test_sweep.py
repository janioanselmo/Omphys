"""Model parameters and sweeps in the domain (ADR 0031)."""

from __future__ import annotations

import pytest

from omphys.domain.expressions import Expression, ExpressionError, check, constant_value
from omphys.domain.shared import InvariantViolationError, Quantity
from omphys.domain.sweep import (
    MAX_POINTS,
    Combination,
    ModelParameter,
    Sweep,
    SweepAxis,
    check_against,
    check_parameter_name,
    evaluate,
    literal,
    quantity_text,
    substitute,
)


def q(text: str) -> Quantity:
    return Quantity.parse(text)


# --------------------------------------------------------------------------- names


@pytest.mark.parametrize("name", ["k", "L", "T_0", "_h", "k2"])
def test_valid_parameter_names(name: str) -> None:
    assert check_parameter_name(name) == name
    assert ModelParameter(name, q("1 m")).name == name


@pytest.mark.parametrize("name", ["x", "t", "pi", "exp", "if", "and", "time", "diff", "r"])
def test_reserved_names_are_refused(name: str) -> None:
    with pytest.raises(InvariantViolationError, match="expression language"):
        check_parameter_name(name)


@pytest.mark.parametrize("name", ["2k", "k-1", "k.1", "", "a" * 65])
def test_malformed_names_are_refused(name: str) -> None:
    with pytest.raises(InvariantViolationError):
        check_parameter_name(name)


# --------------------------------------------------------------------------- text


def test_literal_and_text_read_back_exactly() -> None:
    k = q("14.9 W/(m*K)")
    assert literal(k) == "(14.9[W/(m*K)])"
    assert Quantity.parse(str(quantity_text(k))) == k
    assert literal(Quantity.dimensionless(0.5)) == "(0.5)"
    assert quantity_text(Quantity.dimensionless(3)) == 3
    assert isinstance(quantity_text(Quantity.dimensionless(3)), int)
    assert quantity_text(Quantity.dimensionless(0.25)) == 0.25
    turn = Quantity.parse("90 deg")
    assert str(quantity_text(turn)).endswith(" rad")  # an angle keeps its unit
    assert Quantity.parse(str(quantity_text(turn))) == turn
    hot = Quantity.of(20, "degC")
    assert Quantity.parse(str(quantity_text(hot))) == hot  # absolute, in K


def test_substitute_replaces_only_parameter_names() -> None:
    values = {"T0": Quantity.of(20, "degC"), "G": q("2 K/m")}
    text = substitute("T0 + G*x + 5[K/min]*t + temperature*0", values)
    assert text == "(293.15[K]) + (2.0[K/m])*x + 5[K/min]*t + temperature*0"
    assert substitute("exp(-t/30[s])", values) == "exp(-t/30[s])"


def test_substituted_expression_keeps_its_meaning() -> None:
    values = {"L": q("10 cm"), "q0": q("2 MW/m^2")}
    expression = Expression.parse(substitute("q0 * exp(-(x/L)^2)", values))
    assert str(check(expression).dimension) == "W/m^2"


def test_evaluate_constant_expressions() -> None:
    values = {"L": q("10 cm"), "W": q("4 cm"), "n": Quantity.dimensionless(4)}
    assert evaluate("L/10", values) == q("1 cm")
    area = evaluate("L*W", values)
    assert area.si_unit == q("1 m^2").si_unit
    assert area.si_value == pytest.approx(0.004)
    assert evaluate("L/n", values).si_value == pytest.approx(0.025)
    assert evaluate("2*pi", values).si_value == pytest.approx(6.283185307179586)
    assert evaluate("L + 5[mm]", values).si_value == pytest.approx(0.105)


@pytest.mark.parametrize(
    ("text", "match"),
    [
        ("M/2", "unknown parameter 'M'; parameters: L"),
        ("L*x", "a \\$\\(...\\) value is a constant"),
        ("L + t", "a \\$\\(...\\) value is a constant"),
        ("L + 1[s]", "cannot add m and s"),
        ("L/0", "division by zero"),
    ],
)
def test_evaluate_refuses(text: str, match: str) -> None:
    with pytest.raises(ExpressionError, match=match):
        evaluate(text, {"L": q("10 cm")})


def test_evaluate_matches_the_checker() -> None:
    values = {"a": q("3 m")}
    direct = constant_value(Expression.parse("3[m]^2"))
    assert evaluate("a^2", values).si_value == direct


# --------------------------------------------------------------------------- axes


def test_linspace_includes_both_ends() -> None:
    axis = SweepAxis.linspace("L", q("5 cm"), q("20 cm"), 4)
    assert [v.si_value for v in axis.values] == pytest.approx([0.05, 0.1, 0.15, 0.2])
    assert axis.values[0] == q("5 cm")
    assert axis.values[-1] == q("20 cm")
    assert SweepAxis.linspace("L", q("5 cm"), q("20 cm"), 1).values == (q("5 cm"),)


def test_log_linspace_is_geometric() -> None:
    axis = SweepAxis.linspace("h", q("1 W/(m^2*K)"), q("1000 W/(m^2*K)"), 4, log=True)
    assert [v.si_value for v in axis.values] == pytest.approx([1, 10, 100, 1000])
    with pytest.raises(InvariantViolationError, match="positive"):
        SweepAxis.linspace("h", q("0 W/(m^2*K)"), q("1 W/(m^2*K)"), 3, log=True)


def test_stepped_range_reaches_stop_despite_round_off() -> None:
    axis = SweepAxis.stepped("L", q("0.1 m"), q("0.3 m"), q("0.1 m"))
    assert [v.si_value for v in axis.values] == pytest.approx([0.1, 0.2, 0.3])
    down = SweepAxis.stepped("L", q("1 m"), q("0 m"), q("-0.25 m"))
    assert len(down.values) == 5
    off_grid = SweepAxis.stepped("L", q("0 m"), q("1 m"), q("0.3 m"))
    assert [v.si_value for v in off_grid.values] == pytest.approx([0, 0.3, 0.6, 0.9])


def test_stepped_temperatures_take_a_difference() -> None:
    axis = SweepAxis.stepped("T0", Quantity.of(20, "degC"), Quantity.of(30, "degC"), q("5 K"))
    assert [v.si_value for v in axis.values] == pytest.approx([293.15, 298.15, 303.15])


@pytest.mark.parametrize(
    ("start", "stop", "step", "match"),
    [
        ("0 m", "1 m", "0 m", "non-zero"),
        ("0 m", "1 m", "-1 m", "point from start to stop"),
        ("0 m", "1 m", "1 s", "same dimension"),
        ("0 m", "1 s", "1 m", "same dimension"),
        ("0 m", "1 m", "1e-6 m", "more than"),
    ],
)
def test_stepped_range_errors(start: str, stop: str, step: str, match: str) -> None:
    with pytest.raises(InvariantViolationError, match=match):
        SweepAxis.stepped("L", q(start), q(stop), q(step))


def test_axis_errors() -> None:
    with pytest.raises(InvariantViolationError, match="at least one value"):
        SweepAxis("L", ())
    with pytest.raises(InvariantViolationError, match="different dimensions"):
        SweepAxis("L", (q("1 m"), q("1 s")))
    with pytest.raises(InvariantViolationError, match="num"):
        SweepAxis.linspace("L", q("1 m"), q("2 m"), 0)


# --------------------------------------------------------------------------- sweeps


def _axes() -> tuple[SweepAxis, SweepAxis]:
    k = SweepAxis("k", (q("10 W/(m*K)"), q("20 W/(m*K)")))
    length = SweepAxis("L", (q("1 m"), q("2 m"), q("3 m")))
    return k, length


def test_product_varies_the_last_axis_fastest() -> None:
    sweep = Sweep(_axes())
    points = sweep.points()
    assert sweep.size == len(points) == 6
    assert [p.index for p in points] == list(range(6))
    assert [(p.overrides["k"].si_value, p.overrides["L"].si_value) for p in points] == [
        (10, 1),
        (10, 2),
        (10, 3),
        (20, 1),
        (20, 2),
        (20, 3),
    ]
    assert sweep.folder(points[4]) == "point_004"
    assert sweep.describe() == "6 point(s): k (2 values) x L (3 values), product"


def test_zip_pairs_values() -> None:
    k, _ = _axes()
    length = SweepAxis("L", (q("1 m"), q("2 m")))
    sweep = Sweep((k, length), Combination.ZIP)
    assert sweep.size == 2
    assert [p.overrides["L"].si_value for p in sweep.points()] == [1, 2]
    with pytest.raises(InvariantViolationError, match="same number of values"):
        Sweep(_axes(), Combination.ZIP)


def test_sweep_errors() -> None:
    k, _ = _axes()
    with pytest.raises(InvariantViolationError, match="at least one"):
        Sweep(())
    with pytest.raises(InvariantViolationError, match="swept twice: k"):
        Sweep((k, k))
    big = SweepAxis.linspace("a", q("1 m"), q("2 m"), 200)
    with pytest.raises(InvariantViolationError, match=f"more than {MAX_POINTS}"):
        Sweep((big, SweepAxis.linspace("b", q("1 m"), q("2 m"), 51)))


def test_folder_width_grows_with_the_size() -> None:
    sweep = Sweep((SweepAxis.linspace("a", q("1 m"), q("2 m"), 2000),))
    assert sweep.folder(sweep.points()[7]) == "point_0007"


def test_check_against_declared_parameters() -> None:
    sweep = Sweep(_axes())
    check_against(sweep, {"k": q("15 W/(m*K)"), "L": q("10 cm")})
    with pytest.raises(InvariantViolationError, match="no such parameter"):
        check_against(sweep, {"k": q("15 W/(m*K)")})
    with pytest.raises(InvariantViolationError, match="declared in"):
        check_against(sweep, {"k": q("15 W/(m*K)"), "L": q("10 s")})


def test_grid_values_read_as_written() -> None:
    linear = SweepAxis.linspace("L", q("5 cm"), q("20 cm"), 4)
    assert [v.si_value for v in linear.values] == [0.05, 0.1, 0.15, 0.2]
    stepped = SweepAxis.stepped("L", q("0 m"), q("0.3 m"), q("0.1 m"))
    assert [v.si_value for v in stepped.values] == [0.0, 0.1, 0.2, 0.3]


def test_a_range_of_too_many_values_is_refused_before_it_is_made() -> None:
    """It used to fill the memory: the values were made first, and counted later."""
    one, two = Quantity.of(1, "m"), Quantity.of(2, "m")
    with pytest.raises(InvariantViolationError, match="1000000000 values, more than 10000"):
        SweepAxis.linspace("L", one, two, 10**9)
    with pytest.raises(InvariantViolationError, match="too many values, more than 10000"):
        SweepAxis.stepped("L", one, two, Quantity.of(1e-320, "m"))
    assert len(SweepAxis.linspace("L", one, two, 10_000).values) == 10_000
    assert (
        len(SweepAxis.stepped("L", Quantity.of(0, "m"), one, Quantity.of(1e-3, "m")).values)
        == 1001
    )
