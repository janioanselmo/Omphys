"""The button *Update* and the exchange of windows (ADR 0074, part 5), in a PC made in a folder."""

from __future__ import annotations

import json
import threading
from collections.abc import Callable, Iterator
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QObject, QSettings, Qt, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QMessageBox, QPushButton
from pytestqt.qtbot import QtBot

# The FEM environments do not have it.
pytest.importorskip("cryptography")

from omphys_gui.model import language
from omphys_gui.model.run import EngineSettings
from omphys_gui.qt import main_window, old_versions, updates, updating
from omphys_gui.qt.main_window import MainWindow
from omphys_gui.qt.updating import Program, Updating
from omphys_gui.update import install_files, install_record, notice
from omphys_gui.update import old_versions as old
from omphys_gui.update.install import Opened, Outcome, Problem, Result
from omphys_gui.update.installed import Installed, Way
from omphys_gui.update.old_versions import Engine, Interface, Kept, Removal

from .. import release_server as rs
from ..update_world import NEW, NEW_ENGINE, OLD, World

BRING = install_files._bring
MODEL = "schema_version: 1\nname: plate\n"


class Pc(World):
    """The PC, which keeps what each new window was given and can hold a step."""

    def __init__(self, root: Path) -> None:
        super().__init__(root)
        self.given: list[tuple[str, ...]] = []
        self.arguments: Callable[[], Any] = tuple
        self.go_on = threading.Event()
        self.go_on.set()
        self.held = threading.Event()

    def open_interface(self, folder: Path) -> Opened:
        self.given.append(tuple(self.arguments()))
        return super().open_interface(folder)

    def try_interface(self, folder: Path) -> Any:
        self.held.set()
        assert self.go_on.wait(30)
        return super().try_interface(folder)

    def program(self, version: str) -> Program:
        def outside(closing: threading.Event, arguments: Callable[[], Any]) -> Pc:
            self.closing, self.arguments = closing, arguments
            return self

        running = Interface(version, self.folder(version))
        return Program(running, self.place, outside, lambda *_: self.offer())


@pytest.fixture
def pc(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Pc]:
    made = Pc(tmp_path / "pc")
    made.make()
    monkeypatch.setattr(install_files, "_bring", made.bring)
    monkeypatch.setattr(old, "_registered", lambda: True)
    yield made
    made.go_on.set()


Make = Callable[..., MainWindow]


