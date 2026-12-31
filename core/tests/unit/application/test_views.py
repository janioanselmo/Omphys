"""The ``views`` of a model file (ADR 0076): their shape is checked, and a run ignores them."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import TypeAdapter, ValidationError

from omphys.application.dto.schema import ViewDoc
from omphys.application.use_cases.run_model import model_fingerprint, source_fingerprint

VIEW: TypeAdapter[Any] = TypeAdapter(ViewDoc)
CAMERA = {"position": [1, 1, 1], "target": [0, 0, 0], "up": [0, 0, 1]}


@pytest.mark.parametrize(
    "view",
    [
        {"type": "picture", "field": "temperature"},
        {
            "type": "picture",
            "field": "displacement",
            "physics": "solid",
            "study": "main",
            "step": 2,
            "component": "y",
            "time": "60 s",
            "cut": {"type": "slice", "normal": "z", "position": 0.25},
            "deformed": 100,
            "arrows": True,
            "same_colours": True,
            "pictures_per_second": 30,
            "camera": CAMERA,
        },
        {"type": "line", "field": "temperature", "along": "x"},
        {"type": "line", "field": "temperature", "along": "x", "same_colours": True},
        {"type": "line", "field": "T", "from": ["0 m", "0 m"], "to": ["1 m", "0 m"], "points": 9},
        {"type": "line", "field": "T", "along": "x", "pictures_per_second": 1},
        {"type": "probes", "field": "temperature", "probe": "axis", "as_table": True},
        {"type": "table", "table": "boundary_quantities"},
    ],
)
def test_the_kinds_of_view(view: dict[str, Any]) -> None:
    assert VIEW.validate_python(view).type == view["type"]


@pytest.mark.parametrize(
    "view",
    [
        {"type": "drawing", "field": "temperature"},
        {"type": "picture"},
        {"type": "picture", "field": "t", "cut": {"type": "slice", "position": 2}},
        {"type": "picture", "field": "t", "camera": {**CAMERA, "up": [0, 1]}},
        {"type": "picture", "field": "t", "colour": "red"},
        {"type": "picture", "field": "t", "pictures_per_second": 0},
        {"type": "line", "field": "t", "along": "x", "pictures_per_second": 31},
        {"type": "line", "field": "t"},
        {"type": "line", "field": "t", "from": ["0 m"]},
        {"type": "line", "field": "t", "along": "x", "from": ["0 m"], "to": ["1 m"]},
        {"type": "table", "table": "other"},
    ],
)
def test_what_a_view_cannot_be(view: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        VIEW.validate_python(view)


def test_a_view_does_not_make_a_finished_run_stale() -> None:
    """A sweep skips the points of the same model; a view changes none of them."""
    model = {"name": "wall", "physics": {"heat": {"type": "heat_transfer"}}}
    kept = {**model, "views": {"Front": {"type": "picture", "field": "temperature"}}}
    assert model_fingerprint(kept) == model_fingerprint(model)
    assert source_fingerprint(kept) == source_fingerprint(model)
    assert model_fingerprint({**kept, "name": "slab"}) != model_fingerprint(model)
