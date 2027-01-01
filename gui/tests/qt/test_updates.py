"""New versions in the window (ADR 0074): when it asks, when it looks and what it tells."""

from __future__ import annotations

import datetime
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QSettings, QUrl
from PySide6.QtGui import QAction, QGuiApplication
from PySide6.QtWidgets import (
    QLabel,
    QMainWindow,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)
from pytestqt.qtbot import QtBot

# The FEM environments do not have it.
pytest.importorskip("cryptography")

from omphys_gui.qt import update_bar, updates
from omphys_gui.qt.update_bar import UpdateBar
from omphys_gui.qt.updates import Updates
from omphys_gui.update import notice
from omphys_gui.update.installed import Installed, Way
from omphys_runner import RunnerConfig

from .. import release_server as rs

DAY = datetime.date(2027, 1, 15)


class Window(QMainWindow):
    """A window as the one of the program: the bar over the work, and a menu *Help*."""

    def __init__(self, make: Callable[[UpdateBar], Updates]) -> None:
        super().__init__()
        self.bar = UpdateBar(self)
        middle = QWidget(self)
        layout = QVBoxLayout(middle)
        layout.addWidget(self.bar)
        layout.addWidget(QPlainTextEdit("work", middle), 1)
        self.setCentralWidget(middle)
        self.updates = make(self.bar)
        self.help = self.menuBar().addMenu("Help")
        self.updates.add_to_menu(self.help)

    @property
    def told(self) -> str:
        """What the bar says, or nothing when it is hidden."""
        if self.bar.isHidden():
            return ""
        labels = [w for w in self.bar.findChildren(QLabel) if not w.isHidden()]
        return "\n".join(label.text().replace("\u200b", "") for label in labels)

    @property
    def buttons(self) -> list[str]:
        return [b.text() for b in self.bar.findChildren(QPushButton) if not b.isHidden()]

    def press(self, text: str) -> None:
        found = [b for b in self.bar.findChildren(QPushButton) if not b.isHidden()]
        next(b for b in found if b.text() == text).click()

    @property
    def menu_actions(self) -> list[QAction]:
        self.help.aboutToShow.emit()
        return self.help.actions()


@pytest.fixture
def today(monkeypatch: pytest.MonkeyPatch) -> list[datetime.date]:
    now = [DAY]
    monkeypatch.setattr(updates, "_today", lambda: now[0])
    return now


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[[], QSettings]:
    """Preferences of the test: those of the user of this computer are never touched."""
    file = str(tmp_path / "settings.ini")

    def made() -> QSettings:
        return QSettings(file, QSettings.Format.IniFormat)

    monkeypatch.setattr(updates, "QSettings", made)
    return made


@pytest.fixture
def server(tmp_path: Path) -> Iterator[rs.Server]:
    with rs.release_server(tmp_path) as running:
        yield running


Open = Callable[..., Window]


@pytest.fixture
def opened(
    qtbot: QtBot, server: rs.Server, settings: object, today: object, tmp_path: Path
) -> Open:
    """Open a window, as the program does each time it starts."""

    def open_window(start: bool = True, **given: Any) -> Window:
        options = {
            "source": server.source,
            "installed": Installed(Way.PIP, tmp_path, ("omphys", "omphys-gui")),
            "running": "1.4.0",
            "environ": {},
            **given,
        }
        window = Window(lambda bar: Updates(bar, **options))
        qtbot.addWidget(window)
        window.show()
        if start:
            window.updates.start()
        return window

    return open_window


def settle(qtbot: QtBot, window: Window) -> None:
    """Wait for a check going on to be told."""
    qtbot.waitUntil(lambda: not window.updates._looking, timeout=20_000)


def say_yes(qtbot: QtBot, opened: Open) -> Window:
    opened()
    window = opened()
    window.press("Yes, check")
    settle(qtbot, window)
    return window


