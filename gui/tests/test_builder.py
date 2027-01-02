"""Building the geometry from shapes: the edits of the model file (ADR 0066, no Qt)."""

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
    builds,
    combine,
    default_region,
    describe,
    names,
    references,
    remove,
    rename,
    split_list,
)
from omphys_gui.model.document import DocumentError, ModelDocument
from omphys_gui.model.forms import FieldKind, apply_edit, form_at
from omphys_gui.model.geometry import Preview, propose
from omphys_gui.model.outline import outline
from omphys_gui.model.schema import SchemaIndex

PLATE = """\
schema_version: 1
name: plate
geometry:
  space: 2d
  regions: [body, pin]   # two of them
  boundaries: [rim, base]
  interfaces:
    skin: {between: [body, pin]}
  source:
    shapes:
      # the plate itself
      block: {primitive: rectangle, size: [4 cm, 2 cm]}   # as drawn
      hole: {primitive: disk, radius: 5 mm, center: [2 cm, 1 cm]}
    regions:
      body: {difference: [block, hole]}
      pin: hole
    boundaries:
      rim: [block.xmin, block.xmax]   # both ends
      base: block.ymin
materials:
  steel: {regions: [body, pin], properties: {thermal_conductivity: 16 W/(m*K)}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: rim, temperature: 20 degC}
      - {type: temperature, boundaries: [base, rim], temperature: 0 degC}
studies:
  main: {steps: [{type: stationary}]}
"""


@pytest.fixture(scope="module")
def index(complete_schema: dict[str, Any]) -> SchemaIndex:
    return SchemaIndex(complete_schema)


def _geometry(document: ModelDocument) -> Any:
    return yaml.safe_load(document.text)["geometry"]


def test_what_is_built_is_what_would_be_written_by_hand(index: SchemaIndex) -> None:
    document = ModelDocument("schema_version: 1\nname: p\ngeometry:\n  space: 3d\n")
    assert add_shape(document, "box") == "box"
    assert _geometry(document)["source"]["regions"] == {"box": "box"}  # something to see
    assert add_shape(document, "cylinder") == "cylinder"
    selection = [(*SHAPES, "box"), (*SHAPES, "cylinder")]
    assert default_region(document, "difference", selection) == "box"
    combine(document, index, "difference", selection, "plate")
    add_sides(document, "bore", ["cylinder.outer"])
    assert document.text == (
        "schema_version: 1\n"
        "name: p\n"
        "geometry:\n"
        "  space: 3d\n"
        "  source:\n"
        "    shapes:\n"
        "      box: {primitive: box, size: [10 cm, 10 cm, 1 cm]}\n"
        "      cylinder: {primitive: cylinder, radius: 2 cm, height: 10 cm}\n"
        "    regions:\n"
        "      plate: {difference: [box, cylinder]}\n"
        "    boundaries:\n"
        "      bore: cylinder.outer\n"
        "  regions: [plate]\n"
        "  boundaries: [bore]\n"
    )


def test_the_operations_nest_without_needless_brackets(index: SchemaIndex) -> None:
    document = ModelDocument("geometry: {space: 2d}\n")
    for primitive in ("rectangle", "disk", "disk", "disk"):
        add_shape(document, primitive)
    region = (*REGIONS, "rectangle")
    combine(document, index, "difference", [region, (*SHAPES, "disk")], "rectangle")
    combine(document, index, "difference", [region, (*SHAPES, "disk_2")], "rectangle")
    assert document.value(region) == {"difference": ["rectangle", "disk", "disk_2"]}
    combine(document, index, "union", [region, (*SHAPES, "disk_3")], "body")
    expression = document.value((*REGIONS, "body"))
    assert expression == {"union": [{"difference": ["rectangle", "disk", "disk_2"]}, "disk_3"]}
    assert describe(expression) == "(rectangle \N{MINUS SIGN} disk \N{MINUS SIGN} disk_2) + disk_3"


def test_an_inclusion_subtracted_stays_a_region(index: SchemaIndex) -> None:
    document = ModelDocument("geometry: {space: 2d}\n")
    add_shape(document, "rectangle")
    add_shape(document, "disk")
    document.set_value(("geometry", "regions", 1), "pin")
    document.set_value((*REGIONS, "pin"), "disk")
    selection = [(*REGIONS, "rectangle"), (*REGIONS, "pin")]
    combine(document, index, "difference", selection, "rectangle")
    source = _geometry(document)["source"]
    assert source["regions"] == {"rectangle": {"difference": ["rectangle", "disk"]}, "pin": "disk"}


