"""The Gmsh script with named groups, from the translation and the mesh object."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from omphys_freecad.meshing import (
    MeshSettings,
    export_brep,
    geo_script,
    mesh_settings,
    solid_count,
)
from omphys_freecad.translator import PhysicalGroup, translate


def test_groups_from_a_translation(fc: Any) -> None:
    box = fc.Part(count=3)
    members = [
        fc.mesh(box),
        fc.material("Copper", refs=[(box, ("Solid2",))]),
        fc.material("Steel"),  # the remaining solids, 1 and 3
        fc.temperature("ConstraintTemperature", [(box, ("Face7", "Face1"))]),
        fc.heat_flux(
            "ConstraintHeatflux",
            [(box, ("Face12",))],
            "Flux",
            DistributedHeatFlux=fc.Quantity(1.0, "W/m^2"),
        ),
    ]
    translation = translate(members, fc.solver())
    assert translation.ok, translation.errors
    script = geo_script(translation.groups, solid_count(box))
    assert 'Merge "shape.brep";' in script
    assert 'Physical Volume("Copper") = {2};' in script
    assert 'Physical Volume("Steel") = {1, 3};' in script
    assert 'Physical Surface("ConstraintTemperature") = {1, 7};' in script
    assert 'Physical Surface("ConstraintHeatflux") = {12};' in script
    assert "Mesh.CharacteristicLengthMax = 1e+22;" in script  # Gmsh chooses
    assert "Mesh.ElementOrder = 1;" in script
    assert "Mesh.SaveAll = 0;" in script
    assert script.rstrip().endswith('Save "mesh.msh";')


def test_settings_are_written() -> None:
    settings = MeshSettings(max_size=2.5, min_size=0.1, algorithm_2d=6, algorithm_3d=10)
    groups = [PhysicalGroup("Body", 3, (("Box", "Solid1"),))]
    script = geo_script(groups, 1, settings, brep_file="a.brep", mesh_file="b.msh")
    for line in (
        'Merge "a.brep";',
        "Mesh.CharacteristicLengthMax = 2.5;",
        "Mesh.CharacteristicLengthMin = 0.1;",
        "Mesh.Algorithm = 6;",
        "Mesh.Algorithm3D = 10;",
        'Save "b.msh";',
    ):
        assert line in script


def test_a_solid_without_a_region_is_refused() -> None:
    groups = [PhysicalGroup("Body", 3, (("Box", "Solid1"),))]
    with pytest.raises(ValueError, match=r"solids \[2\] of the shape are in no region"):
        geo_script(groups, 2)


def test_a_solid_beyond_the_shape_is_refused() -> None:
    groups = [PhysicalGroup("Body", 3, (("Box", "Solid4"),))]
    with pytest.raises(ValueError, match="beyond the shape's 1"):
        geo_script(groups, 1)


def test_a_face_where_a_solid_is_expected_is_refused() -> None:
    groups = [PhysicalGroup("Body", 3, (("Box", "Face1"),))]
    with pytest.raises(ValueError, match="'Face1' is not a solid"):
        geo_script(groups, 1)


def test_references_on_another_shape_are_refused() -> None:
    groups = [
        PhysicalGroup("Body", 3, (("Box", "Solid1"),)),
        PhysicalGroup("Hot", 2, (("Cylinder", "Face1"),)),
    ]
    assert "Physical Surface" in geo_script(groups, 1)  # no shape name: not checked
    with pytest.raises(ValueError, match=r"Cylinder.Face1 is not on the meshed shape Box"):
        geo_script(groups, 1, shape_name="Box")


def test_settings_from_a_gmsh_mesh_object(fc: Any) -> None:
    mesh = fc.mesh(
        fc.Part(),
        CharacteristicLengthMax=fc.Quantity(4.0, "mm"),
        CharacteristicLengthMin=fc.Quantity(0.5, "mm"),
        Algorithm2D="Frontal",
        Algorithm3D="HXT",
        OptimizeStd=False,
        OptimizeNetgen=True,
        MeshSizeFromCurvature=12,
        RecombineAll=True,
        MeshRegionList=["MeshRegion"],
    )
    settings, warnings = mesh_settings(mesh)
    assert settings == MeshSettings(
        max_size=4.0,
        min_size=0.5,
        algorithm_2d=6,
        algorithm_3d=10,
        optimize=False,
        optimize_netgen=True,
        size_from_curvature=12,
    )
    assert any("RecombineAll" in warning for warning in warnings)
    assert any("mesh regions" in warning for warning in warnings)


def test_a_netgen_mesh_object_keeps_the_defaults(fc: Any) -> None:
    mesh = fc.fem("Fem::FemMeshNetgen", "FEMMeshNetgen", python=True, Algorithm2D="Odd")
    settings, warnings = mesh_settings(mesh)
    assert settings == MeshSettings()
    assert "Fem::FemMeshNetgen" in warnings[0]
    assert "unknown" in warnings[1]


def test_a_bad_length_falls_back_to_gmsh(fc: Any) -> None:
    mesh = fc.mesh(fc.Part(), CharacteristicLengthMax="3 inch")
    settings, warnings = mesh_settings(mesh)
    assert settings.max_size == 0.0
    assert "CharacteristicLengthMax" in warnings[0]


def test_brep_export_uses_the_global_placement(fc: Any, tmp_path: Path) -> None:
    box = fc.Part()
    export_brep(box, tmp_path / "plain.brep")
    assert (tmp_path / "plain.brep").read_text(encoding="utf-8") == "fake BREP\n"

    placed = SimpleNamespace(Shape=box.Shape, getGlobalPlacement=lambda: "global placement")
    seen: list[Any] = []
    original_copy = box.Shape.copy

    def copy() -> Any:
        twin = original_copy()
        seen.append(twin)
        return twin

    box.Shape.copy = copy  # type: ignore[method-assign]
    export_brep(placed, tmp_path / "placed.brep")
    assert seen[0].Placement == "global placement"
    assert box.Shape.Placement is None  # the document's shape is not moved
