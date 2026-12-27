"""``ProgressReporter`` adapter: one JSON object per line (``--progress jsonl``, ADR 0036 §5).

Each event becomes ``{"progress": 1, "event": ..., "elapsed_s": ..., <fields>}`` on
one line, written and flushed at once, so a reader of a pipe sees it while the run
goes on. Under MPI only the process of rank 0 writes (the others are silent), so
``mpirun -n 4 omphys run --progress jsonl`` gives one stream, not four.

Values JSON cannot hold are written as it can: paths and other objects as text,
tuples as lists, and non-finite numbers (a residual that blew up) as ``null``.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from typing import Any, TextIO

from omphys.application.ports.progress import PROGRESS_VERSION
from omphys.infrastructure.io.plain_json import json_text


def event_line(event: str, data: Mapping[str, Any], elapsed: float) -> str:
    """Return the JSON line of an event, without the line break."""
    payload = {
        "progress": PROGRESS_VERSION,
        "event": event,
        "elapsed_s": round(elapsed, 6),
        **{k: v for k, v in data.items() if k not in ("progress", "event", "elapsed_s")},
    }
    return json_text(payload)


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
