"""Local mesh refinement (``mesh.refinements``, RF-05) by region, boundary, distance and box.

The cell sizes are measured on the Gmsh mesh that a run hands to dolfinx (the
builders' plan), for primitives, shapes, a CAD file and an STL file; the
distributed mesh is checked serial and with ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml

from omphys.application.ports.simulation import SimulationError
from omphys.domain.model import SimulationModel
from omphys.infrastructure.gmsh.mesher import GmshMesher, builder_for
from omphys.interfaces.api import validate

pytestmark = pytest.mark.integration

pytest.importorskip("dolfinx")  # first: the unit runners have gmsh without its libraries
pytest.importorskip("gmsh")

Point = tuple[float, float, float]

PLATE = {  # 1 m x 1 m; at 0.1 m about 230 triangles
    "space": "2d",
    "regions": ["body"],
    "boundaries": ["left", "right", "bottom", "top"],
    "source": {
        "primitive": "rectangle",
        "size": ["1 m", "1 m"],
        "sides": {"left": "xmin", "right": "xmax", "bottom": "ymin", "top": "ymax"},
    },
}
TWO_BLOCKS = {
    "space": "2d",
    "regions": ["a", "b"],
    "boundaries": ["left"],
    "interfaces": {"joint": {"between": ["a", "b"]}},
    "source": {
        "shapes": {
            "one": {"primitive": "rectangle", "size": ["0.5 m", "1 m"]},
            "two": {
                "primitive": "rectangle",
                "size": ["0.5 m", "1 m"],
                "origin": ["0.5 m", "0 m"],
            },
        },
        "regions": {"a": "one", "b": "two"},
        "boundaries": {"left": "one.xmin"},
    },
}
BOX = {
    "space": "3d",
    "regions": ["body"],
    "boundaries": ["hot"],
    "source": {"primitive": "box", "size": ["1 m", "1 m", "0.5 m"], "sides": {"hot": "zmin"}},
}


def _model(
    tmp_path: Path,
    geometry: dict[str, Any],
    refinements: dict[str, Any] | None,
    max_size: str | None = "0.1 m",
    constraints: dict[str, Any] | None = None,
) -> SimulationModel:
    document = {
        "schema_version": 1,
        "name": "refined",
        "geometry": geometry,
        "mesh": {
            **({"max_size": max_size} if max_size else {}),
            **({"refinements": refinements} if refinements else {}),
        },
        **({"constraints": constraints} if constraints else {}),
        "materials": {
            "m": {
                "regions": geometry["regions"],
                "properties": {"thermal_conductivity": "1 W/(m*K)"},
            }
        },
        "physics": {
            "heat": {
                "type": "heat_transfer",
                "boundary_conditions": [
                    {
                        "type": "temperature",
                        "boundaries": geometry["boundaries"][-1],
                        "temperature": "300 K",
                    }
                ],
            }
        },
        "studies": {"main": {"steps": [{"type": "stationary"}]}},
    }
    path = tmp_path / "model.yaml"
    path.write_text(yaml.safe_dump(document), encoding="utf-8")
    report = validate(path)
    assert report.model is not None, [str(p) for p in report.problems]
    return report.model


def _cells(
    model: SimulationModel, source: dict[str, Any], folder: Path
) -> tuple[list[tuple[Point, float]], dict[str, Any]]:
    """Centre and mean edge length (m) of every cell, and the source's report."""
    import gmsh

    plan = builder_for(source).plan(model, source, folder)
    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        report = plan.build(gmsh, plan.dimension)
        tags, flat, _ = gmsh.model.mesh.getNodes()
        at = {int(t): tuple(flat[3 * i : 3 * i + 3]) for i, t in enumerate(tags)}
        corners = plan.dimension + 1
        found = []
        _, _, nodes = gmsh.model.mesh.getElements(plan.dimension)
        for i in range(0, len(nodes[0]), corners):
            points = [at[int(n)] for n in nodes[0][i : i + corners]]
            edges = [math.dist(p, q) for k, p in enumerate(points) for q in points[k + 1 :]]
            x, y, z = (float(sum(c)) / corners for c in zip(*points, strict=True))
            found.append(((x, y, z), sum(edges) / len(edges)))
        return found, report
    finally:
        gmsh.finalize()


