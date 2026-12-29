"""The first engine of a PC (ADR 0074, engine button): order, checks and what a stop leaves."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

# The FEM environments do not have it.
pytest.importorskip("cryptography")

from omphys_gui.update import engine_setup, install_files, install_record, this_pc
from omphys_gui.update import install_programs as programs
from omphys_gui.update.engine_setup import NOTE, Result, Script, Step, Trouble, read_note
from omphys_gui.update.install import Place
from omphys_gui.update.install_files import File
from omphys_gui.update.this_pc import Pc

from . import release_server as rs
from .engine_world import ENGINE, GOOD, NO_WSL, VERSION, Bare

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def pc(tmp_path: Path) -> Iterator[Bare]:
    with rs.release_server(tmp_path) as server:
        yield Bare(tmp_path / "pc", server)


def nothing_run(pc: Bare) -> bool:
    return "engine" not in pc.calls and not pc.place.engine_file.exists()


# ------------------------------------------------------------------ all goes well
def test_from_the_click_to_the_engine(pc: Bare) -> None:
    assert pc.set_up().result is Result.READY
    assert pc.calls == ["wsl", "engine"]
    steps = list(dict.fromkeys(each.step for each in pc.steps))
    assert steps == [Step.CHECK, Step.WSL, Step.DOWNLOAD, Step.INSTALL]
    assert pc.steps[-2].done == pc.steps[-2].total == pc.engine.stat().st_size
    assert pc.place.engine_file.is_file()
    assert read_note(pc.place) is None and not pc.kept.exists()  # nothing is left behind


def test_the_permission_is_asked_for_before_the_download(pc: Bare) -> None:
    pc.pc = NO_WSL
    pc.on_step = lambda p: pc.calls.append("download") if p.step is Step.DOWNLOAD else None
    assert pc.set_up().result is Result.READY
    assert pc.calls[0] == "wsl" and pc.calls[1] == "download" and pc.calls[-1] == "engine"
    assert Step.PERMISSION in [each.step for each in pc.steps]


def test_an_older_engine_that_stays_is_no_failure(pc: Bare) -> None:
    pc.engine_code = Script.OLD_KEPT.value
    assert pc.set_up().result is Result.READY


# ------------------------------------------------------------------ the restart
def test_after_the_restart_it_goes_on_with_the_file_it_has(pc: Bare) -> None:
    pc.pc, pc.wsl_code = NO_WSL, Script.RESTART.value
    assert pc.set_up().result is Result.RESTART
    assert pc.kept.is_file() and nothing_run(pc)
    asked = len(pc.server.requests)
    pc.clock += 30
    assert pc.set_up().result is Result.RESTART  # opened again, without the restart
    assert pc.calls == ["wsl"] and len(pc.server.requests) == asked
    pc.restart()
    assert pc.set_up().result is Result.READY
    assert pc.downloads() == 1 and len(pc.server.requests) > asked  # the list is read again


def test_a_file_changed_during_the_restart_is_not_used(pc: Bare) -> None:
    pc.wsl_code = Script.RESTART.value
    pc.set_up()
    pc.kept.write_bytes(b"x" * pc.kept.stat().st_size)
    pc.restart()
    assert pc.set_up().result is Result.READY  # set_up_engine compares the bytes it gets
    assert pc.downloads() == 2


def test_a_restart_that_changes_nothing_is_not_asked_for_again(pc: Bare) -> None:
    pc.wsl_code = pc.wsl_after_restart = Script.RESTART.value
    assert pc.set_up().result is Result.RESTART
    pc.restart()
    outcome = pc.set_up()
    assert (outcome.result, outcome.trouble) == (Result.NOT_YET, Trouble.NO_WSL)
    assert nothing_run(pc)


# ------------------------------------------------------------------ what is trusted
def test_a_list_that_is_not_ours_brings_nothing(pc: Bare) -> None:
    data = pc.server.answers[rs.LIST]
    assert isinstance(data, bytes)
    pc.server.serve(data, rs.signed(data, rs.OTHER_KEY))
    outcome = pc.set_up()
    assert outcome.trouble is Trouble.WRONG_LIST and outcome.detail
    assert pc.calls == [] and pc.downloads() == 0


def test_a_signed_list_of_another_version_is_refused(pc: Bare) -> None:
    """An old list with its good signature must not bring an old engine."""
    pc.publish(listed="1.5.0")
    assert pc.set_up().trouble is Trouble.WRONG_LIST
    assert pc.calls == [] and pc.downloads() == 0


@pytest.mark.parametrize("wrong", [{"sha256": "0" * 64}, {"size": 299_999}])
def test_a_file_that_is_not_the_one_of_the_list_is_deleted(
    pc: Bare, wrong: dict[str, Any]
) -> None:
    pc.publish(**wrong)
    assert pc.set_up().trouble is Trouble.WRONG_FILE
    assert nothing_run(pc) and list(pc.place.downloads.iterdir()) == []


def test_the_file_is_checked_again_just_before_it_is_run(pc: Bare) -> None:
    def change(progress: Any) -> None:
        if progress.step is Step.INSTALL:
            pc.kept.write_bytes(b"x" * pc.kept.stat().st_size)

    pc.on_step = change
    assert pc.set_up().trouble is Trouble.WRONG_FILE
    assert nothing_run(pc) and not pc.kept.exists()


# ------------------------------------------------------------------ what stands in the way
@pytest.mark.parametrize(
    ("this", "trouble"),
    [
        (Pc(build=18363, x64=True, virtualization=True), Trouble.OLD_WINDOWS),
        (Pc(build=22631, x64=False, virtualization=True), Trouble.OTHER_PROCESSOR),
        (Pc(build=22631, x64=True, virtualization=False), Trouble.VIRTUALIZATION_OFF),
    ],
)
def test_the_pc_is_looked_at_before_anything_is_asked_of_the_network(
    pc: Bare, this: Pc, trouble: Trouble
) -> None:
    pc.pc = this
    assert pc.set_up().trouble is trouble
    assert pc.calls == [] and not pc.server.requests and read_note(pc.place) is None


def test_what_cannot_be_read_stops_nobody(pc: Bare) -> None:
    pc.pc = Pc()
    assert pc.set_up().result is Result.READY


def test_the_room_on_the_disk_is_seen_before_the_download(
    pc: Bare, monkeypatch: pytest.MonkeyPatch
) -> None:
    usage = shutil.disk_usage(pc.place.engine_disk)._replace(free=100_000)
    monkeypatch.setattr(install_files.shutil, "disk_usage", lambda _: usage)
    outcome = pc.set_up()
    assert outcome.trouble is Trouble.NO_SPACE
    assert outcome.missing == 300_000 + 3600 - 100_000
    assert pc.calls == [] and pc.downloads() == 0


def test_a_development_version_has_no_engine(pc: Bare) -> None:
    pc.server.answers.clear()
    assert pc.set_up().trouble is Trouble.NOT_PUBLISHED
    pc.publish(system="linux-x86_64")
    assert pc.set_up().trouble is Trouble.NOT_PUBLISHED
    pc.server.answers[rs.LIST] = 500
    assert pc.set_up().trouble is Trouble.NO_LIST
    assert pc.calls == []


@pytest.mark.parametrize(
    ("code", "trouble"),
    [(1, Trouble.NOT_INSTALLED), (2, Trouble.OLD_WINDOWS), (3, Trouble.NO_WSL)],
)
def test_without_wsl_nothing_is_downloaded(pc: Bare, code: int, trouble: Trouble) -> None:
    pc.wsl_code = code
    outcome = pc.set_up()
    assert outcome.trouble is trouble and "said by the script" in outcome.detail
    assert pc.downloads() == 0


@pytest.mark.parametrize(
    ("code", "trouble"),
    [(8, Trouble.NOT_INSTALLED), (9, Trouble.DOES_NOT_WORK), (6, Trouble.WRONG_FILE)],
)
def test_an_installation_that_fails_is_tried_again_without_a_download(
    pc: Bare, code: int, trouble: Trouble
) -> None:
    pc.engine_code = code
    assert pc.set_up().trouble is trouble
    pc.engine_code = 0
    assert pc.set_up().result is Result.READY
    assert pc.downloads() == 1


def test_it_is_ready_only_with_an_engine_file(pc: Bare) -> None:
    pc.writes_engine_file = False
    assert pc.set_up().trouble is Trouble.NOT_INSTALLED


# ------------------------------------------------------------------ stops
def test_giving_up_leaves_nothing(pc: Bare) -> None:
    pc.on_step = lambda p: pc.cancel.set() if p.step is Step.DOWNLOAD else None
    assert pc.set_up().trouble is Trouble.CANCELLED
    assert nothing_run(pc) and read_note(pc.place) is None
    assert list(pc.place.downloads.iterdir()) == []


def test_a_window_that_closes_leaves_the_note_and_can_go_on(pc: Bare) -> None:
    def close(progress: Any) -> None:
        if progress.step is Step.DOWNLOAD:
            pc.closing.set()
            pc.cancel.set()

    pc.on_step = close
    assert pc.set_up().trouble is Trouble.CLOSING
    assert read_note(pc.place) == engine_setup.Note(VERSION)
    pc.closing.clear()
    pc.cancel.clear()
    pc.on_step = lambda _: None
    assert pc.set_up().result is Result.READY


def test_an_installer_left_running_is_waited_for(pc: Bare) -> None:
    pc.busy_for = 1

    def ends(progress: Any) -> None:
        if progress.step is Step.WAIT:
            pc.place.engine_file.parent.mkdir(parents=True)
            pc.place.engine_file.write_text("{}", encoding="utf-8")

    pc.on_step = ends
    assert pc.set_up().result is Result.READY
    assert pc.calls == [] and not pc.server.requests


def test_one_at_a_time_and_never_over_an_update(pc: Bare) -> None:
    with install_record.only_one(pc.place.updates):
        assert pc.set_up().trouble is Trouble.BUSY
    (pc.place.updates / "update-1.json").write_text("{}", encoding="utf-8")
    assert pc.set_up().trouble is Trouble.UPDATING
    assert pc.calls == [] and not pc.server.requests


@pytest.mark.parametrize("text", ["", "[]", '{"format": 2}', '{"format": 1, "version": "1"}'])
def test_a_note_that_cannot_be_read_is_none(pc: Bare, text: str) -> None:
    pc.place.updates.mkdir(parents=True)
    (pc.place.updates / NOTE).write_text(text, encoding="utf-8")
    assert read_note(pc.place) is None
    assert not any(pc.place.updates.glob("update-*.json"))


# ------------------------------------------------------------------ the script
def test_the_script_has_the_options_and_the_codes_it_is_called_with(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    script = ROOT / "installer/windows/Install-Omphys.ps1"
    place = Place(*(tmp_path / n for n in ("updates", "engines", "engine.json", "docs", "disk")))
    said: list[list[str]] = []
    monkeypatch.setattr(
        programs.Windows, "_run", lambda _self, command, _name: said.append(command)
    )
    windows = programs.Windows(place, script)
    windows.prepare_wsl()
    file = File(ENGINE, "https://x", 1, "0" * 64, 1)
    windows.set_up_engine(file, tmp_path / ENGINE, VERSION)
    given = [
        [each for each in command[command.index("-File") + 2 :] if each.startswith("-")]
        for command in said
    ]
    assert given == [["-PrepareWsl"], ["-WslFile", "-Version", "-Sha256", "-KeepOld"]]
    text = script.read_text(encoding="utf-8")
    for name in given[0] + given[1]:
        assert re.search(rf"\[(string|switch)\]\${name[1:]}\b", text)
    codes = dict(re.findall(r"^    (\w+) += (\d+)$", text, re.M))
    names = ("Ok", "Unsupported", "WslMissing", "RestartNeeded", "Checksum", "SmokeFailed")
    assert [int(codes[name]) for name in (*names, "OldKept")] == [code.value for code in Script]


# ------------------------------------------------------------------ reading a PC
def test_the_pc_is_asked_without_a_change(monkeypatch: pytest.MonkeyPatch) -> None:
    said: dict[str, Any] = {"architecture": 9, "firmware": False, "hypervisor": True}
    commands: list[list[str]] = []

    def run(command: list[str], **_: Any) -> subprocess.CompletedProcess[bytes]:
        commands.append(command)
        return subprocess.CompletedProcess(command, 0, json.dumps(said).encode())

    monkeypatch.setattr(this_pc, "_build", lambda: 22631)
    monkeypatch.setattr(this_pc, "_has_wsl", lambda: True)
    assert this_pc.look(run) == GOOD  # with WSL running, Windows says that the firmware has it off
    said["hypervisor"] = False
    assert this_pc.look(run).obstacle() is this_pc.Obstacle.VIRTUALIZATION_OFF
    said["firmware"] = None
    assert this_pc.look(run).virtualization is None
    said["architecture"] = 12
    assert this_pc.look(run).obstacle() is this_pc.Obstacle.OTHER_PROCESSOR
    verbs = set(re.findall(r"\b[A-Z]\w+-[A-Z]\w+", commands[0][-1]))
    assert verbs == {"Get-CimInstance", "Select-Object", "ConvertTo-Json"}


@pytest.mark.parametrize("answer", [b"", b"nonsense", b"[1]"])
def test_a_pc_that_does_not_answer_is_unknown(
    monkeypatch: pytest.MonkeyPatch, answer: bytes
) -> None:
    monkeypatch.setattr(this_pc, "_has_wsl", lambda: None)
    found = this_pc.look(lambda c, **_: subprocess.CompletedProcess(c, 0, answer))
    assert (found.x64, found.virtualization, found.has_wsl) == (None, None, None)

    def missing(*_: Any, **__: Any) -> Any:
        raise FileNotFoundError

    assert this_pc.look(missing).virtualization is None
