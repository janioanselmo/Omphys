"""Running ``omphys run``/``sweep`` and following it, with fake and real processes."""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
import threading
import time
from collections.abc import Iterator
from pathlib import Path, PureWindowsPath
from typing import Any

import pytest

from omphys_runner import session
from omphys_runner.engine import RunnerConfig, host_path, mpirun_program, wsl_to_windows
from omphys_runner.process import Cancellation
from omphys_runner.progress import Done, MeshEnd, ProgressEvent, RunError, StepEnd, TimeStep
from omphys_runner.session import (
    EngineRun,
    OutputLine,
    progress_arguments,
    run_command,
    run_engine,
)

DATA = Path(__file__).parent / "data"
NATIVE = RunnerConfig(mode="native")


def _recorded(name: str) -> list[str]:
    return (DATA / name).read_text(encoding="utf-8").splitlines(keepends=True)


class _Fake:
    """A finished engine: ``stdout`` and ``stderr`` lines, then the exit ``code``."""

    def __init__(self, stdout: list[str], stderr: list[str], code: int = 0) -> None:
        self.stdout = iter(stdout)
        self.stderr = iter(stderr)
        self.code = code
        self.calls: list[str] = []

    def wait(self, timeout: float | None = None) -> int:
        return self.code

    def terminate(self) -> None:
        self.calls.append("terminate")

    def kill(self) -> None:
        self.calls.append("kill")


class _Hanging:
    """An engine that writes ``stderr`` lines and runs until it is terminated."""

    def __init__(self, stderr: list[str]) -> None:
        self._stopped = threading.Event()
        self.calls: list[str] = []
        self.stdout = self._wait_lines([])
        self.stderr = self._wait_lines(stderr)

    def _wait_lines(self, lines: list[str]) -> Iterator[str]:
        yield from lines
        self._stopped.wait(10)

    def terminate(self) -> None:
        self.calls.append("terminate")
        self._stopped.set()

    def kill(self) -> None:
        self.calls.append("kill")
        self._stopped.set()

    def wait(self, timeout: float | None = None) -> int:
        if not self._stopped.wait(timeout):
            raise subprocess.TimeoutExpired("fake", timeout or 0)
        return -15


def _popen(fake: Any, seen: list[dict[str, Any]] | None = None) -> Any:
    def factory(command: list[str], **kwargs: Any) -> Any:
        if seen is not None:
            seen.append({"command": command, **kwargs})
        return fake

    return factory


# --------------------------------------------------------------------------- arguments, command
def test_progress_arguments() -> None:
    assert progress_arguments("run", "model.yaml") == ["run", "model.yaml", "--progress", "jsonl"]
    assert progress_arguments("sweep", "m.yaml", "out", ["--jobs", "2"]) == [
        "sweep",
        "m.yaml",
        "-o",
        "out",
        "--jobs",
        "2",
        "--progress",
        "jsonl",
    ]
    study = ["uq", "uq.yaml", "--jobs", "2", "--progress", "jsonl"]
    assert progress_arguments("uq", "uq.yaml", extra=["--jobs", "2"]) == study
    with pytest.raises(ValueError, match="not one of"):
        progress_arguments("mesh", "m.yaml")  # type: ignore[arg-type]


def test_serial_and_mpi_commands_in_each_mode() -> None:
    arguments = progress_arguments("run", "model.yaml")
    command, cwd = run_command(NATIVE, arguments, "/w")
    assert command == ["omphys", *arguments] and cwd == "/w"
    command, _ = run_command(NATIVE, arguments, "/w", processes=2)
    assert command == ["mpirun", "-n", "2", "omphys", *arguments]
    engine = RunnerConfig(mode="native", executable="/opt/omphys/bin/omphys")
    command, _ = run_command(engine, arguments, "/w", processes=4)
    assert command[:4] == ["/opt/omphys/bin/mpirun", "-n", "4", "/opt/omphys/bin/omphys"]
    distribution = RunnerConfig(mode="wsl", wsl_distribution="Omphys", micromamba="")
    command, cwd = run_command(distribution, arguments, r"F:\Meus Programas\ção", processes=2)
    assert command[:6] == ["wsl.exe", "-d", "Omphys", "--cd", "/mnt/f/Meus Programas/ção", "--"]
    assert command[6:12] == ["env", "PYTHONUNBUFFERED=1", "mpirun", "-n", "2", "omphys"]
    assert cwd is None
    developer = RunnerConfig(mode="wsl")
    command, _ = run_command(developer, arguments, r"C:\w", processes=2)
    assert command[-1].endswith("-n omphys mpirun -n 2 omphys run model.yaml --progress jsonl")
    docker = RunnerConfig(mode="docker", docker_user="none")
    command, _ = run_command(docker, arguments, "/w", processes=2)
    assert command[-9:-5] == ["omphys", "mpirun", "-n", "2"]
    with pytest.raises(ValueError, match="1 or more"):
        run_command(NATIVE, arguments, "/w", processes=0)


