"""Model files made to do harm: no code runs, and no name leads out of the output folder.

Each one tries something harmless, such as writing a marker file; the marker must not appear.
The other files a model names have their own tests: ``test_xdmf_mesh.py`` (paths outside the
folder, XML entities), ``test_freecad_document.py`` (sizes, entities) and ``test_freecad_cells.py``
(formulas). ``SECURITY.md`` says what is not covered.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from omphys.application.ports.documents import DocumentError
from omphys.domain.materials import MaterialId
from omphys.domain.shared import DomainError, Identifier, Quantity
from omphys.infrastructure.io import YamlDocumentReader
from omphys.infrastructure.io.yaml_rewriter import RuamelRewriter
from omphys.interfaces.api import validate_text

MODEL = """\
schema_version: 2
name: {name}
parameters:
  size: {size}
geometry:
  space: 3d
  regions: [{region}]
  boundaries: [hot]
  source:
    primitive: box
    size: [$size, 1 m, 1 m]
    sides: {{hot: xmin}}
materials:
  steel:
    regions: [{region}]
    properties: {{thermal_conductivity: {conductivity}}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: hot, temperature: {temperature}}}
studies:
  {study}:
    steps: [{{type: stationary}}]
"""
GOOD = {
    "name": "box",
    "size": "1 m",
    "region": "body",
    "conductivity": "16 W/(m*K)",
    "temperature": "300 K",
    "study": "main",
}


@pytest.fixture
def marker(tmp_path: Path) -> Path:
    return tmp_path / "marker.txt"


def _code(marker: Path) -> str:
    return f"__import__('pathlib').Path('{marker.as_posix()}').touch()"


def test_the_model_without_an_attack_is_valid() -> None:
    report = validate_text(MODEL.format(**GOOD))
    assert report.ok, report.problems


@pytest.mark.parametrize("field", ["size", "conductivity", "temperature"])
@pytest.mark.parametrize("form", ["{0}", "$({0})", "=({0})", "1 {0}", "{{expression: {0}}}"])
def test_code_in_a_value_is_refused_and_not_run(marker: Path, field: str, form: str) -> None:
    value = form.format(_code(marker))
    text = MODEL.format(**{**GOOD, field: value if value[0] == "{" else f'"{value}"'})
    assert not validate_text(text).ok
    assert not marker.exists()


@pytest.mark.parametrize(
    "text",
    ["().__class__", "x.__class__", "lambda: 1", "exec(1)", "open(1)", "$(().__class__)", "`id`"],
)
def test_python_is_not_the_language_of_a_value(text: str) -> None:
    assert not validate_text(MODEL.format(**{**GOOD, "temperature": f'"{text}"'})).ok
    with pytest.raises(DomainError):
        Quantity.parse(text)


@pytest.mark.parametrize(
    "tag",
    [
        "!!python/object/apply:pathlib.Path.touch [{0}]",
        "!!python/object/new:pathlib.Path [{0}]",
        "!!python/object/apply:os.system ['echo x > {0}']",
        "!!python/name:os.system",
        "!!python/module:os",
        "!Path {0}",
    ],
)
def test_a_tag_of_yaml_makes_no_object(marker: Path, tag: str) -> None:
    text = f"name: {tag.format(marker.as_posix())}\n"
    with pytest.raises(DocumentError, match="could not determine a constructor"):
        YamlDocumentReader().parse(text, "model.yaml")
    assert not validate_text(text).ok
    RuamelRewriter().rewrite(text, lambda _: None)  # it keeps the tag as text
    assert not marker.exists()


@pytest.mark.parametrize(
    "name", ["../up", "..", "/etc/x", "C:/x", r"..\up", r"\\host\share", "a/b", "a:b", "a\0b", "~"]
)
def test_a_name_that_makes_a_file_is_not_a_path(name: str) -> None:
    """The names of a model, a region and a study go into those of the folders and files."""
    with pytest.raises(DomainError):
        Identifier(name)
    for field in ("name", "region", "study"):
        quoted = "'" + name + "'"
        assert not validate_text(MODEL.format(**{**GOOD, field: quoted})).ok, field


@pytest.mark.parametrize("name", ["../secret", "/etc/x", "C:/x", "metals/../../x", r"..\x"])
def test_a_library_material_is_not_a_path(name: str) -> None:
    with pytest.raises(DomainError):
        MaterialId(name)


def test_a_long_or_deep_expression_is_refused() -> None:
    for text in ("(" * 5_000 + "1" + ")" * 5_000, "-" * 5_000 + "1", "2^" * 5_000 + "1"):
        report = validate_text(MODEL.format(**{**GOOD, "size": f'"$({text})"'}))
        assert any("nested too deeply" in problem.message for problem in report.problems)
