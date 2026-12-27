"""What an interface of a co-simulation reads and writes, and its exchange, as fields."""

from __future__ import annotations

import copy
import re
from pathlib import Path
from typing import Any

import pytest

from omphys_gui.model.document import DocumentError, KeyPath, ModelDocument
from omphys_gui.model.exchange_edit import (
    BOUNDARY_FLOWS,
    DATA,
    FLUX_FORMS,
    GIVEN,
    READ_FLAGS,
    SENDS,
    located,
)
from omphys_gui.model.forms import REMOVE, FieldKind, FieldSpec, apply_edit, form_at
from omphys_gui.model.schema import SchemaIndex
from omphys_gui.model.validation import Finding, validate

pytest.importorskip("omphys_cosim")
pytest.importorskip("omphys_battery")

BLOCK = ("co_simulation",)
WET = (*BLOCK, "interfaces", "wet")
CELL = (*BLOCK, "interfaces", "lg_m50")
EXCHANGE = (*BLOCK, "exchange")


@pytest.fixture(scope="module")
def index(complete_schema: dict[str, Any]) -> SchemaIndex:
    return SchemaIndex(complete_schema)


@pytest.fixture
def tank(examples: Path) -> ModelDocument:
    return ModelDocument.open(examples / "cosim" / "stirred_tank" / "model.yaml")


@pytest.fixture
def battery(examples: Path) -> ModelDocument:
    return ModelDocument.open(examples / "multiphysics" / "battery_discharge" / "model.yaml")


def _spec(index: SchemaIndex, document: ModelDocument, path: KeyPath) -> FieldSpec:
    node = path[:3] if path[1:2] == ("interfaces",) else path[:1]
    return next(s for s in form_at(index, document.data, node).walk() if s.path == path)


def _press(index: SchemaIndex, document: ModelDocument, group: KeyPath) -> KeyPath:
    [button] = _spec(index, document, group).buttons
    assert apply_edit(document, index, button.path, button.edit)
    return button.path


def _changed(before: str, after: str) -> list[tuple[str, str]]:
    old, new = before.splitlines(), after.splitlines()
    assert len(old) == len(new)
    return [
        (" ".join(a.split()), " ".join(b.split())) for a, b in zip(old, new, strict=True) if a != b
    ]


def test_the_keys_declared_are_those_the_module_takes(
    index: SchemaIndex, tank: ModelDocument
) -> None:
    """The reader lists its keys when it refuses one: the schema must have them all."""

    def told(block: str, keyword: str) -> list[str]:
        return list(index.raw_at(tank.data, (*WET, block))[0][keyword])

    for block, name, known in (
        ("read", "Water-Temperature", {"name", "unit", "vector", *told("read", READ_FLAGS)}),
        ("write", "Heat-Flow", {"field", "flux", *told("write", FLUX_FORMS)}),
    ):
        path = (*WET, block, name, "other")
        changed = ModelDocument(tank.text)
        changed.set_value(path, 1)
        [message] = [f.message for f in validate(changed.text).errors if f.path == path]
        assert set(re.split(r", ", message.partition("keys: ")[2])) == known


def test_what_is_there_is_shown_as_fields(index: SchemaIndex, tank: ModelDocument) -> None:
    fields = {s.path[3:]: s for s in form_at(index, tank.data, WET).walk() if len(s.path) > 3}
    assert fields[("read", DATA, 0)].shown == "Water-Temperature"
    assert fields[("read", "Water-Temperature", "unit")].kind is FieldKind.SUGGESTION
    assert fields[("read", "Water-Temperature", "nodal")].kind is FieldKind.BOOLEAN
    assert fields[("write", SENDS, 0)].shown == "flux"
    assert fields[("write", GIVEN, 0)].shown == "nodal"
    assert ("write", "Heat-Flow", "field") not in fields
    assert not [s for s in fields.values() if s.kind is FieldKind.YAML]


def test_an_edit_changes_only_its_line(index: SchemaIndex, tank: ModelDocument) -> None:
    comment = " # W leaving through each node"
    before = tank.text
    apply_edit(tank, index, (*WET, "write", GIVEN, 0), "density")
    after = f"Heat-Flow: {{flux: heat_flow, density: true}}{comment}"
    assert _changed(before, tank.text) == [
        (f"Heat-Flow: {{flux: heat_flow, nodal: true}}{comment}", after)
    ]
    before = tank.text
    apply_edit(tank, index, (*WET, "write", DATA, 0), "Flow")
    assert _changed(before, tank.text) == [(after, after.replace("Heat-Flow", "Flow"))]
    apply_edit(tank, index, (*WET, "write", SENDS, 0), "field")
    apply_edit(tank, index, (*WET, "write", "Flow", "field"), "temperature")
    assert re.search(rf"Flow: {{field: temperature}} *{comment}", tank.text)
    before = tank.text
    flag = (*WET, "read", "Water-Temperature", "vector")
    apply_edit(tank, index, flag, True)
    assert "{name: T_water, unit: K, vector: true}" in tank.text
    apply_edit(tank, index, flag, False)
    assert tank.text == before


