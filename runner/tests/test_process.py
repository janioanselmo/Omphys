"""Running the engine: output streaming, exit code, cancel, timeout, environment."""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from omphys_runner import process
from omphys_runner.process import (
    NOT_FOUND,
    Cancellation,
    ProcessResult,
    child_environment,
    run_process,
)


class _Hanging:
    """A process that prints ``lines`` and then runs until it is terminated or killed.

    With ``stubborn``, ``terminate`` is ignored (only ``kill`` stops it).
    """

    def __init__(self, lines: list[str], *, stubborn: bool = False) -> None:
        self._lines = lines
        self._stopped = threading.Event()
        self.stubborn = stubborn
        self.calls: list[str] = []
        self.stdout = self._read()

    def _read(self) -> Iterator[str]:
        yield from self._lines
        self._stopped.wait(10)

    def terminate(self) -> None:
        self.calls.append("terminate")
        if not self.stubborn:
            self._stopped.set()

    def kill(self) -> None:
        self.calls.append("kill")
        self._stopped.set()

    def wait(self, timeout: float | None = None) -> int:
        if not self._stopped.wait(timeout):
            raise subprocess.TimeoutExpired("fake", timeout or 0)
        return -9 if "kill" in self.calls else -15


def _factory(fake: Any, seen: list[dict[str, Any]] | None = None) -> Any:
    def popen(command: list[str], **kwargs: Any) -> Any:
        if seen is not None:
            seen.append({"command": command, **kwargs})
        return fake

    return popen


def test_lines_stream_in_order_and_the_exit_code_is_returned() -> None:
    script = "import sys; print('one'); print('two', file=sys.stderr); sys.exit(3)"
    lines: list[str] = []
    result = run_process([sys.executable, "-c", script], None, lines.append)
    assert result == ProcessResult(3)
    assert not result.ok
    assert [line.strip() for line in lines] == ["one", "two"]


def test_a_successful_run_is_ok() -> None:
    result = run_process([sys.executable, "-c", "pass"], None, lambda line: None)
    assert result.ok


def test_a_missing_program_reports_127() -> None:
    lines: list[str] = []
    result = run_process(["omphys-program-that-does-not-exist"], None, lines.append)
    assert result.code == NOT_FOUND
    assert "cannot start" in lines[0]


def test_the_timeout_stops_a_real_process() -> None:
    lines: list[str] = []
    result = run_process(
        [sys.executable, "-c", "import time; print('started', flush=True); time.sleep(60)"],
        None,
        lines.append,
        timeout=5.0,  # room for a slow interpreter start on a busy machine
    )
    assert result.timed_out
    assert not result.ok
    assert lines[0].strip() == "started"
    assert "timeout" in lines[-1]


def test_cancelling_terminates_the_process() -> None:
    fake = _Hanging(["working\n"])
    cancellation = Cancellation()
    lines: list[str] = []
    threading.Timer(0.3, cancellation.cancel).start()
    result = run_process(
        ["omphys"], None, lines.append, cancellation=cancellation, popen=_factory(fake)
    )
    assert result.cancelled
    assert result.code == -15
    assert fake.calls == ["terminate"]
    assert lines[0] == "working\n"
    assert "cancelled" in lines[-1]


def test_a_process_that_ignores_terminate_is_killed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(process, "GRACE_S", 0.2)
    fake = _Hanging([], stubborn=True)
    result = run_process(["omphys"], None, lambda line: None, timeout=0.2, popen=_factory(fake))
    assert result.timed_out
    assert fake.calls == ["terminate", "kill"]
    assert result.code == -9


def test_the_cancellation_is_checked_before_the_first_line() -> None:
    fake = _Hanging([])
    cancellation = Cancellation()
    cancellation.cancel()
    cancellation.cancel()  # twice is harmless
    result = run_process(
        ["omphys"], None, lambda line: None, cancellation=cancellation, popen=_factory(fake)
    )
    assert result.cancelled


