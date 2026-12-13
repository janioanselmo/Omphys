"""Work done off the GUI thread: the modules' schema, validation, the geometry preview."""

from __future__ import annotations

import threading
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Signal

from omphys_gui.model.geometry import PreviewOutcome, run_preview
from omphys_gui.model.validation import ValidationResult, validate


class SchemaLoader(QObject):
    """Load ``api.model_schema(modules=True)`` in a thread (importing the modules takes seconds).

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

            schema: Any = model_schema(modules=True)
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
