"""The results index: a run's manifest and VTK collections, without VTK or Qt."""

from __future__ import annotations

import json
import shutil
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from omphys_gui.model.document import KeyPath, ModelDocument
from omphys_gui.model.results import ResultsError, open_results, request_vtk

DATA = Path(__file__).parent / "data"


def test_a_steady_heat_run() -> None:
    results = open_results(DATA / "heated_plate" / "manifest.json")
    assert results.model == "heated_plate"
    assert results.notes == ()
    (field,) = results.fields
    assert (field.study, field.step, field.physics, field.name) == (
        "steady",
        1,
        "heat",
        "temperature",
    )
    assert (field.unit, field.components, field.vector) == ("K", 1, False)
    (entry,) = results.manifest["fields"]
    assert (field.minimum, field.maximum) == (entry["min"], entry["max"])
    assert [f.label for f in field.frames] == ["steady"]
    assert field.title() == "temperature (K)"
    assert results.label(field) == "heat: Temperature"
    assert results.label(field, lambda _data, _path: "Heat") == "heat: Temperature"
    assert results.displacement_for(field) is None


def test_a_physics_without_a_name_of_its_own_is_called_by_its_title() -> None:
    results = open_results(DATA / "heated_plate" / "manifest.json")
    kind = results.manifest["physics"]["heat"]["type"]
    results.manifest["physics"] = {kind: results.manifest["physics"]["heat"]}
    field = replace(results.fields[0], physics=kind)
    assert kind == "heat_transfer"
    assert results.label(field) == "Heat transfer: Temperature"
    asked = []

    def title(data: Any, path: KeyPath) -> str:
        asked.append(data["physics"][path[1]]["type"])
        return "Heat, in solids"

    assert results.label(field, title) == "Heat, in solids: Temperature"
    assert asked == [kind]
    results.manifest.pop("physics")  # an old manifest does not say the type
    assert results.label(field, title) == "heat_transfer: Temperature"


def test_a_transient_run_has_its_instants() -> None:
    (field,) = open_results(DATA / "ramped_wall").fields  # the folder works too
    assert [f.value for f in field.frames] == pytest.approx([60.0 * k for k in range(11)])
    assert field.frames[-1].label == "t = 600 s"
    assert all(f.file.is_file() for f in field.frames)


def test_a_stress_is_deformed_by_the_displacement_of_its_step() -> None:
    results = open_results(DATA / "cantilever")
    displacement, stress = results.fields
    assert (displacement.name, displacement.unit, displacement.components) == (
        "displacement",
        "m",
        3,
    )
    assert (stress.name, stress.unit, stress.physics) == ("von_mises_stress", "Pa", "solid")
    assert displacement.warps and not stress.warps
    assert results.displacement_for(displacement) is displacement
    assert results.displacement_for(stress) is displacement
    assert displacement.title(0).startswith("displacement x")
    assert replace(displacement, name="velocity", unit="m/s").title() == "speed (m/s)"
    assert replace(displacement, name="velocity", unit="m/s").title(1) == "velocity y (m/s)"
    assert displacement.title() == "displacement (m)"
    assert displacement.title(1) == "displacement y (m)"


def test_modes_are_named_by_their_frequency() -> None:
    results = open_results(DATA / "cantilever_modes")
    (field,) = results.fields
    assert field.modes and field.warps
    assert field.minimum is None
    modes = results.manifest["modes"]
    assert [f.label for f in field.frames] == [
        f"mode {m['mode']}: {m['frequency']:.4g} Hz" for m in modes
    ]
    assert "any scale" in field.title()


def _run(folder: Path, stems: dict[str, tuple[str, int]], manifest: dict[str, Any]) -> Path:
    """Write the headers of a run: per stem, the array's name and components."""
    for stem, (name, components) in stems.items():
        (folder / f"{stem}.pvd").write_text(
            '<VTKFile type="Collection"><Collection>'
            f'<DataSet timestep="0" file="{stem}000000.pvtu"/></Collection></VTKFile>'
        )
        (folder / f"{stem}000000.pvtu").write_text(
            '<VTKFile type="PUnstructuredGrid"><PUnstructuredGrid><PPointData>'
            '<PDataArray Name="vtkGhostType"/>'
            f'<PDataArray Name="{name}" NumberOfComponents="{components}"/>'
            "</PPointData></PUnstructuredGrid></VTKFile>"
        )
    # As an engine on another system may write them: only the names count.
    manifest["files"] = [f"/work/results/x/{stem}.pvd" for stem in stems]
    path = folder / "manifest.json"
    path.write_text(json.dumps(manifest))
    return path


def test_steps_physics_and_rates_are_told_apart(tmp_path: Path) -> None:
    """Two steps, a label that ends like another one, and a velocity without an entry."""
    entry = {"physics": "solid", "name": "displacement", "unit": "m"}
    path = _run(
        tmp_path,
        {
            "load_step1_solid": ("displacement", 3),
            "load_step2_solid": ("displacement", 3),
            "load_step2_solid_velocity": ("velocity", 3),
            "load_step2_outer_solid": ("temperature", 1),
        },
        {
            "physics": {"solid": {}, "outer_solid": {}},
            "fields": [
                {**entry, "min": 0, "max": 1},
                {**entry, "min": 0, "max": 2},
                {"physics": "outer_solid", "name": "temperature", "unit": "K", "min": 3, "max": 4},
            ],
        },
    )
    results = open_results(path)
    first, second, velocity, other = results.fields
    assert [(f.study, f.step, f.physics) for f in results.fields] == [
        ("load", 1, "solid"),
        ("load", 2, "solid"),
        ("load", 2, "solid"),
        ("load", 2, "outer_solid"),
    ]
    assert (first.maximum, second.maximum, other.maximum) == (1, 2, 4)
    assert velocity.unit == "m/s"
    assert not velocity.warps
    assert results.label(second) == "solid: Displacement (step 2)"
    assert results.displacement_for(velocity) is second


