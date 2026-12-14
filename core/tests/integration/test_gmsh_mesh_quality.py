"""Quality of the cells of a Gmsh mesh (RF-04): a flat triangle is found, a good mesh passes.

Needs Gmsh only (no dolfinx): ``omphys mesh --quality`` measures without the
FEM engine.
"""

from __future__ import annotations

import math
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from omphys.application.ports.simulation import MESH_QUALITY_WARNING
from omphys.infrastructure.gmsh.quality import mesh_quality
from omphys.interfaces.api import mesh_quality as api_mesh_quality
from omphys.interfaces.cli.main import app

pytestmark = pytest.mark.integration

try:  # OSError: the gmsh wheel misses a system library (libGLU on bare CI runners)
    import gmsh
except (ImportError, OSError) as error:
    pytest.skip(f"gmsh cannot be imported: {error}", allow_module_level=True)

FLAT_HEIGHT = 1e-3
"""Height of the flat triangle on a unit base: SICN about 2 h / sqrt(3), far below 0.1."""


@pytest.fixture
def session() -> Iterator[Any]:
    gmsh.initialize()
    gmsh.option.setNumber("General.Terminal", 0)
    try:
        yield gmsh
    finally:
        gmsh.finalize()


def _triangles(
    g: Any, points: list[tuple[float, float]], cells: list[tuple[int, int, int]]
) -> int:
    """A discrete surface with the given triangles in physical group 1; returns its tag."""
    surface = g.model.addDiscreteEntity(2)
    nodes = list(range(1, len(points) + 1))
    coords = [c for x, y in points for c in (x, y, 0.0)]
    g.model.mesh.addNodes(2, surface, nodes, coords)
    tags = list(range(1, len(cells) + 1))
    g.model.mesh.addElementsByType(surface, 2, tags, [n for cell in cells for n in cell])
    g.model.addPhysicalGroup(2, [surface], 1)
    return surface


def test_a_flat_triangle_is_reported_as_the_worst_cell(session: Any) -> None:
    h = math.sqrt(3) / 2
    points = [(0.0, 0.0), (1.0, 0.0), (0.5, h), (0.5, -FLAT_HEIGHT)]
    _triangles(session, points, [(1, 2, 3), (1, 4, 2)])  # equilateral, then flat
    report = mesh_quality(session, 2, {"plate": 1}, scale=1e-3)
    assert report["elements"] == 2
    assert report["below_threshold"] == 1
    assert report["inverted"] == 0
    assert report["threshold"] == MESH_QUALITY_WARNING
    worst, best = report["worst"]
    assert worst["element"] == 2 and worst["region"] == "plate"
    assert 0 < worst["sicn"] < 0.01
    assert 0 < worst["gamma"] < 0.01
    assert best["sicn"] == pytest.approx(1.0, abs=1e-9)
    assert best["gamma"] == pytest.approx(1.0, abs=1e-9)
    assert worst["centroid"] == pytest.approx([0.5e-3, -FLAT_HEIGHT / 3 * 1e-3, 0.0])
    assert report["sicn"]["min"] == worst["sicn"]
    assert report["regions"]["plate"]["below_threshold"] == 1


def test_a_1d_mesh_has_no_quality_report(session: Any) -> None:
    assert mesh_quality(session, 1, {"rod": 1}) == {}


GOOD = """\
schema_version: 1
name: plate
geometry:
  space: 2d
  regions: [plate]
  boundaries: [left, right]
  source: {primitive: rectangle, size: [10 cm, 4 cm], sides: {left: xmin, right: xmax}}
mesh: {max_size: 5 mm}
materials:
  steel: {regions: plate, properties: {thermal_conductivity: 16 W/(m*K)}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: left, temperature: 100 degC}
      - {type: temperature, boundaries: right, temperature: 0 degC}
studies:
  main: {steps: [{type: stationary}]}
"""


@pytest.fixture
def good_model(tmp_path: Path) -> Path:
    path = tmp_path / "plate.yaml"
    path.write_text(GOOD, encoding="utf-8")
    return path


def test_a_good_mesh_has_no_poor_cell(good_model: Path) -> None:
    report = api_mesh_quality(good_model)
    assert report.ok, [str(p) for p in report.problems]
    quality = report.quality
    assert quality["elements"] > 100
    assert quality["below_threshold"] == 0
    assert quality["inverted"] == 0
    assert quality["sicn"]["min"] > 0.5
    assert quality["gamma"]["min"] > 0.5
    assert 0.8 < quality["sicn"]["mean"] <= 1.0
    assert quality["sicn"]["min"] <= quality["sicn"]["p1"] <= quality["sicn"]["p50"]
    assert list(quality["regions"]) == ["plate"]
    assert len(quality["worst"]) == 5


def test_omphys_mesh_quality_prints_the_report(good_model: Path) -> None:
    result = CliRunner().invoke(app, ["mesh", str(good_model), "--quality"])
    assert result.exit_code == 0, result.output
    assert "mesh quality: SICN min" in result.output
    assert "region plate:" in result.output
    assert "worst: cell" in result.output
    assert "warning" not in result.output


def test_omphys_mesh_needs_an_output(good_model: Path) -> None:
    result = CliRunner().invoke(app, ["mesh", str(good_model)])
    assert result.exit_code == 1