# ------------------------------------------------------------------ the question
def test_the_second_opening_asks_and_nothing_is_sent_before_the_answer(
    qtbot: QtBot, opened: Open, server: rs.Server
) -> None:
    assert not opened().told
    second = opened()
    assert "at most once a day?" in second.told
    assert second.buttons == ["Yes, check", "No"]
    qtbot.wait(100)
    assert not server.requests
    second.press("Yes, check")
    settle(qtbot, second)
    assert len(server.requests) == 2
    assert "Omphys 1.5.0 is available. You have 1.4.0." in second.told


def test_without_an_answer_it_asks_once_more_and_never_again(
    qtbot: QtBot, opened: Open, server: rs.Server
) -> None:
    asked = []
    for _ in range(5):
        window = opened()
        asked.append(window.bar.asking)
        window.close()
    assert asked == [False, True, True, False, False]
    last = opened()
    assert not last.updates.daily and not last.updates.refusal()  # it can still be turned on
    qtbot.wait(100)
    assert not server.requests


@pytest.mark.parametrize("answer", ["Yes, check", "No"])
@pytest.mark.parametrize("time", [1, 2])
def test_an_answer_the_first_or_the_second_time_is_the_last_question(
    qtbot: QtBot, opened: Open, server: rs.Server, answer: str, time: int
) -> None:
    opened()
    for _ in range(time):
        window = opened()
        assert window.bar.asking
    window.press(answer)
    settle(qtbot, window)
    for _ in range(3):
        later = opened()
        assert not later.bar.asking
        settle(qtbot, later)
    assert len(server.requests) == (2 if answer == "Yes, check" else 0)


def test_an_opening_without_the_question_does_not_count(opened: Open, server: rs.Server) -> None:
    opened()
    for _ in range(3):
        opened(source=replace(server.source, keys=()))
        hidden = opened(start=False)  # closed while the older versions were being offered
        hidden.close()
        hidden.updates.start()
        assert not hidden.bar.asking
    assert [opened().bar.asking for _ in range(3)] == [True, True, False]


def test_no_is_kept_and_can_be_changed_later(
    qtbot: QtBot, opened: Open, server: rs.Server
) -> None:
    opened()
    window = opened()
    window.press("No")
    assert not window.told
    later = opened()
    assert not later.updates.daily
    qtbot.wait(100)
    assert not server.requests
    later.updates.choose(True)
    settle(qtbot, later)
    assert "is available" in later.told
    assert window.updates.daily  # the other window sees it
    later.updates.choose(False)
    assert not window.updates.daily


def test_the_preferences_answer_the_question_that_is_waiting(opened: Open) -> None:
    opened()
    window = opened()
    window.updates.choose(True)
    assert not window.bar.asking and "at most once a day?" not in window.told


# ------------------------------------------------------------------ once a day
def test_one_check_a_day_even_if_it_fails_and_with_two_windows(
    qtbot: QtBot, opened: Open, server: rs.Server, today: list[datetime.date]
) -> None:
    server.answers[rs.LIST] = 503
    say_yes(qtbot, opened)
    assert len(server.requests) == 1
    server.serve(rs.list_of())
    settle(qtbot, opened())
    assert len(server.requests) == 1
    today[0] += datetime.timedelta(days=1)
    server.wait = 0.3
    one, two = opened(), opened()
    settle(qtbot, one)
    assert len(server.requests) == 3
    assert "is available" in one.told and not two.told


def test_a_clock_that_goes_back_does_not_stop_the_checks(
    qtbot: QtBot, opened: Open, server: rs.Server, today: list[datetime.date]
) -> None:
    today[0] = datetime.date(2099, 1, 1)
    say_yes(qtbot, opened)
    today[0] = DAY
    settle(qtbot, opened())
    settle(qtbot, opened())
    assert len(server.requests) == 4  # two files, twice


