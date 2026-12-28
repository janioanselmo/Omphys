"""The messages of the check in the language of the interface (ADR 0073)."""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from typing import Any

import pytest

from omphys_gui.model import language
from omphys_gui.model.messages import Messages, in_language, read, translated
from omphys_gui.model.validation import Finding, Severity, validate


@pytest.fixture
def portuguese() -> Iterator[None]:
    language.use("pt_BR")
    yield
    language.use(language.ENGLISH)


@pytest.mark.usefixtures("portuguese")
@pytest.mark.parametrize(
    ("english", "expected"),
    [
        ("Field required", "campo obrigatório"),
        (
            "physics heat: region wall has no material (needs density, heat_capacity)",
            "física heat: a região wall não tem material (precisa de density, heat_capacity)",
        ),
        (
            "unknown parameter 'nope'; parameters: none",
            "o parâmetro 'nope' não existe; parâmetros: não há",
        ),
        (
            "Extra inputs are not permitted; did you mean min_size or max_size?",
            "esta chave não existe aqui; você quis dizer min_size ou max_size?",
        ),
        (
            "study main, step 1: solves flow, then heat",
            "estudo main, passo 1: resolve flow, depois heat",
        ),
        ("  heat reads T from flow (coupling a)", "  heat lê T de flow (acoplamento a)"),
        # The powers as the check writes them, and as the interface does.
        (
            "convection: h must have the dimension of 'W/(m**2*K)', got 5",
            "convection: h deve ter a dimensão de 'W/(m**2*K)'; recebido 5",
        ),
        (
            "convection: h must have the dimension of 'W/(m^2*K)', got 5 m^2",
            "convection: h deve ter a dimensão de 'W/(m^2*K)'; recebido 5 m^2",
        ),
    ],
)
def test_a_message_is_told_in_the_language(english: str, expected: str) -> None:
    assert in_language(english) == expected


@pytest.mark.usefixtures("portuguese")
@pytest.mark.parametrize(
    "name",
    [
        "'{0}'",
        "'{x!r} {'",
        "'has no material (needs'",
        "'a; did you mean b?'",
        "'or, then none'",
        '"it\'s"',
        r"'a \' b'",
        "'chapa única'",
        "none",
        "{0}",
    ],
)
def test_a_strange_name_is_copied_as_it_is(name: str) -> None:
    english = f"unknown parameter {name}; parameters: k, {name}; did you mean {name}?"
    assert in_language(english) == (
        f"o parâmetro {name} não existe; parâmetros: k, {name}; você quis dizer {name}?"
    )


@pytest.mark.usefixtures("portuguese")
@pytest.mark.parametrize(
    "message",
    [
        "something that no one has translated",
        "physics heat: something that no one has translated",
        "unknown parameter 'a'; parameters: k; something else",
        "Field required, and more",
        "a região wall não tem material",
        "",
    ],
)
def test_what_is_not_all_known_stays_in_english(message: str) -> None:
    assert in_language(message) == message


def test_a_message_read_in_two_ways_stays_in_english() -> None:
    texts = {"{0} of b": "b tem {0}", "a of {0}": "{0} com a"}
    said = Messages(texts, lambda word: word)
    assert said.translate("a of b") is None
    assert said.translate("c of b") == "b tem c"


def test_the_places_are_in_order() -> None:
    with pytest.raises(ValueError, match="in this order"):
        Messages({"{1} of {0}": ""}, lambda word: word)


def test_a_module_without_messages_is_left_in_english() -> None:
    assert read(["no_such_package:locales", "omphys_gui:nowhere", "omphys_gui:"], "pt_BR") == {}


def test_in_english_nothing_changes() -> None:
    finding = Finding(Severity.ERROR, "Field required", ("mesh",), 3)
    assert translated([finding]) == (finding,)
    assert in_language("Field required") == "Field required"


