"""The notice of new versions in the main window (ADR 0074): its place, its menu and its turn."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QRect, QSettings, Qt
from PySide6.QtWidgets import QApplication, QPushButton
from pytestqt.qtbot import QtBot

# The FEM environments do not have it.
pytest.importorskip("cryptography")

from omphys_gui.model import language
from omphys_gui.model.run import EngineSettings
from omphys_gui.qt import app, main_window, old_versions, recovery, updates
from omphys_gui.qt import language as qt_language
from omphys_gui.qt.main_window import MainWindow
from omphys_gui.qt.old_versions import Actions, OldVersionsDialog, offer_at_start
from omphys_gui.update.installed import Installed, Way
from omphys_gui.update.old_versions import Interface, Removal

from .. import release_server as rs
from .test_accessibility import nameless, tab_walk, unreached

OLD = Interface("1.3.1", Path("C:/omphys-gui-1.3.1"))
MODULES = "battery bio chemistry cosim electric flow gui heat multiphysics pde rf runner solid"
PACKAGES = ("omphys", *(f"omphys-{name}" for name in MODULES.split()))


@pytest.fixture
def server(tmp_path: Path) -> Iterator[rs.Server]:
    with rs.release_server(tmp_path) as running:
        yield running


@pytest.fixture
def make(
    qtbot: QtBot,
    server: rs.Server,
    complete_schema: dict[str, Any],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Callable[..., MainWindow]:
    """Make the window of the program as one installed with pip, with settings of the test."""
    file = str(tmp_path / "settings.ini")
    for module in (updates, main_window, old_versions):
        monkeypatch.setattr(
            module, "QSettings", lambda: QSettings(file, QSettings.Format.IniFormat)
        )
    monkeypatch.setattr(updates, "omphys_source", lambda: server.source)
    monkeypatch.setattr(
        updates.installation, "look", lambda: Installed(Way.PIP, tmp_path, PACKAGES)
    )
    monkeypatch.delenv(updates.OFF_VARIABLE, raising=False)

    monkeypatch.setattr(old_versions, "__version__", "1.4.0")

    def made(opened_before: int = 1) -> MainWindow:
        updates.QSettings().setValue(updates.OPENED_KEY, opened_before)
        window = MainWindow(
            schema=complete_schema,
            live_validation=False,
            render_3d=False,
            engine_settings=EngineSettings(
                use_engine_file=False,
                mode="docker",
                docker_image="ghcr.io/janioanselmo/omphys:1.4.0",
            ),
        )
        qtbot.addWidget(window)
        window.confirm_discard = lambda: True  # type: ignore[method-assign]
        window.show_start()
        window.show()
        return window

    return made


def press(window: MainWindow, text: str) -> None:
    found = [b for b in window.update_bar.findChildren(QPushButton) if not b.isHidden()]
    next(b for b in found if b.text() == text).click()


def offered(qtbot: QtBot, window: MainWindow) -> None:
    """Ask in the menu and wait for the bar with the new version."""
    window.updates._running = "1.4.0"
    window.updates.check_now()
    qtbot.waitUntil(lambda: "1.5.0" in window.update_bar.message.text(), timeout=20_000)


# ------------------------------------------------------------------ its turn at the start
def test_the_question_waits_for_the_older_versions(
    qtbot: QtBot, make: Callable[..., MainWindow], server: rs.Server
) -> None:
    window = make()
    does = Actions(lambda **_: (OLD,), Removal)
    offer_at_start(window, window.engine_settings, does, window.updates.start)
    qtbot.waitUntil(lambda: bool(window.findChildren(OldVersionsDialog)))
    qtbot.wait(100)
    (dialog,) = window.findChildren(OldVersionsDialog)
    assert dialog.isVisible() and window.update_bar.isHidden()
    dialog.close_button.click()
    qtbot.waitUntil(window.update_bar.isVisible)
    assert window.update_bar.asking and not dialog.isVisible()
    assert QApplication.activeModalWidget() is None and not server.requests


def test_without_older_versions_it_asks_at_once_and_never_after_the_window_closed(
    qtbot: QtBot, make: Callable[..., MainWindow]
) -> None:
    does = Actions(lambda **_: (), Removal)
    closed = make()
    closed.close()
    offer_at_start(closed, closed.engine_settings, does, closed.updates.start)
    qtbot.wait(200)
    assert not updates._stored(updates.ASKED_KEY)  # nobody would have seen it
    window = make()
    offer_at_start(window, window.engine_settings, does, window.updates.start)
    qtbot.waitUntil(lambda: window.update_bar.asking)


def test_the_program_starts_them_in_this_order(monkeypatch: pytest.MonkeyPatch) -> None:
    done: list[str] = []

    class Window:
        engine_settings = EngineSettings()

        class updates:  # noqa: N801 (the name of the attribute)
            start = staticmethod(lambda: done.append("notice"))

        class updating:  # noqa: N801 (the name of the attribute)
            @staticmethod
            def start(then: Callable[[], None]) -> None:
                done.append("update left")
                then()

        class engine_setup:  # noqa: N801 (the name of the attribute)
            @staticmethod
            def start(then: Callable[[], None]) -> None:
                done.append("engine")
                then()

        def show_start(self) -> None:
            done.append("page")

        def show(self) -> None:
            done.append("window")

    class Copies:
        def __init__(self, window: object, _folder: object) -> None:
            assert isinstance(window, Window)

        def start(self) -> None:
            done.append("models not saved")

    class Studies(Copies):
        def start(self) -> None:
            done.append("studies not saved")

    class Program:
        exec = staticmethod(lambda: 0)

    def offer(_window: object, _settings: object, *, then: Callable[[], None]) -> None:
        done.append("older versions")
        then()

    monkeypatch.setattr(main_window, "MainWindow", Window)
    monkeypatch.setattr(main_window, "application", Program)
    monkeypatch.setattr(recovery, "Recovery", Copies)
    monkeypatch.setattr(recovery, "StudyRecovery", Studies)
    monkeypatch.setattr(old_versions, "offer_at_start", offer)
    assert app.main([]) == 0
    first = ["page", "window", "studies not saved", "models not saved"]
    assert done == [*first, "update left", "engine", "older versions", "notice"]


# ------------------------------------------------------------------ the menu, the keyboard
def test_the_menu_help(qtbot: QtBot, make: Callable[..., MainWindow], server: rs.Server) -> None:
    window = make()
    help_menu = window.updates._bar.window().menuBar().actions()[-1].menu()
    help_menu.aboutToShow.emit()
    named = {action.text().replace("&", ""): action for action in help_menu.actions()}
    texts = [text for text in named if text]
    assert texts[0] == "Guide in the browser"
    assert texts[1] == "Check for updates"
    assert ("Remove older versions..." in texts) is old_versions.AVAILABLE
    assert texts[-1] == "About Omphys"
    assert window.preferences().daily_box.isEnabled() and not server.requests
    window.updates._running = "1.4.0"
    named["Check for updates"].trigger()
    qtbot.waitUntil(lambda: "1.5.0" in window.update_bar.message.text(), timeout=20_000)
    labels = [w.text() for w in window.update_bar.findChildren(type(window.update_bar.message))]
    assert "docker pull ghcr.io/janioanselmo/omphys:1.5.0" in labels  # the engine of the window


def test_the_tab_key_goes_through_the_bar(qtbot: QtBot, make: Callable[..., MainWindow]) -> None:
    window = make()
    window.leave_start()
    offered(qtbot, window)
    qtbot.wait(50)
    assert not nameless(window)
    walked = tab_walk(qtbot, window)
    assert not unreached(window, walked)
    inside = [w.text() for w in walked if window.update_bar.isAncestorOf(w)]  # type: ignore[attr-defined]
    assert inside == ["What is new", "Later", "Skip this version", "Copy", "Copy"]
    places = [n for n, w in enumerate(walked) if window.update_bar.isAncestorOf(w)]
    assert places[-1] - places[0] == len(places) - 1  # one after another
    back = tab_walk(qtbot, window, Qt.Key.Key_Backtab)
    assert set(back) == set(walked)
    press(window, "Later")
    assert QApplication.focusWidget() is not None or not window.isActiveWindow()


# ------------------------------------------------------------------ small screens, in Portuguese
@pytest.fixture
def portuguese(monkeypatch: pytest.MonkeyPatch, qapp: QApplication) -> Iterator[None]:
    translator = qt_language.Translator(qapp)
    language.use("pt_BR")
    qapp.installTranslator(translator)
    yield
    qapp.removeTranslator(translator)
    language.use(language.ENGLISH)


class _Screen:
    def __init__(self, scaling: float) -> None:
        self._area = QRect(0, 0, round(1366 / scaling), round((768 - 48) / scaling))

    def availableGeometry(self) -> QRect:  # noqa: N802 (Qt's name)
        return self._area


@pytest.mark.parametrize("scaling", [1.0, 1.25, 1.5])
@pytest.mark.usefixtures("portuguese")
def test_the_bar_fits_a_1366_by_768_screen_in_portuguese(
    qtbot: QtBot,
    make: Callable[..., MainWindow],
    server: rs.Server,
    monkeypatch: pytest.MonkeyPatch,
    scaling: float,
) -> None:
    screen = _Screen(scaling)
    monkeypatch.setattr(MainWindow, "screen", lambda _self: screen)
    server.serve(rs.list_of(corrects_results=True))
    window = make()
    area = screen.availableGeometry()

    def fits() -> bool:
        qtbot.wait(50)
        size = (window.width(), window.height())
        assert window._pages.height() >= 100  # the work can still be seen, and scrolled
        assert size[0] <= area.width() and size[1] <= area.height()
        bar = window.update_bar
        assert bar.height() >= bar.heightForWidth(bar.width())
        return True

    window.updates.start()
    bar = window.update_bar
    assert bar.asking and "no máximo uma vez por dia?" in bar.message.text()
    assert fits()
    press(window, "Não")
    offered(qtbot, window)
    assert "O Omphys 1.5.0 está disponível. Você tem o 1.4.0." in bar.message.text()
    assert "resultados errados" in bar.message.text()
    assert fits()
    press(window, "Depois")
    assert bar.isHidden()
