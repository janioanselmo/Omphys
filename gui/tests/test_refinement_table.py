"""The table of the zones with smaller cells, without Qt."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from omphys_gui.model.document import DocumentError, ModelDocument
from omphys_gui.model.forms import FieldKind, form_at
from omphys_gui.model.refinement_table import (
    REFINEMENTS,
    RefinementRow,
    add_refinement,
    places,
    read_refinements,
    remove_refinement,
    say_where,
    set_length,
    set_where,
)
from omphys_gui.model.schema import SchemaIndex

STREET = """\
geometry:
  space: 2d
  regions: [fluid, tube]
  boundaries: [inlet, tube]
  interfaces:
    joint: {between: [fluid, tube]}
mesh:
  max_size: 2 cm   # far away
  refinements:
    # the wake
    near: {boundaries: [inlet, joint], size: $near, transition: 0.15 m}   # thin
    wake:
      box: [[0.2 m, 0.1 m], [0.8 m, 0.3 m]]
      size: 5 mm   # enough
    inside: {regions: tube, size: 0.001}
physics: {}
"""


@pytest.fixture
def index(complete_schema: dict[str, Any]) -> SchemaIndex:
    return SchemaIndex(complete_schema)


def rows(document: ModelDocument) -> tuple[RefinementRow, ...]:
    found = read_refinements(document.value(REFINEMENTS))
    assert found is not None
    return found


def words(document: ModelDocument) -> list[str]:
    known = places(document.value(("geometry",)))
    return [say_where(row, known) for row in rows(document)]


def test_the_rows_say_where_and_how_small() -> None:
    document = ModelDocument(STREET)
    assert words(document) == ["inlet, joint", "[0.2 m, 0.1 m], [0.8 m, 0.3 m]", "tube (region)"]
    assert [(r.size, r.transition) for r in rows(document)] == [
        ("$near", "0.15 m"),
        ("5 mm", ""),
        ("0.001", ""),
    ]


def test_what_is_shown_written_again_changes_nothing() -> None:
    document = ModelDocument(STREET)
    for number, text in enumerate(words(document)):
        before = document.value(REFINEMENTS)
        set_where(document, rows(document)[number], text)
        assert document.value(REFINEMENTS) == before


def test_a_zone_goes_elsewhere_and_keeps_the_rest() -> None:
    document = ModelDocument(STREET)
    set_where(document, rows(document)[1], "fluid, tube (region)")
    assert document.value((*REFINEMENTS, "wake")) == {"size": "5 mm", "regions": ["fluid", "tube"]}
    set_where(document, rows(document)[1], "tube (boundary)")
    assert document.value((*REFINEMENTS, "wake")) == {"size": "5 mm", "boundaries": "tube"}
    set_where(document, rows(document)[1], "[0 m, $(L/2)], [1 m, 2 m]")
    box = [["0 m", "$(L/2)"], ["1 m", "2 m"]]
    assert document.value((*REFINEMENTS, "wake")) == {"size": "5 mm", "box": box}
    set_length(document, rows(document)[0], "size", "1 mm")
    set_length(document, rows(document)[0], "transition", "")
    assert document.value((*REFINEMENTS, "near")) == {
        "boundaries": ["inlet", "joint"],
        "size": "1 mm",
    }
    for comment in ("# far away", "# the wake", "# thin", "# enough"):
        assert comment in document.text


@pytest.mark.parametrize(
    ("text", "why"),
    [
        ("", "say where"),
        ("outlet", "outlet is not"),
        ("tube", "tube is not"),  # which of the two?
        ("fluid, inlet", "a row each"),
        ("[0 m, 0 m]", "two opposite corners"),
        ("[0 m, 0 m], inlet", "two opposite corners"),
        ("[0 m, ], [1 m, 1 m]", "two opposite corners"),
    ],
)
def test_a_place_that_is_none_is_refused(text: str, why: str) -> None:
    document = ModelDocument(STREET)
    with pytest.raises(DocumentError, match=why):
        set_where(document, rows(document)[0], text)
    assert document.text == STREET


def test_a_new_zone_is_at_a_place_without_one() -> None:
    document = ModelDocument(STREET)
    number = add_refinement(document)
    assert number == 3 and words(document)[3] == "tube (boundary)"
    assert rows(document)[3].size == "0.5 cm"
    remove_refinement(document, rows(document)[3])
    assert document.text == STREET
    empty = ModelDocument("geometry: {space: 3d}\nmesh: {}\n")
    with pytest.raises(DocumentError, match="no region"):
        add_refinement(empty)


def test_the_last_zone_taken_out_leaves_a_valid_model() -> None:
    document = ModelDocument(
        "geometry: {regions: [a]}\nmesh:\n  max_size: 1 cm\n"
        "  refinements:\n    z: {regions: a, size: 1 mm}\n"
    )
    remove_refinement(document, rows(document)[0])
    assert not document.value(REFINEMENTS)
    assert document.value(("mesh", "max_size")) == "1 cm"
    add_refinement(document)
    assert words(document) == ["a"]


@pytest.mark.parametrize(
    "text",
    [
        "{z: {boundaries: a, size: 1 mm, distance: 2 mm}}",  # the table has no column for it
        "{z: {boundaries: a, regions: b, size: 1 mm}}",
        "{z: &zone {boundaries: a, size: 1 mm}}",
        "{z: {boundaries: a, size: [1 mm]}}",
        "{z: {box: [[0 m, 0 m]], size: 1 mm}}",
        "{z: 1 mm}",
        "[a, b]",
    ],
)
def test_what_the_table_cannot_hold_is_left_to_the_text(index: SchemaIndex, text: str) -> None:
    document = ModelDocument(f"mesh:\n  refinements: {text}\n")
    assert read_refinements(document.value(REFINEMENTS)) is None
    spec = form_at(index, document.data, ("mesh",)).find(REFINEMENTS)
    assert spec is not None and spec.kind is FieldKind.YAML


def test_every_example_has_the_table(index: SchemaIndex, examples: Path) -> None:
    found = 0
    for file in sorted(examples.rglob("*.yaml")):
        data = ModelDocument(file.read_text(encoding="utf-8")).data
        if isinstance(data, dict) and isinstance(data.get("mesh"), dict):
            spec = form_at(index, data, ("mesh",)).find(REFINEMENTS)
            assert spec is not None and spec.kind is FieldKind.REFINEMENTS, file
            found += bool(data["mesh"].get("refinements"))
    assert found > 5


def test_the_forms_have_no_text_of_the_file(index: SchemaIndex) -> None:
    """A new model, and one made of shapes, whose forms are those of the tree."""
    new = ModelDocument.new("3d").data
    built = {**new, "geometry": {"space": "3d", "source": {"shapes": {}, "regions": {}}}}
    for data in (new, built):
        for path in ((), ("geometry",), ("mesh",)):
            fields = form_at(index, data, path).walk()
            assert all(spec.kind is not FieldKind.YAML for spec in fields)
            assert not {"schema_version", "level", "source"} & {spec.key for spec in fields}
    sphere = {**new, "geometry": {"space": "3d", "source": {"primitive": "sphere"}}}
    assert form_at(index, sphere, ("geometry",)).find(("geometry", "source")) is not None
