"""The three questions: every model they make is complete, in both languages."""

from __future__ import annotations

from collections.abc import Iterator
from itertools import product
from pathlib import Path

import pytest

from omphys_gui.model import language
from omphys_gui.model.assistant import (
    MATERIALS,
    NEEDS,
    PHYSICS,
    Body,
    Goal,
    model,
    suitable,
    suits,
)
from omphys_gui.model.library import LibraryMaterial, library_materials
from omphys_gui.model.names import is_name
from omphys_gui.model.validation import validate


@pytest.fixture(params=["en", "es", "pt_BR"])
def spoken(request: pytest.FixtureRequest) -> Iterator[str]:
    language.use(request.param)
    yield request.param
    language.use(language.ENGLISH)


@pytest.fixture(scope="module")
def library() -> tuple[LibraryMaterial, ...]:
    return library_materials(Path(__file__).parent)


@pytest.mark.parametrize(("goal", "body"), list(product(Goal, Body)))
def test_every_model_of_the_page_is_valid_and_ready(
    goal: Goal, body: Body, spoken: str, tmp_path: Path
) -> None:
    for material in MATERIALS:
        document = model(goal, body, material)
        found = validate(document.text, tmp_path)
        assert found.ok and not found.findings, (spoken, material, found.findings)
        assert document.path is None and document.untouched
        (physics,) = document.value(("physics",)).values()
        assert physics["type"] == PHYSICS[goal]
        names = [
            *document.value(("parameters",)),
            *document.value(("geometry", "regions")),
            *document.value(("geometry", "boundaries")),
        ]
        assert all(map(is_name, names))
        assert ("length" in names) is (spoken == "en"), "the names are in the language in use"


@pytest.mark.parametrize("goal", list(Goal))
def test_every_material_offered_makes_a_valid_model(
    goal: Goal, library: tuple[LibraryMaterial, ...], tmp_path: Path
) -> None:
    offered = suitable(library, goal)
    assert {material.id for material in offered} >= set(MATERIALS)
    for material in offered:
        found = validate(model(goal, Body.BAR, material.id).text, tmp_path)
        assert found.ok, (material.id, found.findings)


def test_what_is_not_offered(library: tuple[LibraryMaterial, ...]) -> None:
    by_id = {material.id: material for material in library}
    steel = by_id["metals/carbon_steel_aisi_1020"]  # all of it in tables in temperature
    assert suits(steel, Goal.HEAT)
    assert not suits(steel, Goal.BENDING) and not suits(steel, Goal.CURRENT)
    assert not suits(by_id["fluids/water"], Goal.HEAT)
    assert not suits(by_id["construction/clay_brick"], Goal.CURRENT)
    assert NEEDS.keys() == PHYSICS.keys() == set(Goal)
