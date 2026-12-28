"""Run ``omphys run`` or ``omphys sweep`` and follow its progress (ADR 0036 §5).

The engine is started as a separate process (:mod:`omphys_runner.engine`
builds the command for each way of reaching it; :mod:`omphys_runner.process`
runs it), serial or under ``mpirun -n N``, with ``--progress jsonl``. Each line
of standard error that is a progress event becomes a typed event
(:mod:`omphys_runner.progress`); every other line, of either stream, is
passed on as an :class:`OutputLine` for a log. At the end, a
:class:`RunOutcome` holds the exit, the ``done`` event and the manifest (or
the sweep's ``sweep.json``) as a path the caller can open.

Two ways to use it, neither tied to a GUI toolkit:

- :func:`run_engine` blocks and calls ``on_event`` and ``on_output`` in the
  calling thread (a worker thread of the GUI);
- :class:`EngineRun` runs in a background thread and is iterated:
  ``for item in run.start(): ...``, then :meth:`EngineRun.wait`; :meth:`EngineRun.cancel`
  from any thread stops the whole process tree.
"""

from __future__ import annotations

import queue
import threading
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from .engine import (
    RunnerConfig,
    container_name,
    engine_command,
    host_path,
    mpirun_program,
    stop_container,
)
from .process import Cancellation, ProcessResult, run_process
from .progress import Done, InvalidEvent, ProgressEvent, RunError, RunWarning, parse_line

COMMANDS = ("run", "sweep", "uq")
"""The ``omphys`` commands that write progress events."""


def progress_arguments(
    command: Literal["run", "sweep", "uq"],
    model_file: str,
    output: str | None = None,
    extra: Sequence[str] = (),
) -> list[str]:
    """Arguments of ``omphys`` that solve a model, a sweep or a study, with progress events.

    Parameters
    ----------
    command : {"run", "sweep", "uq"}
        The ``omphys`` command. An engine older than ``uq`` ends with an error and no events.
    model_file : str
        The model (for ``uq``, the study file), relative to the working folder.
    output : str, optional
        The results folder (``-o``); the engine's default when ``None``.
    extra : sequence of str, optional
        Other options (``--set name=value``, ``--jobs 2``...).

    Returns
    -------
    list of str
        ``[command, model_file, "-o", output, *extra, "--progress", "jsonl"]``.
    """
    if command not in COMMANDS:
        msg = f"command {command!r} is not one of {COMMANDS}"
        raise ValueError(msg)
    arguments = [command, model_file]
    if output is not None:
        arguments += ["-o", output]
    return [*arguments, *extra, "--progress", "jsonl"]


def run_command(
    config: RunnerConfig,
    arguments: Sequence[str],
    working_dir: str,
    *,
    processes: int = 1,
) -> tuple[list[str], str | None]:
    """Build the command that runs ``omphys <arguments>``, under ``mpirun -n N`` if asked.

    Parameters
    ----------
    config : RunnerConfig
        How to reach the engine.
    arguments : sequence of str
        Arguments of ``omphys`` (:func:`progress_arguments`).
    working_dir : str
        The working folder, as the caller sees it.
    processes : int, optional
        MPI processes; 1 runs ``omphys`` alone.

    Returns
    -------
    command : list of str
        The program and its arguments.
    cwd : str or None
        The folder to start it in (see :func:`omphys_runner.engine.engine_command`).
    """
    if processes < 1:
        msg = f"processes must be 1 or more, got {processes}"
        raise ValueError(msg)
    if processes == 1:
        return engine_command(config, config.executable, arguments, working_dir)
    mpi = ["-n", str(processes), config.executable, *arguments]
    return engine_command(config, mpirun_program(config), mpi, working_dir)


@dataclass(frozen=True, slots=True)
class OutputLine:
    """A line of the engine's output that is not a progress event.

    Parameters
    ----------
    text : str
        The line, without its line end.
    stream : {"stdout", "stderr"}
        Where it came from (the runner's own messages, such as a stop, come as ``stdout``).
    """

    text: str
    stream: Literal["stdout", "stderr"]


