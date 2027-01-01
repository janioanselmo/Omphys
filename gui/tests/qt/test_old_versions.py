"""The dialog that offers to remove older versions: a question first, an account at the end."""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QWidget
from pytestqt.qtbot import QtBot

from omphys_gui.model.run import EngineSettings
from omphys_gui.qt import old_versions
from omphys_gui.qt.old_versions import KEPT_KEY, Actions, OldVersionsDialog, offer_at_start
from omphys_gui.update.old_versions import Answer, Engine, Interface, Kept, Removal

FOUND = (Interface("1.4.0", Path("C:/omphys-gui-1.4.0")), Engine("Omphys", "1.4.0"))


def _all(without: frozenset[str] = frozenset()) -> tuple[Interface | Engine, ...]:
    return tuple(part for part in FOUND if old_versions._key(part) not in without)


@pytest.fixture(autouse=True)
def _own_settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    file = str(tmp_path / "settings.ini")
    monkeypatch.setattr(
        old_versions, "QSettings", lambda: QSettings(file, QSettings.Format.IniFormat)
    )
    # Whatever the version of this source is, which may be a candidate.
    monkeypatch.setattr(old_versions, "__version__", "1.7.0")


def test_it_removes_what_is_ticked_and_says_what_happened(qtbot: QtBot) -> None:
    removed: list[object] = []

    def remove(part: Interface | Engine) -> Removal:
        removed.append(part)
        if isinstance(part, Engine):
            return Removal(part, Kept.IN_USE, "omphys run")
        return Removal(part, copies=Path("C:/Documentos/Omphys/from-1.4.0"))

    dialog = OldVersionsDialog(Actions(_all, remove))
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
        Actions(_all, lambda part: (removed.append(part), Removal(part))[1])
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
    does = Actions(_all, Removal)

    def dialogs() -> list[OldVersionsDialog]:
        return [d for d in window.findChildren(OldVersionsDialog) if d.isVisible()]

    offer_at_start(window, EngineSettings(), does)
    qtbot.waitUntil(lambda: len(dialogs()) == 1)
    dialogs()[0].close_button.click()  # not now
    assert "Omphys" in str(old_versions.QSettings().value(KEPT_KEY)).split("\n")
    offer_at_start(window, EngineSettings(), does)
    qtbot.wait(300)
    assert dialogs() == []


