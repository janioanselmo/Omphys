"""Laws of material properties by name (ADR 0068): the law itself, the catalogue, the schema."""

from collections.abc import Mapping
from importlib.metadata import EntryPoint

import pytest

from omphys.application.dto.schema import PropertyDoc
from omphys.domain.physics import LawInput, Parameters, ParameterSpec, PropertyLaw
from omphys.domain.shared import DomainError, Identifier, Quantity, UnknownEntityError
from omphys.infrastructure.plugins import law_catalog
from omphys.infrastructure.plugins.law_catalog import property_law

K = Identifier("thermal_conductivity")


def _text(values: Mapping[str, str]) -> str:
    return f"{values['base']}*exp(-{values['depth']}/{values['scale']})"


GOOD = PropertyLaw(
    Identifier("good"),
    K,
    (ParameterSpec(Identifier("base"), "W/(m*K)"), ParameterSpec(Identifier("scale"), "m")),
    (LawInput(Identifier("depth"), "x"),),
    _text,
)
NOT_A_LAW = object()


def _given(**texts: str) -> Parameters:
    return Parameters(tuple((Identifier(k), Quantity.parse(v)) for k, v in texts.items()))


def test_a_law_becomes_an_expression_in_si() -> None:
    given = _given(base="2 W/(m*K)", scale="10 mm")
    assert GOOD.expand(K, given).text == "2.0[W/(m*K)]*exp(-(x)/0.01[m])"
    replaced = GOOD.expand(K, given, {"depth": "x + y"})
    assert replaced.text == "2.0[W/(m*K)]*exp(-(x + y)/0.01[m])"  # its parentheses are kept


@pytest.mark.parametrize(
    ("name", "given", "inputs", "message"),
    [
        ("density", {"base": "2 W/(m*K)", "scale": "1 m"}, {}, "gives thermal_conductivity"),
        (str(K), {"base": "2 W/(m*K)"}, {}, "scale"),
        (str(K), {"base": "2 W/(m*K)", "scale": "1 s"}, {}, "scale"),
        (str(K), {"base": "2 W/(m*K)", "scale": "1 m"}, {"depth": "x +"}, ""),
    ],
)
def test_values_that_are_refused(
    name: str, given: dict[str, str], inputs: dict[str, str], message: str
) -> None:
    with pytest.raises(DomainError, match=message):
        GOOD.expand(Identifier(name), _given(**given), inputs)


def test_a_name_is_declared_once() -> None:
    with pytest.raises(DomainError, match="declared more than once"):
        PropertyLaw(
            Identifier("twice"),
            K,
            (ParameterSpec(Identifier("depth"), "m"),),
            (LawInput(Identifier("depth"), "x"),),
            _text,
        )


@pytest.fixture
def _installed(monkeypatch: pytest.MonkeyPatch) -> None:
    found = [
        EntryPoint("good", f"{__name__}:GOOD", "test.laws"),
        EntryPoint("renamed", f"{__name__}:GOOD", "test.laws"),
        EntryPoint("wrong_type", f"{__name__}:NOT_A_LAW", "test.laws"),
        EntryPoint("broken", "no_such_module_xyz:THING", "test.laws"),
    ]
    monkeypatch.setattr(
        law_catalog, "entry_points", lambda group: found if group == "test.laws" else []
    )


@pytest.mark.usefixtures("_installed")
def test_the_catalogue_loads_a_law() -> None:
    assert property_law("good", "test.laws") is GOOD


@pytest.mark.usefixtures("_installed")
@pytest.mark.parametrize(
    ("name", "message"),
    [
        ("godo", "unknown property model 'godo'; installed: broken, good, .*good"),
        ("renamed", "does not point to a PropertyLaw of that name"),
        ("wrong_type", "does not point to a PropertyLaw of that name"),
        ("broken", "failed to load"),
    ],
)
def test_problems_of_the_catalogue(name: str, message: str) -> None:
    with pytest.raises(UnknownEntityError, match=message):
        property_law(name, "test.laws")


def test_the_schema_opens_only_the_blocks_with_a_model() -> None:
    schema = PropertyDoc.model_json_schema()
    assert schema["if"] == {"required": ["model"]}
    assert "model" in schema["else"]["propertyNames"]["enum"]
    assert "law_keys" not in schema["properties"]
    assert "law_keys" not in schema["else"]["propertyNames"]["enum"]