def test_a_union_of_regions_takes_their_materials(index: SchemaIndex) -> None:
    document = ModelDocument(PLATE)
    combine(document, index, "union", [(*REGIONS, "body"), (*REGIONS, "pin")], "all")
    geometry = _geometry(document)
    assert geometry["regions"] == ["all"]
    expression = {"union": [{"difference": ["block", "hole"]}, "hole"]}
    assert geometry["source"]["regions"] == {"all": expression}
    assert document.value(("materials", "steel", "regions")) == "all"


def test_what_cannot_be_combined_is_refused(index: SchemaIndex) -> None:
    document = ModelDocument(PLATE)
    block = (*SHAPES, "block")
    with pytest.raises(DocumentError, match="two or more"):
        combine(document, index, "union", [block], "body")
    with pytest.raises(DocumentError, match="a region pin already"):
        combine(document, index, "difference", [block, (*SHAPES, "hole")], "pin")
    assert document.text == PLATE


def test_a_shape_is_renamed_where_it_is_used(index: SchemaIndex) -> None:
    document = ModelDocument(PLATE)
    rename(document, index, (*SHAPES, "block"), "slab")
    expected = (
        PLATE.replace("block:", "slab:")
        .replace("[block, hole]", "[slab, hole]")
        .replace("block.", "slab.")
    )
    assert yaml.safe_load(document.text) == yaml.safe_load(expected)
    assert names(document, SHAPES) == ("slab", "hole")  # in its place
    for comment in ("# the plate itself", "# as drawn", "# both ends", "# two of them"):
        assert comment in document.text
    for wrong in ("hole", "a.b", "1st", ""):
        with pytest.raises(DocumentError):
            rename(document, index, (*SHAPES, "slab"), wrong)


def test_regions_and_boundaries_are_renamed_in_the_whole_model(index: SchemaIndex) -> None:
    document = ModelDocument(PLATE)
    rename(document, index, (*REGIONS, "body"), "matrix")
    rename(document, index, (*BOUNDARIES, "rim"), "ends")
    expected = (
        PLATE.replace("[body, pin]", "[matrix, pin]")
        .replace("body:", "matrix:")
        .replace("[rim, base]", "[ends, base]")
        .replace("[base, rim]", "[base, ends]")
        .replace("rim:", "ends:")
        .replace("boundaries: rim", "boundaries: ends")
    )
    assert yaml.safe_load(document.text) == yaml.safe_load(expected)
    with pytest.raises(DocumentError, match="taken"):
        rename(document, index, (*BOUNDARIES, "ends"), "skin")  # an interface


BODIES = """\
geometry:
  space: 2d
  regions: [body, pin, ring]
  source:
    shapes:
      block: {primitive: rectangle, size: [4 cm, 2 cm]}
      hole: {primitive: disk, radius: 5 mm}
      band: {primitive: annulus, inner_radius: 6 mm, outer_radius: 7 mm}
    regions: {body: block, pin: hole, ring: band}
physics:
  field:
    type: electrostatics
    bodies: {particle: [pin], both: [pin, ring], alone: ring}
"""


def _bodies(document: ModelDocument) -> Any:
    return yaml.safe_load(document.text)["physics"]["field"]["bodies"]


def test_the_bodies_of_a_physics_follow_the_regions(index: SchemaIndex) -> None:
    document = ModelDocument(BODIES)
    rename(document, index, (*REGIONS, "ring"), "shell")
    assert _bodies(document) == {"particle": ["pin"], "both": ["pin", "shell"], "alone": "shell"}
    combine(document, index, "union", [(*REGIONS, "pin"), (*REGIONS, "shell")], "grain")
    assert document.value(("geometry", "regions")) == ["body", "grain"]
    bodies = _bodies(document)
    assert {name: [v] if isinstance(v, str) else v for name, v in bodies.items()} == {
        "particle": ["grain"],
        "both": ["grain"],
        "alone": ["grain"],
    }
    # Removing a region leaves what names it, for the check to mark, as in the materials.
    remove(document, (*REGIONS, "grain"))
    assert _bodies(document) == bodies


def test_the_schema_tells_where_names_are(index: SchemaIndex) -> None:
    data = ModelDocument(PLATE).data
    assert list(references(data, index, "regions")) == [
        ("geometry", "interfaces", "skin", "between"),
        ("materials", "steel", "regions"),
    ]
    assert len(list(references(data, index, "boundaries"))) == 2


def test_a_shape_removed_leaves_what_uses_it() -> None:
    document = ModelDocument(PLATE)
    assert remove(document, (*SHAPES, "hole")) == ("region pin",)
    geometry = _geometry(document)
    assert geometry["source"]["regions"] == {"body": "block"}
    assert geometry["regions"] == ["body"]
    document = ModelDocument(PLATE)
    assert remove(document, (*SHAPES, "block")) == (
        "region body",
        "boundary rim",
        "boundary base",
    )
    assert _geometry(document)["source"]["regions"] == {"pin": "hole"}
    assert _geometry(document)["boundaries"] == []


