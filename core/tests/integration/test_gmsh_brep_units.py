"""A BREP file is read in its unit with the exact volumes and areas of its solids."""

from __future__ import annotations

import math
from pathlib import Path

import pytest

from omphys.infrastructure.gmsh.cad import inventory

pytestmark = pytest.mark.integration

pytest.importorskip("dolfinx")  # first: the unit runners have gmsh without its libraries
pytest.importorskip("gmsh")

RADIUS, HEIGHT = 5.0, 20.0


@pytest.mark.parametrize(("unit", "scale"), [("mm", 1e-3), ("inch", 0.0254), ("m", 1.0)])
def test_a_cylinder_keeps_its_volume_and_areas(tmp_path: Path, unit: str, scale: float) -> None:
    import gmsh

    path = tmp_path / "cylinder.brep"
    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.occ.addCylinder(0, 0, 0, 0, 0, HEIGHT, RADIUS)
        gmsh.model.occ.synchronize()
        gmsh.write(str(path))
    finally:
        gmsh.finalize()

    solid, *faces = inventory(path, unit)

    r, h = RADIUS * scale, HEIGHT * scale
    cap, side = math.pi * r * r, 2 * math.pi * r * h
    assert solid.size == pytest.approx(cap * h, rel=1e-9)
    assert sorted(f.size for f in faces) == pytest.approx([cap, cap, side], rel=1e-9)
