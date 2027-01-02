from __future__ import annotations

from pathlib import Path

from omphys_gui.model.document import ModelDocument
from omphys_gui.model.outline import NodeKind, find, outline


def test_outline_of_the_bio_example(examples: Path) -> None:
    document = ModelDocument.open(examples / "bio" / "muscle_slab" / "model.yaml")
    nodes = outline(document.data)
    labels = [node.label for node in nodes]
    assert labels == [
        "muscle_slab",
        "Geometry",
        "Mesh",
        "Materials",
        "Physics",
        "Studies",
        "Probes",
        "Sweep",
    ]
    physics = nodes[4].children[0]
    assert (physics.label, physics.detail, physics.kind) == ("tissue", "Bioheat", NodeKind.ENTRY)
    conditions = physics.children[0]
    assert conditions.path == ("physics", "tissue", "boundary_conditions")
    assert [(c.label, c.detail) for c in conditions.children] == [("1. Convection", "surface")]
    assert nodes[3].children[0].detail == "bio/muscle"


def test_find_gives_the_deepest_node() -> None:
    data = {
        "physics": {
            "heat": {"type": "heat_transfer", "boundary_conditions": [{"type": "temperature"}]}
        }
    }
    nodes = outline(data)
    node = find(nodes, ("physics", "heat", "boundary_conditions", 0, "value"))
    assert node is not None
    assert node.path == ("physics", "heat", "boundary_conditions", 0)
    root = find(nodes, ("unknown",))
    assert root is not None
    assert root.kind is NodeKind.MODEL


def test_outline_of_nothing_still_has_the_main_sections() -> None:
    labels = [node.label for node in outline(None)]
    assert labels == ["Model", "Geometry", "Mesh", "Materials", "Physics", "Studies", "Sweep"]


def test_every_example_has_an_outline(examples: Path) -> None:
    for file in sorted(examples.rglob("*.yaml")):
        nodes = outline(ModelDocument.open(file).data)
        physics = next(node for node in nodes if node.label == "Physics")
        assert physics.children, file


def test_types_are_in_words_and_names_are_not() -> None:
    data = {
        "physics": {
            "heat_transfer": {"type": "heat_transfer"},
            "my_heat": {
                "type": "heat_transfer",
                "boundary_conditions": [{"type": "heat_flux", "boundaries": "left_side"}],
            },
        },
        "materials": {"heat_transfer": {"library": "metals/copper"}},
    }
    nodes = {node.label: node for node in outline(data)}
    first, second = nodes["Physics"].children
    assert (first.label, first.in_file) == ("Heat transfer", "heat_transfer")
    assert (second.label, second.detail) == ("my_heat", "Heat transfer")
    condition = second.children[0].children[0]
    assert (condition.label, condition.detail) == ("1. Heat flux", "left_side")
    assert condition.in_file == "heat_flux"
    assert nodes["Materials"].children[0].label == "heat_transfer"


def test_names_that_are_not_texts_have_a_node() -> None:
    """YAML reads 1 as a number and true as a flag; the window used to stop on them."""
    document = ModelDocument("physics:\n  1:\n    type: heat_transfer\n    sources: [{type: x}]\n")
    node = find(outline(document.data), ("physics", "1"))
    assert node is not None
    assert node.path == ("physics", "1")


def test_a_condition_a_source_and_a_material_say_where_they_are() -> None:
    nodes = outline(
        {
            "materials": {"steel": {"library": "metals/x", "regions": ["a", "b"]}},
            "physics": {
                "heat": {
                    "type": "heat_transfer",
                    "boundary_conditions": [
                        {"type": "temperature", "boundaries": ["hot", "warm", "top"]},
                        {"type": "convection", "interfaces": "joint"},
                        {"type": "insulation"},
                    ],
                    "sources": [{"type": "heat_source", "regions": ["a"]}],
                }
            },
        }
    )
    beside = {node.path: node.type_beside for root in nodes for node in root.walk()}
    conditions = ("physics", "heat", "boundary_conditions")
    assert [beside[*conditions, n] for n in range(3)] == ["hot + 2", "joint", ""]
    assert beside["physics", "heat", "sources", 0] == "a"
    assert beside["materials", "steel"] == "a + 1"
