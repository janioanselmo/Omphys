"""Updating the installed program: each failure, and a power cut at every change."""

from __future__ import annotations

import json
import shutil
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from functools import partial
from pathlib import Path

import pytest

from omphys_gui.update import install as updating
from omphys_gui.update import install_files, install_record
from omphys_gui.update import old_versions as old
from omphys_gui.update.install import Outcome, Problem, Result
from omphys_gui.update.install_files import DownloadError
from omphys_gui.update.install_record import Phase
from omphys_gui.update.old_versions import Kept

from . import update_world
from .update_world import COPIES_FROM_WSL, NEW, NEW_ENGINE, OLD, PowerCut, PowerCutError, World

BEFORE = (["omphys-gui-1.4.0"], ["Omphys", "Ubuntu-24.04"], "Omphys")
AFTER = (["omphys-gui-1.5.0"], [NEW_ENGINE, "Ubuntu-24.04"], NEW_ENGINE)


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> World:
    made = World(tmp_path / "pc").make()
    monkeypatch.setattr(install_files, "_bring", made.bring)
    # When WSL does not list, whether Windows has any distribution decides.
    monkeypatch.setattr(old, "_registered", lambda: True)
    assert made.state() == BEFORE
    return made


def assert_as_before(world: World, outcome: Outcome, problem: Problem) -> None:
    assert outcome.problem is problem, outcome
    assert outcome.result in (Result.UNDONE, Result.NOTHING), outcome
    assert world.state() == BEFORE
    world.check(problem.name)
    assert Path(world.shortcut.read_text(encoding="utf-8")) == world.folder(OLD)
    assert list(world.place.engines.glob("*")) == []
    left = {path.name for path in world.place.updates.glob("*")}
    assert left <= {install_record.LOCK}
    assert world.start(OLD) == Outcome(Result.NOTHING)


# ---------------------------------------------------------------- all goes well
def test_the_new_version_takes_over_and_then_removes_the_old_one(world: World) -> None:
    outcome = world.install()
    assert outcome == Outcome(Result.OPENED, folder=world.folder(NEW))
    interfaces, engines, in_use = world.state()
    assert interfaces == ["omphys-gui-1.4.0", "omphys-gui-1.5.0"]  # the old one is still open
    assert engines == ["Omphys", NEW_ENGINE, "Ubuntu-24.04"]
    assert in_use == NEW_ENGINE
    assert world.calls.index("install engine") < world.calls.index("install interface")

    done = world.start(NEW)
    assert done.result is Result.DONE
    assert [removal.kept for removal in done.removals] == [None, None]
    assert world.state() == AFTER
    world.check("at the end")
    assert world.start(NEW) == Outcome(Result.NOTHING)
    assert {path.name for path in world.place.updates.iterdir()} == {install_record.LOCK}


