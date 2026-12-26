"""``omphys validate`` checks the shapes of ``geometry.source`` without Gmsh (ADR 0066)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from omphys.interfaces.api import validate, validate_text

MODEL = """\
schema_version: 1
name: plate
geometry:
  space: 2d
  regions: [plate]
  boundaries: [hot]
  source:
    shapes:
      sheet:
        primitive: polygon
        points: [[0 cm, 0 cm], [4 cm, 0 cm], [4 cm, 3 cm], [0 cm, 3 cm]]
      hole: {primitive: disk, radius: 5 mm, center: [2 cm, 1 cm]}
    regions: {plate: {difference: [sheet, hole]}}
    boundaries: {hot: hole.outer}
materials:
  steel:
    regions: plate
    properties: {thermal_conductivity: 50 W/(m*K)}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: hot, temperature: 300 K}
studies:
  s: {steps: [{type: stationary}]}
"""


def test_good_shapes_pass_without_gmsh(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "gmsh", None)
    report = validate_text(MODEL)
    assert report.ok, [str(p) for p in report.problems]


@pytest.mark.parametrize(
    ("old", "new", "field", "message"),
    [
        (
            "[[0 cm, 0 cm], [4 cm, 0 cm], [4 cm, 3 cm], [0 cm, 3 cm]]",
            "[[0 cm, 0 cm], [4 cm, 3 cm], [4 cm, 0 cm], [0 cm, 3 cm]]",
            "geometry.source.shapes.sheet",
            "cross",
        ),
        ("radius: 5 mm", "radius: -5 mm", "geometry.source.shapes.hole.radius", "positive"),
        ("radius: 5 mm", "radius: 5 kg", "geometry.source.shapes.hole.radius", "must have"),
        ("[sheet, hole]", "[sheet, hule]", "geometry.source.regions.plate", "unknown shape"),
        ("hot: hole.outer", "hot: hole.left", "geometry.source.boundaries.hot", "left"),
        ("primitive: disk", "primitive: sphere", "geometry.source.shapes.hole", "sphere"),
    ],
)
def test_a_wrong_shape_is_a_problem_at_its_line(
    tmp_path: Path, old: str, new: str, field: str, message: str
) -> None:
    assert MODEL.count(old) == 1
    text = MODEL.replace(old, new)
    path = tmp_path / "model.yaml"
    path.write_text(text, encoding="utf-8")
    for report in (validate_text(text), validate(path)):
        [problem] = report.problems
        assert not report.ok
        assert problem.field.startswith(field), problem
        assert message in problem.message, problem
        line = next(i for i, row in enumerate(text.splitlines(), 1) if new in row)
        assert problem.line == line, problem
