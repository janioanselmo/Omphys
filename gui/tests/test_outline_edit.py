"""The outline of a shape edited as a table of corners (ADR 0066, stage 3), without Qt."""

from __future__ import annotations

from typing import Any

import pytest

from omphys_gui.model import outline_edit as edit
from omphys_gui.model.builder import BOUNDARIES, SHAPES, add_shape
from omphys_gui.model.document import DocumentError, KeyPath, ModelDocument
from omphys_gui.model.forms import FieldKind, apply_edit, form_at
from omphys_gui.model.geometry import OUTLINED, shapes_for
from omphys_gui.model.outline_edit import CornerTable
from omphys_gui.model.schema import SchemaIndex

PLATE: KeyPath = (*SHAPES, "plate")
MODEL = """\
name: plate
parameters: {w: 4 cm}
geometry:
  space: 2d
  regions: [body]
  boundaries: [low, right, rest]
  source:
    shapes:
      plate:   # cut from a sheet
        primitive: polygon
        points:
          - [0 cm, 0 cm]   # the origin
          - [$w, 0 cm]
          - [$w, 2 cm]   # above
          - [0 cm, 2 cm]
    regions: {body: plate}
    boundaries:
      low: plate.side1
      right: [plate.side2]   # warm
      rest: [plate.side3, "plate.side4", other.side3]
"""
PROFILE = MODEL.replace(
    """\
        primitive: polygon
        points:
          - [0 cm, 0 cm]   # the origin
          - [$w, 0 cm]
          - [$w, 2 cm]   # above
          - [0 cm, 2 cm]
""",
    """\
        primitive: profile
        start: [0 cm, 0 cm]
        segments:
          - {to: [$w, 0 cm], name: low}   # the bottom
          - {to: [$w, 2 cm], through: [5 cm, 1 cm]}   # round
          - {to: [0 cm, 2 cm]}
          - {to: [0 cm, 0 cm]}
""",
).replace("low: plate.side1", "low: plate.low")


@pytest.fixture(scope="module")
def index(complete_schema: dict[str, Any]) -> SchemaIndex:
    return SchemaIndex(complete_schema)


def table_of(document: ModelDocument) -> CornerTable:
    table = edit.read_table(document.value(PLATE), document.value(("parameters",)))
    assert table is not None
    return table


def sides(document: ModelDocument) -> dict[str, Any]:
    return {str(name): value for name, value in document.value(BOUNDARIES).items()}


def area(document: ModelDocument) -> float:
    found = edit.drawing(document.value(PLATE), document.value(("parameters",)))
    assert found.problem == "" and found.area is not None
    return found.area


def test_both_forms_read_as_the_same_kind_of_table() -> None:
    points, profile = table_of(ModelDocument(MODEL)), table_of(ModelDocument(PROFILE))
    assert [(c.x, c.y) for c in points.corners] == [(c.x, c.y) for c in profile.corners]
    assert points.sides == ("side1", "side2", "side3", "side4")
    assert profile.sides == ("low", "side2", "side3", "side4")
    assert profile.corners[1].through == "5 cm, 1 cm"
    for document in (ModelDocument(MODEL), ModelDocument(PROFILE)):
        table = table_of(document)
        shape = edit.as_shape("profile", table)
        assert edit.drawing(shape, {"w": "4 cm"}).area == pytest.approx(area(document))


@pytest.mark.parametrize(
    "change",
    [
        "{primitive: polygon}",
        "{primitive: polygon, points: [1, 2]}",
        "{primitive: polygon, points: []}",
        "{primitive: profile, start: [0 m, 0 m], segments: [{to: 3}]}",
        "{primitive: profile, start: [0 m, 0 m], segments: [{to: [0 m, 1 m], extra: 1}]}",
        "{primitive: rectangle, size: [1 m, 1 m]}",
        "3",
    ],
)
def test_what_a_table_cannot_show_is_left_to_the_text(change: str, index: SchemaIndex) -> None:
    text = f"geometry: {{space: 2d, source: {{shapes: {{plate: {change}}}}}}}\n"
    document = ModelDocument(text)
    assert edit.read_table(document.value(PLATE)) is None
    if change != "3":
        form = form_at(index, document.data, PLATE)
        assert not [f for f in form.fields if f.kind is FieldKind.OUTLINE]
        kinds = {f.key: f.kind for f in form.fields}
        assert kinds.get("points", FieldKind.YAML) is FieldKind.YAML
        assert kinds.get("segments", FieldKind.YAML) is FieldKind.YAML