def test_mpirun_sits_next_to_an_absolute_omphys() -> None:
    assert mpirun_program(NATIVE) == "mpirun"
    assert mpirun_program(RunnerConfig(executable="/env/bin/omphys")) == "/env/bin/mpirun"


def test_paths_the_engine_writes_are_translated_back() -> None:
    assert wsl_to_windows("/mnt/f/Meus Programas/r/manifest.json") == str(
        PureWindowsPath(r"F:\Meus Programas\r\manifest.json")
    )
    assert wsl_to_windows("/home/me/r", "Omphys") == r"\\wsl.localhost\Omphys\home\me\r"
    assert wsl_to_windows("/home/me/r") == "/home/me/r"
    assert wsl_to_windows("r/manifest.json") == "r/manifest.json"
    wsl = RunnerConfig(mode="wsl", wsl_distribution="Ubuntu")
    assert host_path(wsl, "r/manifest.json", r"F:\caso ção") == r"F:\caso ção\r\manifest.json"
    assert host_path(wsl, "/mnt/c/x/m.json", r"F:\w") == r"C:\x\m.json"
    assert host_path(wsl, "/tmp/m.json", r"F:\w") == r"\\wsl.localhost\Ubuntu\tmp\m.json"
    docker = RunnerConfig(mode="docker")
    assert host_path(docker, "/work/r/m.json", "/home/me/w") == str(Path("/home/me/w/r/m.json"))
    assert host_path(docker, "r/m.json", "/home/me/w") == str(Path("/home/me/w/r/m.json"))
    assert host_path(docker, "/tmp/m.json", "/home/me/w") == "/tmp/m.json"
    assert host_path(NATIVE, "r/m.json", "/w") == str(Path("/w/r/m.json"))
    absolute = str(Path.cwd() / "m.json")
    assert host_path(NATIVE, absolute, "/w") == absolute


# --------------------------------------------------------------------------- fake processes
def test_a_recorded_run_gives_its_events_output_and_manifest() -> None:
    stderr = _recorded("ramped_wall.jsonl")
    stderr.insert(3, "ERR something human\n")  # interleaved with the events
    stderr.insert(5, "[0] PETSc: a library message\n")
    stdout = ["Running ramped_wall\n", "OK\n"]
    seen: list[dict[str, Any]] = []
    events: list[ProgressEvent] = []
    output: list[OutputLine] = []
    outcome = run_engine(
        NATIVE,
        progress_arguments("run", "ramped.yaml", "r_ramped"),
        "/work",
        on_event=events.append,
        on_output=output.append,
        popen=_popen(_Fake(stdout, stderr), seen),
    )
    assert outcome.ok and not outcome.crashed
    assert len(events) == 11
    assert any(isinstance(e, MeshEnd) for e in events)
    assert isinstance(events[-1], Done)
    assert outcome.done is events[-1]
    assert outcome.manifest == str(Path("/work/r_ramped/manifest.json"))
    assert outcome.output_dir == str(Path("/work/r_ramped"))
    assert OutputLine("ERR something human", "stderr") in output
    assert OutputLine("[0] PETSc: a library message", "stderr") in output
    assert [o.text for o in output if o.stream == "stdout"] == ["Running ramped_wall", "OK"]
    assert seen[0]["stderr"] == subprocess.PIPE  # read apart from stdout
    assert seen[0]["env"]["PYTHONIOENCODING"] == "utf-8"
    assert outcome.command == (
        "omphys",
        "run",
        "ramped.yaml",
        "-o",
        "r_ramped",
        "--progress",
        "jsonl",
    )


def test_a_sweep_gives_its_summary_not_a_point_manifest() -> None:
    wsl = RunnerConfig(mode="wsl", wsl_distribution="Omphys", micromamba="")
    outcome = run_engine(
        wsl,
        progress_arguments("sweep", "sweep.yaml", "r_sweep"),
        r"F:\estudo",
        popen=_popen(_Fake([], _recorded("wall_sweep.jsonl"))),
    )
    assert outcome.ok
    assert outcome.done is not None and outcome.done.point is None
    assert outcome.manifest == r"F:\estudo\r_sweep\sweep.json"