def test_a_region_or_boundary_is_removed_with_its_declaration() -> None:
    document = ModelDocument(PLATE)
    assert remove(document, (*REGIONS, "pin")) == ()
    assert remove(document, (*BOUNDARIES, "base")) == ()
    geometry = _geometry(document)
    assert (geometry["regions"], geometry["boundaries"]) == (["body"], ["rim"])
    assert list(geometry["source"]["boundaries"]) == ["rim"]


def test_a_primitive_becomes_a_shape_with_its_sides() -> None:
    document = ModelDocument(
        "geometry:\n  space: 2d\n  regions: [plate]\n  boundaries: [hot, cold]\n"
        "  source: {primitive: rectangle, size: [1 m, 2 m], "
        "sides: {hot: xmin, cold: [ymin, ymax]}}\n"
    )
    assert not builds(document)
    add_shape(document, "disk")
    assert builds(document)
    assert _geometry(document)["source"] == {
        "shapes": {
            "rectangle": {"primitive": "rectangle", "size": ["1 m", "2 m"]},
            "disk": {"primitive": "disk", "radius": "5 cm"},
        },
        "regions": {"plate": "rectangle"},
        "boundaries": {"hot": "rectangle.xmin", "cold": ["rectangle.ymin", "rectangle.ymax"]},
    }


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("{cad: part.step}", "a file"),
        ("{primitive: disk, layers: {a: 1 m}}", "layers"),
    ],
)
def test_a_source_that_is_not_of_shapes_is_kept(source: str, message: str) -> None:
    text = f"geometry:\n  space: 2d\n  regions: [a]\n  source: {source}\n"
    document = ModelDocument(text)
    with pytest.raises(DocumentError, match=message):
        add_shape(document, "disk")
    assert document.text == text


def test_a_shape_must_fit_the_space() -> None:
    with pytest.raises(DocumentError, match="does not fit a 2d model"):
        add_shape(ModelDocument("geometry: {space: 2d}\n"), "box")


def test_sides_are_added_to_a_boundary_once() -> None:
    document = ModelDocument(PLATE)
    add_sides(document, "base", ["block.ymin", "hole.outer"])
    assert document.value((*BOUNDARIES, "base")) == ["block.ymin", "hole.outer"]
    with pytest.raises(DocumentError, match=r"no shape has the side gone\.outer"):
        add_sides(document, "base", ["gone.outer"])
    with pytest.raises(DocumentError, match="an interface"):
        add_sides(document, "skin", ["block.ymax"])


def test_the_outline_lists_the_geometry() -> None:
    geometry = outline(ModelDocument(PLATE).data)[1]
    assert [(g.label, [(n.label, n.detail) for n in g.children]) for g in geometry.children] == [
        ("Shapes", [("block", "Rectangle"), ("hole", "Disk")]),
        ("Regions", [("body", "block \N{MINUS SIGN} hole"), ("pin", "hole")]),
        ("Boundaries", [("rim", "block.xmin, block.xmax"), ("base", "block.ymin")]),
    ]


def test_the_form_of_a_shape_has_the_fields_of_its_primitive(index: SchemaIndex) -> None:
    data = ModelDocument(PLATE).data
    form = form_at(index, data, (*SHAPES, "block"))
    assert {f.key: f.kind for f in form.fields} == {
        "primitive": FieldKind.CHOICE,
        "size": FieldKind.LIST,
        "origin": FieldKind.LIST,
        "rotate": FieldKind.GROUP,
        "mirror": FieldKind.GROUP,
        "move": FieldKind.LIST,
        "repeat": FieldKind.GROUP,
    }
    assert [f.key for f in form.fields if f.required] == ["primitive", "size"]
    assert form.fields[0].choices == (
        "rectangle",
        "disk",
        "annulus",
        "polygon",
        "profile",
    )  # those of a 2d model
    form = form_at(index, data, (*SHAPES, "hole"))
    own = ["primitive", "center", "radius", "inner_radius"]
    assert [f.key for f in form.fields] == [*own, "rotate", "mirror", "move", "repeat"]
    assert form_at(index, data, (*REGIONS, "body")).fields[0].kind is FieldKind.YAML
    assert form_at(index, data, (*BOUNDARIES, "rim")).fields[0].picks == "sides"


def test_another_primitive_keeps_what_both_take(index: SchemaIndex) -> None:
    document = ModelDocument(PLATE)
    assert apply_edit(document, index, (*SHAPES, "hole", "primitive"), "annulus")
    assert document.value((*SHAPES, "hole")) == {
        "primitive": "annulus",
        "center": ["2 cm", "1 cm"],
        "inner_radius": "2 cm",
        "outer_radius": "5 cm",
    }