def _size(cells: list[tuple[Point, float]], where: Callable[[Point], bool]) -> float:
    chosen = [size for centre, size in cells if where(centre)]
    assert chosen
    return sum(chosen) / len(chosen)


def _refined(
    tmp_path: Path, geometry: dict[str, Any], refinement: dict[str, Any], **options: Any
) -> tuple[list[tuple[Point, float]], list[tuple[Point, float]], dict[str, Any]]:
    source = geometry["source"]
    plain, untouched = _cells(_model(tmp_path, geometry, None, **options), source, tmp_path)
    assert "refinements" not in untouched
    model = _model(tmp_path, geometry, {"zone": refinement}, **options)
    refined, report = _cells(model, source, tmp_path)
    return plain, refined, report["refinements"]["zone"]


def test_box(tmp_path: Path) -> None:
    box = [["0.5 m", "0.6 m"], ["0.3 m", "0.4 m"]]  # corners in any order
    refinement = {"box": box, "size": "0.01 m", "transition": "0.2 m"}
    plain, refined, report = _refined(tmp_path, PLATE, refinement)
    print(len(plain), len(refined))
    inside = _size(refined, lambda p: 0.3 < p[0] < 0.5 and 0.4 < p[1] < 0.6)
    assert inside == pytest.approx(0.01, rel=0.15)
    assert _size(refined, lambda p: p[0] > 0.8) == pytest.approx(0.1, rel=0.2)
    count = sum(0.3 < p[0] < 0.5 and 0.4 < p[1] < 0.6 for p, _ in refined)
    assert count == pytest.approx(0.2 * 0.2 / (math.sqrt(3) / 4 * 0.01**2), rel=0.25)
    assert report == {
        "size_m": 0.01,
        "box_m": [[0.3, 0.4], [0.5, 0.6]],
        "transition_m": 0.2,
    }


def test_boundary_and_distance(tmp_path: Path) -> None:
    """Without ``distance`` the size grows from the boundary; with it, after the distance."""
    plain, near, report = _refined(tmp_path, PLATE, {"boundaries": "left", "size": "0.01 m"})
    assert report == {
        "size_m": 0.01,
        "boundaries": ["left"],
        "edges": 1,
        "distance_m": 0.0,
        "transition_m": pytest.approx(0.18),
    }
    _, band, _ = _refined(
        tmp_path, PLATE, {"boundaries": "left", "size": "0.01 m", "distance": "0.2 m"}
    )
    print(len(plain), len(near), len(band))
    assert len(plain) < len(near) < len(band)
    assert _size(near, lambda p: p[0] < 0.01) == pytest.approx(0.01, rel=0.3)
    assert _size(band, lambda p: p[0] < 0.2) == pytest.approx(0.01, rel=0.15)
    assert _size(near, lambda p: 0.1 < p[0] < 0.2) > 0.03
    for cells in (near, band):
        assert _size(cells, lambda p: p[0] > 0.6) == pytest.approx(0.1, rel=0.2)


def test_region_and_interface_of_shapes(tmp_path: Path) -> None:
    plain, refined, report = _refined(tmp_path, TWO_BLOCKS, {"regions": "b", "size": "0.02 m"})
    assert report["faces"] == 1
    print(len(plain), len(refined))
    assert _size(refined, lambda p: p[0] > 0.5) == pytest.approx(0.02, rel=0.15)
    assert _size(refined, lambda p: p[0] < 0.25) == pytest.approx(0.1, rel=0.25)
    plain, refined, report = _refined(
        tmp_path, TWO_BLOCKS, {"boundaries": "joint", "size": "0.01 m"}
    )
    assert report["edges"] == 1
    print(len(plain), len(refined))
    assert _size(refined, lambda p: abs(p[0] - 0.5) < 0.01) == pytest.approx(0.01, rel=0.3)
    assert _size(refined, lambda p: abs(p[0] - 0.5) > 0.35) == pytest.approx(0.1, rel=0.25)