def test_the_field_solved_is_offered(index: SchemaIndex, tank: ModelDocument) -> None:
    last = _press(index, tank, (*WET, "write"))
    assert last == (*WET, "write", DATA, 1)
    assert tank.value((*WET, "write", "data")) == {"field": "temperature"}
    assert _spec(index, tank, (*WET, "write", "data", "field")).choices == ("temperature",)
    tank.set_value((*WET, "physics"), "gone")
    assert _spec(index, tank, (*WET, "write", "data", "field")).choices == ()


def test_everything_written_by_the_fields_is_what_one_writes_by_hand(
    index: SchemaIndex, tank: ModelDocument
) -> None:
    before = tank.text
    for block in ("read", "write"):
        [entry] = [s for s in _spec(index, tank, (*WET, block)).fields]
        _press(index, tank, entry.path)
        assert tank.value((*WET, block)) is None  # none left: the key goes too
    _press(index, tank, (*WET, "read"))
    apply_edit(tank, index, (*WET, "read", DATA, 0), "Water-Temperature")
    apply_edit(tank, index, (*WET, "read", "Water-Temperature", "name"), "T_water")
    apply_edit(tank, index, (*WET, "read", "Water-Temperature", "unit"), "K")
    _press(index, tank, (*WET, "write"))
    apply_edit(tank, index, (*WET, "write", DATA, 0), "Heat-Flow")
    apply_edit(tank, index, (*WET, "write", SENDS, 0), "flux")
    apply_edit(tank, index, (*WET, "write", "Heat-Flow", "flux"), "heat_flow")
    apply_edit(tank, index, (*WET, "write", GIVEN, 0), "nodal")
    assert tank.text == before.replace("   # W leaving through each node", "")
    assert validate(tank.text, tank.base_folder).ok


def test_a_name_that_is_taken_or_empty_is_refused(index: SchemaIndex, tank: ModelDocument) -> None:
    _press(index, tank, (*WET, "read"))
    before = tank.text
    for value in ("Water-Temperature", REMOVE):
        with pytest.raises(DocumentError):
            apply_edit(tank, index, (*WET, "read", DATA, 1), value)
        assert tank.text == before


def test_an_interface_of_regions_has_the_short_form(
    index: SchemaIndex, battery: ModelDocument
) -> None:
    before = battery.text
    entry = _spec(index, battery, (*CELL, "read", "q_cell"))
    assert [(s.title, s.kind) for s in entry.fields] == [
        ("Name", FieldKind.TEXT),
        ("Unit", FieldKind.SUGGESTION),
    ]
    _press(index, battery, entry.path)
    _press(index, battery, (*CELL, "read"))
    apply_edit(battery, index, (*CELL, "read", DATA, 0), "q_cell")
    apply_edit(battery, index, (*CELL, "read", "q_cell"), "W/m^3")
    assert "      read: {q_cell: W/m^3}\n" in battery.text
    assert battery.data == ModelDocument(before).data


def test_the_flows_that_the_physics_declares_are_offered(
    index: SchemaIndex, complete_schema: dict[str, Any], tank: ModelDocument
) -> None:
    flux = (*WET, "write", "Heat-Flow", "flux")
    spec = _spec(index, tank, flux)
    assert (spec.kind, spec.choices) == (FieldKind.SUGGESTION, ("heat_flow",))
    apply_edit(tank, index, flux, "another_flow")  # the physics may report more
    assert "{flux: another_flow, nodal: true}" in tank.text
    silent = copy.deepcopy(complete_schema)
    for rule in silent["$defs"]["PhysicsDoc"]["allOf"]:
        rule["then"].pop(BOUNDARY_FLOWS, None)
    assert _spec(SchemaIndex(silent), tank, flux).kind is FieldKind.TEXT


def test_the_field_shown_says_what_each_form_is(index: SchemaIndex, tank: ModelDocument) -> None:
    given = _spec(index, tank, (*WET, "write", GIVEN, 0))
    assert given.choices == ("density", "nodal")
    assert "density: per unit of area" in given.description


