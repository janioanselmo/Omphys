"""The unit of the results: the same one, and the same numbers, in every place that shows them."""

from __future__ import annotations

import csv
import re
from dataclasses import replace
from pathlib import Path

import pytest
from pytestqt.qtbot import QtBot

from omphys_gui.model.report import ReportJob, write_report
from omphys_gui.model.results import open_results
from omphys_gui.model.shown_units import Measured, ShownUnits, shown_in
from omphys_gui.model.unit_table import System
from omphys_gui.model.units import system
from omphys_gui.model.video import VideoJob
from omphys_gui.qt import unit_settings
from omphys_gui.qt.main_window import MainWindow
from omphys_gui.qt.panels import ShownUnitBox
from omphys_gui.view3d.results import COLOUR, Display, ResultsScene, find_marks, load_frame
from omphys_gui.view3d.results_widget import ResultsView

from .test_video import draws, needs_opengl  # noqa: F401 (the mark asks for draws)

DATA = Path(__file__).resolve().parents[1] / "data"
CELSIUS = "\N{DEGREE SIGN}C"


@pytest.fixture
def view(qtbot: QtBot) -> ResultsView:
    widget = ResultsView(render=False)
    qtbot.addWidget(widget)
    widget.resize(900, 600)
    widget.show()
    return widget


def _open(view: ResultsView, qtbot: QtBot, name: str) -> None:
    view.open(DATA / name)
    qtbot.waitUntil(lambda: not view.busy, timeout=60_000)


def _choose(view: ResultsView, unit: str) -> None:
    index = view.unit_box.findData(unit)
    assert index >= 0
    view.unit_box.setCurrentIndex(index)
    view.unit_box.activated.emit(index)


def _exported(panel: object, target: Path) -> list[list[str]]:
    assert panel.export(target)  # type: ignore[attr-defined]
    with target.open(encoding="utf-8", newline="") as stream:
        return list(csv.reader(stream))


def test_a_temperature_is_the_same_in_every_place(
    view: ResultsView, qtbot: QtBot, tmp_path: Path
) -> None:
    """The front face of the ramped wall is at 343.15 K, 70 degC, in the end."""
    _open(view, qtbot, "ramped_wall")
    probes, line, tables = view.probe_page, view.line_page, view.quantity_page
    assert [view.unit_box.itemText(i) for i in range(2)] == [CELSIUS, "K"]
    for unit, sign, hot, start in (
        ("degC", CELSIUS, "70", "20"),
        ("K", "K", "343.15", "293.15"),
        ("degC", CELSIUS, "70", "20"),
    ):
        _choose(view, unit)
        view.pages.setCurrentWidget(view.canvas)
        assert view.status.toolTip().count(f"to {hot} {sign}") == 2  # and that of the manifest
        assert f"temperature ({sign})" in view.status.toolTip()
        view.pages.setCurrentWidget(probes)
        qtbot.waitUntil(lambda: probes.panel.plot is not None, timeout=60_000)
        probes.panel.point_at(10)
        assert f"front {hot} {sign}" in probes.panel.note.text()
        rows = _exported(probes.panel, tmp_path / "p.csv")
        assert rows[0][1] == f"temperature, front [{unit}]"
        assert float(rows[1][1]) == float(start) and float(rows[-1][1]) == float(hot)
        view.pages.setCurrentWidget(line)
        qtbot.waitUntil(
            lambda unit=unit: line.panel.plot is not None and line.panel.plot.y_unit == unit,
            timeout=60_000,
        )
        rows = _exported(line.panel, tmp_path / "l.csv")
        assert rows[0][-1] == f"temperature [{unit}]" and rows[0][0].endswith("[mm]")
        assert float(rows[1][-1]) == float(hot) and float(rows[-1][0]) == pytest.approx(20.0)
        assert line.panel.axes.get_ylabel() == f"temperature ({sign})"
        view.pages.setCurrentWidget(tables)
        tables.choose("probes")
        table = tables.panel.table
        assert table is not None
        first = dict(zip(table.header, table.rows[0], strict=True))
        assert (first["maximum"], first["unit"]) == (float(hot), unit)
        column = table.header.index("unit")
        assert tables.panel.table_view.model().index(0, column).data() == sign


