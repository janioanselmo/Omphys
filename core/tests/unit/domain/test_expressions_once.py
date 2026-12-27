"""An expression is immutable: its tree is parsed, walked and checked once (calls, not time)."""

import copy
import gc
import pickle
from collections import Counter
from collections.abc import Callable
from fractions import Fraction
from typing import Any

import pytest

from omphys.domain.expressions import (
    Expression,
    ExpressionError,
    Scope,
    check,
    checker,
    nodes,
    parser,
)
from omphys.domain.shared import Dimension
from omphys.interfaces.api import validate_text

KELVIN = Dimension(temperature=Fraction(1))
METRE = Dimension(length=Fraction(1))
AMOUNT = Dimension(amount=Fraction(1), length=Fraction(-3))


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch) -> Counter[str]:
    """Count the parses, walks and whole checks of trees."""
    found: Counter[str] = Counter()

    def counted(module: Any, name: str) -> None:
        original: Callable[..., Any] = getattr(module, name)

        def wrapper(*args: Any) -> Any:
            found[name] += 1
            return original(*args)

        monkeypatch.setattr(module, name, wrapper)

    counted(parser, "parse")
    counted(nodes, "walk")
    counted(checker, "_check")
    return found


def test_the_tree_is_walked_once(calls: Counter[str]) -> None:
    value = Expression.parse("x*diff(a, x) + b*t/1[s] + 0.5*a")
    for _ in range(3):
        assert value.variables == ("a", "b", "t", "x")
        assert value.fields == ("a", "b")
        assert value.derivatives == (("a", "x"),)
        assert value.tests == ()
        assert value.external == ()
        assert len(value.depends_on()) == 3
    assert calls["walk"] == 1


def test_a_check_that_passes_is_not_repeated_for_an_equivalent_scope(calls: Counter[str]) -> None:
    value = Expression.parse("2*a + 3*a*x/1[m]")
    one = check(value, Scope.of({"a": KELVIN, "b": METRE}))
    assert one.dimension == KELVIN
    # Another order, other fields, other coordinates and derivatives it does not mention.
    assert check(value, Scope.of({"c": METRE, "a": KELVIN}, ("x", "y"), derivatives=("a",))) == one
    assert calls["_check"] == 1
    # The same name with another meaning is another check.
    assert check(value, Scope.of({"a": METRE})).dimension == METRE
    assert calls["_check"] == 2


@pytest.mark.parametrize(
    ("text", "good", "bad", "message"),
    [
        ("a*y", Scope.of({"a": KELVIN}), Scope.of({"a": KELVIN}, ("x",)), "coordinate y"),
        ("a", Scope.of({"a": KELVIN}), Scope.of({"b": KELVIN}), "unknown variable 'a'"),
        ("a + 1[K]", Scope.of({"a": KELVIN}), Scope.of({"a": METRE}), "cannot add"),
        (
            "diff(a, x)",
            Scope.of({"a": KELVIN}, derivatives=("a",)),
            Scope.of({"a": KELVIN, "b": KELVIN}, derivatives=("b",)),
            "not allowed here; only of: b",
        ),
        (
            "diff(a, y)",
            Scope.of({"a": KELVIN}, derivatives=("a",)),
            Scope.of({"a": KELVIN}, ("x",), derivatives=("a",)),
            "coordinate y does not exist",
        ),
        (
            "norm(grad(a))",
            Scope.of({"a": KELVIN}, derivatives=("a",)),
            Scope.of({"a": KELVIN, "b": KELVIN}, derivatives=("b",)),
            "grad of 'a' is not allowed",
        ),
        (
            "a*test(a)",
            Scope.of({"a": KELVIN}, tests=("a",)),
            Scope.of({"a": KELVIN}),
            "only in the weak form",
        ),
        (
            "a",
            Scope.of({"a": KELVIN}),
            Scope.of({"a": KELVIN}, tests=("a",)),
            "must hold the test function",
        ),
    ],
)
def test_a_scope_that_refuses_still_refuses_after_one_that_passed(
    text: str, good: Scope, bad: Scope, message: str
) -> None:
    value = Expression.parse(text)
    check(value, good)
    for _ in range(2):
        with pytest.raises(ExpressionError, match=message.replace("(", r"\(")):
            check(value, bad)
    check(value, good)


def test_warnings_are_given_again() -> None:
    value = Expression.parse("a + 5[degC]")
    scope = Scope.of({"a": KELVIN})
    assert len(check(value, scope).warnings) == 1
    assert check(value, scope).warnings == check(value, scope).warnings


def test_a_text_in_use_is_shared_and_then_forgotten() -> None:
    text = "1.25*x + 0.125*y"
    value = Expression.parse(text)
    assert Expression.parse(text) is value
    assert text in nodes._PARSED
    del value
    gc.collect()
    assert text not in nodes._PARSED


def test_what_is_kept_is_not_part_of_the_value() -> None:
    value = Expression.parse("a*x")
    fresh = Expression(value.root, value.text)
    check(value, Scope.of({"a": KELVIN}))
    assert value == fresh
    assert hash(value) == hash(fresh)
    assert repr(value) == repr(fresh)
    for other in (copy.deepcopy(value), pickle.loads(pickle.dumps(value))):
        assert other == value
        assert other.variables == ("a", "x")


def test_an_expression_with_external_data_is_read_and_checked_anew() -> None:
    value = Expression.parse("2*a")
    assert check(value, Scope.of({"a": KELVIN})).dimension == KELVIN
    bound = value.with_external({"a": METRE})
    assert bound.variables == ()
    assert [datum.name for datum in bound.external] == ["a"]
    assert check(bound).dimension == METRE


def coupled_species(n: int) -> str:
    """Return a model where every one of n species has a source that reads all of them."""
    names = [f"c{i}" for i in range(n)]
    blocks = []
    for i, name in enumerate(names):
        total = " + ".join(names)
        blocks.append(
            f"""
  {name}:
    type: species_transport
    field: {name}
    sources:
      - type: species_source
        regions: body
        production_rate: {{expression: "{i + 1}[1/s]*({total})"}}
    initial:
      {name}: {{expression: "{i + 1}[mol/m^3]*(1 + x/1[mm])"}}"""
        )
    return f"""
schema_version: 1
name: coupled
geometry:
  space: 2d
  regions: [body]
  boundaries: [walls]
  source:
    primitive: rectangle
    size: [1 mm, 1 mm]
    sides: {{walls: [xmin, xmax, ymin, ymax]}}
mesh: {{max_size: 0.5 mm}}
materials:
  medium: {{regions: body, properties: {{diffusivity: 1e-9 m^2/s}}}}
physics:{"".join(blocks)}
studies:
  main:
    coupling_strategy: monolithic
    steps:
      - type: transient
        span: {{end: 2 s, step: 1 s}}
"""


@pytest.mark.parametrize("n", [2, 6])
def test_validate_parses_walks_and_checks_each_expression_once(
    n: int, calls: Counter[str]
) -> None:
    pytest.importorskip("omphys_species")
    report = validate_text(coupled_species(n))
    assert report.ok, report.problems
    assert calls == {"parse": 2 * n, "walk": 2 * n, "_check": 2 * n}
