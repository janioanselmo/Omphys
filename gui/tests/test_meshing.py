"""What the window says and writes of the mesh, without Qt (ADR 0075)."""

from __future__ import annotations

from typing import Any

import pytest

from omphys_gui.model.document import ModelDocument
from omphys_gui.model.geometry import set_source
from omphys_gui.model.meshing import (
    BY_HAND,
    MANY_CELLS,
    MeshChoice,
    MeshFacts,
    choice,
    choose,
    first_size,
)


def test_a_new_model_begins_at_normal() -> None:
    assert choice(ModelDocument()) == MeshChoice("normal")


@pytest.mark.parametrize(
    ("mesh", "chosen"),
    [
        ("{}", BY_HAND),
        ("{max_size: 1 mm}", BY_HAND),
        ("{level: fine}", "fine"),
        ("{level: x}", ""),
    ],
)
def test_the_choice_of_a_model(mesh: str, chosen: str) -> None:
    assert choice(ModelDocument(f"mesh: {mesh}\n")) == MeshChoice(chosen)


def test_a_mesh_file_leaves_nothing_to_choose() -> None:
    document = ModelDocument()
    set_source(document, {"mesh": "part.msh"})
    assert document.value(("mesh", "level")) is None  # the check refuses both
    assert choice(document).from_file


def test_by_hand_keeps_a_size_that_is_there_and_the_rest() -> None:
    document = ModelDocument("mesh:\n  max_size: 3 mm  # mine\n  optimize: true\n")
    choose(document, BY_HAND, "1 mm")
    assert "max_size: 3 mm  # mine" in document.text
    choose(document, "coarse")
    assert document.value(("mesh",)) == {"level": "coarse", "optimize": True}


@pytest.mark.parametrize(
    ("diagonal", "size"), [(3.0, "100 mm"), (0.09, "2 mm"), (3e-5, "1 um"), (60, "2 m"), (0, None)]
)
def test_the_first_size_by_hand_is_round(diagonal: float, size: str | None) -> None:
    assert first_size([(0, 0, 0), (diagonal, 0, 0)]) == size


def test_the_facts_of_a_mesh() -> None:
    report: dict[str, Any] = {
        "level": {"name": "fine", "size_m": 0.01, "smallest_size_m": 1e-4, "limited": {}},
        "mesh": {"cells": 1200, "quality": {"sicn": {"min": 0.08}, "below_threshold": 3}},
    }
    facts = MeshFacts.read(report)
    assert facts == MeshFacts(1200, None, 0.08, 3, limited=True, largest=0.01, smallest=1e-4)
    assert not facts.many
    assert MeshFacts.read({"estimated_cells": 2_000_000}).many
    assert MeshFacts.read({}) == MeshFacts()


@pytest.mark.parametrize(
    ("mesh", "physics", "told"),
    [
        ("{level: normal}", "{s: {type: solid_mechanics}}", False),
        ("{level: normal}", "{s: {type: solid_mechanics, discretization: {degree: 1}}}", True),
        ("{level: normal}", "{s: {type: solid_mechanics, discretization: {degree: 2}}}", False),
        ("{level: normal}", "{h: {type: heat_transfer}}", False),
        ("{level: normal}", "[]", False),
        ("{max_size: 1 mm}", "{s: {type: solid_mechanics}}", False),
    ],
)
def test_a_solid_of_degree_1_is_told_with_a_level(mesh: str, physics: str, told: bool) -> None:
    document = ModelDocument(f"mesh: {mesh}\nphysics: {physics}\n")
    assert choice(document).stiff_solid is told


def test_the_window_asks_from_the_number_that_a_run_warns() -> None:
    from omphys.application.use_cases import mesh_levels

    assert MANY_CELLS == mesh_levels.MANY_CELLS