def test_overlapping_refinements_take_the_smallest_size(tmp_path: Path) -> None:
    both = {
        "wide": {"box": [["0 m", "0 m"], ["0.5 m", "1 m"]], "size": "0.05 m"},
        "narrow": {"boundaries": "left", "size": "0.01 m", "distance": "0.05 m"},
    }
    cells, _ = _cells(_model(tmp_path, PLATE, both), PLATE["source"], tmp_path)  # type: ignore[arg-type]
    assert _size(cells, lambda p: p[0] < 0.05) == pytest.approx(0.01, rel=0.2)
    assert _size(cells, lambda p: 0.3 < p[0] < 0.5) == pytest.approx(0.05, rel=0.2)


def test_faces_of_a_box_and_gmsh_default_size(tmp_path: Path) -> None:
    """3D; without ``max_size`` the rest keeps Gmsh's default, a tenth of the diagonal."""
    plain, refined, report = _refined(
        tmp_path,
        BOX,
        {"boundaries": "hot", "size": "0.03 m", "transition": "0.3 m"},
        max_size=None,
    )
    print(len(plain), len(refined))
    assert report["faces"] == 1
    assert len(refined) > 3 * len(plain)
    assert _size(refined, lambda p: p[2] < 0.02) == pytest.approx(0.03, rel=0.35)
    assert _size(refined, lambda p: p[2] > 0.4) == pytest.approx(0.15, rel=0.3)


def test_layers_of_an_interval(tmp_path: Path) -> None:
    geometry = {
        "space": "1d",
        "regions": ["a", "b"],
        "boundaries": ["left"],
        "interfaces": {"joint": {"between": ["a", "b"]}},
        "source": {
            "primitive": "interval",
            "layers": {"a": "0.6 m", "b": "0.4 m"},
            "sides": {"left": "xmin"},
        },
    }
    plain, refined, _ = _refined(tmp_path, geometry, {"boundaries": "joint", "size": "1 mm"})
    print(len(plain), len(refined))
    assert _size(refined, lambda p: abs(p[0] - 0.6) < 0.001) == pytest.approx(0.001, rel=0.3)
    assert _size(refined, lambda p: p[0] < 0.3) == pytest.approx(0.1, rel=0.2)
    _, refined, _ = _refined(tmp_path, geometry, {"box": [["0.13 m"], ["0.14 m"]], "size": "1 mm"})
    assert _size(refined, lambda p: 0.13 < p[0] < 0.14) == pytest.approx(0.001, rel=0.2)


@pytest.fixture
def cad_files(tmp_path: Path) -> Path:
    """The 1 x 1 x 0.5 m box as STEP and STL files."""
    import gmsh

    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.option.setString("Geometry.OCCTargetUnit", "M")
        gmsh.model.occ.addBox(0, 0, 0, 1, 1, 0.5)
        gmsh.model.occ.synchronize()
        gmsh.write(str(tmp_path / "box.step"))
        gmsh.model.mesh.generate(2)
        gmsh.write(str(tmp_path / "box.stl"))
    finally:
        gmsh.finalize()
    return tmp_path


@pytest.mark.parametrize("name", ["box.step", "box.stl"])
def test_cad_and_stl_files(name: str, cad_files: Path) -> None:
    unit = {"unit": "m"} if name.endswith("stl") else {}
    source = {"cad": name, **unit, "boundaries": {"hot": {"plane": {"z": "0 m"}}}}
    geometry = {**BOX, "source": source}
    for zone in (
        {"boundaries": "hot", "size": "0.04 m"},
        {"box": [["0 m", "0 m", "0 m"], ["1 m", "1 m", "0.05 m"]], "size": "0.04 m"},
    ):
        plain, refined, _ = _refined(cad_files, geometry, zone, max_size="0.15 m")
        print(name, len(plain), len(refined))
        assert _size(refined, lambda p: p[2] < 0.03) == pytest.approx(0.04, rel=0.35)
        assert _size(refined, lambda p: p[2] > 0.4) == pytest.approx(0.15, rel=0.3)
    model = _model(cad_files, geometry, {"all": {"regions": "body", "size": "0.1 m"}}, "0.15 m")
    cells, report = _cells(model, source, cad_files)
    assert report["refinements"]["all"]["solids"] == 1
    assert _size(cells, lambda p: True) == pytest.approx(0.1, rel=0.35)


