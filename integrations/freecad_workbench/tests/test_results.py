"""Reading Omphys's results without FreeCAD: collections, millimetres, the manifest."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from omphys_freecad.results import (
    CURRENT_SIGN,
    HEAT_FLOW_SIGN,
    REACTION_SIGN,
    Frame,
    ResultsError,
    collections,
    field_name,
    manifest_summary,
    pieces,
    read_collection,
    read_manifest,
    read_point_values,
    scale_collection,
    scale_points,
)

ADDON_TESTS = Path(__file__).resolve().parent


def _vtu(points: str, values: str, fmt: str = "ascii") -> str:
    return f"""<?xml version="1.0"?>
<VTKFile type="UnstructuredGrid" version="2.2">
  <UnstructuredGrid>
    <Piece NumberOfPoints="2" NumberOfCells="0">
      <Points>
        <DataArray type="Float64" NumberOfComponents="3" format="{fmt}">{points}</DataArray>
      </Points>
      <PointData>
        <DataArray type="UInt8" Name="vtkGhostType" format="ascii">0 0 </DataArray>
        <DataArray type="Float64" Name="temperature" format="ascii">{values}</DataArray>
      </PointData>
    </Piece>
  </UnstructuredGrid>
</VTKFile>
"""


def _pvtu(sources: list[str]) -> str:
    listed = "\n".join(f'    <Piece Source="{source}" />' for source in sources)
    return f"""<?xml version="1.0"?>
<VTKFile type="PUnstructuredGrid" version="1.0">
  <PUnstructuredGrid GhostLevel="1">
    <PPointData>
      <PDataArray type="UInt8" Name="vtkGhostType" />
      <PDataArray type="Float64" Name="temperature" NumberOfComponents="1" />
    </PPointData>
{listed}
  </PUnstructuredGrid>
</VTKFile>
"""


def _pvd(frames: list[tuple[float, str]]) -> str:
    listed = "\n".join(f'    <DataSet timestep="{t}" part="0" file="{f}" />' for t, f in frames)
    return f"""<?xml version="1.0"?>
<VTKFile type="Collection" version="1.0">
  <Collection>
{listed}
  </Collection>
