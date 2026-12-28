"""The complete schema with its titles and descriptions in another language (ADR 0073)."""

from __future__ import annotations

import copy
from typing import Any

from omphys.application.dto.localized_schema import localized_schema, schema_texts

SCHEMA: dict[str, Any] = {
    "$defs": {
        "flux": {
            "description": "Heat through a boundary, ``q``.",
            "x-omphys-title": "Heat flux",
            "x-omphys-synonyms": ["loss"],
            "properties": {
                "type": {"const": "heat_flux"},
                "q": {"title": "Q", "description": "Its value.", "default": "Its value."},
                "max_size": {"title": "Max Size", "anyOf": [{"description": "Its value."}]},
            },
        },
        "wall": {"properties": {"type": {"const": "wall"}}},
    },
    "properties": {
        "kind": {
            "enum": ["heat_flux", "wall"],
            "x-omphys-titles": {"heat_flux": "Heat flux"},
            "x-omphys-synonyms": {"wall": ["solid"]},
        },
        "scheme": {"enum": ["direct", "iterative"]},
    },
}


def test_titles_descriptions_and_choices_are_translated() -> None:
    before = copy.deepcopy(SCHEMA)
    texts = {
        "Heat flux": "Fluxo de calor",
        "Its value.": "O valor.",
        "Max size": "Tamanho máximo",
        "Wall": "Parede",
        "Direct": "Direto",
    }
    out = localized_schema(SCHEMA, texts)
    assert before == SCHEMA
    flux = out["$defs"]["flux"]
    assert flux["x-omphys-title"] == "Fluxo de calor"
    assert flux["x-omphys-synonyms"] == ["loss", "heat flux"]
    assert flux["description"] == "Heat through a boundary, ``q``."  # not translated
    q = flux["properties"]["q"]
    assert (q["description"], q["default"]) == ("O valor.", "Its value.")
    size = flux["properties"]["max_size"]
    assert size["x-omphys-title"] == "Tamanho máximo"
    assert size["anyOf"] == [{"description": "O valor."}]
    assert out["$defs"]["wall"]["x-omphys-title"] == "Parede"
    kind = out["properties"]["kind"]
    assert kind["enum"] == ["heat_flux", "wall"]
    assert kind["x-omphys-titles"] == {"heat_flux": "Fluxo de calor", "wall": "Parede"}
    assert kind["x-omphys-synonyms"] == {"heat_flux": ["heat flux"], "wall": ["solid", "wall"]}
    assert out["properties"]["scheme"]["x-omphys-titles"] == {"direct": "Direto"}


def test_without_texts_the_schema_is_the_same() -> None:
    assert localized_schema(SCHEMA, {}) == SCHEMA


def test_the_texts_are_all_that_can_be_translated() -> None:
    texts = schema_texts(SCHEMA)
    assert {"Heat flux", "Max size", "Wall", "Iterative", "Its value."} <= texts
    assert "heat_flux" not in texts
    marked = localized_schema(SCHEMA, {text: f"[{text}]" for text in texts})
    assert schema_texts(marked) >= {f"[{text}]" for text in texts}
