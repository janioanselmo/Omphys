"""Every example model validates and its geometry source is understood by the mesher."""

from __future__ import annotations

from pathlib import Path

import pytest

from omphys.infrastructure.gmsh.cad import parse_cad_source
from omphys.infrastructure.gmsh.csg import parse_csg_source
from omphys.infrastructure.gmsh.primitives import parse_source
from omphys.interfaces.api import validate

EXAMPLES = sorted((Path(__file__).parents[3] / "examples").rglob("model.yaml"))


ROOT = Path(__file__).parents[3]
OTHERS = sorted(
    path
    for folder in ("examples", "benchmarks")
    for path in (ROOT / folder).rglob("*.yaml")
    if path not in EXAMPLES
    and not path.name.endswith((".template.yaml", ".local.yaml"))  # placeholders, private
    and "schema_version:" in path.read_text(encoding="utf-8")
)
"""The other models of the examples and of the benchmarks."""


def test_examples_are_found() -> None:
    assert EXAMPLES
    assert OTHERS


@pytest.mark.parametrize("path", OTHERS, ids=lambda p: f"{p.parent.name}-{p.stem}")
def test_the_other_models_validate(path: Path) -> None:
    """A check that refuses a model which runs is worse than none."""
    report = validate(path)
    assert report.ok, [str(p) for p in report.problems]


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: p.parent.name)
def test_example_validates_and_its_source_parses(path: Path) -> None:
    report = validate(path)
    assert report.ok, [str(p) for p in report.problems]
    assert report.model is not None and report.document is not None
    source = report.document.geometry.source
    if source is not None and "cad" in source:
        cad = parse_cad_source(report.model, source, path.parent)
        assert cad.path.is_file()
    elif source is not None and "shapes" in source:
        parse_csg_source(report.model, source)
    else:
        parse_source(report.model, source)
