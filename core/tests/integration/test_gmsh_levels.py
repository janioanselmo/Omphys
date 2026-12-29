"""Automatic mesh levels (``mesh.level``, ADR 0075): the sizes come from the shape of the body.

The cells are measured on the Gmsh mesh that a run hands to dolfinx. The bodies are small, and
the counts are those the level promises: cells across a thin part, around a hole, near a limit.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import pytest
import yaml

from omphys.application.ports.simulation import SimulationError
from omphys.domain.geometry import MeshLevel
from omphys.domain.model import SimulationModel
from omphys.infrastructure.gmsh.common import build_mesh
from omphys.infrastructure.gmsh.mesher import GmshMesher, GmshQualityInspector, builder_for
from omphys.infrastructure.gmsh.preview import GmshPreviewer
from omphys.interfaces.api import preview, validate

pytestmark = pytest.mark.integration

pytest.importorskip("dolfinx")  # first: the unit runners have gmsh without its libraries
pytest.importorskip("gmsh")
np = pytest.importorskip("numpy")

LEVELS = [level.value for level in MeshLevel]


def _rectangle(*size: str) -> dict[str, Any]:
    return {
        "space": "2d",
        "regions": ["body"],
        "boundaries": ["left", "right"],
        "source": {
            "primitive": "rectangle",
            "size": list(size),
            "sides": {"left": "xmin", "right": "xmax"},
        },
    }


def _shapes(space: str, shapes: Mapping[str, Any], **regions: Any) -> dict[str, Any]:
    return {
        "space": space,
        "regions": list(regions),
        "boundaries": [],
        "source": {"shapes": dict(shapes), "regions": regions},
    }


HOLED_PLATE = _shapes(
    "2d",
    {
        "plate": {"primitive": "rectangle", "size": ["100 mm", "60 mm"]},
        "hole": {"primitive": "disk", "radius": "1 mm", "center": ["50 mm", "30 mm"]},
    },
    body={"difference": ["plate", "hole"]},
)
LAYERS = _shapes(
    "3d",
    {
        "thick": {"primitive": "box", "size": ["40 mm", "40 mm", "20 mm"]},
        "sheet": {
            "primitive": "box",
            "size": ["40 mm", "40 mm", "1 mm"],
            "origin": ["0 mm", "0 mm", "20 mm"],
        },
    },
    thick="thick",
    sheet="sheet",
)


@pytest.fixture
def model(tmp_path: Path) -> Callable[..., tuple[SimulationModel, dict[str, Any]]]:
    """Write a heat model with a geometry and a ``mesh`` block, and read it."""

    def make(
        geometry: Mapping[str, Any], mesh: Mapping[str, Any], **extra: Any
    ) -> tuple[SimulationModel, dict[str, Any]]:
        regions = geometry["regions"]
        convection = {
            "type": "convection",
            "boundaries": geometry["boundaries"],
            "heat_transfer_coefficient": "1 W/(m^2*K)",
            "external_temperature": "300 K",
        }
        document = {
            "schema_version": 1,
            "name": "levels",
            "geometry": geometry,
            "mesh": dict(mesh),
            "materials": {
                "m": {
                    "regions": regions,
                    "properties": {"thermal_conductivity": "1 W/(m*K)"},
                }
            },
            "physics": {
                "heat": {
                    "type": "heat_transfer",
                    "boundary_conditions": [convection] if geometry["boundaries"] else [],
                }
            },
            "studies": {"s": {"steps": [{"type": "stationary"}]}},
            **extra,
        }
        path = tmp_path / "model.yaml"
        path.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")
        report = validate(path)
        assert report.ok, report.problems
        assert report.model is not None
        return report.model, dict(geometry["source"])

    return make


def _built(
    model: SimulationModel, source: Mapping[str, Any], look: Callable[[Any], Any]
) -> tuple[dict[str, Any], int, Any]:
    """Mesh as a run does; return the level's report, the cells and what ``look`` sees."""
    import gmsh

    plan = builder_for(source).plan(model, source, Path())
    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        report = build_mesh(gmsh, plan, model)
        cells = sum(len(t) for t in gmsh.model.mesh.getElements(plan.dimension)[1])
        return report.get("level", {}), cells, look(gmsh)
    finally:
        gmsh.finalize()