def test_what_no_field_can_hold_stays_yaml(index: SchemaIndex, tank: ModelDocument) -> None:
    odd = {"a": "K", "b": {"name": "b", "unit": "K", "more": [1]}}
    tank.set_value((*WET, "read"), odd)
    tank.set_value((*WET, "write"), {"c": {"field": "t", "flux": "f"}, "d": 3})
    for path in (("read", "a"), ("read", "b", "more"), ("write", "c"), ("write", "d")):
        inside = [s for s in form_at(index, tank.data, WET).walk() if s.path == (*WET, *path)]
        assert inside[-1].kind is FieldKind.YAML, path
    tank.set_value((*BLOCK, "type"), "another")
    assert _spec(index, tank, (*WET, "write")).kind is FieldKind.YAML
    assert _spec(index, tank, (*WET, "read")).kind is FieldKind.GROUP
    tank.set_value((*WET, "read"), 3)
    assert _spec(index, tank, (*WET, "read")).kind is FieldKind.YAML


def test_an_exchange_is_a_word_until_it_has_details(
    index: SchemaIndex, battery: ModelDocument
) -> None:
    def keys() -> list[str]:
        return [s.key for s in _spec(index, battery, EXCHANGE).fields]

    before = battery.text
    assert keys() == ["scheme"]
    apply_edit(battery, index, (*EXCHANGE, "scheme"), "implicit")
    word = battery.text
    assert "  exchange: implicit\n" in word
    assert keys() == ["scheme", "tolerance", "max_iterations"]
    apply_edit(battery, index, (*EXCHANGE, "tolerance"), REMOVE)
    assert battery.text == word
    apply_edit(battery, index, (*EXCHANGE, "tolerance"), "1 mK")
    assert "  exchange: {scheme: implicit, tolerance: 1 mK}\n" in battery.text
    apply_edit(battery, index, (*EXCHANGE, "max_iterations"), 30)
    assert "{scheme: implicit, tolerance: 1 mK, max_iterations: 30}" in battery.text
    assert validate(battery.text, battery.base_folder).ok
    apply_edit(battery, index, (*EXCHANGE, "max_iterations"), REMOVE)
    apply_edit(battery, index, (*EXCHANGE, "scheme"), "explicit")
    assert keys() == ["scheme", "tolerance"]  # what is written shows, with its problem
    [problem] = validate(battery.text, battery.base_folder).errors
    assert problem.path == (*EXCHANGE, "tolerance")
    apply_edit(battery, index, (*EXCHANGE, "scheme"), "implicit")
    apply_edit(battery, index, (*EXCHANGE, "tolerance"), REMOVE)
    assert battery.text == word
    apply_edit(battery, index, (*EXCHANGE, "scheme"), REMOVE)
    assert battery.text == before


READS = "{name: T_water, unit: K}"
SENT = "{flux: heat_flow, nodal: true}"
READ_AT, WRITE_AT = ("read", "Water-Temperature"), ("write", "Heat-Flow")


@pytest.mark.parametrize(
    ("old", "new", "place"),
    [
        (READS, "{name: , unit: K}", (*READ_AT, "name")),
        (READS, "{name: T_water, unit: }", (*READ_AT, "unit")),
        (READS, "{name: T_water, unit: foo}", (*READ_AT, "unit")),
        (READS, "{name: 3x, unit: K}", (*READ_AT, "name")),
        ("T_water", "temperature", (*READ_AT, "name")),
        (READS, "K", READ_AT),
        (SENT, "{flux: heat_flow}", ("write", GIVEN, 0)),
        (SENT, "{flux: heat_flow, nodal: true, density: true}", ("write", GIVEN, 0)),
        (SENT, "{flux: , nodal: true}", (*WRITE_AT, "flux")),
        (SENT, "{field: }", (*WRITE_AT, "field")),
        (SENT, "{field: foo}", (*WRITE_AT, "field")),
        (SENT, "{}", ("write", SENDS, 0)),
    ],
)
def test_a_problem_shows_at_its_field(
    index: SchemaIndex, tank: ModelDocument, old: str, new: str, place: KeyPath
) -> None:
    document = ModelDocument(tank.text.replace(old, new))
    form = form_at(index, document.data, WET)
    errors = [
        located(f, document.value, document.line_of)
        for f in validate(document.text, tank.base_folder).errors
    ]
    found = [form.find(f.path) for f in errors if f.path[:3] == WET]
    assert found and all(s is not None and s.path == (*WET, *place) for s in found), errors


def test_only_a_problem_of_an_interface_is_taken_to_a_field(tank: ModelDocument) -> None:
    for path in ((), WET, ("physics",)):
        finding = Finding("error", "unknown unit 'm'", path)  # type: ignore[arg-type]
        assert located(finding, tank.value, tank.line_of) == finding