def test_a_candidate_offers_nothing_and_its_release_does(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Neither the interface nor the engine; what the candidate did not ask is not "kept"."""
    window = QWidget()
    qtbot.addWidget(window)
    looked: list[str] = []
    said: list[str] = []

    def find(**_: object) -> tuple[Interface | Engine, ...]:
        looked.append(old_versions.__version__)
        return FOUND

    does = Actions(find, Removal)
    monkeypatch.setattr(old_versions, "__version__", "2.0.0rc1")
    offer_at_start(window, EngineSettings(), does, lambda: said.append("now"))
    assert said == ["now"]
    qtbot.wait(200)
    assert not looked and not window.findChildren(OldVersionsDialog)
    assert old_versions._kept() == set()

    monkeypatch.setattr(old_versions, "__version__", "2.0.0")
    offer_at_start(window, EngineSettings(), does)
    qtbot.waitUntil(lambda: bool(window.findChildren(OldVersionsDialog)))
    assert looked == ["2.0.0"]
    assert window.findChildren(OldVersionsDialog)[0].list.count() == 2


def test_the_menu_of_a_candidate_still_finds_the_older_versions(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    final = Interface("1.7.0", Path("C:/omphys-gui-1.7.0"))
    monkeypatch.setattr(old_versions, "__version__", "2.0.0rc1")
    monkeypatch.setattr(old_versions.old, "interfaces", lambda: (final,))
    monkeypatch.setattr(old_versions.old, "old_engines", lambda *_: (Engine("Omphys", "1.7.0"),))
    window = QWidget()
    qtbot.addWidget(window)
    dialog = old_versions.show(window, EngineSettings())
    qtbot.waitUntil(lambda: dialog.list.count() == 2)
    assert "1.7.0" in dialog.list.item(0).text()


@pytest.mark.parametrize("found", [(), FOUND, OSError("no registry")])
def test_what_else_there_is_to_say_waits_for_the_offer(qtbot: QtBot, found: object) -> None:
    said: list[str] = []

    def find(**_: object) -> tuple[Interface | Engine, ...]:
        if isinstance(found, OSError):
            raise found
        return found  # type: ignore[return-value]

    window = QWidget()
    qtbot.addWidget(window)
    window.show()
    offer_at_start(window, EngineSettings(), Actions(find, Removal), lambda: said.append("now"))
    if found == FOUND:
        qtbot.waitUntil(lambda: bool(window.findChildren(OldVersionsDialog)))
        qtbot.wait(100)
        assert not said
        window.findChildren(OldVersionsDialog)[0].close_button.click()
    qtbot.waitUntil(lambda: said == ["now"])


def test_the_offer_does_not_hold_the_window(qtbot: QtBot) -> None:
    """Windows disables a window under a modal dialog: nothing would close the program."""
    window = QWidget()
    qtbot.addWidget(window)
    window.show()
    offer_at_start(window, EngineSettings(), Actions(_all, Removal))
    qtbot.waitUntil(lambda: bool(window.findChildren(OldVersionsDialog)))
    dialog = window.findChildren(OldVersionsDialog)[0]
    assert dialog.isVisible() and not dialog.isModal()
    assert window.close() and not window.isVisible()


def test_at_the_start_an_engine_kept_before_is_not_started(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls: list[Sequence[str]] = []

    def wsl(arguments: Sequence[str], stop: object = None) -> Answer:
        calls.append(arguments)
        listed = list(arguments) == ["--list", "--quiet"]
        return Answer(0, ("Omphys", "Omphys-1.5.0") if listed else ("ours=1", "version=1.4.0"))

    current = SimpleNamespace(wsl_distribution="Omphys-1.5.0", version="1.5.0")
    monkeypatch.setattr(old_versions.engine_file, "read", lambda: current)
    monkeypatch.setattr(old_versions.old, "run_wsl", wsl)
    monkeypatch.setattr(old_versions.old, "interfaces", lambda: ())
    monkeypatch.setattr(old_versions.old, "record_folder", lambda: tmp_path)
    old_versions.QSettings().setValue(KEPT_KEY, "Omphys")
    does = old_versions.actions(EngineSettings())
    ended: list[object] = []

    def find(**given: frozenset[str]) -> tuple[Interface | Engine, ...]:
        found = does.find(**given)
        ended.append(found)
        return found

    window = QWidget()
    qtbot.addWidget(window)
    offer_at_start(window, EngineSettings(), Actions(find, Removal))
    qtbot.waitUntil(lambda: bool(ended))
    assert ended == [()]
    assert calls and all(list(call) == ["--list", "--quiet"] for call in calls)
    # The Help menu still looks for all.
    assert does.find() == (Engine("Omphys", "1.4.0"),)


CLOSING = """
import sys
from pathlib import Path
from types import SimpleNamespace

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QWidget

from omphys_gui.model.run import EngineSettings
from omphys_gui.qt import old_versions
from omphys_gui.update import old_versions as old

folder = Path(sys.argv[1])
old.WSL = (sys.executable, str(folder / "wsl.py"))
old.record_folder = lambda: folder / "records"
old_versions.QStandardPaths = SimpleNamespace(
    writableLocation=lambda _: str(folder / "Documentos"),
    StandardLocation=SimpleNamespace(DocumentsLocation=None),
)
app = QApplication([])
window = QWidget()
window.show()
dialog = old_versions.OldVersionsDialog(old_versions.actions(EngineSettings()), window)
dialog.list_parts((old.Engine("Omphys", "1.4.0"), old.Engine("Omphys-1.4.1", "1.4.1")))
dialog.show()
dialog.remove_ticked()


def close() -> None:
    if (folder / "copying").exists():
        assert list((folder / "Documentos/Omphys").iterdir())
        print("closing", flush=True)
        timer.stop()
        window.close()


timer = QTimer()
timer.timeout.connect(close)
timer.start(100)
sys.exit(app.exec())
"""

HALF = """
import base64, re, sys, time
from pathlib import Path

here = Path(__file__).parent
code = re.search(r"echo (\\S+) ", sys.argv[-1])
head = base64.b64decode(code[1]).decode().splitlines() if code else []
action = head[1].removeprefix("action=") if head else " ".join(sys.argv[1:])
with (here / "calls").open("a") as calls:
    calls.write(action + "\\n")
if action == "files":
    print("files=2", "bytes=8", "errors=0", sep="\\n")
if action == "copy":
    place = base64.b64decode(re.search(r"echo (\\S*) ", head[2])[1]).decode()
    Path(f"{place[5]}:{place[6:]}", "a.yaml").write_text("half")
    (here / "copying").touch()
    time.sleep(600)
print("done=1")
"""


@pytest.mark.skipif(sys.platform != "win32", reason="paths of Windows")
def test_the_program_closes_in_the_middle_of_a_copy(tmp_path: Path) -> None:
    """It ends at once, the half copy goes, and no engine is removed: a process of its own."""
    (tmp_path / "app.py").write_text(CLOSING, encoding="utf-8")
    (tmp_path / "wsl.py").write_text(HALF, encoding="utf-8")
    done = subprocess.run(
        [sys.executable, str(tmp_path / "app.py"), str(tmp_path)],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert (done.returncode, done.stdout.strip()) == (0, "closing"), done.stderr
    assert (tmp_path / "calls").read_text().split() == ["busy", "files", "copy"]
    assert list((tmp_path / "Documentos/Omphys").iterdir()) == []


def test_a_program_that_no_installer_made_offers_nothing(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(old_versions.sys, "prefix", str(tmp_path))
    monkeypatch.setattr(old_versions, "actions", lambda _: pytest.fail("it looked"))
    window = QWidget()
    qtbot.addWidget(window)
    said: list[str] = []
    offer_at_start(window, EngineSettings(), then=lambda: said.append("now"))
    assert said == ["now"]