RunItem = ProgressEvent | OutputLine
"""What a run produces, in order: progress events and other output lines."""


@dataclass(frozen=True, slots=True)
class RunOutcome:
    """How a run or a sweep ended.

    Parameters
    ----------
    process : ProcessResult
        Exit code, and whether the run was cancelled or timed out.
    command : tuple of str
        The command that was run.
    done : Done or None
        The last event; ``None`` when the engine ended without one (a crash,
        a stop, an engine without ``--progress``).
    errors, warnings : tuple
        The ``error`` and ``warning`` events, in order.
    invalid : tuple of InvalidEvent
        Lines that claimed to be events but could not be read.
    manifest : str or None
        The run's ``manifest.json`` (or a sweep's ``sweep.json``), as the
        caller sees it (:func:`omphys_runner.engine.host_path`).
    output_dir : str or None
        The results folder, as the caller sees it.
    """

    process: ProcessResult
    command: tuple[str, ...]
    done: Done | None
    errors: tuple[RunError, ...] = ()
    warnings: tuple[RunWarning, ...] = ()
    invalid: tuple[InvalidEvent, ...] = ()
    manifest: str | None = None
    output_dir: str | None = None

    @property
    def ok(self) -> bool:
        """Whether the process succeeded and its ``done`` event says so."""
        return self.process.ok and self.done is not None and self.done.ok

    @property
    def crashed(self) -> bool:
        """Whether the engine ended on its own without its ``done`` event."""
        return self.done is None and not (self.process.cancelled or self.process.timed_out)


def _stripped(line: str) -> str:
    return line.rstrip("\r\n")


def run_engine(
    config: RunnerConfig,
    arguments: Sequence[str],
    working_dir: str,
    *,
    processes: int = 1,
    on_event: Callable[[ProgressEvent], None] | None = None,
    on_output: Callable[[OutputLine], None] | None = None,
    cancellation: Cancellation | None = None,
    timeout: float | None = None,
    popen: Callable[..., Any] | None = None,
    built: tuple[list[str], str | None] | None = None,
) -> RunOutcome:
    """Run the engine to the end, reporting its events and output as they come.

    Parameters
    ----------
    config : RunnerConfig
        How to reach the engine; its ``timeout`` applies when ``timeout`` is ``None``.
    arguments : sequence of str
        Arguments of ``omphys``, with ``--progress jsonl`` (:func:`progress_arguments`).
    working_dir : str
        The working folder, as the caller sees it; relative paths in
        ``arguments`` are relative to it.
    processes : int, optional
        MPI processes (``mpirun -n N``); 1 by default.
    on_event : callable, optional
        Called with each progress event, in the calling thread. Must not raise.
    on_output : callable, optional
        Called with each other line, in the calling thread. Must not raise.
    cancellation : Cancellation, optional
        Stops the run (and every MPI process, or the Docker container) when cancelled.
    timeout : float, optional
        Seconds after which the run is stopped; 0 waits for ever.
    popen : callable, optional
        The process factory; tests pass a fake.
    built : tuple, optional
        The command to run, when :func:`run_command` already built it from the same
        arguments: each build gives a Docker container another name.

    Returns
    -------
    RunOutcome
        The exit, the ``done`` event and the paths it names.
    """
    if built is None:
        built = run_command(config, arguments, working_dir, processes=processes)
    command, cwd = built
    events: list[ProgressEvent] = []

    def event_line(line: str) -> None:
        event = parse_line(line)
        if event is None:
            if on_output is not None:
                on_output(OutputLine(_stripped(line), "stderr"))
            return
        events.append(event)
        if on_event is not None:
            on_event(event)

    def output_line(line: str) -> None:
        if on_output is not None:
            on_output(OutputLine(_stripped(line), "stdout"))

    name = container_name(command)

    def stop() -> None:
        if name is not None:
            for step in stop_container(name):
                output_line("$ " + " ".join(step) + "\n")

    limit = config.timeout if timeout is None else timeout
    result = run_process(
        command,
        cwd,
        output_line,
        timeout=limit or None,
        cancellation=cancellation,
        popen=popen,
        on_stop=stop if name is not None else None,
        on_error_line=event_line,
    )
    return _outcome(config, working_dir, command, result, events)


