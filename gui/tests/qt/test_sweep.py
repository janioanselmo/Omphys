from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import Qt
from pytestqt.qtbot import QtBot

from omphys_gui.model.forms import SWEEP_PATH
from omphys_gui.model.run import EngineSettings
from omphys_gui.model.steps import Step
from omphys_gui.model.sweep_edit import AxisForm
from omphys_gui.qt.main_window import MainWindow
from omphys_gui.qt.sweep_form import SweepEditor

DATA = Path(__file__).resolve().parents[1] / "data"

ENGINE = """\
import pathlib, shutil, sys
data, folder, last = pathlib.Path(sys.argv[1]), pathlib.Path("results") / sys.argv[2], sys.argv[3]
shutil.copytree(data, folder)
for line in (data / "progress.jsonl").read_text(encoding="utf-8").splitlines()[: int(last)]:
    start = line.find("/tmp/")
    while start >= 0:
        end = line.index("/results/", start) if "/results/" in line[start:] else -1
        if end < 0:
            break
        line = line[:start] + line[end + 1 :]
        start = line.find("/tmp/", start + 1)
    print(line, file=sys.stderr, flush=True)
sys.exit(int(sys.argv[4]))
"""


def engine(tmp_path: Path, name: str, last: int = 10_000, code: int = 0) -> Any:
    """A process factory: an engine that replays a recorded sweep and writes its results."""
    script = tmp_path / "engine.py"
    script.write_text(ENGINE, encoding="utf-8")
    seen: list[list[str]] = []

    def popen(command: list[str], **options: Any) -> Any:
        seen.append(list(command))
        program = [sys.executable, str(script), str(DATA / name), name, str(last), str(code)]
        return subprocess.Popen(program, **options)

    popen.seen = seen  # type: ignore[attr-defined]
    return popen


@pytest.fixture
def window(
    qtbot: QtBot, complete_schema: dict[str, Any], examples: Path, tmp_path: Path
) -> MainWindow:
    folder = tmp_path / "model"
    shutil.copytree(examples / "thermal" / "wall_sweep", folder)
    main = MainWindow(
        schema=complete_schema,
        engine_settings=EngineSettings(use_engine_file=False, mode="native", jobs=1),
        render_3d=False,
    )
    main.auto_preview = False
    qtbot.addWidget(main)
    main.confirm_discard = lambda: True  # type: ignore[method-assign]
    main.errors = []  # type: ignore[attr-defined]
    main.report_error = main.errors.append  # type: ignore[attr-defined, method-assign]
    assert main.open_file(folder / "model.yaml")
    main.select_path(("sweep",))
    checked(qtbot, main)
    return main


def checked(qtbot: QtBot, window: MainWindow) -> None:
    window.validate_now()
    number = window._generation
    qtbot.waitUntil(lambda: window._result_generation == number, timeout=30_000)


def editor_of(window: MainWindow) -> SweepEditor:
    assert window.form is not None
    editor = window.form.editor(SWEEP_PATH)
    assert isinstance(editor, SweepEditor)
    return editor


def test_the_table_edits_the_model(window: MainWindow, qtbot: QtBot) -> None:
    editor = editor_of(window)
    assert [editor.table.item(r, 0).text() for r in range(2)] == ["k", "L"]
    assert editor.table.item(1, 1).text() == "5 cm to 20 cm, 4 values"
    assert editor.size_label.text().startswith("12 point(s)")
    editor.items.item(1, 0).setText("60 W/(m*K)")
    assert "k: [14.9 W/(m*K), 60 W/(m*K), 237 W/(m*K)]   # stainless" in window.document.text
    assert window.yaml_editor.toPlainText() == window.document.text
    editor.items.setCurrentCell(0, 0)
    editor.value_down_button.click()
    assert editor.items.currentRow() == 1 and editor.items.item(0, 0).text() == "60 W/(m*K)"
    editor.remove_value_button.click()
    assert window.document.value((*SWEEP_PATH, "k")) == ["60 W/(m*K)", "237 W/(m*K)"]
    editor.items.item(0, 0).setText("")  # not a value: the one before comes back
    assert editor.items.item(0, 0).text() == "60 W/(m*K)"
    editor.choose("L")
    editor.up_button.click()
    axis = editor.axis
    assert axis is not None and axis.name == "L"
    assert list(window.document.value(SWEEP_PATH)) == ["L", "k"]
    checked(qtbot, window)
    assert editor.size_label.text().startswith("8 point(s)")
    editor.choose_form(AxisForm.LIST)
    assert window.document.value((*SWEEP_PATH, "L")) == ["5 cm", "10 cm", "15 cm", "20 cm"]
    assert editor.items.rowCount() == 4
    editor.add_parameter("h")
    assert editor.axis is not None and editor.axis.name == "h"
    editor.remove_button.click()
    assert "h" not in window.document.value(SWEEP_PATH)
    assert "# every combination (default)" in window.document.text


