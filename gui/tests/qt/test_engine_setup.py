"""The button *Install the engine* in the window (ADR 0074), in a PC made in a folder."""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QPushButton
from pytestqt.qtbot import QtBot

# The FEM environments do not have it.
pytest.importorskip("cryptography")

from omphys_gui.model import language
from omphys_gui.model.run import EngineSettings
from omphys_gui.qt import engine_setup, main_window, old_versions, updates
from omphys_gui.qt.engine_setup import ADDRESS, EngineSetup, Setup, reached_by_hand, source_of
from omphys_gui.qt.main_window import MainWindow
from omphys_gui.update.engine_setup import Outcome, Progress, Result, Step, Trouble
from omphys_gui.update.install_files import MARGIN

from .. import release_server as rs
from ..engine_world import NO_WSL, VERSION, Bare
from .test_accessibility import nameless


@pytest.fixture
def pc(tmp_path: Path) -> Iterator[Bare]:
    with rs.release_server(tmp_path) as server:
        yield Bare(tmp_path / "pc", server)


Make = Callable[..., MainWindow]


@pytest.fixture
def make(
    qtbot: QtBot,
    pc: Bare,
    complete_schema: dict[str, Any],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[Make]:
    """Make the window as its installer leaves it in the PC, with settings of the test."""
    file = str(tmp_path / "settings.ini")
    for module in (updates, main_window, old_versions):
        monkeypatch.setattr(
            module, "QSettings", lambda: QSettings(file, QSettings.Format.IniFormat)
        )

    def outside(closing: threading.Event) -> Bare:
        pc.closing = closing
        return pc

    def source(version: str) -> Any:
        assert version == VERSION
        return pc.server.source

    setup = Setup(VERSION, pc.place, outside, source)
    monkeypatch.setattr(main_window, "this_setup", lambda: setup)
    made_ones = []

    def made(settings: EngineSettings | None = None) -> MainWindow:
        window = MainWindow(
            schema=complete_schema,
            live_validation=False,
            render_3d=False,
            engine_settings=settings or EngineSettings(),
        )
        window.confirm_discard = lambda: True  # type: ignore[method-assign]
        qtbot.addWidget(window)
        window.show_start()
        window.show()
        made_ones.append(window)
        return window

    yield made
    for window in made_ones:
        window.engine_setup.stop()


def buttons(window: MainWindow) -> list[str]:
    found = window.update_bar.findChildren(QPushButton)
    return [b.text() for b in found if not b.isHidden()]


def press(window: MainWindow, text: str) -> None:
    found = window.update_bar.findChildren(QPushButton)
    next(b for b in found if not b.isHidden() and b.text() == text).click()


def told(window: MainWindow) -> str:
    bar = window.update_bar
    return "" if bar.isHidden() else bar.message.text().replace("\u200b", "")


def settle(qtbot: QtBot, window: MainWindow) -> None:
    qtbot.waitUntil(lambda: not window.engine_setup.working, timeout=20_000)


def runnable(window: MainWindow, examples: Path) -> None:
    assert window.open_file(examples / "thermal" / "steel_wall" / "model.yaml")


# ------------------------------------------------------------------ all goes well
def test_one_button_from_the_first_opening_to_a_run(
    qtbot: QtBot, make: Make, pc: Bare, examples: Path
) -> None:
    turn: list[str] = []
    window = make()
    window.engine_setup.start(lambda: turn.append("the rest"))
    assert buttons(window) == ["Install the engine", "Later"]
    for said in ("1 GB", "6 GB", "permission", "restart"):
        assert said in told(window)
    assert not pc.calls and not pc.server.requests and not turn  # nothing before the click
    press(window, "Install the engine")
    assert buttons(window) == ["Cancel"] and window._pages.isEnabled()
    settle(qtbot, window)
    assert told(window).startswith("Ready") and buttons(window) == ["Close"]
    press(window, "Close")
    assert turn == ["the rest"] and window.update_bar.isHidden()
    assert window.engine_setup.require() and not window.engine_setup.needed


def test_with_an_engine_nothing_is_said(make: Make, pc: Bare) -> None:
    pc.set_up()
    turn: list[str] = []
    window = make()
    window.engine_setup.start(lambda: turn.append("the rest"))
    assert turn == ["the rest"] and not told(window) and window.engine_setup.require()


def test_a_run_without_an_engine_offers_it_and_saves_nothing(
    qtbot: QtBot, make: Make, examples: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = make()
    runnable(window, examples)
    monkeypatch.setattr(window, "save", lambda: pytest.fail("nothing is to be saved"))
    monkeypatch.setattr(window._runner, "start", lambda *_, **__: pytest.fail("it ran"))
    assert not told(window)
    window.run_action.trigger()
    assert not window.running and "Install the engine" in buttons(window)
    press(window, "Later")
    assert not told(window)
    window.run_action.trigger()
    assert "Install the engine" in buttons(window)


def test_an_engine_that_came_by_another_way_takes_the_offer_away(make: Make, pc: Bare) -> None:
    window = make()
    window.engine_setup.offer()
    pc.set_up()
    assert window.engine_setup.require() and not told(window)


def test_the_mesh_needs_no_engine(
    qtbot: QtBot, make: Make, examples: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[Any] = []
    window = make()
    runnable(window, examples)
    monkeypatch.setattr(window.meshing._task, "request", asked.append)
    window.meshing.see()
    assert len(asked) == 1 and not told(window)


def test_the_menu_run_has_it_while_there_is_no_engine(make: Make, pc: Bare) -> None:
    window = make()
    menu = next(
        action.menu()
        for action in window.menuBar().actions()
        if window.run_action in action.menu().actions()  # type: ignore[union-attr]
    )

    def there() -> bool:
        menu.aboutToShow.emit()  # type: ignore[union-attr]
        entries = [a for a in menu.actions() if a.isVisible()]  # type: ignore[union-attr]
        return any("Install the engine" in a.text().replace("&", "") for a in entries)

    assert there()
    pc.set_up()
    assert not there()


# ------------------------------------------------------------------ the restart, stops
def test_after_the_restart_the_window_offers_to_continue(
    qtbot: QtBot, make: Make, pc: Bare
) -> None:
    pc.pc, pc.wsl_code = NO_WSL, 4
    window = make()
    window.engine_setup.begin()
    settle(qtbot, window)
    assert "restart Windows" in told(window) and buttons(window) == ["Close"]
    window.close()
    pc.restart()
    pc.started = pc.clock  # the window has the clock of the system
    again = make()
    again.engine_setup.start(lambda: None)
    assert buttons(again) == ["Continue", "Later"]
    press(again, "Continue")
    settle(qtbot, again)
    assert told(again).startswith("Ready") and pc.downloads() == 1


def test_cancel_gives_up(qtbot: QtBot, make: Make, pc: Bare) -> None:
    pc.server.drip = 0.001
    window = make()
    window.engine_setup.begin()
    window.engine_setup.cancel()
    settle(qtbot, window)
    assert "cancelled" in told(window) and "engine" not in pc.calls


def test_the_installation_itself_has_no_cancel(make: Make) -> None:
    window = make()
    window.engine_setup._show(Progress(Step.DOWNLOAD, 5 * 10**8, 10**9))
    assert "500 MB of 1.0 GB" in told(window) and buttons(window) == ["Cancel"]
    window.engine_setup._show(Progress(Step.INSTALL))
    assert buttons(window) == []


@pytest.mark.parametrize("trouble", [t for t in Trouble if t not in (Trouble.CLOSING,)])
def test_each_trouble_has_its_sentence_and_a_next_step(make: Make, trouble: Trouble) -> None:
    window = make()
    window.engine_setup._end(Outcome(Result.NOT_YET, trouble, "why", 2 * 10**9))
    assert told(window) and "{" not in told(window)
    if trouble is Trouble.NO_SPACE:
        assert "2.0 GB" in told(window)
    if trouble is not Trouble.CANCELLED:
        assert "Open the guide" in buttons(window)
    assert "why" in window.log.toPlainText()


def test_the_guide_opens_at_its_place(make: Make, monkeypatch: pytest.MonkeyPatch) -> None:
    opened: list[str] = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: opened.append(url.toString()))
    make().engine_setup.open_guide()
    page, place = opened[0].removeprefix("https://janioanselmo.github.io/Omphys/").split("#")
    text = Path(__file__).resolve().parents[3] / "docs" / page.replace(".html", ".md")
    titles = [line.lstrip("# ") for line in text.read_text(encoding="utf-8").splitlines()]
    assert place in [title.lower().replace(" ", "-") for title in titles]


# ------------------------------------------------------------------ when it is not needed
def test_an_engine_set_by_hand_is_respected() -> None:
    assert not reached_by_hand(EngineSettings(use_engine_file=False, processes=4, jobs=2))
    assert reached_by_hand(EngineSettings(mode="docker"))
    assert reached_by_hand(EngineSettings(wsl_distribution="Ubuntu"))


def test_the_box_turned_off_by_the_dialog_does_not_hide_the_new_engine(
    qtbot: QtBot, make: Make
) -> None:
    window = make(EngineSettings(use_engine_file=False))
    assert window.engine_setup.needed
    window.engine_setup.begin()
    settle(qtbot, window)
    assert window.engine_settings.use_engine_file


def test_an_omphys_that_our_installer_did_not_make_has_no_button(make: Make) -> None:
    assert engine_setup.this_setup() is None  # these tests run from a checkout
    window = make()
    setup = EngineSetup(window, window.update_bar, None)
    turn: list[str] = []
    setup.start(lambda: turn.append("the rest"))
    setup.begin()
    assert not setup.needed and setup.require() and not setup.working and turn == ["the rest"]


def test_the_list_is_that_of_the_version_with_the_keys_of_the_updater() -> None:
    source, latest = source_of("1.6.0"), updates.omphys_source()
    assert "/download/v1.6.0/" in source.address and "/latest/" in latest.address
    assert replace(source, address="") == replace(latest, address="")
    assert ADDRESS.rpartition("/")[2] == updates.ADDRESS.rpartition("/")[2]


def test_what_is_said_of_the_size_is_what_the_last_engine_needs() -> None:
    size, installed = 1_000_140_304, 4_014_895_104  # version 1.5.0, from its signed list
    assert round(size / 1e9) == engine_setup.DOWNLOAD_GB
    assert round((size + MARGIN * installed) / 1e9) == engine_setup.DISK_GB


# ------------------------------------------------------------------ one message at a time
def test_the_checks_of_new_versions_wait(qtbot: QtBot, make: Make) -> None:
    window = make()
    window.engine_setup.working = True
    window.engine_setup._show(Progress(Step.INSTALL))
    said = told(window)
    window.updates.check_now()
    window.updates._show(updates.notice.UnreachableError("x"), None)
    assert told(window) == said and not window.engine_setup.require()
    window.engine_setup.working = False


def test_in_portuguese_nothing_is_cut_in_a_small_window(make: Make, qtbot: QtBot) -> None:
    from PySide6.QtWidgets import QApplication

    from omphys_gui.qt.language import Translator

    app = QApplication.instance()
    assert app is not None
    translator = Translator(app)
    language.use("pt_BR")
    app.installTranslator(translator)
    try:
        window = make()
        window.resize(1024, 640)
        window.engine_setup.offer()
        assert buttons(window) == ["Instalar o motor", "Depois"]
        window.engine_setup._end(Outcome(Result.NOT_YET, Trouble.VIRTUALIZATION_OFF))
        qtbot.wait(50)
        message = window.update_bar.message
        assert window.width() <= 1100
        assert message.height() >= message.heightForWidth(message.width())
        assert not nameless(window)
        found = window.update_bar.findChildren(QPushButton)
        shown = [b for b in found if not b.isHidden()]
        assert all(b.focusPolicy() & Qt.FocusPolicy.TabFocus for b in shown)
    finally:
        app.removeTranslator(translator)
        language.use(language.ENGLISH)
