"""The sensitivity study's page: the form, a run followed to its indices, and its failures."""

from __future__ import annotations

import csv
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMessageBox
from pytestqt.qtbot import QtBot

from omphys_gui.model.document import ModelDocument
from omphys_gui.model.run import EngineSettings
from omphys_gui.qt.main_window import MainWindow

DATA = Path(__file__).resolve().parents[1] / "data"

ENGINE = """\
import pathlib, re, shutil, sys
data = pathlib.Path(sys.argv[1])
if data.is_dir():
    shutil.copytree(data, "results/uq")
    text = (data / "progress.jsonl").read_text(encoding="utf-8")
else:
    text = data.read_text(encoding="utf-8")
print(re.sub(r"/tmp/\\w+/", "", text), file=sys.stderr, flush=True)
sys.exit(int(sys.argv[2]))
"""


def engine(tmp_path: Path, what: Path | str, code: int = 0) -> Any:
    """A process factory: an engine that replays a recorded study, or writes the text given."""
    if isinstance(what, str):  # in a file: as an argument it would be too long for a path
        said, what = what, tmp_path / "said.txt"
        what.write_text(said, encoding="utf-8")
    script = tmp_path / "engine.py"
    script.write_text(ENGINE, encoding="utf-8")
    seen: list[list[str]] = []

    def popen(command: list[str], **options: Any) -> Any:
        seen.append(list(command))
        program = [sys.executable, str(script), str(what), str(code)]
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
    qtbot.addWidget(main)
    main.asked = []  # type: ignore[attr-defined]

    def ask(name: str) -> QMessageBox.StandardButton:
        main.asked.append(name)  # type: ignore[attr-defined]
        return QMessageBox.StandardButton.Discard

    main.ask_to_save = ask  # type: ignore[method-assign]
    main.errors = []  # type: ignore[attr-defined]
    main.report_error = main.errors.append  # type: ignore[attr-defined, method-assign]
    assert main.open_file(folder / "model.yaml")
    return main


def checked(window: MainWindow, qtbot: QtBot, said: str) -> None:
    """Wait for the check, which follows the last edit, to say something."""
    label = window.study_panel.size_label
    qtbot.waitUntil(lambda: said in label.text(), timeout=30_000)


def ready(window: MainWindow) -> ModelDocument:
    """A new study with two parameters."""
    assert window.new_study()
    editor = window.study_panel.editor
    editor.add_input("k")
    editor.add_input("h")
    study = window.study_panel.study
    assert study is not None
    return study


def test_the_form_writes_the_study(window: MainWindow, qtbot: QtBot) -> None:
    panel, tab = window.study_panel, window.view_tabs.indexOf(window.study_panel)
    assert not window.view_tabs.isTabVisible(tab)
    assert window.new_study()
    assert window.view_tabs.isTabVisible(tab) and window.view_tabs.currentWidget() is panel
    assert not panel.run_button.isEnabled()
    checked(window, qtbot, "at least two")
    assert not panel.run_button.isEnabled()
    editor = panel.editor
    editor._fill_menu()
    assert editor.menu.actions()[0].text() == "k (14.9 W/(m*K))"
    editor.menu.actions()[0].trigger()
    editor.add_input("h")
    checked(window, qtbot, "10 samples of 3 runs")
    assert panel.run_button.isEnabled() and "(30 runs)" in panel.run_button.text()
    editor.method.setCurrentIndex(1)
    editor.method.activated.emit(1)
    checked(window, qtbot, "64 runs")
    assert editor.samples.value() == 16 and "(64 runs)" in panel.run_button.text()
    editor.samples.stepUp()
    assert editor.samples.value() == 32
    editor.samples.stepDown()
    editor.samples.stepDown()
    assert editor.samples.value() == 8
    editor.second_order.setChecked(True)
    checked(window, qtbot, "48 runs")
    editor.table.item(0, 2).setText("10 W/(m*K)")
    editor.patterns.setText("probe.*, boundary.*")
    editor.patterns.editingFinished.emit()
    kind = editor.table.cellWidget(1, 1)
    kind.setCurrentIndex(2)  # type: ignore[attr-defined]
    kind.activated.emit(2)  # type: ignore[attr-defined]
    study = panel.study
    assert study is not None
    assert study.value(("parameters", "k", "min")) == "10 W/(m*K)"
    assert study.value(("parameters", "h", "std")) == "2.5 W/(m^2*K)"
    assert study.value(("results",)) == ["probe.*", "boundary.*"]
    assert "# the same seed" in study.text
    assert panel.save_button.isEnabled() and window.isWindowModified()
    panel.save_button.click()
    assert study.path is not None
    assert study.path.read_text(encoding="utf-8") == study.text
    assert not window.isWindowModified()
    # A wrong value is found against the model, and marked beside the parameter's name.
    editor.table.item(0, 3).setText("5 W/(m*K)")
    checked(window, qtbot, "min must be below max")
    assert editor.table.item(0, 0).text() == "✖ k"
    assert not panel.run_button.isEnabled()
    assert not window.errors  # type: ignore[attr-defined]
    window.new_model()
    assert window.asked == ["uq.yaml"]  # type: ignore[attr-defined]
    assert not window.view_tabs.isTabVisible(tab)


