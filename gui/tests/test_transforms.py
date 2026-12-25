"""The transformations of a shape in the form and in the file (ADR 0066, stage 2; no Qt)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from omphys_gui.model.builder import (
    BOUNDARIES,
    REGIONS,
    SHAPES,
    add_shape,
    add_sides,
    combine,
    remove,
    rename,
    take_out,
)
from omphys_gui.model.document import DocumentError, KeyPath, ModelDocument
from omphys_gui.model.forms import (
    REMOVE,
    FieldKind,
    FieldSpec,
    apply_edit,
    form_at,
    names_of,
)
from omphys_gui.model.geometry import Preview, every_copy, propose, shape_of
from omphys_gui.model.outline import outline
from omphys_gui.model.schema import SchemaIndex
from omphys_gui.model.transforms import AROUND, LINE, starting

HOLES = """\
schema_version: 1
name: plate
geometry:
  space: 3d
  regions: [plate]
  boundaries: [holes, second, both, base]
  source:
    shapes:
      block: {primitive: box, size: [10 cm, 5 cm, 1 cm]}
      # drilled
      hole:
        primitive: cylinder
        radius: 3 mm
        height: 1 cm
        origin: [1 cm, 2.5 cm, 0 cm]
        repeat: {count: 4, step: [2 cm, 0 cm, 0 cm]}   # a row of them
    regions:
      plate: {difference: [block, hole]}
    boundaries:
      holes: ["hole[1].outer", "hole[3].outer"]   # not the second
      second: hole[2].outer
      both: ["hole[4].outer", block.zmax]
      base: block.zmin
