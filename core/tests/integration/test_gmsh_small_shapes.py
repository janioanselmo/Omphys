"""Shapes of a few micrometres, where the fixed precision of OpenCASCADE (1e-7 m) shows.

Each side must be found alone, what OpenCASCADE loses must be told, and what it does not build
must be refused with the reason. Sizes of about 1e-5 m and above are in the other tests.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import pytest

from omphys.application.ports.simulation import SimulationError
from omphys.infrastructure.gmsh.mesher import GmshMesher
from omphys.interfaces.api import validate

pytestmark = pytest.mark.integration

pytest.importorskip("dolfinx")
pytest.importorskip("gmsh")


def _report(tmp_path: Path, source: dict[str, Any], space: str, size: float) -> dict[str, Any]:
    """Mesh one region and return the report of its geometry."""
    sides = source.get("boundaries") or source["sides"]
    model = {
        "schema_version": 1,
        "name": "small",
        "geometry": {
            "space": space,
            "regions": ["part"],
            "boundaries": list(sides),
            "source": source,
        },
        "mesh": {"max_size": f"{size!r} m"},
        "materials": {
            "m": {"regions": "part", "properties": {"thermal_conductivity": "1 W/(m*K)"}}
        },
        "physics": {
            "heat": {
                "type": "heat_transfer",
                "boundary_conditions": [
                    {
                        "type": "temperature",
                        "boundaries": next(iter(sides)),
                        "temperature": "300 K",
                    }
                ],
            }
        },
        "studies": {"s": {"steps": [{"type": "stationary"}]}},
    }
    path = tmp_path / "model.yaml"
    path.write_text(json.dumps(model), encoding="utf-8")  # JSON is YAML
    checked = validate(path)
    assert checked.model is not None, checked.problems
    return dict(GmshMesher().mesh(checked.model, source, tmp_path).report)


def _cut(kind: str, whole: float, hole: float) -> dict[str, Any]:
    """Return a square or a block with a hole of the same kind in the middle."""
    axes = 2 if kind == "rectangle" else 3
    corner = [f"{(whole - hole) / 2!r} m"] * axes
    return {
        "shapes": {
            "plate": {"primitive": kind, "size": [f"{whole!r} m"] * axes},
            "hole": {"primitive": kind, "size": [f"{hole!r} m"] * axes, "origin": corner},
        },
        "regions": {"part": {"difference": ["plate", "hole"]}},
        "boundaries": {"outside": ["plate.xmin"]},
    }


@pytest.mark.parametrize("whole", [4e-6, 1e-3], ids=["4 um", "1 mm"])
def test_each_side_of_a_hole_of_one_micrometre(tmp_path: Path, whole: float) -> None:
    source = _cut("rectangle", whole, 1e-6)
    source["boundaries"] |= {side: [f"hole.{side}"] for side in ("xmin", "xmax", "ymin", "ymax")}
    found = _report(tmp_path, source, "2d", whole / 4)["boundaries"]
    for side in ("xmin", "xmax", "ymin", "ymax"):
        assert found[side]["edges"] == 1
        assert found[side]["length_m"] == pytest.approx(1e-6)


@pytest.mark.parametrize("radius", [5e-7, 1e-6, 4e-6])
def test_the_bottom_of_a_small_cylinder_is_one_face(tmp_path: Path, radius: float) -> None:
    source = {
        "primitive": "cylinder",
        "radius": f"{radius!r} m",
        "height": f"{radius!r} m",
        "sides": {"bottom": ["bottom"], "outer": ["outer"]},
    }
    found = _report(tmp_path, source, "3d", radius / 2)["boundaries"]
    assert found["bottom"]["faces"] == 1  # the three of them, before
    assert found["bottom"]["area_m2"] == pytest.approx(math.pi * radius**2)


def test_a_cavity_that_opencascade_loses_is_refused(tmp_path: Path) -> None:
    with pytest.raises(SimulationError, match=r"hole is inside .* lost the hole; .* 5e-06 m"):
        _report(tmp_path, _cut("box", 2.5e-5, 5e-6), "3d", 1e-5)
    kept = _report(tmp_path, _cut("box", 1e-4, 2e-5), "3d", 4e-5)
    assert kept["regions"]["part"]["volume_m3"] == pytest.approx(1e-12 - 8e-15)
    assert "cuts_nothing" not in kept  # it said that this hole removed nothing


def test_shapes_of_some_nanometres_are_refused_with_the_reason(tmp_path: Path) -> None:
    source = {"primitive": "rectangle", "size": ["10 nm", "10 nm"], "sides": {"left": ["xmin"]}}
    with pytest.raises(SimulationError, match="smallest length of the shapes is 1e-08 m"):
        _report(tmp_path, source, "2d", 5e-9)


def test_a_geometry_without_cells_is_told(tmp_path: Path) -> None:
    source = {"primitive": "sphere", "radius": "1000 km", "sides": {"outer": ["outer"]}}
    with pytest.raises(SimulationError, match="no cells in 1 of the 1 parts"):
        _report(tmp_path, source, "3d", 4e5)
