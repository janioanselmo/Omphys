"""What a model lacks is told apart from what is wrong in it, and nothing is hidden."""

from __future__ import annotations

import copy
from io import StringIO
from pathlib import Path
from typing import Any

import pytest
from ruamel.yaml import YAML

from omphys_gui.model.document import NEW_MODEL, KeyPath
from omphys_gui.model.missing import explained, without_material
from omphys_gui.model.schema import SchemaIndex
from omphys_gui.model.validation import Finding, Severity, ValidationResult, validate


@pytest.fixture(scope="module")
def index(complete_schema: dict[str, Any]) -> SchemaIndex:
    return SchemaIndex(complete_schema)


def _check(index: SchemaIndex, data: Any, folder: Path) -> tuple[tuple[Finding, ...], Any]:
    stream = StringIO()
    YAML().dump(data, stream)
    raw = validate(stream.getvalue(), folder).findings
    return raw, explained(raw, index, data, lambda _path: 7)


def _read(file: Path) -> Any:
    return YAML(typ="safe").load(file.read_text(encoding="utf-8"))


def test_a_new_model_has_things_to_do_and_no_error(index: SchemaIndex, tmp_path: Path) -> None:
    raw, found = _check(index, YAML(typ="safe").load(NEW_MODEL), tmp_path)
    assert {item.severity for item in raw} == {Severity.ERROR}
    assert [(item.severity, item.message) for item in found] == [
        (Severity.MISSING, "Add a shape, import a geometry file or name the regions"),
        (Severity.MISSING, "Add at least one physics"),
        (Severity.MISSING, "Add a study"),
    ]
    assert "at least 1 item" in found[0].detail


@pytest.mark.parametrize(
    ("path", "value", "text"),
    [
        (("physics", "tissue", "boundary_conditions", 0, "boundaries"), [], "Boundaries"),
        (
            ("physics", "tissue", "boundary_conditions", 0, "external_temperature"),
            None,
            "External temperature",
        ),
        (("physics", "tissue", "boundary_conditions", 0, "type"), None, "Type"),
        (("physics", "tissue", "parameters", "blood_density"), "", "Blood density"),
        (("studies", "heating", "steps", 0, "type"), None, "Type"),
    ],
)
@pytest.mark.parametrize("absent", [True, False])
def test_a_field_to_fill_in(
    index: SchemaIndex, examples: Path, path: KeyPath, value: Any, text: str, absent: bool
) -> None:
    folder = examples / "bio" / "muscle_slab"
    data = _read(folder / "model.yaml")
    if path[0] == "studies":
        path = ("studies", next(iter(data["studies"])), *path[2:])
    holder = data
    for key in path[:-1]:
        holder = holder[key]
    if absent:
        del holder[path[-1]]
    else:
        holder[path[-1]] = value
    _, found = _check(index, data, folder)
    lacking = [item for item in found if item.severity is Severity.MISSING]
    assert [(item.path, item.message) for item in lacking] == [(path, f'Fill in "{text}"')]
    assert not [item for item in found if item.severity is Severity.ERROR]


@pytest.mark.parametrize(
    ("size", "unclear"),
    [(["0,5"], True), (["0,5 cm", "1 cm"], True), (["0.5 cm", "1 cm"], False)],
)
def test_a_value_that_may_be_two(
    index: SchemaIndex, examples: Path, size: list[str], unclear: bool
) -> None:
    folder = examples / "thermal" / "steel_wall"
    data = _read(folder / "model.yaml")
    data["geometry"]["source"]["size"] = size
    raw, found = _check(index, data, folder)
    assert [item.path for item in found] == [item.path for item in raw]
    assert found[0].severity is Severity.ERROR
    assert ("two ways" in found[0].message) is unclear
    assert "needs 3 value(s)" in (found[0].detail if unclear else found[0].message)


def test_a_decimal_comma_in_one_value_keeps_its_message(
    index: SchemaIndex, examples: Path
) -> None:
    folder = examples / "thermal" / "steel_wall"
    data = _read(folder / "model.yaml")
    data["mesh"]["max_size"] = "1,5 cm"
    _, found = _check(index, data, folder)
    assert "use a point for decimals: 1.5 cm" in found[0].message


def test_a_block_of_parameters_that_is_not_there(index: SchemaIndex, examples: Path) -> None:
    folder = examples / "bio" / "muscle_slab"
    data = _read(folder / "model.yaml")
    del data["physics"]["tissue"]["parameters"]
    _, found = _check(index, data, folder)
    assert {item.path[2:] for item in found if item.severity is Severity.MISSING} == {
        ("parameters", key)
        for key in ("blood_density", "blood_heat_capacity", "arterial_temperature")
    }


