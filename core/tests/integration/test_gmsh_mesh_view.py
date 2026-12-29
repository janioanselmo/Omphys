"""The mesh a run would have, for the window, and how many cells sizes by hand ask for."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml

from omphys.application.use_cases.preview_model import PreviewReport
from omphys.interfaces.api import mesh_quality, preview

pytestmark = pytest.mark.integration

pytest.importorskip("dolfinx")  # first: the unit runners have gmsh without its libraries
pytest.importorskip("gmsh")

RECTANGLE = {"primitive": "rectangle", "size": ["10 mm", "10 mm"], "sides": {"left": "xmin"}}
BOX = {"primitive": "box", "size": ["10 mm", "10 mm", "10 mm"], "sides": {"left": "xmin"}}


@pytest.fixture
def shown(tmp_path: Path) -> Callable[..., PreviewReport]:
    def make(source: dict[str, Any], mesh: dict[str, Any], *, full: bool) -> PreviewReport:
        space = "3d" if source["primitive"] == "box" else "2d"
        geometry = {"space": space, "regions": ["a"], "boundaries": ["left"], "source": source}
        document = {"schema_version": 1, "name": "m", "geometry": geometry, "mesh": mesh}
        path = tmp_path / "model.yaml"
        path.write_text(yaml.safe_dump(document), encoding="utf-8")
        report = preview(path, geometry_only=True, full_mesh=full)
        assert report.ok, report.problems
        return report

    return make


@pytest.mark.parametrize("source", [RECTANGLE, BOX], ids=["2d", "3d"])
@pytest.mark.parametrize(
    "mesh",
    [
        {"max_size": "0.7 mm"},
        {"max_size": "2 mm", "refinements": {"r": {"regions": "a", "size": "0.7 mm"}}},
        {
            "max_size": "2 mm",
            "refinements": {"r": {"boundaries": "left", "size": "0.3 mm", "transition": "3 mm"}},
        },
    ],
    ids=["everywhere", "region", "boundary"],
)
def test_the_estimate_is_within_twice_the_cells_made(
    shown: Callable[..., PreviewReport], source: dict[str, Any], mesh: dict[str, Any]
) -> None:
    before = shown(source, mesh, full=False).preview
    after = shown(source, mesh, full=True).preview
    assert before is not None and after is not None
    ratio = before.report["estimated_cells"] / after.report["mesh"]["cells"]
    assert 0.5 < ratio < 2  # enough to stop a size in the wrong unit


@pytest.mark.parametrize("source", [RECTANGLE, BOX], ids=["2d", "3d"])
def test_a_size_in_the_wrong_unit_draws_the_shape_and_tells_the_cells(
    shown: Callable[..., PreviewReport], source: dict[str, Any]
) -> None:
    preview = shown(source, {"max_size": "1 um"}, full=False).preview
    assert preview is not None
    assert preview.report["estimated_cells"] > 1e8
    assert 100 < len(preview.cells) < 10_000


def test_the_view_has_the_cells_and_the_quality_of_the_run() -> None:
    model = Path("examples/thermal/steel_wall/model.yaml")
    shown = preview(model, full_mesh=True).preview
    assert shown is not None
    quality = mesh_quality(model).quality
    assert shown.report["mesh"]["cells"] == quality["elements"]
    assert shown.report["mesh"]["quality"]["sicn"] == quality["sicn"]
    assert set(shown.cell_dimension) == {2}  # the facets on the faces of a solid