def test_a_range_is_edited_by_its_ends(window: MainWindow) -> None:
    editor = editor_of(window)
    editor.choose("L")
    editor.ends["count"].setText("7")
    editor.ends["count"].editingFinished.emit()
    assert window.document.value((*SWEEP_PATH, "L", "num")) == 7
    editor.scale_box.setCurrentIndex(1)
    editor.scale_box.activated.emit(1)
    assert window.document.value((*SWEEP_PATH, "L", "scale")) == "log"
    assert "# 5, 10, 15 and 20 cm" in window.document.text


def test_a_wrong_value_is_marked_at_its_parameter(window: MainWindow, qtbot: QtBot) -> None:
    editor = editor_of(window)
    editor.items.item(0, 0).setText("14.9 K")
    checked(qtbot, window)
    assert window.findings
    assert editor.table.item(0, 0).text() != "k" and editor.table.item(0, 0).text().endswith("k")
    assert editor.table.item(0, 0).toolTip()
    assert editor.table.item(1, 0).text() == "L" and editor.size_label.text() == ""
    editor.items.item(0, 0).setText("14.9 W/(m*K)")
    checked(qtbot, window)
    assert editor.table.item(0, 0).text() == "k"


def test_a_sweep_is_made_in_a_model_without_one(
    window: MainWindow, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    editor = editor_of(window)
    editor.remove_parameter()
    editor.remove_parameter()
    assert window.document.value(("sweep",)) is None
    window.new_model()
    window.select_path(("sweep",))
    editor = editor_of(window)
    assert not editor.values_area.isVisibleTo(editor)
    monkeypatch.setattr(editor, "ask_parameter", lambda: "k = 2 W/(m*K)")
    editor.new_parameter()
    assert window.document.value(SWEEP_PATH) == {"k": ["2 W/(m*K)"]}
    monkeypatch.setattr(editor, "ask_parameter", lambda: "k")
    editor.new_parameter()
    assert "name = value" in window.errors[-1]  # type: ignore[attr-defined]


def test_a_sweep_runs_and_its_points_open(
    window: MainWindow, qtbot: QtBot, tmp_path: Path
) -> None:
    before = window.document.text
    window.run_popen = engine(tmp_path, "wall_sweep")
    assert window.run_model()
    panel = window.sweep_panel
    assert window.view_tabs.currentWidget() is panel
    qtbot.waitUntil(lambda: window.last_outcome is not None, timeout=30_000)
    command = window.run_popen.seen[0]  # type: ignore[attr-defined]
    assert command == ["omphys", "sweep", "model.yaml", "--progress", "jsonl"]
    assert window.document.text == before  # vtk is not added to a sweep
    assert panel.results is not None and len(panel.points) == 12
    assert window.view_tabs.currentWidget() is panel
    assert window.step is Step.RESULTS
    assert panel.plot.plot is not None and len(panel.plot.plot.curves) == 3
    assert panel.against_box.currentData() == "L" and panel.curves_box.currentData() == "k"
    panel.curves_box.setCurrentIndex(panel.curves_box.count() - 1)
    panel.curves_box.activated.emit(panel.curves_box.currentIndex())
    assert list(panel.fixed_boxes) == ["k"] and len(panel.plot.plot.curves) == 1
    view = panel.table.table_view
    view.activated.emit(view.model().index(5, 0))
    results = window.results_view.results
    assert results is not None and results.folder.name == "point_005"
    assert window.view_tabs.currentWidget() is window.results_view
    assert "does not add vtk" in window.results_view.status.text()
    assert window.results_view.probe_page.isEnabled()
    window.new_model()
    assert not window.view_tabs.isTabVisible(window.view_tabs.indexOf(panel))


def test_a_double_click_on_the_plot_opens_the_nearest_point(
    window: MainWindow, qtbot: QtBot
) -> None:
    panel = window.sweep_panel
    window.resize(1200, 900)
    window.show()
    assert window.open_results(DATA / "wall_sweep")
    qtbot.waitUntil(lambda: panel.plot.drawn, timeout=30_000)
    canvas = panel.plot._canvas
    canvas.draw()
    curve = panel.plot.plot.curves[1]  # type: ignore[union-attr]
    x, y = panel.plot.axes.transData.transform((panel.plot.plot.x[2], curve.y[2]))  # type: ignore[union-attr]
    from matplotlib.backend_bases import MouseButton, MouseEvent

    event = MouseEvent("button_press_event", canvas, x + 2, y - 2, MouseButton.LEFT, dblclick=True)
    canvas.callbacks.process("button_press_event", event)
    results = window.results_view.results
    assert results is not None and results.folder.name == "point_006"


def test_failed_points_stay_with_their_message(
    window: MainWindow, qtbot: QtBot, tmp_path: Path
) -> None:
    window.run_popen = engine(tmp_path, "wall_sweep_failed", code=1)
    assert window.run_model()
    assert window.open_results(DATA / "wall_sweep")  # another one, looked at in the meantime
    qtbot.waitUntil(lambda: window.last_outcome is not None, timeout=30_000)
    panel = window.sweep_panel
    assert panel.results is not None and len(panel.points) == 4
    assert "2 failed points" in window.log.toPlainText()
    assert window.run_label.text() == "finished, with failed points"
    model = panel.table.table_view.model()
    column = panel.table.table.header.index("message")  # type: ignore[union-attr]
    assert "outside the mesh" in model.index(0, column).data(Qt.ItemDataRole.DisplayRole)
    panel.open_point(panel.points[0])
    assert "Point 0 failed" in panel.table.note.text()
    assert window.view_tabs.currentWidget() is panel
    panel.open_point(panel.points[1])
    assert window.results_view.field_box.count() == 1  # this one was written with vtk


def test_several_points_at_once(
    window: MainWindow, qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("omphys_gui.model.run.os.cpu_count", lambda: 8)
    window.engine_settings = EngineSettings(
        use_engine_file=False, mode="native", jobs=3, processes=2
    )
    window.run_popen = engine(tmp_path, "wall_sweep")
    assert window.run_model()
    qtbot.waitUntil(lambda: window.last_outcome is not None, timeout=30_000)
    command = window.run_popen.seen[0]  # type: ignore[attr-defined]
    assert command == [
        *("omphys", "sweep", "model.yaml", "--progress", "jsonl"),
        *("--jobs", "3"),  # and no mpirun: the engine refuses both
    ]


def test_a_sweep_that_stops_keeps_its_points(
    window: MainWindow, qtbot: QtBot, tmp_path: Path
) -> None:
    window.run_popen = engine(tmp_path, "wall_sweep", last=13, code=1)
    assert window.run_model()
    qtbot.waitUntil(lambda: window.last_outcome is not None, timeout=30_000)
    panel = window.sweep_panel
    states = [p.status for p in panel.points]
    assert len(states) == 12 and states[0] == "done" and states[1] == "stopped"
    assert "1 of 12 points solved" in panel.table.note.text()
    panel.open_point(panel.points[0])  # solved: it opens all the same
    results = window.results_view.results
    assert results is not None and results.folder.name == "point_000"
