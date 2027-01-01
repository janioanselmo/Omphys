"""What each tool of the geometry's bar would do, without Qt (ADR 0066)."""

from __future__ import annotations

import pytest

from omphys_gui.model.builder import BOUNDARIES, OPERATIONS, REGIONS, SHAPES
from omphys_gui.model.document import ModelDocument
from omphys_gui.model.geometry_tools import CREATE, DRAW, IMPORT, TRANSFORMS, start, tools

PLATE = """\
schema_version: 1
name: plate
geometry:
  space: 2d
  regions: [plate]
  boundaries: [left]
  source:
    shapes:
      block: {primitive: rectangle, size: [40 mm, 20 mm]}
      hole: {primitive: disk, radius: 5 mm}
    regions:
      plate: block
    boundaries:
      left: block.xmin
"""
ONE = """\
schema_version: 1
name: one
geometry:
  space: 3d
  regions: [steel]
  boundaries: [base]
  source:
    primitive: box  # the plate
    size: [$L, 20 mm, 10 mm]  # as measured
    sides:
      base: zmin  # on the table
parameters: {L: 80 mm}
"""
BLOCK, HOLE = (*SHAPES, "block"), (*SHAPES, "hole")


def test_every_tool_says_what_it_acts_on_or_what_is_missing() -> None:
    found = tools(ModelDocument(PLATE), [BLOCK, HOLE])
    assert set(found) == {CREATE, IMPORT, DRAW, *OPERATIONS, *TRANSFORMS}
    assert found["difference"].text == "block \N{MINUS SIGN} hole"
    assert found["difference"].targets == (BLOCK, HOLE)
    assert not found["move"].ready and "only one" in found["move"].text
    for selection in ([], [BLOCK], [HOLE], [BLOCK, HOLE], [(*BOUNDARIES, "left")]):
        for name, tool in tools(ModelDocument(PLATE), selection).items():
            assert tool.ready is (name in (CREATE, IMPORT, DRAW) or bool(tool.targets))
            assert tool.ready or tool.text


def test_a_new_shape_alone_is_combined_with_the_only_region() -> None:
    document = ModelDocument(PLATE)
    cut = tools(document, [HOLE])["difference"]
    assert (cut.text, cut.targets) == ("plate \N{MINUS SIGN} hole", ((*REGIONS, "plate"), HOLE))
    assert "Ctrl" in tools(document, [BLOCK])["difference"].text  # in the region already
    document.set_value((*REGIONS, "other"), "hole")
    assert not tools(document, [HOLE])["difference"].ready


def test_a_region_of_one_shape_stands_for_it() -> None:
    document = ModelDocument(PLATE)
    assert tools(document, [(*REGIONS, "plate")])["move"].targets == (BLOCK,)
    document.set_value((*REGIONS, "plate"), {"difference": ["block", "hole"]})
    assert "several shapes" in tools(document, [(*REGIONS, "plate")])["move"].text


@pytest.mark.parametrize(
    ("geometry", "words"),
    [
        ("{space: 3d, source: {file: part.step}}", "from a file"),
        ("{space: 3d, source: {primitive: sphere, layers: {a: 1 cm}}}", "layers"),
        ("[", "YAML text"),
    ],
)
def test_a_geometry_that_the_tools_cannot_change_says_why(geometry: str, words: str) -> None:
    found = dict(tools(ModelDocument(f"geometry: {geometry}\n"), []))
    assert found.pop(IMPORT).ready is (words != "YAML text")
    for tool in found.values():
        assert not tool.ready and words in tool.text


def test_without_a_geometry_only_a_shape_can_be_created() -> None:
    found = tools(ModelDocument(), [])
    assert [name for name, tool in found.items() if tool.ready] == [CREATE, IMPORT, DRAW]


def test_nothing_rotates_in_one_dimension() -> None:
    text = "geometry: {space: 1d, source: {primitive: interval, size: [1 cm]}}\n"
    found = tools(ModelDocument(text), [])
    assert found["move"].ready and not found["rotate"].ready
    assert found[CREATE].ready and not found[DRAW].ready


def test_a_primitive_becomes_a_shape_and_loses_nothing() -> None:
    document = ModelDocument(ONE)
    [shape] = tools(document, [])["move"].targets
    assert start(document, shape, "move") == (*shape, "move")
    assert document.value(shape) == {
        "primitive": "box",
        "size": ["$L", "20 mm", "10 mm"],
        "move": ["0 mm", "0 mm", "0 mm"],  # in the unit of the shape
    }
    assert document.value(REGIONS) == {"steel": "box"}
    assert document.value(BOUNDARIES) == {"base": "box.zmin"}
    for comment in ("# the plate", "# as measured", "# on the table"):
        assert comment in document.text
    assert ModelDocument(document.text).data == document.data


def test_a_transformation_that_is_on_is_left_as_it_is() -> None:
    document = ModelDocument(PLATE)
    assert start(document, HOLE, "repeat") == (*HOLE, "repeat", "count")
    before = document.text
    assert start(document, HOLE, "repeat") == (*HOLE, "repeat", "count")
    assert document.text == before
    document.set_value((*HOLE, "repeat"), [document.value((*HOLE, "repeat"))])
    assert start(document, HOLE, "repeat") == (*HOLE, "repeat", 0, "count")
    assert start(document, HOLE, "rotate") == (*HOLE, "rotate", "angle")
    assert start(document, HOLE, "mirror") == (*HOLE, "mirror", "normal")
