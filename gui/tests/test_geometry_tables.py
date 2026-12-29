"""The tables of the sides of a primitive and of the interfaces, without Qt."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest

from omphys_gui.model import geometry_tables as tables
from omphys_gui.model.document import DocumentError, ModelDocument
from omphys_gui.model.forms import FieldKind, form_at
from omphys_gui.model.geometry import PRIMITIVES
from omphys_gui.model.geometry_tables import InterfaceRow, SideRow, read_interfaces, read_sides
from omphys_gui.model.schema import SchemaIndex

PLATE = """\
geometry:
  space: 2d                       # a section
  regions: [plate]
  boundaries: [heated_face, cooled_face]   # two of the four
  source:
    primitive: rectangle
    size: [10 cm, 2 cm]
    sides: {heated_face: ymin, cooled_face: ymax}   # the ends are insulated

physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: cooled_face, temperature: 20 degC}   # water
      - {type: heat_flux, boundaries: [heated_face], heat_flux: 1 kW/m^2}
"""

BLOCK = """\
geometry:
  space: 3d
  regions: [core, shell, cap]
  boundaries: [wall, ends]
  interfaces:
    # where the heat passes
    joint: {between: [core, shell]}   # from the core
    top:
      between: [shell, cap]
  source:
    primitive: box
    size: [1 cm, 1 cm, 1 cm]
    sides:
      wall:            # four
        - xmin         # glued
        - xmax
      # the ends
      ends: [zmin, zmax]
