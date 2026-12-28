"""The language of the interface, without Qt (ADR 0073)."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest

from omphys_gui.model import language
from omphys_gui.model.nodes import Catalog
from omphys_gui.model.schema import SchemaIndex
from omphys_gui.model.search import everything, search


@pytest.fixture
def portuguese() -> Iterator[None]:
    language.use("pt_BR")
    yield
    language.use(language.ENGLISH)


def test_choice(monkeypatch: pytest.MonkeyPatch) -> None:
    assert language.choose("pt_BR", ["en-US"]) == "pt_BR"
    assert language.choose("en", ["pt-BR"]) == "en"
    assert language.choose("system", ["pt-BR"]) == "en"  # not complete yet
    monkeypatch.setattr(language, "INCOMPLETE", frozenset())
    assert language.choose("system", ["pt-PT", "en-US"]) == "pt_BR"
    assert language.choose("system", ["en-GB", "pt-BR"]) == "en"
    assert language.choose("klingon", ["de-DE"]) == "en"


def test_english_until_another_is_asked_for() -> None:
    assert language.current() == "en"
    assert language.tr("Mode") == language.tr("Mode")
    assert language.tr("Value") == "Value"


@pytest.mark.usefixtures("portuguese")
def test_a_text_that_is_not_translated_stays_in_english() -> None:
    assert language.current() == "pt_BR"
    assert language.tr("Value") == "Valor"
    assert language.tr("No such text") == "No such text"


@pytest.fixture(scope="module")
def entries() -> Any:
    from omphys.interfaces.api import model_schema

    schema: Any = model_schema(modules=True, language="pt_BR")
    data = {"geometry": {"dimension": 3}, "physics": {"solid": {"type": "solid_mechanics"}}}
    return everything(Catalog(SchemaIndex(schema)), data)


@pytest.mark.parametrize(
    ("typed", "title"),
    [
        ("engaste", "Engaste"),
        ("fixed support", "Engaste"),
        ("clamp", "Engaste"),
        ("convecção", "Convecção"),
        ("CONVECCAO", "Convecção"),
        ("convection", "Convecção"),
        ("transferencia de calor", "Transferência de calor"),
        ("heat transfer", "Transferência de calor"),
        ("transient", "Transiente"),
    ],
)
def test_the_search_finds_both_languages(entries: Any, typed: str, title: str) -> None:
    assert title in [entry.title for entry in search(entries, typed)]


@pytest.mark.usefixtures("portuguese")
def test_the_texts_of_constants_follow_the_language() -> None:
    from omphys_gui.model.outline import outline
    from omphys_gui.model.plots import quantity_tables

    labels = [node.label for node in outline({"probes": {}})]
    assert {"Modelo", "Malha", "Sondas"} <= set(labels)
    rows = [{"study": "s", "step": 1, "physics": "heat", "name": "heat_flow", "value": 1.0}]
    (table,) = quantity_tables({"boundary_quantities": rows})
    assert (table.title, table.labels[0]) == ("Grandezas no contorno", "estudo")
    assert table.header[0] == "study"  # what a file written from it has
    catalog = Catalog(SchemaIndex({"properties": {}}))
    assert "Material da biblioteca" in [entry.title for entry in everything(catalog, {})]
