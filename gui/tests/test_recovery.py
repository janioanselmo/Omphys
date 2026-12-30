"""The copies of models not saved, without a window."""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from omphys_gui.model import recovery
from omphys_gui.model.document import ModelDocument
from omphys_gui.model.recovery import KEPT_DAYS, Copies, OnDisk, Snapshot, mark

SAVED = "name: plate\n"
CHANGED = "name: plate  # a comment: ação\n"


def snapshot(path: Path | None = None, text: str = CHANGED, changed: float = 1e9) -> Snapshot:
    return Snapshot("plate", path, text, mark(SAVED), changed)


def crashed(folder: Path, *snapshots: Snapshot) -> None:
    """Leave copies as windows that crash do: the system frees their locks."""
    for each in snapshots:
        copies = Copies(folder)
        copies.keep(each)
        copies.close(keep=True)


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    return tmp_path / "unsaved"


@pytest.fixture
def file(tmp_path: Path) -> Path:
    path = tmp_path / "plate.yaml"
    path.write_text(SAVED, encoding="utf-8", newline="")
    return path


def files(folder: Path) -> list[Path]:
    return sorted(folder.iterdir())


def test_a_copy_left_comes_back_changed_and_not_saved(folder: Path, file: Path) -> None:
    crashed(folder, snapshot(file))
    (left,) = Copies(folder).left()
    assert left.snapshot == snapshot(file) and left.on_disk is OnDisk.SAME
    document = left.document()
    assert (document.text, document.path, document.modified) == (CHANGED, file, True)
    assert file.read_text(encoding="utf-8") == SAVED


def test_a_model_never_saved_comes_back_too(folder: Path) -> None:
    crashed(folder, snapshot())
    (left,) = Copies(folder).left()
    document = left.document()
    assert left.on_disk is OnDisk.NO_FILE
    assert document.path is None and document.modified and not document.untouched


def test_the_file_changed_or_gone_is_told(folder: Path, file: Path) -> None:
    crashed(folder, snapshot(file))
    file.write_text("name: another\n", encoding="utf-8", newline="")
    copies = Copies(folder)
    (left,) = copies.left()
    assert left.on_disk is OnDisk.CHANGED and left.document().modified
    copies.close()
    file.unlink()
    (left,) = Copies(folder).left()
    assert left.on_disk is OnDisk.GONE
    assert left.document().path == file and left.document().modified


def test_a_copy_of_what_was_saved_is_not_offered(folder: Path, file: Path) -> None:
    crashed(folder, snapshot(file))
    file.write_text(CHANGED, encoding="utf-8", newline="")  # saved, and then the crash
    assert Copies(folder).left() == ()
    assert files(folder) == []


def test_the_copy_of_a_window_that_is_open_is_not_offered(folder: Path) -> None:
    one, other = Copies(folder), Copies(folder)
    one.keep(snapshot())
    assert other.left() == () and one.left() == ()
    one.close(keep=True)
    assert len(other.left()) == 1
    assert Copies(folder).left() == ()  # while the other offers it
    other.close()
    assert len(Copies(folder).left()) == 1  # nobody answered


def test_the_newest_is_first(folder: Path) -> None:
    crashed(folder, snapshot(changed=1.0), snapshot(changed=3.0), snapshot(changed=2.0))
    assert [each.snapshot.changed for each in Copies(folder).left()] == [3.0, 2.0, 1.0]


def test_nothing_stays_after_a_save_or_a_close(folder: Path) -> None:
    copies = Copies(folder)
    copies.forget()
    copies.keep(snapshot())
    copies.forget()
    assert not list(folder.glob("*.json"))
    copies.keep(snapshot())
    copies.close()
    assert files(folder) == []


def test_a_discarded_copy_is_removed(folder: Path) -> None:
    crashed(folder, snapshot())
    copies = Copies(folder)
    (left,) = copies.left()
    copies.discard(left)
    copies.discard(left)
    assert files(folder) == []


def test_an_old_copy_goes_only_after_it_was_offered(folder: Path) -> None:
    crashed(folder, snapshot(changed=1.0))
    before = time.time() - (KEPT_DAYS + 1) * 86400
    for each in files(folder):
        os.utime(each, (before, before))
    copies = Copies(folder)
    assert len(copies.left()) == 1  # the user was away
    copies.close()
    (offered,) = folder.glob("*.offered")
    os.utime(offered, (before, before))
    assert Copies(folder).left() == ()
    assert files(folder) == []


@pytest.mark.parametrize("content", ["", "[]", "{", '{"format": 2}'])
def test_a_copy_that_cannot_be_read_waits_and_then_goes(folder: Path, content: str) -> None:
    crashed(folder, snapshot())
    (copy,) = folder.glob("*.json")
    copy.write_text(content, encoding="utf-8")
    assert Copies(folder).left() == () and copy.exists()
    before = time.time() - (KEPT_DAYS + 1) * 86400
    os.utime(copy, (before, before))
    assert Copies(folder).left() == ()
    assert files(folder) == []


def test_a_copy_not_written_leaves_the_one_before(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    copies = Copies(folder)
    copies.keep(snapshot(text="first"))

    def full(*_: object) -> None:
        raise OSError("disk full")

    with monkeypatch.context() as patch:
        patch.setattr(recovery, "write_whole", full)
        with pytest.raises(OSError, match="disk full"):
            copies.keep(snapshot(text="second"))
    copies.close(keep=True)
    (left,) = Copies(folder).left()
    assert left.snapshot.text == "first"


def test_a_recovered_model_is_saved_by_the_user_only(file: Path) -> None:
    document = ModelDocument.recovered(CHANGED, file, SAVED)
    assert document.saved_text == SAVED
    document.save()
    assert file.read_text(encoding="utf-8") == CHANGED and not document.modified
