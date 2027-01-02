"""Views of the results kept in the model file (ADR 0076): what they name, and their edits."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
import yaml

from omphys_gui.model import nodes, views
from omphys_gui.model.document import DocumentError, ModelDocument
from omphys_gui.model.results import RunResults, open_results
from omphys_gui.model.schema import SchemaIndex

DATA = Path(__file__).parent / "data"

MODEL = """\
schema_version: 2
name: wall
geometry: {space: 1d, regions: [wall], boundaries: [front]}
materials: {}
physics:
  heat: {type: heat_transfer}
studies:
  heating: {steps: [{type: stationary}]}
probes:
  through: {line: {from: [0 mm], to: [20 mm], points: 9}}
# the views
views:
  Front: {type: picture, field: temperature, physics: heat, study: heating}  # the hot one
  Along the wall: {type: probes, field: temperature, physics: heat, probe: through}
"""


@pytest.fixture
def ramped() -> RunResults:
    return open_results(DATA / "ramped_wall")


def test_a_view_names_a_field_only_as_far_as_needed(ramped: RunResults) -> None:
    (field,) = ramped.fields
    assert views.reference(ramped, field) == {"field": "temperature", "physics": "heat"}
    again = replace(field, step=2)
    other = replace(field, study="cooling")
    several = replace(ramped, fields=(field, again, other))
    assert views.reference(several, again) == {
        "field": "temperature",
        "physics": "heat",
        "study": "heating",
        "step": 2,
    }
    for place, one in enumerate(several.fields):
        assert views.find_field(views.reference(several, one), several) == place
    assert views.find_field({"field": "temperature"}, several) == 0  # the first that has it


def test_a_field_that_is_gone_is_said(ramped: RunResults) -> None:
    with pytest.raises(views.ViewGoneError, match=r"do not have displacement \(solid\)"):
        views.find_field({"field": "displacement", "physics": "solid"}, ramped)


def test_the_last_instant_stays_the_last(ramped: RunResults) -> None:
    (field,) = ramped.fields
    last = len(field.frames) - 1
    assert views.instant_of(field, last) == {}
    longer = replace(field, frames=(*field.frames, replace(field.frames[-1], value=660.0)))
    assert views.find_frame({}, longer).index == last + 1
    assert views.instant_of(field, 1) == {"time": "60 s"}
    assert views.find_frame({"time": "1 min"}, field) == views.Instant(1)
    near = views.find_frame({"time": "100 s"}, field)
    assert near.index == 2 and "closest, 120 s" in near.note
    with pytest.raises(views.ViewGoneError, match="not a time"):
        views.find_frame({"time": "1 mm"}, field)


def test_a_mode_is_the_one_of_its_number() -> None:
    field = open_results(DATA / "cantilever_modes").fields[0]
    assert views.instant_of(field, 0) == {} and views.instant_of(field, 1) == {"mode": 2}
    assert views.find_frame({"mode": 2}, field).index == 1
    with pytest.raises(views.ViewGoneError, match="mode 9"):
        views.find_frame({"mode": 9}, field)


def test_views_are_the_same_but_for_rounding_and_defaults() -> None:
    camera = {"position": [1.0, 0.0, 0.0], "target": [0.0, 0.0, 0.0], "up": [0.0, 0.0, 1.0]}
    view = {"type": "picture", "field": "t", "cut": {"type": "slice", "position": 0.5}}
    assert views.same(view, {**view, "arrows": False, "component": None})
    assert views.same({**view, "camera": camera}, {**view, "camera": {**camera, "up": [0, 0, 1]}})
    turned = {**camera, "position": [0.9, 0.1, 0.0]}
    assert not views.same({**view, "camera": camera}, {**view, "camera": turned})
    assert not views.same({**view, "camera": camera}, view)
    assert not views.same(view, {**view, "cut": {"type": "slice", "position": 0.6}})


def test_the_same_view_may_be_said_in_other_words(ramped: RunResults) -> None:
    view = {"type": "picture", "field": "temperature", "time": "2 min"}
    assert views.same(view, {**view, "physics": "heat", "time": "120 s"}, ramped)
    assert views.same({**view, "time": "130 s"}, view, ramped)  # the closest instant is shown
    assert not views.same(view, {**view, "time": "60 s"}, ramped)
    assert views.same(  # the last instant
        {**view, "time": "600 s"}, {"type": "picture", "field": "temperature"}, ramped
    )
    line = {"type": "line", "field": "temperature", "from": ["0 mm"], "to": ["1 cm"]}
    assert views.same(line, {**line, "from": ["0 m", 0.0, 0], "to": ["0.01 m"]}, ramped)
    probes = {"type": "probes", "field": "temperature", "probe": "through", "time": "1 min"}
    assert views.same(probes, {**probes, "physics": "heat", "time": "60 s"}, ramped)


@pytest.mark.parametrize(
    ("view", "name"),
    [
        ({"type": "picture", "field": "temperature"}, "Temperature"),
        (
            {"type": "picture", "field": "displacement", "component": "y", "mode": 2},
            "Displacement y, mode 2",
        ),
        (
            {"type": "picture", "field": "temperature", "cut": {"type": "slice", "normal": "z"}},
            "Temperature, slice in z",
        ),
        ({"type": "line", "field": "temperature", "along": "x"}, "Temperature, along x"),
        ({"type": "probes", "field": "temperature"}, "Temperature, point probes"),
        ({"type": "table", "table": "modes"}, "Modes"),
    ],
)
def test_the_name_offered_says_what_is_shown(view: dict[str, Any], name: str) -> None:
    assert views.suggested_name(view) == name
    assert views.described(view)


@pytest.mark.parametrize(
    "name", ["yes", "12", "1:30", "a: b", "# one", "Corte à meia-altura", "~"]
)
def test_any_name_is_read_back_as_a_text(name: str) -> None:
    """By the reader of the engine too, for which ``yes`` and ``1:30`` are other values."""
    document = ModelDocument(MODEL)
    path = views.add(document, name, {"type": "table", "table": "modes", "arrows": False})
    assert path == ("views", name)
    assert list(yaml.safe_load(document.text)["views"])[-1] == name
    assert yaml.safe_load(document.text)["views"][name] == {"type": "table", "table": "modes"}


def test_a_name_is_needed_and_must_be_free() -> None:
    document = ModelDocument(MODEL)
    for name, why in (("  ", "needs a name"), ("Front", "called Front already")):
        with pytest.raises(DocumentError, match=why):
            views.add(document, name, {"type": "table", "table": "modes"})
    assert views.free_name(["a", "a (2)"], "a") == "a (3)"


def test_edits_keep_the_comments_and_the_order(complete_schema: dict[str, Any]) -> None:
    document, index = ModelDocument(MODEL), SchemaIndex(complete_schema)
    path = ("views", "Front")
    copied = views.duplicate(document, path)
    assert views.names(document.data) == ("Front", "Front (2)", "Along the wall")
    assert nodes.can_move(document.data, copied, -1) and not nodes.can_move(
        document.data, copied, 2
    )
    assert nodes.move(document, copied, -1) == copied
    assert views.names(document.data)[0] == "Front (2)"
    assert nodes.rename(document, index, path, "A frente quente") == ("views", "A frente quente")
    nodes.remove(document, copied)
    assert views.names(document.data) == ("A frente quente", "Along the wall")
    assert "# the hot one" in document.text and "# the views" in document.text


def test_a_view_follows_the_names_it_has(complete_schema: dict[str, Any]) -> None:
    document, index = ModelDocument(MODEL), SchemaIndex(complete_schema)
    nodes.rename(document, index, ("physics", "heat"), "warmth")
    nodes.rename(document, index, ("studies", "heating"), "day")
    nodes.rename(document, index, ("probes", "through"), "depth")
    front = document.value(("views", "Front"))
    assert (front["physics"], front["study"]) == ("warmth", "day")
    assert document.value(("views", "Along the wall", "probe")) == "depth"