def _raises(tmp_path: Path, refinements: dict[str, Any], message: str, **options: Any) -> None:
    model = _model(tmp_path, PLATE, refinements, **options)
    with pytest.raises(SimulationError, match=message):
        _cells(model, PLATE["source"], tmp_path)  # type: ignore[arg-type]


def test_a_box_outside_and_a_size_above_the_default_are_refused(tmp_path: Path) -> None:
    outside = {"zone": {"box": [["2 m", "0 m"], ["3 m", "1 m"]], "size": "1 mm"}}
    _raises(tmp_path, outside, "zone: its box lies outside the geometry")
    coarse = {"zone": {"boundaries": "left", "size": "0.3 m"}}
    _raises(tmp_path, coarse, "above the default size", max_size=None)


PERIODIC = {
    "cell": {
        "type": "periodic",
        "source": "left",
        "target": "right",
        "translation": ["1 m", "0 m"],
    }
}


@pytest.mark.parametrize(
    "zone",
    [
        {"boundaries": "right", "size": "0.01 m"},
        {"boundaries": "left", "size": "0.01 m"},
        {"box": [["0.95 m", "0.50 m"], ["1 m", "0.51 m"]], "size": "0.01 m", "transition": "1 cm"},
    ],
)
def test_periodic_sides_refined_differently_are_refused(
    zone: dict[str, Any], tmp_path: Path
) -> None:
    _raises(tmp_path, {"zone": zone}, "two sides of constraint cell.*alike", constraints=PERIODIC)


@pytest.mark.parametrize(
    "zone",
    [
        {"boundaries": ["left", "right"], "size": "0.02 m"},
        {"boundaries": "bottom", "size": "0.01 m"},
        {"box": [["0 m", "0.4 m"], ["1 m", "0.5 m"]], "size": "0.02 m"},
        {"box": [["0.45 m", "0.45 m"], ["0.55 m", "0.55 m"]], "size": "0.02 m"},
    ],
)
def test_periodic_sides_refined_alike_keep_matching(zone: dict[str, Any], tmp_path: Path) -> None:
    import gmsh

    model = _model(tmp_path, PLATE, {"zone": zone}, constraints=PERIODIC)
    source: dict[str, Any] = PLATE["source"]  # type: ignore[assignment]
    plan = builder_for(source).plan(model, source, tmp_path)
    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        plan.build(gmsh, 2)
        assert len(gmsh.model.getEntities(0)) == 4  # no point of the check is left behind
        _, flat, _ = gmsh.model.mesh.getNodes()
        nodes = [tuple(flat[i : i + 2]) for i in range(0, len(flat), 3)]
        sides = [sorted(y for x, y in nodes if abs(x - at) < 1e-12) for at in (0.0, 1.0)]
        assert len(sides[0]) > 10
        assert sides[0] == pytest.approx(sides[1], abs=1e-12)
    finally:
        gmsh.finalize()


def test_the_distributed_mesh_and_the_preview_are_refined(tmp_path: Path) -> None:
    """The same cells reach dolfinx, on any number of processes; the preview is refined too."""
    from mpi4py import MPI

    from omphys.infrastructure.gmsh.preview import GmshPreviewer

    folder = tmp_path / str(MPI.COMM_WORLD.rank)
    folder.mkdir()
    source: dict[str, Any] = PLATE["source"]  # type: ignore[assignment]
    zone = {"zone": {"boundaries": "left", "size": "0.01 m", "distance": "0.1 m"}}
    model = _model(folder, PLATE, zone)
    expected, _ = _cells(model, source, folder)
    meshed = GmshMesher().mesh(model, source, folder)
    assert meshed.cells == len(expected)
    assert meshed.report["refinements"]["zone"]["size_m"] == 0.01
    seen = GmshPreviewer().preview(model, source, folder)
    assert sum(d == 2 for d in seen.cell_dimension) == len(expected)