def _nodes(gmsh: Any) -> Any:
    return np.asarray(gmsh.model.mesh.getNodes()[1]).reshape(-1, 3)


def test_a_level_puts_cells_across_a_thin_part_and_not_more_far_from_it(model: Any) -> None:
    fin = _shapes(
        "2d",
        {
            "base": {"primitive": "rectangle", "size": ["50 mm", "50 mm"]},
            "fin": {
                "primitive": "rectangle",
                "size": ["50 mm", "1 mm"],
                "origin": ["50 mm", "0 mm"],
            },
        },
        body={"union": ["base", "fin"]},
    )
    report, _, nodes = _built(*model(fin, {"level": "normal"}), _nodes)
    tip = nodes[np.abs(nodes[:, 0] - 0.1) < 1e-9]
    assert len(tip) == MeshLevel.NORMAL.rule(2).across + 1
    corner = nodes[(np.abs(nodes[:, 0]) < 1e-9)]  # the far side of the base
    assert 0.05 / (len(corner) - 1) == pytest.approx(report["size_m"], rel=0.35)
    assert report["smallest_size_m"] == pytest.approx(1e-3 / 4, rel=1e-6)


@pytest.mark.parametrize("level", LEVELS)
def test_a_small_hole_gets_the_cells_of_the_level_around_it(model: Any, level: str) -> None:
    def around(gmsh: Any) -> int:
        nodes = _nodes(gmsh)
        away = np.hypot(nodes[:, 0] - 0.05, nodes[:, 1] - 0.03)
        return int(np.count_nonzero(np.abs(away - 1e-3) < 1e-7))

    report, cells, count = _built(*model(HOLED_PLATE, {"level": level}), around)
    assert count == pytest.approx(MeshLevel(level).rule(2).around, rel=0.1)
    assert "limited" not in report
    assert report["estimated_cells"] == pytest.approx(cells, rel=0.3)


def test_every_level_is_finer_than_the_one_before(model: Any) -> None:
    counts = [_built(*model(LAYERS, {"level": x}), _nodes)[1] for x in LEVELS[:3]]
    assert counts[0] < counts[1] < counts[2]


def test_the_thin_layer_of_a_solid_gets_two_cells_across(model: Any) -> None:
    def inside(gmsh: Any) -> Any:
        height = _nodes(gmsh)[:, 2]
        return np.count_nonzero((height > 20.2e-3) & (height < 20.8e-3))

    _, cells, middle = _built(*model(LAYERS, {"level": "normal"}), inside)
    assert middle > 500  # nodes between the two faces of the sheet, 40 x 40 mm
    assert cells < 200_000


def test_the_details_of_a_large_sheet_stop_at_the_limit_of_the_level(model: Any) -> None:
    sheet = _shapes(
        "3d", {"sheet": {"primitive": "box", "size": ["1 m", "1 m", "1 mm"]}}, body="sheet"
    )
    report, cells, _ = _built(*model(sheet, {"level": "coarse"}), _nodes)
    most = MeshLevel.COARSE.rule(3).max_cells
    assert report["limited"]["max_cells"] == most
    assert report["limited"]["wanted_cells"] > 50 * most
    assert report["limited"]["wanted_size_m"] < report["smallest_size_m"]
    assert cells < 1.5 * most


def _cavity(**void: Any) -> dict[str, Any]:
    block = {"primitive": "box", "size": ["40 mm"] * 3, "origin": ["-20 mm"] * 3}
    return _shapes("3d", {"block": block, "void": void}, body={"difference": ["block", "void"]})