def test_a_coordinate_changes_only_its_text() -> None:
    document = ModelDocument(MODEL)
    edit.set_cell(document, PLATE, table_of(document), 2, "y", " 3 cm ")
    assert document.text == MODEL.replace("[$w, 2 cm]", "[$w, 3 cm]")
    document = ModelDocument(PROFILE)
    edit.set_cell(document, PLATE, table_of(document), 2, "y", "3 cm")
    assert document.text == PROFILE.replace("{to: [$w, 2 cm]", "{to: [$w, 3 cm]")


def test_the_first_corner_is_also_the_end() -> None:
    document = ModelDocument(PROFILE)
    edit.set_cell(document, PLATE, table_of(document), 0, "x", "1 cm")
    assert document.text == PROFILE.replace("start: [0 cm,", "start: [1 cm,").replace(
        "{to: [0 cm, 0 cm]}", "{to: [1 cm, 0 cm]}"
    )
    assert table_of(document).closed


def test_a_name_goes_to_the_boundaries_and_back() -> None:
    document = ModelDocument(PROFILE)
    edit.set_cell(document, PLATE, table_of(document), 2, "name", "top")
    assert sides(document)["rest"] == ["plate.top", "plate.side4", "other.side3"]
    assert '"plate.side4"' in document.text
    edit.set_cell(document, PLATE, table_of(document), 2, "name", "")
    assert document.text == PROFILE


def test_an_arc_makes_a_polygon_a_profile() -> None:
    document = ModelDocument(MODEL)
    before = area(document)
    edit.set_cell(document, PLATE, table_of(document), 1, "through", "$(w + w/4), 1 cm")
    shape = document.value(PLATE)
    assert shape["primitive"] == "profile" and "points" not in shape
    assert shape["segments"][1] == {"to": ["$w", "2 cm"], "through": ["$(w + w/4)", "1 cm"]}
    assert area(document) == pytest.approx(before + 3.14159265 / 2 * 1e-4)
    assert sides(document) == sides(ModelDocument(MODEL))
    edit.set_cell(document, PLATE, table_of(document), 1, "through", "")
    assert area(document) == pytest.approx(before)


@pytest.mark.parametrize("text", [MODEL, PROFILE])
@pytest.mark.parametrize("row", range(4))
def test_a_new_corner_changes_neither_the_shape_nor_the_boundaries(text: str, row: int) -> None:
    document = ModelDocument(text)
    before, table = area(document), table_of(document)
    edit.add_corner(document, PLATE, table, row, document.value(("parameters",)))
    after = table_of(document)
    assert len(after.corners) == 5 and after.closed
    assert area(document) == pytest.approx(before, rel=1e-9)
    first, second = after.sides[row], after.sides[row + 1]
    used = [
        s
        for value in sides(document).values()
        for s in ([value] if isinstance(value, str) else value)
    ]
    assert {f"plate.{side}" for side in after.sides} | {"other.side3"} == set(used)
    halves = [v for v in sides(document).values() if f"plate.{first}" in v]
    assert len(halves) == 1 and f"plate.{second}" in halves[0]  # both halves where it was
    for comment in ("# cut from a sheet", "# warm"):
        assert comment in document.text


@pytest.mark.parametrize("text", [MODEL, PROFILE])
@pytest.mark.parametrize("row", range(4))
def test_removing_the_new_corner_gives_the_boundaries_back(text: str, row: int) -> None:
    document = ModelDocument(text)
    was = {k: {v} if isinstance(v, str) else set(v) for k, v in sides(document).items()}
    corners = [(c.x, c.y) for c in table_of(document).corners]
    edit.add_corner(document, PLATE, table_of(document), row, {"w": "4 cm"})
    edit.remove_corner(document, PLATE, table_of(document), row + 1)
    assert [(c.x, c.y) for c in table_of(document).corners] == corners
    now = {k: {v} if isinstance(v, str) else set(v) for k, v in sides(document).items()}
    assert now == was


