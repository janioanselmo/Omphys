"""The folders of the runs of a model: the latest, the one before and the one going on."""

from __future__ import annotations

import json
import os
import shutil
import time
from collections import namedtuple
from pathlib import Path
from typing import Any

import pytest

from omphys_gui.model import run_folders
from omphys_gui.model.run_folders import (
    ABANDONED_S,
    RECORD,
    NotKept,
    RunFolders,
    Running,
    State,
    read_manifest,
    read_record,
    same_calculation,
)

Usage = namedtuple("Usage", "total used free")


def manifest(folder: Path, number: int, height: str, **more: Any) -> dict[str, Any]:
    where = f"/mnt/f/work/results/{folder.name}"
    return {
        "omphys_version": "1.7.0",
        "model": {
            "name": "fin",
            "file": "/mnt/f/work/fin.yaml",
            "content": {"name": "fin", "geometry": {"size": height}, **more},
        },
        "started": f"2026-12-31T10:{number:02}:00.5+00:00",
        "finished": f"2026-12-31T10:{number:02}:30.5+00:00",
        "fields": [{"name": "temperature", "files": [f"{where}/heat.pvd"], "min": 1.5}],
        "files": [f"{where}/heat.pvd", f"{where}/heat.vtu", f"{where}/heat.bp"],
    }


