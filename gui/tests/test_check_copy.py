"""The copy of the model that a check of the mesh writes, and those that a crash left."""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

import pytest

from omphys_gui.model.check_copy import CheckCopy

TEXT = "name: wall  # é\n"

KILLED = """
import sys, time
from pathlib import Path
from omphys_gui.model.check_copy import CheckCopy
copy = CheckCopy(Path(sys.argv[1]))
print(copy.write(Path(sys.argv[2]), "name: wall\\n"), flush=True)
time.sleep(600)
"""


@pytest.fixture
def notes(tmp_path: Path) -> Path:
    return tmp_path / "notes"


@pytest.fixture
def model(tmp_path: Path) -> Path:
    folder = tmp_path / "model"
    folder.mkdir()
    return folder


def crashed(notes: Path, model: Path) -> Path:
    """Leave a copy as a window that ended without closing it does."""
    copy = CheckCopy(notes)
    file = copy.write(model, TEXT)
    assert copy._slot is not None
    copy._slot.lock.close()
    return file


def test_a_copy_goes_with_its_note(notes: Path, model: Path) -> None:
    copy = CheckCopy(notes)
    file = copy.write(model, TEXT)
    assert file.parent == model and file.read_bytes() == TEXT.encode()
    copy.remove()
    assert not list(model.iterdir()) and not list(notes.iterdir())
    assert copy.remove_left() == ()


def test_a_killed_window_leaves_a_copy_that_the_next_check_removes(
    notes: Path, model: Path
) -> None:
    arguments = [sys.executable, "-c", KILLED, str(notes), str(model)]
    process = subprocess.Popen(arguments, stdout=subprocess.PIPE, text=True)
    try:
        assert process.stdout is not None
        file = Path(process.stdout.readline().strip())
        assert file.is_file()
        assert CheckCopy(notes).remove_left() == ()  # its window is open
        assert file.is_file()
    finally:
        process.kill()
        process.communicate(timeout=30)
    limit = time.monotonic() + 30
    while not (removed := CheckCopy(notes).remove_left()) and time.monotonic() < limit:
        time.sleep(0.1)  # the system frees the lock a moment later
    assert removed == (file,)
    assert not list(model.iterdir()) and not list(notes.iterdir())


def test_a_file_of_the_user_stays(notes: Path, model: Path) -> None:
    changed = crashed(notes, model)
    changed.write_text("name: mine\n", encoding="utf-8")
    alike = model / "omphys-mesh-check-0123abcd.yaml"  # a name like ours, never written down
    alike.write_text(TEXT, encoding="utf-8")
    assert CheckCopy(notes).remove_left() == ()
    assert changed.is_file() and alike.is_file()
    assert not list(notes.iterdir())  # there is nothing more to look for


def test_another_name_in_a_note_removes_nothing(notes: Path, model: Path) -> None:
    file = crashed(notes, model)
    mine = file.rename(model / "model.yaml")
    [note] = notes.glob("*.json")
    note.write_text(note.read_text().replace(file.name, mine.name), encoding="ascii")
    assert CheckCopy(notes).remove_left() == () and mine.is_file()


def test_a_folder_that_is_not_there_now_is_looked_at_another_time(
    notes: Path, model: Path
) -> None:
    file = crashed(notes, model)
    away = model.rename(model.with_name("away"))
    assert CheckCopy(notes).remove_left() == ()
    away.rename(model)
    assert CheckCopy(notes).remove_left() == (file,)


@pytest.mark.parametrize("text", ["{", "[]", '{"format": 2, "file": "x"}'])
def test_a_note_that_cannot_be_read_stops_nothing(notes: Path, model: Path, text: str) -> None:
    file = crashed(notes, model)
    [note] = notes.glob("*.json")
    note.write_text(text, encoding="ascii")
    assert CheckCopy(notes).remove_left() == () and file.is_file()


def test_a_check_goes_on_where_notes_cannot_be_kept(tmp_path: Path, model: Path) -> None:
    taken = tmp_path / "file"
    taken.write_text("", encoding="ascii")
    copy = CheckCopy(taken)
    assert copy.write(model, TEXT).is_file()
    copy.close()
    assert not list(model.iterdir())
