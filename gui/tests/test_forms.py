from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from omphys_gui.model.document import KeyPath, ModelDocument
from omphys_gui.model.forms import (
    REMOVE,
    FieldKind,
    FieldSpec,
    apply_edit,
    form_at,
    known_names,
    names_of,
    names_value,
    yaml_value,
)
from omphys_gui.model.schema import SchemaIndex


@pytest.fixture(scope="module")
def index(complete_schema: dict[str, Any]) -> SchemaIndex:
    return SchemaIndex(complete_schema)


def physics_types(index: SchemaIndex) -> tuple[str, ...]:
    return tuple(index.definitions["PhysicsDoc"]["properties"]["type"]["enum"])


def model_with(kind: str, lists: dict[str, list[Any]] | None = None) -> dict[str, Any]:
    return {
        "schema_version": 2,
        "name": "m",
        "geometry": {"space": "3d", "regions": ["a"], "boundaries": ["left", "right"]},
        "physics": {"p": {"type": kind, **(lists or {})}},
        "studies": {"s": {"steps": [{"type": "stationary"}]}},
    }


def test_a_form_for_every_physics_condition_and_source(index: SchemaIndex) -> None:
    """Every installed physics, and each of its conditions and sources, gets a full form."""
    checked = 0
    for kind in physics_types(index):
        physics = form_at(index, model_with(kind), ("physics", "p"))
        assert physics.fields[0].key == "type"
        assert kind in physics.fields[0].choices
        assert all(
            spec.kind is not FieldKind.YAML for spec in physics.walk() if spec.key == "regions"
        )
        for group in ("boundary_conditions", "sources"):
            raw, _ = index.raw_at(model_with(kind, {group: [{}]}), ("physics", "p", group, 0))
            variants = index.variants(raw)
            for name, variant in variants.items():
                data = model_with(kind, {group: [{"type": name}]})
                form = form_at(index, data, ("physics", "p", group, 0))
                fields = {spec.key: spec for spec in form.fields}
                assert fields["type"].kind is FieldKind.CHOICE
                assert set(fields["type"].choices) == set(variants)
                known = {k for k in variant.get("properties", {}) if not k.endswith("_r")}
                assert known <= set(fields), (kind, name)  # the model is in x, y and z
                for spec in form.fields:
                    if spec.key in ("boundaries", "regions", "interfaces"):
                        assert spec.kind is FieldKind.NAMES and spec.picks, (kind, name)
                    rule = variant["properties"].get(spec.key, {})
                    if rule.get("x-omphys-kind") == "quantity":
                        assert spec.kind is FieldKind.QUANTITY, (kind, name, spec.key)
                checked += 1
    assert checked >= 40  # 47 with the official modules (11/12/2026)


def test_bio_example_form_shows_its_differentials(index: SchemaIndex, examples: Path) -> None:
    """Acceptance (ADR 0036, focus on differentials): bioheat parameters, damage options."""
    data = ModelDocument.open(examples / "bio" / "muscle_slab" / "model.yaml").data
    form = form_at(index, data, ("physics", "tissue"))
    fields = {spec.path[-1]: spec for spec in form.walk()}
    assert fields["arterial_temperature"].kind is FieldKind.QUANTITY
    assert fields["arterial_temperature"].unit == "K"
    assert "time" in fields["arterial_temperature"].varies_in
    assert fields["blood_density"].required
    assert fields["thermal_damage"].choices == ("none", "arrhenius")
    assert fields["perfusion_damage"].default == "none"
    assert fields["degree"].choices == (1, 2, 3)
    assert {"boundary_conditions", "sources"}.isdisjoint(fields)
    material = form_at(index, data, ("materials", "muscle"))
    properties = {s.path[-1] for s in material.walk() if len(s.path) == 4 and not s.unread}
    assert {"blood_perfusion_rate", "metabolic_heat", "thermal_conductivity"} <= properties
    assert "youngs_modulus" not in properties  # read by no physics of this model