@pytest.mark.parametrize("level", LEVELS)
def test_the_poles_of_a_sphere_are_not_details(model: Any, level: str) -> None:
    """They are edges without length: a size of nearly zero there once took 20 GB of memory."""
    ball = {"primitive": "sphere", "radius": "2 cm"}
    hole = {"primitive": "sphere", "radius": "1 cm"}
    shell = _shapes("3d", {"ball": ball, "hole": hole}, body={"difference": ["ball", "hole"]})
    report, cells, _ = _built(*model(shell, {"level": level}), _nodes)
    assert "limited" not in report
    assert report["estimated_cells"] == pytest.approx(cells, rel=0.3)
    assert report["smallest_size_m"] > 1e-4


def test_a_tiny_cavity_costs_few_cells(model: Any) -> None:
    cavity = _cavity(primitive="sphere", radius="1 um")
    report, cells, _ = _built(*model(cavity, {"level": "normal"}), _nodes)
    assert "limited" not in report
    assert cells < MeshLevel.NORMAL.rule(3).max_cells / 5


def test_a_long_thin_wire_is_refused_before_it_is_meshed(model: Any, monkeypatch: Any) -> None:
    import gmsh

    meshed: list[int] = []
    monkeypatch.setattr(gmsh.model.mesh, "generate", meshed.append)
    wire = _cavity(
        primitive="cylinder", radius="5 um", height="60 mm", origin=["0 mm", "0 mm", "-30 mm"]
    )
    with pytest.raises(SimulationError, match="too small and too long") as raised:
        _built(*model(wire, {"level": "coarse"}), _nodes)
    assert raised.value.location == ("mesh", "level")
    assert not meshed


def test_the_layers_of_a_1d_model_get_their_own_cells(model: Any) -> None:
    wall = {
        "space": "1d",
        "regions": ["steel", "paint"],
        "boundaries": ["left"],
        "source": {
            "primitive": "interval",
            "layers": {"steel": "10 cm", "paint": "1 um"},
            "sides": {"left": "xmin"},
        },
    }

    def in_paint(gmsh: Any) -> int:
        return int(np.count_nonzero(_nodes(gmsh)[:, 0] > 0.1 * (1 + 1e-8)))

    report, cells, paint = _built(*model(wall, {"level": "normal"}), in_paint)
    assert paint == MeshLevel.NORMAL.rule(1).across
    assert cells == report["estimated_cells"] == 60


def test_a_refinement_adds_to_the_level(model: Any) -> None:
    zone = {"near": {"boundaries": "left", "size": "0.2 mm"}}

    def left(gmsh: Any) -> int:
        return int(np.count_nonzero(np.abs(_nodes(gmsh)[:, 0]) < 1e-9)) - 1

    plate = _rectangle("50 mm", "50 mm")
    _, alone, before = _built(*model(plate, {"level": "coarse"}), left)
    report, cells, after = _built(*model(plate, {"level": "coarse", "refinements": zone}), left)
    assert after == pytest.approx(250, rel=0.05)
    assert before < 20
    assert cells > alone
    assert report["name"] == "coarse"


def test_a_refinement_coarser_than_the_level_is_refused(model: Any) -> None:
    zone = {"near": {"boundaries": "left", "size": "20 mm"}}
    mesh = {"level": "normal", "refinements": zone}
    with pytest.raises(SimulationError, match=r"largest size of mesh\.level normal") as raised:
        _built(*model(_rectangle("50 mm", "50 mm"), mesh), _nodes)
    assert raised.value.location == ("mesh", "refinements", "near", "size")