def test_the_window_does_not_wait_for_a_slow_server(
    qtbot: QtBot, opened: Open, server: rs.Server, today: list[datetime.date]
) -> None:
    say_yes(qtbot, opened)
    today[0] += datetime.timedelta(days=1)
    server.wait = 2.0
    window = opened(start=False)
    start = time.monotonic()
    window.updates.start()
    assert time.monotonic() - start < 1.0
    assert not window.told
    settle(qtbot, window)
    assert "is available" in window.told


def test_the_program_closes_while_a_check_is_going_on(tmp_path: Path) -> None:
    """A thread that is waited for at the end would hold the program for as long as the server."""
    code = f"""
import sys, time
sys.path.insert(0, {str(Path(rs.__file__).parent)!r})
from pathlib import Path
import release_server as rs
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication
from omphys_gui.qt import updates
from omphys_gui.qt.update_bar import UpdateBar
from omphys_gui.update.installed import Installed, Way
folder = Path({str(tmp_path)!r})
file = str(folder / "s.ini")
updates.QSettings = lambda: QSettings(file, QSettings.Format.IniFormat)
app = QApplication([])
with rs.release_server(folder) as server:
    server.wait = 60
    bar = UpdateBar()
    look = updates.Updates(
        bar, source=server.source, installed=Installed(Way.PIP, folder), environ={{}}
    )
    look.check_now()
    time.sleep(0.5)
    print("closing", len(server.requests), time.time(), flush=True)
"""
    ended = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=120, check=False
    )
    said = ended.stdout.split()
    assert ended.returncode == 0 and said[:2] == ["closing", "1"], ended.stderr
    assert time.time() - float(said[2]) < 20


# ------------------------------------------------------------------ what is told
def test_only_the_menu_says_why_there_is_no_answer(
    qtbot: QtBot, opened: Open, server: rs.Server, today: list[datetime.date]
) -> None:
    data = rs.list_of()
    cases: list[tuple[Callable[[], object], str]] = [
        (lambda: server.serve(data, rs.signed(data, rs.OTHER_KEY)), "signature is not right"),
        (lambda: server.serve(data.replace(b"1000", b"1001"), rs.signed(data)), "not right"),
        (lambda: server.serve(rs.list_of(format=2)), "cannot be read by this one"),
        (lambda: server.answers.update({rs.LIST: 404}), "has no list of files"),
        (lambda: server.answers.update({rs.LIST: 500}), "did not come (the server answered 500)"),
        (lambda: server.serve(b" " * 1_000_000), "too large"),
    ]
    cases[0][0]()
    assert not say_yes(qtbot, opened).told
    for prepare, words in cases:
        prepare()
        today[0] += datetime.timedelta(days=1)
        window = opened()
        settle(qtbot, window)
        assert not window.told, words
        window.menu_actions[0].trigger()
        assert "Looking for" in window.told
        settle(qtbot, window)
        assert words in window.told and window.buttons == ["Close"]
        window.press("Close")
        assert not window.told


def test_without_a_network_the_check_of_the_day_is_silent(
    qtbot: QtBot, opened: Open, server: rs.Server
) -> None:
    opened()
    window = opened(source=replace(server.source, address="https://127.0.0.1:1/list"))
    window.press("Yes, check")
    settle(qtbot, window)
    assert not window.told
    window.updates.check_now()
    settle(qtbot, window)
    assert "did not come" in window.told


@pytest.mark.parametrize("version", ["1.4.0", "1.3.1"])
def test_the_same_version_or_an_older_one_is_never_offered(
    qtbot: QtBot, opened: Open, server: rs.Server, version: str
) -> None:
    server.serve(rs.list_of(version))
    window = say_yes(qtbot, opened)
    assert not window.told
    window.updates.check_now()
    settle(qtbot, window)
    assert window.told == "You have the latest version, Omphys 1.4.0."


@pytest.mark.parametrize("running", ["1.7.0", "2.0.0rc1"])
def test_a_candidate_is_offered_to_nobody(
    opened: Open, server: rs.Server, qtbot: QtBot, running: str
) -> None:
    """Even if it were published by mistake as the latest version."""
    server.serve(rs.list_of("2.0.0rc2"))
    window = opened(running=running)
    window.updates.check_now()
    settle(qtbot, window)
    assert window.told == f"You have the latest version, Omphys {running}."