def test_a_list_of_lengths_is_split_outside_brackets() -> None:
    assert split_list("1 cm, $(max(a, b)), 3") == ["1 cm", "$(max(a, b))", "3"]


def test_every_example_with_shapes_opens_and_saves_the_same(
    examples: Path, tmp_path: Path
) -> None:
    found = 0
    for file in sorted(examples.rglob("*.yaml")):
        document = ModelDocument.open(file)
        if not document.value(SHAPES):
            continue
        found += 1
        outline(document.data)
        saved = document.save(tmp_path / f"{found}.yaml")
        assert saved.read_bytes() == file.read_bytes()
    assert found >= 5


def _faces(*faces: dict[str, Any], boundary: tuple[int, ...]) -> Preview:
    """A preview of edges alone, one cell each."""
    count = len(faces)
    return Preview.from_json(
        {
            "dimension": 2,
            "points": [[float(i), 0, 0] for i in range(count + 1)],
            "cells": [[i, i + 1] for i in range(count)],
            "cell_dimension": [1] * count,
            "entity": list(range(1, count + 1)),
            "region": [1] * count,
            "boundary": list(boundary),
            "interface": [0] * count,
            "region_tags": {"a": 1, "b": 2},
            "boundary_tags": {"rim": 1},
            "source_kind": "shapes",
            "space": "2d",
            "faces": [{"entity": i, "regions": ["a"], **f} for i, f in enumerate(faces, 1)],
        }
    )


def test_the_side_proposed_takes_the_fewest_other_faces() -> None:
    preview = _faces(
        {"sides": ["wide.xmin", "tall.xmin"]},
        {"sides": ["wide.xmin"]},
        {"sides": ["tall.ymax"]},
        {"sides": ["tall.ymax"]},
        boundary=(0, 0, 0, 0),
    )
    assert propose(preview, (1,)).selector == "tall.xmin"
    both = propose(preview, (3,))
    assert (both.selector, both.takes) == ("tall.ymax", (3, 4))
    assert "1 more face" in both.message
    assert propose(preview, (2, 3)).selector == ["wide.xmin", "tall.ymax"]


def test_joined_sides_go_together_and_an_interface_is_no_boundary() -> None:
    preview = _faces(
        {"sides": [], "partial": ["left.ymin", "right.ymin"], "joint": True},
        {"sides": ["left.xmax", "right.xmin"], "regions": ["a", "b"]},
        {"sides": ["left.ymax"]},
        {"sides": ["left.ymax"]},
        boundary=(0, 0, 1, 0),
    )
    assert propose(preview, (1,)).selector == ["left.ymin", "right.ymin"]
    between = propose(preview, (2,))
    assert not between.ok and "between a and b: an interface" in between.message
    assert preview.unnamed_facets() == (1, 4)
    assert "an interface between a and b" in preview.pick(1).text
    clash = propose(preview, (4,))
    assert not clash.ok and "boundary rim" in clash.message


def test_a_shape_in_no_region_has_no_face_to_name() -> None:
    """In 3D its cells are triangles, as those of the faces of the geometry."""
    preview = Preview.from_json(
        {
            "dimension": 3,
            "points": [[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1], [2, 0, 0]],
            "cells": [[0, 1, 2], [0, 1, 3], [1, 2, 4]],
            "cell_dimension": [2, 2, 2],
            "entity": [1, 2, 3],
            "region": [1, 0, 0],
            "boundary": [0, 0, 0],
            "interface": [0, 0, 0],
            "region_tags": {"a": 1},
            "faces": [{"entity": 1, "sides": ["block.zmin"], "regions": ["a"]}],
            "unused": {"pin": [2], "rod": [3]},
        }
    )
    assert preview.unnamed_facets() == (1,)
    assert preview.cells_named("shapes", "rod") == (2,)
    assert preview.cells_unused() == (1, 2)
    pick = preview.pick(1)
    assert (pick.shape, pick.facet, pick.region) == ("pin", False, "")
    assert pick.text == "shape pin, in no region"
    assert preview.pick(0).facet and not preview.pick(0).shape


def test_a_renamed_name_is_followed_in_an_integral_on_a_boundary(index: SchemaIndex) -> None:
    document = ModelDocument(
        "geometry:\n  regions: [a, b]\n  boundaries: [rim]\n"
        "  interfaces: {joint: {between: [a, b]}}\n  source:\n    shapes: {}\n"
        "    regions: {a: p, b: q}\n"
        "output:\n  boundary_integrals:\n"
        "    level: {expression: c, boundaries: [joint], side: a}\n"
    )
    rename(document, index, (*REGIONS, "a"), "core")
    rename(document, index, ("geometry", "interfaces", "joint"), "skin")
    level = document.value(("output", "boundary_integrals", "level"))
    assert level["side"] == "core"
    assert list(level["boundaries"]) == ["skin"]