def test_flow_form_shows_its_flag_once_and_its_default_degree(index: SchemaIndex) -> None:
    form = form_at(index, model_with("laminar_flow"), ("physics", "p"))
    fields = {spec.path[-1]: spec for spec in form.walk()}
    assert fields["inertia"].kind is FieldKind.CHOICE
    assert fields["inertia"].choices == (True, False)
    assert fields["inertia"].default == "true"
    assert (fields["degree"].choices, fields["degree"].default) == ((2, 3), 2)


def test_a_form_folds_what_most_models_leave_alone(index: SchemaIndex) -> None:
    """Measured in the 73 physics of the examples and benchmarks: 4 have options, and 18 of the
    24 in time give an initial value, 6 of the 49 steady ones.
    """

    def split(kind: str, step: str) -> tuple[list[str], set[str]]:
        data = {**model_with(kind), "studies": {"s": {"steps": [{"type": step}]}}}
        fields = form_at(index, data, ("physics", "p")).fields
        return [s.key for s in fields if not s.advanced], {s.key for s in fields if s.advanced}

    rare = {"field", "discretization", "dynamics", "damping", "material_temperature"}
    assert split("heat_transfer", "transient") == (["type", "regions", "initial"], rare)
    assert split("heat_transfer", "stationary") == (["type", "regions"], {*rare, "initial"})
    assert "options" in split("electric_currents", "transient")[1]
    assert "equation" in {
        s.key for s in form_at(index, model_with("pde"), ("physics", "p")).fields
    }


def test_a_material_has_the_properties_that_are_read_and_those_it_has(index: SchemaIndex) -> None:
    data = model_with("heat_transfer")
    data["materials"] = {"m": {"regions": "a", "properties": {"youngs_modulus": "1 GPa"}}}
    path = ("materials", "m", "properties")

    def shown() -> set[str]:
        fields = [s for s in form_at(index, data, path[:2]).walk() if s.path[:-1] == path]
        assert len(fields) >= 14  # the others are there, folded
        return {s.key for s in fields if not s.unread}

    heat = {"density", "heat_capacity", "thermal_conductivity"}
    assert shown() == heat | {"youngs_modulus"}
    data["physics"] = {}
    assert shown() == {"youngs_modulus"}


def test_bodies_are_a_block_of_the_physics_that_reports_them(index: SchemaIndex) -> None:
    """Named groups of regions, not one list of names (ADR 0049)."""
    fields = {
        kind: {s.key: s for s in form_at(index, model_with(kind), ("physics", "p")).fields}
        for kind in ("electrostatics", "heat_transfer")
    }
    assert fields["electrostatics"]["bodies"].kind is FieldKind.YAML
    assert "bodies" not in fields["heat_transfer"]


def test_pde_example_equation_is_a_yaml_block(index: SchemaIndex, examples: Path) -> None:
    """Acceptance: the equation written in the model is edited as YAML (ADR 0036 §3)."""
    data = ModelDocument.open(examples / "pde" / "manufactured" / "model.yaml").data
    physics_name = next(iter(data["physics"]))
    form = form_at(index, data, ("physics", physics_name))
    equation = next(spec for spec in form.fields if spec.key == "equation")
    assert equation.kind is FieldKind.YAML


def test_model_geometry_mesh_and_study_forms(index: SchemaIndex, examples: Path) -> None:
    data = ModelDocument.open(examples / "bio" / "muscle_slab" / "model.yaml").data
    root = {spec.key for spec in form_at(index, data, ()).fields}
    assert root == {"name", "description"}
    geometry = {spec.path[1:]: spec for spec in form_at(index, data, ("geometry",)).walk()}
    assert geometry[("space",)].choices[:2] == ("1d", "2d")
    assert geometry[("regions",)].kind is FieldKind.NAMES
    assert geometry[("source", "primitive")].choices == (
        "interval",
        "rectangle",
        "box",
        "disk",
        "annulus",
        "cylinder",
        "sphere",
    )
    data["geometry"]["source"] = {"mesh": "part.vtk", "unit": "mm"}
    geometry = {spec.path[1:]: spec for spec in form_at(index, data, ("geometry",)).walk()}
    assert geometry[("source", "unit")].kind is FieldKind.TEXT
    assert geometry[("source", "cell_data")].kind is FieldKind.TEXT
    mesh = {spec.key: spec for spec in form_at(index, data, ("mesh",)).fields}
    assert mesh["max_size"].kind is FieldKind.TEXT and mesh["max_size"].allows_number
    step = {
        spec.key: spec for spec in form_at(index, data, ("studies", "steady", "steps", 0)).fields
    }
    assert step["type"].choices == (
        "stationary",
        "transient",
        "eigenfrequency",
        "eigenvalue",
        "buckling",
    )
    assert step["physics"].picks == "physics"