@pytest.mark.parametrize("running", ["1.7.0", "2.0.0rc1"])
def test_the_next_major_version_is_offered(
    opened: Open, server: rs.Server, qtbot: QtBot, running: str
) -> None:
    """To who tries its candidate too, whom no 1.x is offered to."""
    server.serve(rs.list_of("2.0.0"))
    window = opened(running=running)
    window.updates.check_now()
    settle(qtbot, window)
    assert "2.0.0" in window.told.replace("2.0.0rc1", "")
    assert "Later" in window.buttons


def test_later_and_skip_this_version(
    qtbot: QtBot, opened: Open, server: rs.Server, today: list[datetime.date]
) -> None:
    window = say_yes(qtbot, opened)
    assert window.buttons[:3] == ["What is new", "Later", "Skip this version"]
    assert "Update" not in window.buttons  # it comes with the part that installs
    window.press("Later")
    assert not window.told

    today[0] += datetime.timedelta(days=1)
    window = opened()
    settle(qtbot, window)
    window.press("Skip this version")
    today[0] += datetime.timedelta(days=1)
    window = opened()
    settle(qtbot, window)
    assert not window.told
    window.updates.check_now()  # who asks is told
    settle(qtbot, window)
    assert "1.5.0 is available" in window.told

    server.serve(rs.list_of("1.5.1", corrects_results=True))
    today[0] += datetime.timedelta(days=1)
    window = opened()
    settle(qtbot, window)
    assert "1.5.1 is available" in window.told
    assert "⚠ Earlier versions gave some wrong results" in window.told


def test_what_is_new_opens_the_notes_of_the_list(
    qtbot: QtBot, opened: Open, monkeypatch: pytest.MonkeyPatch
) -> None:
    visited: list[QUrl] = []
    monkeypatch.setattr(update_bar.QDesktopServices, "openUrl", visited.append)
    window = say_yes(qtbot, opened)
    assert "wrong results" not in window.told
    window.press("What is new")
    assert visited == [QUrl("https://github.com/janioanselmo/Omphys/releases/tag/v1.5.0")]
    assert window.told  # it stays


# ------------------------------------------------------------------ how to update
def test_the_command_is_shown_and_copied(
    qtbot: QtBot, opened: Open, monkeypatch: pytest.MonkeyPatch
) -> None:
    copied: list[str] = []

    class Clipboard:
        setText = staticmethod(copied.append)  # noqa: N815 (Qt's name)

    monkeypatch.setattr(QGuiApplication, "clipboard", Clipboard)
    image = "ghcr.io/janioanselmo/omphys:1.4.0"
    engine = RunnerConfig(mode="docker", docker_image=image)
    window = opened(start=False, engine=lambda: engine)
    window.updates.check_now()
    settle(qtbot, window)
    for button in window.bar.findChildren(QPushButton):
        if button.text() == "Copy" and not button.isHidden():
            button.click()
    assert copied == [
        "python -m pip install --upgrade omphys omphys-gui",
        "docker pull ghcr.io/janioanselmo/omphys:1.5.0",
    ]
    assert all(command in window.told for command in copied)


@pytest.mark.parametrize(
    ("system", "file"),
    [
        ("windows-x86_64", "download/v1.5.0/Omphys-GUI-1.5.0-Windows-x86_64.exe"),
        ("linux-x86_64", "download/v1.5.0/Omphys-1.5.0-Linux-x86_64.sh"),
        ("linux-aarch64", "tag/v1.5.0"),
    ],
)
def test_the_installer_of_this_system(
    qtbot: QtBot,
    opened: Open,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    system: str,
    file: str,
) -> None:
    visited: list[QUrl] = []
    monkeypatch.setattr(update_bar.QDesktopServices, "openUrl", visited.append)
    monkeypatch.setattr(updates.installation, "this_system", lambda: system)
    window = opened(start=False, installed=Installed(Way.INSTALLER, tmp_path))
    window.updates.check_now()
    settle(qtbot, window)
    windows = system.startswith("windows")  # the new version removes this one there
    assert ("it offers to remove this one" in window.told) is windows
    assert (str(tmp_path) in window.told) is not windows
    window.press("Download")
    assert visited[0].toString().endswith(file)