def _outcome(
    config: RunnerConfig,
    working_dir: str,
    command: Sequence[str],
    result: ProcessResult,
    events: Sequence[ProgressEvent],
) -> RunOutcome:
    done = next((e for e in reversed(events) if isinstance(e, Done) and e.point is None), None)
    manifest = output_dir = None
    if done is not None:
        written = done.manifest if done.manifest is not None else done.summary
        if written:
            manifest = host_path(config, written, working_dir)
        if done.output_dir:
            output_dir = host_path(config, done.output_dir, working_dir)
    return RunOutcome(
        process=result,
        command=tuple(command),
        done=done,
        errors=tuple(e for e in events if isinstance(e, RunError)),
        warnings=tuple(e for e in events if isinstance(e, RunWarning)),
        invalid=tuple(e for e in events if isinstance(e, InvalidEvent)),
        manifest=manifest,
        output_dir=output_dir,
    )


_END = object()


class EngineRun:
    """A run of the engine in a background thread, followed by iteration.

    Parameters
    ----------
    config, arguments, working_dir, processes, timeout, popen
        As for :func:`run_engine`.

    Examples
    --------
    Typical use from a GUI worker, or a script::

        run = EngineRun(config, progress_arguments("run", "model.yaml"), folder)
        for item in run.start():
            if isinstance(item, TimeStep):
                show(item.fraction)
        outcome = run.wait()
    """

    def __init__(
        self,
        config: RunnerConfig,
        arguments: Sequence[str],
        working_dir: str,
        *,
        processes: int = 1,
        timeout: float | None = None,
        popen: Callable[..., Any] | None = None,
    ) -> None:
        """Prepare the run; :meth:`start` starts it."""
        self._built = run_command(config, arguments, working_dir, processes=processes)
        self.command = self._built[0]
        self._call = (config, tuple(arguments), working_dir, processes, timeout, popen)
        self._cancellation = Cancellation()
        self._items: queue.Queue[object] = queue.Queue()
        self._thread: threading.Thread | None = None
        self._outcome: RunOutcome | None = None
        self._failure: BaseException | None = None

    def start(self) -> EngineRun:
        """Start the run in a background thread (once); return ``self``, to iterate."""
        if self._thread is None:
            self._thread = threading.Thread(target=self._work, name="omphys-run", daemon=True)
            self._thread.start()
        return self

    def _work(self) -> None:
        config, arguments, working_dir, processes, timeout, popen = self._call
        try:
            self._outcome = run_engine(
                config,
                arguments,
                working_dir,
                processes=processes,
                on_event=self._items.put,
                on_output=self._items.put,
                cancellation=self._cancellation,
                timeout=timeout,
                popen=popen,
                built=self._built,
            )
        except BaseException as error:  # noqa: BLE001 - handed to wait()
            self._failure = error
        finally:
            self._items.put(_END)

    def __iter__(self) -> Iterator[RunItem]:
        """Yield events and output lines as they come, until the run ends (starts it if needed)."""
        self.start()
        while True:
            item = self._items.get()
            if item is _END:
                return
            yield item  # type: ignore[misc]

    def cancel(self) -> None:
        """Stop the run and its whole process tree; safe from any thread, more than once."""
        self._cancellation.cancel()

    @property
    def running(self) -> bool:
        """Whether the run has started and not ended."""
        return self._thread is not None and self._thread.is_alive()

    def wait(self, timeout: float | None = None) -> RunOutcome:
        """Wait for the end and return the outcome (starts the run if needed).

        Raises
        ------
        TimeoutError
            If the run has not ended after ``timeout`` seconds (it goes on).
        """
        self.start()
        assert self._thread is not None
        self._thread.join(timeout)
        if self._thread.is_alive():
            msg = f"the run has not ended after {timeout} s"
            raise TimeoutError(msg)
        if self._failure is not None:
            raise self._failure
        assert self._outcome is not None
        return self._outcome