def test_the_two_sides_of_a_periodic_cell_ask_for_the_same_sizes(model: Any) -> None:
    cell = _shapes(
        "2d",
        {
            "square": {"primitive": "rectangle", "size": ["10 mm", "10 mm"]},
            "wire": {"primitive": "disk", "radius": "1 mm", "center": ["1.2 mm", "5 mm"]},
        },
        matrix={"difference": ["square", "wire"]},
        wire="wire",
    )
    cell["boundaries"] = ["left", "right", "top"]
    cell["source"]["boundaries"] = {
        "left": "square.xmin",
        "right": "square.xmax",
        "top": "square.ymax",
    }
    hot = {"type": "temperature", "boundaries": "top", "temperature": "300 K"}
    periodic = {
        "type": "periodic",
        "source": ["left"],
        "target": ["right"],
        "translation": ["10 mm", "0 mm"],
    }
    physics = {"heat": {"type": "heat_transfer", "boundary_conditions": [hot]}}
    built = model(cell, {"level": "normal"}, physics=physics, constraints={"across": periodic})
    _, _, nodes = _built(*built, _nodes)
    left, right = (np.sort(nodes[np.abs(nodes[:, 0] - x) < 1e-9][:, 1]) for x in (0.0, 0.01))
    assert left == pytest.approx(right)
    gaps = np.diff(right)  # fine beside the wire of the next cell, which is 0.2 mm away
    assert gaps[len(gaps) // 2] < 0.5 * gaps[0]


def test_an_stl_part_takes_a_level(model: Any, tmp_path: Path) -> None:
    import gmsh

    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.occ.addBox(0, 0, 0, 40, 40, 2)
        gmsh.model.occ.synchronize()
        gmsh.option.setNumber("Mesh.MeshSizeMax", 100)
        gmsh.model.mesh.generate(2)
        gmsh.write(str(tmp_path / "part.stl"))
    finally:
        gmsh.finalize()
    part = {
        "space": "3d",
        "regions": ["body"],
        "boundaries": [],
        "source": {"cad": str(tmp_path / "part.stl"), "unit": "mm"},
    }
    report, _, _ = _built(*model(part, {"level": "normal"}), _nodes)
    assert report["smallest_size_m"] == pytest.approx(1e-3, rel=0.01)  # 2 cells in 2 mm


def test_the_mesh_of_a_run_reports_its_level(model: Any) -> None:
    built, source = model(HOLED_PLATE, {"level": "coarse"})
    meshed = GmshMesher().mesh(built, source, Path())
    level = meshed.report["level"]
    assert level["name"] == "coarse"
    assert level["size_m"] == pytest.approx(math.hypot(0.1, 0.06) / 15, rel=1e-3)
    assert meshed.cells > 0


def test_the_preview_does_not_pay_for_a_fine_level(model: Any) -> None:
    shown = {
        level: len(GmshPreviewer().preview(*model(LAYERS, {"level": level}), Path()).cells)
        for level in ("coarse", "very_fine")
    }
    assert shown["coarse"] == shown["very_fine"]


def test_a_body_that_a_level_refuses_is_still_shown(model: Any) -> None:
    wire = _cavity(
        primitive="cylinder", radius="5 um", height="60 mm", origin=["0 mm", "0 mm", "-30 mm"]
    )
    shown = GmshPreviewer().preview(*model(wire, {"level": "normal"}), Path())
    assert len(set(shown.entity)) == 7  # the six faces of the block and the wire


def test_the_quality_of_a_mesh_comes_with_the_sizes_of_its_level(model: Any) -> None:
    quality = GmshQualityInspector().quality(*model(HOLED_PLATE, {"level": "coarse"}), Path())
    assert quality["sicn"]["min"] > 0.3
    assert quality["level"]["smallest_size_m"] == pytest.approx(2 * math.pi * 1e-3 / 12, rel=0.02)


def test_a_model_being_written_is_shown_with_its_level(tmp_path: Path) -> None:
    path = tmp_path / "model.yaml"
    geometry = _rectangle("50 mm", "50 mm")
    document = {"schema_version": 1, "name": "m", "geometry": geometry, "mesh": {"level": "fine"}}
    path.write_text(yaml.safe_dump(document), encoding="utf-8")
    report = preview(path, geometry_only=True)
    assert report.ok, report.problems