@pytest.fixture
def make(
    qtbot: QtBot,
    pc: Pc,
    complete_schema: dict[str, Any],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[Make]:
    """Make the window of a version installed in the PC."""
    file = str(tmp_path / "settings.ini")
    for module in (updates, main_window, old_versions):
        monkeypatch.setattr(
            module, "QSettings", lambda: QSettings(file, QSettings.Format.IniFormat)
        )
    monkeypatch.delenv(updates.OFF_VARIABLE, raising=False)
    here = Installed(Way.INSTALLER, tmp_path)
    monkeypatch.setattr(updates.installation, "look", lambda: here)
    made_ones = []

    def made(version: str = OLD) -> MainWindow:
        monkeypatch.setattr(main_window, "this_program", lambda: pc.program(version))
        window = MainWindow(
            schema=complete_schema,
            live_validation=False,
            render_3d=False,
            engine_settings=EngineSettings(),
        )
        window.updates._running = version
        monkeypatch.setattr(window, "confirm_abort", lambda: True)
        qtbot.addWidget(window, before_close_func=_forget_changes)
        window.show()
        made_ones.append(window)
        return window

    yield made
    pc.go_on.set()
    for window in made_ones:
        window.updating.stop()


def _forget_changes(window: MainWindow) -> None:
    window.confirm_discard = lambda: True  # type: ignore[method-assign]


def buttons(window: MainWindow) -> list[str]:
    found = window.update_bar.findChildren(QPushButton)
    return [b.text() for b in found if not b.isHidden()]


def press(window: MainWindow, text: str) -> None:
    found = window.update_bar.findChildren(QPushButton)
    next(b for b in found if not b.isHidden() and b.text() == text).click()


def told(window: MainWindow) -> str:
    return (
        ""
        if window.update_bar.isHidden()
        else window.update_bar.message.text().replace("\u200b", "")
    )


def settle(qtbot: QtBot, window: MainWindow) -> None:
    qtbot.waitUntil(lambda: not window.updating.working, timeout=20_000)


def usable(window: MainWindow) -> bool:
    parts = (window._pages, window.menuBar(), window.tree_dock)
    return window.isVisible() and all(part.isEnabled() for part in parts)


def saved_model(window: MainWindow, folder: Path) -> Path:
    path = folder / "açúcar e sal.yaml"
    path.write_text(MODEL, encoding="utf-8")
    assert window.open_file(path)
    return path


def change(window: MainWindow) -> None:
    window._document.set_value(("name",), "changed")
    assert window.unsaved


# ------------------------------------------------------------------ all goes well
def test_from_the_notice_to_the_new_window(
    qtbot: QtBot, make: Make, pc: Pc, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with rs.release_server(tmp_path) as server:
        monkeypatch.setattr(updates, "omphys_source", lambda: server.source)
        window = make()
        path = saved_model(window, tmp_path)
        window.updates.check_now()
        qtbot.waitUntil(lambda: "Update" in buttons(window), timeout=20_000)
    assert buttons(window) == ["Update", "What is new", "Later", "Skip this version"]
    assert "Install the new version" not in told(window)
    press(window, "Update")
    assert "Cancel" in buttons(window) and usable(window)
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=20_000)
    assert pc.given == [(str(path),)]
    assert pc.engine_in_use() == NEW_ENGINE

    turn: list[str] = []
    new = make(NEW)
    new.updating.start(lambda: turn.append("the rest"))
    qtbot.waitUntil(lambda: "updated to 1.5.0" in told(new), timeout=20_000)
    assert pc.state() == (["omphys-gui-1.5.0"], [NEW_ENGINE, "Ubuntu-24.04"], NEW_ENGINE)
    assert str(pc.place.documents) in told(new)  # where the files of the user went
    assert turn == []  # one message at a time
    press(new, "Close")
    assert turn == ["the rest"] and not told(new)


def test_the_files_come_from_whom_the_list_was_trusted_from(
    qtbot: QtBot, make: Make, pc: Pc, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(install_files, "_bring", BRING)
    offer = pc.offer()
    assert offer.engine is not None
    with rs.release_server(tmp_path) as server:
        for file in (offer.interface, offer.engine):
            server.answers[f"/{file.name}"] = pc.server / file.name
        here = server.source.address.removesuffix(rs.LIST)
        offer = replace(
            offer,
            interface=replace(offer.interface, url=f"{here}/{offer.interface.name}"),
            engine=replace(offer.engine, url=f"{here}/{offer.engine.name}"),
        )
        window = make()
        window.updating.begin(offer)  # the system does not know this server
        settle(qtbot, window)
        assert "download failed" in told(window) and "install engine" not in pc.calls
        window.updating.begin(offer, server.source.tls)
        qtbot.waitUntil(lambda: not window.isVisible(), timeout=20_000)
    assert pc.engine_in_use() == NEW_ENGINE


def test_without_an_update_to_end_the_rest_has_its_turn_at_once(make: Make) -> None:
    turn: list[str] = []
    window = make()
    window.updating.start(lambda: turn.append("the rest"))
    assert turn == ["the rest"] and not window.updating.working


# ------------------------------------------------------------------ the work of the user
def test_changes_are_saved_before_the_new_window_opens(
    qtbot: QtBot, make: Make, pc: Pc, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = make()
    path = saved_model(window, tmp_path)
    change(window)
    answers = [QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Save]
    monkeypatch.setattr(window, "ask_to_save", lambda _name: answers.pop(0))
    window.updating.begin(pc.offer())
    qtbot.waitUntil(lambda: "changes to save" in told(window), timeout=20_000)
    press(window, "Save and open")  # and the user thinks better of it
    qtbot.wait(700)
    assert pc.given == [] and usable(window) and "changes to save" in told(window)
    press(window, "Save and open")
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=20_000)
    assert pc.given == [(str(path),)] and answers == []
    assert "changed" in path.read_text(encoding="utf-8")


def test_changes_given_up_are_asked_about_once(
    qtbot: QtBot, make: Make, pc: Pc, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = make()
    path = saved_model(window, tmp_path)
    change(window)
    answers = [QMessageBox.StandardButton.Discard]
    monkeypatch.setattr(window, "ask_to_save", lambda _name: answers.pop(0))
    window.updating.begin(pc.offer())
    qtbot.waitUntil(lambda: "Save and open" in buttons(window), timeout=20_000)
    press(window, "Save and open")
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=20_000)
    assert path.read_text(encoding="utf-8") == MODEL


def test_saving_in_the_window_is_enough(qtbot: QtBot, make: Make, pc: Pc, tmp_path: Path) -> None:
    window = make()
    saved_model(window, tmp_path)
    change(window)
    window.updating.begin(pc.offer())
    qtbot.waitUntil(lambda: "Save and open" in buttons(window), timeout=20_000)
    assert window.save()
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=20_000)


def test_a_run_refuses_the_update_or_makes_it_wait(qtbot: QtBot, make: Make, pc: Pc) -> None:
    window = make()
    window._run_active = True
    window.updating.begin(pc.offer())
    settle(qtbot, window)
    assert "A model is running" in told(window) and pc.calls == []
    window._run_active = False
    pc.go_on.clear()
    press(window, "Try again")
    qtbot.waitUntil(pc.held.is_set, timeout=20_000)
    window._run_active = True  # begun while it installed
    pc.go_on.set()
    qtbot.waitUntil(lambda: "when the run ends" in told(window), timeout=20_000)
    qtbot.wait(700)
    assert pc.given == [] and usable(window)
    window._run_active = False
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=20_000)