CO_SIMULATION = """\
co_simulation:
  type: precice                 # the coupling library
  study: steady
  participant: Solid            # a key of the type
  configuration: precice-config.xml
  interfaces:
    skin:
      mesh: Solid-Mesh
      physics: tissue
      read: {Heat-Flux: {name: q_in, unit: W/m^2}}
"""


def test_the_co_simulation_block_has_a_node_and_survives_an_edit(
    index: SchemaIndex, examples: Path, tmp_path: Path
) -> None:
    text = (examples / "bio" / "muscle_slab" / "model.yaml").read_text(encoding="utf-8")
    path = tmp_path / "model.yaml"
    path.write_text(text + CO_SIMULATION, encoding="utf-8")
    document = ModelDocument.open(path)
    fields = {spec.key for spec in form_at(index, document.data, ("co_simulation",)).fields}
    assert {"type", "study", "step"} <= fields
    before = document.data["co_simulation"]
    apply_edit(document, index, ("name",), "renamed")
    apply_edit(document, index, ("co_simulation", "step"), 2)
    document.save()
    saved = ModelDocument.open(path)
    assert saved.data["name"] == "renamed"
    assert dict(saved.data["co_simulation"]) == {**before, "step": 2}
    assert "# the coupling library" in saved.text
    assert "# a key of the type" in saved.text


def test_every_example_node_has_a_form(index: SchemaIndex, examples: Path) -> None:
    from omphys_gui.model.outline import outline

    for file in sorted(examples.rglob("*.yaml")):
        data = ModelDocument.open(file).data
        for root in outline(data):
            for node in root.walk():
                form = form_at(index, data, node.path)
                if isinstance(form, object) and node.kind.value in ("entry", "item"):
                    assert form.fields, (file, node.path)


def test_apply_edit_switches_a_condition_type(index: SchemaIndex, examples: Path) -> None:
    document = ModelDocument.open(examples / "bio" / "muscle_slab" / "model.yaml")
    path = ("physics", "tissue", "boundary_conditions", 0)
    assert (
        apply_edit(document, index, (*path, "heat_transfer_coefficient"), "12 W/(m^2*K)") is False
    )
    assert "heat_transfer_coefficient: 12 W/(m^2*K)" in document.text
    assert apply_edit(document, index, (*path, "type"), "temperature") is True
    item = document.value(path)
    assert dict(item) == {"type": "temperature", "boundaries": "surface"}
    assert "# the deep face is insulated" in document.text
    apply_edit(document, index, (*path, "value"), {"expression": "37[degC]"})
    assert "value: {expression: '37[degC]'}" in document.text
    assert "25 degC\n\nstudies" not in document.text
    apply_edit(document, index, (*path, "value"), REMOVE)
    assert "value" not in document.value(path)


def test_names_helpers() -> None:
    assert names_value(["a"]) == "a"
    assert names_value(["a", "b", "a", " "]) == ["a", "b"]
    assert names_of("a, b") == ("a", "b")
    assert names_of(["x", "y"]) == ("x", "y")
    data = {
        "geometry": {"regions": "slab", "boundaries": ["l", "r"], "interfaces": {"i": {}}},
        "physics": {"heat": {}},
    }
    assert known_names(data, "regions") == ("slab",)
    assert known_names(data, "boundaries") == ("l", "r")
    assert known_names(data, "interfaces") == ("i",)
    assert known_names(data, "physics") == ("heat",)
    assert known_names(None, "regions") == ()


