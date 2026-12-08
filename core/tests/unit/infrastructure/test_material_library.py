from pathlib import Path

import pytest

from omphys.application.ports import DocumentError
from omphys.domain.materials import MaterialId
from omphys.domain.shared import UnknownEntityError
from omphys.infrastructure.material_db import YamlMaterialLibrary

COPPER = """\
schema_version: 1
id: metals/copper
name: Copper
properties:
  thermal_conductivity:
    value: 401 W/(m*K)
    valid_for: {temperature: [250 K, 400 K]}
    reference: book
references:
  book: {citation: "Handbook, 2020."}
"""


def library(
    tmp_path: Path, text: str = COPPER, rel: str = "metals/copper.yaml"
) -> YamlMaterialLibrary:
    path = tmp_path / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return YamlMaterialLibrary([tmp_path / "empty", tmp_path])


def test_loads_and_caches(tmp_path: Path) -> None:
    lib = library(tmp_path)
    copper = lib.get(MaterialId("metals/copper"))
    assert copper.name == "Copper"
    assert lib.get(MaterialId("metals/copper")) is copper


def test_unknown_material_lists_folders(tmp_path: Path) -> None:
    with pytest.raises(UnknownEntityError, match="unknown material 'metals/iron'; searched:"):
        library(tmp_path).get(MaterialId("metals/iron"))
    with pytest.raises(UnknownEntityError, match=r"\(no folder given\)"):
        YamlMaterialLibrary([]).get(MaterialId("metals/iron"))


def test_id_must_match_path(tmp_path: Path) -> None:
    lib = library(tmp_path, rel="metals/brass.yaml")
    with pytest.raises(DocumentError, match="declares id 'metals/copper'") as info:
        lib.get(MaterialId("metals/brass"))
    assert info.value.line == 2


def test_schema_errors_point_to_the_field(tmp_path: Path) -> None:
    lib = library(tmp_path, COPPER.replace("name: Copper\n", ""))
    with pytest.raises(DocumentError, match="name: Field required"):
        lib.get(MaterialId("metals/copper"))


def test_rnf04_is_enforced(tmp_path: Path) -> None:
    lib = library(tmp_path, COPPER.replace("    reference: book\n", ""))
    with pytest.raises(DocumentError, match="must cite a reference"):
        lib.get(MaterialId("metals/copper"))
