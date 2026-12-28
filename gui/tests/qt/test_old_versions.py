"""The dialog that offers to remove older versions: a question first, an account at the end."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QWidget
from pytestqt.qtbot import QtBot

from omphys_gui.model.run import EngineSettings
from omphys_gui.qt import old_versions
from omphys_gui.qt.old_versions import KEPT_KEY, Actions, OldVersionsDialog, offer_at_start
from omphys_gui.update.old_versions import Engine, Interface, Kept, Removal

FOUND = (Interface("1.4.0", Path("C:/omphys-gui-1.4.0")), Engine("Omphys", "1.4.0"))


@pytest.fixture(autouse=True)
def _own_settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    file = str(tmp_path / "settings.ini")
    monkeypatch.setattr(
        old_versions, "QSettings", lambda: QSettings(file, QSettings.Format.IniFormat)
    )


def test_it_removes_what_is_ticked_and_says_what_happened(qtbot: QtBot) -> None:
    removed: list[object] = []

    def remove(part: Interface | Engine) -> Removal:
        removed.append(part)
        if isinstance(part, Engine):
            return Removal(part, Kept.IN_USE, "omphys run")
        return Removal(part, copies=Path("C:/Documentos/Omphys/from-1.4.0"))

    dialog = OldVersionsDialog(Actions(lambda: FOUND, remove))
    dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, on=False)
    qtbot.addWidget(dialog)
    dialog.look()
    qtbot.waitUntil(lambda: dialog.list.count() == 2)
    assert removed == []  # not before the answer
    dialog.remove_button.click()
    dialog.reject()  # ignored while it works
    qtbot.waitUntil(lambda: len(removed) == 2 and dialog.close_button.isEnabled())
    said = [dialog.list.item(row).text() for row in range(2)]
    assert "removed" in said[0] and "from-1.4.0" in said[0]
    assert "in use" in said[1] and "omphys run" in said[1]
    assert not dialog.remove_button.isEnabled()


def test_what_is_not_ticked_stays(qtbot: QtBot) -> None:
    removed: list[object] = []
    dialog = OldVersionsDialog(
        Actions(lambda: FOUND, lambda part: (removed.append(part), Removal(part))[1])
    )
    qtbot.addWidget(dialog)
    dialog.list_parts(FOUND)
    dialog.list.item(1).setCheckState(Qt.CheckState.Unchecked)
    dialog.remove_button.click()
    qtbot.waitUntil(lambda: dialog.close_button.isEnabled())
    assert removed == [FOUND[0]]


def test_an_error_is_told(qtbot: QtBot) -> None:
    def fail() -> tuple[Interface | Engine, ...]:
        raise OSError("no registry")

    dialog = OldVersionsDialog(Actions(fail, Removal))
    qtbot.addWidget(dialog)
    dialog.look()
    qtbot.waitUntil(lambda: "no registry" in dialog.text.text())


def test_at_the_start_it_is_offered_once(qtbot: QtBot) -> None:
    window = QWidget()
    qtbot.addWidget(window)
    does = Actions(lambda: FOUND, Removal)

    def dialogs() -> list[OldVersionsDialog]:
        return [d for d in window.findChildren(OldVersionsDialog) if d.isVisible()]

    offer_at_start(window, EngineSettings(), does)
    qtbot.waitUntil(lambda: len(dialogs()) == 1)
    dialogs()[0].close_button.click()  # not now
    assert "Omphys" in str(old_versions.QSettings().value(KEPT_KEY)).split("\n")
    offer_at_start(window, EngineSettings(), does)
    qtbot.wait(300)
    assert dialogs() == []


def test_a_program_that_no_installer_made_offers_nothing(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(old_versions.sys, "prefix", str(tmp_path))
    monkeypatch.setattr(old_versions, "actions", lambda _: pytest.fail("it looked"))
    window = QWidget()
    qtbot.addWidget(window)
    offer_at_start(window, EngineSettings())
