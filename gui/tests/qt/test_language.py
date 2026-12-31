"""The language of the interface in Qt (ADR 0073)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QLocale, QSettings, Qt
from PySide6.QtWidgets import QApplication, QDialogButtonBox, QMessageBox
from pytestqt.qtbot import QtBot

from omphys_gui.model import language
from omphys_gui.model.forms import FieldKind, FieldSpec
from omphys_gui.qt import language as qt_language
from omphys_gui.qt.forms import QuantityEditor
from omphys_gui.qt.main_window import MainWindow
from omphys_gui.qt.workers import SchemaLoader
from omphys_runner.progress import RunError, RunWarning
from omphys_runner.session import OutputLine


@pytest.fixture
def portuguese(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[None]:
    added: list[Any] = []
    install = QApplication.installTranslator
    monkeypatch.setattr(qt_language, "stored", lambda: "pt_BR")
    monkeypatch.setattr(
        QApplication, "installTranslator", lambda _app, t: added.append(t) or install(t)
    )
    qt_language.install(qapp)
    yield
    for translator in added:
        QApplication.removeTranslator(translator)
    language.use(language.ENGLISH)


def quantity(qtbot: QtBot, text: str) -> tuple[Any, str]:
    editor = QuantityEditor(FieldSpec("a", ("a",), FieldKind.QUANTITY, "A", unit="m"))
    qtbot.addWidget(editor)
    qtbot.keyClicks(editor.number, text)
    qtbot.keyClick(editor.number, Qt.Key.Key_Return)
    return editor.value, editor.number.text()


@pytest.mark.usefixtures("portuguese")
def test_the_window_in_portuguese(qtbot: QtBot, examples: Path) -> None:
    loader = SchemaLoader()
    with qtbot.waitSignal(loader.loaded, timeout=60_000) as loaded:
        loader.start()
    window = MainWindow(schema=loaded.args[0])
    qtbot.addWidget(window)
    window.confirm_discard = lambda: True  # type: ignore[method-assign]
    assert window.tr("Value") == "Valor"
    assert window.tr("No such text") == "No such text"
    path = examples / "thermal" / "steel_wall" / "model.yaml"
    assert window.open_file(path)
    window.select_path(("mesh",))
    form = window.form
    assert form is not None
    assert "Tamanho máximo" in [spec.title for spec in form.spec.walk()]
    assert window.document.text == path.read_text(encoding="utf-8")  # the model stays


@pytest.mark.usefixtures("portuguese")
def test_the_log_of_a_run_is_in_portuguese(qtbot: QtBot) -> None:
    window = MainWindow()
    qtbot.addWidget(window)
    window._run_item(OutputLine("    note: plots not drawn (--no-plots)", "stdout"))
    window._run_item(RunWarning(elapsed_s=0.0, message="plots not drawn (--no-plots)"))
    window._run_item(RunError(elapsed_s=0.0, message="region wall has no material"))
    window._run_item(RunError(elapsed_s=0.0, message="a sentence of someone else"))
    text = window.log.toPlainText()
    assert "    nota: gráficos não desenhados (--no-plots)" in text
    assert "aviso: gráficos não desenhados (--no-plots)" in text
    assert "erro: a região wall não tem material" in text
    assert "erro: a sentence of someone else" in text


@pytest.mark.usefixtures("portuguese")
def test_the_buttons_of_qt_follow_when_it_has_the_language(qtbot: QtBot) -> None:
    box = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
    qtbot.addWidget(box)
    text = box.button(QDialogButtonBox.StandardButton.Cancel).text().replace("&", "")
    assert text == "Cancelar"


def test_numbers_do_not_follow_the_language(
    qtbot: QtBot, qapp: QApplication, request: pytest.FixtureRequest
) -> None:
    before, english = QLocale(), [quantity(qtbot, text) for text in ("1.5", "1,5")]
    request.getfixturevalue("portuguese")
    assert QLocale() == before
    assert [quantity(qtbot, text) for text in ("1.5", "1,5")] == english
    assert english[0][1] == "1.5"


def test_the_choice_is_stored_and_said_to_need_a_restart(
    qtbot: QtBot,
    monkeypatch: pytest.MonkeyPatch,
    complete_schema: dict[str, Any],
    tmp_path: Path,
) -> None:
    said = []
    file = str(tmp_path / "settings.ini")
    monkeypatch.setattr(
        qt_language, "QSettings", lambda: QSettings(file, QSettings.Format.IniFormat)
    )
    monkeypatch.setattr(QMessageBox, "information", lambda *args: said.append(args[2]))
    window = MainWindow(schema=complete_schema)
    qtbot.addWidget(window)
    menu = qt_language.add_language_menu(window.menuBar().addMenu("V"), window)
    actions = {action.data(): action for action in menu.actions()}
    assert list(actions) == ["system", "en", "pt_BR"]
    assert actions["system"].isChecked()
    assert actions["pt_BR"].text() == "Português"
    actions["pt_BR"].trigger()
    assert qt_language.stored() == "pt_BR"
    assert said == ["The language changes the next time Omphys is opened."]
    assert language.current() == "en"