@pytest.mark.parametrize("text", [MODEL, PROFILE])
@pytest.mark.parametrize("row", range(4))
def test_a_removed_corner_joins_its_two_sides(text: str, row: int) -> None:
    document = ModelDocument(text)
    old = table_of(document)
    edit.remove_corner(document, PLATE, old, row)
    new = table_of(document)
    kept = [(c.x, c.y) for i, c in enumerate(old.corners) if i != row]
    assert [(c.x, c.y) for c in new.corners] == kept and new.closed
    listed = [s for v in sides(document).values() for s in ([v] if isinstance(v, str) else v)]
    assert {s.partition(".")[2] for s in listed if s.startswith("plate.")} == set(new.sides)
    with pytest.raises(DocumentError, match="corners or more"):
        for _ in range(3):
            edit.remove_corner(document, PLATE, table_of(document), 0)


def test_the_copies_of_a_shape_follow_too() -> None:
    text = MODEL.replace("[plate.side2]", '["plate[2].side3"]')
    document = ModelDocument(text)
    edit.add_corner(document, PLATE, table_of(document), 0, {"w": "4 cm"})
    assert sides(document)["right"] == ["plate[2].side4"]


def test_an_open_outline_shows_its_end_and_can_be_closed() -> None:
    document = ModelDocument(PROFILE.replace("          - {to: [0 cm, 0 cm]}\n", ""))
    table = table_of(document)
    assert not table.closed and table.count == 3 and len(table.corners) == 4
    with pytest.raises(DocumentError, match="no segment leaves"):
        edit.add_corner(document, PLATE, table, 3, None)
    with pytest.raises(DocumentError, match="no segment leaves"):
        edit.set_cell(document, PLATE, table, 3, "name", "end")
    edit.close(document, PLATE, table)
    assert document.text == PROFILE


def test_the_row_of_a_problem() -> None:
    profile, points = table_of(ModelDocument(PROFILE)), table_of(ModelDocument(MODEL))
    assert profile.row_of(("start", 0)) == 0
    assert profile.row_of(("segments", 1, "to")) == 2
    assert profile.row_of(("segments", 3, "to", 1)) == 0  # back at the start
    assert profile.row_of(("segments", 1)) == profile.row_of(("segments", 1, "through")) == 1
    assert points.row_of(("points", 2, 0)) == 2
    assert points.row_of(("height",)) is points.row_of(("points",)) is None


def test_another_kind_keeps_the_outline(index: SchemaIndex) -> None:
    document = ModelDocument(MODEL)
    before = area(document)
    where = (*PLATE, "primitive")
    assert apply_edit(document, index, where, "profile")
    assert set(document.value(PLATE)) == {"primitive", "start", "segments"}
    assert area(document) == pytest.approx(before)
    edit.set_cell(document, PLATE, table_of(document), 1, "name", "hot")
    assert sides(document)["right"] == ["plate.hot"]
    apply_edit(document, index, where, "polygon")
    assert set(document.value(PLATE)) == {"primitive", "points"}
    assert sides(document)["right"] == ["plate.side2"]
    document.set_value(("geometry", "space"), "3d")
    apply_edit(document, index, where, "extrude")
    assert set(document.value(PLATE)) == {"primitive", "points", "height"}
    assert area(document) == pytest.approx(before)
    apply_edit(document, index, where, "revolve")
    assert set(document.value(PLATE)) == {"primitive", "points"}
    apply_edit(document, index, where, "box")
    assert set(document.value(PLATE)) == {"primitive", "size"}


@pytest.mark.parametrize("kind", list(OUTLINED))
def test_every_new_shape_is_valid_and_has_the_table(kind: str, index: SchemaIndex) -> None:
    space = OUTLINED[kind][0][0]
    document = ModelDocument(f"geometry: {{space: {space}}}\n")
    assert kind in shapes_for(space) and kind not in shapes_for("1d")
    name = add_shape(document, kind)
    shape = document.value((*SHAPES, name))
    found = edit.drawing(shape)
    assert found.problem == "" and found.closed and found.area
    spec = next(
        f for f in form_at(index, document.data, (*SHAPES, name)).fields if f.key == edit.OUTLINE
    )
    assert spec.kind is FieldKind.OUTLINE
    form = form_at(index, document.data, (*SHAPES, name))
    assert form.find((*SHAPES, name, "points", 1)) == spec
    assert form.find((*SHAPES, name, "start")) == spec
    assert ModelDocument(document.text).data == document.data