def write_run(folder: Path, number: int, height: str = "25 mm", **more: Any) -> None:
    """Write what the engine does: the fields, a folder of them, and the manifest last."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "heat.pvd").write_text(f"run {number}", encoding="utf-8")
    (folder / "heat.vtu").write_text(f"run {number}" * 100, encoding="utf-8")
    (folder / "heat.bp").mkdir(exist_ok=True)
    (folder / "heat.bp" / "data.0").write_text(f"run {number}", encoding="utf-8")
    data = manifest(folder, number, height, **more)
    (folder / "manifest.json").write_text(json.dumps(data), encoding="utf-8")


def which(folder: Path) -> str:
    return (folder / "heat.pvd").read_text(encoding="utf-8")


@pytest.fixture
def folders(tmp_path: Path) -> RunFolders:
    return RunFolders(tmp_path / "work", "fin", tmp_path / "locks", tries=2, pause=0.01)


def begin(folders: RunFolders, text: str = "") -> Running:
    begun = folders.begin(text)
    assert isinstance(begun, Running)
    return begun


def run(folders: RunFolders, number: int, height: str = "25 mm", **more: Any) -> Path:
    begun = begin(folders, f"size: {height}")
    write_run(begun.folder, number, height, **more)
    return folders.finish(begun)


def names(folders: RunFolders) -> set[str]:
    return {item.name for item in folders.results.iterdir()}


def no_locks_left(folders: RunFolders) -> bool:
    return not list(folders._locks.iterdir())


def test_a_new_run_takes_the_place_and_the_one_before_is_kept(folders: RunFolders) -> None:
    assert run(folders, 1) == folders.now
    assert names(folders) == {"fin"} and folders.previous() is None
    assert run(folders, 2, "40 mm") == folders.now
    assert which(folders.now) == "run 2"
    before = folders.previous()
    assert before == folders.results / "fin_previous" and which(before) == "run 1"
    assert (before / "heat.bp" / "data.0").read_text(encoding="utf-8") == "run 1"
    record = read_record(before)
    assert record is not None and record.text == "size: 25 mm"
    run(folders, 3, "50 mm")
    assert names(folders) == {"fin", "fin_previous"}  # one, not all of them
    assert [which(folders.now), which(folders.results / "fin_previous")] == ["run 3", "run 2"]
    assert no_locks_left(folders)


def test_the_manifests_name_the_files_where_they_are(folders: RunFolders) -> None:
    run(folders, 1)
    run(folders, 2, "40 mm")
    for name in ("fin", "fin_previous"):
        data = read_manifest(folders.results / name)
        assert data is not None
        assert data["files"][0] == f"/mnt/f/work/results/{name}/heat.pvd"
        assert data["fields"][0]["files"] == [f"/mnt/f/work/results/{name}/heat.pvd"]
        assert data["fields"][0]["min"] == 1.5
        assert data["model"]["file"] == "/mnt/f/work/fin.yaml"


def test_a_run_that_failed_leaves_the_others(folders: RunFolders) -> None:
    run(folders, 1)
    run(folders, 2, "40 mm")
    begun = begin(folders)
    (begun.folder / "heat.pvd").write_text("half", encoding="utf-8")
    folders.discard(begun)
    assert names(folders) == {"fin", "fin_previous"} and which(folders.now) == "run 2"
    assert folders.previous() is not None and no_locks_left(folders)


@pytest.mark.parametrize("section", ["probes", "output", "views", "verification", "description"])
def test_the_same_calculation_again_keeps_the_pair(folders: RunFolders, section: str) -> None:
    run(folders, 1)
    run(folders, 2, "40 mm")
    run(folders, 3, "40 mm", **{section: {"new": 1}})
    assert which(folders.now) == "run 3"
    before = folders.previous()
    assert before is not None and which(before) == "run 1"
    assert names(folders) == {"fin", "fin_previous"}


def test_what_makes_two_runs_the_same() -> None:
    one = manifest(Path("fin"), 1, "25 mm")
    assert same_calculation(one, manifest(Path("fin"), 2, "25 mm"))
    assert not same_calculation(one, manifest(Path("fin"), 2, "26 mm"))
    assert not same_calculation(one, {**one, "omphys_version": "1.8.0"})
    for entry in (
        {"geometry": {"sha256": "b"}},
        {"geometry": {"files": [{"sha256": "b"}]}},
        {"library_materials": {"steel": {"sha256": "b"}}},
        {"coupling_data": {"gas": {"sha256": "b"}}},
    ):
        assert not same_calculation(one, {**one, **entry})
    old = {**one, "model": {"name": "fin"}}  # before the manifest kept the model
    assert not same_calculation(old, old)


def test_the_files_of_the_user_pass_to_the_latest_run(folders: RunFolders) -> None:
    run(folders, 1)
    (folders.now / "report.html").write_text("mine", encoding="utf-8")
    (folders.now / "point_000").mkdir()
    (folders.now / "point_000" / "manifest.json").write_text("{}", encoding="utf-8")
    run(folders, 2, "40 mm")
    for number in (3, 4):  # the same calculation, and another
        run(folders, number, f"{37 + number} mm")
        assert (folders.now / "report.html").read_text(encoding="utf-8") == "mine"
        assert (folders.now / "point_000" / "manifest.json").is_file()
    assert not (folders.results / "fin_previous" / "report.html").exists()


def test_a_folder_of_the_user_with_the_name_is_kept(folders: RunFolders) -> None:
    for name in ("fin_previous", "fin_running", "fin_replaced"):
        write_run(folders.results / name, 50)
    run(folders, 1)
    run(folders, 2, "40 mm")
    run(folders, 3, "50 mm")
    for name in ("fin_previous", "fin_running", "fin_replaced"):
        assert which(folders.results / name) == "run 50"
    assert folders.previous() == folders.results / "fin_previous_2"
    assert len(names(folders)) == 5


def test_a_model_run_by_the_command_line_over_a_kept_run_is_not_removed(
    folders: RunFolders,
) -> None:
    run(folders, 1)
    run(folders, 2, "40 mm")
    write_run(folders.results / "fin_previous", 60)  # a model called fin_previous
    assert folders.previous() is None
    run(folders, 3, "50 mm")
    assert which(folders.results / "fin_previous") == "run 60"


def test_a_note_in_the_run_before_is_not_removed(folders: RunFolders) -> None:
    run(folders, 1)
    run(folders, 2, "40 mm")
    note = folders.results / "fin_previous" / "note.txt"
    note.write_text("mine", encoding="utf-8")
    run(folders, 3, "50 mm")
    assert note.read_text(encoding="utf-8") == "mine"
    before = folders.previous()
    assert before is not None and which(before) == "run 2"


def test_after_a_run_by_the_command_line_the_kept_one_is_not_that_before(
    folders: RunFolders,
) -> None:
    run(folders, 1)
    run(folders, 2, "40 mm")
    write_run(folders.now, 3, "50 mm")
    assert folders.previous() is None
    run(folders, 4, "60 mm")
    before = folders.previous()
    assert before is not None and which(before) == "run 3"
    record = read_record(before)
    assert record is not None and record.text == ""  # that of run 2 is not its text


def test_fields_without_a_manifest_are_not_a_run_before(folders: RunFolders) -> None:
    folders.now.mkdir(parents=True)
    (folders.now / "heat.pvd").write_text("half", encoding="utf-8")
    run(folders, 1)
    assert names(folders) == {"fin"} and which(folders.now) == "run 1"


def test_a_manifest_that_names_other_folders_removes_nothing_there(folders: RunFolders) -> None:
    outside = folders.results.parent / "precious.txt"
    run(folders, 1)
    outside.write_text("mine", encoding="utf-8")
    data = read_manifest(folders.now)
    assert data is not None
    data["files"] += ["..", "results/..", "../../precious.txt", "", "."]
    (folders.now / "manifest.json").write_text(json.dumps(data), encoding="utf-8")
    run(folders, 2, "40 mm")
    run(folders, 3, "50 mm")
    assert outside.read_text(encoding="utf-8") == "mine" and which(folders.now) == "run 3"


# ----------------------------------------------------------------------- folders in use


def test_a_folder_in_use_loses_nothing(
    folders: RunFolders, monkeypatch: pytest.MonkeyPatch
) -> None:
    run(folders, 1)
    run(folders, 2, "40 mm")
    rename = Path.rename

    def in_use(self: Path, target: Path) -> Path:
        if self == folders.now:
            raise PermissionError(13, "in use")
        return rename(self, target)

    monkeypatch.setattr(Path, "rename", in_use)
    where = run(folders, 3, "50 mm")
    assert where == folders.results / "fin_running" and which(where) == "run 3"
    assert which(folders.now) == "run 2" and folders.before(where) == folders.now
    before = folders.previous()
    assert before is not None and which(before) == "run 1"
    again = run(folders, 4, "60 mm")  # still in use: only the newest waits
    assert which(again) == "run 4" and names(folders) == {"fin", "fin_previous", again.name}
    monkeypatch.undo()
    assert folders.left_over() and folders.recover()
    assert which(folders.now) == "run 4"
    before = folders.previous()
    assert before is not None and which(before) == "run 2"
    assert names(folders) == {"fin", "fin_previous"} and not folders.recover()


def test_the_new_run_that_cannot_move_puts_the_latest_back(
    folders: RunFolders, monkeypatch: pytest.MonkeyPatch
) -> None:
    run(folders, 1)
    rename = Path.rename

    def in_use(self: Path, target: Path) -> Path:
        if self.name == "fin_running":
            raise PermissionError(13, "in use")
        return rename(self, target)

    monkeypatch.setattr(Path, "rename", in_use)
    where = run(folders, 2, "40 mm")
    assert which(where) == "run 2" and which(folders.now) == "run 1"
    assert names(folders) == {"fin", "fin_running"}
    record = read_record(folders.now)
    assert record is not None and record.state is State.NOW and record.text == "size: 25 mm"


@pytest.mark.skipif(os.name != "nt", reason="only Windows keeps the name of a folder in use")
def test_an_open_file_keeps_the_folder_on_windows(folders: RunFolders) -> None:
    run(folders, 1)
    with (folders.now / "heat.vtu").open("rb"):
        where = run(folders, 2, "40 mm")
        assert where.name == "fin_running" and which(folders.now) == "run 1"
    assert folders.recover() and which(folders.now) == "run 2"


class Crash(BaseException):
    """The window ends here."""


@pytest.mark.parametrize("height", ["40 mm", "25 mm"])
def test_a_crash_between_any_two_steps_is_ended_later(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, height: str
) -> None:
    """Stop at each write, rename and removal: the good results are whole, and then in place."""
    steps = 0
    limit = 0

    def step() -> None:
        nonlocal steps
        steps += 1
        if steps == limit:
            raise Crash

    rename, unlink, write = Path.rename, Path.unlink, run_folders.write_whole

    def renames(self: Path, target: Path) -> Path:
        step()
        return rename(self, target)

    def unlinks(self: Path, missing_ok: bool = False) -> None:
        if "locks" not in self.parts and "~omphys" not in self.name:
            step()
        unlink(self, missing_ok=missing_ok)

    def writes(path: Path, content: bytes) -> None:
        step()
        write(path, content)

    for limit in range(1, 200):
        folders = RunFolders(tmp_path / str(limit), "fin", tmp_path / "locks", tries=2, pause=0)
        run(folders, 1, "10 mm")
        run(folders, 2)
        (folders.now / "report.html").write_text("mine", encoding="utf-8")
        begun = begin(folders)
        write_run(begun.folder, 3, height)
        steps = 0
        with monkeypatch.context() as patched:
            patched.setattr(Path, "rename", renames)
            patched.setattr(Path, "unlink", unlinks)
            patched.setattr(run_folders, "write_whole", writes)
            try:
                folders.finish(begun)
                break  # it has no more steps
            except Crash:
                pass
        begun.slot.lock.close()  # as the system does
        whole = {which(f) for f in folders.results.iterdir() if (f / "heat.pvd").is_file()}
        assert "run 3" in whole and ("run 2" in whole or height == "25 mm")
        folders.recover()
        assert which(folders.now) == "run 3", limit
        assert (folders.now / "report.html").is_file(), limit
        before = folders.previous()
        assert before is not None, limit
        assert which(before) == ("run 2" if height == "40 mm" else "run 1"), limit
        assert len(names(folders)) == 2, limit
    assert limit > 10


# ----------------------------------------------------------------------- windows, left runs


def test_two_windows_with_the_same_model(folders: RunFolders, tmp_path: Path) -> None:
    other = RunFolders(tmp_path / "work", "fin", tmp_path / "locks", tries=2, pause=0.01)
    run(folders, 1)
    one, two = begin(folders), begin(other)
    assert [one.folder.name, two.folder.name] == ["fin_running", "fin_running_2"]
    write_run(two.folder, 3, "50 mm")
    assert not other.recover() and one.folder.is_dir()  # that of the first is going on
    other.finish(two)
    write_run(one.folder, 2, "40 mm")
    folders.finish(one)
    before = other.previous()
    assert before is not None and [which(other.now), which(before)] == ["run 2", "run 3"]
    assert names(folders) == {"fin", "fin_previous"} and no_locks_left(folders)


def test_a_run_whose_window_crashed(folders: RunFolders) -> None:
    run(folders, 1)
    begun = begin(folders)
    (begun.folder / "heat.pvd").write_text("half", encoding="utf-8")
    begun.slot.lock.close()
    assert not folders.recover() and begun.folder.is_dir()  # its engine may go on
    write_run(begun.folder, 2, "40 mm")  # and end
    assert folders.recover() and which(folders.now) == "run 2"
    left = begin(folders)
    left.slot.lock.close()
    long_ago = time.time() - ABANDONED_S - 60
    for item in (left.folder / RECORD, left.folder):
        os.utime(item, (long_ago, long_ago))
    folders.recover()
    assert names(folders) == {"fin", "fin_previous"}


def test_a_left_run_does_not_replace_a_newer_one(folders: RunFolders) -> None:
    run(folders, 1)
    begun = begin(folders)
    write_run(begun.folder, 2, "40 mm")
    begun.slot.lock.close()
    write_run(folders.now, 3, "50 mm")
    assert not folders.recover() and which(folders.now) == "run 3"
    assert names(folders) == {"fin"}


# ----------------------------------------------------------------------- where it is not kept


def test_the_one_before_goes_when_there_is_no_room(
    folders: RunFolders, monkeypatch: pytest.MonkeyPatch
) -> None:
    run(folders, 1)
    run(folders, 2, "40 mm")
    size = run_folders._size(folders.now)
    free = [size + size // 2]
    monkeypatch.setattr(shutil, "disk_usage", lambda _p: Usage(0, 0, free[0]))
    begun = begin(folders)
    folders.recover()
    assert names(folders) == {"fin", "fin_running"}
    write_run(begun.folder, 3, "50 mm")
    folders.finish(begun)
    before = folders.previous()
    assert before is not None and which(before) == "run 2"
    free[0] = size // 2
    assert folders.begin("") is NotKept.NO_ROOM
    folders.recover()
    assert names(folders) == {"fin"} and which(folders.now) == "run 3"


def test_a_link_to_another_folder_stays(folders: RunFolders, tmp_path: Path) -> None:
    other = tmp_path / "other disk"
    write_run(other, 1)
    folders.results.mkdir(parents=True)
    try:
        folders.now.symlink_to(other, target_is_directory=True)
    except OSError:
        pytest.skip("links are not allowed here")
    assert folders.begin("") is NotKept.LINK
    assert which(other) == "run 1"


def test_a_folder_that_cannot_be_made(folders: RunFolders) -> None:
    folders.results.parent.mkdir(parents=True)
    folders.results.write_text("a file", encoding="utf-8")
    assert folders.begin("") is NotKept.CANNOT


def test_a_damaged_record_is_not_ours(folders: RunFolders) -> None:
    run(folders, 1)
    run(folders, 2, "40 mm")
    (folders.results / "fin_previous" / RECORD).write_text("{", encoding="utf-8")
    assert folders.previous() is None
    run(folders, 3, "50 mm")
    assert which(folders.results / "fin_previous") == "run 1"  # not known: not removed


@pytest.mark.parametrize("name", ["../outside", "..", "a/b", "a\\b", "C:x", ""])
def test_a_name_that_the_engine_refuses_makes_no_folder(name: str, tmp_path: Path) -> None:
    base = tmp_path / "work" / "model"
    base.mkdir(parents=True)
    assert RunFolders(base, name, tmp_path / "locks").begin("text") is NotKept.CANNOT
    assert sorted(item.name for item in tmp_path.rglob("*")) == ["model", "work"]
