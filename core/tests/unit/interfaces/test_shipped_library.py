"""The material library that comes with Omphys: found from anywhere, after the user's folders."""

from pathlib import Path

import pytest

from omphys.domain.materials import ConstantModel, MaterialId
from omphys.infrastructure.material_db import YamlMaterialLibrary
from omphys.infrastructure.material_db.folders import material_search_folders, shipped_library
from omphys.interfaces.api import validate_text

COPPER = MaterialId("metals/copper")

OWN = """\
schema_version: 1
id: metals/copper
name: My copper
properties:
  thermal_conductivity:
    value: 1 W/(m*K)
    valid_for: {temperature: [250 K, 400 K]}
    reference: book
references:
  book: {citation: "Handbook, 2020."}
"""

MODEL = """\
schema_version: 1
name: wire
geometry: {space: 1d, regions: [wire], boundaries: [left, right]}
materials:
  wire: {library: metals/copper, regions: wire}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: [left, right], temperature: 300 K}
studies:
  main: {steps: [{type: stationary}]}
"""


@pytest.fixture
def elsewhere(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Work in an empty folder, with no ``data/materials`` near."""
    monkeypatch.chdir(tmp_path)
    return tmp_path


def _own(folder: Path) -> Path:
    file = folder / "metals" / "copper.yaml"
    file.parent.mkdir(parents=True)
    file.write_text(OWN, encoding="utf-8")
    return file


def test_a_model_far_from_the_repository_finds_it(elsewhere: Path) -> None:
    report = validate_text(MODEL, elsewhere)
    assert report.ok, [str(p) for p in report.problems]
    assert report.model is not None
    assert report.model.materials[0].material.name.startswith("Copper")


@pytest.mark.parametrize("place", ["materials", "data/materials"])
def test_the_file_of_the_user_wins(elsewhere: Path, place: str) -> None:
    file = _own(elsewhere / "model" / place)
    library = YamlMaterialLibrary(material_search_folders(elsewhere / "model"))
    model = library.get(COPPER).get_property("thermal_conductivity").model
    assert isinstance(model, ConstantModel)
    assert model.value.si_value == 1
    assert library.origin(COPPER) == str(file)


def test_the_order_of_the_folders(elsewhere: Path) -> None:
    base = elsewhere / "model"
    assert material_search_folders(base, ["given"]) == [
        Path("given"),
        base / "materials",
        base / "data" / "materials",
        elsewhere / "materials",
        elsewhere / "data" / "materials",
        shipped_library(),
    ]


def test_the_origin_of_a_material(elsewhere: Path) -> None:
    library = YamlMaterialLibrary(material_search_folders(elsewhere))
    assert library.origin(COPPER) is None  # not asked for yet
    library.get(COPPER)
    assert library.origin(COPPER) == str(shipped_library() / "metals" / "copper.yaml")


def test_an_installed_package_reads_its_own_copy(tmp_path: Path) -> None:
    package = tmp_path / "core" / "src" / "omphys"
    checkout = tmp_path / "data" / "materials"
    checkout.mkdir(parents=True)
    assert shipped_library(package) == checkout
    inside = package / "data" / "materials"
    inside.mkdir(parents=True)
    assert shipped_library(package) == inside