def test_the_engine_does_not_inherit_freecads_python(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PYTHONHOME", r"C:\Program Files\FreeCAD\bin")
    monkeypatch.setenv("PYTHONPATH", r"C:\Program Files\FreeCAD\lib")
    monkeypatch.setenv("OMPHYS_TEST_KEPT", "yes")
    seen: list[dict[str, Any]] = []
    fake = _Hanging([])
    fake.kill()
    run_process(["omphys", "--version"], "/work", lambda line: None, popen=_factory(fake, seen))
    env = seen[0]["env"]
    assert "PYTHONHOME" not in env
    assert "PYTHONPATH" not in env
    assert env["OMPHYS_TEST_KEPT"] == "yes"
    assert seen[0]["cwd"] == "/work"
    assert seen[0]["stdin"] == subprocess.DEVNULL


def test_child_environment_from_a_mapping() -> None:
    assert child_environment({"PATH": "/bin", "PYTHONHOME": "/x"}) == {
        "PATH": "/bin",
        "PYTHONUNBUFFERED": "1",
        "PYTHONIOENCODING": "utf-8",
    }


def test_on_stop_runs_before_the_process_is_terminated() -> None:
    fake = _Hanging([])
    order: list[str] = []
    original = fake.terminate

    def terminate() -> None:
        order.append("terminate")
        original()

    fake.terminate = terminate  # type: ignore[method-assign]
    cancellation = Cancellation()
    cancellation.cancel()
    result = run_process(
        ["docker", "run"],
        None,
        lambda line: None,
        cancellation=cancellation,
        popen=_factory(fake),
        on_stop=lambda: order.append("docker stop"),
    )
    assert result.cancelled
    assert order == ["docker stop", "terminate"]


def test_a_failing_on_stop_still_stops_the_process() -> None:
    fake = _Hanging([])
    lines: list[str] = []

    def broken() -> None:
        raise RuntimeError("docker is gone")

    result = run_process(
        ["docker", "run"], None, lines.append, timeout=0.2, popen=_factory(fake), on_stop=broken
    )
    assert result.timed_out
    assert fake.calls == ["terminate"]
    assert any("could not stop cleanly: docker is gone" in line for line in lines)


# Stopping ends the run's own process tree and nothing else (Linux and Windows). The bug these
# reproduce: the stop went to the process group of any Popen, also of one an injected factory
# had started without a group of its own, so the signal reached nobody and the run went on.


def _alive(pid: int) -> bool:
    """Whether the process ``pid`` still runs (a zombie counts as ended)."""
    if sys.platform == "win32":
        import ctypes

        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined,unused-ignore]
        handle = kernel32.OpenProcess(0x00100000 | 0x1000, False, pid)  # SYNCHRONIZE | QUERY
        if not handle:
            return False
        try:
            return bool(kernel32.WaitForSingleObject(handle, 0) != 0)  # 0: WAIT_OBJECT_0
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    stat = Path(f"/proc/{pid}/stat")
    with contextlib.suppress(OSError):
        return stat.read_text().rsplit(")", 1)[1].split()[0] != "Z"
    return True


def _ended(pid: int, within: float = 10.0) -> bool:
    deadline = time.monotonic() + within
    while time.monotonic() < deadline:
        if not _alive(pid):
            return True
        time.sleep(0.1)
    return False


def _kill(pid: int) -> None:
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, check=False
        )
    else:
        with contextlib.suppress(OSError):
            os.kill(pid, signal.SIGKILL)


_SLEEP = "import time; print('started', flush=True); time.sleep(60)"

# Starts a grandchild that sleeps, prints its pid, then sleeps too.
_PARENT = (
    "import subprocess, sys, time\n"
    f"child = subprocess.Popen([sys.executable, '-c', {_SLEEP!r}], stdout=subprocess.DEVNULL)\n"
    "print('child', child.pid, flush=True)\n"
    "time.sleep(60)\n"
)


def test_a_process_from_a_factory_without_a_group_of_its_own_is_stopped() -> None:
    def factory(command: list[str], **kwargs: Any) -> Any:
        kwargs.pop("start_new_session", None)
        return subprocess.Popen(command, **kwargs)  # in the caller's process group

    lines: list[str] = []
    start = time.monotonic()
    result = run_process(
        [sys.executable, "-c", _SLEEP], None, lines.append, timeout=2.0, popen=factory
    )
    elapsed = time.monotonic() - start
    assert result.timed_out
    assert elapsed < 2.0 + process.GRACE_S + 5.0, f"the stop did not arrive ({elapsed:.1f} s)"


def test_stopping_a_run_ends_the_processes_it_started() -> None:
    lines: list[str] = []
    result = run_process([sys.executable, "-c", _PARENT], None, lines.append, timeout=3.0)
    children = [int(line.split()[1]) for line in lines if line.startswith("child ")]
    assert result.timed_out
    assert children, lines
    try:
        assert _ended(children[0]), "the run's child outlived the stop"
    finally:
        _kill(children[0])


def test_stopping_a_run_leaves_other_processes_alone() -> None:
    other = subprocess.Popen([sys.executable, "-c", _SLEEP], stdout=subprocess.DEVNULL)
    try:
        result = run_process([sys.executable, "-c", _PARENT], None, lambda line: None, timeout=2.0)
        assert result.timed_out
        assert other.poll() is None, "stopping a run ended a process that was not its own"
    finally:
        other.kill()
        other.wait()
