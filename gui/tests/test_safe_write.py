"""A file of the user is written whole or not at all."""

from __future__ import annotations

import errno
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from omphys_gui.model import safe_write
from omphys_gui.model.document import ModelDocument
from omphys_gui.model.plots import Table, write_table
from omphys_gui.model.safe_write import write_whole

OLD = b"name: old\n" * 1000
NEW = b"name: the new one\n" * 1000

windows = pytest.mark.skipif(sys.platform != "win32", reason="Windows")
posix = pytest.mark.skipif(sys.platform == "win32", reason="not Windows")


@pytest.fixture
def file(tmp_path: Path) -> Path:
    path = tmp_path / "model.yaml"
    path.write_bytes(OLD)
    return path


def names(folder: Path) -> list[str]:
    return sorted(each.name for each in folder.iterdir())


@pytest.fixture
def full_disk(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """Make the disk full after 100 bytes, once."""
    write = os.write
    failures: list[int] = []

    def some(number: int, content: bytes) -> int:
        if failures:
            return write(number, content)
        write(number, bytes(content[:100]))
        failures.append(number)
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(safe_write.os, "write", some)
    return failures


@pytest.fixture
def no_new_files(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make a folder where one may change the files there and not create others."""

    def refused(path: object, *_: object) -> int:
        raise PermissionError(errno.EACCES, "Permission denied", str(path))

    monkeypatch.setattr(safe_write.os, "open", refused)


def test_a_file_is_replaced_and_nothing_else_stays(file: Path) -> None:
    write_whole(file, NEW)
    assert file.read_bytes() == NEW
    write_whole(file.with_name("other.yaml"), OLD)
    assert names(file.parent) == ["model.yaml", "other.yaml"]


def test_a_write_that_fails_half_way_leaves_the_old_file(file: Path, full_disk: list[int]) -> None:
    with pytest.raises(OSError, match="No space left") as raised:
        write_whole(file, NEW)
    assert full_disk
    assert raised.value.filename == str(file)  # not the one beside
    assert file.read_bytes() == OLD
    assert names(file.parent) == ["model.yaml"]


def test_a_new_file_that_fails_half_way_is_not_there(tmp_path: Path, full_disk: list[int]) -> None:
    with pytest.raises(OSError, match="No space left"):
        write_whole(tmp_path / "model.yaml", NEW)
    assert full_disk and names(tmp_path) == []


def test_a_process_killed_half_way_leaves_the_old_file(file: Path) -> None:
    code = """
import os, sys
from omphys_gui.model import safe_write
write = os.write
def half(number, content):
    write(number, bytes(content[: len(content) // 2]))
    os._exit(9)
safe_write.os.write = half
safe_write.write_whole(sys.argv[1], b"new" * 1000)
"""
    ended = subprocess.run([sys.executable, "-c", code, str(file)], timeout=60, check=False)
    assert ended.returncode == 9
    assert file.read_bytes() == OLD


@pytest.mark.usefixtures("no_new_files")
def test_where_no_file_can_be_created_it_is_written_in_place(file: Path) -> None:
    write_whole(file, NEW)
    assert file.read_bytes() == NEW
    write_whole(file, b"short")  # and cut
    assert file.read_bytes() == b"short"


@pytest.mark.usefixtures("no_new_files")
def test_in_place_the_old_content_is_put_back(file: Path, full_disk: list[int]) -> None:
    with pytest.raises(OSError, match="No space left"):
        write_whole(file, NEW)
    assert full_disk and file.read_bytes() == OLD


@pytest.mark.usefixtures("no_new_files")
def test_in_place_a_new_file_that_fails_is_not_there(tmp_path: Path, full_disk: list[int]) -> None:
    with pytest.raises(OSError, match="No space left"):
        write_whole(tmp_path / "model.yaml", NEW)
    assert full_disk and names(tmp_path) == []


def test_a_read_only_file_is_refused(file: Path) -> None:
    if sys.platform != "win32" and os.geteuid() == 0:
        pytest.skip("root writes anything")
    file.chmod(stat.S_IREAD)
    try:
        with pytest.raises(PermissionError):
            write_whole(file, NEW)
        assert file.read_bytes() == OLD
    finally:
        file.chmod(stat.S_IREAD | stat.S_IWRITE)
    assert names(file.parent) == ["model.yaml"]


def test_a_folder_and_a_missing_folder_are_refused(tmp_path: Path) -> None:
    with pytest.raises(OSError):
        write_whole(tmp_path, NEW)
    with pytest.raises(FileNotFoundError):
        write_whole(tmp_path / "none" / "model.yaml", NEW)
    assert names(tmp_path) == []


def test_a_symbolic_link_stays_a_link(file: Path) -> None:
    folder = file.parent / "links"
    folder.mkdir()
    link = folder / "link.yaml"
    try:
        link.symlink_to(Path("..") / file.name)
    except OSError:
        pytest.skip("this user may not make symbolic links")
    write_whole(link, NEW)
    assert link.is_symlink() and file.read_bytes() == NEW
    assert names(folder) == ["link.yaml"] and names(file.parent) == ["links", "model.yaml"]


def test_the_other_names_of_a_file_have_the_new_content(file: Path) -> None:
    other = file.with_name("other.yaml")
    os.link(file, other)
    write_whole(file, NEW)
    assert other.read_bytes() == NEW


def test_a_name_too_long_for_another_beside(tmp_path: Path) -> None:
    folder, name = tmp_path, "m" * 250 + ".yaml"
    if sys.platform == "win32":  # there it is the whole path that is short: 259 characters
        folder, name = tmp_path / ("f" * (250 - len(str(tmp_path)))), "m.yaml"
        folder.mkdir()
    write_whole(folder / name, OLD)
    write_whole(folder / name, NEW)
    assert (folder / name).read_bytes() == NEW and names(folder) == [name]


@posix
def test_the_permissions_stay(file: Path) -> None:
    file.chmod(0o640)
    write_whole(file, NEW)
    assert stat.S_IMODE(file.stat().st_mode) == 0o640


@posix
def test_a_new_file_has_the_usual_permissions(tmp_path: Path) -> None:
    usual = tmp_path / "usual"
    usual.write_bytes(b"")
    write_whole(tmp_path / "new", NEW)
    assert (tmp_path / "new").stat().st_mode == usual.stat().st_mode


@windows
def test_the_access_list_of_windows_stays(file: Path) -> None:
    assert sys.platform == "win32"
    everyone = "*S-1-1-0:(R)"
    subprocess.run(["icacls", str(file), "/grant", everyone], check=True, capture_output=True)
    before = safe_write._access_list(file)
    number = file.stat().st_ino
    write_whole(file, NEW)
    assert file.read_bytes() == NEW
    assert file.stat().st_ino != number  # replaced, not written in place
    assert before is not None and safe_write._access_list(file) == before


@windows
def test_a_file_moved_from_a_folder_with_other_permissions(tmp_path: Path) -> None:
    assert sys.platform == "win32"
    there, here = tmp_path / "there", tmp_path / "here"
    there.mkdir()
    here.mkdir()
    grant = ["icacls", str(there), "/grant", "*S-1-1-0:(OI)(CI)(R)"]
    subprocess.run(grant, check=True, capture_output=True)
    (there / "model.yaml").write_bytes(OLD)
    file = (there / "model.yaml").rename(here / "model.yaml")
    before = safe_write._access_list(file)
    write_whole(file, NEW)
    assert file.read_bytes() == NEW and safe_write._access_list(file) == before


@windows
def test_a_hidden_file_stays_hidden(file: Path) -> None:
    subprocess.run(["attrib", "+h", str(file)], check=True, capture_output=True)
    write_whole(file, NEW)
    assert file.read_bytes() == NEW
    assert file.stat().st_file_attributes & stat.FILE_ATTRIBUTE_HIDDEN


@windows
def test_a_file_open_in_another_program_is_written(
    file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Most programs let others write what they have open, and not replace it."""
    monkeypatch.setattr(safe_write, "_PAUSE", 0.001)
    with file.open("rb"):
        write_whole(file, NEW)
    assert file.read_bytes() == NEW and names(file.parent) == ["model.yaml"]


def test_a_model_is_saved_whole_or_not_at_all(file: Path, full_disk: list[int]) -> None:
    document = ModelDocument.open(file)
    document.set_text(NEW.decode())
    with pytest.raises(OSError, match="No space left"):
        document.save()
    assert full_disk and document.modified and document.text == NEW.decode()
    assert file.read_bytes() == OLD
    document.save()  # there is room again
    assert file.read_bytes() == NEW and not document.modified


def test_a_table_is_exported_whole_or_not_at_all(file: Path, full_disk: list[int]) -> None:
    table = Table("T", ("x [m]", "T [K]"), tuple((i / 7, 300.0) for i in range(100)))
    with pytest.raises(OSError, match="No space left"):
        write_table(table, file)
    assert full_disk and file.read_bytes() == OLD
    write_table(table, file)
    assert file.read_bytes().startswith(b"x [m],T [K]\r\n0.0,300.0\r\n")
