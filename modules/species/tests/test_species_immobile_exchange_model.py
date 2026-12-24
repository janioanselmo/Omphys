"""The source ``immobile_exchange`` in a model file: what it declares and what it refuses."""

from pathlib import Path

import pytest

from omphys.domain.expressions import Scope, check
from omphys.domain.physics import StateCoupling
from omphys.domain.shared import Quantity
from omphys.interfaces.api import validate

EXAMPLE = Path(__file__).parents[3] / "examples" / "species" / "sorption_in_a_slab" / "model.yaml"
SOURCE = "capacity: 1000 mol/m^3        # n"


def _problems(tmp_path: Path, *changes: tuple[str, str]) -> list[str]:
    text = EXAMPLE.read_text(encoding="utf-8")
    for old, new in changes:
        assert old in text
        text = text.replace(old, new, 1)
    path = tmp_path / "model.yaml"
    path.write_text(text, encoding="utf-8")
    return [str(p) for p in validate(path).problems]


def test_the_model_gets_an_implicit_state_variable() -> None:
    report = validate(EXAMPLE)
    assert report.ok, [str(p) for p in report.problems]
    assert report.model is not None
    [state] = report.model.state_variables
    assert (str(state.name), str(state.physics)) == ("sorbed", "uptake")
    assert state.coupling is StateCoupling.IMPLICIT and state.affine
    assert state.origin == ("physics", "uptake", "sources", 0)
    density = Quantity.of(1, "mol/m^3").dimension
    scope = Scope.of({"c": density, "sorbed": density})
    assert check(state.rate, scope).dimension == state.rate_dimension
    assert state.steady is not None
    assert check(state.steady, scope).dimension == density


def test_the_default_name_follows_the_species(tmp_path: Path) -> None:
    changes = (
        ("field: sorbed ", "regions: slab # "),
        ("c + sorbed", "c + c_immobile"),
    )
    assert _problems(tmp_path, *changes) == []


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ([("1000 mol/m^3 ", "6e23 1/m^3 ")], "capacity must have the dimension of 'mol/m**3'"),
        ([("4e-3 m^3/(mol*s)", "4e-3 1/s")], "capture_constant must have the dimension"),
        ([("release_constant: 1 1/s", "release_constant: -1 1/s")], "at least 0 1/s"),
        ([("release_constant: 1 1/s", "")], "missing parameters release_constant"),
        (
            [(SOURCE, "capacity: 1 mol/m^3\n        initial_concentration: 2 mol/m^3")],
            "initial_concentration (2 mol/m**3) is greater than capacity",
        ),
        (
            [("1000 mol/m^3 ", '{expression: "2*sorbed"} ')],
            "capacity reads sorbed; the values of an exchange may not depend",
        ),
        (
            [("1000 mol/m^3 ", '{expression: "5[s]"} ')],
            "capacity must have the dimension of 'mol/m**3', the expression gives",
        ),
        (
            [("field: sorbed ", "field: c "), ("c + sorbed", "c")],
            "c is a solved field; choose another name",
        ),
        ([("field: sorbed ", "field: a-b "), ("c + sorbed", "c")], "not a valid name"),
        ([("field: sorbed ", "field: exp "), ("c + sorbed", "c")], "not a valid name"),
        (
            [
                (
                    "      - type: immobile_exchange",
                    "      - {type: immobile_exchange, field: sorbed, capacity: 1 mol/m^3, "
                    "capture_constant: 1 m^3/(mol*s), release_constant: 1 1/s}\n"
                    "      - type: immobile_exchange",
                )
            ],
            "sorbed is declared more than once; name it with field in the source",
        ),
    ],
)
def test_what_is_refused(tmp_path: Path, changes: list[tuple[str, str]], expected: str) -> None:
    problems = _problems(tmp_path, *changes)
    assert any(expected in p for p in problems), problems


def test_the_values_may_follow_the_temperature_and_tables(tmp_path: Path) -> None:
    changes = (
        ("release_constant: 1 1/s", 'release_constant: {expression: "exp(-x/1[mm])/1[s]"}'),
        (
            "capture_constant: 4e-3 m^3/(mol*s)",
            "capture_constant: {table: {time: [0 s, 9 s], value: [0 m^3/(mol*s), 1 m^3/(mol*s)]}}",
        ),
    )
    assert _problems(tmp_path, *changes) == []
