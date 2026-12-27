from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from omphys_gui.model.document import ModelDocument
from omphys_gui.model.forms import FieldKind, form_at
from omphys_gui.model.outline import outline
from omphys_gui.model.schema import SchemaIndex
from omphys_gui.model.titles import choice_text, field_title, in_words


@pytest.mark.parametrize(
    ("name", "words"),
    [
        ("heat_transfer", "Heat transfer"),
        ("solid_mechanics_plane_stress", "Solid mechanics plane stress"),
        ("velocity_x", "Velocity, x"),
        ("displacement_r", "Displacement, r"),
        ("2d_axisymmetric", "2D axisymmetric"),
        ("bdf2", "BDF2"),
        ("xdmf", "XDMF"),
        ("e1", "E1"),
        ("x", "x"),
        ("k", "k"),
        ("DFN", "DFN"),
        ("SPMe", "SPMe"),
        ("k_air", "k air"),
        ("symmetry", "Symmetry"),
        ("_", "_"),
        ("", ""),
    ],
)
def test_names_in_words(name: str, words: str) -> None:
    assert in_words(name) == words


def test_short_choices_stay() -> None:
    assert [choice_text(v) for v in ("lu", "amg", "pde", "2d")] == ["lu", "amg", "pde", "2D"]
    assert [choice_text(v) for v in ("box", "max", "zip")] == ["Box", "Max", "Zip"]


def test_a_title_the_schema_wrote_is_kept_and_a_generated_one_is_not() -> None:
    assert field_title("max_size", {"title": "Max Size"}) == "Max size"
    assert field_title("max_size", {"title": "Largest element"}) == "Largest element"
    assert field_title("fixed", {"title": "fixed"}) == "Fixed"


def test_no_form_of_the_examples_shows_a_name_of_the_code(
    complete_schema: dict[str, Any], examples: Path
) -> None:
    """Labels have no underscore, unless the user gave the name, and then it is as given."""
    index = SchemaIndex(complete_schema)
    for file in sorted(examples.rglob("model.yaml")):
        data = ModelDocument.open(file).data
        for node in (n for root in outline(data) for n in root.walk()):
            form = form_at(index, data, node.path)
            if form.path[:1] == ("parameters",):
                assert all(spec.title == spec.key for spec in form.fields if len(spec.path) == 2)
                continue
            for spec in form.walk():
                assert "_" not in spec.title or spec.title == spec.key, (file, spec.path)
                if spec.kind is FieldKind.CHOICE:
                    assert not any("_" in choice_text(c) for c in spec.choices), spec.path
                if "_" in spec.title:
                    raw, _ = index.raw_at(data, spec.path[:-1])
                    assert spec.key not in raw.get("properties", {}), (file, spec.path)
