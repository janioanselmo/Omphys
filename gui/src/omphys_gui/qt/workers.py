"""Work done off the GUI thread: the modules' schema, validation, the preview, the results."""

from __future__ import annotations

import threading
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Signal

from omphys_gui.model import language
from omphys_gui.model.geometry import PreviewOutcome, run_preview
from omphys_gui.model.validation import ValidationResult, validate


class SchemaLoader(QObject):
    """Load ``api.model_schema(modules=True)`` in a thread (importing the modules takes seconds).

    Its titles and descriptions come in the language of the interface.

    Signals
    -------
    loaded(object)
        The schema (a dict), delivered in the GUI thread.
    failed(str)
        Why it could not be loaded.
    """

    loaded = Signal(object)
    failed = Signal(str)

    def start(self) -> None:
        """Start loading; one of the signals follows."""
        threading.Thread(target=self._run, name="omphys-schema", daemon=True).start()

    def _run(self) -> None:
        try:
            from omphys.interfaces.api import model_schema

            now = language.current()
            if now == language.ENGLISH:
                schema: Any = model_schema(modules=True)
            else:
                schema = model_schema(modules=True, language=now)
        except Exception as error:  # noqa: BLE001 (any failure of a module: shown, not raised)
            self.failed.emit(f"{type(error).__name__}: {error}")
            return
        self.loaded.emit(schema)


class ValidationWorker(QObject):
    """Validate model texts one at a time in a worker thread (ADR 0036 §4).

    Each request carries a generation number; the caller keeps only the result of its
    latest request, so a slow check never overwrites a newer one.

    Signals
    -------
    finished(int, object)
        The generation and the :class:`~omphys_gui.model.validation.ValidationResult`,
        delivered in the GUI thread.
    """

    finished = Signal(int, object)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="omphys-validate")
        self._closed = False

    def request(self, generation: int, text: str, base_folder: Path, origin: str) -> None:
        """Queue a check of ``text``; ``finished`` follows (nothing after :meth:`shutdown`)."""
        if self._closed:
            return
        future = self._executor.submit(validate, text, base_folder, origin)
        future.add_done_callback(lambda done: self._done(generation, done))

    def shutdown(self) -> None:
        """Stop taking requests (pending checks are dropped)."""
        self._closed = True
        self._executor.shutdown(wait=False, cancel_futures=True)

    def _done(self, generation: int, future: Future[ValidationResult]) -> None:
        if future.cancelled():
            return
        try:
            self.finished.emit(generation, future.result())
        except RuntimeError:  # the window went away while the check ran
            return


class PreviewWorker(QObject):
    """Build geometry previews one at a time, in a separate process watched from a thread.

    As :class:`ValidationWorker`: each request carries a generation; the caller keeps the
    latest. The preview itself runs in a Python process of its own
    (:func:`~omphys_gui.model.geometry.run_preview`).

    Signals
    -------
    finished(int, object)
        The generation and the :class:`~omphys_gui.model.geometry.PreviewOutcome`.
    """

    finished = Signal(int, object)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="omphys-preview")
        self._closed = False

    def request(
        self, generation: int, text: str, path: Path | None, base_folder: Path, *, saved: bool
    ) -> None:
        """Queue a preview of the model; ``finished`` follows (nothing after :meth:`shutdown`)."""
        if self._closed:
            return
        future = self._executor.submit(run_preview, text, path, base_folder, saved=saved)
        future.add_done_callback(lambda done: self._done(generation, done))

    def shutdown(self) -> None:
        """Stop taking requests (a preview running ends on its own)."""
        self._closed = True
        self._executor.shutdown(wait=False, cancel_futures=True)

    def _done(self, generation: int, future: Future[PreviewOutcome]) -> None:
        if future.cancelled():
            return
        try:
            self.finished.emit(generation, future.result())
        except RuntimeError:  # the window went away while the preview ran
            return


class LatestTask(QObject):
    """Run calls one at a time in a worker thread, for a caller that wants only the latest.

    A call asked for before and not started yet is given up when another one comes.

    Signals
    -------
    finished(int, object)
        The request's number and what the call returned, or the exception it raised, in the GUI
        thread.
    """

    finished = Signal(int, object)

    def __init__(self, name: str, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix=name)
        self._waiting: Future[object] | None = None
        self._closed = False
        self.number = 0
        """The number of the latest request; an older one's answer is out of date."""

    def request(self, call: Callable[[], object]) -> int:
        """Queue a call and return its number."""
        self.drop()
        number = self.number
        if not self._closed:
            self._waiting = self._executor.submit(call)
            self._waiting.add_done_callback(lambda done: self._done(number, done))
        return number

    def drop(self) -> None:
        """Forget the latest request: its answer will be out of date."""
        self.number += 1
        if self._waiting is not None:
            self._waiting.cancel()
            self._waiting = None

    def shutdown(self) -> None:
        """Stop taking requests (a call going on ends on its own)."""
        self._closed = True
        self._executor.shutdown(wait=False, cancel_futures=True)

    def _done(self, number: int, future: Future[object]) -> None:
        if future.cancelled():
            return
        error = future.exception()
        try:
            self.finished.emit(number, error if error is not None else future.result())
        except RuntimeError:  # the window went away while the call ran
            return