def test_an_abrupt_exit_has_no_done_and_counts_as_a_crash() -> None:
    stderr = _recorded("ramped_wall.jsonl")[:6]
    stderr.append('{"progress":1,"event":"time_step","elapsed_s":3.3,"study":"he')  # cut off
    stderr.append("Segmentation fault (core dumped)\n")
    output: list[OutputLine] = []
    outcome = run_engine(
        NATIVE,
        ["run", "m.yaml", "--progress", "jsonl"],
        "/w",
        on_output=output.append,
        popen=_popen(_Fake([], stderr, code=139)),
    )
    assert outcome.crashed and not outcome.ok
    assert outcome.done is None and outcome.manifest is None
    assert outcome.process.code == 139
    assert [o.text for o in output][-2:] == [
        '{"progress":1,"event":"time_step","elapsed_s":3.3,"study":"he',
        "Segmentation fault (core dumped)",
    ]


def test_a_failed_run_reports_its_errors_and_done_not_ok() -> None:
    stderr = [
        '{"progress":1,"event":"start","elapsed_s":0,"file":"m.yaml"}\n',
        '{"progress":1,"event":"error","elapsed_s":0.4,"message":"região desconhecida",'
        '"location":["physics","heat"],"line":12}\n',
        '{"progress":1,"event":"newer_event","elapsed_s":0.5}\n',
        '{"progress":3,"event":"done","elapsed_s":0.6}\n',
        '{"progress":1,"event":"done","elapsed_s":0.6,"ok":false,"output_dir":null,'
        '"manifest":null}\n',
    ]
    outcome = run_engine(NATIVE, ["run"], "/w", popen=_popen(_Fake([], stderr, code=1)))
    assert not outcome.ok and not outcome.crashed
    assert [e.message for e in outcome.errors] == ["região desconhecida"]
    assert outcome.errors[0].line == 12
    assert [e.problem for e in outcome.invalid] == ["progress version 3; this reader knows 1"]
    assert outcome.manifest is None and outcome.output_dir is None


def test_a_run_is_cancelled_from_another_thread() -> None:
    fake = _Hanging(_recorded("ramped_wall.jsonl")[:4])
    cancellation = Cancellation()
    events: list[ProgressEvent] = []

    def on_event(event: ProgressEvent) -> None:
        events.append(event)
        if isinstance(event, MeshEnd):
            threading.Timer(0.05, cancellation.cancel).start()

    outcome = run_engine(
        NATIVE, ["run"], "/w", on_event=on_event, cancellation=cancellation, popen=_popen(fake)
    )
    assert outcome.process.cancelled and not outcome.crashed and not outcome.ok
    assert fake.calls == ["terminate"]
    assert len(events) == 4


def test_the_configured_timeout_stops_a_run() -> None:
    fake = _Hanging([])
    outcome = run_engine(
        RunnerConfig(mode="native", timeout=0.3), ["run"], "/w", popen=_popen(fake)
    )
    assert outcome.process.timed_out and not outcome.crashed


def test_a_docker_run_is_stopped_by_container_name(monkeypatch: pytest.MonkeyPatch) -> None:
    stopped: list[str] = []
    monkeypatch.setattr(session, "stop_container", lambda name: stopped.append(name) or [])
    cancellation = Cancellation()
    cancellation.cancel()
    outcome = run_engine(
        RunnerConfig(mode="docker"),
        ["run"],
        "/w",
        cancellation=cancellation,
        popen=_popen(_Hanging([])),
    )
    assert outcome.process.cancelled
    assert len(stopped) == 1 and stopped[0].startswith("omphys-")


def test_an_engine_run_is_iterated_in_order_and_waited() -> None:
    stderr = _recorded("ramped_wall.jsonl")
    stdout = ["report\n"]
    run = EngineRun(NATIVE, ["run"], "/w", popen=_popen(_Fake(stdout, stderr)))
    assert not run.running
    items = list(run.start())
    events = [i for i in items if isinstance(i, ProgressEvent)]
    assert [type(e).__name__ for e in events][:4] == ["Start", "Validated", "MeshStart", "MeshEnd"]
    assert OutputLine("report", "stdout") in items
    outcome = run.wait(5)
    assert outcome.ok and isinstance(outcome.done, Done)
    assert not run.running


def test_an_engine_run_tells_the_command_it_runs() -> None:
    # Each build of a docker command names another container.
    docker = RunnerConfig(mode="docker", docker_user="none")
    fake = _Fake([], _recorded("ramped_wall.jsonl"))
    run = EngineRun(docker, ["run"], "/w", popen=_popen(fake))
    assert run.wait(5).command == tuple(run.command)


def test_an_engine_run_cancelled_while_iterating() -> None:
    run = EngineRun(
        NATIVE, ["run"], "/w", popen=_popen(_Hanging(_recorded("ramped_wall.jsonl")[:5]))
    )
    for item in run:
        if isinstance(item, MeshEnd):
            run.cancel()
            run.cancel()  # twice is harmless
    assert run.wait(10).process.cancelled


