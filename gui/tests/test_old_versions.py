"""Earlier versions: which are ours, and that nothing of the user goes with them."""

from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from threading import Event, Timer
from types import SimpleNamespace

import pytest

from omphys_gui.update import old_versions as old
from omphys_gui.update import uninstaller
from omphys_gui.update.old_versions import Answer, Engine, Interface, Kept, Removal

windows = pytest.mark.skipif(sys.platform != "win32", reason="paths of Windows")


class FakeWsl:
    """``wsl.exe`` with distributions of the test: name -> version, or ``None`` if not ours."""

    def __init__(self, **present: str | None) -> None:
        self.present = {name.replace("_", "-"): version for name, version in present.items()}
        self.files: dict[str, str] = {}
        self.busy = ""
        self.copy_error = False
        self.mounted = True
        self.calls: list[str] = []

    def __call__(self, arguments: Sequence[str]) -> Answer:
        if list(arguments) == ["--list", "--quiet"]:
            return Answer(0, (*self.present, ""))
        if arguments[0] == "--unregister":
            self.calls.append(f"unregister {arguments[1]}")
            del self.present[arguments[1]]
            return Answer(0)
        found = re.fullmatch(r"echo (\S+) \| base64 -d \| /bin/sh -s", arguments[-1])
        assert found is not None and arguments[0] == "-d"
        head = base64.b64decode(found[1]).decode().splitlines()[:3]
        action = head[1].removeprefix("action=")
        self.calls.append(f"{action} {arguments[1]}")
        return Answer(0, tuple(self._inside(arguments[1], action, head[2])))

    def _inside(self, name: str, action: str, target: str) -> list[str]:
        if action == "about":
            version = self.present[name]
            return [*(["ours=1"] if version else []), f"version={version or ''}", "done=1"]
        if action == "busy":
            return [*([f"busy={self.busy}"] if self.busy else []), "done=1"]
        if action == "copy" and self.mounted:
            coded = target.removeprefix("target=$(echo ").split(" ")[0]
            place = base64.b64decode(coded).decode()
            assert place.startswith("/mnt/")
            for path, text in self.files.items():
                file = Path(f"{place[5]}:{place[6:]}", path)
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_text(text, encoding="utf-8")
        size = sum(len(text) for text in self.files.values())
        errors = int(action == "copy" and self.copy_error)
        return [f"files={len(self.files)}", f"bytes={size}", f"errors={errors}", "done=1"]


def _record(folder: Path, name: str, version: str, state: str = "ready") -> None:
    folder.mkdir(exist_ok=True)
    text = json.dumps({"distribution": name, "version": version, "state": state})
    (folder / f"{name}.json").write_text(text, encoding="utf-8")


def test_the_engines_of_others_are_not_ours(tmp_path: Path) -> None:
    wsl = FakeWsl(Omphys="1.4.0", Omphys_1_5="x", Omphys_teses="x", Omphys_1_6="x", Ubuntu=None)
    _record(tmp_path, "Omphys-1-5", "1.5.0")
    _record(tmp_path, "Omphys-1-6", "1.6.0", "installing")
    (tmp_path / "Omphys-teses.json").write_text("{", encoding="utf-8")
    assert old.engines(wsl, tmp_path) == (Engine("Omphys", "1.4.0"), Engine("Omphys-1-5", "1.5.0"))
    assert wsl.calls == ["about Omphys"]
    assert old.engines(FakeWsl(Omphys=None), tmp_path) == ()


def test_the_engine_in_use_is_not_offered(tmp_path: Path) -> None:
    wsl = FakeWsl(Omphys="1.4.0", Omphys_1_5="x", Omphys_1_6="x")
    _record(tmp_path, "Omphys-1-5", "1.5.0")
    _record(tmp_path, "Omphys-1-6", "1.6.0")
    first, second = Engine("Omphys", "1.4.0"), Engine("Omphys-1-5", "1.5.0")
    assert old.old_engines(wsl, tmp_path, "Omphys-1-6", "1.6.0") == (first, second)
    assert old.old_engines(wsl, tmp_path, "Omphys-1-6", "1.6.0", ["omphys"]) == (second,)
    assert old.old_engines(wsl, tmp_path, "Omphys-1-5", "1.5.0") == (first,)  # 1.6.0 is newer
    # Without an engine file that names one, none is known to be the one that stays.
    assert old.old_engines(wsl, tmp_path, "", "") == ()
    assert old.old_engines(wsl, tmp_path, "Omphys-9", "9.0.0") == ()