def test_a_region_without_a_material_is_said_once(index: SchemaIndex, examples: Path) -> None:
    folder = examples / "multiphysics" / "thermal_stress_bar"
    data = _read(folder / "model.yaml")
    data["materials"] = {}
    raw, found = _check(index, data, folder)
    about = [item for item in found if item.message == 'Add a material for the region "bar"']
    assert len(about) == 1 and about[0].path == ("materials",)
    assert len(about[0].detail.splitlines()) > 1
    assert all(item.message in _told(found) for item in raw)


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("materails",), None),  # a key misspelt, with nothing in it
        (("physics", "tissue", "boundary_conditions", 0, "boundaries"), "nowhere"),
        (("physics", "tissue", "boundary_conditions", 0, "heat_transfer_coefficient"), "10 K"),
        (("mesh", "max_size"), "2 kg"),
    ],
)
def test_a_mistake_stays_as_the_check_said_it(
    index: SchemaIndex, examples: Path, path: KeyPath, value: Any
) -> None:
    folder = examples / "bio" / "muscle_slab"
    data = _read(folder / "model.yaml")
    holder = data
    for key in path[:-1]:
        holder = holder[key]
    holder[path[-1]] = value
    raw, found = _check(index, data, folder)
    assert raw and found == raw and raw[0].severity is Severity.ERROR


def test_nothing_the_check_said_is_lost(index: SchemaIndex, examples: Path) -> None:
    """Every key of a coupled model taken out, in turn: each problem is told somewhere."""
    folder = examples / "multiphysics" / "thermal_stress_bar"
    data = _read(folder / "model.yaml")
    for path in _places(data):
        short = copy.deepcopy(data)
        holder = short
        for key in path[:-1]:
            holder = holder[key]
        del holder[path[-1]]
        raw, found = _check(index, short, folder)
        assert all(item.message in _told(found) for item in raw), path
        assert bool(raw) == bool(found), path


def test_a_model_that_lacks_something_is_not_valid() -> None:
    missing = Finding(Severity.MISSING, 'Fill in "Name"', ("name",))
    result = ValidationResult((missing, missing), 0.1)
    assert not result.ok and result.summary() == "2 missing (0.10 s)"


def _told(found: tuple[Finding, ...]) -> str:
    return "\n".join(item.detail or item.message for item in found)


def _places(value: Any, path: KeyPath = ()) -> list[KeyPath]:
    if isinstance(value, dict):
        items = list(value.items())
    else:
        items = list(enumerate(value)) if isinstance(value, list) else []
    return [p for key, inner in items for p in ((*path, key), *_places(inner, (*path, key)))]


def test_the_materials_to_ask_for_and_what_each_must_have(
    index: SchemaIndex, examples: Path
) -> None:
    folder = examples / "multiphysics" / "thermal_stress_bar"
    data = _read(folder / "model.yaml")
    data["materials"] = {}
    _, found = _check(index, data, folder)
    asked = without_material(found, data)
    assert list(asked) == ["bar"]
    assert asked["bar"] >= {"thermal_conductivity", "youngs_modulus", "poissons_ratio"}
    shape = Finding(Severity.MISSING, "Add a shape", ("geometry", "source"))
    assert not without_material((*found, shape), data), "the geometry comes first"
    wrong = Finding(Severity.ERROR, "2 kg is not a length", ("mesh", "max_size"))
    assert not without_material((wrong, *found), data), "and so does what is wrong"


BEAM = """
schema_version: 2
name: beam
geometry:
  space: 2d
  regions: [beam]
  boundaries: [wall]
  source:
    shapes: {beam: {primitive: rectangle, size: [1 m, 5 cm]}}
    regions: {beam: beam}
    boundaries: {wall: beam.xmin}
mesh: {max_size: 1 cm}
materials:
  m: {library: LIBRARY, regions: beam}
physics:
  s: {type: solid_mechanics_plane_stress, boundary_conditions: [{type: fixed, boundaries: wall}]}
studies: {s: {steps: [{type: stationary}]}}
"""


