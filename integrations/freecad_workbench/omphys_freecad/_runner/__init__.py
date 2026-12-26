"""Run the Omphys engine as a separate process and follow its progress (ADR 0036 §5).

Shared by the FreeCAD add-on (which keeps a copy, ``omphys_freecad._runner``) and the
Omphys GUI. Standard library only, Python 3.11 or newer, no GUI toolkit.

- :mod:`omphys_runner.engine_file`: the engine file an installer wrote (ADR 0030 §3);
- :mod:`omphys_runner.engine`: the command for each way of reaching the engine;
- :mod:`omphys_runner.process`: run a process, stream its lines, cancel it, time it out;
- :mod:`omphys_runner.progress`: the ``--progress jsonl`` events, typed and checked;
- :mod:`omphys_runner.tracker`: those events summed up, for a status line and a bar;
- :mod:`omphys_runner.session`: run ``omphys run`` or ``sweep`` and follow it.
"""

from __future__ import annotations

from .engine import RunnerConfig, config_from_engine_file, host_path
from .engine_file import EngineFile, EngineFileError
from .process import Cancellation, ProcessResult
from .progress import PROGRESS_VERSION, ProgressEvent, parse_line
from .session import (
    EngineRun,
    OutputLine,
    RunItem,
    RunOutcome,
    progress_arguments,
    run_command,
    run_engine,
)
from .tracker import RunProgress

__all__ = [
    "PROGRESS_VERSION",
    "Cancellation",
    "EngineFile",
    "EngineFileError",
    "EngineRun",
    "OutputLine",
    "ProcessResult",
    "ProgressEvent",
    "RunItem",
    "RunOutcome",
    "RunProgress",
    "RunnerConfig",
    "config_from_engine_file",
    "host_path",
    "parse_line",
    "progress_arguments",
    "run_command",
    "run_engine",
]