def test_wait_times_out_while_the_run_goes_on() -> None:
    run = EngineRun(NATIVE, ["run"], "/w", popen=_popen(_Hanging([])))
    with pytest.raises(TimeoutError):
        run.wait(0.2)
    run.cancel()
    assert run.wait(10).process.cancelled


def test_a_failure_to_start_is_reported_by_wait() -> None:
    def broken(command: list[str], **kwargs: Any) -> Any:
        raise OSError("no such program")

    run = EngineRun(NATIVE, ["run"], "/w", popen=broken)
    items = list(run)
    assert isinstance(items[0], OutputLine) and "cannot start" in items[0].text
    outcome = run.wait(5)
    assert outcome.process.code == 127 and outcome.crashed


def test_an_exception_in_the_worker_is_raised_by_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("bug")

    monkeypatch.setattr(session, "run_engine", boom)
    run = EngineRun(NATIVE, ["run"], "/w")
    assert list(run) == []
    with pytest.raises(RuntimeError, match="bug"):
        run.wait(5)


# --------------------------------------------------------------------------- real processes
_ENGINE = textwrap.dedent(
    """
    import sys, time
    lines = open(sys.argv[1], encoding="utf-8").read().splitlines()
    print("Omphys — relatório em português: aço, região", flush=True)
    for number, line in enumerate(lines):
        print(line, file=sys.stderr, flush=True)
        if number == 2:
            print("ERR mensagem humana com acentos: ção", file=sys.stderr, flush=True)
    sys.exit(int(sys.argv[2]))
    """
)


def test_a_real_process_streams_events_and_unicode(tmp_path: Path) -> None:
    engine = tmp_path / "fake_omphys.py"
    engine.write_text(_ENGINE, encoding="utf-8")
    config = RunnerConfig(mode="native", executable=sys.executable)
    folder = tmp_path / "pasta ção"
    folder.mkdir()
    events: list[ProgressEvent] = []
    output: list[OutputLine] = []
    outcome = run_engine(
        config,
        [str(engine), str(DATA / "ramped_wall.jsonl"), "0"],
        str(folder),
        on_event=events.append,
        on_output=output.append,
    )
    assert outcome.ok, output
    assert len(events) == 11
    assert any(isinstance(e, TimeStep) for e in events)
    assert any(isinstance(e, StepEnd) for e in events)
    assert outcome.manifest == str(folder / "r_ramped" / "manifest.json")
    texts = [o.text for o in output]
    assert "Omphys — relatório em português: aço, região" in texts
    assert "ERR mensagem humana com acentos: ção" in texts


def test_a_real_process_that_exits_without_done(tmp_path: Path) -> None:
    engine = tmp_path / "fake_omphys.py"
    engine.write_text(_ENGINE, encoding="utf-8")
    partial = tmp_path / "partial.jsonl"
    partial.write_text("".join(_recorded("ramped_wall.jsonl")[:5]), encoding="utf-8")
    config = RunnerConfig(mode="native", executable=sys.executable)
    outcome = run_engine(config, [str(engine), str(partial), "134"], str(tmp_path))
    assert outcome.crashed and outcome.process.code == 134


_TREE = textwrap.dedent(
    """
    import subprocess, sys, time
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    print(child.pid, flush=True)
    START = '{"progress":1,"event":"start","elapsed_s":0,"file":"m.yaml"}'
    print(START, file=sys.stderr, flush=True)
    time.sleep(60)
    """
)


@pytest.mark.skipif(os.name != "posix", reason="process groups are POSIX; WSL ends its own")
def test_cancel_stops_the_whole_process_tree(tmp_path: Path) -> None:
    """As ``mpirun`` and its ranks: the started program and the children it started."""
    script = tmp_path / "tree.py"
    script.write_text(_TREE, encoding="utf-8")
    run = EngineRun(
        RunnerConfig(mode="native", executable=sys.executable), [str(script)], str(tmp_path)
    )
    child = None
    for item in run.start():
        if isinstance(item, OutputLine) and item.text.isdigit():
            child = int(item.text)
        if isinstance(item, ProgressEvent):
            run.cancel()
    outcome = run.wait(30)
    assert outcome.process.cancelled
    assert child is not None
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        try:
            os.kill(child, 0)
        except ProcessLookupError:
            break
        time.sleep(0.1)
    else:
        pytest.fail(f"the child {child} outlived the cancelled run")


def test_events_of_errors_are_typed() -> None:
    error = RunError(elapsed_s=1.0, message="m")
    assert error.name == "error" and error.location is None