@pytest.mark.parametrize(
    ("way", "mode", "told"),
    [
        (Way.INSTALLER, "wsl", True),
        (Way.INSTALLER, "native", False),  # the installer of Linux and macOS has both
        (Way.PIP, "native", True),
    ],
)
def test_the_engine_is_not_forgotten(
    qtbot: QtBot, opened: Open, tmp_path: Path, way: Way, mode: str, told: bool
) -> None:
    window = opened(
        start=False,
        installed=Installed(way, tmp_path),
        engine=lambda: RunnerConfig(mode=mode),
    )
    window.updates.check_now()
    settle(qtbot, window)
    assert ("Update the engine" in window.told) is told


# ------------------------------------------------------------------ where nothing is looked for
@pytest.mark.parametrize(
    ("given", "words"),
    [
        ({"environ": {"OMPHYS_NO_UPDATE_CHECK": "1"}}, "OMPHYS_NO_UPDATE_CHECK"),
        ({"installed": Installed(Way.SOURCE, Path())}, "source code"),
        ({"source": notice.Source("omphys", "https://127.0.0.1:1/", (), "Omphys")}, "no key"),
    ],
)
def test_no_question_and_no_request_and_the_menu_says_why(
    qtbot: QtBot,
    opened: Open,
    server: rs.Server,
    settings: Callable[[], QSettings],
    given: dict[str, Any],
    words: str,
) -> None:
    settings().setValue(updates.CHECK_KEY, "true")  # even for who had said yes
    for _ in range(3):
        window = opened(**given)
        assert not window.told
    [check] = window.menu_actions
    assert words in window.updates.refusal()  # the box of the preferences is then off
    check.trigger()
    assert words in window.told
    qtbot.wait(100)
    assert not server.requests
    assert not settings().contains(updates.OPENED_KEY)


def test_while_the_package_has_no_key_it_is_silent(
    opened: Open, settings: Callable[[], QSettings], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The state of the keys until the author makes them, as the program itself starts."""
    monkeypatch.setattr(notice, "latest", lambda *_: pytest.fail("it looked for a version"))
    keys = notice.read_keys('{"main": null, "reserve": null}')
    monkeypatch.setattr(notice, "read_keys", lambda _: keys)
    for on in ("", "true"):
        if on:
            settings().setValue(updates.CHECK_KEY, on)
        for _ in range(3):
            window = opened(source=None)
            assert not window.told
    window.menu_actions[0].trigger()
    assert "it has no key" in window.told and window.buttons == ["Close"]


def test_this_version_reads_the_keys_of_the_package() -> None:
    source = updates.omphys_source()
    assert source.address.startswith("https://github.com/janioanselmo/Omphys/releases/latest/")
    assert (source.program, source.agent, source.tls) == ("omphys", "Omphys", None)


# ------------------------------------------------------------------ the bar for everyone
def test_the_bar_has_names_and_takes_no_width_from_the_window(
    qtbot: QtBot, opened: Open, tmp_path: Path
) -> None:
    window = opened(
        start=False,
        installed=Installed(Way.PIP, tmp_path / ("a_long_folder_" * 6), ("omphys-module",) * 14),
    )
    window.resize(860, 500)
    window.updates.check_now()
    settle(qtbot, window)
    qtbot.wait(50)
    assert window.width() == 860
    for button in window.bar.findChildren(QPushButton):
        assert button.accessibleName() or button.text()
    before = window.bar.height()
    window.press("Later")
    assert before < 250 and not window.bar.isVisible()