def test_with_one_engine_no_distribution_is_started(tmp_path: Path) -> None:
    wsl = FakeWsl(Omphys="1.4.0", Ubuntu=None)
    assert old.old_engines(wsl, tmp_path, "Omphys", "1.4.0") == ()
    assert wsl.calls == []


def test_what_is_left_out_is_not_started(tmp_path: Path) -> None:
    wsl = FakeWsl(Omphys="1.4.0", Omphys_1_5="x", Omphys_1_6="x")
    _record(tmp_path, "Omphys-1-5", "1.5.0")
    _record(tmp_path, "Omphys-1-6", "1.6.0")
    found = old.old_engines(wsl, tmp_path, "Omphys-1-6", "1.6.0", ["Omphys"])
    assert found == (Engine("Omphys-1-5", "1.5.0"),)
    assert wsl.calls == []


@pytest.mark.parametrize("registered", [True, False])
def test_not_being_able_to_list_is_not_having_none(
    registered: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(old, "_registered", lambda: registered)

    def fails(_: Sequence[str]) -> Answer:
        return Answer(-1, ("some message",))

    if registered:
        with pytest.raises(OSError, match="some message"):
            old.old_engines(fails, tmp_path, "Omphys", "1.4.0")
    else:
        assert old.distributions(fails) == ()


def test_an_engine_without_files_of_the_user_goes(tmp_path: Path) -> None:
    wsl = FakeWsl(Omphys_1_5="x")
    _record(tmp_path / "records", "Omphys-1-5", "1.5.0")
    engine = Engine("Omphys-1-5", "1.5.0")
    done = old.remove_engine(wsl, engine, tmp_path / "docs", tmp_path / "records")
    assert (done.kept, done.copies) == (None, None)
    assert wsl.present == {}
    assert list((tmp_path / "records").iterdir()) == []
    assert not (tmp_path / "docs").exists()


@windows
def test_the_files_in_an_engine_are_copied_before_it_goes(tmp_path: Path) -> None:
    wsl = FakeWsl(Omphys="1.4.0")
    wsl.files = {"home/ana/Meus casos/ação.yaml": "model"}
    documents = tmp_path / "José da Silva" / "Documentos"
    (documents / "Omphys/from-1.4.0").mkdir(parents=True)  # of another time
    done = old.remove_engine(wsl, Engine("Omphys", "1.4.0"), documents, tmp_path)
    assert done.kept is None
    assert done.copies == documents / "Omphys/from-1.4.0-2"
    assert (done.copies / "home/ana/Meus casos/ação.yaml").read_text(encoding="utf-8") == "model"
    order = [call.split()[0] for call in wsl.calls]
    assert order == ["busy", "files", "copy", "busy", "unregister"]


@pytest.mark.parametrize("why", ["error", "not mounted", "another disk"])
def test_an_engine_stays_when_a_copy_fails(why: str, tmp_path: Path) -> None:
    if why != "another disk" and sys.platform != "win32":
        pytest.skip("paths of Windows")
    wsl = FakeWsl(Omphys="1.4.0")
    wsl.files = {"root/a": "text"}
    wsl.copy_error, wsl.mounted = why == "error", why != "not mounted"
    documents = Path(r"\\server\ana") if why == "another disk" else tmp_path
    done = old.remove_engine(wsl, Engine("Omphys", "1.4.0"), documents, tmp_path)
    assert done.kept is Kept.COPY_FAILED
    assert "Omphys" in wsl.present
    assert not list(tmp_path.glob("Omphys/*"))


def test_an_engine_in_use_stays(tmp_path: Path) -> None:
    wsl = FakeWsl(Omphys="1.4.0")
    wsl.busy = "omphys run model.yaml"
    done = old.remove_engine(wsl, Engine("Omphys", "1.4.0"), tmp_path, tmp_path)
    assert (done.kept, done.detail) == (Kept.IN_USE, "omphys run model.yaml")
    assert wsl.calls == ["busy Omphys"]


def test_an_engine_that_does_not_answer_stays(tmp_path: Path) -> None:
    done = old.remove_engine(lambda _: Answer(-1, ("no",)), Engine("O", "1"), tmp_path, tmp_path)
    assert done.kept is Kept.CANNOT_LOOK


# ------------------------------------------------------------------ closing in the middle
def _program(folder: Path, text: str) -> tuple[str, ...]:
    """A program that stands for ``wsl.exe``."""
    (folder / "wsl.py").write_text(f"import pathlib, sys, time\n{text}", encoding="utf-8")
    return (sys.executable, str(folder / "wsl.py"))


def test_on_closing_what_runs_in_wsl_is_ended(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(old, "WSL", _program(tmp_path, "time.sleep(600)"))
    stop = Event()
    Timer(1.0, stop.set).start()
    start = time.monotonic()
    assert old.run_wsl(["-d", "Omphys"], stop) == Answer(-1, (old.STOPPED,))
    assert time.monotonic() - start < 30
    monkeypatch.setattr(old, "WSL", ("no such program",))
    assert old.run_wsl(["--unregister", "Omphys"], stop) == Answer(-1, (old.STOPPED,))


def test_on_closing_an_unregister_that_began_ends_by_itself(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    done = tmp_path / "done"
    text = f"time.sleep(3)\npathlib.Path({str(done)!r}).touch()"
    monkeypatch.setattr(old, "WSL", _program(tmp_path, text))
    stop = Event()
    Timer(1.0, stop.set).start()
    assert old.run_wsl(["--unregister", "Omphys"], stop).code == -1
    assert not done.exists()  # it did not wait
    end = time.monotonic() + 60
    while not done.exists():
        assert time.monotonic() < end
        time.sleep(0.1)


# ------------------------------------------------------------------ the interface
@pytest.fixture
def program(tmp_path: Path) -> Interface:
    """A small folder with the lists that conda and pip leave, and nothing of the user."""
    folder = tmp_path / "Programas do José" / "omphys-gui-1.4.0"
    site = folder / "Lib/site-packages"
    for name in (
        "python.exe",
        "pythonw.exe",
        "Lib/os.py",
        "Lib/__pycache__/os.cpython-312.pyc",
        "Lib/site-packages/omphys_gui/examples/a.yaml",
        "Lib/site-packages/omphys_gui/app.py",
        "Scripts/omphys.exe",
        "Menu/omphys.ico",
        "LICENSE.txt",
        "main.nsi",
        old.UNINSTALLER,
    ):
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(name, encoding="utf-8")
    (folder / "conda-meta").mkdir()
    listed = {"files": ["python.exe", "pythonw.exe", "Lib/os.py"]}
    (folder / "conda-meta/python.json").write_text(json.dumps(listed), encoding="utf-8")
    info = site / "omphys_gui-1.4.0.dist-info"
    info.mkdir()
    (info / "RECORD").write_text(
        "omphys_gui/examples/a.yaml,sha256=x,1\nomphys_gui/app.py,,\n"
        "../../Scripts/omphys.exe,,\nomphys_gui-1.4.0.dist-info/RECORD,,\n",
        encoding="utf-8",
    )
    return Interface("1.4.0", folder)


class _Worker:
    """An uninstaller that used the processor for some looks, and then no more."""

    def __init__(self, looks: int = 0) -> None:
        self.looks = looks
        self.used = 0

    def work(self) -> int:
        if self.looks:
            self.looks -= 1
            self.used += 1
        return self.used


def _gone(program: Path) -> None:
    """Stand for the uninstaller."""
    import shutil

    shutil.rmtree(program.parent)


def test_a_program_as_installed_has_nothing_of_the_user(program: Interface) -> None:
    assert old.interface_files(program.folder) == ()


def test_the_files_in_the_program_are_copied_before_it_goes(
    program: Interface, tmp_path: Path
) -> None:
    mine = ["modelo ação.yaml", "resultados/tmp/a.csv", "Lib/site-packages/omphys_gui/mine.py"]
    for name in mine:
        (program.folder / name).parent.mkdir(parents=True, exist_ok=True)
        (program.folder / name).write_text(name, encoding="utf-8")
        os.utime(program.folder / name, (1_500_000_000, 1_500_000_000))  # moved there: old
    example = program.folder / "Lib/site-packages/omphys_gui/examples/a.yaml"
    later = example.stat().st_mtime + 3600
    os.utime(example, (later, later))  # changed after the installation
    done = old.remove_interface(program, tmp_path / "Documentos", uninstall=_gone)
    assert done.kept is None
    assert done.copies == tmp_path / "Documentos/Omphys/from-1.4.0"
    copies = {p.relative_to(done.copies).as_posix() for p in done.copies.rglob("*") if p.is_file()}
    assert copies == {*mine, "Lib/site-packages/omphys_gui/examples/a.yaml"}
    assert not program.folder.exists()


def test_a_program_stays_when_a_copy_fails(
    program: Interface, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (program.folder / "a.yaml").write_text("model", encoding="utf-8")
    monkeypatch.setattr(old.filecmp, "cmp", lambda *_, **__: False)
    done = old.remove_interface(program, tmp_path / "d", uninstall=_gone)
    assert done.kept is Kept.COPY_FAILED
    assert (program.folder / "a.yaml").read_text(encoding="utf-8") == "model"
    assert list((tmp_path / "d/Omphys").iterdir()) == []


def test_on_closing_a_half_copy_is_deleted_and_the_program_stays(
    program: Interface, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("a.yaml", "b.yaml", "c.yaml"):
        (program.folder / name).write_text(name, encoding="utf-8")
    stop = Event()
    seen: list[list[str]] = []

    def compare(*_: object, **__: object) -> bool:
        seen.append([p.name for p in (tmp_path / "d/Omphys").iterdir()])
        stop.set()  # the window closes at the first file
        return True

    monkeypatch.setattr(old.filecmp, "cmp", compare)
    done = old.remove_interface(program, tmp_path / "d", uninstall=_gone, stop=stop)
    assert done.kept is Kept.COPY_FAILED
    assert seen == [["from-1.4.0-incomplete"]]  # the name until all is compared
    assert list((tmp_path / "d/Omphys").iterdir()) == []
    assert (program.folder / "a.yaml").exists()


def test_on_closing_the_uninstaller_is_not_waited_for(program: Interface, tmp_path: Path) -> None:
    stop = Event()
    done = old.remove_interface(program, tmp_path, uninstall=lambda _: stop.set(), stop=stop)
    assert done.kept is Kept.NOT_REMOVED


def test_a_half_copy_that_a_power_cut_left_is_not_used(program: Interface, tmp_path: Path) -> None:
    half = tmp_path / "d/Omphys/from-1.4.0-incomplete"
    half.mkdir(parents=True)
    (program.folder / "a.yaml").write_text("model", encoding="utf-8")
    done = old.remove_interface(program, tmp_path / "d", uninstall=_gone)
    assert done.copies == tmp_path / "d/Omphys/from-1.4.0-2"
    assert half.exists()


def test_a_program_without_its_lists_stays(program: Interface, tmp_path: Path) -> None:
    (program.folder / "conda-meta/python.json").unlink()
    done = old.remove_interface(program, tmp_path / "d", uninstall=_gone)
    assert done.kept is Kept.CANNOT_LOOK


def test_an_uninstaller_that_does_not_finish_is_told(program: Interface, tmp_path: Path) -> None:
    done = old.remove_interface(program, tmp_path, uninstall=lambda _: None, timeout=0.0)
    assert done.kept is Kept.NOT_REMOVED


def _remove(
    program: Interface, folder: Path, worker: _Worker, quiet: float
) -> tuple[Removal, float]:
    start = time.monotonic()
    done = old.remove_interface(program, folder, uninstall=lambda _: worker, quiet=quiet)
    return done, time.monotonic() - start


def test_an_uninstaller_that_stands_still_is_given_up_early(
    program: Interface, tmp_path: Path
) -> None:
    (program.folder / "a.yaml").write_text("model", encoding="utf-8")
    done, seconds = _remove(program, tmp_path / "d", _Worker(), 1.0)
    assert done.kept is Kept.STALLED
    assert 1.0 <= seconds < 20
    assert (program.folder / "a.yaml").read_text(encoding="utf-8") == "model"
    assert done.copies is not None
    assert (done.copies / "a.yaml").read_text(encoding="utf-8") == "model"


def test_an_uninstaller_that_works_is_waited_for(program: Interface, tmp_path: Path) -> None:
    done, seconds = _remove(program, tmp_path, _Worker(looks=6), 1.0)
    assert done.kept is Kept.STALLED
    assert seconds >= 3.5  # six looks with work, and then the quiet time


def test_files_that_go_are_work_too(
    program: Interface, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Those of an uninstaller whose processor time is not known."""
    left = iter([9, 8, 7, 7])
    monkeypatch.setattr(uninstaller, "_count", lambda _: next(left))
    done, seconds = _remove(program, tmp_path, _Worker(), 1.0)
    assert done.kept is Kept.STALLED
    assert seconds >= 3.0
    assert next(left, None) is None


@windows
def test_the_work_of_an_uninstaller_is_of_all_that_it_starts(tmp_path: Path) -> None:
    child = "sum(range(20_000_000))"
    code = f"import subprocess, sys; subprocess.run([sys.executable, '-c', '{child}'])"
    running = subprocess.Popen([sys.executable, "-c", code])
    job = uninstaller._Job(int(running._handle))
    running.wait()
    assert job.work() > 1_000_000  # 0.1 s, in units of 100 ns


@windows
def test_a_process_that_never_ran_is_ended_and_its_folder_can_go(tmp_path: Path) -> None:
    """What is left of a window that was killed as it started the uninstaller."""
    import shutil

    program = tmp_path / "omphys-gui-1.4.0" / old.UNINSTALLER
    program.parent.mkdir()
    shutil.copyfile(Path(os.environ["SYSTEMROOT"]) / "System32/PING.EXE", program)
    other = tmp_path / old.UNINSTALLER
    shutil.copyfile(program, other)
    suspended = 0x4
    command = ["-n", "60", "127.0.0.1"]
    stuck = subprocess.Popen([program, *command], creationflags=suspended)
    apart = subprocess.Popen([other, *command], creationflags=suspended)
    working = subprocess.Popen([program, *command], stdout=subprocess.DEVNULL)
    try:
        time.sleep(1.0)
        assert uninstaller.end_those_that_never_ran(program, age=3600) == 0
        assert uninstaller.end_those_that_never_ran(program, age=0.5) == 1
        assert stuck.wait(10) == 1
        assert apart.poll() is None and working.poll() is None
    finally:
        for process in (stuck, apart, working):
            process.kill()
            process.wait()
    shutil.rmtree(program.parent)


@windows
def test_a_program_that_is_running_stays(program: Interface, tmp_path: Path) -> None:
    import shutil

    system = Path(os.environ["SYSTEMROOT"]) / "System32/PING.EXE"
    shutil.copyfile(system, program.folder / "pythonw.exe")
    assert not old.interface_in_use(program.folder)
    running = subprocess.Popen(
        [program.folder / "pythonw.exe", "-n", "60", "127.0.0.1"], stdout=subprocess.DEVNULL
    )
    try:
        done = old.remove_interface(program, tmp_path, uninstall=_gone)
        assert done.kept is Kept.IN_USE
        assert program.folder.exists()
    finally:
        running.kill()
        running.wait()


@windows
def test_a_long_path_is_copied(program: Interface, tmp_path: Path) -> None:
    deep = program.folder.joinpath(*["p" * 90] * 3, "a.yaml")
    long = Path(f"\\\\?\\{deep}")
    long.parent.mkdir(parents=True)
    long.write_text("model", encoding="utf-8")
    done = old.remove_interface(program, tmp_path / "d", uninstall=lambda _: None, timeout=0.0)
    assert done.copies is not None
    copy = done.copies / deep.relative_to(program.folder)
    assert Path(f"\\\\?\\{copy}").read_text(encoding="utf-8") == "model"


def test_only_older_interfaces_are_offered(tmp_path: Path) -> None:
    items = [Interface(v, tmp_path / v) for v in ("1.3.1", "1.10.0", "1.4.0", "dev-1a2b3c4")]
    assert [i.version for i in old.old_interfaces(items, "1.4.1", tmp_path)] == ["1.3.1", "1.4.0"]
    assert old.old_interfaces(items[:1], "1.4.1", tmp_path / "1.3.1") == ()


@windows
@pytest.mark.parametrize(("code", "asked"), [(None, False), (740, True), (5, None)])
def test_an_uninstaller_is_started_without_the_shell_unless_it_needs_an_administrator(
    code: int | None, asked: bool | None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    started, by_shell = [], []

    def start(command: list[object], **_: object) -> SimpleNamespace:
        started.append(command)
        if code is not None:
            raise OSError(22, "no", str(command[0]), code)
        return SimpleNamespace(_handle=0)

    monkeypatch.setattr(uninstaller.subprocess, "Popen", start)
    monkeypatch.setattr(uninstaller.os, "startfile", lambda *a, **k: by_shell.append((a, k)))
    program = tmp_path / old.UNINSTALLER
    if asked is None:
        with pytest.raises(OSError, match="no"):
            uninstaller.start_uninstaller(program)
    else:
        worker = uninstaller.start_uninstaller(program)
        assert (worker is None) is asked  # the person who is asked may take long to answer
    assert started == [[program, "/S"]]
    assert len(by_shell) == bool(asked)