</VTKFile>
"""


@pytest.fixture
def transient(tmp_path: Path) -> Path:
    """A two-instant, two-process collection as Omphys writes it."""
    out = tmp_path / "results"
    out.mkdir()
    (out / "main_heat.pvd").write_text(
        _pvd([(30.0, "main_heat000001.pvtu"), (0.0, "main_heat000000.pvtu")]), encoding="utf-8"
    )
    for k, value in ((0, "300 300 "), (1, "350 360 ")):
        sources = [f"main_heat_p{rank}_{k:06d}.vtu" for rank in (0, 1)]
        (out / f"main_heat{k:06d}.pvtu").write_text(_pvtu(sources), encoding="utf-8")
        for source in sources:
            (out / source).write_text(_vtu("0 0 0 0.25 0.5 1e-3 ", value), encoding="utf-8")
    return out / "main_heat.pvd"


def test_frames_are_read_sorted_by_time(transient: Path) -> None:
    assert read_collection(transient) == [
        Frame(0.0, "main_heat000000.pvtu"),
        Frame(30.0, "main_heat000001.pvtu"),
    ]
    assert pieces(transient.parent / "main_heat000001.pvtu") == [
        "main_heat_p0_000001.vtu",
        "main_heat_p1_000001.vtu",
    ]
    assert field_name(transient) == "temperature"


def test_a_collection_is_copied_in_millimetres(transient: Path, tmp_path: Path) -> None:
    copy = scale_collection(transient, tmp_path / "mm")
    assert copy == tmp_path / "mm" / "main_heat.pvd"
    assert copy.read_text(encoding="utf-8") == transient.read_text(encoding="utf-8")
    for k in (0, 1):
        for rank in (0, 1):
            points, values = read_point_values(
                tmp_path / "mm" / f"main_heat_p{rank}_{k:06d}.vtu", "temperature"
            )
            assert points == [(0.0, 0.0, 0.0), (250.0, 500.0, 1.0)]
    assert values == [350.0, 360.0]  # field values are not scaled
    # The originals are left as Omphys wrote them.
    points, _ = read_point_values(transient.parent / "main_heat_p0_000000.vtu", "temperature")
    assert points[1] == (0.25, 0.5, 1e-3)


def test_a_collection_of_vtu_files_is_copied_too(tmp_path: Path) -> None:
    (tmp_path / "a.pvd").write_text(_pvd([(0.0, "a0.vtu")]), encoding="utf-8")
    (tmp_path / "a0.vtu").write_text(_vtu("1 2 3 4 5 6", "1 2"), encoding="utf-8")
    scale_collection(tmp_path / "a.pvd", tmp_path / "mm", factor=10.0)
    points, _ = read_point_values(tmp_path / "mm" / "a0.vtu", "temperature")
    assert points == [(10.0, 20.0, 30.0), (40.0, 50.0, 60.0)]


def test_binary_vtk_files_are_refused() -> None:
    with pytest.raises(ResultsError, match="ASCII"):
        scale_points(_vtu("AAAA", "1 2", fmt="binary"), 1000.0)
    with pytest.raises(ResultsError, match="Points"):
        scale_points("<VTKFile/>", 1000.0)


def test_a_missing_piece_is_reported(transient: Path, tmp_path: Path) -> None:
    (transient.parent / "main_heat_p1_000001.vtu").unlink()
    with pytest.raises(ResultsError, match="missing"):
        scale_collection(transient, tmp_path / "mm")


def test_not_a_collection(tmp_path: Path) -> None:
    (tmp_path / "x.pvd").write_text(_vtu("0 0 0", "1"), encoding="utf-8")
    with pytest.raises(ResultsError, match="not a VTK collection"):
        read_collection(tmp_path / "x.pvd")
    (tmp_path / "y.pvd").write_text("<not xml", encoding="utf-8")
    with pytest.raises(ResultsError, match="cannot read"):
        read_collection(tmp_path / "y.pvd")


def test_point_values_must_match_the_points(tmp_path: Path) -> None:
    (tmp_path / "a.vtu").write_text(_vtu("0 0 0 1 1 1", "5"), encoding="utf-8")
    with pytest.raises(ResultsError, match="2 points but 1 values"):
        read_point_values(tmp_path / "a.vtu", "temperature")
    with pytest.raises(ResultsError, match="no pressure array"):
        read_point_values(tmp_path / "a.vtu", "pressure")


def test_collections_follow_the_manifest_then_the_folder(transient: Path) -> None:
    out = transient.parent
    work = out.parent
    manifest = {"files": ["results/main_heat.pvd", "results/main_heat000000.pvtu"]}
    assert collections(work, out, manifest) == [transient]
    assert collections(work, out, {"files": []}) == [transient]
    assert collections(work, out / "nothing", {}) == []


def test_the_manifest_is_read_and_checked(tmp_path: Path) -> None:
    with pytest.raises(ResultsError, match="no run manifest"):
        read_manifest(tmp_path / "manifest.json")
    (tmp_path / "manifest.json").write_text("[1]", encoding="utf-8")
    with pytest.raises(ResultsError, match="JSON object"):
        read_manifest(tmp_path / "manifest.json")
    (tmp_path / "manifest.json").write_text("{", encoding="utf-8")
    with pytest.raises(ResultsError, match="not valid JSON"):
        read_manifest(tmp_path / "manifest.json")


MANIFEST = {
    "omphys_version": "0.0.1",
    "model": {"name": "wall", "file": "model.yaml"},
    "finished": "2026-12-09T02:55:26+00:00",
    "elapsed_s": 3.478,
    "mesh": {"cells": 2624, "vertices": 705},
    "engine": {"engine": "fenicsx", "dolfinx": "0.11.0", "processes": 1, "unknowns": 705},
    "fields": [
        {"physics": "heat", "name": "temperature", "unit": "K", "min": 427.9, "max": 473.15}
    ],
    "boundary_quantities": [
        {
            "study": "main",
            "step": 1,
            "physics": "heat",
            "name": "heat_flow",
            "boundary": "hot",
            "unit": "W",
            "value": -269.5477,
        },
        {
            "study": "main",
            "step": 1,
            "physics": "heat",
            "name": "heat_flow",
            "boundary": "joint",
            "unit": "W",
            "value": 12.0,
            "time": 60.0,
            "from": "steel",
            "to": "copper",
        },
    ],
    "probes": [
        {
            "study": "main",
            "step": 1,
            "physics": "heat",
            "field": "temperature",
            "probe": "centre",
            "kind": "point",
            "unit": "K",
            "value": 427.92,
        },
        {
            "study": "main",
            "step": 1,
            "physics": "heat",
            "field": "temperature",
            "probe": "across",
            "kind": "line",
            "unit": "K",
            "points": 11,
            "min": 427.92,
            "max": 473.15,
        },
    ],
    "warnings": [
        {
            "study": "main",
            "step": 1,
            "material": "steel",
            "property": "thermal_conductivity",
            "kind": "extrapolated",
            "unit": "K",
            "range_of_field": [250.0, 900.0],
        },
        {  # a table of a coupling
            "study": "main",
            "step": 1,
            "coupling": "kinetics",
            "property": "rate_constants",
            "kind": "extrapolated",
            "unit": "K",
            "range_of_field": [250.0, 900.0],
        },
    ],
}


def test_the_manifest_summary_lists_fields_flows_probes_and_warnings() -> None:
    text = manifest_summary(json.loads(json.dumps(MANIFEST)), ["Results folder: /x"])
    assert "Omphys 0.0.1: model wall (model.yaml)" in text
    assert "Mesh: 2624 cells, 705 vertices" in text
    assert "heat.temperature: 427.9 to 473.15 K" in text
    assert "heat.heat_flow through hot: -269.548 W (main, step 1)" in text
    assert (
        "heat.heat_flow across joint, from steel to copper: 12 W (main, step 1, t = 60 s)" in text
    )
    assert "heat.temperature at centre: 427.92 K" in text
    assert "heat.temperature at across: 427.92 to 473.15 K (11 points)" in text
    assert "steel.thermal_conductivity: extrapolated (field 250 to 900 K)" in text
    assert "kinetics.rate_constants: extrapolated (field 250 to 900 K)" in text
    assert text.endswith("Results folder: /x\n")


def test_vector_probes_are_listed_by_component() -> None:
    # Since PR #97, a vector field's value, min and max are lists, named by components.
    probes = [
        {
            "physics": "solid",
            "field": "displacement",
            "probe": "tip",
            "kind": "point",
            "unit": "m",
            "components": ["x", "y"],
            "value": [1.234567891e-4, -2.5e-5],
        },
        {
            "physics": "solid",
            "field": "displacement",
            "probe": "edge",
            "kind": "line",
            "unit": "m",
            "components": ["x", "y"],
            "points": 5,
            "min": [0.0, -1e-5],
            "max": [1e-4, 0.0],
        },
    ]
    text = manifest_summary({"probes": probes})
    assert "solid.displacement at tip: x 0.000123457, y -2.5e-05 m" in text
    assert "solid.displacement at edge: x 0 to 0.0001, y -1e-05 to 0 m (5 points)" in text
    assert "[" not in text


def test_a_number_the_run_could_not_give_is_said() -> None:
    field = {"physics": "heat", "name": "temperature", "unit": "K", "min": 300.0, "max": None}
    assert "heat.temperature: 300 to n/a K" in manifest_summary({"fields": [field]})


def test_an_empty_manifest_still_gives_a_summary() -> None:
    text = manifest_summary({})
    assert text.startswith("Omphys ?: model ?")
    assert "Fields:" not in text


def test_the_summary_warns_that_heat_flow_is_positive_leaving_the_body() -> None:
    text = manifest_summary(MANIFEST)
    lines = text.splitlines()
    assert HEAT_FLOW_SIGN in lines
    assert "positive when heat LEAVES the body" in HEAT_FLOW_SIGN
    assert "opposite of FreeCAD's heat flux constraint" in HEAT_FLOW_SIGN
    # Right after the quantities it explains, before the probes.
    assert lines.index(HEAT_FLOW_SIGN) == lines.index("Probes:") - 2
    assert HEAT_FLOW_SIGN not in manifest_summary({"fields": MANIFEST["fields"]})


def test_reactions_currents_and_modes_are_explained_in_the_summary() -> None:
    manifest = {
        "boundary_quantities": [
            {
                "physics": "solid",
                "name": "reaction_force_z",
                "boundary": "ConstraintFixed",
                "value": 1000.0,
                "unit": "N",
            },
            {
                "physics": "electric",
                "name": "current",
                "boundary": "ConstraintElectrostaticPotential",
                "value": -17.7,
                "unit": "A",
            },
        ],
        "modes": [
            {"physics": "solid", "mode": 1, "frequency": 0.0, "rigid": True},
            {"physics": "solid", "mode": 2, "frequency": 40.77, "frequency_unit": "Hz"},
            {"physics": "heat", "mode": 1, "decay_rate": 0.5},
            {
                "physics": "heat",
                "mode": 2,
                "decay_rate": 0.7,
                "eigenvalue_imaginary": 3.0,
                "oscillation_frequency": 0.4775,
                "flag": "sensitive",
            },
        ],
    }
    lines = manifest_summary(manifest).splitlines()
    assert "  solid.reaction_force_z through ConstraintFixed: 1000 N" in lines
    assert REACTION_SIGN in lines
    assert CURRENT_SIGN in lines
    assert HEAT_FLOW_SIGN not in lines
    assert "Natural modes:" in lines
    assert "  solid mode 1: 0 Hz (rigid-body motion)" in lines
    assert "  solid mode 2: 40.77 Hz" in lines
    assert "  heat mode 1: decay rate 0.5 1/s" in lines
    assert "  heat mode 2: decay rate 0.7 1/s, oscillation 0.4775 Hz (sensitive)" in lines
