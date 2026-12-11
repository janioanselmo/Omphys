"""Work done off the GUI thread: reading the installed modules' schema (and, later, validation)."""

from __future__ import annotations

import threading
from typing import Any

from PySide6.QtCore import QObject, Signal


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