@pytest.mark.usefixtures("portuguese")
def test_a_finding_keeps_what_the_check_said() -> None:
    known = Finding(Severity.ERROR, "Field required", ("mesh",), 3, 4, "more")
    other = Finding(Severity.NOTE, "no one has translated this")
    told, same = translated([known, other])
    assert (told.message, told.detail) == ("campo obrigatório", "Field required\nmore")
    assert (told.path, told.line, told.column) == (("mesh",), 3, 4)
    assert same is other


@pytest.mark.usefixtures("portuguese")
def test_real_errors_are_told_and_many_of_them_quickly() -> None:
    wrong = "".join(f"  p{n}: {{type: nope{n}, regions: [r{n}]}}\n" for n in range(300))
    result = validate(f"schema_version: 1\nname: m\nmeshx: 1\nphysics:\n{wrong}")
    assert len(result.findings) >= 2
    start = time.perf_counter()
    told = translated(result.findings)
    seconds = time.perf_counter() - start
    assert all(new.message != old.message for new, old in zip(told, result.findings, strict=True))
    assert seconds < 2.0, f"{len(told)} findings took {seconds:.2f} s"


@pytest.mark.usefixtures("portuguese")
def test_what_is_missing_is_still_found_in_a_translated_check() -> None:
    from omphys.interfaces.api import model_schema
    from omphys_gui.model.missing import explained
    from omphys_gui.model.schema import SchemaIndex

    data = {
        "schema_version": 1,
        "name": "m",
        "geometry": {"space": "2d", "regions": ["wall"], "boundaries": ["hot"]},
        "physics": {"heat": {"type": "heat_transfer"}},
        "studies": {"s": {"steps": [{"type": "stationary"}]}},
    }
    result = validate(json.dumps(data))
    schema: Any = model_schema(modules=True, language="pt_BR")
    found = translated(explained(result.findings, SchemaIndex(schema), data, lambda _: None))
    assert 'Adicionar um material para a região "wall"' in [item.message for item in found]


@pytest.mark.usefixtures("portuguese")
def test_the_names_of_the_results_are_told_and_those_of_the_user_are_not() -> None:
    from omphys_gui.model.messages import field_words

    assert field_words("electric_field_norm") == "módulo do campo elétrico"
    assert field_words("cauchy_stress_xx") == "tensão de Cauchy xx"
    assert field_words("peak_field") == "peak field"


@pytest.mark.usefixtures("portuguese")
def test_the_tables_tell_the_names_of_the_modules_and_keep_those_of_the_user() -> None:
    from omphys_gui.model.plots import quantity_tables

    place = {"study": "s", "step": 1, "physics": "p", "region": "r", "value": 1.0}
    names = ["heat_flow", "membrane_frac_D2", "s_11_db", "force_x"]
    (table,) = quantity_tables({"region_quantities": [{**place, "name": n} for n in names]})
    assert [row[3] for row in table.rows] == names  # as a file has them
    assert [table.names["quantity"][name] for name in names] == [
        "fluxo de calor",
        "membrane_frac_D2",
        "S11 em dB",
        "força x",
    ]
    mode = {"study": "static", "step": 1, "physics": "p", "mode": 1, "flag": "static"}
    quantity = {"quantities": ["quality_factor"], "quality_factor": 9.0}
    (modes,) = quantity_tables({"modes": [mode, {**mode, **quantity}]})
    assert modes.names["flag"] == {"static": "estático"}
    assert "static" not in modes.words  # the study keeps its name
    assert modes.labels[-1] == "fator de qualidade"
    assert modes.header[-1] == "quality_factor"


@pytest.mark.usefixtures("portuguese")
def test_messages_in_a_row_are_told_when_all_are_known() -> None:
    start = "the preCICE configuration C:\\my models\\a.xml does not fit the model: "
    one = "participant A provides no mesh 'M' (interface i); meshes: N"
    two = "participant A must write 'T' on mesh N, but interface i does not"
    told = in_language(f"{start}{one}; {two}")
    assert told.startswith("a configuração do preCICE C:\\my models\\a.xml não combina")
    assert told.count("; ") == 2
    assert in_language(f"{start}{one}; something else") == f"{start}{one}; something else"
