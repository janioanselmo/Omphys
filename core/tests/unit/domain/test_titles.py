"""What a person reads for a name of the model file (ADR 0036)."""

from __future__ import annotations

import pytest

from omphys.domain.physics import (
    BoundaryConditionKind,
    BoundaryConditionType,
    ParameterSpec,
    PhysicsOption,
    SourceType,
)
from omphys.domain.shared import Identifier, InvariantViolationError
from omphys.domain.shared.titles import check_area, check_title, choice_title, title_from


@pytest.mark.parametrize(
    ("name", "title"),
    [
        ("heat_transfer", "Heat transfer"),
        ("velocity_x", "Velocity, x"),
        ("2d_axisymmetric", "2D axisymmetric"),
        ("xdmf", "XDMF"),
        ("e1", "E1"),
        ("k", "k"),
        ("SPMe", "SPMe"),
        ("_", "_"),
        ("", ""),
    ],
)
def test_a_title_made_from_a_name(name: str, title: str) -> None:
    assert title_from(name) == title


def test_choices() -> None:
    assert [choice_title(c) for c in ("lu", "box", "true", "false", "neo_hookean")] == [
        "lu",
        "Box",
        "Yes",
        "No",
        "Neo hookean",
    ]


@pytest.mark.parametrize("title", [" Heat", "Heat ", "Heat\ntransfer", "x" * 41])
def test_a_title_is_one_short_line(title: str) -> None:
    with pytest.raises(InvariantViolationError, match="a title is one line"):
        check_title(title, "physics heat")
    with pytest.raises(InvariantViolationError, match="parameter k"):
        ParameterSpec(Identifier("k"), "W/(m*K)", title=title)


def test_a_choice_title_needs_the_choice() -> None:
    with pytest.raises(InvariantViolationError, match="which is no choice"):
        PhysicsOption(Identifier("model"), ("a",), "a", choice_titles=(("b", "B"),))


def test_an_area_is_a_lowercase_name() -> None:
    check_area("", "physics heat")
    check_area("heat", "physics heat")
    with pytest.raises(InvariantViolationError, match="an area is a lowercase name"):
        check_area("Heat transfer", "physics heat")


@pytest.mark.parametrize(
    ("words", "why"),
    [
        (("",), "one to a few lowercase words"),
        (("Voltage",), "one to a few lowercase words"),
        (("heat  loss",), "one to a few lowercase words"),
        (("voltage", "voltage"), "given once"),
        (("electric",), "not a word of the title"),
    ],
)
def test_a_synonym_adds_a_word(words: tuple[str, ...], why: str) -> None:
    name = Identifier("electric_potential")
    with pytest.raises(InvariantViolationError, match=why):
        SourceType(name, (), synonyms=words)
    assert SourceType(name, (), synonyms=("voltage", "wall plug")).synonyms == (
        "voltage",
        "wall plug",
    )
    with pytest.raises(InvariantViolationError, match="not a word of the title"):
        SourceType(name, (), title="Voltage (V)", synonyms=("voltage",))


def test_a_symbol_is_a_lowercase_name() -> None:
    name = Identifier("clamp")
    kind = BoundaryConditionKind.DIRICHLET
    assert BoundaryConditionType(name, kind, (), symbol="fixed").symbol == "fixed"
    for symbol in ("Fixed", "a support", "2d"):
        with pytest.raises(InvariantViolationError, match="a symbol is a lowercase name"):
            BoundaryConditionType(name, kind, (), symbol=symbol)
