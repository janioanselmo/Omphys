from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from omphys.domain.shared import titles as core_titles
from omphys_gui.model.document import ModelDocument
from omphys_gui.model.forms import FieldKind, form_at
from omphys_gui.model.nodes import Catalog
from omphys_gui.model.outline import find, outline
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


def test_the_names_read_as_the_core_makes_them(complete_schema: dict[str, Any]) -> None:
    """One rule, written twice: the GUI has it for modules of an older core."""
    names: set[str] = set()

    def look(value: Any) -> None:
        if isinstance(value, dict):
            names.update(map(str, value))
            names.update(v for v in value.get("enum", ()) if isinstance(v, str))
            for each in value.values():
                look(each)

    look(complete_schema)
    assert len(names) > 100
    for name in names:
        assert in_words(name) == core_titles.title_from(name)
        assert choice_text(name) == core_titles.choice_title(name)


def test_titles_of_the_schema_reach_the_tree_the_menus_and_the_forms(
    complete_schema: dict[str, Any],
) -> None:
    index = SchemaIndex(complete_schema)
    step = {"type": "eigenfrequency"}
    data = {
        "geometry": {"space": "3d", "regions": ["a"], "boundaries": ["l"]},
        "physics": {
            "solid_mechanics": {"type": "solid_mechanics"},
            "beam": {"type": "solid_mechanics"},
        },
        "studies": {"s": {"steps": [step]}},
    }
    nodes = outline(data, lambda path: index.type_title(data, path))
    place = ("studies", "s", "steps", 0)
    node = find(nodes, place)
    assert node is not None and node.label == "1. Natural modes"
    offers = {offer.name: offer.title for offer in Catalog(index).steps(data)}
    assert offers["eigenfrequency"] == "Natural modes"
    form = form_at(index, data, place)
    kind = next(spec for spec in form.fields if spec.key == "type")
    assert form.title == kind.say("eigenfrequency") == "Natural modes"
    beside = {n.label: n.type_beside for n in find_physics(nodes)}
    assert beside["beam"] == "Solid mechanics" and beside["Solid mechanics"] == ""


def find_physics(nodes: tuple[Any, ...]) -> tuple[Any, ...]:
    return next(node.children for node in nodes if node.path == ("physics",))


def test_a_declared_title_wins() -> None:
    assert field_title("h", {"x-omphys-title": "Film coefficient"}) == "Film coefficient"
    assert choice_text(True, {"true": "With inertia"}) == "With inertia"


def test_the_menus_of_the_modules_say_each_thing_once_and_in_words(
    complete_schema: dict[str, Any],
) -> None:
    """No two entries of a menu read the same, and none shows a name of the code."""
    index = SchemaIndex(complete_schema)
    catalog = Catalog(index)
    kinds = index.definitions["PhysicsDoc"]["properties"]["type"]
    assert set(kinds["x-omphys-areas"]) == set(kinds["enum"])
    for space in ("1d", "2d", "2d_axisymmetric", "3d"):
        data: dict[str, Any] = {"geometry": {"space": space, "regions": ["a"]}, "physics": {}}
        menus = [catalog.physics(data)]
        for kind in [str(offer.name) for offer in menus[0]]:
            data["physics"] = {"p": {"type": kind}}
            menus += [catalog.items(data, "p", b) for b in ("boundary_conditions", "sources")]
        for menu in menus:
            titles = [offer.title for offer in menu]
            assert len(set(titles)) == len(titles), titles
            assert not [title for title in titles if "_" in title]
    names = dict(kinds["x-omphys-titles"])
    assert names["pde"] == "Equation (PDE)"
    assert names["solid_mechanics_plane_stress"] == "Solid mechanics, plane stress"