def test_while_the_new_window_opens_nothing_changes_here(
    qtbot: QtBot, make: Make, pc: Pc, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = make()
    saved_model(window, tmp_path)
    saves: list[int] = []
    asked = QAction("probe", window)
    asked.setShortcut("Ctrl+J")
    asked.triggered.connect(lambda: saves.append(1))
    window.addAction(asked)
    off = next(a for a in window.findChildren(QAction) if not a.isEnabled())
    with qtbot.waitActive(window):
        window.activateWindow()
    qtbot.keyClick(window, Qt.Key.Key_J, Qt.KeyboardModifier.ControlModifier)
    assert saves == [1]
    pc.window_works = False
    window.updating.begin(pc.offer())
    qtbot.waitUntil(lambda: "This window closes" in told(window), timeout=20_000)
    assert not usable(window) and window.update_bar.isEnabled()
    qtbot.keyClick(window, Qt.Key.Key_J, Qt.KeyboardModifier.ControlModifier)
    assert saves == [1]
    press(window, "Cancel")
    settle(qtbot, window)
    assert usable(window) and asked.isEnabled() and not off.isEnabled()
    assert pc.windows[0].ended and pc.engine_in_use() == "Omphys"
    assert "cancelled" in told(window) and "as it was" in told(window)


# ------------------------------------------------------------------ what goes wrong
@pytest.mark.parametrize(
    ("fault", "words"),
    [
        ({"engine_code": 1}, "engine could not be installed"),
        ({"solves": False}, "did not solve"),
        ({"interface_code": 2}, "interface could not be installed"),
        ({"trial_code": 1}, "does not work here"),
        ({"window_works": False, "window_code": 1}, "did not open"),
        ({"wsl_lists": False}, "Windows did not answer"),
        ({"is_installing": True}, "Another update or installation"),
        ({"cancel_during": "download"}, "cancelled"),
    ],
)
def test_after_a_failure_this_version_goes_on(
    qtbot: QtBot, make: Make, pc: Pc, tmp_path: Path, fault: dict[str, Any], words: str
) -> None:
    window = make()
    pc.cancel = window.updating._cancel
    saved_model(window, tmp_path)
    for name, value in fault.items():
        setattr(pc, name, value)
    window.updating.begin(pc.offer())
    settle(qtbot, window)
    assert words in told(window) and buttons(window) == ["Try again", "Close"]
    assert usable(window) and pc.state()[2] == "Omphys"
    assert not list(pc.place.updates.glob("update-*.json"))
    change(window)
    assert window.save()


@pytest.mark.parametrize("which", ["en", "es", "pt_BR"])
def test_each_problem_has_its_words(make: Make, which: str) -> None:
    window = make()
    language.use(which)
    try:
        said = {window.updating._why(problem).format("3 MB") for problem in Problem}
    finally:
        language.use(language.ENGLISH)
    assert len(said) == len(Problem) and all("{" not in text for text in said)


def test_an_error_of_ours_does_not_leave_the_bar_waiting(
    qtbot: QtBot, make: Make, pc: Pc, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_: object, **__: object) -> Outcome:
        raise ValueError("a bug")

    monkeypatch.setattr(updating, "install", broken)
    window = make()
    window.updating.begin(pc.offer())
    settle(qtbot, window)
    assert usable(window) and buttons(window) == ["Close"]
    assert "a bug" in window.log.toPlainText()


def test_an_update_of_another_window_is_not_disturbed(qtbot: QtBot, make: Make, pc: Pc) -> None:
    window = make()
    with install_record.only_one(pc.place.updates) as mine:
        assert mine
        window.updating.begin(pc.offer())
        settle(qtbot, window)
    assert "Another update" in told(window) and pc.calls == []


# ------------------------------------------------------------------ closing in the middle
def test_the_next_start_goes_on_after_the_program_closed(
    qtbot: QtBot, make: Make, pc: Pc, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = make()
    order: list[str] = []
    for name in ("closing", "cancel"):
        event = getattr(window.updating, f"_{name}")
        done = event.set
        monkeypatch.setattr(
            event, "set", lambda name=name, done=done: (order.append(name), done())
        )
    pc.go_on.clear()
    window.updating.begin(pc.offer())
    qtbot.waitUntil(pc.held.is_set, timeout=20_000)
    threading.Timer(0.3, pc.go_on.set).start()
    window.close()
    window.updating.stop()  # what the end of the program does
    assert order[:2] == ["closing", "cancel"]
    assert list(pc.place.updates.glob("update-*.json"))  # nothing was undone in a hurry
    pc.check("closed")

    turn: list[str] = []
    again = make()
    again.updating.start(lambda: turn.append("the rest"))
    qtbot.waitUntil(lambda: "was undone" in told(again), timeout=20_000)
    assert pc.state() == (["omphys-gui-1.4.0"], ["Omphys", "Ubuntu-24.04"], "Omphys")
    assert turn == []
    press(again, "Close")
    assert turn == ["the rest"]


# ------------------------------------------------------------------ the start
INTERFACE, ENGINE = Interface(OLD, Path("C:/omphys-gui-1.4.0")), Engine("Omphys", OLD)


def left_by(pc: Pc) -> None:
    """Leave the record of an update of this PC."""
    record = install_record.Record(NEW, install_record.Phase.CLEAN, OLD, str(pc.folder(OLD)))
    install_record.write(pc.place.updates, record)


@pytest.mark.parametrize(
    ("outcome", "record_stays", "words", "shown"),
    [
        (Outcome(Result.DONE), False, "updated to 1.5.0", ["Close"]),
        (
            Outcome(Result.OLD_KEPT, removals=(Removal(INTERFACE, Kept.IN_USE),)),
            False,
            "Remove older versions, in the menu Help",
            ["Close"],
        ),
        (
            Outcome(Result.OLD_ENGINE_KEPT, Problem.ENGINE_DOES_NOT_WORK),
            False,
            "engine of before stays",
            ["Close"],
        ),
        (Outcome(Result.UNDONE), False, "was undone", ["Close"]),
        (Outcome(Result.LATER, Problem.WSL), True, "not finished yet", ["Close"]),
        (
            Outcome(Result.LATER, removals=(Removal(ENGINE, Kept.IN_USE, "omphys run"),)),
            True,
            "in use: close it first (omphys run)",
            ["Close"],
        ),
        (Outcome(Result.NOTHING, Problem.OTHER_RECORD), True, "Another version", ["Close"]),
        (
            Outcome(Result.OPEN_NEW, folder=Path()),
            True,
            "this is an older version",
            ["Open Omphys 1.5.0", "Close"],
        ),
        (
            Outcome(Result.OPEN_OLD, folder=Path()),
            True,
            "Go back to Omphys 1.4.0",
            ["Open Omphys 1.4.0", "Close"],
        ),
        (Outcome(Result.LATER, Problem.BUSY), True, "", []),
        (Outcome(Result.NOTHING), False, "", []),
    ],
)
def test_what_each_end_says_at_the_start(
    qtbot: QtBot,
    make: Make,
    pc: Pc,
    monkeypatch: pytest.MonkeyPatch,
    outcome: Outcome,
    record_stays: bool,
    words: str,
    shown: list[str],
) -> None:
    def resumed(*_: object, **__: object) -> Outcome:
        if not record_stays:
            install_record.forget(pc.place.updates)
        return outcome

    left_by(pc)
    monkeypatch.setattr(updating, "resume", resumed)
    turn: list[str] = []
    window = make()
    window.updating.start(lambda: turn.append("the rest"))
    qtbot.waitUntil(lambda: window.updating._thread is not None)
    settle(qtbot, window)
    assert words in told(window) and buttons(window) == shown
    if shown:
        assert turn == []
        press(window, "Close")
    assert turn == ([] if record_stays else ["the rest"])  # it waits for the update to end


def test_an_older_version_that_stays_for_good_is_told_once(
    qtbot: QtBot, make: Make, pc: Pc, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert pc.install().result is Result.OPENED
    monkeypatch.setattr(old, "interface_in_use", lambda _: True)
    monkeypatch.setattr(updating, "HANDOVER", 0.3)
    said = []
    for _ in range(4):
        turn: list[str] = []
        window = make(NEW)
        window.updating.start(partial(turn.append, "the rest"))
        qtbot.waitUntil(lambda: bool(turn or "Close" in buttons(window)), timeout=20_000)  # noqa: B023
        said.append(told(window))
        if said[-1]:
            press(window, "Close")
        assert turn == (["the rest"] if len(said) > 2 else [])
    assert ["not finished yet" in text for text in said] == [True, True, False, False]
    assert "could not be removed" in said[2] and said[3] == ""
    # Nor does the question of the start offer it: only the menu.
    assert str(pc.folder(OLD)) in old_versions._kept()


def test_an_older_window_gives_place_to_the_new_one(
    qtbot: QtBot, make: Make, pc: Pc, tmp_path: Path
) -> None:
    assert pc.install().result is Result.OPENED
    window = make()
    path = saved_model(window, tmp_path)
    window.updating.start(lambda: None)
    qtbot.waitUntil(lambda: "Open Omphys 1.5.0" in buttons(window), timeout=20_000)
    press(window, "Open Omphys 1.5.0")
    assert not window.isVisible() and pc.given[1:] == [(str(path),)]


def test_it_says_that_it_works_only_with_its_forms(
    qtbot: QtBot, make: Make, pc: Pc, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Loader(QObject):
        loaded, failed = Signal(object), Signal(str)

        def start(self) -> None:
            """Take its time."""

    left_by(pc)
    monkeypatch.setattr(main_window, "SchemaLoader", Loader)
    monkeypatch.setattr(main_window, "this_program", lambda: pc.program(NEW))
    said: list[object] = []
    monkeypatch.setattr(install_record, "say_it_works", lambda *_: said.append(1))
    turn: list[str] = []
    for signal, value, times in (("failed", "no module", 0), ("loaded", {}, 1)):
        window = MainWindow(
            live_validation=False, render_3d=False, engine_settings=EngineSettings()
        )
        qtbot.addWidget(window)
        window.show()
        window.updating.start(lambda: turn.append("the rest"))
        qtbot.wait(50)
        assert said == []
        getattr(window._loader, signal).emit(value)
        qtbot.wait(50)
        settle(qtbot, window)
        assert len(said) == times
        window.updating.stop()


def test_no_check_and_no_removal_by_hand_while_it_works(qtbot: QtBot, make: Make, pc: Pc) -> None:
    window = make()
    pc.go_on.clear()
    window.updating.begin(pc.offer())
    before = told(window)
    window.updates.check_now()
    assert told(window) == before and not window.updates._looking
    help_menu = window.menuBar().actions()[-1].menu()
    help_menu.aboutToShow.emit()  # type: ignore[attr-defined]
    named = {a.text().replace("&", ""): a for a in help_menu.actions()}  # type: ignore[attr-defined]
    assert not named["Check for updates"].isEnabled()
    if old_versions.AVAILABLE:
        assert not named["Remove older versions..."].isEnabled()
    window.updating.cancel()
    pc.go_on.set()
    settle(qtbot, window)
    help_menu.aboutToShow.emit()  # type: ignore[attr-defined]
    assert named["Check for updates"].isEnabled()


# ------------------------------------------------------------------ button or commands
RELEASE = notice._read_list(rs.list_of(), "omphys")


@pytest.mark.parametrize(
    ("engine", "ours", "settings", "expected"),
    [
        ("Omphys", (Engine("Omphys", OLD),), {}, "both"),
        (NEW_ENGINE, (Engine(NEW_ENGINE, NEW),), {}, "interface"),
        ("Ubuntu-24.04", (Engine("Omphys", OLD),), {}, "commands"),
        (None, (), {}, "interface"),
        ("docker", (), {}, "commands"),
        ("damaged", (), {}, "commands"),
        ("Omphys", (Engine("Omphys", OLD),), {"use_engine_file": False}, "commands"),
        ("Omphys", None, {}, "both"),  # the update will say that WSL does not answer
    ],
)
def test_the_button_only_for_an_engine_of_ours(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    engine: str | None,
    ours: tuple[Engine, ...] | None,
    settings: dict[str, bool],
    expected: str,
) -> None:
    file = tmp_path / "engine.json"
    content = {"schema_version": 1, "version": OLD, "omphys": "omphys", "gmsh": "gmsh"}
    if engine == "docker":
        content |= {"mode": "docker", "docker_image": "mine"}
    elif engine != "damaged":
        content |= {"mode": "wsl", "wsl_distribution": engine or ""}
    if engine is not None:
        file.write_text(json.dumps(content), encoding="utf-8")
    read = updating.engine_file.read
    monkeypatch.setattr(updating.engine_file, "read", lambda: read(file))

    def engines(*_: object) -> tuple[Engine, ...]:
        if ours is None:
            raise OSError("no answer")
        return ours

    monkeypatch.setattr(old, "engines", engines)
    offer = updating.offered(tmp_path, RELEASE, EngineSettings(**settings))
    got = "commands" if offer is None else "both" if offer.engine else "interface"
    assert got == expected


def test_no_button_where_it_could_not_install(tmp_path: Path) -> None:
    assert updating.offered(tmp_path / "missing", RELEASE, EngineSettings()) is None


def test_no_button_without_our_installer(make: Make, pc: Pc) -> None:
    assert updating.this_program() is None  # these tests do not run in an installed Omphys
    window = make()
    without = Updating(window, window.update_bar, None)
    assert without.offered(RELEASE) is None
    without.begin(pc.offer())
    assert not without.working


def test_a_size_is_never_nothing() -> None:
    assert [updating.size_text(n) for n in (1, 362_000_000, 1_400_000_000)] == [
        "1 MB",
        "362 MB",
        "1.4 GB",
    ]