# after
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: thermal_contact, boundaries: joint}
"""


@pytest.fixture(scope="module")
def index(complete_schema: dict[str, Any]) -> SchemaIndex:
    return SchemaIndex(complete_schema)


def sides(document: ModelDocument) -> tuple[SideRow, ...]:
    rows = read_sides(document.value(tables.SIDES))
    assert rows is not None
    return rows


def interfaces(document: ModelDocument) -> tuple[InterfaceRow, ...]:
    rows = read_interfaces(document.value(tables.INTERFACES))
    assert rows is not None
    return rows


def same(text: str) -> str:
    """Return a text with one space before its comments, whose column may stay."""
    return re.sub(r" +#", " #", text)


def changed(before: str, after: str) -> list[tuple[str, str]]:
    """Return the lines that differ, of texts with the same number of lines."""
    old, new = same(before).splitlines(), same(after).splitlines()
    assert len(old) == len(new)
    return [(a.strip(), b.strip()) for a, b in zip(old, new, strict=True) if a != b]


# ------------------------------------------------------------------ what a table can hold
def test_a_row_for_each_side() -> None:
    rows = sides(ModelDocument(BLOCK))
    assert [(r.name, r.side) for r in rows] == [
        *(("wall", "xmin"), ("wall", "xmax"), ("ends", "zmin"), ("ends", "zmax"))
    ]
    assert rows[1].path == (*tables.SIDES, "wall", 1)
    assert read_sides(None) == () and read_sides({}) == ()


@pytest.mark.parametrize(
    "text",
    [
        "{a: &side xmin, b: *side}",
        "&all {a: xmin}",
        "{a: &both [xmin, xmax]}",
        "{a: 1}",
        "{a: []}",
        "{a: {of: xmin}}",
        "{1: xmin}",
        "[xmin, xmax]",
        "xmin",
        "{a: [xmin, [xmax]]}",
        "{<<: {a: xmin}, b: xmax}",
    ],
)
def test_what_a_table_cannot_hold_is_left_to_the_text(index: SchemaIndex, text: str) -> None:
    model = PLATE.replace("{heated_face: ymin, cooled_face: ymax}", text)
    document = ModelDocument(model)
    assert document.data is not None
    assert read_sides(document.value(tables.SIDES)) is None
    spec = form_at(index, document.data, ("geometry",)).find(tables.SIDES)
    assert spec is not None and spec.kind is FieldKind.YAML
    assert document.text == model


@pytest.mark.parametrize(
    "text",
    [
        "{i: {}}",
        "{i: {between: [a]}}",
        "{i: {between: [a, b], note: c}}",
        "{i: {between: &pair [a, b]}}",
        "{i: a}",
        "[a, b]",
    ],
)
def test_an_interface_of_another_form_is_left_to_the_text(text: str) -> None:
    document = ModelDocument(f"geometry:\n  interfaces: {text}\n")
    assert read_interfaces(document.value(tables.INTERFACES)) is None


def test_the_form_has_tables(index: SchemaIndex, examples: Path) -> None:
    found = set()
    for file in sorted(examples.rglob("*.yaml")):
        data = ModelDocument(file.read_text(encoding="utf-8")).data
        if not isinstance(data, dict) or "geometry" not in data:
            continue
        form = form_at(index, data, ("geometry",))
        for path in (tables.SIDES, tables.INTERFACES):
            spec = form.find(path)
            if spec is not None and spec.path == path:
                assert spec.kind in (FieldKind.SIDES, FieldKind.INTERFACES), file
                found.add(spec.kind)
    assert found == {FieldKind.SIDES, FieldKind.INTERFACES}


# ------------------------------------------------------------------ the sides there are
@pytest.mark.parametrize("space", ["1d", "2d", "2d_axisymmetric", "3d"])
@pytest.mark.parametrize("center", [None, "0 cm", "8 cm"])
@pytest.mark.parametrize("hollow", [False, True])
def test_the_sides_are_those_that_the_mesher_takes(
    space: str, center: str | None, hollow: bool
) -> None:
    from omphys.domain.geometry import Space
    from omphys.infrastructure.gmsh.csg import ShapeSource, build_shape

    for kind, (spaces, fields) in PRIMITIVES.items():
        if space not in spaces:
            continue
        source = {"primitive": kind, **fields}
        if hollow and kind in ("disk", "cylinder", "sphere"):
            source["inner_radius"] = "1 cm"
        if center is not None and kind in ("disk", "annulus"):
            source["center"] = [center, "0 cm"]
        shape = build_shape(ShapeSource.model_validate(source), Space(space), ("source",))
        assert set(tables.sides_of(source, space)) == set(shape.sides), source


def test_the_sides_in_words() -> None:
    assert tables.say_side("ymin", "2d") == "ymin (bottom)"
    assert tables.say_side("ymin", "3d") == "ymin (smallest y)"
    assert tables.say_side("$side", "3d") == "$side"
    assert tables.sides_of({"stl": "part.stl"}, "3d") == ()


# ------------------------------------------------------------------ the edits of the sides
def test_another_side_changes_only_its_word() -> None:
    document = ModelDocument(PLATE)
    tables.set_side(document, sides(document)[1], "xmax")
    assert changed(PLATE, document.text) == [
        (
            "sides: {heated_face: ymin, cooled_face: ymax} # the ends are insulated",
            "sides: {heated_face: ymin, cooled_face: xmax} # the ends are insulated",
        )
    ]
    document = ModelDocument(BLOCK)
    tables.set_side(document, sides(document)[0], "ymin")
    assert changed(BLOCK, document.text) == [("- xmin # glued", "- ymin # glued")]


def test_a_new_name_goes_wherever_the_model_has_it(index: SchemaIndex) -> None:
    document = ModelDocument(PLATE)
    tables.name_side(document, index, sides(document)[0], " hot ")
    assert same(document.text) == same(PLATE.replace("heated_face", "hot"))


def test_a_name_that_exists_takes_the_side(index: SchemaIndex) -> None:
    document = ModelDocument(PLATE)
    tables.name_side(document, index, sides(document)[0], "cooled_face")
    assert document.value(tables.SIDES) == {"cooled_face": ["ymax", "ymin"]}
    assert document.value(tables.BOUNDARIES) == ["cooled_face"]
    assert "# the ends are insulated" in document.text and "# two of the four" in document.text


def test_a_new_name_for_one_of_two_sides_is_another_boundary(index: SchemaIndex) -> None:
    document = ModelDocument(BLOCK)
    tables.name_side(document, index, sides(document)[1], "glass")
    assert document.value(tables.SIDES) == {
        **{"wall": ["xmin"], "ends": ["zmin", "zmax"], "glass": "xmax"}
    }
    assert document.value(tables.BOUNDARIES) == ["wall", "ends", "glass"]
    for comment in ("# four", "# glued", "# the ends", "# after"):
        assert comment in document.text


def test_names_that_cannot_be(index: SchemaIndex) -> None:
    document = ModelDocument(BLOCK)
    row = sides(document)[0]
    for name, why in ((" ", "needs a name"), ("joint", "is an interface")):
        with pytest.raises(DocumentError, match=why):
            tables.name_side(document, index, row, name)
    tables.name_side(document, index, row, "wall")
    assert document.text == BLOCK


def test_rows_added_and_taken_out(index: SchemaIndex) -> None:
    document = ModelDocument(PLATE)
    all_sides = tables.sides_of(document.value(("geometry", "source")), "2d")
    assert tables.add_side(document, all_sides) == 2
    assert sides(document)[2] == SideRow("boundary", "xmin")
    assert document.value(tables.BOUNDARIES) == ["heated_face", "cooled_face", "boundary"]
    tables.add_side(document, all_sides)
    with pytest.raises(DocumentError, match="every side"):
        tables.add_side(document, all_sides)
    for _ in range(2):
        tables.remove_side(document, sides(document)[-1])
    assert same(document.text) == same(PLATE)
    for _ in range(2):
        tables.remove_side(document, sides(document)[0])
    assert document.value(tables.SIDES) == {} and document.value(tables.BOUNDARIES) == []
    tables.add_side(document, all_sides)
    assert sides(document) == (SideRow("boundary", "xmin"),)


def test_a_boundary_without_a_side_is_the_first_to_get_one() -> None:
    document = ModelDocument(PLATE.replace("{heated_face: ymin, cooled_face: ymax}", "{}"))
    tables.add_side(document, ("xmin", "xmax"))
    tables.add_side(document, ("xmin", "xmax"))
    assert document.value(tables.SIDES) == {"heated_face": "xmin", "cooled_face": "xmax"}


def test_one_of_a_list_of_sides_goes() -> None:
    document = ModelDocument(BLOCK)
    tables.remove_side(document, sides(document)[3])
    assert "ends: [zmin]" in document.text
    tables.remove_side(document, sides(document)[1])
    assert document.value((*tables.SIDES, "wall")) == ["xmin"]
    assert document.value(tables.BOUNDARIES) == ["wall", "ends"]


# ------------------------------------------------------------------ the interfaces
def test_the_edits_of_an_interface(index: SchemaIndex) -> None:
    document = ModelDocument(BLOCK)
    tables.set_region(document, interfaces(document)[0], 1, "cap")
    assert changed(BLOCK, document.text) == [
        (
            "joint: {between: [core, shell]} # from the core",
            "joint: {between: [core, cap]} # from the core",
        )
    ]
    tables.set_region(document, interfaces(document)[0], 0, "cap")  # the two change places
    assert interfaces(document)[0] == InterfaceRow("joint", "cap", "core")
    tables.name_interface(document, index, interfaces(document)[0], "bond")
    assert "boundaries: bond}" in document.text and "joint" not in document.text
    assert "# where the heat passes" in document.text
    with pytest.raises(DocumentError, match="taken"):
        tables.name_interface(document, index, interfaces(document)[0], "wall")
    with pytest.raises(DocumentError, match="an interface needs a name"):
        tables.name_interface(document, index, interfaces(document)[0], "")


def test_interfaces_added_and_taken_out() -> None:
    document = ModelDocument(BLOCK)
    assert tables.add_interface(document) == 2
    assert interfaces(document)[2] == InterfaceRow("core_cap", "core", "cap")
    with pytest.raises(DocumentError, match="two regions"):
        tables.add_interface(document)
    tables.remove_interface(document, interfaces(document)[2])
    assert document.text == BLOCK


def test_the_selector_of_an_interface_follows_it(index: SchemaIndex) -> None:
    document = ModelDocument(
        "geometry:\n"
        "  regions: [a, b]\n"
        "  interfaces: {i: {between: [a, b]}}\n"
        "  source: {cad: part.step, interfaces: {i: {plane: {x: 1 mm}}}}\n"
    )
    tables.name_interface(document, index, interfaces(document)[0], "j")
    assert list(document.value(("geometry", "source", "interfaces"))) == ["j"]
    tables.remove_interface(document, interfaces(document)[0])
    assert not document.value(("geometry", "source", "interfaces"))
