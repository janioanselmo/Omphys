"""The names that a field takes at once: all of them, and those that nothing else has."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest

from omphys_gui.model.geometry import Preview
from omphys_gui.model.together import Together, together

MODEL: dict[str, Any] = {
    "geometry": {
        "regions": ["core", "shell", "air"],
        "boundaries": ["hot", "cold", "side", "far"],
        "interfaces": {
            "joint": {"between": ["core", "shell"]},
            "skin": {"between": ["shell", "air"]},
        },
    },
    "materials": {
        "copper": {"regions": "core"},
        "steel": {"regions": ["shell"]},
        "new": {"regions": []},
    },
    "physics": {
        "heat": {
            "type": "heat_transfer",
            "boundary_conditions": [
                {"type": "temperature", "boundaries": "hot"},
                {"type": "convection", "boundaries": ["cold", "joint"]},
                {"type": "heat_flux"},
            ],
            "sources": [{"type": "heat_source", "regions": "core"}, {"type": "heat_source"}],
        },
        "solid": {
            "type": "solid_mechanics",
            "regions": ["core"],
            "boundary_conditions": [{"type": "fixed", "boundaries": "side"}],
        },
    },
}


def _field(physics: str, block: str, place: int, key: str) -> tuple[Any, ...]:
    return ("physics", physics, block, place, key)


def test_a_condition_takes_what_no_other_of_its_physics_has() -> None:
    found = together(MODEL, _field("heat", "boundary_conditions", 2, "boundaries"), "boundaries")
    assert found == Together(("hot", "cold", "side", "far"), ("side", "far"))
    own = together(MODEL, _field("heat", "boundary_conditions", 0, "boundaries"), "boundaries")
    assert own.left == ("hot", "side", "far"), "what it has itself is not of another"


def test_interfaces_left() -> None:
    field = _field("heat", "boundary_conditions", 2, "boundaries")
    assert together(MODEL, field, "interfaces").left == ("skin",)


def test_a_source_everywhere_leaves_nothing() -> None:
    first = together(MODEL, _field("heat", "sources", 0, "regions"), "regions")
    assert first == Together(("core", "shell", "air"), ())
    other = together(MODEL, _field("heat", "sources", 1, "regions"), "regions")
    assert other.left == ("shell", "air")


def test_a_physics_in_some_regions_keeps_to_them() -> None:
    field = _field("solid", "boundary_conditions", 0, "boundaries")
    beside = {"hot": {"core"}, "cold": {"shell"}, "side": {"core", "shell"}}
    assert together(MODEL, field, "boundaries", beside).every == ("hot", "side", "far")
    assert together(MODEL, field, "interfaces").every == ("joint",)
    assert together(MODEL, _field("solid", "sources", 0, "regions"), "regions").every == ("core",)


def test_the_regions_without_a_material() -> None:
    found = together(MODEL, ("materials", "new", "regions"), "regions")
    assert found == Together(("core", "shell", "air"), ("air",))


@pytest.mark.parametrize(
    ("path", "kind"),
    [
        (("geometry", "interfaces", "joint", "between"), "regions"),
        (("couplings", "joule", "heat"), "physics"),
        (("geometry", "source", "boundaries", "hot"), "sides"),
    ],
)
def test_names_that_do_not_go_together(path: tuple[str, ...], kind: str) -> None:
    assert together(MODEL, path, kind) == Together()


def test_a_field_like_no_other_has_only_all() -> None:
    assert together(MODEL, ("physics", "heat", "regions"), "regions") == Together(
        ("core", "shell", "air")
    )


@pytest.mark.parametrize("data", [None, {}, {"physics": {"heat": None}}])
def test_a_model_being_written(data: Any) -> None:
    field = _field("heat", "boundary_conditions", 0, "boundaries")
    if data and "physics" in data:
        assert together(data, field, "boundaries") == Together((), ())
    assert together(data, ("materials", "m", "regions"), "regions").every == ()


def test_the_regions_beside_a_boundary() -> None:
    square = Preview.from_json(
        {
            "dimension": 2,
            "points": [[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]],
            "cells": [[0, 1, 2], [0, 2, 3], [0, 1], [1, 2]],
            "cell_dimension": [2, 2, 1, 1],
            "entity": [1, 2, 1, 2],
            "region": [1, 2, 1, 2],
            "boundary": [0, 0, 3, 3],
            "interface": [0, 0, 0, 0],
            "region_tags": {"a": 1, "b": 2},
            "boundary_tags": {"low": 3, "none": 4},
        }
    )
    assert square.regions_beside("boundaries") == {"low": {"a", "b"}}
    assert replace(square, boundary_tags={}).regions_beside("boundaries") == {}
