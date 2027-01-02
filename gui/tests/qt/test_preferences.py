"""The preferences: one page, the choices of before, and nothing changed before OK."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QApplication, QDialog, QDialogButtonBox
from pytestqt.qtbot import QtBot

from omphys_gui.model.run import EngineSettings
from omphys_gui.model.unit_table import System
from omphys_gui.model.units import system
from omphys_gui.qt import language, main_window, preferences, unit_settings, updates
from omphys_gui.qt.main_window import MainWindow
from omphys_gui.qt.preferences import PreferencesDialog
from omphys_gui.update.installed import Installed, Way


@pytest.fixture
def kept(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> QSettings:
    """Keep every setting of the window in a file of the test."""
    file = str(tmp_path / "kept.ini")

    def settings() -> QSettings:
        return QSettings(file, QSettings.Format.IniFormat)

    for module in (language, main_window, preferences, unit_settings, updates):
        monkeypatch.setattr(module, "QSettings", settings)
    return settings()


@pytest.fixture(autouse=True)
def _colours_of_the_system() -> Iterator[None]:
    yield
    preferences.use_appearance("system")


def _window(qtbot: QtBot, **given: Any) -> MainWindow:
    window = MainWindow(load_schema=False, live_validation=False, render_3d=False, **given)
    qtbot.addWidget(window)
    window.updates._given = Installed(Way.PIP, Path())
    return window


def _choose(dialog: PreferencesDialog, box: str, value: str) -> None:
    combo = getattr(dialog, box)
    place = combo.findData(value)
    assert place >= 0, value
    combo.setCurrentIndex(place)


def test_what_was_kept_by_the_menus_of_before_is_shown(qtbot: QtBot, kept: QSettings) -> None:
    """The same keys as up to 1.7: a new version forgets nothing."""
    kept.setValue("view/units", "imperial")
    kept.setValue("view/language", "pt_BR")
    kept.setValue("results/write_vtk", "false")
    kept.setValue("update/check", "true")
    kept.setValue("engine", json.dumps(EngineSettings(processes=3, jobs=2).to_dict()))
    kept.sync()
    dialog = _window(qtbot).preferences()
    assert dialog.units_box.currentData() == "imperial"
    assert dialog.language_box.currentData() == "pt_BR"
    assert dialog.appearance_box.currentData() == "system"
    assert dialog.daily_box.isChecked() and not dialog.vtk_box.isChecked()
    assert (dialog.engine.processes.value(), dialog.engine.jobs.value()) == (3, 2)


def test_ok_keeps_each_choice_and_cancel_none(
    qtbot: QtBot, kept: QSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = _window(qtbot)
    monkeypatch.setattr(window.updates, "_daily", lambda: None)  # no request
    answer = QDialogButtonBox.StandardButton.Cancel

    def fill(dialog: PreferencesDialog) -> int:
        _choose(dialog, "units_box", "si")
        _choose(dialog, "language_box", "en")
        _choose(dialog, "appearance_box", "dark")
        dialog.daily_box.setChecked(True)
        dialog.vtk_box.setChecked(False)
        dialog.engine.processes.setValue(4)
        dialog.show()
        [buttons] = dialog.findChildren(QDialogButtonBox)
        buttons.button(answer).click()
        return dialog.result()

    monkeypatch.setattr(PreferencesDialog, "exec", fill)
    window.preferences_action.trigger()
    kept.sync()
    assert not kept.allKeys()
    assert window.write_vtk and window.engine_settings.processes == 1
    assert system() is System.EVERYDAY

    answer = QDialogButtonBox.StandardButton.Ok
    window.preferences_action.trigger()
    kept.sync()
    assert kept.value("view/units") == "si" and system() is System.PURE
    assert kept.value("view/language") == "en"
    assert kept.value("view/appearance") == "dark"
    assert str(kept.value("results/write_vtk")).lower() == "false" and not window.write_vtk
    assert kept.value("update/check") == "true"
    assert json.loads(str(kept.value("engine")))["processes"] == 4
    assert window.engine_settings.processes == 4


def test_ok_without_a_change_writes_nothing(
    qtbot: QtBot, kept: QSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The question about the updates is still to be asked: it was not answered here.

    Nor is an engine that an installer writes later left out, as its box has nothing to tick yet.
    """
    monkeypatch.setattr(main_window.engine_file, "read", lambda: None)
    monkeypatch.setattr(
        PreferencesDialog, "exec", lambda _dialog: int(QDialog.DialogCode.Accepted)
    )
    _window(qtbot).edit_preferences()
    kept.sync()
    assert not kept.allKeys()


def test_the_language_is_said_to_need_a_restart(qtbot: QtBot, kept: QSettings) -> None:
    dialog = _window(qtbot).preferences()
    box = dialog.language_box
    assert [box.itemData(i) for i in range(box.count())] == ["system", "en", "es", "pt_BR"]
    assert [box.itemText(i) for i in (2, 3)] == ["Español", "Português"]
    assert dialog.language_note.isHidden()
    _choose(dialog, "language_box", "pt_BR")
    assert not dialog.language_note.isHidden()
    assert dialog.language_note.text().startswith("The language changes the next time")
    _choose(dialog, "language_box", "system")
    assert dialog.language_note.isHidden()


def test_the_command_of_before_opens_the_engine(
    qtbot: QtBot, kept: QSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = _window(qtbot)
    seen: list[tuple[bool, bool]] = []

    def look(dialog: PreferencesDialog) -> int:
        seen.append((dialog.engine.isHidden(), dialog.engine_button.isChecked()))
        return int(QDialog.DialogCode.Rejected)

    monkeypatch.setattr(PreferencesDialog, "exec", look)
    window.preferences_action.trigger()
    window.edit_engine_settings()
    assert seen == [(True, False), (False, True)]
    menus = [action.menu() for action in window.menuBar().actions()]
    texts = [a.text() for menu in menus for a in menu.actions()]  # type: ignore[union-attr]
    assert "&Engine settings..." in texts and "Check for &updates" in texts


def test_the_box_of_the_updates_is_off_where_none_can_be_looked_for(
    qtbot: QtBot, kept: QSettings
) -> None:
    window = _window(qtbot)
    window.updates._given = Installed(Way.SOURCE, Path())
    dialog = window.preferences()
    assert not dialog.daily_box.isEnabled() and "source code" in dialog.daily_box.toolTip()


def test_the_appearance_is_used_at_once_and_an_unknown_one_is_that_of_the_system(
    qapp: QApplication, kept: QSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[Qt.ColorScheme | None] = []

    class Hints:
        def setColorScheme(self, scheme: Qt.ColorScheme) -> None:  # noqa: N802 (Qt's name)
            asked.append(scheme)

        def unsetColorScheme(self) -> None:  # noqa: N802 (Qt's name)
            asked.append(None)

    monkeypatch.setattr(preferences.QGuiApplication, "styleHints", Hints)
    for choice in ("dark", "light", "system"):
        preferences.choose_appearance(choice)
        assert preferences.stored_appearance() == choice
    assert asked == [Qt.ColorScheme.Dark, Qt.ColorScheme.Light, None]
    kept.setValue("view/appearance", "sepia")
    kept.sync()
    assert preferences.stored_appearance() == "system"
