"""``ProgressReporter`` adapter: one JSON object per line (``--progress jsonl``, ADR 0036 §5).

Each event becomes ``{"progress": 1, "event": ..., "elapsed_s": ..., <fields>}`` on
one line, written and flushed at once, so a reader of a pipe sees it while the run
goes on. Under MPI only the process of rank 0 writes (the others are silent), so
``mpirun -n 4 omphys run --progress jsonl`` gives one stream, not four.

Values JSON cannot hold are written as it can: paths and other objects as text,
tuples as lists, and non-finite numbers (a residual that blew up) as ``null``.
"""

from __future__ import annotations

import json
import math
import time
from collections.abc import Callable, Mapping
from pathlib import PurePath
from typing import Any, TextIO

from omphys.application.ports.progress import PROGRESS_VERSION


def _plain(value: Any) -> Any:
    """Return ``value`` with only what ``json.dumps(allow_nan=False)`` accepts."""
    if value is None or isinstance(value, bool | int | str):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, Mapping):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, list | tuple | set | frozenset):
        return [_plain(v) for v in value]
    if isinstance(value, PurePath):
        return str(value)
    try:  # numpy scalars and the like
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    return _plain(int(number) if number.is_integer() and not isinstance(value, float) else number)


def event_line(event: str, data: Mapping[str, Any], elapsed: float) -> str:
    """Return the JSON line of an event, without the line break."""
    payload = {
        "progress": PROGRESS_VERSION,
        "event": event,
        "elapsed_s": round(elapsed, 6),
        **{k: v for k, v in data.items() if k not in ("progress", "event", "elapsed_s")},
    }
    return json.dumps(_plain(payload), allow_nan=False, separators=(",", ":"))


class JsonLinesProgress:
    """Write each event as a JSON line to ``stream`` and flush it.

    Parameters
    ----------
    stream : text stream
        Where the lines go (``sys.stderr`` for ``--progress jsonl``).
    enabled : bool, optional
        ``False`` on the MPI processes other than rank 0: nothing is written.
    clock : callable, optional
        Monotonic clock in s (tests pass a fixed one).
    """

    def __init__(
        self,
        stream: TextIO,
        *,
        enabled: bool = True,
        clock: Callable[[], float] = time.perf_counter,
    ) -> None:
        self._stream = stream
        self._enabled = enabled
        self._clock = clock
        self._started = clock()

    def emit(self, event: str, data: Mapping[str, Any]) -> None:
        """Write the event's line and flush; never raises for a broken stream."""
        if not self._enabled:
            return
        line = event_line(event, data, self._clock() - self._started)
        try:
            self._stream.write(line + "\n")
            self._stream.flush()
        except (OSError, ValueError):  # a closed pipe must not stop the run
            self._enabled = False
