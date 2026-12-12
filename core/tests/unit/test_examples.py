"""Every example model validates and its geometry source is understood by the mesher."""

from __future__ import annotations

from pathlib import Path

import pytest

from omphys.infrastructure.gmsh.cad import parse_cad_source
from omphys.infrastructure.gmsh.csg import parse_csg_source
from omphys.infrastructure.gmsh.primitives import parse_source
from omphys.interfaces.api import validate

EXAMPLES = sorted((Path(__file__).parents[3] / "examples").rglob("model.yaml"))


def test_examples_are_found() -> None:
    assert EXAMPLES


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
