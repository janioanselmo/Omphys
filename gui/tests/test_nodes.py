"""Adding, renaming and removing materials, physics, conditions, sources and studies (no Qt)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

from omphys_gui.model.document import NEW_MODEL, DocumentError, KeyPath, ModelDocument
from omphys_gui.model.library import library_materials
from omphys_gui.model.nodes import (
    CONDITIONS,
    SOURCES,
    Catalog,
    add_item,
    add_material,
    add_physics,
    add_step,
    add_study,
    can_remove,
    can_rename,
    owner,
    remove,
    rename,
)
from omphys_gui.model.schema import SchemaIndex
from omphys_gui.model.validation import validate

COUPLED = """\
# A wire heated by its current.
schema_version: 1
name: wire
geometry: {space: 3d, regions: [wire], boundaries: [left, right]}
materials:
  copper: {library: metals/copper, regions: wire}   # from the library

physics:
  volts:   # the current
    type: electric_currents
    boundary_conditions:
      # the source
      - {type: electric_potential, boundaries: left, electric_potential: 1 V}
      - {type: ground, boundaries: right}   # the return
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: [left, right], temperature: 20 degC}

# How they meet.
couplings:
  joule: {type: joule_heating, physics: {electric: volts, heat: heat}}

studies:
  steady:
    steps:
      - {type: stationary, physics: [volts, heat]}   # together
      - type: stationary
        physics: volts

# The end.
verification: {solution: "1[V]", physics: volts}
"""


@pytest.fixture(scope="module")
def index(complete_schema: dict[str, Any]) -> SchemaIndex:
    return SchemaIndex(complete_schema)


@pytest.fixture(scope="module")
def catalog(index: SchemaIndex) -> Catalog:
    return Catalog(index)


def _spaced(text: str) -> str:
    return re.sub(r" +#", " #", text)


def _model(space: str, kind: str, **geometry: Any) -> dict[str, Any]:
    return {"geometry": {"space": space, **geometry}, "physics": {"p": {"type": kind}}}


def _offered(catalog: Catalog, model: dict[str, Any], block: str) -> list[str]:
    return [offer.name for offer in catalog.items(model, "p", block)]


# ---------------------------------------------------------------------- what is offered
def test_the_physics_offered_fit_the_space(catalog: Catalog) -> None:
    def offered(space: str) -> set[str]:
        return {offer.name for offer in catalog.physics({"geometry": {"space": space}})}

    assert {"heat_transfer", "pde"} <= offered("1d")
    assert not {"laminar_flow", "solid_mechanics"} & offered("1d")
    assert "solid_mechanics_plane_stress" in offered("2d")
    assert offered("2d") - offered("3d") == {"solid_mechanics_plane_stress"}


def test_the_conditions_offered_fit_the_model(catalog: Catalog) -> None:
    plain = _offered(catalog, _model("3d", "heat_transfer"), CONDITIONS)
    assert {"temperature", "convection", "surface_to_surface"} <= set(plain)
    assert "thermal_contact" not in plain  # there is no interface
    layered = _model("3d", "heat_transfer", interfaces={"skin": {"between": ["a", "b"]}})
    assert "thermal_contact" in _offered(catalog, layered, CONDITIONS)
    assert "surface_to_surface" not in _offered(catalog, _model("1d", "heat_transfer"), CONDITIONS)
    assert _offered(catalog, _model("3d", "heat_transfer"), SOURCES) == [
        "heat_source",
        "advection",
    ]
    offers = catalog.items(_model("3d", "heat_transfer"), "p", CONDITIONS)
    assert all(offer.description and "\n" not in offer.description for offer in offers)


def test_a_physics_with_required_parameters_is_checked_with_them(catalog: Catalog) -> None:
    pytest.importorskip("omphys_bio")
    model = _model("1d", "bioheat")
    assert "surface_to_surface" not in _offered(catalog, model, CONDITIONS)
    assert [offer.name for offer in catalog.steps(model)][:3] == [
        "stationary",
        "transient",
        "eigenvalue",
    ]


def test_the_steps_offered_are_those_a_physics_can_be_solved_in(catalog: Catalog) -> None:
    def offered(*kinds: str) -> set[str]:
        physics = {kind: {"type": kind} for kind in kinds}
        return {o.name for o in catalog.steps({"geometry": {"space": "3d"}, "physics": physics})}

    everything = offered()
    assert {"stationary", "transient", "eigenvalue", "eigenfrequency", "buckling"} == everything
    assert everything - offered("heat_transfer") == {"eigenfrequency", "buckling"}
    assert everything - offered("solid_mechanics") == {"eigenvalue"}
    assert offered("laminar_flow") == {"stationary", "transient"}
    assert offered("heat_transfer", "solid_mechanics") == everything


def test_a_pde_offers_what_its_equation_gives(catalog: Catalog, index: SchemaIndex) -> None:
    pytest.importorskip("omphys_pde")
    text = NEW_MODEL.replace("regions: []", "regions: [a]").replace("ies: []", "ies: [c]")
    document = ModelDocument(text)
    assert add_physics(document, "pde") == ("physics", "pde")
    assert catalog.items(document.data, "pde", CONDITIONS) == ()  # no equation yet
    equation = {
        "form": "coefficient",
        "field": "u",
        "unit": "K",
        "source_unit": "W/m^3",
        "coefficients": {"diffusion": "$k"},
    }
    document.set_value(("parameters",), {"k": "1 W/(m*K)"})
    document.set_value(("physics", "pde", "equation"), equation)
    offers = {o.name: o for o in catalog.items(document.data, "pde", CONDITIONS)}
    assert set(offers) == {"dirichlet", "flux"}
    path = add_item(document, catalog, "pde", CONDITIONS, offers["dirichlet"])
    assert document.value(path) == {"type": "dirichlet", "boundaries": [], "u": None}
    document.set_value((*path, "boundaries"), "c")
    add_study(document, catalog, "stationary")
    places = [f.path for f in validate(document.text).errors]
    assert (*path, "u") in places  # empty, and marked at its place


# ---------------------------------------------------------------------- adding
def test_a_whole_model_without_writing_yaml(catalog: Catalog) -> None:
    document = ModelDocument(
        NEW_MODEL.replace("regions: []", "regions: [wall]").replace("ies: []", "ies: [hot, cold]")
    )
    material = add_material(document)
    assert document.value(material) == {"regions": "wall", "properties": {}}
    document.set_value((*material, "properties", "thermal_conductivity"), "15 W/(m*K)")
    physics = str(add_physics(document, "heat_transfer")[-1])
    offers = {o.name: o for o in catalog.items(document.data, physics, CONDITIONS)}
    first = add_item(document, catalog, physics, CONDITIONS, offers["temperature"])
    second = add_item(document, catalog, physics, CONDITIONS, offers["convection"])
    assert (first[-1], second[-1]) == (0, 1)
    step = add_study(document, catalog, "stationary")
    assert step == ("studies", "study", "steps", 0)
    places = {f.path for f in validate(document.text).errors}
    assert (*first, "boundaries") in places and (*second, "boundaries") in places
    document.set_value((*first, "boundaries"), "hot")
    document.set_value((*second, "boundaries"), "cold")
    messages = " ".join(f.message for f in validate(document.text).errors)
    assert "temperature" in messages and "heat_transfer_coefficient" in messages
    document.set_value((*first, "temperature"), "200 degC")
    document.set_value((*second, "heat_transfer_coefficient"), "50 W/(m^2*K)")
    document.set_value((*second, "external_temperature"), "20 degC")
    assert validate(document.text).ok, validate(document.text).errors
    assert document.text.endswith(
        """\