def test_from_a_candidate_to_its_release(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The candidate goes, as any version that an update leaves; the 1.x beside it is offered."""
    monkeypatch.setattr(update_world, "OLD", "2.0.0rc1")
    monkeypatch.setattr(update_world, "NEW", "2.0.0")
    world = World(tmp_path / "pc").make()
    monkeypatch.setattr(install_files, "_bring", world.bring)
    world._interface(world.folder("1.7.0"), "1.7.0")
    world._distribution("Omphys-1.7.0", "1.7.0")
    world.shortcut.write_text(str(world.folder("2.0.0rc1")), encoding="utf-8")
    world.place.engines.mkdir(parents=True, exist_ok=True)
    record = {"distribution": "Omphys-1.7.0", "version": "1.7.0", "state": "ready"}
    (world.place.engines / "Omphys-1.7.0.json").write_text(json.dumps(record), encoding="utf-8")

    assert world.install() == Outcome(Result.OPENED, folder=world.folder("2.0.0"))
    assert world.start("2.0.0").result is Result.DONE
    assert world.state() == (
        ["omphys-gui-1.7.0", "omphys-gui-2.0.0"],
        ["Omphys-1.7.0", "Omphys-2.0.0", "Ubuntu-24.04"],
        "Omphys-2.0.0",
    )
    world.check("at the end")
    here = world.folder("2.0.0")
    assert Path(world.shortcut.read_text(encoding="utf-8")) == here
    left = old.old_interfaces(world.interfaces(), "2.0.0", here)
    assert [item.version for item in left] == ["1.7.0"]
    engines = old.old_engines(world.wsl, world.place.engines, "Omphys-2.0.0", "2.0.0")
    assert engines == (old.Engine("Omphys-1.7.0", "1.7.0"),)


@pytest.mark.parametrize(
    ("old_version", "engine", "stays"),
    [("2.0.0rc1", "1.7.0", True), ("2.0.0rc1", "2.0.0rc1", False), ("1.7.0", "1.7.0", False)],
)
def test_the_engine_of_a_final_version_that_a_candidate_used_stays(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    old_version: str,
    engine: str,
    stays: bool,
) -> None:
    """Who installed only the interface of a candidate used the engine of the version beside it."""
    monkeypatch.setattr(update_world, "OLD", old_version)
    monkeypatch.setattr(update_world, "NEW", "2.0.0")
    world = World(tmp_path / "pc").make()
    monkeypatch.setattr(install_files, "_bring", world.bring)
    (world.wsl_folder / "Omphys" / "version").write_text(engine, encoding="utf-8")
    world.place.engine_file.write_text(world.engine_text("Omphys"), encoding="utf-8")

    world.install()
    assert world.start("2.0.0").result is Result.DONE
    assert world.state() == (
        ["omphys-gui-2.0.0"],
        [*(["Omphys"] if stays else []), "Omphys-2.0.0", "Ubuntu-24.04"],
        "Omphys-2.0.0",  # one engine file for all: the version beside it uses this one too
    )
    world.check("at the end")
    assert world.start("2.0.0") == Outcome(Result.NOTHING)
    offered = old.old_engines(world.wsl, world.place.engines, "Omphys-2.0.0", "2.0.0")
    assert offered == ((old.Engine("Omphys", engine),) if stays else ())


def test_the_steps_and_the_bytes_are_told(world: World) -> None:
    told: list[updating.Progress] = []
    offer = world.offer()
    updating.install(
        offer,
        old.Interface(OLD, world.folder(OLD)),
        world.place,
        world,
        busy=lambda: False,
        cancel=world.cancel,
        progress=told.append,
    )
    steps = list(dict.fromkeys(each.step.name for each in told))
    first = ["CHECK", "DOWNLOAD", "INSTALL_ENGINE", "INSTALL_INTERFACE"]
    assert steps == [*first, "TRY", "OPEN", "SWITCH"]
    assert offer.engine is not None
    total = offer.interface.size + offer.engine.size
    assert told[2].done == total == told[2].total


def test_only_the_interface_when_there_is_no_engine_of_ours(world: World) -> None:
    text = '{"schema_version": 1, "mode": "docker", "docker_image": "x"}'
    world.place.engine_file.write_text(text, encoding="utf-8")
    world.wsl_lists = False  # nobody asks
    assert world.install().result is Result.OPENED
    assert world.start(NEW).result is Result.DONE
    assert world.place.engine_file.read_text(encoding="utf-8") == text
    assert "install engine" not in world.calls
    assert sorted(p.name for p in world.wsl_folder.iterdir()) == ["Omphys", "Ubuntu-24.04"]


def test_an_engine_of_the_new_version_is_not_installed_again(world: World) -> None:
    (world.wsl_folder / "Omphys" / "version").write_text(NEW, encoding="utf-8")
    assert world.install().result is Result.OPENED
    assert world.start(NEW).result is Result.DONE
    assert world.state() == (["omphys-gui-1.5.0"], ["Omphys", "Ubuntu-24.04"], "Omphys")


def test_an_interface_that_was_there_is_used_and_never_removed_by_undoing(world: World) -> None:
    world._interface(world.folder(NEW), NEW)
    world.window_works = False
    assert world.install(open_timeout=0.0).result is Result.UNDONE
    assert world.state() == (["omphys-gui-1.4.0", "omphys-gui-1.5.0"], *BEFORE[1:])
    world.window_works = True
    assert world.install().result is Result.OPENED
    assert "install interface" not in world.calls
    assert world.start(NEW).result is Result.DONE
    assert world.state() == AFTER


def test_a_folder_that_is_taken_is_left_alone(world: World) -> None:
    other = world.folder(NEW)
    other.mkdir()
    (other / "notes.txt").touch()
    outcome = world.install()
    assert outcome.folder == other.with_name(f"{other.name}-2")
    assert [path.name for path in other.iterdir()] == ["notes.txt"]


# ---------------------------------------------------------------- it does not go on
def test_a_changed_file_is_not_run(world: World) -> None:
    offer = world.offer()
    data = bytearray((world.server / offer.interface.name).read_bytes())
    data[0] ^= 1
    world.offer = lambda: offer  # type: ignore[method-assign]
    (world.server / offer.interface.name).write_bytes(data)
    assert_as_before(world, world.install(), Problem.WRONG_FILE)
    assert world.calls == ["about Omphys"]


def test_a_file_changed_after_the_download_is_not_run(world: World) -> None:
    real = world.install_engine

    def exchange(*arguments: object) -> updating.Ran:
        ran = real(*arguments)  # type: ignore[arg-type]
        (world.place.downloads / world.offer().interface.name).write_bytes(b"another")
        return ran

    world.install_engine = exchange  # type: ignore[method-assign]
    assert_as_before(world, world.install(), Problem.WRONG_FILE)
    assert "install interface" not in world.calls


def test_no_network(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*_: object) -> None:
        raise DownloadError("no network")

    monkeypatch.setattr(install_files, "_bring", fail)
    assert_as_before(world, world.install(), Problem.DOWNLOAD)


def test_no_space(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    usage = shutil.disk_usage(world.root)._replace(free=5000)
    monkeypatch.setattr(shutil, "disk_usage", lambda _: usage)
    outcome = world.install()
    offer = world.offer()
    assert offer.engine is not None
    needed = offer.interface.size + offer.engine.size + 2 * 3600
    assert outcome.missing == needed - 5000
    assert_as_before(world, outcome, Problem.NO_SPACE)


def test_not_during_a_run(world: World) -> None:
    assert_as_before(world, world.install(busy=[True]), Problem.RUNNING)
    assert world.calls == []


def test_a_run_that_began_meanwhile_is_waited_for(world: World) -> None:
    assert world.install(busy=[False, True, False]).result is Result.OPENED


def test_wsl_that_cannot_list_is_not_a_pc_without_engines(world: World) -> None:
    world.wsl_lists = False
    assert_as_before(world, world.install(), Problem.WSL)


@pytest.mark.parametrize(
    ("fault", "problem"),
    [
        ({"engine_code": 8}, Problem.ENGINE_NOT_INSTALLED),
        ({"solves": False}, Problem.ENGINE_DOES_NOT_WORK),
        ({"interface_code": 2}, Problem.INTERFACE_NOT_INSTALLED),
        ({"trial_code": 1}, Problem.INTERFACE_DOES_NOT_WORK),
        ({"window_works": False}, Problem.DID_NOT_OPEN),
        ({"window_works": False, "window_code": 3}, Problem.DID_NOT_OPEN),
        ({"cancel_during": "download"}, Problem.CANCELLED),
        ({"cancel_during": "engine"}, Problem.CANCELLED),
        ({"cancel_during": "open"}, Problem.CANCELLED),
    ],
)
def test_a_new_version_that_fails_goes(
    world: World, fault: dict[str, object], problem: Problem
) -> None:
    for name, value in fault.items():
        setattr(world, name, value)
    assert_as_before(world, world.install(open_timeout=0.3), problem)
    assert all(window.code is not None for window in world.windows)  # none stays open


def test_one_update_at_a_time(world: World) -> None:
    with install_record.only_one(world.place.updates) as mine:
        assert mine
        assert world.install() == Outcome(Result.NOTHING, Problem.BUSY)
    world.is_installing = True
    assert world.install().problem is Problem.BUSY
    assert world.state() == BEFORE


def test_a_program_that_closes_leaves_the_undoing_to_the_next_start(world: World) -> None:
    real = world.install_interface

    def close(path: Path, folder: Path) -> updating.Ran:
        real(path, folder)
        world.closing.set()
        return updating.Ran(-1, old.STOPPED)

    world.install_interface = close  # type: ignore[method-assign]
    assert world.install().result is Result.LATER
    world.closing.clear()
    world.is_installing = True  # the installer goes on by itself
    assert world.start(OLD) == Outcome(Result.LATER, Problem.BUSY)
    world.is_installing = False
    assert world.start(OLD).result is Result.UNDONE
    assert world.state() == BEFORE


# ---------------------------------------------------------------- the last steps
def test_the_engine_file_that_cannot_be_replaced_is_left_to_the_new_version(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = install_record.write_whole

    def refuse(path: Path, text: str) -> None:
        if path == world.place.engine_file:
            raise PermissionError(path)
        real(path, text)

    with monkeypatch.context() as patch:
        patch.setattr(install_record, "write_whole", refuse)
        outcome = world.install()
    assert (outcome.result, outcome.problem) == (Result.OPENED, Problem.ENGINE_FILE)
    world.check("not replaced")
    assert world.start(NEW).result is Result.DONE
    assert world.state() == AFTER


def _stop_at(world: World, monkeypatch: pytest.MonkeyPatch, phase: Phase) -> None:
    """Stop an update as it writes a phase down, just after it did."""
    real = install_record.write

    def write(folder: Path, record: install_record.Record) -> None:
        real(folder, record)
        if record.phase is phase:
            raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(install_record, "write", write)
        with pytest.raises(KeyboardInterrupt):
            world.install()


def test_the_next_start_keeps_the_old_engine_if_the_new_one_stopped_working(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    _stop_at(world, monkeypatch, Phase.SWITCH)
    world.solves = False
    assert world.start(NEW).result is Result.OLD_ENGINE_KEPT
    assert world.state() == (["omphys-gui-1.4.0", "omphys-gui-1.5.0"], *BEFORE[1:])
    world.check("old engine kept")


def test_the_next_start_waits_for_wsl_but_not_for_ever(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    _stop_at(world, monkeypatch, Phase.SWITCH)
    world.wsl_lists = False
    for _ in range(5):
        assert world.start(OLD).problem is Problem.WSL
        assert world.engine_in_use() == "Omphys"
    world.wsl_lists = True
    world.answers = False
    assert world.start(OLD).problem is Problem.ENGINE_DOES_NOT_WORK
    assert world.engine_in_use() == "Omphys"


def test_an_engine_that_the_user_chose_meanwhile_stays_in_use(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    _stop_at(world, monkeypatch, Phase.SWITCH)
    world.place.engine_file.write_text(world.engine_text("Ubuntu-24.04"), encoding="utf-8")
    assert world.start(NEW).result is Result.OLD_ENGINE_KEPT
    assert world.engine_in_use() == "Ubuntu-24.04"
    assert (world.wsl_folder / "Omphys").exists()


def test_the_old_version_opened_after_the_change_points_to_the_new_one(world: World) -> None:
    world.install()
    assert world.start(OLD) == Outcome(Result.OPEN_NEW, folder=world.folder(NEW))
    assert world.install().problem is Problem.UNFINISHED
    assert world.start(NEW).result is Result.DONE


@pytest.mark.skipif(not COPIES_FROM_WSL, reason="copies out of an engine go to a drive")
def test_an_old_part_that_stays_is_tried_at_the_next_start(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.install()
    with monkeypatch.context() as patch:
        patch.setattr(old, "interface_in_use", lambda _: True)
        outcome = world.start(NEW)
    assert outcome.result is Result.LATER
    assert [removal.kept for removal in outcome.removals] == [Kept.IN_USE, None]
    world.check("in use")
    assert world.start(NEW).result is Result.DONE
    assert world.state() == AFTER


@pytest.mark.skipif(not COPIES_FROM_WSL, reason="copies out of an engine go to a drive")
def test_an_uninstaller_that_stands_still_is_tried_again_at_the_next_start(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.install()
    monkeypatch.setattr(old, "remove_interface", partial(old.remove_interface, quiet=0.0))
    world.uninstaller_stalls = True
    outcome = world.start(NEW)
    assert outcome.result is Result.LATER
    assert [removal.kept for removal in outcome.removals] == [Kept.STALLED, None]
    assert (world.folder(OLD) / "meus casos" / "a.yaml").is_file()
    world.check("still")
    world.uninstaller_stalls = False
    assert world.start(NEW).result is Result.DONE
    assert world.state() == AFTER


def test_wsl_that_cannot_list_does_not_lose_the_old_engine(world: World) -> None:
    world.install()
    world.wsl_lists = False
    assert world.start(NEW).result is Result.LATER
    assert "Omphys" in world.state()[1]
    world.wsl_lists = True
    assert world.start(NEW).result is Result.DONE


def test_an_engine_that_something_is_set_to_use_stays(world: World) -> None:
    world.install()
    done = updating.resume(world.folder(NEW), world.place, world, keep=["omphys"])
    assert done.result is Result.DONE
    assert world.state() == (AFTER[0], ["Omphys", NEW_ENGINE, "Ubuntu-24.04"], NEW_ENGINE)


def test_a_new_version_that_cannot_be_removed_is_left_after_some_starts(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    _stop_at(world, monkeypatch, Phase.OPEN)
    monkeypatch.setattr(old, "interface_in_use", lambda _: True)
    results = [world.start(OLD).result for _ in range(3)]
    assert results == [Result.LATER, Result.LATER, Result.UNDONE]
    # Its engine stays with it: whoever opens it has one.
    assert NEW_ENGINE in world.state()[1]
    world.check("left")
    assert world.start(OLD) == Outcome(Result.NOTHING)


def test_an_old_version_that_can_never_go_is_left_after_some_starts(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.install()
    monkeypatch.setattr(old, "interface_in_use", lambda _: True)
    world.closing.set()  # the program closes before it could: not one of the starts
    assert world.start(NEW).result is Result.LATER
    world.closing.clear()
    outcomes = [world.start(NEW) for _ in range(3)]
    results = [outcome.result for outcome in outcomes]
    assert results == [Result.LATER, Result.LATER, Result.OLD_KEPT]
    assert [each.part.version for each in outcomes[-1].removals if each.kept] == [OLD]
    assert world.folder(OLD).is_dir() and world.engine_in_use() == NEW_ENGINE
    world.check("left")
    assert world.start(NEW) == Outcome(Result.NOTHING)
    assert world.place.updates.exists() and not list(world.place.updates.glob("update-*"))


# ---------------------------------------------------------------- the record
@pytest.mark.parametrize("name", ["update-2.json", "update-1.json"])
def test_the_record_of_another_format_stops_everything(world: World, name: str) -> None:
    world.place.updates.mkdir(parents=True)
    path = world.place.updates / name
    path.write_text(json.dumps({"format": 2, "phase": "melting"}), encoding="utf-8")
    text = path.read_text(encoding="utf-8")
    for outcome in (world.start(OLD), world.start(NEW), world.install()):
        assert outcome.result is Result.NOTHING
        assert outcome.problem is Problem.OTHER_RECORD
    assert not install_record.say_it_works(world.place.updates, world.folder(NEW))
    assert path.read_text(encoding="utf-8") == text
    assert world.state() == BEFORE
    assert world.calls == []


def test_a_record_comes_back_as_it_was_and_a_damaged_one_does_not(tmp_path: Path) -> None:
    record = install_record.Record(
        "1.5.0", Phase.OPEN, "1.4.0", "C:/José", distributions=("a", "b"), installed=True, tries=2
    )
    install_record.write(tmp_path, record)
    assert install_record.read(tmp_path) == record
    path = tmp_path / install_record.NAME
    content = json.loads(path.read_text(encoding="utf-8"))
    for key, value in (("tries", "2"), ("version", "../x"), ("distributions", "ab"), ("phase", 1)):
        path.write_text(json.dumps({**content, key: value}), encoding="utf-8")
        with pytest.raises(install_record.RecordError):
            install_record.read(tmp_path)
    path.write_bytes(b"\0" * 300)
    with pytest.raises(install_record.RecordError):
        install_record.read(tmp_path)


def test_only_the_new_interface_of_this_update_may_say_that_it_works(tmp_path: Path) -> None:
    folder = tmp_path / "updates"
    assert not install_record.say_it_works(folder, tmp_path / "new")
    record = install_record.Record(
        "1.5.0", Phase.OPEN, "1.4.0", "x", interface=str(tmp_path / "new")
    )
    install_record.write(folder, record)
    assert not install_record.say_it_works(folder, tmp_path / "old")
    assert not install_record.said_it_works(folder, record)
    assert install_record.say_it_works(folder, tmp_path / "new")
    assert install_record.said_it_works(folder, record)
    assert not install_record.said_it_works(folder, replace(record, token="of another update"))


# ---------------------------------------------------------------- the power goes
def _cut(root: Path, what: str, number: int) -> bool:
    """Update, or open a version after it, until the n-th change; whether it got there."""
    world = World(root)
    with PowerCut(root, number) as cut:
        try:
            if what == "install":
                world.install()
            else:
                world.start(what)
        except PowerCutError:
            return True
    assert cut.changes < number
    return False


def _finish(world: World, first: str, when: str) -> None:
    """Start the version given, and then whatever it says; the PC has one version at the end."""
    outcome = world.start(first)
    world.check(f"{when}, after opening {first} ({outcome.result.name})")
    if outcome.result is Result.OPEN_NEW:
        outcome = world.start(NEW)
        world.check(f"{when}, after opening the new one")
    if outcome.result is Result.OPEN_OLD:
        assert outcome.folder == world.folder(OLD), when
        outcome = world.start(OLD)
        world.check(f"{when}, after opening the old one")
    assert outcome.result in (Result.NOTHING, Result.UNDONE, Result.DONE), f"{when}: {outcome}"
    state = world.state()
    # Stopped before the first record or after the last removal, there is nothing left to do.
    assert state in (BEFORE, AFTER), f"{when}: {outcome.result.name}, {state}"
    assert not list(world.place.updates.glob("*.json")), when
    target = Path(world.shortcut.read_text(encoding="utf-8"))
    assert target.name == state[0][0], when


def _every_stop(template: Path, folder: Path, what: str) -> int:
    """Stop at every change; after each, look at the PC and open each version there is."""

    def one(number: int) -> bool:
        root = folder / str(number)
        shutil.copytree(template, root)
        _move(World(root), template)
        stopped = _cut(root, what, number)
        when = f"{what} stopped before change {number}"
        World(root).check(when)
        for first in (OLD, NEW):
            again = folder / f"{number}-{first}"
            shutil.copytree(root, again)
            world = World(again)
            _move(world, root)
            if world.whole(world.folder(first)):
                _finish(world, first, when)
            shutil.rmtree(again)
        shutil.rmtree(root)
        return stopped

    stops = 0
    with ThreadPoolExecutor(4) as pool:
        while all(results := list(pool.map(one, range(stops + 1, stops + 9)))):
            stops += len(results)
    return stops + sum(results)


def _move(world: World, before: Path) -> None:
    """Make the full paths in the files of a copied PC its own."""
    for path in (
        world.shortcut,
        *world.registry.iterdir(),
        *world.place.updates.glob("update-1.json"),
    ):
        text = path.read_text(encoding="utf-8")
        one, other = str(before), str(world.root)
        if path.suffix == ".json":
            one, other = json.dumps(one)[1:-1], json.dumps(other)[1:-1]
        text = text.replace(one, other)
        path.write_text(text, encoding="utf-8")


def test_a_power_cut_at_any_change_of_an_update(world: World, tmp_path: Path) -> None:
    assert _every_stop(world.root, tmp_path / "stops", "install") > 60


@pytest.mark.parametrize(
    ("phase", "what", "least"), [(Phase.OPEN, OLD, 20), (Phase.SWITCH, NEW, 20)]
)
def test_a_power_cut_while_the_next_start_undoes_or_finishes(
    world: World,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    phase: Phase,
    what: str,
    least: int,
) -> None:
    _stop_at(world, monkeypatch, phase)
    assert _every_stop(world.root, tmp_path / "stops", what) > least
