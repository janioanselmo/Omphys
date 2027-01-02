"""The language of the interface, without Qt (ADR 0073)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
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
    assert language.choose("en", ["pt-BR"]) == "en"  # an explicit choice wins
    assert language.choose("system", ["pt-BR"]) == "pt_BR"
    assert language.choose("system", ["pt-PT", "en-US"]) == "pt_BR"
    assert language.choose("system", ["en-GB", "pt-BR"]) == "en"
    assert language.choose("system", ["es-MX", "en-US"]) == "es"
    assert language.choose("es", ["pt-BR"]) == "es"
    assert language.choose("klingon", ["de-DE"]) == "en"
    monkeypatch.setattr(language, "INCOMPLETE", frozenset({"pt_BR"}))
    assert language.choose("system", ["pt-BR"]) == "en"
    assert language.choose("pt_BR", ["de-DE"]) == "pt_BR"


def test_english_until_another_is_asked_for() -> None:
    assert language.current() == "en"
    assert language.tr("Mode") == language.tr("Mode")
    assert language.tr("Value") == "Value"


@pytest.mark.usefixtures("portuguese")
def test_a_text_that_is_not_translated_stays_in_english() -> None:
    assert language.current() == "pt_BR"
    assert language.tr("Value") == "Valor"
    assert language.tr("No such text") == "No such text"


def test_spanish_and_english_where_it_lacks_a_text(monkeypatch: pytest.MonkeyPatch) -> None:
    language.use("es")
    try:
        assert language.tr("Mesh") == "Malla"
        assert language.tr("No such text") == "No such text"
        monkeypatch.setattr(language, "files", lambda _: Path("no_such_folder"))
        language.use("es")  # without its file
        assert language.current() == "es" and language.tr("Mesh") == "Mesh"
    finally:
        language.use(language.ENGLISH)


def test_the_titles_of_the_modules_in_spanish() -> None:
    from omphys.interfaces.api import model_schema

    schema: Any = model_schema(modules=True, language="es")
    found = everything(Catalog(SchemaIndex(schema)), {})
    titles = {entry.title for entry in search(found, "heat transfer")}
    assert "Transferencia de calor" in titles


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


@pytest.mark.usefixtures("portuguese")
def test_the_table_of_a_sweep_shows_its_words_and_keeps_the_file() -> None:
    from omphys_gui.model.sweep import FAILED, SweepPoint, points_table

    table = points_table(
        [SweepPoint(1, "p/point_001", FAILED, {"k": 2.0}, {}, ("why",))], [("k", "m")]
    )
    assert table.labels == ("ponto", "pasta", "estado", "k [m]", "mensagem")
    assert table.header == ("point", "folder", "status", "k [m]", "message")
    assert table.words[table.rows[0][2]] == "falhou"


@pytest.mark.usefixtures("portuguese")
def test_the_groups_of_an_entry_and_the_reasons_follow_the_language() -> None:
    from omphys.interfaces.api import model_schema
    from omphys_gui.model.outline import outline

    model = {"studies": {"steady": {"steps": [{"type": "stationary"}]}}}
    studies = next(node for node in outline(model) if node.path == ("studies",))
    assert studies.children[0].children[0].label == "Passos"
    schema: Any = model_schema(modules=True, language="pt_BR")
    refused = {entry.refusal for entry in everything(Catalog(SchemaIndex(schema)), {})}
    assert "precisa de Transferência de calor no modelo" in refused


def test_the_processes_of_the_preview_and_the_video_get_the_language(tmp_path: Path) -> None:
    from omphys_gui.model.geometry import preview_command
    from omphys_gui.model.video import job_command

    assert preview_command(tmp_path, tmp_path)[-1] == "en"
    language.use("pt_BR")
    try:
        assert preview_command(tmp_path, tmp_path)[-1] == "pt_BR"
        assert job_command(tmp_path, tmp_path)[-1] == "pt_BR"
    finally:
        language.use(language.ENGLISH)


@pytest.mark.usefixtures("portuguese")
def test_the_count_and_the_words_of_the_problems_follow_the_language() -> None:
    from omphys_gui.model.validation import Finding, Severity, ValidationResult

    error = Finding(Severity.ERROR, "x")
    assert error.help == "erro: x"
    missing = Finding(Severity.MISSING, "y")
    found = ValidationResult((error, missing, missing))
    assert found.summary() == "1 erro, faltam 2 (0.00 s)"
    assert ValidationResult().summary() == "válido (0.00 s)"


def test_the_menus_that_add_have_no_english_word_left() -> None:
    from omphys.interfaces.api import model_schema
    from omphys_gui.model.nodes import BLOCKS, ENTRIES, Catalog
    from omphys_gui.model.schema import SchemaIndex

    data: Any = {
        "geometry": {"space": "2d", "regions": ["a"], "boundaries": ["l", "r"]},
        "physics": {"heat": {"type": "heat_transfer"}},
        "studies": {"s": {"steps": [{"type": "transient"}]}},
    }

    def titles(schema: Any) -> dict[str, str]:
        catalog = Catalog(SchemaIndex(schema))
        offers = [o for section in ENTRIES for o in catalog.entries(data, section)]
        offers += [o for block in BLOCKS for o in catalog.parts(data, block)]
        return {offer.name: offer.title for offer in offers}

    english = titles(model_schema(modules=True))
    language.use("pt_BR")
    try:
        said = titles(model_schema(modules=True, language="pt_BR"))
    finally:
        language.use("en")
    assert said["periodic"] == "Periódica"
    same = {name for name, title in said.items() if english[name] == title}
    assert same <= {"precice"}, same  # the name of a program


def test_every_choice_keeps_its_title_where_two_schemas_name_them() -> None:
    from omphys_gui.model.schema import merge

    key = "x-omphys-titles"
    both = merge({key: {"a": "A", "b": "B"}}, {key: {"a": "One"}})
    assert both[key] == {"a": "One", "b": "B"}