def test_the_range_of_all_the_steps(view: ResultsView, qtbot: QtBot) -> None:
    _open(view, qtbot, "ramped_wall")
    view.fixed_box.setChecked(True)
    qtbot.waitUntil(lambda: view.span is not None, timeout=60_000)
    assert f"Over all steps: 20 to 70 {CELSIUS}" in view.status.toolTip()
    _choose(view, "K")
    assert "Over all steps: 293.15 to 343.15 K" in view.status.toolTip()


def test_each_field_has_the_unit_of_its_size(view: ResultsView, qtbot: QtBot) -> None:
    """The tip of the beam goes 0.16 mm down; the stress is 1.19 MPa at most."""
    _open(view, qtbot, "cantilever")
    view.component_box.setCurrentIndex(2)
    assert "displacement y (mm), -0.160102 to" in view.status.toolTip()
    _choose(view, "um")
    assert "displacement y (\N{MICRO SIGN}m), -160.102 to" in view.status.toolTip()
    view.field_box.setCurrentIndex(1)
    qtbot.waitUntil(lambda: not view.busy, timeout=60_000)
    assert view.unit_box.currentText() == "MPa"
    assert "to 1.18736 MPa" in view.status.toolTip()
    view.field_box.setCurrentIndex(0)
    qtbot.waitUntil(lambda: not view.busy, timeout=60_000)
    assert view.unit_box.currentText() == "\N{MICRO SIGN}m"  # as it was left
    _open(view, qtbot, "cantilever")  # run again: the same model
    assert view.unit_box.currentText() == "\N{MICRO SIGN}m"


def test_a_mode_shape_has_no_unit_to_choose(view: ResultsView, qtbot: QtBot) -> None:
    _open(view, qtbot, "cantilever_modes")
    assert view.unit_box.isHidden()


def test_the_picture_and_its_marks_are_in_the_unit() -> None:
    field = open_results(DATA / "heated_plate").fields[0]
    mesh = load_frame(field, field.frames[0])
    plain = Display(equal_values=4)
    shown = replace(plain, shown=shown_in("K", "degC"))
    kelvin, celsius = (find_marks(mesh, field, d).equal for d in (plain, shown))
    assert celsius[COLOUR] == pytest.approx(kelvin[COLOUR] - 273.15)
    assert celsius.points == pytest.approx(kelvin.points, abs=1e-6)  # in the same places


@needs_opengl
def test_the_colour_bar_is_in_the_unit() -> None:
    import pyvista as pv

    field = open_results(DATA / "heated_plate").fields[0]
    mesh = load_frame(field, field.frames[0])
    plotter = pv.Plotter(off_screen=True)
    try:
        scene = ResultsScene(plotter)
        scene.show(mesh, field, Display(shown=shown_in("K", "degC")))
        assert scene.title == f"temperature ({CELSIUS})"
        assert scene.limits == pytest.approx((20.0, 48.8529718112603))
        assert scene.drawn[COLOUR].min() == pytest.approx(20.0)
    finally:
        plotter.close()


def test_a_video_is_told_the_unit() -> None:
    job = VideoJob("r", "steady_heat", "a.gif", "gif", (0,), unit="degC")
    assert VideoJob.from_json(job.to_json()).unit == "degC"


def test_the_report_has_the_units_of_the_window(tmp_path: Path) -> None:
    def page(name: str, units: ShownUnits) -> str:
        target = tmp_path / f"{name}.html"
        job = ReportJob(
            *(str(DATA / name), str(target), "", str(tmp_path)),
            no_pictures="none here",
            units=units.chosen,
        )
        outcome = write_report(job)
        assert outcome.ok, outcome.problem
        return re.sub(r"<[^>]+>", " ", target.read_text(encoding="utf-8"))

    chosen = ShownUnits(open_results(DATA / "ramped_wall").manifest)
    text = page("ramped_wall", chosen)
    assert re.search(rf"Temperature\s+65\.5556\s+70\s+{CELSIUS}", text)
    assert "343.15" not in text
    chosen.choose(Measured("heat", "temperature", "K"), "K")
    text = page("ramped_wall", chosen)
    assert re.search(r"Temperature\s+338\.706\s+343\.15\s+K", text)
    text = page("cantilever", ShownUnits())
    assert re.search(r"Displacement, components\s+-0\.160102\s+0\.00599653\s+mm", text)
    assert re.search(r"stress\s+0\.0108759\s+1\.18736\s+MPa", text, re.IGNORECASE)