def test_a_range_is_not_guessed_when_files_are_missing(tmp_path: Path) -> None:
    entry = {"physics": "heat", "name": "temperature", "unit": "K", "min": 0, "max": 1}
    path = _run(
        tmp_path,
        {"s_step1_heat": ("temperature", 1), "s_step2_heat": ("temperature", 1)},
        {"physics": {"heat": {}}, "fields": [entry, {**entry, "max": 2}]},
    )
    (tmp_path / "s_step1_heat.pvd").unlink()
    results = open_results(path)
    (field,) = results.fields
    assert (field.step, field.unit, field.maximum) == (2, "K", None)
    assert "s_step1_heat.pvd is missing" in results.notes[0]


def test_fields_that_name_their_files_need_no_order(tmp_path: Path) -> None:
    """Manifests after 1.0.1: study, step and files, whatever the order and the names."""
    entry = {"study": "a_step2", "physics": "heat", "name": "temperature", "unit": "K", "min": 0}
    files = ["C:\\work\\a_step2_heat.xdmf", "C:\\work\\a_step2_heat.pvd"]
    path = _run(
        tmp_path,
        {
            "a_step2_heat": ("temperature", 1),  # a study called a_step2, with one step
            "a_step2_heat_velocity": ("velocity", 3),
            "b_step1_heat": ("temperature", 1),
            "b_step2_heat": ("temperature", 1),
        },
        {
            "physics": {"heat": {}},
            "fields": [
                {**entry, "study": "b", "step": 2, "max": 3, "files": ["/w/b_step2_heat.pvd"]},
                {**entry, "study": "b", "step": 1, "max": 2, "files": ["/w/b_step1_heat.pvd"]},
                {**entry, "step": 1, "max": 1, "files": files},
            ],
        },
    )
    assert [(f.study, f.step, f.unit, f.maximum) for f in open_results(path).fields] == [
        ("a_step2", 1, "K", 1),
        ("a_step2", 1, "K/s", None),
        ("b", 1, "K", 2),
        ("b", 2, "K", 3),
    ]
    (tmp_path / "b_step1_heat.pvd").unlink()  # the other steps keep their ranges
    assert [f.maximum for f in open_results(path).fields] == [1, None, 3]


def test_what_cannot_be_shown_says_why(tmp_path: Path) -> None:
    with pytest.raises(ResultsError, match="no run manifest"):
        open_results(tmp_path)
    (tmp_path / "sweep.json").write_text("{}")
    with pytest.raises(ResultsError, match="one of its points"):
        open_results(tmp_path)
    manifest = tmp_path / "manifest.json"
    manifest.write_text("{")
    with pytest.raises(ResultsError, match="not valid JSON"):
        open_results(manifest)
    manifest.write_text("[]")
    with pytest.raises(ResultsError, match="does not hold"):
        open_results(manifest)
    manifest.write_text(json.dumps({"files": ["results/a/s_heat.xdmf"]}))
    assert "XDMF only" in open_results(manifest).notes[0]
    manifest.write_text(json.dumps({"files": []}))
    assert open_results(manifest).notes == ("The run wrote no field files.",)
    shutil.copy(DATA / "heated_plate" / "steady_heat.pvd", tmp_path)
    manifest.write_text(json.dumps({"files": ["steady_heat.pvd"]}))
    results = open_results(manifest)  # the collection is there, its .pvtu is not
    assert results.fields == ()
    assert "steady_heat000000.pvtu is missing" in results.notes[0]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("name: a\n", ["xdmf", "vtk"]),
        ("name: a\noutput:\n", ["xdmf", "vtk"]),
        ("name: a\noutput: {acceleration: true}\n", ["xdmf", "vtk"]),
        ("name: a\noutput: {formats: xdmf}\n", ["xdmf", "vtk"]),
        ("name: a\noutput:\n  formats: [xdmf]  # for ParaView\n", ["xdmf", "vtk"]),
        ("name: a\noutput: {formats: vtk}\n", None),
        ("name: a\noutput: {formats: [vtk]}\n", None),
        ("name: a\noutput: {formats: []}\n", None),  # no field files wanted
    ],
)
def test_a_run_from_the_gui_asks_for_vtk(text: str, expected: list[str] | None) -> None:
    document = ModelDocument(text)
    assert request_vtk(document) is (expected is not None)
    if expected is None:
        assert document.text == text
        return
    again = ModelDocument(document.text)
    assert list(again.value(("output", "formats"))) == expected
    assert again.value(("name",)) == "a"
    assert ("for ParaView" in document.text) == ("for ParaView" in text)
    assert ("acceleration: true" in document.text) == ("acceleration" in text)
    assert not request_vtk(document)
