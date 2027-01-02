"""A FreeCAD document as the geometry: labels to choose, fields and the YAML (ADR 0067)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import freecad_document, validate_text
from omphys_gui.model import freecad
from omphys_gui.model.document import DocumentError, KeyPath, ModelDocument
from omphys_gui.model.forms import REMOVE, FieldKind, FieldSpec, apply_edit, form_at
from omphys_gui.model.geometry import import_source, set_source, source_kind
from omphys_gui.model.schema import SchemaIndex

DATA = Path(__file__).resolve().parents[2] / "core" / "tests" / "data" / "freecad"
SOURCE = freecad.SOURCE

MODEL = """\
schema_version: 2
name: part
geometry:
  space: 3d
  regions: [plate, foam]  # two solids
  boundaries: [Heated, cooled]
  source:
    freecad: part.FCStd
    regions: {plate: Plate, foam: Foam}
    boundaries:
      cooled: {plane: {x: 40 mm}}  # no binder
mesh: {max_size: 5 mm}
materials:
  m: {regions: [plate, foam], properties: {thermal_conductivity: 1 W/(m*K)}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: Heated, temperature: 300 K}
studies: {main: {steps: [{type: stationary}]}}
"""


@pytest.fixture(scope="module")
def index(complete_schema: dict[str, Any]) -> SchemaIndex:
    return SchemaIndex(complete_schema)


@pytest.fixture(scope="module")
def part() -> Any:
    return freecad_document(DATA / "part.FCStd")


def _fields(index: SchemaIndex, document: ModelDocument, report: Any) -> dict[KeyPath, FieldSpec]:
    form = form_at(index, document.data, ("geometry",), report)
    return {spec.path[2:]: spec for spec in form.walk() if spec.path[:2] == SOURCE}


def test_a_document_becomes_the_source_and_keeps_its_names(tmp_path: Path) -> None:
    (tmp_path / "cad").mkdir()
    source = import_source(tmp_path / "cad" / "Part.FCStd", tmp_path)
    assert source == {"freecad": "cad/Part.FCStd"} and source_kind(source) == "freecad"
    document = ModelDocument("name: a\n")
    set_source(document, source)
    assert document.value(("geometry", "space")) == "3d"  # the only one it is read in
    document = ModelDocument(MODEL)
    set_source(document, {"freecad": "other.FCStd"})
    assert document.text == MODEL.replace("part.FCStd", "other.FCStd")
    set_source(document, {"cad": "part.step"})
    assert document.value(SOURCE) == {"cad": "part.step"}


def test_the_choices_are_what_the_model_does_not_use(part: Any) -> None:
    solids, faces = freecad.choices(ModelDocument("geometry: {regions: []}\n"), part)
    assert [c.label for c in solids if c.marked] == ["Plate", "Foam", "Pin"]
    what = {c.label: c.what for c in solids}
    assert what["Stack"] == "group: Plate, Foam" and what["Drill"] == "solid, part of another one"
    assert all(c.marked for c in faces)
    assert {c.label: c.what for c in faces}["Front"] == "2 faces"
    solids, faces = freecad.choices(ModelDocument(MODEL), part)
    assert not {"Plate", "Foam"} & {c.label for c in solids}
    assert "Heated" not in {c.label for c in faces}  # by its own name


def test_the_refused_ones_say_why() -> None:
    report = freecad_document(DATA / "broken.FCStd")
    solids, faces = freecad.choices(ModelDocument("name: a\n"), report)
    stale = next(c for c in solids if c.label == "Stale")
    assert not stale.marked and "not recomputed" in stale.problem
    assert [c.label for c in faces if c.marked] == ["Side"]
    assert "Stale" not in freecad.labels(report, freecad.SOLIDS)
    assert freecad.labels(report, freecad.FACES) == ("Side",)
    assert any("not recomputed" in reason for reason in freecad.refused(report))


def test_what_is_chosen_is_written_and_validates() -> None:
    document = ModelDocument(MODEL)
    for block in ("regions", "boundaries"):
        document.set_value(("geometry", block), [])
        document.remove((*SOURCE, block))
    freecad.choose(
        document,
        [("plate", "Plate"), ("foam", "Foam"), ("foam", "Pin")],
        [("Heated", "Heated"), ("cooled", "Cooled")],
    )
    source = {
        "freecad": "part.FCStd",
        "regions": {"plate": "Plate", "foam": ["Foam", "Pin"]},
        "boundaries": {"Heated": "Heated", "cooled": "Cooled"},
    }
    assert document.value(SOURCE) == source
    assert document.value(("geometry", "regions")) == ["plate", "foam"]
    report = validate_text(document.text, DATA)
    assert report.ok, report.problems
    assert ModelDocument(document.text).value(SOURCE) == source


def test_the_name_of_an_interface_takes_faces() -> None:
    document = ModelDocument(MODEL)
    document.set_value(("geometry", "interfaces"), {"contact": {"between": ["plate", "foam"]}})
    freecad.choose(document, [], [("contact", "Contact")])
    assert document.value((*SOURCE, "interfaces")) == {"contact": "Contact"}
    assert document.value(("geometry", "boundaries")) == ["Heated", "cooled"]
    assert validate_text(document.text, DATA).ok
    assert "# no binder" in document.text and "# two solids" in document.text


@pytest.mark.parametrize(
    ("regions", "faces", "message"),
    [
        ([("", "Pin")], [], "needs a name"),
        ([], [("plate", "Front")], "both a region and faces"),
        ([("x", "Pin")], [("x", "Front")], "both a region and faces"),
        ([], [("cooled", "Cooled")], "by a plane or a box"),
    ],
)
def test_a_wrong_choice_writes_nothing(
    regions: list[tuple[str, str]], faces: list[tuple[str, str]], message: str
) -> None:
    document = ModelDocument(MODEL)
    with pytest.raises(DocumentError, match=message):
        freecad.choose(document, regions, faces)
    assert document.text == MODEL


def test_the_maps_of_the_source_are_fields(index: SchemaIndex, part: Any) -> None:
    document = ModelDocument(MODEL)
    fields = _fields(index, document, part)
    plate = fields["regions", "plate"]
    assert (plate.kind, plate.picks) == (FieldKind.NAMES, freecad.SOLIDS)
    assert fields["boundaries", "Heated"].default == "Heated"
    assert fields["boundaries", "cooled"].kind is FieldKind.YAML  # a plane
    width = fields["cells", "width"]
    assert (width.kind, width.unit, width.default) == (FieldKind.QUANTITY, "mm", "40 mm")
    assert set(freecad.labels(part, freecad.SOLIDS)) >= {"Plate", "Stack"}
    before = _fields(index, document, None)  # until the document is read
    assert ("regions", "plate") in before and ("cells", "width") not in before


def test_the_fields_write_the_model(index: SchemaIndex, part: Any) -> None:
    document = ModelDocument(MODEL)
    assert not apply_edit(document, index, (*SOURCE, "cells", "width"), "50 mm")
    assert document.value((*SOURCE, "cells")) == {"width": "50 mm"}
    report = validate_text(document.text, DATA)
    assert report.ok and any("needs FreeCAD" in note.message for note in report.notes)
    apply_edit(document, index, (*SOURCE, "cells", "width"), REMOVE)
    assert validate_text(document.text, DATA).notes == ()
    assert "# no binder" in document.text
    apply_edit(document, index, (*SOURCE, "boundaries", "Heated"), ["Heated", "Hole"])
    assert document.value((*SOURCE, "boundaries", "Heated")) == ["Heated", "Hole"]
    # A new region has a field of its own: the form is drawn again.
    assert apply_edit(document, index, ("geometry", "regions"), ["plate", "foam", "pin"])
    assert ("regions", "pin") in _fields(index, document, part)


def test_the_cells_the_model_has_keep_their_key(index: SchemaIndex, part: Any) -> None:
    document = ModelDocument(MODEL + "parameters: {w: 40 mm}\n")
    document.set_value((*SOURCE, "cells"), {"Dimensions.width": "$w", "gone": "1 mm"})
    cells = {path[1]: spec for path, spec in _fields(index, document, part).items() if path[1:]}
    assert cells["Dimensions.width"].default == "40 mm" and "width" not in cells
    assert "gone" in cells  # the check says that no cell has it


def test_a_label_with_a_comma_is_not_split(index: SchemaIndex, part: Any) -> None:
    document = ModelDocument(MODEL)
    document.set_value((*SOURCE, "regions", "plate"), "Plate, left")
    assert _fields(index, document, part)["regions", "plate"].kind is FieldKind.YAML