def _pick(box: ShownUnitBox, unit: str) -> None:
    index = box.findData(unit)
    assert index >= 0, unit
    box.setCurrentIndex(index)
    box.activated.emit(index)


def test_any_unit_is_after_more_and_stays_for_the_next_run(
    view: ResultsView, qtbot: QtBot
) -> None:
    _open(view, qtbot, "cantilever")
    view.field_box.setCurrentIndex(1)
    qtbot.waitUntil(lambda: not view.busy, timeout=60_000)
    box = view.unit_box
    assert box.findData("psi") < 0
    box.activated.emit(box.findText("More units..."))
    _pick(box, "psi")
    assert "to 172.212 psi" in view.status.toolTip()  # 1.187360 MPa
    again = ResultsView(render=False)  # another day
    qtbot.addWidget(again)
    _open(again, qtbot, "cantilever")
    again.field_box.setCurrentIndex(1)
    qtbot.waitUntil(lambda: not again.busy, timeout=60_000)
    assert again.unit_box.currentText() == "psi"
    again.unit_box.activated.emit(again.unit_box.findText("Automatic"))
    assert again.unit_box.currentText() == "MPa"


def test_a_table_has_a_unit_for_each_quantity(view: ResultsView, qtbot: QtBot) -> None:
    _open(view, qtbot, "cantilever_modes")
    page = view.quantity_page
    view.pages.setCurrentWidget(page)
    page.choose("modes")
    assert page.quantity_box.currentText() == "frequency"

    def first() -> float:
        table = page.panel.table
        assert table is not None
        column = next(i for i, n in enumerate(table.header) if n.startswith("frequency ["))
        return float(table.rows[0][column])

    page.unit_box.activated.emit(page.unit_box.findText("Automatic"))
    before, unit = first(), page.unit_box.currentText()
    _pick(page.unit_box, "MHz")
    assert first() == pytest.approx(before * {"Hz": 1e-6, "kHz": 1e-3}[unit])


def _use(window: MainWindow, system: str) -> None:
    """Choose a system of units in the preferences."""
    dialog = window.preferences()
    dialog.units_box.setCurrentIndex(dialog.units_box.findData(system))
    window.use_preferences(dialog)


def test_a_system_of_units_shows_the_whole_window(qtbot: QtBot) -> None:
    window = MainWindow(load_schema=False, live_validation=False, render_3d=False)
    qtbot.addWidget(window)
    _open(window.results_view, qtbot, "ramped_wall")
    window.sweep_panel.open(DATA / "wall_sweep")
    _use(window, "imperial")
    assert "to 158 \N{DEGREE SIGN}F" in window.results_view.status.toolTip()  # 70 degC
    plot = window.sweep_panel.plot.plot
    assert plot is not None and (plot.x_unit, plot.y_unit) == ("in", "degF")
    box = window.sweep_panel.unit_box
    box.activated.emit(box.findText("More units..."))
    _pick(box, "K")  # holds for the temperatures of every view
    assert "to 343.15 K" in window.results_view.status.toolTip()
    _use(window, "everyday")
    assert "to 343.15 K" in window.results_view.status.toolTip()
    assert window.sweep_panel.against_unit_box.currentText() == "mm"
    other = MainWindow(load_schema=False, live_validation=False, render_3d=False)
    qtbot.addWidget(other)
    dialog = other.preferences()
    assert dialog.units_box.currentText() == "Everyday (\N{DEGREE SIGN}C, mm, MPa)"


def test_settings_that_cannot_be_read_are_none(monkeypatch: pytest.MonkeyPatch) -> None:
    for text in ("", "no", "{}", '[["a", "b"], [1, 2, 3], ["pressure", "Pa", "bar"]]'):
        unit_settings.QSettings().setValue(unit_settings.CHOSEN_KEY, text)
        assert unit_settings.chosen_units() == (
            (("pressure", "Pa", "bar"),) if "bar" in text else ()
        )
    unit_settings.QSettings().setValue(unit_settings.SYSTEM_KEY, "of another version")
    unit_settings.use_stored_system()
    assert system() is System.EVERYDAY
