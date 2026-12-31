"""The model of a run whose results are open: its file, or the copy that the run keeps."""

from __future__ import annotations

from collections.abc import Mapping
from io import StringIO
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any

from ruamel.yaml import YAML

from omphys_gui.model.document import ModelDocument
from omphys_gui.model.results import RunResults
from omphys_runner.engine import wsl_to_windows


def model_of(results: RunResults) -> ModelDocument | None:
    """Return the model that gave these results, or ``None`` when it is not known.

    Its file, where the run found it or, for a folder that was moved, beside the ``results``
    folder; else a new model with the copy in the run's manifest, without comments nor
    parameters. A file is taken only if its model has the name of the run's.
    """
    said = results.manifest.get("model")
    entry: Mapping[str, Any] = said if isinstance(said, Mapping) else {}
    for file in _places(str(entry.get("file") or ""), results.folder):
        try:
            document = ModelDocument.open(file)
        except (OSError, UnicodeDecodeError):
            continue
        if document.data is not None and document.value(("name",)) == entry.get("name"):
            return document
    content = entry.get("content")
    if not isinstance(content, Mapping) or not content:
        return None
    text = StringIO()
    yaml = YAML()
    yaml.width = 100
    yaml.dump(dict(content), text)
    return ModelDocument(text.getvalue())


def _places(written: str, folder: Path) -> tuple[Path, ...]:
    """Return where the file of a model may be now."""
    if not written:
        return ()
    kind = PurePosixPath if written.startswith("/") else PureWindowsPath
    beside = folder.parent.parent / kind(written).name  # results/<model>, beside the model
    first = Path(wsl_to_windows(written))
    return (first, beside) if first.is_absolute() else (beside,)