def test_yaml_value_writes_flow_lists_and_short_maps() -> None:
    document = ModelDocument("a: 1\n")
    document.set_value(("names",), yaml_value(["x", "y"]))
    document.set_value(("value",), yaml_value({"expression": "2*x"}))
    assert document.text == "a: 1\nnames: [x, y]\nvalue: {expression: 2*x}\n"


def test_the_keys_of_a_co_simulation_are_fields_of_its_form(
    index: SchemaIndex, examples: Path
) -> None:
    pytest.importorskip("omphys_battery")
    pytest.importorskip("omphys_cosim")
    document = ModelDocument.open(examples / "multiphysics/battery_discharge/model.yaml")
    block = ("co_simulation",)
    cell = (*block, "interfaces", "lg_m50")

    def fields(path: KeyPath) -> dict[str, FieldSpec]:
        return {spec.key: spec for spec in form_at(index, document.data, path).fields}

    of_block, of_cell = fields(block), fields(cell)
    assert of_block["type"].choices == ("battery_cell", "precice")
    assert of_block["at_limit"].kind is FieldKind.CHOICE
    [scheme] = of_block["exchange"].fields  # the default has no details
    assert scheme.choices == ("explicit", "implicit") and scheme.default == "explicit"
    assert of_cell["model"].choices == ("SPM", "SPMe", "DFN") and of_cell["model"].required
    current = of_cell["current"]
    assert (current.kind, current.unit, current.tables_only) == (FieldKind.QUANTITY, "A", True)
    assert of_cell["initial_soc"].allows_number and of_cell["initial_soc"].default == 1.0
    assert not {"boundaries", "write"} & set(of_cell)  # a cell has no use for them
    document.set_value((*block, "exchange"), {"scheme": "implicit"})
    exchange = fields(block)["exchange"]
    assert exchange.kind is FieldKind.GROUP
    assert [spec.key for spec in exchange.fields] == ["scheme", "tolerance", "max_iterations"]
    assert apply_edit(document, index, (*block, "type"), "precice")
    assert set(document.value(block)) == {"type", "study", "interfaces"}
    assert set(document.value(cell)) == {"physics", "read"}
    assert {"participant", "configuration"} <= set(fields(block))
    assert "mesh" in fields(cell) and "regions" not in fields(cell)


def test_a_primitive_shows_only_the_fields_it_takes(index: SchemaIndex) -> None:
    def shown(primitive: str, **more: str) -> dict[str, bool]:
        source = {"primitive": primitive, **more}
        form = form_at(index, {"geometry": {"space": "3d", "source": source}}, ("geometry",))
        source_field = next(f for f in form.fields if f.key == "source")
        return {f.key: f.required for f in source_field.fields}

    assert shown("box") == {"primitive": True, "size": True, "origin": False, "sides": False}
    assert set(shown("cylinder")) == {
        "primitive", "radius", "height", "origin", "axis", "inner_radius", "sides"
    }  # fmt: skip
    assert shown("sphere")["layers"] is False
    assert "radius" in shown("box", radius="1 cm")  # written, though it does not serve


@pytest.mark.parametrize(
    ("space", "axes"),
    [("2d", "xy"), ("2d_axisymmetric", "rz"), ("3d", "xyz")],
)
def test_a_vector_has_the_components_of_the_space(
    index: SchemaIndex, space: str, axes: str
) -> None:
    data = model_with("solid_mechanics", {"boundary_conditions": [{"type": "traction"}]})
    data["geometry"] = {"space": space}
    path = ("physics", "p", "boundary_conditions", 0)

    def shown() -> list[str]:
        keys = [spec.key for spec in form_at(index, data, path).fields]
        return [key for key in keys if key.startswith("traction_")]

    assert sorted(shown()) == sorted(f"traction_{axis}" for axis in axes)
    data["physics"]["p"]["boundary_conditions"][0]["traction_z"] = "1 MPa"  # left from before
    assert "traction_z" in shown()