def test_the_study_follows_the_model(window: MainWindow, qtbot: QtBot) -> None:
    ready(window)
    checked(window, qtbot, "10 samples of 3 runs")
    text = window.document.text.replace("  h: 50 W/(m^2*K)\n", "")
    window.yaml_editor.setPlainText(text)
    window._flush_text()  # $h is used in the model, so it is the model that is wrong
    checked(window, qtbot, "the model: ")


def test_a_study_runs_and_shows_its_indices(
    window: MainWindow, qtbot: QtBot, tmp_path: Path
) -> None:
    study = ready(window)
    panel = window.study_panel
    window.run_popen = engine(tmp_path, DATA / "wall_sobol")
    checked(window, qtbot, "10 samples of 3 runs")
    panel.run_button.click()
    assert not window.errors  # type: ignore[attr-defined]
    assert window.running and not panel.run_button.isEnabled()
    assert panel.pages.currentWidget() is panel.samples
    assert not study.modified  # saved before the run
    qtbot.waitUntil(lambda: window.last_outcome is not None, timeout=30_000)
    command = window.run_popen.seen[0]  # type: ignore[attr-defined]
    assert command == ["omphys", "uq", "uq.yaml", "--progress", "jsonl"]
    assert window.run_label.text() == "finished"
    assert panel.pages.currentWidget() is panel.indices and panel.run_button.isEnabled()
    assert len(panel.samples.points) == 48
    plot = panel.samples.plot.plot
    assert plot is not None and not plot.joined and len(plot.x) == 48
    indices = panel.indices
    assert indices.result_box.count() == 3
    assert "matched no result" in indices.message.text()
    note = indices.bars.note.text()
    assert "8 of 8 samples (48 runs)" in note and "95 %" in note and "S2" in note
    window.resize(1200, 900)
    window.show()
    qtbot.waitUntil(lambda: indices.bars.axes is not None, timeout=30_000)
    axes = indices.bars.axes
    assert [t.get_text() for t in axes.get_yticklabels()] == ["h", "k"]
    assert len(axes.patches) == 4 and axes.get_xlabel() == "share of the variance"
    assert len(axes.containers) == 4  # two groups of bars, each with its intervals
    assert indices.bars.drawn
    indices.bars.table_button.setChecked(True)
    assert not indices.bars.drawn
    target = tmp_path / "indices.csv"
    assert indices.bars.export(target)
    rows = list(csv.reader(target.open(encoding="utf-8")))
    assert rows[0] == ["index", "parameter", "with", "value", "half_width"] and len(rows) == 6
    assert indices.bars.file_name == "uq_probe.cooled.heat.temperature.csv"


def test_a_finished_study_is_opened_with_its_samples(window: MainWindow) -> None:
    assert window.open_results(DATA / "wall_morris" / "uq.json")
    panel = window.study_panel
    assert window.view_tabs.currentWidget() is panel and panel.study is None
    assert panel.indices.results is not None and panel.indices.results.method == "morris"
    assert len(panel.samples.points) == 16
    bars = panel.indices.bars.bars
    assert bars is not None and bars.series[1][0].startswith("sigma")


def test_without_salib_the_engines_message_is_shown(
    window: MainWindow, qtbot: QtBot, tmp_path: Path
) -> None:
    ready(window)
    said = 'sensitivity studies need SALib: pip install \\"omphys[uq]\\" (No module named SALib)'
    events = (
        '{"progress":1,"event":"start","elapsed_s":0.1,"file":"uq.yaml"}\n'
        f'{{"progress":1,"event":"error","elapsed_s":0.2,"message":"{said}"}}\n'
        '{"progress":1,"event":"done","elapsed_s":0.3,"ok":false,"output_dir":null,'
        '"summary":null}'
    )
    window.run_popen = engine(tmp_path, events, code=1)
    assert window.run_study()
    qtbot.waitUntil(lambda: window.last_outcome is not None, timeout=30_000)
    text = window.study_panel.indices.message.text()
    assert 'pip install "omphys[uq]"' in text and "where the engine is" in text
    assert window.run_label.text() == "failed"
    assert window.study_panel.pages.currentWidget() is window.study_panel.indices


@pytest.mark.parametrize("said", ["Error: No such command 'uq'.", "Killed"])
def test_an_engine_that_ends_without_events_is_not_silent(
    window: MainWindow, qtbot: QtBot, tmp_path: Path, said: str
) -> None:
    ready(window)
    window.run_popen = engine(tmp_path, f"first line\n\n{said}", code=2)
    assert window.run_study()
    qtbot.waitUntil(lambda: window.last_outcome is not None, timeout=30_000)
    text = window.study_panel.indices.message.text()
    assert "exit code 2" in text and text.endswith(f"first line\n{said}")
    assert window.study_panel.pages.currentWidget() is window.study_panel.indices


def test_a_wrong_study_does_not_run(window: MainWindow) -> None:
    study = ready(window)
    study.set_value(("parameters", "k", "min"), "3 K")
    assert not window.run_study()
    assert "The study has errors" in window.errors[-1]  # type: ignore[attr-defined]
    assert not window.open_study(window.document.path)
    assert "no uq_version" in window.errors[-1]  # type: ignore[attr-defined]
    assert Qt.ItemFlag.ItemIsEnabled not in window.study_panel.editor.table.item(0, 4).flags()