@pytest.mark.parametrize(
    "library",
    [
        "metals/carbon_steel_aisi_1020",
        "metals/inconel_625",
        "metals/inconel_718",
        "ceramics/alumina_995",
    ],
)
def test_a_value_of_the_library_that_varies_is_not_a_blank(
    index: SchemaIndex, tmp_path: Path, library: str
) -> None:
    """With no physics that calculates the temperature, it is that of 20 degC (ADR 0094)."""
    data = YAML(typ="safe").load(BEAM.replace("LIBRARY", library))
    _, found = _check(index, data, tmp_path)
    assert {item.severity for item in found} <= {Severity.NOTE, Severity.WARNING}
    assert any("youngs_modulus = " in item.message for item in found)

    # Far from its table it is told at the property, and is not one to fill in either.
    data["physics"]["s"]["material_temperature"] = "2000 degC"
    _, found = _check(index, data, tmp_path)
    [young] = [item for item in found if item.path[-1:] == ("youngs_modulus",)]
    assert young.severity is Severity.ERROR and "has a table from" in young.message
    assert not [item for item in found if item.message.startswith("Fill in")]


def test_a_value_that_follows_what_nothing_calculates_is_told_in_plain_words(
    index: SchemaIndex, tmp_path: Path
) -> None:
    data = YAML(typ="safe").load(BEAM.replace("LIBRARY", "metals/copper"))
    table = {"pressure": ["1 bar", "2 bar"], "value": ["100 GPa", "110 GPa"]}
    data["materials"]["m"]["properties"] = {"youngs_modulus": {"table": table}}
    _, found = _check(index, data, tmp_path)
    [young] = [item for item in found if item.path[-1:] == ("youngs_modulus",)]
    assert young.severity is Severity.ERROR and young.message == (
        'The value of "Young\'s modulus" in "m" changes with the pressure, which no physics '
        "of the model calculates. Give it one value in this material, or choose another material."
    )
    assert "is tabulated in pressure" in young.detail


def test_a_property_that_the_library_lacks_is_still_to_fill_in(
    index: SchemaIndex, tmp_path: Path
) -> None:
    data = YAML(typ="safe").load(BEAM.replace("LIBRARY", "fluids/water"))
    _, found = _check(index, data, tmp_path)
    assert 'Fill in "Young\'s modulus"' in {item.message for item in found}


def test_a_value_that_a_coupling_cannot_read_is_told_alike(index: SchemaIndex) -> None:
    said = (
        "coupling c (material x/y: electrical_conductivity) reads temperature, which no other "
        "physics of the model solves; fields: electric_potential"
    )
    path = ("materials", "m", "properties", "electrical_conductivity")
    item = Finding(Severity.ERROR, said, path)
    data = {"materials": {"m": {"library": "x/y", "regions": "a"}}}
    (found,) = explained((item,), index, data, lambda _path: None)
    assert found.severity is Severity.ERROR and "changes with the temperature" in found.message


def test_a_component_along_an_axis_of_another_space_is_told_in_plain_words(
    index: SchemaIndex, tmp_path: Path
) -> None:
    data = YAML(typ="safe").load(BEAM.replace("LIBRARY", "metals/copper"))
    load = {"type": "traction", "boundaries": "wall", "traction_z": "1 MPa"}
    data["physics"]["s"]["boundary_conditions"] = [load]
    _, found = _check(index, data, tmp_path)
    (about,) = [item for item in found if item.path[-1:] == ("traction_z",)]
    assert about.message == "This model has no axis z: clear this value."
    assert "components of a 2d" in about.detail


def test_every_blank_is_told_at_once(index: SchemaIndex, examples: Path) -> None:
    """The check stops at the first stage that finds a problem; what lacks elsewhere is told."""
    folder = examples / "bio" / "muscle_slab"
    data = _read(folder / "model.yaml")
    data["studies"] = {}
    conditions = ("physics", "tissue", "boundary_conditions")
    data["physics"]["tissue"]["boundary_conditions"] = [
        {"type": "temperature", "boundaries": ["deep"]},
        {"type": "convection", "boundaries": [], "external_temperature": ""},
    ]
    del data["geometry"]["source"]["size"]
    _, found = _check(index, data, folder)
    lacking = {item.path for item in found if item.severity is Severity.MISSING}
    assert lacking >= {
        ("studies",),
        (*conditions, 0, "temperature"),
        (*conditions, 1, "boundaries"),
        (*conditions, 1, "external_temperature"),
        (*conditions, 1, "heat_transfer_coefficient"),
    }
    assert all(item.line for item in found)


def test_a_complete_model_has_no_blank(index: SchemaIndex, examples: Path) -> None:
    wrong = Finding(Severity.ERROR, "something else", ("mesh", "max_size"))
    for file in sorted(examples.glob("*/*/model.yaml")):
        found = explained((wrong,), index, _read(file), lambda _path: 1)
        assert found == (wrong,), file
