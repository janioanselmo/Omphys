"""A place read in the results is kept as a probe of the model; r and z in half a section."""

from __future__ import annotations

import json
import math
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import pyvista as pv
from PySide6.QtCore import Qt
from pytestqt.qtbot import QtBot

from omphys_gui.model.plots import parse_point
from omphys_gui.model.results import open_results
from omphys_gui.model.steps import Step
from omphys_gui.qt.main_window import MainWindow
from omphys_gui.view3d.reading import Spot, probe_place
from omphys_gui.view3d.results_widget import ResultsView

from .test_results_view import wait

DATA = Path(__file__).resolve().parents[1] / "data"
Changed = Callable[[Callable[[dict[str, Any]], None]], Path]


@pytest.fixture
def changed(tmp_path: Path) -> Changed:
    """Give the results of the plate with another manifest."""

    def make(change: Callable[[dict[str, Any]], None]) -> Path:
        folder = tmp_path / "changed"
        shutil.copytree(DATA / "heated_plate", folder)
        file = folder / "manifest.json"
        manifest = json.loads(file.read_text(encoding="utf-8"))
        change(manifest)
        file.write_text(json.dumps(manifest), encoding="utf-8")
        return folder

    return make


@pytest.fixture
def window(
    qtbot: QtBot,
    complete_schema: dict[str, Any],
    examples: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> MainWindow:
    model = tmp_path / "model.yaml"
    shutil.copy(examples / "thermal" / "heated_plate" / "model.yaml", model)
    main = MainWindow(schema=complete_schema, live_validation=False, render_3d=False)
    qtbot.addWidget(main)
    monkeypatch.setattr(main, "confirm_discard", lambda: True)
    main.errors = []  # type: ignore[attr-defined]
    monkeypatch.setattr(main, "report_error", main.errors.append)  # type: ignore[attr-defined]
    assert main.open_file(model)
    return main


def _read(view: ResultsView, qtbot: QtBot, text: str) -> str:
    wait(qtbot, view)
    view.readings.point_edit.setText(text)
    qtbot.keyClick(view.readings.point_edit, Qt.Key.Key_Return)
    return view.readings.text.text()


# ---------------------------------------------------------------------- the kind of geometry
def test_the_manifest_or_the_model_that_it_keeps_says_the_space(changed: Changed) -> None:
    assert open_results(DATA / "heated_plate").axes == ("x", "y", "z")

    def turned(manifest: dict[str, Any]) -> None:
        manifest["model"].pop("content", None)
        manifest["model"]["space"] = "2d_axisymmetric"

    results = open_results(changed(turned))
    assert results.axisymmetric and results.space == "2d_axisymmetric"
    assert {field.axes[:2] for field in results.fields} == {("r", "z")}


def test_an_old_manifest_without_the_space_opens(changed: Changed) -> None:
    def old(manifest: dict[str, Any]) -> None:
        manifest["model"].pop("content", None)
        manifest["model"].pop("space", None)

    results = open_results(changed(old))
    assert results.space == "" and not results.axisymmetric and results.fields


def test_half_a_section_is_read_in_r_and_z(qtbot: QtBot, changed: Changed) -> None:
    view = ResultsView(render=False)
    qtbot.addWidget(view)
    view.open(changed(lambda m: m["model"].update(space="2d_axisymmetric")))
    assert _read(view, qtbot, "10 mm, 20 mm").startswith("r = 10 mm, z = 20 mm: temperature ")
    view.readings.extremes_box.setChecked(True)
    assert "at r = 0 mm, z = 0 mm" in view.readings.text.text()
    assert [view.axis_box.itemText(i) for i in range(view.axis_box.count())] == ["r", "z"]
    view.open(DATA / "heated_plate")
    assert _read(view, qtbot, "10 mm, 20 mm").startswith("x = 10 mm, y = 20 mm: ")
    assert view.axis_box.itemText(0) == "x"


# ---------------------------------------------------------------------- the place
def test_a_place_is_written_short_and_in_the_body() -> None:
    disk = pv.Disc(inner=0.0, outer=0.05, r_res=4, c_res=40).triangulate()
    mesh = disk.cast_to_unstructured_grid()
    rng = np.random.default_rng(1)
    for cell in rng.integers(mesh.n_cells, size=25):
        held = mesh.get_cell(int(cell)).points
        centre = held.mean(axis=0)
        for place in (centre, held[0], 0.37 * held[0] + 0.63 * held[1]):
            spot = Spot(tuple(place.tolist()), tuple(centre.tolist()))
            texts = probe_place(mesh, spot, 2)
            assert len(texts) == 2 and all(text.endswith(" mm") for text in texts)
            there = parse_point(", ".join(texts))
            assert math.dist(there, place) < 0.03 * math.dist(centre, held[0])
            assert mesh.find_containing_cell(there) >= 0


@pytest.mark.parametrize("higher_order", [False, True])
def test_a_place_on_a_curved_face_is_in_the_body_and_short(higher_order: bool) -> None:
    """The engine refuses a probe that is out by a thousandth of an element."""
    body = pv.CylinderStructured(radius=[1e-9, 0.007, 0.0145], height=0.02, theta_resolution=20)
    mesh = body.triangulate().cast_to_unstructured_grid()
    points, cells = np.asarray(mesh.points, dtype=float), mesh.cells_dict[pv.CellType.TETRA]
    corners = points[cells]
    cells = cells[np.abs(np.linalg.det(corners[:, 1:] - corners[:, :1])) > 1e-13]
    kind = pv.CellType.LAGRANGE_TETRAHEDRON if higher_order else pv.CellType.TETRA
    mesh = pv.UnstructuredGrid({kind: cells}, points)
    inverse = np.linalg.inv(np.insert(points[cells], 3, 1.0, axis=2).transpose(0, 2, 1))
    rng, checked = np.random.default_rng(2), 0
    for number, cell in enumerate(cells):
        outer = [n for n in cell if math.hypot(*points[n][[0, 2]]) > 0.0144]
        if len(outer) != 3 or number % 5:
            continue
        place = rng.dirichlet([2, 2, 2]) @ points[outer]
        spot = Spot(tuple(place.tolist()), tuple(points[cell].mean(axis=0).tolist()))
        texts = probe_place(mesh, spot, 3)
        there = np.array([*parse_point(", ".join(texts)), 1.0])
        assert (inverse @ there).min(axis=1).max() >= -1e-9, texts
        assert max(len(text) for text in texts) <= len("-0.12345678 mm"), texts
        checked += 1
    assert checked >= 5


# ---------------------------------------------------------------------- in the window
def test_a_place_becomes_a_probe_that_undo_takes_back(window: MainWindow, qtbot: QtBot) -> None:
    shown = window.results_view
    button = shown.readings.keep_button
    assert window.open_results(DATA / "heated_plate")
    wait(qtbot, shown)
    assert button.isHidden()
    said = _read(shown, qtbot, "12 mm, 20 mm")
    assert not button.isHidden()
    text, probes = window.document.text, dict(window.document.value(("probes",)) or {})
    button.click()
    path = window.selected_path
    assert path is not None and path[0] == "probes" and path[1] not in probes
    assert window.document.value((*path, "point")) == ["12 mm", "20 mm"]
    assert window.document.value(("probes",)).keys() == {*probes, path[1]}
    # The results are still there, and what was read.
    assert window.step is Step.RESULTS and shown.results is not None
    assert shown.readings.text.text() == said and shown.mesh is not None
    assert "Run the model" in window.statusBar().currentMessage()

    after = window.document.text
    button.click()  # again: the probe is there
    assert window.document.text == after and window.selected_path == path
    assert _read(shown, qtbot, "13 mm, 20 mm")
    button.click()
    assert window.selected_path not in (path, None)
    window.undo()
    assert window.document.text == after
    window.undo()
    assert window.document.text == text
    assert window.errors == []  # type: ignore[attr-defined]


def test_the_results_of_another_model_give_it_no_probe(window: MainWindow, qtbot: QtBot) -> None:
    assert window.open_results(DATA / "cantilever")
    text = window.document.text
    assert _read(window.results_view, qtbot, "1 m, 30 mm")
    window.results_view.readings.keep_button.click()
    [said] = window.errors  # type: ignore[attr-defined]
    assert said.startswith("These results are of the model cantilever")
    assert window.document.text == text


def test_a_mode_shape_and_a_place_outside_offer_no_probe(qtbot: QtBot) -> None:
    view = ResultsView(render=False)
    qtbot.addWidget(view)
    view.open(DATA / "cantilever_modes")
    assert "any scale" in _read(view, qtbot, "10 mm, 1 mm, 1 mm")
    assert view.readings.keep_button.isHidden()
    view.open(DATA / "heated_plate")
    assert "no value there" in _read(view, qtbot, "9 m, 9 m")
    assert view.readings.keep_button.isHidden() and view.probe_place() == ()