"""
HOLE: KeyPath = (*SHAPES, "hole")


@pytest.fixture(scope="module")
def index(complete_schema: dict[str, Any]) -> SchemaIndex:
    return SchemaIndex(complete_schema)


def _document(space: str, primitive: str) -> ModelDocument:
    document = ModelDocument(f"geometry:\n  space: {space}\n")
    add_shape(document, primitive, "part")
    return document


def _fields(index: SchemaIndex, document: ModelDocument, path: KeyPath) -> dict[str, FieldSpec]:
    """The fields of a shape, those of its groups as ``rotate.angle``."""
    form = form_at(index, document.data, path)
    return {".".join(map(str, spec.path[len(path) :])): spec for spec in form.walk()}


def test_what_the_forms_write_is_what_would_be_written_by_hand(index: SchemaIndex) -> None:
    """Item 1 of the verification: the example of the ADR, without typing any YAML."""
    document = ModelDocument("geometry:\n  space: 3d\n")
    add_shape(document, "box", "block")
    add_shape(document, "cylinder", "hole")
    turn: tuple[tuple[KeyPath, Any], ...] = (
        (("rotate",), starting("rotate", "3d")),
        (("rotate", "angle"), "90 deg"),
        (("rotate", "axis"), "x"),
        (("rotate", "center"), ["0 m", "0 m", "0 m"]),
        (("mirror",), starting("mirror", "3d")),
        (("mirror", "normal"), [1, 1, 0]),
        (("move",), ["1 cm", "2.5 cm", "0 cm"]),
        (("repeat",), starting("repeat", "3d")),
        (("repeat", "count"), 4),
        (("repeat", "step"), ["2 cm", "0 cm", "0 cm"]),
    )
    for path, value in turn:
        apply_edit(document, index, (*HOLE, *path), value)
    combine(document, index, "difference", [(*REGIONS, "block"), HOLE], "plate")
    add_sides(document, "second", ["hole[2].outer"])
    add_sides(document, "rest", ["hole[1].outer", "hole[3].outer"])
    assert document.text == (
        "geometry:\n"
        "  space: 3d\n"
        "  source:\n"
        "    shapes:\n"
        "      block: {primitive: box, size: [10 cm, 10 cm, 1 cm]}\n"
        "      hole: {primitive: cylinder, radius: 2 cm, height: 10 cm,"
        " rotate: {angle: 90 deg, axis: x, center: [0 m, 0 m, 0 m]},"
        " mirror: {normal: [1, 1, 0]}, move: [1 cm, 2.5 cm, 0 cm],"
        " repeat: {count: 4, step: [2 cm, 0 cm, 0 cm]}}\n"
        "    regions:\n"
        "      plate: {difference: [block, hole]}\n"
        "    boundaries:\n"
        "      second: hole[2].outer\n"
        "      rest: ['hole[1].outer', 'hole[3].outer']\n"
        "  regions: [plate]\n"
        "  boundaries: [second, rest]\n"
    )
    assert ModelDocument(document.text).data == document.data


def test_a_transformation_is_a_group_off_until_it_is_used(index: SchemaIndex) -> None:
    document = _document("3d", "box")
    path = (*SHAPES, "part")
    form = form_at(index, document.data, path)
    last = form.fields[-4:]
    assert [f.key for f in last] == ["rotate", "mirror", "move", "repeat"]  # as applied
    assert [(f.kind, f.on) for f in last if f.key != "move"] == [(FieldKind.GROUP, False)] * 3
    before = document.text
    for key in ("rotate", "mirror", "repeat"):
        spec = form.find((*path, key))
        assert spec is not None and not spec.fields
        assert apply_edit(document, index, spec.path, spec.start)  # the form changes
        shown = form_at(index, document.data, path).find(spec.path)
        assert shown is not None and shown.on and shown.fields
        assert apply_edit(document, index, spec.path, REMOVE)
        assert document.text == before


def test_the_fields_are_those_of_the_space(index: SchemaIndex) -> None:
    def keys(space: str, primitive: str) -> set[str]:
        document = _document(space, primitive)
        for key in ("rotate", "mirror", "repeat"):
            apply_edit(document, index, (*SHAPES, "part", key), starting(key, space))
        fields = _fields(index, document, (*SHAPES, "part"))
        assert fields["mirror.normal"].choices == ("x", "y", "z")[: 3 if space == "3d" else 2]
        return {key for key in fields if "." in key}

    flat = {"rotate.angle", "rotate.center", "mirror.normal", "mirror.point"}
    copies = {"repeat.directions", "repeat.way", "repeat.count", "repeat.step"}
    assert keys("3d", "box") == {*flat, *copies, "rotate.axis"}
    assert keys("2d", "disk") == keys("2d_axisymmetric", "rectangle") == {*flat, *copies}
    document = _document("1d", "interval")
    apply_edit(document, index, (*SHAPES, "part", "repeat"), starting("repeat", "1d"))
    fields = _fields(index, document, (*SHAPES, "part"))
    assert "rotate" not in fields and "repeat.way" not in fields  # nothing turns on a line


def test_a_repeat_goes_from_a_line_to_a_ring_to_a_grid_and_back(index: SchemaIndex) -> None:
    document = _document("3d", "box")
    repeat: KeyPath = (*SHAPES, "part", "repeat")
    apply_edit(document, index, repeat, starting("repeat", "3d"))
    line = {"count": 2, "step": ["10 cm", "0 cm", "0 cm"]}
    assert document.value(repeat) == line
    apply_edit(document, index, (*repeat, "count"), 6)
    assert apply_edit(document, index, (*repeat, "way"), AROUND)
    assert document.value(repeat) == {"count": 6, "angle": "60 deg"}
    fields = _fields(index, document, (*SHAPES, "part"))
    assert {"repeat.axis", "repeat.center"} <= set(fields) and "repeat.step" not in fields
    apply_edit(document, index, (*repeat, "axis"), "x")
    apply_edit(document, index, (*repeat, "directions"), 2)
    ring = {"count": 6, "angle": "60 deg", "axis": "x"}
    row = {"count": 2, "step": ["0 cm", "10 cm", "0 cm"]}
    assert document.value(repeat) == [ring, row]
    fields = _fields(index, document, (*SHAPES, "part"))
    assert {"repeat.0.angle", "repeat.1.step", "repeat.0.way"} <= set(fields)
    assert (fields["repeat.0.way"].shown, fields["repeat.1.way"].shown) == (AROUND, LINE)
    apply_edit(document, index, (*repeat, 0, "way"), LINE)
    assert document.value((*repeat, 0)) == {**line, "count": 6}
    apply_edit(document, index, (*repeat, "directions"), 3)
    assert document.value((*repeat, 2, "step")) == ["0 cm", "0 cm", "10 cm"]
    assert "part: {primitive" in document.text  # still on its line
    apply_edit(document, index, (*repeat, "directions"), 1)
    assert document.value(repeat) == {**line, "count": 6}


def test_a_count_or_an_angle_may_be_a_parameter(index: SchemaIndex) -> None:
    document = ModelDocument(HOLES.replace("count: 4", "count: $n"))
    fields = _fields(index, document, HOLE)
    assert fields["repeat.count"].kind is FieldKind.TEXT and fields["repeat.count"].allows_number
    apply_edit(document, index, (*HOLE, "repeat", "way"), AROUND)
    assert document.value((*HOLE, "repeat")) == {"count": "$n", "angle": "30 deg"}


def test_what_the_form_cannot_show_stays_a_text(index: SchemaIndex) -> None:
    for text in ("repeat: [1, 2]", "rotate: 30 deg"):
        document = ModelDocument(
            f"geometry:\n  space: 2d\n  source:\n    shapes:\n"
            f"      part: {{primitive: disk, radius: 1 m, {text}}}\n"
        )
        spec = _fields(index, document, (*SHAPES, "part"))[text.partition(":")[0]]
        assert spec.kind is FieldKind.YAML
    document = ModelDocument(HOLES.replace("count: 4,", "count: 4, odd: 1,"))
    assert "repeat.odd" in _fields(index, document, HOLE)  # shown, for the check to mark


def test_a_repeat_taken_out_leaves_the_lines_around_it(index: SchemaIndex) -> None:
    document = ModelDocument(HOLES)
    assert apply_edit(document, index, (*HOLE, "repeat"), REMOVE)
    [line] = [line for line in HOLES.splitlines(keepends=True) if "repeat:" in line]
    assert document.text == HOLES.replace(line, "")


def test_renaming_a_shape_reaches_its_copies(index: SchemaIndex) -> None:
    document = ModelDocument(HOLES)
    rename(document, index, HOLE, "bore")
    expected = (
        HOLES.replace("hole:", "bore:")
        .replace("hole[", "bore[")
        .replace("block, hole", "block, bore")
    )
    assert document.text == expected  # quotes and comments too


def test_removing_a_shape_reaches_its_copies() -> None:
    document = ModelDocument(HOLES)
    assert remove(document, HOLE) == ("boundary holes", "boundary second")
    source = yaml.safe_load(document.text)["geometry"]["source"]
    assert source["boundaries"] == {"both": ["block.zmax"], "base": "block.zmin"} or source[
        "boundaries"
    ] == {"both": "block.zmax", "base": "block.zmin"}
    assert source["regions"] == {"plate": "block"}


def test_a_shape_whose_name_starts_like_another_is_left_alone(index: SchemaIndex) -> None:
    document = ModelDocument(
        HOLES.replace("second: hole[2]", "second: hole2[2]").replace(
            "    regions:\n      plate",
            "      hole2: {primitive: sphere, radius: 1 cm}\n    regions:\n      plate",
        )
    )
    rename(document, index, HOLE, "bore")
    assert document.value((*BOUNDARIES, "second")) == "hole2[2].outer"


def test_the_names_of_copies() -> None:
    assert (shape_of("hole[1,2].outer"), shape_of("a-b.xmin")) == ("hole", "a-b")
    assert every_copy("hole[1,2].outer") == "hole.outer"
    assert names_of("hole[1,2].outer, block.xmin") == ("hole[1,2].outer", "block.xmin")
    with pytest.raises(DocumentError, match="no shape has the side"):
        add_sides(ModelDocument(HOLES), "base", ["bore[1].outer"])


def test_one_copy_is_taken_out_of_them_all() -> None:
    known = [f"hole[{i}].outer" for i in (1, 2, 3)] + ["block.zmin"]
    assert take_out(["hole.outer", "block.zmin"], ["hole[2].outer"], known) == [
        "hole[1].outer",
        "hole[3].outer",
        "block.zmin",
    ]
    assert take_out(["hole[2].outer"], ["hole[2].outer"], known) == []


def test_the_outline_says_how_many_copies() -> None:
    [shapes, *_] = outline(ModelDocument(HOLES).data)[1].children
    assert [n.detail for n in shapes.children] == ["box", "cylinder \N{MULTIPLICATION SIGN}4"]


def _edges(sides: list[list[str]], regions: list[list[str]], **more: Any) -> Preview:
    """A 2D preview of edges, one cell each, then a triangle of region a and one of b."""
    count = len(sides)
    return Preview.from_json(
        {
            "dimension": 2,
            "points": [[float(i), float(i % 2), 0] for i in range(count + 1)],
            "cells": [[i, i + 1] for i in range(count)] + [[0, 1, 2], [1, 2, 3]],
            "cell_dimension": [1] * count + [2, 2],
            "entity": [*range(1, count + 1), 1, 2],
            "region": [1] * count + [1, 2],
            "boundary": [0] * (count + 2),
            "interface": [0] * (count + 2),
            "region_tags": {"a": 1, "b": 2},
            "source_kind": "shapes",
            "space": "2d",
            "faces": [
                {"entity": i, "sides": s, "regions": r}
                for i, (s, r) in enumerate(zip(sides, regions, strict=True), 1)
            ],
            **more,
        }
    )


def test_a_click_gives_the_side_of_the_copy_and_several_that_of_all() -> None:
    copies = [[f"hole[{i}].outer"] for i in range(1, 12)]
    preview = _edges([*copies, ["block.xmin"]], [["a"]] * 12)
    assert preview.sides()[:3] == ("block.xmin", "hole[1].outer", "hole[2].outer")
    assert preview.side_choices()[:3] == ("block.xmin", "hole.outer", "hole[1].outer")
    one = propose(preview, (2,))
    assert one.selector == "hole[2].outer" and "hole.outer takes every copy" in one.message
    assert propose(preview, (1, 2)).selector == ["hole[1].outer", "hole[2].outer"]
    assert propose(preview, tuple(range(1, 13))).selector == ["hole.outer", "block.xmin"]
    assert preview.cells_on(["hole.outer"]) == tuple(range(11))
    assert preview.cells_on(["hole[2].outer"]) == (1,)


def test_a_hidden_shape_takes_only_what_is_its_own() -> None:
    preview = _edges(
        [["block.xmin"], ["block.ymin", "pin.ymin"], ["pin[1].outer"], ["pin[2].outer"]],
        [["a"], ["a"], ["a", "b"], ["b"]],
    )
    assert preview.cells_only_of([]) == ()
    assert preview.cells_only_of(["block"]) == (0,)
    assert preview.cells_only_of(["pin"]) == (2, 3, 5)  # and the region it alone makes
    assert preview.cells_only_of(["pin", "block"]) == (0, 1, 2, 3, 4, 5)


def test_a_model_with_transformations_opens_and_saves_the_same(tmp_path: Path) -> None:
    file = tmp_path / "model.yaml"
    file.write_bytes(HOLES.replace("\n", "\r\n").encode())
    document = ModelDocument.open(file)
    outline(document.data)
    assert document.save(tmp_path / "again.yaml").read_bytes() == file.read_bytes()