materials:
  material:
    regions: wall
    properties:
      thermal_conductivity: 15 W/(m*K)

physics:
  heat_transfer:
    type: heat_transfer
    boundary_conditions:
      - type: temperature
        boundaries: hot
        temperature: 200 degC
      - type: convection
        boundaries: cold
        heat_transfer_coefficient: 50 W/(m^2*K)
        external_temperature: 20 degC

studies:
  study:
    steps:
      - type: stationary
"""
    )


def test_names_are_free_and_a_material_goes_to_the_region_without_one() -> None:
    document = ModelDocument(COUPLED.replace("[wire]", "[wire, shell]"))
    assert add_material(document, "metals/copper") == ("materials", "copper_2")
    assert document.value(("materials", "copper_2")) == {
        "library": "metals/copper",
        "regions": "shell",
    }
    assert add_material(document) == ("materials", "material")
    assert document.value(("materials", "material", "regions")) == []  # which one is not known
    assert add_physics(document, "heat_transfer") == ("physics", "heat_transfer")
    assert add_physics(document, "heat_transfer") == ("physics", "heat_transfer_2")
    for comment in ("# from the library\n  copper_2:", "# together", "# How they meet.\ncoup"):
        assert comment in document.text


def test_the_defaults_of_the_schema_come_with_their_unit(catalog: Catalog) -> None:
    pytest.importorskip("omphys_electric")
    document = ModelDocument(COUPLED)
    add_physics(document, "electrostatics")
    offers = {o.name: o for o in catalog.items(document.data, "electrostatics", CONDITIONS)}
    path = add_item(document, catalog, "electrostatics", CONDITIONS, offers["floating_potential"])
    assert document.value((*path, "charge")) == "0 C"


def test_a_step_names_its_physics_when_others_cannot_be_solved_in_it(catalog: Catalog) -> None:
    pytest.importorskip("omphys_electric")
    document = ModelDocument(COUPLED)
    path = add_step(document, catalog, "steady", "eigenvalue")
    assert path == ("studies", "steady", "steps", 2)
    assert document.value(path) == {"type": "eigenvalue", "physics": "heat"}
    path = add_step(document, catalog, "steady", "transient")
    assert document.value(path) == {"type": "transient"}
    with pytest.raises(DocumentError, match="no study"):
        add_step(document, catalog, "other", "transient")


def test_an_item_goes_to_the_selected_owner_or_the_only_one() -> None:
    data = yaml.safe_load(COUPLED)
    assert owner(data, ("physics",), ()) == ""
    assert owner(data, ("physics",), ("physics", "heat", "sources", 0)) == "heat"
    assert owner(data, ("studies",), ("physics", "heat")) == "steady"
    assert owner(None, ("studies",), ()) == ""


# ---------------------------------------------------------------------- renaming, removing
def test_renaming_a_physics_changes_what_names_it(index: SchemaIndex) -> None:
    document = ModelDocument(COUPLED)
    assert rename(document, index, ("physics", "volts"), "current") == ("physics", "current")
    # Every comment is in its place; ruamel.yaml aligns one with its line of before.
    assert _spaced(document.text) == _spaced(COUPLED.replace("volts", "current"))


@pytest.mark.parametrize("name", ["", "2nd", "a b", "heat"])
def test_a_name_that_cannot_be_used_is_refused(index: SchemaIndex, name: str) -> None:
    document = ModelDocument(COUPLED)
    with pytest.raises(DocumentError):
        rename(document, index, ("physics", "volts"), name)
    assert document.text == COUPLED


def test_renaming_a_study_reaches_the_cosimulation(index: SchemaIndex) -> None:
    more = COUPLED + "co_simulation: {type: precice, study: steady, interfaces: {}}\n"
    document = ModelDocument(more)
    rename(document, index, ("studies", "steady"), "first")
    assert document.text == more.replace("steady", "first")


def test_removing_leaves_the_rest_as_it_was() -> None:
    document = ModelDocument(COUPLED)
    assert remove(document, ("physics", "volts", CONDITIONS, 1)) == (
        "physics",
        "volts",
        CONDITIONS,
    )
    line = "      - {type: ground, boundaries: right}   # the return\n"
    assert document.text == COUPLED.replace(line, "")
    remove(document, ("physics", "volts", CONDITIONS, 0))
    assert "    boundary_conditions: []\n      # the source\n  heat:" in document.text
    remove(document, ("couplings", "joule"))
    remove(document, ("studies", "steady"))
    assert "\n# How they meet.\ncouplings: {}\n\nstudies: {}\n\n# The end.\nver" in document.text
    remove(document, ("materials", "copper"))
    assert "materials: {}\n\nphysics:\n  volts:   # the current" in document.text


def test_what_names_a_removed_physics_is_a_problem() -> None:
    pytest.importorskip("omphys_multiphysics")
    document = ModelDocument(COUPLED)
    remove(document, ("physics", "volts"))
    places: set[KeyPath] = {f.path[:2] for f in validate(document.text, Path.cwd()).errors}
    assert ("couplings", "joule") in places
    assert ("studies", "steady") in places


def test_what_can_be_renamed_and_removed() -> None:
    assert can_rename(("physics", "heat")) and can_remove(("physics", "heat"))
    assert can_remove(("probes", "centre")) and not can_rename(("probes", "centre"))
    for path in (("physics", "heat", SOURCES, 0), ("studies", "steady", "steps", 0)):
        assert can_remove(path) and not can_rename(path)
    for path in ((), ("physics",), ("mesh", "max_size"), ("physics", "heat", SOURCES)):
        assert not can_remove(path) and not can_rename(path)


# ---------------------------------------------------------------------- the library
def test_the_library_is_read_with_its_references(tmp_path: Path) -> None:
    folder = tmp_path / "materials" / "own"
    folder.mkdir(parents=True)
    (folder / "clay.yaml").write_text(
        "id: own/clay\nname: Clay\ndescription: A clay.\n"
        "properties:\n  density: {value: 2000 kg/m^3, reference: book}\n"
        "references:\n  book: {citation: A book of clays.}\n",
        encoding="utf-8",
    )
    (folder / "broken.yaml").write_text("id: [", encoding="utf-8")
    (folder / "_template.yaml").write_text("id: own/_template", encoding="utf-8")
    found = {material.id: material for material in library_materials(tmp_path)}
    assert [name for name in found if name.startswith("own/")] == ["own/clay"]
    clay = found["own/clay"]
    assert clay.name == "Clay"
    assert "density: 2000 kg/m^3  [book]" in clay.details()
    assert "[book] A book of clays." in clay.details()


def test_a_file_that_cannot_be_read_hides_the_shipped_one(tmp_path: Path) -> None:
    """As in the check, which stops at the first file of a name."""
    metals = tmp_path / "materials" / "metals"
    metals.mkdir(parents=True)
    (metals / "copper.yaml").write_text("id: [", encoding="utf-8")
    found = [material.id for material in library_materials(tmp_path)]
    assert "metals/copper" not in found
    assert "bio/muscle" in found


def test_the_shipped_library_needs_no_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    assert "metals/copper" in [material.id for material in library_materials(tmp_path)]


def test_the_shipped_library_can_be_used(examples: Path) -> None:
    found = library_materials(examples.parent)
    assert "metals/copper" in [material.id for material in found]
    assert all(m.properties and m.references for m in found)
